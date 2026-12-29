"""Надёжная запись файлов."""

import os
from pathlib import Path


def write_atomic(path: Path, text: str) -> None:
    """Пишет через временный файл: при сбое старая версия остаётся целой."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + ".tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(fd, "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(temp, path)
