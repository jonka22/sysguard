"""Файлы VRM-моделей для объёмного персонажа."""

import json
import os
import shutil
import struct
from pathlib import Path

FOLDER = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "sysguard" / "models"
LIMIT = 200 * 2 ** 20        # байт
# Лежит, пока модель запускается. Если остался с прошлого раза, запуск уронил программу.
MARK = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "sysguard" / "mascot3d_starting"


class Guard:
    """Защита от повторных падений. Метку, которую оставил этот же запуск, за сбой не считает."""

    crashed = None

    @classmethod
    def begin(cls) -> bool:
        """False, если в прошлый раз 3D уронило программу."""
        if cls.crashed is None:
            cls.crashed = MARK.exists()
        if not cls.crashed:
            MARK.parent.mkdir(parents=True, exist_ok=True)
            MARK.touch()
        return not cls.crashed

    @classmethod
    def end(cls):
        cls.crashed = False
        try:
            MARK.unlink(missing_ok=True)
        except OSError:
            pass


def about(path) -> dict | None:
    """Имя и автор из файла модели или None, если это не VRM."""
    try:
        if os.path.getsize(path) > LIMIT:
            return None
        with open(path, "rb") as file:
            magic, _, _, size, kind = struct.unpack("<4sIII4s", file.read(20))
            if magic != b"glTF" or kind != b"JSON" or size > 50 * 2 ** 20:
                return None
            tree = json.loads(file.read(size))
        extensions = tree["extensions"]
        meta = (extensions.get("VRMC_vrm") or extensions["VRM"]).get("meta") or {}
        authors = meta.get("authors") or [meta.get("author") or ""]
        return {"name": str(meta.get("name") or meta.get("title") or Path(path).stem)[:40],
                "author": ", ".join(map(str, authors))[:80]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, struct.error):
        return None


def found(folder: Path = FOLDER) -> dict:
    """{путь: сведения} для всех моделей в папке."""
    result = {str(path): about(path) for path in sorted(folder.glob("*.vrm"))}
    return {path: info for path, info in result.items() if info}


def add(path, folder: Path = FOLDER) -> str:
    """Копирует модель в папку программы, чтобы она не пропала из загрузок."""
    folder.mkdir(parents=True, exist_ok=True)
    source, number = Path(path), 2
    target = folder / f"{source.stem}.vrm"
    while target.exists() and not target.samefile(source) and target.read_bytes() != source.read_bytes():
        target, number = folder / f"{source.stem} {number}.vrm", number + 1
    if not target.exists():
        shutil.copyfile(source, target)
    return str(target)


def chosen(path: str) -> str:
    """Выбранная модель, а если её нет, первая из папки."""
    if path and about(path):
        return path
    return next(iter(found()), "")
