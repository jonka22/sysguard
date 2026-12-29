"""Что занимает место в папке. Только считает, ничего не удаляет."""

import heapq
import os
import stat
import threading
from dataclasses import dataclass, field

BIG = 100   # сколько самых больших файлов помнить


class Cancelled(Exception):
    pass


@dataclass
class Usage:
    root: str
    folders: dict = field(default_factory=dict)    # папка: размер со всем содержимым
    children: dict = field(default_factory=dict)   # папка: вложенные папки
    loose: dict = field(default_factory=dict)      # папка: размер файлов прямо в ней
    files: list = field(default_factory=list)      # [(размер, путь)], большие первыми
    count: int = 0
    unread: int = 0

    def inside(self, folder: str) -> list[tuple]:
        """[(размер, путь или None для файлов самой папки)]"""
        result = [(self.folders[path], path) for path in self.children.get(folder, ())]
        if self.loose.get(folder):
            result.append((self.loose[folder], None))
        return sorted(result, key=lambda item: item[0], reverse=True)


def measure(root: str, cancelled: threading.Event | None = None, progress=lambda count: None) -> Usage:
    """Место на диске, а не длина файлов. Другие диски и повторные жёсткие ссылки не считаются."""
    usage = Usage(root)
    device, linked, biggest, order = os.lstat(root).st_dev, set(), [], []
    stack = [root]
    while stack:
        folder = stack.pop()
        if cancelled and cancelled.is_set():
            raise Cancelled
        order.append(folder)
        size, inner = 0, []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        usage.unread += 1
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if info.st_dev == device:
                            inner.append(entry.path)
                        continue
                    if info.st_nlink > 1:
                        if info.st_ino in linked:
                            continue
                        linked.add(info.st_ino)
                    taken = info.st_blocks * 512
                    size += taken
                    usage.count += 1
                    if len(biggest) < BIG:
                        heapq.heappush(biggest, (taken, entry.path))
                    elif taken > biggest[0][0]:
                        heapq.heapreplace(biggest, (taken, entry.path))
                    if usage.count % 5000 == 0:
                        progress(usage.count)
        except OSError:
            usage.unread += 1
        usage.children[folder], usage.loose[folder], usage.folders[folder] = inner, size, size
        stack += inner
    for folder in reversed(order[1:]):   # вложенные раньше внешних
        usage.folders[os.path.dirname(folder)] += usage.folders[folder]
    usage.files = sorted(biggest, reverse=True)
    return usage
