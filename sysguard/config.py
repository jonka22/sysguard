import json
import os
from pathlib import Path

PATH = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "sysguard" / "config.json"

DEFAULTS = {
    "cpu_limit": 90,      # % всей системы
    "ram_limit": 90,      # %
    "proc_limit": 90,     # % одного ядра
    "sustain": 10,        # секунд подряд до предупреждения
    "login_limit": 5,     # неудачных входов с одного адреса за минуту
    "notify": True,
    "watch": ["~/.bashrc", "~/.bash_profile", "~/.profile", "~/.ssh",
              "~/.config/autostart", "/etc/passwd", "/etc/hosts",
              "/etc/ssh", "/etc/crontab", "/etc/cron.d"],
}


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
    return config


def save(config: dict, path: Path = PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
