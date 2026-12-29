"""Хранение истории событий и образца файлов между запусками."""

import json
import os
import sys
import threading
from dataclasses import asdict
from pathlib import Path

from .monitor import Event

DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "sysguard"
MAX_EVENTS = 500


def write_atomic(path: Path, text: str) -> None:
    """Пишет через временный файл: при сбое старая версия остаётся целой."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + ".tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(fd, "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(temp, path)


class Store:
    """Ошибки записи не должны останавливать наблюдение, поэтому идут в stderr."""

    def __init__(self, folder: Path = DIR):
        self.events_path = folder / "events.jsonl"
        self.baseline_path = folder / "baseline.json"
        self.scan_cache_path = folder / "scan_cache.db"
        self.guard_path = folder / "guard_time"
        self.state_path = folder / "state.json"
        self.ignored_path = folder / "ignored.json"
        self.quarantine_path = folder / "quarantine"
        self.history_path = folder / "history.db"
        self.lock = threading.Lock()  # пишет фоновый поток, очищает интерфейс

    def load_events(self) -> list[Event]:
        try:
            lines = self.events_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        events = []
        for line in lines:
            try:
                event = Event(**json.loads(line))
                if (isinstance(event.time, (int, float)) and isinstance(event.text, str)
                        and isinstance(event.category, str)
                        and event.level in ("info", "warn", "critical")):
                    events.append(event)
            except (ValueError, TypeError):
                pass  # оборванная или испорченная строка
        if len(lines) > MAX_EVENTS:
            text = "".join(self._line(e) for e in events[-MAX_EVENTS:])
            self._guard(lambda: write_atomic(self.events_path, text))
        return events[-MAX_EVENTS:]

    def add_event(self, event: Event) -> None:
        def write():
            self.events_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with open(self.events_path, "a", encoding="utf-8") as file:
                file.write(self._line(event))
        self._guard(write)

    def clear_events(self) -> None:
        self._guard(lambda: self.events_path.unlink(missing_ok=True))

    def load_baseline(self) -> tuple[list, dict] | None:
        """(список путей, снимок) или None, если образца ещё нет."""
        try:
            data = json.loads(self.baseline_path.read_text(encoding="utf-8"))
            return data["watch"], {path: tuple(meta) for path, meta in data["files"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def save_baseline(self, watch: list, files: dict) -> None:
        self._guard(lambda: write_atomic(self.baseline_path,
                                         json.dumps({"watch": watch, "files": files})))

    def load_state(self) -> dict:
        """seen: до какого времени всё просмотрено, resolved: тексты событий, scan: итог проверки."""
        data = self._json(self.state_path)
        return data if isinstance(data, dict) else {}

    def save_state(self, state: dict) -> None:
        self._guard(lambda: write_atomic(self.state_path, json.dumps(state, ensure_ascii=False)))

    def load_ignored(self) -> list[dict]:
        """Файлы, которые пользователь признал безопасными: threat, sha256, path."""
        data = self._json(self.ignored_path)
        return [item for item in data if isinstance(item, dict)
                and {"threat", "sha256", "path"} <= item.keys()] if isinstance(data, list) else []

    def save_ignored(self, items: list[dict]) -> None:
        self._guard(lambda: write_atomic(self.ignored_path, json.dumps(items, ensure_ascii=False)))

    @staticmethod
    def _json(path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def load_guard_time(self) -> float | None:
        try:
            return float(self.guard_path.read_text())
        except (OSError, ValueError):
            return None

    def save_guard_time(self, now: float) -> None:
        self._guard(lambda: write_atomic(self.guard_path, str(now)))

    @staticmethod
    def _line(event: Event) -> str:
        return json.dumps(asdict(event)) + "\n"

    def _guard(self, action) -> None:
        with self.lock:
            try:
                action()
            except OSError as error:
                print(f"SysGuard: не удалось записать данные: {error}", file=sys.stderr)
