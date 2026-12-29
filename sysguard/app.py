import html
import os
import shutil
import signal
import subprocess
import sys
import time

import psutil
from PySide6.QtCore import QStandardPaths, QTimer, Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QSlider, QStyle, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import autostart
from . import config as config_module
from .guard import DownloadGuard
from .monitor import Event
from .store import Store
from .tables import Table
from .widgets import ACCENT, CRITICAL, WARN, Chart, Pages, Ring
from .worker import ScanWorker, Worker

STYLE = f"""
QWidget {{ background: #12141f; color: #eef0fa; font-size: 14px; }}
QLabel {{ background: transparent; }}
#sidebar {{ background: #181b29; }}
#sidebar QPushButton {{ text-align: left; border: none; border-radius: 10px; padding: 11px 16px;
    background: transparent; color: #8d93ad; }}
#sidebar QPushButton:hover {{ background: #222638; color: #eef0fa; }}
#sidebar QPushButton:checked {{ background: {ACCENT}; color: white; }}
#title {{ font-size: 24px; font-weight: bold; }}
#muted {{ color: #8d93ad; }}
QTableView, QListWidget, QLineEdit, QPlainTextEdit, QComboBox {{ background: #181b29;
    border: 1px solid #272c40; border-radius: 10px; padding: 6px; }}
QHeaderView::section {{ background: #181b29; color: #8d93ad; border: none; padding: 8px; }}
QPushButton {{ background: #272c40; border: none; border-radius: 8px; padding: 9px 18px; }}
QPushButton:disabled {{ color: #5a6078; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #5a6078; border-radius: 5px; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QSlider::groove:horizontal {{ height: 6px; background: #272c40; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -5px 0; border-radius: 8px; background: white; }}
"""
COLORS = {"info": "#8d93ad", "warn": WARN, "critical": CRITICAL}
HELP = """<h3>Что делает SysGuard</h3>
<p>Следит за системой и предупреждает. Сам он ничего не удаляет и не завершает:
процесс закроется, только если ты выберешь его в таблице и подтвердишь.</p>
<h3>Уровни</h3>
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
        self.quitting = self.told = False
        self.scan = None
        self.data = {}
        self.setWindowTitle("SysGuard")
        self.resize(1050, 700)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        sidebar = QFrame(objectName="sidebar")
        sidebar.setFixedWidth(200)
        side = QVBoxLayout(sidebar)
        side.addWidget(QLabel("🛡  SysGuard", objectName="title"))
        side.addSpacing(16)
        self.pages = Pages()
        self.nav = QButtonGroup(self)
        builders = [("Обзор", self.overview), ("Процессы", self.processes), ("Сеть", self.network),
                    ("События", self.event_page), ("Проверка", self.scan_page),
                    ("Настройки", self.settings),
                    ("Помощь", self.help_page)]
        for index, (name, builder) in enumerate(builders):
            button = QPushButton(name, checkable=True)
            self.nav.addButton(button, index)
            side.addWidget(button)
            page = QWidget()
            box = QVBoxLayout(page)
            box.setContentsMargins(24, 20, 24, 20)
            box.addWidget(QLabel(name, objectName="title"))
            builder(box)
            self.pages.addWidget(page)
        side.addStretch()
        leave = QPushButton("Выйти")
        leave.clicked.connect(self.quit)
        side.addWidget(leave)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self.pages.go)
        layout.addWidget(sidebar)
        layout.addWidget(self.pages)
        self.setCentralWidget(root)

        for event in store.load_events():
            self.add_event(event)
        self.make_tray()
        self.worker = Worker(config, store)
        self.login_status.setText("Входы: " + self.worker.logins.status)
        self.worker.updated.connect(self.refresh)
        self.worker.start()
        self.guard = DownloadGuard(self.downloads(), config, store, lambda: self.scan is not None)
        self.guard.event.connect(self.guard_event)
        self.guard.start()

    def overview(self, box):
        self.status = QLabel("Собираю данные…", objectName="muted")
        box.addWidget(self.status)
        rings = QHBoxLayout()
        self.rings = {key: Ring(title) for key, title in
                      (("cpu", "Процессор"), ("ram", "Память"), ("disk", "Диск"))}
        for ring in self.rings.values():
            rings.addWidget(ring)
        box.addLayout(rings)
        self.chart = Chart("Процессор", "Память")
        self.net_chart = Chart("Приём", "Отправка", speed, top=None)
        box.addWidget(self.chart, 1)
        box.addWidget(self.net_chart, 1)
        self.login_status = QLabel(objectName="muted")
        self.login_status.setWordWrap(True)
        box.addWidget(self.login_status)
        self.guard_status = QLabel(objectName="muted", wordWrap=True)
        box.addWidget(self.guard_status)

    def processes(self, box):
        self.search = QLineEdit(placeholderText="Поиск по имени, пользователю или PID")
        self.proc_table = Table([("PID", ""), ("Имя", ""), ("Пользователь", ""),
                                 ("CPU %", ".0f"), ("Память %", ".1f")], 3, Qt.DescendingOrder)
        self.search.textChanged.connect(self.proc_table.proxy.setFilterFixedString)
        self.kill_button = QPushButton("Завершить процесс", enabled=False)
        self.kill_button.clicked.connect(self.kill)
        self.proc_table.selectionModel().selectionChanged.connect(
            lambda *_: self.kill_button.setEnabled(self.proc_table.selected_key() is not None))
        box.addWidget(self.search)
        box.addWidget(self.proc_table)
        box.addWidget(self.kill_button, 0, Qt.AlignRight)

    def network(self, box):
        box.addWidget(QLabel("TCP-порты, которые сейчас кто-то слушает", objectName="muted"))
        self.port_table = Table([("Порт", ""), ("Адрес", ""), ("Программа", "")], 0)
        box.addWidget(self.port_table)

    def event_page(self, box):
        row = QHBoxLayout()
        self.filter = QComboBox()
        self.filter.addItems(["Все", "Ресурсы", "Файлы", "Сеть", "Входы", "Проверка"])
        self.filter.currentTextChanged.connect(self.apply_filter)
        clear = QPushButton("Очистить")
        clear.clicked.connect(self.clear_events)
        row.addWidget(self.filter, 1)
        row.addWidget(clear)
        box.addLayout(row)
        self.event_list = QListWidget()
        self.event_list.setWordWrap(True)
        box.addWidget(self.event_list)

    def scan_page(self, box):
        note = QLabel("Ищет вирусы, подменённые системные файлы, подозрительный автозапуск и слабые "
                      "настройки. Ничего не удаляет и не меняет.", objectName="muted", wordWrap=True)
        box.addWidget(note)
        row = QHBoxLayout()
        self.scan_scope = QComboBox()
        self.scan_scope.addItems(["Быстрая, до 5 минут: загрузки, автозапуск, временные папки",
                                  "Вся домашняя папка (в первый раз долго)", "Выбрать папку…"])
        self.scan_button = QPushButton("Начать проверку")
        self.scan_button.clicked.connect(self.toggle_scan)
        row.addWidget(self.scan_scope, 1)
        row.addWidget(self.scan_button)
        box.addLayout(row)
        self.scan_status = QLabel("Проверка ещё не запускалась", objectName="muted", wordWrap=True)
        self.scan_status.setMinimumWidth(1)  # длинный путь не должен растягивать окно
        box.addWidget(self.scan_status)
        self.scan_list = QListWidget(wordWrap=True, spacing=4)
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

    def toggle_scan(self):
        if self.scan:
            self.scan_button.setEnabled(False)
            self.scan_status.setText("Останавливаю…")
            self.scan.scanner.cancel()
            return
        targets = self.scan_targets()
        if targets is None:
            return
        self.scan_list.clear()
        self.scan_counts = {"info": 0, "warn": 0, "critical": 0}
        self.scan_scope.setEnabled(False)
        self.scan_button.setText("Остановить")
        self.scan = ScanWorker(targets, self.scan_scope.currentIndex() == 0,
                               self.store.scan_cache_path)
        self.scan.progress.connect(self.scan_status.setText)
        self.scan.found.connect(self.scan_found)
        self.scan.ended.connect(self.scan_ended)
        self.scan.start()

    def scan_found(self, finding):
        self.scan_counts[finding.level] += 1
        item = QListWidgetItem(f"●  {finding.title}" + (f"\n     {finding.advice}" if finding.advice else ""))
        item.setForeground(QColor(COLORS[finding.level]))
        order = ["critical", "warn", "info"]  # самое важное сверху
        place = sum(self.scan_counts[level] for level in order[:order.index(finding.level) + 1]) - 1
        self.scan_list.insertItem(place, item)
        if finding.level != "info":
            self.record(Event(time.time(), finding.level, "Проверка", finding.title))

    def scan_ended(self, complete):
        self.scan.wait()
        remaining = self.scan.scanner.remaining
        self.scan = None
        self.scan_scope.setEnabled(True)
        self.scan_button.setEnabled(True)
        self.scan_button.setText("Начать проверку")
        critical, warn = self.scan_counts["critical"], self.scan_counts["warn"]
        result = (f"Опасных находок: {critical}, предупреждений: {warn}" if critical or warn
                  else "Ничего подозрительного не найдено")
        if remaining:
            result += f". Не успел проверить файлов: {remaining}, запусти ещё раз, чтобы продолжить"
        self.scan_status.setText(("Проверка завершена. " if complete else "Проверка остановлена. ") + result)
        if complete and self.config["notify"]:
            notify(f"Проверка завершена. {result}.")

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

    def record(self, event):
        self.store.add_event(event)
        self.add_event(event)

    def stop_threads(self):
        if self.scan:
            self.scan.stop()
        self.guard.stop()
        self.worker.stop()

    def settings(self, box):
        for key, title, low, high in (("cpu_limit", "Порог CPU, %", 50, 100),
                                      ("ram_limit", "Порог памяти, %", 50, 100),
                                      ("disk_limit", "Порог диска, %", 50, 100),
                                      ("proc_limit", "Порог процесса, % ядра", 50, 100),
                                      ("sustain", "Сколько секунд терпеть", 3, 60),
                                      ("login_limit", "Неудачных входов в минуту", 3, 20)):
            label = QLabel(f"{title}: {self.config[key]}")
            slider = QSlider(Qt.Horizontal, minimum=low, maximum=high, value=self.config[key])
            slider.valueChanged.connect(
                lambda value, k=key, t=title, l=label: (self.config.__setitem__(k, value),
                                                        l.setText(f"{t}: {value}")))
            box.addWidget(label)
            box.addWidget(slider)
        self.notify_box = QCheckBox("Уведомления на рабочий стол", checked=self.config["notify"])
        self.notify_box.toggled.connect(lambda on: self.config.__setitem__("notify", on))
        self.background_box = QCheckBox("Продолжать наблюдение после закрытия окна",
                                        checked=self.config["background"])
        self.background_box.toggled.connect(
            lambda on: self.config.__setitem__("background", on))
        self.guard_box = QCheckBox("Проверять новые файлы в загрузках на вирусы",
                                   checked=self.config["guard"])
        self.guard_box.toggled.connect(lambda on: self.config.__setitem__("guard", on))
        self.autostart_box = QCheckBox("Запускать при входе в систему",
                                       checked=autostart.enabled())
        for checkbox in (self.notify_box, self.guard_box, self.background_box, self.autostart_box):
            box.addWidget(checkbox)
        box.addWidget(QLabel("Отслеживаемые файлы и папки, по одному в строке"))
        self.watch = QPlainTextEdit("\n".join(self.config["watch"]))
        box.addWidget(self.watch, 1)
        self.save_button = QPushButton("Сохранить")
        self.save_button.clicked.connect(self.save)
        box.addWidget(self.save_button)

    def help_page(self, box):
        label = QLabel(HELP, wordWrap=True, alignment=Qt.AlignTop)
        box.addWidget(label, 1)

    def save(self):
        watch = [line.strip() for line in self.watch.toPlainText().splitlines() if line.strip()]
        if watch != self.config["watch"]:
            self.config["watch"] = watch  # монитор сам примет новый список за образец
        try:
            config_module.save(self.config)
            if self.autostart_box.isChecked() != autostart.enabled():
                autostart.set_enabled(self.autostart_box.isChecked())
            self.save_button.setText("Сохранено ✓")
        except OSError as error:
            self.save_button.setText(f"Не удалось сохранить: {error.strerror}")
        QTimer.singleShot(2000, lambda: self.save_button.setText("Сохранить"))

    def refresh(self, data, events):
        for event in events:
            self.add_event(event)
        self.announce([e for e in events if e.level != "info"])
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
        stamp = time.strftime("%d.%m %H:%M:%S", time.localtime(event.time))
        item = QListWidgetItem(f"●  {stamp}   {event.category}: {event.text}")
        item.setForeground(QColor(COLORS[event.level]))
        item.setData(Qt.UserRole, event.category)
        self.event_list.insertItem(0, item)
        item.setHidden(self.filter.currentText() not in ("Все", event.category))
        while self.event_list.count() > 500:
            self.event_list.takeItem(500)

    def announce(self, events):
        if not events:
            return
        if self.pages.currentIndex() != 3 or not self.isVisible():
            self.nav.button(3).setText("События  ●")
        if self.config["notify"]:
            for event in events[:3]:
                notify(event.text)
            if len(events) > 3:  # обновление системы не должно завалить рабочий стол
                notify(f"И ещё предупреждений: {len(events) - 3}. Смотри раздел «События».")

    def clear_events(self):
        self.event_list.clear()
        self.store.clear_events()

    def apply_filter(self, category):
        for i in range(self.event_list.count()):
            item = self.event_list.item(i)
            item.setHidden(category not in ("Все", item.data(Qt.UserRole)))

    def make_tray(self):
        icon = QIcon.fromTheme("security-high", self.style().standardIcon(QStyle.SP_ComputerIcon))
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self, toolTip="SysGuard")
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
        if self.pages.currentIndex() == 3:
            self.nav.button(3).setText("События")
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
    window.nav.idClicked.connect(
        lambda i: window.nav.button(3).setText("События") if i == 3 else None)
    app.commitDataRequest.connect(lambda _: setattr(window, "quitting", True))
    app.aboutToQuit.connect(window.stop_threads)
    if "--hidden" not in sys.argv:
        window.show()
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda *_: window.quit())
    sys.exit(app.exec())
