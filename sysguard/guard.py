"""Проверка новых файлов в загрузках сразу после скачивания."""

import os
import shutil
import stat
import threading
import time

from PySide6.QtCore import QThread, Signal

from .monitor import Event
from .scanner import Cancelled, Scanner

PARTIAL = (".part", ".crdownload", ".opdownload", ".download")
STABLE = 4          # секунд без изменений, чтобы считать файл докачанным
RECENT = 3600       # столько ещё следить, не дописали ли проверенный файл
MANY = 200          # при таком числе файлов проверка идёт с ограничениями быстрой


class FolderWatch:
    """Находит новые файлы по времени изменения папок, не обходя все файлы."""

    def __init__(self, folder: str, since: float | None = None, now: float | None = None):
        """since: время прошлой работы, более новые файлы тоже считаются новыми."""
        self.folders = {}   # папка: (mtime или None, имена)
        self.pending = {}   # файл: (признаки, с какого времени не меняется)
        self.recent = {}    # проверенный файл: (ctime, до какого времени помнить)
        now = time.time() if now is None else now
        self.enter(folder, now, since)

    def enter(self, folder, now, since=None, new=False):
        """Запоминает папку со всем содержимым. new: все файлы в ней новые."""
        stack = [folder]
        while stack:
            path = stack.pop()
            if path not in self.folders:
                self.folders[path] = (None, set())
                stack += self.look(path, now, since, new)

    def look(self, folder, now, since=None, new=True):
        """Перечитывает папку, возвращает неизвестные вложенные папки."""
        try:
            modified = os.lstat(folder).st_mtime_ns  # до чтения, чтобы ничего не упустить
            entries = list(os.scandir(folder))
        except OSError:
            self.folders.pop(folder, None)
            return []
        known = self.folders[folder][1]
        inside = []
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.path not in self.folders:
                        inside.append(entry.path)
                elif entry.is_file(follow_symlinks=False) and entry.name not in known:
                    if new or (since and entry.stat(follow_symlinks=False).st_ctime > since):
                        self.pending.setdefault(entry.path, (None, now))
            except OSError:
                pass
        # Сразу после изменения метка времени может совпасть у двух правок: перечитаем ещё раз
        settled = now - modified / 1e9 > 2
        self.folders[folder] = (modified if settled else None, {e.name for e in entries})
        return inside

    def poll(self, now: float) -> list[str]:
        """Новые файлы, которые уже докачались."""
        for folder, (modified, _) in list(self.folders.items()):
            try:
                same = os.lstat(folder).st_mtime_ns == modified
            except OSError:
                self.folders.pop(folder, None)
                continue
            if not same:
                for inner in self.look(folder, now):
                    self.enter(inner, now, new=True)
        for path, (changed, until) in list(self.recent.items()):
            try:
                if os.lstat(path).st_ctime_ns != changed:
                    del self.recent[path]
                    self.pending.setdefault(path, (None, now))
                elif now > until:
                    del self.recent[path]
            except OSError:
                del self.recent[path]
        ready = []
        for path, (old, since) in list(self.pending.items()):
            try:
                info = os.lstat(path)
            except OSError:
                del self.pending[path]
                continue
            sign = (info.st_ctime_ns, info.st_size)
            if not stat.S_ISREG(info.st_mode) or path.lower().endswith(PARTIAL):
                del self.pending[path]  # докачанный файл появится под новым именем
            elif sign != old:
                self.pending[path] = (sign, now)
            elif now - since >= STABLE:
                del self.pending[path]
                self.recent[path] = (info.st_ctime_ns, now + RECENT)
                if info.st_size:
                    ready.append(path)
        return ready


class DownloadGuard(QThread):
    event = Signal(object)

    def __init__(self, folder: str, config: dict, store, busy=lambda: False):
        super().__init__()
        self.folder, self.config, self.store = folder, config, store
        self.busy = busy  # идёт ручная проверка: вторая копия баз в памяти ни к чему
        self.halt = threading.Event()
        self.scanner = None
        self.warned = set()
        self.status = ""

    def run(self):
        watch, queued, saved = None, [], 0.0
        while not self.halt.is_set():
            try:
                if not self.config["guard"]:
                    watch, queued, self.status = None, [], "проверка новых файлов выключена"
                elif not shutil.which("clamscan"):
                    watch, self.status = None, "для проверки новых файлов нужен ClamAV"
                elif not os.path.isdir(self.folder):
                    watch, self.status = None, f"нет папки {self.folder}"
                else:
                    now = time.time()
                    if watch is None:
                        watch = FolderWatch(self.folder, self.store.load_guard_time(), now)
                    self.status = f"проверяю новые файлы в {self.folder}"
                    queued += watch.poll(now)
                    if queued and not self.busy():
                        batch, queued = queued, []
                        self.check(batch)
                    if not queued and not watch.pending and now - saved > 30:
                        self.store.save_guard_time(now)
                        saved = now
            except Cancelled:
                return  # время не сохранено: файлы проверятся при следующем запуске
            except Exception as error:
                self.warn(f"Ошибка проверки загрузок: {error}")
            self.halt.wait(3)

    def check(self, paths: list[str]):
        self.scanner = Scanner(paths, quick=len(paths) > MANY, cache_path=self.store.scan_cache_path,
                               ignored=self.store.load_ignored())
        if self.halt.is_set():
            raise Cancelled
        threats = problems = 0
        for finding in self.scanner.viruses():
            if finding.level == "critical":
                threats += 1
                self.emit_event("critical", finding.title)
            elif finding.level == "warn":
                problems += 1
                self.warn(finding.title)
        done, skipped = self.scanner.checked, self.scanner.skipped
        self.scanner = None
        if skipped:
            self.emit_event("info", f"Новых файлов не проверено из-за типа или размера: {skipped}"
                            if len(paths) > 1 else f"Новый файл слишком большой для проверки: {name(paths[0])}")
        if done and not threats and not problems:
            self.emit_event("info", f"Новый файл проверен, угроз нет: {name(paths[0])}"
                            if len(paths) == 1 else f"Новых файлов проверено: {done}, угроз нет")

    def warn(self, text):
        if text not in self.warned:  # об одном и том же один раз за запуск
            self.warned.add(text)
            self.emit_event("warn", text)

    def emit_event(self, level, text):
        self.event.emit(Event(time.time(), level, "Проверка", text))

    def stop(self):
        self.halt.set()
        scanner = self.scanner
        if scanner:
            scanner.cancel()
        self.wait(5000)


def name(path: str) -> str:
    return os.path.basename(path).encode("utf-8", "replace").decode()
