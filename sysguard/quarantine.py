"""Карантин: опасный файл лежит отдельно, без прав на чтение и запуск, и его можно вернуть."""

import json
import os
import shutil
import stat
import time
import uuid
from pathlib import Path

from .scanner import digest
from .store import write_atomic


class QuarantineError(Exception):
    """Сообщение для пользователя."""


class Quarantine:
    def __init__(self, folder: Path):
        self.folder = folder
        self.index = folder / "index.json"

    def items(self) -> list[dict]:
        """Новые первыми. Записи без файла не показываются."""
        return [item for item in reversed(self._read()) if os.path.lexists(self._file(item))]

    def add(self, path: str, threat: str) -> dict:
        try:
            info = os.lstat(path)
        except OSError:
            raise QuarantineError("Файла уже нет на месте.") from None
        if not stat.S_ISREG(info.st_mode):
            raise QuarantineError("Это не обычный файл, в карантин его не убрать.")
        item = {"id": uuid.uuid4().hex, "path": os.fsencode(path).hex(), "threat": threat,
                "sha256": digest(path), "mode": stat.S_IMODE(info.st_mode), "size": info.st_size,
                "time": time.time()}
        try:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._write(self._read() + [item])  # сначала запись: иначе при сбое файл потерялся бы
        except OSError as error:
            raise QuarantineError(f"Карантин недоступен: {error.strerror}") from None
        target = self._file(item)
        try:
            shutil.move(path, target)
            os.chmod(target, 0)
        except OSError as error:
            if os.path.lexists(path):  # исходный файл цел, копия не нужна
                target.unlink(missing_ok=True)
                self._write([other for other in self._read() if other["id"] != item["id"]])
            raise QuarantineError(f"Не удалось переместить файл: {error.strerror}. "
                                  "Возможно, он принадлежит системе.") from None
        return item

    def restore(self, item: dict) -> str:
        """Возвращает на прежнее место, ничего не перезаписывая. Отдаёт новый путь."""
        wanted = Path(self.path(item))
        target, number = wanted, 2
        while os.path.lexists(target):
            target = wanted.with_name(f"{wanted.stem} ({number}){wanted.suffix}")
            number += 1
        source = self._file(item)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(source, 0o600)
            shutil.move(source, target)
            os.chmod(target, item["mode"])
        except OSError as error:
            if os.path.lexists(source):
                os.chmod(source, 0)
            raise QuarantineError(f"Не удалось вернуть файл: {error.strerror}") from None
        self._forget(item)
        return str(target)

    def delete(self, item: dict) -> None:
        try:
            self._file(item).unlink(missing_ok=True)
        except OSError as error:
            raise QuarantineError(f"Не удалось удалить файл: {error.strerror}") from None
        self._forget(item)

    @staticmethod
    def path(item: dict) -> str:
        return os.fsdecode(bytes.fromhex(item["path"]))

    def _file(self, item: dict) -> Path:
        return self.folder / f"{item['id']}.bin"

    def _forget(self, item):
        self._write([other for other in self._read() if other["id"] != item["id"]])

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.index.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            raise QuarantineError(f"Список карантина повреждён: {self.index}") from None
        return data

    def _write(self, items):
        write_atomic(self.index, json.dumps(items, ensure_ascii=False))
