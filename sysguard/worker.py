"""Фоновый поток, чтобы интерфейс не подтормаживал."""

import grp
import os
import queue
import shutil
import subprocess
import threading
import time

from PySide6.QtCore import QThread, Signal

from . import diskuse
from .monitor import Monitor
from .scanner import Cancelled, Scanner


class LoginReader:
    """Читает новые записи sshd из журнала systemd."""

    def __init__(self):
        self.lines = queue.Queue()
        self.process = None
        if not shutil.which("journalctl"):
            self.status = "Недоступно: нет journalctl."
            return
        self.process = subprocess.Popen(
            ["journalctl", "-f", "-n", "0", "-o", "cat", "_COMM=sshd", "_COMM=sshd-session"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        threading.Thread(target=self._read, daemon=True).start()
        groups = set()
        for gid in os.getgroups():
            try:
                groups.add(grp.getgrgid(gid).gr_name)
            except KeyError:
                pass
        full = os.geteuid() == 0 or groups & {"wheel", "adm", "systemd-journal"}
        self.status = ("Слежу за входами по SSH." if full else
                       "Нет прав на системный журнал: добавь себя в группу systemd-journal.")

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line)

    def stop(self):
        if self.process:
            self.process.terminate()


class Worker(QThread):
    updated = Signal(dict, list)

    def __init__(self, config: dict, store=None, history=None):
        super().__init__()
        self.monitor = Monitor(config, store, history)
        self.logins = LoginReader()
        self._stop = threading.Event()

    def run(self):
        last_error = None
        while not self._stop.is_set():
            try:
                while not self.logins.lines.empty():
                    self.monitor.check_login(self.logins.lines.get(), time.time())
                data = self.monitor.tick()
                last_error = None
            except Exception as error:  # монитор не должен молча умирать
                if str(error) != last_error:  # одна и та же ошибка не должна заспамить
                    last_error = str(error)
                    self.monitor.emit("warn", "Ресурсы", f"Ошибка монитора: {error}")
                data = {}
            self.updated.emit(data, self.monitor.take_new())
            self._stop.wait(1.5)
        if self.monitor.history:
            self.monitor.history.flush()

    def stop(self):
        self._stop.set()
        self.wait(5000)
        self.logins.stop()


class ScanWorker(QThread):
    progress = Signal(str, str)
    amount = Signal(int, int, int)
    found = Signal(object)
    ended = Signal(bool)  # True, если проверка дошла до конца

    def __init__(self, targets: list[str], quick: bool, cache_path, ignored=(), skip=None):
        super().__init__()
        self.scanner = Scanner(targets, lambda text, detail="": self.progress.emit(text, detail), quick,
                               cache_path, ignored, skip, self.amount.emit)

    def run(self):
        try:
            for finding in self.scanner.run():
                self.found.emit(finding)
        except Cancelled:
            self.ended.emit(False)
        else:
            self.ended.emit(True)

    def stop(self):
        self.scanner.cancel()
        self.wait(5000)


class DiskWorker(QThread):
    progress = Signal(int)
    ended = Signal(object)   # Usage или None

    def __init__(self, folder: str):
        super().__init__()
        self.folder = folder
        self.cancelled = threading.Event()

    def run(self):
        try:
            self.ended.emit(diskuse.measure(self.folder, self.cancelled, self.progress.emit))
        except (diskuse.Cancelled, OSError):
            self.ended.emit(None)

    def stop(self):
        self.cancelled.set()
        self.wait(5000)
