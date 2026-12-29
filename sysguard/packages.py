"""Связывает изменения системных файлов с установкой пакетов (rpm)."""

import os
import re
import shutil
import subprocess
from bisect import bisect_left

LOCK = "/usr/lib/sysimage/rpm/.rpm.lock"
OWNED_WINDOW = 60   # секунд между записью файла и отметкой об установке его пакета
OTHER_WINDOW = 5    # для файлов, которые меняют скрипты пакетов, например /etc/passwd


def _rpm(*arguments) -> str:
    try:
        return subprocess.run(["rpm", *arguments], capture_output=True, text=True, errors="replace",
                              timeout=20, env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def transaction_running(lock: str = LOCK, locks: str = "/proc/locks") -> bool:
    """Идёт установка пакетов. Заблокировать этот файл может только администратор."""
    try:
        inode = os.stat(lock).st_ino
        with open(locks) as file:
            return any(re.search(rf"\bWRITE\s+\d+\s+\w+:\w+:{inode}\s", line) for line in file)
    except OSError:
        return False


class Updates:
    """Объясняет изменения. Создаётся на одну проверку: список пакетов читается один раз."""

    def __init__(self, rpm=_rpm):
        self.rpm = rpm
        self.times = None

    def explain(self, path: str, changed: float) -> tuple[str, bool] | None:
        """(пакет, подтверждено ли содержимое) или None, если с обновлением не связано."""
        for line in self.rpm("-qf", "--qf", "%{NAME} %{INSTALLTIME}\n", path).splitlines():
            match = re.fullmatch(r"(\S+) (\d+)", line)
            if match and abs(changed - int(match[2])) <= OWNED_WINDOW:
                return match[1], self.verified(match[1], path)
        if self.times is None:
            lines = self.rpm("-qa", "--qf", "%{INSTALLTIME} %{NAME}\n").splitlines()
            self.times = sorted((int(time), name) for time, _, name in
                                (line.partition(" ") for line in lines) if time.isdigit())
        place = bisect_left(self.times, (changed, ""))
        near = min(self.times[max(0, place - 1):place + 1],
                   key=lambda item: abs(item[0] - changed), default=None)
        # Совпало только время: содержимое сверить не с чем
        return (near[1], False) if near and abs(near[0] - changed) <= OTHER_WINDOW else None

    def verified(self, name: str, path: str) -> bool:
        for line in self.rpm("-V", "--nodeps", "--noscripts", name).splitlines():
            if line.endswith(f" {path}"):
                return False  # отличается от пакета или нет прав прочитать
        return True


def available() -> bool:
    return shutil.which("rpm") is not None
