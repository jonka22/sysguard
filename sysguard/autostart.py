"""Автозапуск при входе в систему через ~/.config/autostart."""

import os
import sys
from pathlib import Path

from .files import write_atomic

PATH = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "sysguard.desktop"
PROJECT = Path(__file__).resolve().parent.parent


def enabled(path: Path = PATH) -> bool:
    return path.exists()


def set_enabled(on: bool, path: Path = PATH) -> None:
    if not on:
        path.unlink(missing_ok=True)
        return
    write_atomic(path, content())


def content() -> str:
    return ("[Desktop Entry]\nType=Application\nName=SysGuard\n"
            "Comment=Монитор системы в реальном времени\n"
            f'Exec="{sys.executable}" -m sysguard --hidden\nPath={PROJECT}\n'
            "Icon=security-high\nTerminal=false\n")
