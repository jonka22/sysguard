import getpass
import html
import os
import re
import shutil
import signal
import subprocess
import sys
import time

import psutil
from PySide6.QtCore import QEvent, QStandardPaths, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from . import autostart
from . import config as config_module
from . import events as logic
from . import help as help_texts
from . import history as past
from . import network, programs, startup
from .devices import Watch
from .guard import DownloadGuard
from .mascot import Mascot
from .mascot_editor import MascotDialog
from .monitor import Event
from .quarantine import Quarantine, QuarantineError
from .scanner import digest
from .schedule import Schedule
from .store import MAX_EVENTS, Store
from .style import C, icon, pixmap, sheet, system_dark, use
from .tables import Bar, Table
from .views import (Card, CardList, Elided, EventList, ItemCard, Scroll, SizeRow, Slider, StatusCard,
                    Tile, breakable, button, label, marked, plural, show_in_folder)
from .widgets import Chart, Pages, Ring, Timeline
from .worker import DiskWorker, ScanWorker, Worker

HISTORY, EVENTS, DISK, SCAN, HELP = 3, 4, 5, 6, 8   # номера разделов
ME = getpass.getuser()
STARTUP = re.compile(r"Новая программа в автозапуске «[^»]*»[^:]*: (/.+)")
THREAT = re.compile(r"(?:Возможная|Найдена) угроза (\S+): (/.+)")
def clear_box(box):
    while box.count():
        old = box.takeAt(0).widget()
        old.hide()
        old.deleteLater()


def speed(value):
    for unit in ("Б/с", "КБ/с", "МБ/с"):
        if value < 1024:
            return f"{value:.0f} {unit}"
        value /= 1024
    return f"{value:.1f} ГБ/с"


def notify(text):
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "SysGuard", "SysGuard", html.escape(text)])


class Window(QMainWindow):
    def __init__(self, config, store):
        super().__init__()
        self.config = config
        self.store = store
        self.state = store.load_state()
        self.events = store.load_events()
        self.quitting = self.told = False
        self.quarantine = Quarantine(store.quarantine_path)
        self.schedule = Schedule()
        self.history = past.History(store.history_path)
        self.devices, self.device_path = Watch(), None
        self.disk = self.usage = None
        self.scan = None
        self.scheduled = False   # идёт проверка по расписанию
        self.findings = []
        self.data = {}
        self.shown = None        # что сейчас на карточке состояния
        self.events_dirty = True
        self.setWindowTitle("SysGuard")
        self.resize(1120, 760)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        sidebar = QFrame(objectName="sidebar")
        sidebar.setFixedWidth(210)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 18, 12, 14)
        logo = QHBoxLayout()
        self.logo = QLabel()
        logo.addSpacing(8)
        logo.addWidget(self.logo)
        logo.addWidget(label("SysGuard", "logo"), 1)
        side.addLayout(logo)
        side.addSpacing(16)
        self.pages = Pages()
        self.nav = QButtonGroup(self)
        builders = [("Обзор", "overview", self.overview), ("Процессы", "processes", self.processes),
                    ("Сеть", "network", self.network), ("История", "history", self.history_page),
                    ("События", "events", self.event_page),
                    ("Диск", "disk", self.disk_page),
                    ("Проверка", "scan", self.scan_page), ("Настройки", "settings", self.settings),
                    ("Помощь", "help", self.help_page)]
        self.icons = []   # (кнопка, значок): перерисовываются при смене темы
        for index, (name, picture, builder) in enumerate(builders):
            item = QPushButton("  " + name, checkable=True)
            self.icons.append((item, picture))
            self.nav.addButton(item, index)
            side.addWidget(item)
            page = QWidget(objectName="page")
            page.setAttribute(Qt.WA_StyledBackground)
            box = QVBoxLayout(page)
            box.setContentsMargins(26, 20, 26, 20)
            box.setSpacing(12)
            box.addWidget(label(name, "title"))
            builder(box)
            self.pages.addWidget(page)
        self.mascot = Mascot(config)
        self.mascot.change_asked.connect(self.change_mascot)
        self.mascot.hide_asked.connect(lambda: self.mascot_box.setChecked(False))
        side.addWidget(self.mascot, 1000)   # всё свободное место
        self.mascot.setVisible(config["mascot"])
        side.addStretch(1)                  # держит кнопки наверху, когда маскот выключен
        leave = QPushButton("  Выйти")
        self.icons.append((leave, "exit"))
        leave.clicked.connect(self.quit)
        side.addWidget(leave)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self.open_page)
        layout.addWidget(sidebar)
        layout.addWidget(self.pages)
        self.setCentralWidget(root)

        self.make_tray()
        self.dark = None
        self.apply_theme()
        if "watching_since" not in self.state:  # отсюда считается срок первой проверки по расписанию
            self.state["watching_since"] = time.time()
            store.save_state(self.state)
        self.show_last_scan()
        self.show_quarantine()
        self.update_status()
        self.worker = Worker(config, store, self.history)
        self.login_status.setText("Входы: " + self.worker.logins.status)
        self.worker.updated.connect(self.refresh)
        self.worker.start()
        self.guard = DownloadGuard(self.downloads(), config, store, lambda: self.scan is not None)
        self.guard.event.connect(self.guard_event)
        self.guard.start()

    def open_page(self, index):
        self.nav.button(index).setChecked(True)
        self.mascot.wake()
        if index == EVENTS:
            self.show_events()
        elif index == HISTORY:
            self.show_history()
        elif index == DISK and self.usage is None and not self.disk:
            self.measure_disk()
        elif index == HELP:
            self.show_health()
        self.pages.go(index)

    def overview(self, box):
        self.hero = StatusCard(self.scan_now, lambda: self.open_page(EVENTS), self.mark_seen)
        box.addWidget(self.hero)
        self.device_card = Card(layout=QHBoxLayout)
        self.device_text = label(wrap=True)
        self.device_card.box.addWidget(self.device_text, 1)
        self.device_card.box.addWidget(button("Не сейчас", self.device_card.hide))
        self.device_card.box.addWidget(button("Проверить", self.scan_device, "primary"))
        self.device_card.hide()
        box.addWidget(self.device_card)
        row = QHBoxLayout()
        row.setSpacing(12)
        load = Card(layout=QHBoxLayout)
        self.rings = {key: Ring(title) for key, title in
                      (("cpu", "Процессор"), ("ram", "Память"), ("disk", "Диск"))}
        for ring in self.rings.values():
            load.box.addWidget(ring)
        self.recent = Card("Последние события")
        self.recent.setMinimumWidth(300)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(8)
        self.recent.box.addLayout(self.recent_box)
        self.recent.box.addStretch()
        row.addWidget(load, 3)
        row.addWidget(self.recent, 2)
        box.addLayout(row, 3)
        charts = QHBoxLayout()
        charts.setSpacing(12)
        self.chart = Chart("Процессор", "Память")
        self.net_chart = Chart("Приём", "Отправка", speed, top=None)
        for chart in (self.chart, self.net_chart):
            card = Card()
            card.box.addWidget(chart)
            charts.addWidget(card, 1)
        box.addLayout(charts, 3)
        self.status, self.login_status, self.guard_status = (
            label("Собираю данные…", "small"), label(name="small", wrap=True), label(name="small", wrap=True))
        for item in (self.status, self.login_status, self.guard_status):
            box.addWidget(item)
        box.setSpacing(10)

    def processes(self, box):
        box.addWidget(label("Что сейчас запущено и сколько занимает. Выбери строку, чтобы узнать больше.",
                            "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.proc_view = QButtonGroup(self)
        for index, name in enumerate(("Мои программы", "Вместе с системными", "Каждый процесс",
                                      "Автозапуск")):
            chip = QPushButton(name, checkable=True, objectName="chip")
            self.proc_view.addButton(chip, index)
            row.addWidget(chip)
        self.proc_view.button(0).setChecked(True)
        self.proc_view.idClicked.connect(self.switch_proc_view)
        self.search = QLineEdit(placeholderText="Найти программу", clearButtonEnabled=True)
        row.addWidget(self.search, 1)
        row.addStretch()
        box.addLayout(row)
        self.proc_table = Table([("Программа", ""), ("Что это", ""), ("Процессов", ""),
                                 ("Процессор", lambda v: f"{v:.1f}%"), ("Память", programs.size)],
                                3, Qt.DescendingOrder)
        self.proc_table.setItemDelegateForColumn(3, Bar(100, self.proc_table))
        self.proc_table.setItemDelegateForColumn(4, Bar(psutil.virtual_memory().total, self.proc_table))
        self.proc_table.verticalHeader().setDefaultSectionSize(38)
        self.proc_table.setToolTip("Процессор: доля всей мощности. Память программ из нескольких процессов "
                                   "немного завышена: общая часть считается у каждого.")
        self.search.textChanged.connect(self.proc_table.proxy.setFilterFixedString)
        self.proc_table.selectionModel().selectionChanged.connect(lambda *_: self.show_program())
        box.addWidget(self.proc_table, 1)
        self.startup_list = Scroll()
        self.startup_list.hide()
        box.addWidget(self.startup_list, 1)
        self.members = {}
        self.proc_card = Card(layout=QHBoxLayout)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        self.proc_title, self.proc_note = label(name="section"), label(name="small", wrap=True)
        self.proc_path = Elided()
        for item in (self.proc_title, self.proc_note, self.proc_path):
            texts.addWidget(item)
        self.proc_card.box.addLayout(texts, 1)
        self.kill_button = button("Завершить", self.kill)
        self.proc_card.box.addWidget(self.kill_button)
        self.proc_card.hide()
        box.addWidget(self.proc_card)

    def switch_proc_view(self, index):
        startup_view = index == 3
        self.startup_list.setVisible(startup_view)
        self.proc_table.setVisible(not startup_view)
        self.search.setVisible(not startup_view)
        if startup_view:
            self.proc_card.hide()
            self.show_startup()
        else:
            self.show_tables()
            self.show_program()

    def show_startup(self):
        self.startup_list.clear()
        box = self.startup_list.box
        box.addWidget(label("Эти программы добавлены в автозапуск для твоего пользователя. Стандартные части "
                            "рабочего стола и системные службы здесь не показаны.", "muted", wrap=True))
        found = startup.entries()
        for entry in found:
            action = (("Отключить", lambda e=entry: self.switch_startup(e, False)) if entry.enabled else
                      ("Включить", lambda e=entry: self.switch_startup(e, True)))
            box.addWidget(ItemCard(
                "ok" if entry.enabled else "info", entry.name,
                "Служба" if entry.kind == "service" else "Программа",
                badge="запускается" if entry.enabled else "отключена",
                details=breakable(f"Команда: {entry.command or 'не указана'}"), path=entry.path,
                actions=[action], opened=True))
        if not found:
            box.addWidget(label("Дополнительных программ в автозапуске нет", "muted"))

    def switch_startup(self, entry, on):
        """True, если получилось."""
        if not on:
            answer = QMessageBox.question(
                self, "Отключить автозапуск?",
                f"«{entry.name}» больше не будет запускаться при входе. Включить обратно можно в разделе "
                "«Процессы», «Автозапуск».", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if answer != QMessageBox.Yes:
                return False
        expected = self.worker.monitor.expected
        if entry.kind == "desktop":
            expected.add(entry.path)
        try:
            startup.switch(entry, on)
        except startup.StartupError as error:
            expected.discard(entry.path)
            QMessageBox.warning(self, "SysGuard", str(error))
            return False
        self.show_startup()
        return True

    def disable_from_event(self, path, text):
        entry = next((e for e in startup.entries() if e.path == path), None)
        if entry is None or not entry.enabled:
            QMessageBox.information(self, "SysGuard", "Эта программа уже не в автозапуске.")
        elif not self.switch_startup(entry, False):
            return
        self.resolve(text)
        self.show_events()
        self.update_status(force=True)

    def show_program(self):
        """Подробности о выбранной строке."""
        program = self.members.get(self.proc_table.selected_key())
        self.proc_card.setVisible(program is not None)
        if program is None:
            return
        main = max(program.members, key=lambda p: p.get("rss", 0))
        count = len(program.members)
        self.proc_title.setText(f"{program.name}: {program.about[:1].lower() + program.about[1:]}")
        note = [f"пользователь {program.user}",
                f"PID {main['pid']}" if count == 1 else
                f"{count} {plural(count, 'процесс', 'процесса', 'процессов')}",
                f"работает с {time.strftime('%d.%m %H:%M', time.localtime(min(p['created'] for p in program.members)))}"]
        mine = program.user == ME and program.name != programs.SELF
        if not mine:
            note.append("это сам SysGuard" if program.name == programs.SELF else
                        "без прав администратора завершить нельзя")
        self.proc_note.setText("  •  ".join(note))
        try:
            path = psutil.Process(main["pid"]).exe()
        except psutil.Error:
            path = ""
        self.proc_path.set_full(path)
        self.proc_path.setVisible(bool(path))
        self.kill_button.setVisible(mine)

    def network(self, box):
        box.addWidget(label("Какие программы пользуются интернетом и к каким можно подключиться снаружи.",
                            "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.net_tiles = [Tile(title) for title in ("Приём", "Отправка", "Программ в сети",
                                                    "Доступно из сети")]
        for tile in self.net_tiles:
            row.addWidget(tile, 1)
        box.addLayout(row)
        self.net_list = CardList()
        box.addWidget(self.net_list, 1)

    def show_network(self):
        ports, talks = network.describe(self.data["ports"]), self.data["talks"]
        outside = [p for p in ports if not p.local]
        for tile, value in zip(self.net_tiles, (speed(self.data["down"]), speed(self.data["up"]),
                                                str(len(talks)), str(len(outside)))):
            tile.value.setText(value)
        items = ["Сейчас на связи"]
        for name in sorted(talks, key=str.lower):
            peers = sorted({ip for ip, _ in talks[name]})
            near = [ip for ip in peers if network.address(ip).is_private]
            places = [f"адресов в интернете: {len(peers) - len(near)}"] if len(peers) > len(near) else []
            about = programs.KNOWN.get(name)
            places += [f"устройств в домашней сети: {len(near)}"] if near else []
            items.append({"key": ("talk", name), "level": "info", "title": name if name != "системные службы" else "Системные службы",
                          "subtitle": "  •  ".join(([about] if about else []) + places),
                          "details": "Адреса: " + ", ".join(peers[:20]) + (" и другие" if len(peers) > 20 else "")})
        if not talks:
            items.append({"text": "Сейчас никто не подключён к сети"})
        for title, some, empty in (
                ("Можно подключиться из сети", outside, "Таких программ нет, это хорошо"),
                ("Доступно только с этого компьютера", [p for p in ports if p.local], "Таких программ нет")):
            items.append(title)
            for port in some:
                advice = port.about or ("Принимает подключения других программ на этом компьютере." if port.local
                                        else "Проверь, знакома ли тебе эта программа.")
                if not port.local:
                    advice += " Файрвол может закрывать этот порт снаружи, SysGuard этого не проверяет."
                items.append({"key": ("port", port.port, port.program), "level": "ok" if port.local else "warn",
                              "title": port.title, "subtitle": f"{port.program}  •  порт {port.port}",
                              "badge": "только этот компьютер" if port.local else "доступен из сети",
                              "advice": advice, "details": "Адреса: " + ", ".join(port.addresses)})
            if not some:
                items.append({"text": empty})
        self.net_list.show_items(items)

    def history_page(self, box):
        box.addWidget(label("Почему тормозило? Здесь видно, когда компьютер был загружен и чем.",
                            "muted", wrap=True))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.period = QButtonGroup(self)
        self.periods = ("today", "yesterday", "week", "month")
        for index, name in enumerate(("Сегодня", "Вчера", "7 дней", "30 дней")):
            chip = QPushButton(name, checkable=True, objectName="chip")
            self.period.addButton(chip, index)
            row.addWidget(chip)
        self.period.button(0).setChecked(True)
        self.period.idClicked.connect(lambda _: self.show_history())
        row.addStretch()
        row.addWidget(button("Очистить историю", self.clear_history))
        box.addLayout(row)
        card = Card()
        self.timeline = Timeline()
        self.timeline.describe = self.describe_point
        card.box.addWidget(self.timeline)
        box.addWidget(card)
        self.history_list = CardList()
        box.addWidget(self.history_list, 1)
        self.history_timer = QTimer(self, interval=60000)
        self.history_timer.timeout.connect(
            lambda: self.isVisible() and self.pages.currentIndex() == HISTORY and self.show_history())
        self.history_timer.start()

    @staticmethod
    def describe_point(point):
        lines = [time.strftime("%d.%m %H:%M", time.localtime(point.time)),
                 f"Процессор: {point.cpu:.0f}% (до {point.peak:.0f}%)", f"Память: {point.ram:.0f}%"]
        lines += [f"{name}: {cpu:.0f}%" for name, cpu, _ in point.programs[:3] if cpu >= 1]
        return "\n".join(lines)

    def show_history(self):
        name = self.periods[self.period.checkedId()]
        start, end = past.period(name, time.time())
        points = self.history.read(start, end)
        long = name in ("week", "month")
        size = {"week": 3600, "month": 3 * 3600}.get(name, past.SLOT)
        self.timeline.set_points(past.merge(points, size) if long else points, start, end, size)
        items = []
        if not self.config["history"]:
            items.append({"text": "Запись выключена. Включить можно в настройках: «Вести историю нагрузки»."})
        if not points:
            items.append({"text": "За это время записей нет. История копится, пока SysGuard запущен."})
            self.history_list.show_items(items)
            return

        def clock(moment):
            return time.strftime("%d.%m %H:%M" if long else "%H:%M", time.localtime(moment))

        seconds = sum(p.seconds for p in points)
        average = sum(p.cpu * p.seconds for p in points) / seconds
        items.append({"text": f"Наблюдение шло {past.spent(seconds)}, с {clock(points[0].time)}. "
                              f"Процессор в среднем занят на {average:.0f}%."})
        items.append("Когда могло тормозить")
        parts = past.heavy(points)
        for part in parts[:5]:
            busy, full = max(p.cpu for p in part), max(p.ram for p in part)
            reason = []
            if busy >= past.HEAVY_CPU:
                reason.append(f"процессор до {busy:.0f}%")
            if full >= past.HEAVY_RAM:
                reason.append(f"память до {full:.0f}%")
            blame = past.top(part)
            if busy < past.HEAVY_CPU:  # не хватало памяти: важнее, кто занял её
                blame.sort(key=lambda item: item[2], reverse=True)
            items.append({"key": ("heavy", part[0].time), "level": "warn",
                          "title": f"{clock(part[0].time)} – "
                                   f"{time.strftime('%H:%M', time.localtime(part[-1].time + past.SLOT))}: "
                                   + ", ".join(reason),
                          "subtitle": "Больше всего занимали: " + ", ".join(b[0] for b in blame[:3]),
                          "details": "\n".join(f"{n}: процессор {c:.0f}%, память до {programs.size(m)}"
                                               for n, c, m in blame[:6])})
        if not parts:
            items.append({"text": "Таких моментов не было"})
        items.append("Кто занимал больше всего")
        for program, cpu, memory in past.top(points)[:10]:
            about = programs.KNOWN.get(program, "")
            items.append({"key": ("program", program), "level": "info", "title": program,
                          "subtitle": "  •  ".join(filter(None, (
                              about, f"процессор {cpu:.1f}% в среднем", f"память до {programs.size(memory)}")))})
        self.history_list.show_items(items)

    def clear_history(self):
        answer = QMessageBox.question(self, "Очистить историю?",
                                      "Удалить всю историю нагрузки? Вернуть её будет нельзя.",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.history.clear()
            self.show_history()

    def disk_page(self, box):
        row = QHBoxLayout()
        row.setSpacing(8)
        self.disk_note = label("Что занимает место в твоей домашней папке", "muted", wrap=True)
        row.addWidget(self.disk_note, 1)
        self.disk_button = button("Посчитать заново", self.measure_disk)
        row.addWidget(self.disk_button)
        box.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.disk_view = QButtonGroup(self)
        for index, name in enumerate(("Папки", "Самые большие файлы")):
            chip = QPushButton(name, checkable=True, objectName="chip")
            self.disk_view.addButton(chip, index)
            row.addWidget(chip)
        self.disk_view.button(0).setChecked(True)
        self.disk_view.idClicked.connect(lambda _: self.show_disk())
        self.disk_back = button("Назад", lambda: self.show_disk(os.path.dirname(self.disk_folder)))
        self.disk_back.hide()
        self.disk_path = Elided("muted")
        row.addSpacing(8)
        row.addWidget(self.disk_back)
        row.addWidget(self.disk_path, 1)
        self.disk_open = button("Открыть папку", lambda: show_in_folder(self.disk_folder))
        row.addWidget(self.disk_open)
        box.addLayout(row)
        self.disk_list = Scroll(6)
        box.addWidget(self.disk_list, 1)
        self.disk_folder = os.path.expanduser("~")

    def measure_disk(self):
        self.disk_button.setEnabled(False)
        self.disk_note.setText("Считаю…")
        self.disk = DiskWorker(os.path.expanduser("~"))
        self.disk.progress.connect(lambda count: self.disk_note.setText(f"Считаю… файлов: {count}"))
        self.disk.ended.connect(self.disk_measured)
        self.disk.start()

    def disk_measured(self, usage):
        self.disk.wait()
        self.disk = None
        self.disk_button.setEnabled(True)
        if usage is None:
            self.disk_note.setText("Посчитать не получилось")
            return
        self.usage = usage
        free = psutil.disk_usage(usage.root).free
        self.disk_note.setText(f"Домашняя папка занимает {programs.size(usage.folders[usage.root])}, "
                               f"свободно {programs.size(free)}. SysGuard ничего не удаляет: "
                               "открой папку и реши сам.")
        self.show_disk(self.disk_folder if self.disk_folder in usage.folders else usage.root)

    def show_disk(self, folder=None):
        if self.usage is None:
            return
        self.disk_folder = folder or self.disk_folder
        root, files = self.usage.root, self.disk_view.checkedId() == 1
        self.disk_back.setVisible(self.disk_folder != root and not files)
        self.disk_open.setVisible(not files)
        self.disk_path.set_full("" if files else breakable(self.disk_folder.replace(root, "~", 1), ""))
        self.disk_list.clear()
        box = self.disk_list.box
        if files:
            most = self.usage.files[0][0] if self.usage.files else 0
            for size, path in self.usage.files[:50]:
                box.addWidget(SizeRow(breakable(os.path.relpath(path, root), ""), programs.size(size),
                                      size / (most or 1), buttons=[("Показать", lambda p=path: show_in_folder(p))]))
            return
        items = [item for item in self.usage.inside(self.disk_folder) if item[0]]
        whole = self.usage.folders[self.disk_folder] or 1
        for size, path in items[:60]:
            name = breakable(os.path.basename(path), "") if path else "Файлы прямо в этой папке"
            opened = (lambda p=path: self.show_disk(p)) if path and self.usage.children.get(path) else None
            box.addWidget(SizeRow(name + ("  ›" if opened else ""), programs.size(size), size / whole, opened))
        if len(items) > 60:
            box.addWidget(label(f"И ещё мелких папок: {len(items) - 60}", "muted"))
        if not items:
            box.addWidget(label("Здесь пусто", "muted"))
        self.disk_list.verticalScrollBar().setValue(0)

    def check_devices(self):
        new, gone = self.devices.poll()
        if self.device_path in gone:
            self.device_card.hide()
        for path, name in new.items():
            if self.config["devices"]:
                name = breakable(name, "")
                self.device_path = path
                self.device_text.setText(f"Подключён носитель «{name}». Проверить его на вирусы?")
                self.device_card.show()
                if self.config["notify"]:
                    notify(f"Подключён носитель «{name}». Проверить его можно в SysGuard.")

    def scan_device(self):
        if self.scan:
            QMessageBox.information(self, "SysGuard", "Сейчас идёт другая проверка. Дождись её или останови.")
            return
        self.device_card.hide()
        if os.path.isdir(self.device_path):
            self.open_page(SCAN)
            self.start_scan([self.device_path], False)

    def event_page(self, box):
        row = QHBoxLayout()
        row.setSpacing(8)
        self.filters = QButtonGroup(self)
        for name in ("Все", "Важные", "Ресурсы", "Файлы", "Сеть", "Входы", "Проверка"):
            chip = QPushButton(name, checkable=True, objectName="chip")
            self.filters.addButton(chip)
            row.addWidget(chip)
        self.filters.buttons()[0].setChecked(True)
        self.filters.buttonClicked.connect(lambda _: self.show_events())
        row.addStretch()
        row.addWidget(button("Очистить", self.clear_events))
        box.addLayout(row)
        self.event_list = EventList(self.event_actions)
        box.addWidget(self.event_list, 1)

    def show_events(self):
        chosen = self.filters.checkedButton().text()
        self.event_list.show_events([e for e in self.events if chosen in ("Все", e.category)
                                     or (chosen == "Важные" and e.level != "info")])
        self.events_dirty = False

    def scan_page(self, box):
        box.addWidget(label("Ищет вирусы, подменённые системные файлы, подозрительный автозапуск и "
                            "слабые настройки. Без твоего решения ничего не удаляет и не меняет.", "muted", wrap=True))
        card = Card()
        row = QHBoxLayout()
        self.scan_scope = QComboBox()
        self.scan_scope.addItems(["Быстрая, до 5 минут: загрузки, автозапуск, временные папки",
                                  "Вся домашняя папка (в первый раз долго)", "Выбрать папку…"])
        self.scan_button = button("Начать проверку", self.toggle_scan, "primary")
        row.addWidget(self.scan_scope, 1)
        row.addWidget(self.scan_button)
        card.box.addLayout(row)
        self.scan_bar = QProgressBar(textVisible=False)
        self.scan_bar.hide()
        self.scan_status = label("Проверка ещё не запускалась", wrap=True)
        self.scan_path = Elided()
        self.scan_path.hide()
        for item in (self.scan_status, self.scan_bar, self.scan_path):
            card.box.addWidget(item)
        box.addWidget(card)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.scan_view = QButtonGroup(self)
        for index, name in enumerate(("Результаты", "Карантин")):
            chip = QPushButton(name, checkable=True, objectName="chip")
            self.scan_view.addButton(chip, index)
            row.addWidget(chip)
        row.addStretch()
        box.addLayout(row)
        self.scan_view.button(0).setChecked(True)
        self.scan_list, self.quarantine_list = Scroll(), Scroll()
        self.quarantine_list.hide()
        self.scan_view.idClicked.connect(lambda i: (self.scan_list.setVisible(i == 0),
                                                    self.quarantine_list.setVisible(i == 1)))
        box.addWidget(self.scan_list, 1)
        box.addWidget(self.quarantine_list, 1)

    def scan_targets(self):
        home = os.path.expanduser("~")
        if self.scan_scope.currentIndex() == 1:
            return [home]
        if self.scan_scope.currentIndex() == 2:
            folder = QFileDialog.getExistingDirectory(self, "Что проверить?", home)
            return [folder] if folder else None
        return self.quick_targets()

    @staticmethod
    def quick_targets():
        home = os.path.expanduser("~")
        places = [QStandardPaths.writableLocation(place) for place in
                  (QStandardPaths.DownloadLocation, QStandardPaths.DesktopLocation)]
        places = [p for p in places if os.path.normpath(p) != home]  # иначе проверился бы весь дом
        return places + [os.path.join(home, p) for p in (
            "bin", ".local/bin", ".config/autostart", ".config/systemd/user")] + [
            "/tmp", "/var/tmp", "/dev/shm"]

    def scan_now(self):
        self.open_page(SCAN)
        if not self.scan:
            self.scan_scope.setCurrentIndex(0)
            self.toggle_scan()

    def toggle_scan(self):
        if self.scan:
            self.scan_button.setEnabled(False)
            self.scan_status.setText("Останавливаю…")
            self.scan.scanner.cancel()
            return
        targets = self.scan_targets()
        if targets is not None:
            self.start_scan(targets, self.scan_scope.currentIndex() == 0)

    def start_scan(self, targets, quick, scheduled=False):
        self.scheduled, self.scan_quick = scheduled, quick
        self.scan_view.button(0).click()
        self.findings = []
        self.scan_started = time.time()
        self.show_findings()
        self.scan_scope.setEnabled(False)
        self.scan_button.setText("Остановить")
        self.scan_bar.setRange(0, 0)  # сколько займут проверки системы, заранее неизвестно
        self.scan_bar.show()
        self.scan_path.show()
        self.scan = ScanWorker(targets, quick, self.store.scan_cache_path, self.store.load_ignored(),
                               self.store.quarantine_path)
        self.scan.progress.connect(self.scan_progress)
        self.scan.amount.connect(self.scan_amount)
        self.scan.found.connect(self.scan_found)
        self.scan.ended.connect(self.scan_ended)
        self.scan.start()
        self.update_status(force=True)

    def scan_progress(self, text, detail):
        if self.scan and not self.scan.scanner.cancelled.is_set():
            self.scan_status.setText(text)
            self.scan_path.set_full(detail)

    def scan_amount(self, percent, checked, total):
        self.scan_bar.setRange(0, 100)
        self.scan_bar.setValue(percent)

    def scan_found(self, finding):
        self.findings.append(vars(finding))
        self.show_findings()
        if finding.level != "info":
            self.record(Event(time.time(), finding.level, "Проверка", finding.title))

    def show_findings(self):
        self.scan_list.clear()
        order = ("critical", "warn", "info")  # самое важное сверху
        for item in sorted(self.findings, key=lambda f: order.index(f["level"]))[:300]:
            actions = [("В карантин", lambda f=item: self.isolate(f["path"], f["threat"])),
                       ("Это не угроза", lambda f=item: self.ignore(f))] if item["threat"] else []
            self.scan_list.box.addWidget(ItemCard(
                item["level"], item["title"], advice=item["advice"], path=item["path"],
                actions=actions, opened=item["level"] != "info"))

    def scan_ended(self, complete):
        self.scan.wait()
        remaining = self.scan.scanner.remaining
        self.scan = None
        self.scan_scope.setEnabled(True)
        self.scan_button.setEnabled(True)
        self.scan_button.setText("Начать проверку")
        self.scan_bar.hide()
        self.scan_path.hide()
        if complete:
            if self.scan_quick:  # проверка одной папки или флешки не заменяет плановую
                self.state["quick_ended"] = time.time()
            self.state["scan"] = {"started": self.scan_started, "ended": time.time(),
                                  "remaining": remaining, "findings": self.findings[:300]}
            self.store.save_state(self.state)
            self.show_last_scan()
            important = any(f["level"] != "info" for f in self.findings)
            if self.config["notify"] and (important or not self.scheduled):  # по расписанию без шума
                notify(self.scan_status.text())
        else:
            self.scan_status.setText("Проверка остановлена. Уже проверенные файлы запомнены.")
        self.update_status(force=True)

    def show_last_scan(self):
        scan = self.state.get("scan")
        if not scan:
            return
        self.findings = scan["findings"]
        critical, warn = (sum(f["level"] == level for f in self.findings) for level in ("critical", "warn"))
        text = f"Проверка завершена {logic.ago(scan['ended'], time.time())}. "
        text += (f"Опасных находок: {critical}, предупреждений: {warn}." if critical or warn
                 else "Ничего подозрительного не найдено.")
        if scan["remaining"]:
            text += f" Не успел проверить файлов: {scan['remaining']}, запусти ещё раз, чтобы продолжить."
        self.scan_status.setText(text)
        self.show_findings()

    def ignore(self, finding):
        path = finding["path"]
        answer = QMessageBox.question(
            self, "Это не угроза?",
            f"Больше не предупреждать об этом файле?\n\n{breakable(path)}\n\nСделай это, только если уверен "
            "в файле. Если он изменится, предупреждение появится снова. Отменить можно в настройках.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        mark = digest(path)
        if mark:
            self.store.save_ignored(self.store.load_ignored() + [
                {"threat": finding["threat"], "sha256": mark,
                 "path": path.encode("utf-8", "replace").decode()}])
        else:
            QMessageBox.information(self, "SysGuard", "Файл не прочитать: возможно, он уже удалён.")
        self.resolve(finding["title"])
        self.findings = [f for f in self.findings if f is not finding]
        if self.state.get("scan") and not self.scan:
            self.state["scan"]["findings"] = self.findings
            self.show_last_scan()
        else:
            self.show_findings()
        self.store.save_state(self.state)
        self.show_ignored()
        self.update_status(force=True)

    def event_actions(self, event):
        """Кнопки у события об угрозе, пока файл на месте."""
        added = STARTUP.match(event.text)
        if added and os.path.lexists(added[1]):
            return (("Отключить", lambda: self.disable_from_event(added[1], event.text)),)
        match = THREAT.match(event.text)
        if not match or not os.path.lexists(match[2]):
            return ()
        return (("В карантин", lambda: self.isolate(match[2], match[1])),)

    def isolate(self, path, threat):
        answer = QMessageBox.question(
            self, "Убрать в карантин?",
            f"Убрать этот файл в карантин?\n\n{breakable(path)}\n\nЕго нельзя будет открыть или запустить. "
            "Вернуть или удалить можно в разделе «Проверка», «Карантин». Если это часть программы или "
            "игры, она может перестать работать.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer != QMessageBox.Yes:
            return
        try:
            self.quarantine.add(path, threat)
        except QuarantineError as error:
            QMessageBox.warning(self, "SysGuard", str(error))
        else:
            self.record(Event(time.time(), "info", "Проверка", f"Файл убран в карантин: {breakable(path, '')}"))
        self.drop_missing()
        self.show_quarantine()
        self.show_events()
        self.update_status(force=True)

    def drop_missing(self):
        """Убирает из результатов угрозы, файлов которых больше нет на месте."""
        left = [f for f in self.findings if not f["threat"] or os.path.lexists(f["path"])]
        if len(left) == len(self.findings):
            return
        self.findings = left
        if self.state.get("scan") and not self.scan:
            self.state["scan"]["findings"] = left
            self.store.save_state(self.state)
            self.show_last_scan()
        else:
            self.show_findings()

    def show_quarantine(self):
        self.quarantine_list.clear()
        box = self.quarantine_list.box
        try:
            items = self.quarantine.items()
        except QuarantineError as error:
            items = []
            box.addWidget(label(breakable(str(error)), "muted", wrap=True))
        else:
            box.addWidget(label("Файлы отсюда нельзя открыть или запустить. Сами они не удаляются."
                                if items else "Карантин пуст", "muted", wrap=True))
        self.scan_view.button(1).setText("Карантин" + (f" ({len(items)})" if items else ""))
        for item in items:
            path = breakable(self.quarantine.path(item), "")
            box.addWidget(ItemCard(
                "ok", os.path.basename(path), f"{item['threat']}  •  {logic.ago(item['time'], time.time())}  •  "
                f"{programs.size(item['size'])}", details=f"Лежал здесь: {path}",
                actions=[("Вернуть на место", lambda i=item: self.release(i)),
                         ("Удалить навсегда", lambda i=item: self.destroy(i))], opened=True))

    def release(self, item):
        answer = QMessageBox.question(
            self, "Вернуть файл?",
            f"Вернуть файл на место и больше не считать его угрозой?\n\n{breakable(self.quarantine.path(item))}"
            f"\n\nАнтивирус определил его как {item['threat']}. Возвращай, только если уверен в файле.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            path = self.quarantine.restore(item)
        except QuarantineError as error:
            QMessageBox.warning(self, "SysGuard", str(error))
        else:
            path = breakable(path, "")
            if item["sha256"]:
                self.store.save_ignored(self.store.load_ignored() + [
                    {"threat": item["threat"], "sha256": item["sha256"], "path": path}])
            # Прежнее предупреждение об этом файле снова стало бы действующим
            self.resolve(f"Возможная угроза {item['threat']}: {path}")
            self.record(Event(time.time(), "info", "Проверка", f"Файл возвращён из карантина: {path}"))
            self.show_ignored()
        self.show_quarantine()
        self.update_status(force=True)

    def destroy(self, item):
        answer = QMessageBox.question(
            self, "Удалить навсегда?",
            f"Удалить файл навсегда? Вернуть его будет нельзя.\n\n{breakable(self.quarantine.path(item))}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            self.quarantine.delete(item)
        except QuarantineError as error:
            QMessageBox.warning(self, "SysGuard", str(error))
        self.show_quarantine()

    def resolve(self, text):
        self.state["resolved"] = (self.state.get("resolved", []) + [text])[-200:]
        self.store.save_state(self.state)

    def apply_theme(self):
        choice = self.config["theme"]
        dark = system_dark() if choice == "system" else choice != "light"
        if dark == self.dark:
            return
        self.dark = dark
        use(dark)
        QApplication.instance().setStyleSheet(sheet())
        for item, name in self.icons:
            item.setIcon(icon(name))
        self.logo.setPixmap(pixmap("shield", C.ACCENT, 28))
        self.mascot.restyle()
        self.update_status(force=True)

    def changeEvent(self, event):
        super().changeEvent(event)
        # Тема рабочего стола могла смениться, пока окно было неактивно
        if (event.type() == QEvent.ActivationChange and self.isActiveWindow()
                and self.config["theme"] == "system"):
            QTimer.singleShot(0, self.apply_theme)

    def check_schedule(self, cpu):
        now = time.time()
        last = max(self.state.get("quick_ended", 0), self.state["watching_since"])
        battery = psutil.sensors_battery()
        on_battery = battery is not None and battery.power_plugged is False
        if self.schedule.ready(self.config["schedule"], last, now, cpu, on_battery) and not self.scan:
            self.start_scan(self.quick_targets(), True, scheduled=True)

    def mark_seen(self):
        self.state["seen"] = time.time()
        self.store.save_state(self.state)
        self.update_status(force=True)

    def update_status(self, force=False):
        """Карточка состояния, счётчик в меню и последние события."""
        now = time.time()
        groups = logic.attention(self.events, self.state, now)
        self.mascot.watch(level=groups[0].last.level if groups else "", scanning=self.scan is not None)
        shown = ([g.last.text for g in groups], len(self.events), self.events[-1:], now // 60)
        if shown == self.shown and not force:
            return
        self.shown = shown
        self.hero.show_state(groups, self.state.get("scan"), self.scan is not None, now)
        self.nav.button(EVENTS).setText("  События" + (f"   ({len(groups)})" if groups else ""))
        clear_box(self.recent_box)
        items = [g.last for g in groups] or [g.last for g in logic.group(self.events, by_day=False)]
        for event in items[:4]:
            line = marked(Elided("line"), event.level if groups else "")  # просмотренное не пугает цветом
            line.set_full(event.text.replace(logic.OFFLINE, ""))
            line.setToolTip(breakable(event.text))
            self.recent_box.addWidget(line)
            self.recent_box.addWidget(label(f"{event.category}  •  {logic.ago(event.time, now)}", "small"))
        if not items:
            self.recent_box.addWidget(label("Событий пока нет", "muted"))

    @staticmethod
    def downloads():
        folder = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
        # Если папка загрузок не настроена, система называет ею весь домашний каталог
        home = os.path.expanduser("~")
        return folder if os.path.normpath(folder) != home else os.path.join(home, "Downloads")

    def guard_event(self, event):
        self.record(event)
        if event.level != "info":
            self.announce([event])
        self.update_status()

    def record(self, event):
        self.store.add_event(event)
        self.add_event(event)

    def stop_threads(self):
        if self.save_timer.isActive():  # последнее изменение ещё не записано
            self.save_timer.stop()
            self.save()
        if self.scan:
            self.scan.stop()
        if self.disk:
            self.disk.stop()
        self.mascot.shutdown()
        self.guard.stop()
        self.worker.stop()

    def settings(self, box):
        self.save_timer = QTimer(self, singleShot=True, interval=600)
        self.save_timer.timeout.connect(self.save)
        page = Scroll(12)
        box.addWidget(page, 1)

        card = Card("Наблюдение")
        self.checkbox(card.box, "Уведомления на рабочий стол", "notify")
        self.checkbox(card.box, "Продолжать наблюдение после закрытия окна", "background")
        self.checkbox(card.box, "Вести историю нагрузки (30 дней, только на этом компьютере)", "history")
        self.autostart_box = QCheckBox("Запускать при входе в систему", checked=autostart.enabled())
        self.autostart_box.toggled.connect(self.switch_autostart)
        card.box.addWidget(self.autostart_box)
        page.box.addWidget(card)

        card = Card("Внешний вид")
        self.chooser(card, "Тема", "theme", (("dark", "Тёмная"), ("light", "Светлая"),
                                             ("system", "Как в системе")), self.apply_theme)
        row = QHBoxLayout()
        self.mascot_box = self.checkbox(row, "Показывать персонажа в меню", "mascot",
                                        lambda on: self.mascot.setVisible(on))
        row.addStretch()
        row.addWidget(button("Выбрать персонажа…", self.change_mascot))
        card.box.addLayout(row)
        self.checkbox(card.box, "Анимация персонажа", "mascot_motion", lambda on: self.mascot.dress(self.config))
        page.box.addWidget(card)

        card = Card("Проверка на вирусы")
        self.checkbox(card.box, "Проверять новые файлы в загрузках", "guard")
        self.checkbox(card.box, "Предлагать проверить подключённую флешку", "devices")
        self.chooser(card, "Быстрая проверка по расписанию", "schedule",
                     (("off", "Выключена"), ("daily", "Каждый день"), ("weekly", "Раз в неделю"),
                      ("monthly", "Раз в месяц")))
        card.box.addWidget(label("Начнётся сама, когда компьютер несколько минут не занят и стоит на зарядке.",
                                 "small", wrap=True))
        card.box.addWidget(label("Файлы, которые ты признал безопасными:", "muted"))
        self.ignored_box = QVBoxLayout()
        card.box.addLayout(self.ignored_box)
        self.show_ignored()
        page.box.addWidget(card)

        card = Card("Когда предупреждать")
        grid = QGridLayout()
        grid.setHorizontalSpacing(32)
        grid.setVerticalSpacing(14)
        for index, (key, title, low, high) in enumerate((
                ("cpu_limit", "Процессор, %", 50, 100), ("ram_limit", "Память, %", 50, 100),
                ("disk_limit", "Диск, %", 50, 100), ("proc_limit", "Один процесс, % ядра", 50, 100),
                ("sustain", "Нагрузка держится, секунд", 3, 60),
                ("login_limit", "Неудачных входов в минуту", 3, 20))):
            cell, row = QVBoxLayout(), QHBoxLayout()
            value = label(str(self.config[key]), "section")
            row.addWidget(label(title), 1)
            row.addWidget(value)
            slider = Slider(Qt.Horizontal, minimum=low, maximum=high, value=self.config[key])
            slider.setAccessibleName(title)
            slider.valueChanged.connect(lambda number, k=key, v=value: (v.setText(str(number)),
                                                                        self.change(k, number)))
            cell.addLayout(row)
            cell.addWidget(slider)
            grid.addLayout(cell, index // 2, index % 2)
        card.box.addLayout(grid)
        page.box.addWidget(card)

        card = Card("Важные файлы и папки")
        card.box.addWidget(label("По одному в строке. SysGuard сообщит, если они изменятся.", "muted"))
        self.watch = QPlainTextEdit("\n".join(self.config["watch"]))
        self.watch.setMinimumHeight(190)
        self.watch_button = button("Применить список", self.apply_watch)
        self.watch_button.setEnabled(False)
        self.watch.textChanged.connect(
            lambda: self.watch_button.setEnabled(self.watch_lines() != self.config["watch"]))
        card.box.addWidget(self.watch)
        card.box.addWidget(self.watch_button, 0, Qt.AlignRight)
        page.box.addWidget(card)
        self.save_note = label("Изменения сохраняются сами", "small")
        box.addWidget(self.save_note)

    def checkbox(self, box, title, key, after=lambda on: None):
        item = QCheckBox(title, checked=self.config[key])
        item.toggled.connect(lambda on: (self.change(key, on), after(on)))
        box.addWidget(item)
        return item

    def change_mascot(self):
        dialog = MascotDialog(self.config, self)
        if dialog.exec() == MascotDialog.Accepted:
            for key, value in dialog.result_config.items():
                self.change(key, value)
            self.mascot.dress(self.config, retry=True)
            self.mascot_box.setChecked(True)
        dialog.deleteLater()

    def chooser(self, card, title, key, options, after=lambda: None):
        row, group = QHBoxLayout(), QButtonGroup(self)
        row.setSpacing(8)
        row.addWidget(label(title), 1)
        for value, name in options:
            chip = QPushButton(name, checkable=True, objectName="chip", checked=self.config[key] == value)
            chip.clicked.connect(lambda _, v=value: (self.change(key, v), after()))
            group.addButton(chip)
            row.addWidget(chip)
        card.box.addLayout(row)

    def change(self, key, value):
        self.config[key] = value
        self.save_timer.start()

    def save(self):
        try:
            config_module.save(self.config)
            self.save_note.setText("Изменения сохраняются сами")
        except OSError as error:
            self.save_note.setText(f"Не удалось сохранить настройки: {error.strerror}")

    def switch_autostart(self, on):
        try:
            autostart.set_enabled(on)
        except OSError as error:
            self.save_note.setText(f"Не удалось изменить автозапуск: {error.strerror}")

    def watch_lines(self):
        return [line.strip() for line in self.watch.toPlainText().splitlines() if line.strip()]

    def apply_watch(self):
        self.change("watch", self.watch_lines())  # монитор сам примет новый список за образец
        self.watch_button.setEnabled(False)

    def show_ignored(self):
        clear_box(self.ignored_box)
        items = self.store.load_ignored()
        for index, item in enumerate(items):
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(label(breakable(f"{item['path']} ({item['threat']})"), wrap=True), 1)
            row.addWidget(button("Вернуть", lambda i=index: self.restore(i)))
            self.ignored_box.addWidget(line)
        if not items:
            self.ignored_box.addWidget(label("Пока нет", "small"))

    def restore(self, index):
        items = self.store.load_ignored()
        del items[index:index + 1]
        self.store.save_ignored(items)
        self.show_ignored()

    def help_page(self, box):
        page = Scroll(12)
        box.addWidget(page, 1)
        card = Card("С чего начать")
        for number, (title, text) in enumerate(help_texts.STEPS, 1):
            row = QHBoxLayout()
            row.setSpacing(14)
            circle = label(str(number), "step")
            circle.setFixedSize(30, 30)
            circle.setAlignment(Qt.AlignCenter)
            row.addWidget(circle, 0, Qt.AlignTop)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addWidget(label(title))
            texts.addWidget(label(text, "muted", wrap=True))
            row.addLayout(texts, 1)
            card.box.addLayout(row)
        page.box.addWidget(card)

        page.box.addWidget(label("Состояние защиты", "section"))
        self.health_box = QVBoxLayout()
        self.health_box.setSpacing(8)
        page.box.addLayout(self.health_box)

        card = Card("Что значат цвета")
        for level, name, text in help_texts.COLORS:
            row = QHBoxLayout()
            row.setSpacing(12)
            dot = marked(QFrame(objectName="dot"), level)
            dot.setFixedSize(12, 12)
            title = label(name)
            title.setFixedWidth(80)
            row.addWidget(dot)
            row.addWidget(title)
            row.addWidget(label(text, "muted"), 1)
            card.box.addLayout(row)
        page.box.addWidget(card)

        page.box.addWidget(label("Частые вопросы", "section"))
        for question, answer in help_texts.QUESTIONS:
            page.box.addWidget(ItemCard("info", question, advice=answer))

    def show_health(self):
        clear_box(self.health_box)
        items = help_texts.health(self.config, self.worker.logins.status)
        good = [item for item in items if item["level"] == "ok"]
        for item in items:
            if item["level"] != "ok":
                self.health_box.addWidget(ItemCard(item["level"], item["title"], advice=item["advice"],
                                                   opened=True))
        if good:
            self.health_box.addWidget(ItemCard(
                "ok", "Всё настроено" if len(good) == len(items) else
                f"Работает: {len(good)} из {len(items)}", advice="\n".join("✓  " + i["title"] for i in good),
                opened=True))

    def refresh(self, data, events):
        for event in events:
            self.add_event(event)
        self.announce([e for e in events if e.level != "info"])
        self.update_status()
        if self.events_dirty and self.isVisible() and self.pages.currentIndex() == EVENTS:
            self.show_events()
        if not data:
            return
        self.data = data
        for key, ring in self.rings.items():
            ring.set_value(data[key])
        self.chart.push(data["cpu"], data["ram"])
        self.net_chart.push(data["down"], data["up"])
        self.mascot.watch(cpu=data["cpu"], ram=data["ram"])
        self.check_schedule(data["cpu"])
        self.check_devices()
        self.guard_status.setText("Загрузки: " + self.guard.status)
        self.status.setText(f"Под наблюдением: {data['files']} файлов, "
                            f"{len(data['ports'])} открытых портов")
        if self.isVisible():
            self.show_tables()

    def show_tables(self):
        if not self.data:
            return
        if self.proc_view.checkedId() == 3:
            self.show_network()
            return
        view, procs, cores = self.proc_view.checkedId(), self.data["procs"], os.cpu_count() or 1
        self.proc_table.source.rename(2, "PID" if view == 2 else "Процессов")
        if view == 2:
            self.members = {(p["pid"], p["created"]): programs.Program(
                programs.title(p) if p["own"] else p["name"], p["user"], programs.about(p, ME),
                p["cpu"] / cores, p["rss"], [p]) for p in procs}
        else:
            self.members = {key: program for key, program in programs.group(procs, ME, cores).items()
                            if view == 1 or program.user == ME}
        self.proc_table.refresh({key: (p.name, p.about, p.members[0]["pid"] if view == 2 else len(p.members),
                                       p.cpu, p.memory) for key, p in self.members.items()})
        self.show_network()

    def kill(self):
        program = self.members.get(self.proc_table.selected_key())
        if program is None:
            return
        count = len(program.members)
        text = f"Завершить {program.name}"
        text += "?" if count == 1 else f" ({count} {plural(count, 'процесс', 'процесса', 'процессов')})?"
        text += "\nНесохранённые данные могут пропасть."
        if program.name in programs.ESSENTIAL:
            text += "\n\nОсторожно: это часть рабочего стола. Скорее всего, закроются все окна и сеанс."
        answer = QMessageBox.question(self, "Завершить программу?", text,
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        done = denied = 0
        for member in program.members:
            try:
                process = psutil.Process(member["pid"])
                if process.create_time() == member["created"]:  # иначе PID уже у другой программы
                    process.terminate()
                    done += 1
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                denied += 1
        if denied:
            QMessageBox.warning(self, "SysGuard", f"Не хватило прав завершить процессов: {denied}")
        elif not done:
            QMessageBox.information(self, "SysGuard", "Программа уже завершилась.")

    def add_event(self, event):
        self.events.append(event)
        del self.events[:-MAX_EVENTS]
        self.events_dirty = True

    def announce(self, events):
        if events and self.config["notify"]:
            for event in events[:3]:
                notify(event.text)
            if len(events) > 3:  # обновление системы не должно завалить рабочий стол
                notify(f"И ещё предупреждений: {len(events) - 3}. Смотри раздел «События».")

    def clear_events(self):
        self.events.clear()
        self.store.clear_events()
        self.show_events()
        self.update_status(force=True)

    def make_tray(self):
        image = QIcon.fromTheme("security-high", QIcon(pixmap("shield", C.ACCENT, 64)))
        self.setWindowIcon(image)
        self.tray = QSystemTrayIcon(image, self, toolTip="SysGuard")
        self.tray_menu = QMenu(self)
        self.tray_menu.addAction("Открыть", self.reveal)
        self.tray_menu.addAction("Выйти", self.quit)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(
            lambda reason: self.reveal() if reason == QSystemTrayIcon.Trigger else None)
        self.tray.show()  # в GNOME без расширения AppIndicator значок не появится

    def reveal(self):
        self.show()
        self.raise_()
        self.activateWindow()
        if self.data:
            self.show_tables()

    def quit(self):
        self.quitting = True
        self.close()
        QApplication.quit()

    def closeEvent(self, event):
        if self.config["background"] and not self.quitting:
            event.ignore()
            self.hide()
            if not self.told:
                self.told = True
                notify("Продолжаю следить в фоне. Чтобы открыть окно, запусти SysGuard "
                       "ещё раз из меню приложений.")
            return
        event.accept()
        self.quitting = True
        QApplication.quit()


def already_running(name):
    """Просит уже запущенную копию показать окно."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(500):
        return False
    socket.write(b"hidden" if "--hidden" in sys.argv else b"show")
    socket.waitForBytesWritten(500)
    return True


def main():
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)  # нужно 3D-персонажу, задаётся только до запуска
    app = QApplication(sys.argv)
    app.setApplicationName("SysGuard")
    app.setDesktopFileName("sysguard")
    app.setQuitOnLastWindowClosed(False)

    folder = QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation)
    name = os.path.join(folder, "sysguard.sock")
    if already_running(name):
        return
    QLocalServer.removeServer(name)  # остался после аварийного завершения
    server = QLocalServer(socketOptions=QLocalServer.UserAccessOption)
    server.listen(name)

    window = Window(config_module.load(), Store())

    def on_connect():
        client = server.nextPendingConnection()

        def read():
            if bytes(client.readAll()) == b"show":
                window.reveal()
        client.readyRead.connect(read)
        client.disconnected.connect(client.deleteLater)
        read()  # данные могли прийти раньше подписки

    server.newConnection.connect(on_connect)
    app.commitDataRequest.connect(lambda _: setattr(window, "quitting", True))
    app.aboutToQuit.connect(window.stop_threads)
    if "--hidden" not in sys.argv:
        window.show()
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: window.quit())
    sys.exit(app.exec())
