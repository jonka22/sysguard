import html
import os
import shutil
import signal
import subprocess
import sys
import time

import psutil
from PySide6.QtCore import QStandardPaths, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSystemTrayIcon, QVBoxLayout, QWidget)

from . import autostart
from . import config as config_module
from . import events as logic
from .guard import DownloadGuard
from .monitor import Event
from .scanner import digest
from .store import MAX_EVENTS, Store
from .style import ACCENT, COLORS, STYLE, icon, pixmap
from .tables import Table
from .views import (Card, Elided, EventList, ItemCard, Scroll, Slider, StatusCard, breakable, button,
                    label)
from .widgets import Chart, Pages, Ring
from .worker import ScanWorker, Worker

EVENTS, SCAN = 3, 4   # номера разделов
HELP = """<h3>Что делает SysGuard</h3>
<p>Следит за системой и предупреждает. Сам он ничего не удаляет и не завершает:
процесс закроется, только если ты выберешь его в таблице и подтвердишь.</p>
<h3>Уровни</h3>
<p>На «Обзоре» видно, есть ли что-то, требующее внимания. «Просмотрено» убирает предупреждения оттуда,
в «Событиях» они остаются.</p>
<p><b>Серый</b>: к сведению. <b>Жёлтый</b>: стоит проверить. <b>Красный</b>: проверить сразу.</p>
<h3>Что проверить при предупреждении</h3>
<p><b>Процесс грузит CPU:</b> знакома ли программа? Сборка или игра это нормально.<br>
<b>Изменился файл:</b> ты сам или обновление системы что-то меняли?<br>
<b>Новый порт:</b> какая программа его открыла и нужна ли она?<br>
<b>Подбор пароля:</b> отключи SSH, если он не нужен, или разреши вход только по ключу.</p>
<h3>Ограничения</h3>
<p>Раздел «Проверка» ищет вирусы через ClamAV, если он установлен. Чистый результат не даёт
полной гарантии. Новые файлы в загрузках проверяются сами
через несколько секунд, но не открывай файл раньше, чем появится результат в «Событиях». Изменения файлов, сделанные, пока он закрыт,
он покажет при следующем запуске, а процессы, порты и входы за это время не увидит.
Часть сведений о чужих процессах доступна только с правами администратора.</p>"""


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
        self.scan = None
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
        picture = QLabel(pixmap=pixmap("shield", ACCENT, 28))
        logo.addSpacing(8)
        logo.addWidget(picture)
        logo.addWidget(label("SysGuard", "logo"), 1)
        side.addLayout(logo)
        side.addSpacing(16)
        self.pages = Pages()
        self.nav = QButtonGroup(self)
        builders = [("Обзор", "overview", self.overview), ("Процессы", "processes", self.processes),
                    ("Сеть", "network", self.network), ("События", "events", self.event_page),
                    ("Проверка", "scan", self.scan_page), ("Настройки", "settings", self.settings),
                    ("Помощь", "help", self.help_page)]
        for index, (name, picture, builder) in enumerate(builders):
            item = QPushButton(icon(picture), "  " + name, checkable=True)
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
        side.addStretch()
        leave = QPushButton(icon("exit"), "  Выйти")
        leave.clicked.connect(self.quit)
        side.addWidget(leave)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self.open_page)
        layout.addWidget(sidebar)
        layout.addWidget(self.pages)
        self.setCentralWidget(root)

        self.make_tray()
        self.show_last_scan()
        self.update_status()
        self.worker = Worker(config, store)
        self.login_status.setText("Входы: " + self.worker.logins.status)
        self.worker.updated.connect(self.refresh)
        self.worker.start()
        self.guard = DownloadGuard(self.downloads(), config, store, lambda: self.scan is not None)
        self.guard.event.connect(self.guard_event)
        self.guard.start()

    def open_page(self, index):
        self.nav.button(index).setChecked(True)
        if index == EVENTS:
            self.show_events()
        self.pages.go(index)

    def overview(self, box):
        self.hero = StatusCard(self.scan_now, lambda: self.open_page(EVENTS), self.mark_seen)
        box.addWidget(self.hero)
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
        self.search = QLineEdit(placeholderText="Поиск по имени, пользователю или PID",
                                clearButtonEnabled=True)
        self.proc_table = Table([("PID", ""), ("Имя", ""), ("Пользователь", ""),
                                 ("CPU %", ".0f"), ("Память %", ".1f")], 3, Qt.DescendingOrder)
        self.search.textChanged.connect(self.proc_table.proxy.setFilterFixedString)
        self.kill_button = button("Завершить процесс", self.kill)
        self.kill_button.setEnabled(False)
        self.proc_table.selectionModel().selectionChanged.connect(
            lambda *_: self.kill_button.setEnabled(self.proc_table.selected_key() is not None))
        box.addWidget(self.search)
        box.addWidget(self.proc_table)
        box.addWidget(self.kill_button, 0, Qt.AlignRight)

    def network(self, box):
        box.addWidget(label("TCP-порты, которые сейчас кто-то слушает", "muted"))
        self.port_table = Table([("Порт", ""), ("Адрес", ""), ("Программа", "")], 0)
        box.addWidget(self.port_table)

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
        self.event_list = EventList()
        box.addWidget(self.event_list, 1)

    def show_events(self):
        chosen = self.filters.checkedButton().text()
        self.event_list.show_events([e for e in self.events if chosen in ("Все", e.category)
                                     or (chosen == "Важные" and e.level != "info")])
        self.events_dirty = False

    def scan_page(self, box):
        box.addWidget(label("Ищет вирусы, подменённые системные файлы, подозрительный автозапуск и "
                            "слабые настройки. Ничего не удаляет и не меняет.", "muted", wrap=True))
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
        self.scan_list = Scroll()
        box.addWidget(self.scan_list, 1)

    def scan_targets(self):
        home = os.path.expanduser("~")
        if self.scan_scope.currentIndex() == 1:
            return [home]
        if self.scan_scope.currentIndex() == 2:
            folder = QFileDialog.getExistingDirectory(self, "Что проверить?", home)
            return [folder] if folder else None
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
        if targets is None:
            return
        self.findings = []
        self.scan_started = time.time()
        self.show_findings()
        self.scan_scope.setEnabled(False)
        self.scan_button.setText("Остановить")
        self.scan_bar.setRange(0, 0)  # сколько займут проверки системы, заранее неизвестно
        self.scan_bar.show()
        self.scan_path.show()
        self.scan = ScanWorker(targets, self.scan_scope.currentIndex() == 0,
                               self.store.scan_cache_path, self.store.load_ignored())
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
            actions = [("Это не угроза", lambda f=item: self.ignore(f))] if item["threat"] else []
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
            self.state["scan"] = {"started": self.scan_started, "ended": time.time(),
                                  "remaining": remaining, "findings": self.findings[:300]}
            self.store.save_state(self.state)
            self.show_last_scan()
            if self.config["notify"]:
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
        self.state["resolved"] = (self.state.get("resolved", []) + [finding["title"]])[-200:]
        self.findings = [f for f in self.findings if f is not finding]
        if self.state.get("scan") and not self.scan:
            self.state["scan"]["findings"] = self.findings
            self.show_last_scan()
        else:
            self.show_findings()
        self.store.save_state(self.state)
        self.show_ignored()
        self.update_status(force=True)

    def mark_seen(self):
        self.state["seen"] = time.time()
        self.store.save_state(self.state)
        self.update_status(force=True)

    def update_status(self, force=False):
        """Карточка состояния, счётчик в меню и последние события."""
        now = time.time()
        groups = logic.attention(self.events, self.state, now)
        shown = ([g.last.text for g in groups], len(self.events), self.events[-1:], now // 60)
        if shown == self.shown and not force:
            return
        self.shown = shown
        self.hero.show_state(groups, self.state.get("scan"), self.scan is not None, now)
        self.nav.button(EVENTS).setText("  События" + (f"   ({len(groups)})" if groups else ""))
        while self.recent_box.count():
            old = self.recent_box.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        items = [g.last for g in groups] or [g.last for g in logic.group(self.events, by_day=False)]
        for event in items[:4]:
            line = Elided("")
            line.set_full(event.text.replace(logic.OFFLINE, ""))
            line.setToolTip(breakable(event.text))
            line.setStyleSheet(f"color: {COLORS[event.level]};" if groups else "")  # просмотренное не пугает цветом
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
        self.guard.stop()
        self.worker.stop()

    def settings(self, box):
        self.save_timer = QTimer(self, singleShot=True, interval=600)
        self.save_timer.timeout.connect(self.save)
        page = Scroll(12)
        box.addWidget(page, 1)

        card = Card("Наблюдение")
        self.checkbox(card, "Уведомления на рабочий стол", "notify")
        self.checkbox(card, "Продолжать наблюдение после закрытия окна", "background")
        self.autostart_box = QCheckBox("Запускать при входе в систему", checked=autostart.enabled())
        self.autostart_box.toggled.connect(self.switch_autostart)
        card.box.addWidget(self.autostart_box)
        page.box.addWidget(card)

        card = Card("Проверка на вирусы")
        self.checkbox(card, "Проверять новые файлы в загрузках", "guard")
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

    def checkbox(self, card, title, key):
        item = QCheckBox(title, checked=self.config[key])
        item.toggled.connect(lambda on: self.change(key, on))
        card.box.addWidget(item)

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
        while self.ignored_box.count():
            old = self.ignored_box.takeAt(0).widget()
            old.hide()
            old.deleteLater()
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
        page = Scroll()
        card = Card()
        card.box.addWidget(QLabel(HELP, wordWrap=True, alignment=Qt.AlignTop))
        page.box.addWidget(card)
        box.addWidget(page, 1)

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
        self.guard_status.setText("Загрузки: " + self.guard.status)
        self.status.setText(f"Под наблюдением: {data['files']} файлов, "
                            f"{len(data['ports'])} открытых портов")
        if self.isVisible():
            self.show_tables()

    def show_tables(self):
        self.proc_table.refresh({(p["pid"], p["created"]): (
            p["pid"], p["name"], p["user"], p["cpu"], p["ram"]) for p in self.data["procs"]})
        self.port_table.refresh({(ip, port): (port, ip, name)
                                 for (ip, port), name in self.data["ports"].items()})

    def kill(self):
        key = self.proc_table.selected_key()
        if key is None:
            return
        pid, created = key
        name = self.proc_table.source.rows[key][1]
        if pid == os.getpid():
            QMessageBox.information(self, "SysGuard", "Это сам SysGuard. Используй кнопку «Выйти».")
            return
        answer = QMessageBox.question(
            self, "Завершить процесс?",
            f"Завершить {name} (PID {pid})?\nНесохранённые данные в нём могут пропасть.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        try:
            process = psutil.Process(pid)
            if process.create_time() != created:  # PID уже достался другой программе
                raise psutil.NoSuchProcess(pid)
            process.terminate()
        except psutil.NoSuchProcess:
            QMessageBox.information(self, "SysGuard", "Процесс уже завершился.")
        except psutil.AccessDenied:
            QMessageBox.warning(self, "SysGuard", "Нет прав: это процесс другого пользователя.")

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
        image = QIcon.fromTheme("security-high", QIcon(pixmap("shield", ACCENT, 64)))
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
    app = QApplication(sys.argv)
    app.setApplicationName("SysGuard")
    app.setDesktopFileName("sysguard")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)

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
