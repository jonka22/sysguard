"""Процессы, собранные в программы, с понятными описаниями. Не зависит от интерфейса."""

from dataclasses import dataclass, field

KNOWN = {
    "gnome-shell": "Рабочий стол", "Xwayland": "Показ старых программ", "mutter-x11-fram": "Рамки окон",
    "gdm": "Экран входа", "systemd": "Управление системой", "dbus-broker": "Связь между программами",
    "pipewire": "Звук и видео", "pipewire-pulse": "Звук", "wireplumber": "Звук",
    "NetworkManager": "Подключение к сети", "wpa_supplicant": "Wi-Fi", "bluetoothd": "Bluetooth",
    "systemd-resolved": "Поиск адресов сайтов", "firewalld": "Файрвол", "cupsd": "Печать",
    "packagekitd": "Установка обновлений", "dnf": "Установка программ", "dnf5": "Установка программ",
    "gnome-software": "Магазин приложений", "localsearch-3": "Поиск по файлам",
    "tracker-miner-fs-3": "Поиск по файлам", "nautilus": "Файлы", "ptyxis": "Терминал",
    "gnome-terminal-": "Терминал", "bash": "Командная строка", "zsh": "Командная строка",
    "brave": "Браузер", "firefox": "Браузер", "chrome": "Браузер", "chromium": "Браузер",
    "steam": "Игры", "telegram-desktop": "Сообщения", "Telegram": "Сообщения", "discord": "Общение",
    "code": "Редактор кода", "java": "Программа на Java", "node": "Программа на JavaScript",
    "python3": "Программа на Python", "wineserver": "Программы Windows", "ollama": "Нейросети",
    "dockerd": "Контейнеры Docker", "containerd": "Контейнеры Docker", "claude": "Claude Code",
    "clamd": "Проверка на вирусы", "clamscan": "Проверка на вирусы", "freshclam": "Базы вирусов",
}
# Начала имён вспомогательных программ рабочего стола
DESKTOP = ("gsd-", "gvfs", "xdg-", "at-spi", "ibus", "evolution-", "goa-", "gnome-", "dconf", "dbus-",
           "gdm-", "gcr-", "(sd-pam)", "mutter", "ptyxis-agent", "gjs")
# Их завершение закрывает рабочий стол со всеми окнами
ESSENTIAL = {"gnome-shell", "systemd", "dbus-broker", "dbus-broker-launch", "gnome-session-binary",
             "gnome-session-service", "gdm-wayland-session", "Xwayland", "plasmashell", "kwin_wayland"}
KERNEL, SELF = "Ядро Linux", "SysGuard"


@dataclass
class Program:
    name: str
    user: str
    about: str
    cpu: float = 0.0       # % всего процессора
    memory: int = 0
    members: list[dict] = field(default_factory=list)


def title(proc: dict) -> str:
    return KERNEL if proc.get("kernel") else SELF if proc.get("own") else proc["name"]


def about(proc: dict, me: str) -> str:
    if proc.get("kernel"):
        return "Часть системы"
    if proc.get("own"):
        return "Эта программа"
    if proc["name"] in KNOWN:
        return KNOWN[proc["name"]]
    if proc["name"].startswith(DESKTOP):
        return "Часть рабочего стола"
    return ("Твоя программа" if proc["user"] == me else "Системная служба")


def group(procs: list[dict], me: str, cores: int) -> dict:
    """{(имя, пользователь): Program}"""
    result = {}
    for proc in procs:
        key = (title(proc), proc["user"])
        program = result.get(key)
        if program is None:
            program = result[key] = Program(*key, about(proc, me))
        program.cpu += proc["cpu"] / cores
        program.memory += proc.get("rss", 0)
        program.members.append(proc)
    return result


def size(value: float) -> str:
    if 0 < value < 1024 ** 2:
        return f"{max(1, value / 1024):.0f} КБ"
    value /= 1024 ** 2
    return f"{value:.0f} МБ" if value < 1000 else f"{value / 1024:.1f} ГБ"
