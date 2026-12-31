import json
import os
from pathlib import Path

from .files import write_atomic

PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "sysguard" / "config.json"

DEFAULTS = {
    "cpu_limit": 90,      # % всей системы
    "ram_limit": 90,      # %
    "disk_limit": 90,     # %
    "proc_limit": 90,     # % одного ядра
    "sustain": 10,        # секунд подряд до предупреждения
    "login_limit": 5,     # неудачных входов с одного адреса за минуту
    "notify": True,
    "guard": True,        # проверять новые файлы в загрузках
    "devices": True,      # предлагать проверку флешек
    "history": True,      # вести историю нагрузки
    "theme": "dark",      # dark, light, system
    "mascot": True,       # персонаж в боковом меню
    "mascot_motion": True,
    "mascot_who": "safi",  # готовый персонаж, own (из редактора), image (свои картинки) или vrm (3D)
    "mascot_model": "",   # файл VRM, пусто: первый из папки моделей
    "mascot_look": {},    # внешность из редактора
    "mascot_images": {},  # настроение: путь к картинке
    "schedule": "weekly",  # off, daily, weekly, monthly
    "background": True,   # закрытие окна не останавливает наблюдение
    "watch": ["~/.bashrc", "~/.bash_profile", "~/.profile", "~/.ssh",
              "~/.config/autostart", "~/.config/systemd/user",
              "/etc/passwd", "/etc/shadow", "/etc/sudoers", "/etc/sudoers.d", "/etc/hosts",
              "/etc/ssh", "/etc/crontab", "/etc/cron.d", "/etc/systemd/system"],
}
CHOICES = {"theme": ("dark", "light", "system"), "schedule": ("off", "daily", "weekly", "monthly")}


def load(path: Path = PATH) -> dict:
    config = dict(DEFAULTS)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config
    if isinstance(saved, dict):
        for key, default in DEFAULTS.items():
            if key in saved and type(saved[key]) is type(default):
                config[key] = saved[key]
    for key, allowed in CHOICES.items():
        if config[key] not in allowed:
            config[key] = DEFAULTS[key]
    return config


def save(config: dict, path: Path = PATH) -> None:
    write_atomic(path, json.dumps(config, ensure_ascii=False, indent=2))
