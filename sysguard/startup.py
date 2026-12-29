"""Что запускается при входе пользователя, с возможностью отключить."""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import autostart
from .files import write_atomic

CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
DESKTOP, SERVICES = CONFIG / "autostart", CONFIG / "systemd" / "user"
UNITS = (".service", ".timer", ".socket", ".path")


class StartupError(Exception):
    """Сообщение для пользователя."""


@dataclass
class Entry:
    name: str
    command: str
    path: str
    enabled: bool
    kind: str      # desktop или service


def fields(text: str, section: str) -> dict:
    """Ключи одного раздела файла .desktop или службы."""
    result, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == f"[{section}]"
        elif inside and "=" in line and not line.startswith(("#", ";")):
            key, _, value = line.partition("=")
            result.setdefault(key.strip(), value.strip())
    return result


def _text(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")[:100_000]
    except OSError:
        return ""


def _desktop(path: Path) -> Entry:
    data = fields(_text(path), "Desktop Entry")
    enabled = data.get("Hidden", "").lower() != "true" and \
        data.get("X-GNOME-Autostart-enabled", "").lower() != "false"
    return Entry(data.get("Name[ru]") or data.get("Name") or path.stem, data.get("Exec", ""), str(path),
                 enabled, "desktop")


def _service(path: Path, enabled: bool) -> Entry:
    text = _text(path)
    command = fields(text, "Service").get("ExecStart", "")
    return Entry(fields(text, "Unit").get("Description") or path.name, command, str(path), enabled, "service")


def is_own(path: str) -> bool:
    """Наша запись, и в ней ничего не подменили."""
    return Path(path) == autostart.PATH and _text(path) == autostart.content()


def entries(desktop: Path = DESKTOP, services: Path = SERVICES) -> list[Entry]:
    result = [_desktop(path) for path in sorted(desktop.glob("*.desktop")) if not is_own(str(path))]
    wanted = {path.name: path for path in sorted(services.glob("*.wants/*")) if path.suffix in UNITS}
    result += [_service(path, True) for path in wanted.values()]
    result += [_service(path, False) for path in sorted(services.glob("*"))
               if path.suffix in UNITS and path.name not in wanted and path.is_file()]
    return sorted(result, key=lambda e: (not e.enabled, e.name.lower()))


def describe_new(path: str) -> str | None:
    """Имя, если файл добавляет программу в автозапуск пользователя."""
    target = Path(path)
    if target.parent == DESKTOP and target.suffix == ".desktop":
        name = _desktop(target).name
    elif target.parent.parent == SERVICES and target.parent.suffix == ".wants":
        name = _service(target, True).name
    else:
        return None
    return re.sub(r"[/\s«»]+", " ", name).strip()[:60] or target.stem


def switch(entry: Entry, on: bool) -> None:
    if entry.kind == "service":
        action = ["enable"] if on else ["disable", "--now"]
        try:
            done = subprocess.run(["systemctl", "--user", *action, "--", os.path.basename(entry.path)],
                                  capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise StartupError(f"Не удалось: {error}") from None
        if done.returncode:
            raise StartupError(done.stderr.strip()[:300] or "systemctl сообщил об ошибке")
        return
    try:
        text = Path(entry.path).read_text(encoding="utf-8")
        write_atomic(Path(entry.path), set_hidden(text, not on))
    except (OSError, UnicodeDecodeError) as error:
        raise StartupError(f"Не удалось изменить файл: {error}") from None


def set_hidden(text: str, hidden: bool) -> str:
    """Стандартная отметка «не запускать», которую понимают все рабочие столы."""
    lines, inside = [], False
    for line in text.splitlines():
        if line.strip().startswith("["):
            inside = line.strip() == "[Desktop Entry]"
            lines.append(line)
            if inside and hidden:
                lines.append("Hidden=true")
        elif not (inside and re.match(r"\s*(Hidden|X-GNOME-Autostart-enabled)\s*=", line)):
            lines.append(line)
    return "\n".join(lines) + "\n"
