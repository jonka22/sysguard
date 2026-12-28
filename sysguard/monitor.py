"""Сбор данных и правила предупреждений. Не зависит от интерфейса."""

import os
import re
import stat
import time
from collections import defaultdict, deque
from dataclasses import dataclass

import psutil

FAILED_LOGIN = re.compile(r"Failed \S+ for (?:invalid user )?.* from (\S+) port \d+")
MAX_FILES = 2000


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


def snapshot(paths: list[str]) -> dict:
    """Метаданные файлов. Содержимое не читается."""
    result = {}

    def add(path):
        try:
            info = os.lstat(path)
        except OSError:
            return
        if not stat.S_ISDIR(info.st_mode):
            result[path] = (info.st_mtime_ns, info.st_size, info.st_mode)

    for raw in paths:
        path = os.path.expanduser(raw)
        if os.path.isdir(path):
            for root, _, files in os.walk(path):
                for name in files:
                    if len(result) >= MAX_FILES:
                        return result
                    add(os.path.join(root, name))
        else:
            add(path)
    return result


def diff(old: dict, new: dict) -> list[tuple[str, str]]:
    changes = [("создан", p) for p in new.keys() - old.keys()]
    changes += [("удалён", p) for p in old.keys() - new.keys()]
    changes += [("изменён", p) for p in old.keys() & new.keys() if old[p] != new[p]]
    return sorted(changes, key=lambda c: c[1])


def listening_ports() -> dict:
    """{(адрес, порт): имя процесса}"""
    ports = {}
    for conn in psutil.net_connections(kind="tcp"):
        if conn.status != psutil.CONN_LISTEN:
            continue
        name = "неизвестно"
        if conn.pid:
            try:
                name = psutil.Process(conn.pid).name()
            except psutil.Error:
                pass
        ports[(conn.laddr.ip, conn.laddr.port)] = name
    return ports


class Monitor:
    def __init__(self, config: dict):
        self.config = config
        self.events = deque(maxlen=500)
        self.sustain = Sustain()
        self.files = None
        self.ports = None
        self.failures = defaultdict(deque)
        self.flagged = set()
        self._new = []
        self._last_files = 0.0
        psutil.cpu_percent()

    def emit(self, level: str, category: str, text: str, now: float | None = None):
        event = Event(now or time.time(), level, category, text)
        self.events.append(event)
        self._new.append(event)

    def take_new(self) -> list[Event]:
        new, self._new = self._new, []
        return new

    def check_resources(self, cpu: float, ram: float, procs: list[dict], now: float):
        seconds = self.config["sustain"]
        for key, value, limit, title in (("cpu", cpu, self.config["cpu_limit"], "Процессор"),
                                         ("ram", ram, self.config["ram_limit"], "Память")):
            if self.sustain.check(key, value >= limit, now, seconds):
                self.emit("warn", "Ресурсы", f"{title}: загрузка {value:.0f}%", now)
        alive = set()
        for p in procs:
            key = ("proc", p["pid"])
            alive.add(key)
            if self.sustain.check(key, p["cpu"] >= self.config["proc_limit"], now, seconds):
                self.emit("warn", "Ресурсы",
                          f"Процесс {p['name']} (PID {p['pid']}) грузит CPU: {p['cpu']:.0f}%", now)
        for key in [k for k in self.sustain.since if isinstance(k, tuple) and k not in alive]:
            self.sustain.check(key, False, now, seconds)

    def check_files(self, current: dict, now: float):
        if self.files is not None:
            for kind, path in diff(self.files, current)[:50]:
                level = "critical" if "/.ssh/" in path or path.startswith("/etc/") else "warn"
                self.emit(level, "Файлы", f"Файл {kind}: {path}", now)
        self.files = current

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
        for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent"]):
            info = proc.info
            procs.append({"pid": info["pid"], "name": info["name"] or "?",
                          "user": info["username"] or "?",
                          "cpu": info["cpu_percent"] or 0.0, "ram": info["memory_percent"] or 0.0})
        cpu = psutil.cpu_percent()
        ram = psutil.virtual_memory().percent
        self.check_resources(cpu, ram, procs, now)
        try:
            self.check_ports(listening_ports(), now)
        except psutil.AccessDenied:
            pass
        if now - self._last_files >= 3:
            self._last_files = now
            self.check_files(snapshot(self.config["watch"]), now)
        procs.sort(key=lambda p: p["cpu"], reverse=True)
        return {"cpu": cpu, "ram": ram, "disk": psutil.disk_usage("/").percent,
                "procs": procs[:100], "ports": dict(self.ports or {}),
                "files": len(self.files or {})}
