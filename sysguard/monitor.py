"""Сбор данных и правила предупреждений. Не зависит от интерфейса."""

import os
import re
import stat
import time
from collections import defaultdict, deque
from dataclasses import dataclass

import psutil

from . import network, packages, startup

FAILED_LOGIN = re.compile(r"Failed \S+ for (?:invalid user )?.* from (\S+) port \d+")
MAX_FILES = 2000   # на каждую отслеживаемую папку
OFFLINE = " (пока SysGuard был закрыт)"
UPDATE_WAIT = 900  # секунд ждать конца установки пакетов
MAX_CHANGES = 50   # событий о файлах за одну проверку


@dataclass
class Event:
    time: float
    level: str      # info, warn, critical
    category: str   # Ресурсы, Файлы, Сеть, Входы
    text: str


class Sustain:
    """Срабатывает один раз, когда условие держится дольше заданного времени."""

    def __init__(self):
        self.since = {}
        self.fired = set()

    def check(self, key, active: bool, now: float, seconds: float) -> bool:
        if not active:
            self.since.pop(key, None)
            self.fired.discard(key)
            return False
        start = self.since.setdefault(key, now)
        if key not in self.fired and now - start >= seconds:
            self.fired.add(key)
            return True
        return False


def snapshot(paths: list[str]) -> tuple[dict, list[str]]:
    """Метаданные файлов и список папок, не поместившихся в лимит. Содержимое не читается."""
    result = {}
    truncated = []

    def add(path, folder=False):
        try:
            info = os.lstat(path)
        except OSError:
            return
        if folder or not stat.S_ISDIR(info.st_mode):
            # ctime нельзя подделать через touch, поэтому подмена видна и при старом mtime
            result[path] = (info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_mode,
                            info.st_uid, info.st_gid, info.st_ino)

    def scan(top):
        count = 0
        # В папку без прав не заглянуть, но её собственные метаданные доступны
        for root, folders, files in os.walk(top, onerror=lambda e: add(e.filename, folder=True)):
            folders.sort()
            links = [f for f in folders if os.path.islink(os.path.join(root, f))]
            for name in sorted(files + links):
                if count >= MAX_FILES:
                    truncated.append(top)
                    return
                add(os.path.join(root, name))
                count += 1

    for raw in paths:
        path = os.path.expanduser(raw)
        if os.path.isdir(path):
            scan(path)
        else:
            add(path)
    return result, truncated


def diff(old: dict, new: dict) -> list[tuple[str, str]]:
    changes = [("создан", p) for p in new.keys() - old.keys()]
    changes += [("удалён", p) for p in old.keys() - new.keys()]
    changes += [("изменён", p) for p in old.keys() & new.keys() if old[p] != new[p]]
    return sorted(changes, key=lambda c: c[1])


def network_bytes() -> tuple[int, int]:
    """(принято, отправлено) физическими картами: иначе VPN и docker посчитались бы дважды."""
    cards = psutil.net_io_counters(pernic=True)
    cards.pop("lo", None)
    physical = [c for name, c in cards.items() if os.path.exists(f"/sys/class/net/{name}/device")]
    used = physical or list(cards.values())
    return sum(c.bytes_recv for c in used), sum(c.bytes_sent for c in used)


class Monitor:
    def __init__(self, config: dict, store=None, history=None):
        self.config = config
        self.store = store
        self.history = history
        self.sustain = Sustain()
        self.watch, self.files = (store and store.load_baseline()) or (None, None)
        self.offline = self.files is not None  # первая проверка сравнивает с прошлым запуском
        self.expected = set()  # файлы, которые сейчас меняет сам SysGuard по команде пользователя
        self.truncated = set()
        self.ports = None
        self.talks = {}
        self.traffic = None
        self.failures = defaultdict(deque)
        self.flagged = set()
        self._new = []
        self._last_files = 0.0
        self._update_since = None
        self.updates = packages.Updates if packages.available() else None
        psutil.cpu_percent()

    def emit(self, level: str, category: str, text: str, now: float | None = None):
        event = Event(now or time.time(), level, category, text)
        self._new.append(event)
        if self.store:
            self.store.add_event(event)

    def take_new(self) -> list[Event]:
        new, self._new = self._new, []
        return new

    def check_resources(self, cpu: float, ram: float, procs: list[dict], now: float,
                        disk: float = 0.0):
        seconds = self.config["sustain"]
        for key, value, limit, title in (("cpu", cpu, self.config["cpu_limit"], "Процессор"),
                                         ("ram", ram, self.config["ram_limit"], "Память")):
            if self.sustain.check(key, value >= limit, now, seconds):
                self.emit("warn", "Ресурсы", f"{title}: загрузка {value:.0f}%", now)
        if self.sustain.check("disk", disk >= self.config["disk_limit"], now, seconds):
            self.emit("warn", "Ресурсы", f"Диск заполнен на {disk:.0f}%", now)
        alive = set()
        for p in procs:
            key = ("proc", p["pid"])
            alive.add(key)
            if self.sustain.check(key, p["cpu"] >= self.config["proc_limit"]
                                  and not p.get("own"), now, seconds):
                self.emit("warn", "Ресурсы",
                          f"Процесс {p['name']} (PID {p['pid']}) грузит CPU: {p['cpu']:.0f}%", now)
        for key in [k for k in self.sustain.since if isinstance(k, tuple) and k not in alive]:
            self.sustain.check(key, False, now, seconds)

    def check_files(self, current: dict, now: float, watch: list | None = None):
        # Снимок по другому списку сравнивать нельзя: он становится новым образцом
        if self.files is not None and watch == self.watch:
            changes = diff(self.files, current)
            expected = {path for _, path in changes if path in self.expected}
            self.expected -= expected
            changes = [change for change in changes if change[1] not in expected]
            note = OFFLINE if self.offline else ""
            updates = self.updates() if self.updates else None
            for kind, path in changes[:MAX_CHANGES]:
                level = "critical" if "/.ssh/" in path or path.startswith("/etc/") else "warn"
                reason = None
                name = startup.describe_new(path) if kind == "создан" else None
                if updates and path in current and path.startswith("/etc/"):
                    reason = updates.explain(path, current[path][1] / 1e9)
                if reason:
                    package, verified = reason
                    level = "info" if verified else "warn"
                    text = (f"Файл {kind}{note} обновлением пакета {package}: {path}" if verified else
                            f"Файл {kind}{note} во время установки пакета {package}: {path}")
                elif name:
                    own = startup.is_own(path)
                    level = "info" if own else "warn"
                    text = f"Новая программа в автозапуске «{name}»{note}: {path}"
                else:
                    text = f"Файл {kind}{note}: {path}"
                self.emit(level, "Файлы", text, now)
            if len(changes) > MAX_CHANGES:
                self.emit("warn", "Файлы",
                          f"И ещё изменений в файлах{note}: {len(changes) - MAX_CHANGES}", now)
        changed = current != self.files or watch != self.watch
        self.files, self.watch, self.offline = current, watch, False
        if changed and self.store:
            self.store.save_baseline(watch, current)

    def updating(self, now: float) -> bool:
        """Пока ставятся пакеты, причину изменений не узнать: проверка файлов откладывается."""
        if not self.updates or not packages.transaction_running():
            self._update_since = None
            return False
        self._update_since = self._update_since or now
        return now - self._update_since < UPDATE_WAIT

    def check_truncated(self, folders: list[str], now: float):
        for folder in sorted(set(folders) - self.truncated):
            self.emit("warn", "Файлы", f"Папка слишком большая, слежу только за первыми "
                                       f"{MAX_FILES} файлами: {folder}", now)
        self.truncated = set(folders)

    def speed(self, total: tuple[int, int], now: float) -> tuple[float, float]:
        """Байт в секунду (приём, отправка) с прошлого вызова."""
        old, self.traffic = self.traffic, (now, total)
        if old is None or now <= old[0]:
            return 0.0, 0.0
        # Счётчик уменьшается, если карту отключили
        return tuple(max(0.0, (new - was) / (now - old[0])) for new, was in zip(total, old[1]))

    def check_ports(self, current: dict, now: float):
        if self.ports is not None:
            for ip, port in sorted(current.keys() - self.ports.keys()):
                local = ip.startswith("127.") or ip == "::1"
                self.emit("info" if local else "warn", "Сеть",
                          f"Открыт порт {port} на {ip} ({current[(ip, port)]})", now)
            for ip, port in sorted(self.ports.keys() - current.keys()):
                self.emit("info", "Сеть", f"Закрыт порт {port} на {ip}", now)
        self.ports = current

    def check_login(self, line: str, now: float):
        match = FAILED_LOGIN.search(line)
        if not match:
            return
        address = match.group(1)
        times = self.failures[address]
        times.append(now)
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) < self.config["login_limit"]:
            self.flagged.discard(address)
        elif address not in self.flagged:
            self.flagged.add(address)
            self.emit("critical", "Входы", f"Подбор пароля по SSH с адреса {address}", now)

    def tick(self) -> dict:
        now = time.time()
        procs = []
        for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent",
                                         "memory_info", "create_time", "ppid"]):
            info = proc.info
            procs.append({"pid": info["pid"], "created": info["create_time"],
                          "kernel": 2 in (info["pid"], info["ppid"]),
                          "own": os.getpid() in (info["pid"], info["ppid"]),
                          "name": info["name"] or "?", "user": info["username"] or "?",
                          "cpu": info["cpu_percent"] or 0.0,
                          "rss": info["memory_info"].rss if info["memory_info"] else 0})
        cpu = psutil.cpu_percent()
        disk = psutil.disk_usage("/").percent
        ram = psutil.virtual_memory().percent
        own = sum(p["cpu"] for p in procs if p["own"]) / (os.cpu_count() or 1)
        self.check_resources(max(0.0, cpu - own), ram, procs, now, disk)
        if self.history and self.config["history"]:
            self.history.add(now, cpu, ram, procs)
        try:
            ports, self.talks = network.read()
            self.check_ports(ports, now)
        except psutil.AccessDenied:
            pass
        if now - self._last_files >= 3 and not self.updating(now):
            self._last_files = now
            watch = list(self.config["watch"])  # интерфейс может сменить список во время обхода
            files, truncated = snapshot(watch)
            self.check_files(files, now, watch)
            self.check_truncated(truncated, now)
        down, up = self.speed(network_bytes(), now)
        return {"cpu": cpu, "ram": ram, "disk": disk, "down": down, "up": up,
                "procs": procs, "ports": dict(self.ports or {}), "talks": self.talks,
                "files": len(self.files or {})}
