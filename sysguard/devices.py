"""Подключённые флешки и внешние диски."""

import os
import re

FOLDERS = ("/run/media/", "/media/")   # сюда рабочий стол подключает съёмные диски


def mounted(table: str = "/proc/self/mounts") -> dict:
    """{папка: название}"""
    try:
        with open(table, errors="surrogateescape") as file:
            rows = [line.split() for line in file]
    except OSError:
        return {}
    result = {}
    for row in rows:
        if len(row) > 1 and row[1].startswith(FOLDERS):
            path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), row[1])
            result[path] = os.path.basename(path)
    return result


class Watch:
    """Сообщает о носителях, появившихся после запуска."""

    def __init__(self, read=mounted):
        self.read = read
        self.known = read()

    def poll(self) -> tuple[dict, set]:
        """(новые, отключённые папки)"""
        now = self.read()
        new = {path: name for path, name in now.items() if path not in self.known}
        gone = self.known.keys() - now.keys()
        self.known = now
        return new, gone
