"""Кто слушает порты и с кем связаны программы. Не зависит от интерфейса."""

import ipaddress
import pwd
from dataclasses import dataclass

import psutil

# Обычное назначение порта. Точно известен только номер, поэтому это подсказка, а не факт
SERVICES = {
    22: ("Удалённый вход (SSH)", "Позволяет войти на компьютер по сети. Не пользуешься: лучше выключить."),
    53: ("Поиск адресов сайтов (DNS)", "Служба системы: помогает программам находить сайты."),
    80: ("Веб-сервер", "Отдаёт сайт или страницу настроек программы."),
    139: ("Общие папки Windows (Samba)", "Открывает доступ к папкам по сети."),
    443: ("Веб-сервер", "Отдаёт сайт или страницу настроек программы."),
    445: ("Общие папки Windows (Samba)", "Открывает доступ к папкам по сети."),
    631: ("Печать (CUPS)", "Служба печати. Нужна, если есть принтер."),
    1716: ("Связь с телефоном (KDE Connect)", "Обмен файлами и уведомлениями с телефоном."),
    3306: ("База данных MySQL", "Нужна программам, которые хранят в ней данные."),
    3389: ("Удалённый рабочий стол", "Позволяет управлять экраном по сети. Не пользуешься: лучше выключить."),
    5355: ("Поиск компьютеров рядом (LLMNR)", "Служба системы: находит устройства в домашней сети по имени."),
    5432: ("База данных PostgreSQL", "Нужна программам, которые хранят в ней данные."),
    5900: ("Удалённый экран (VNC)", "Позволяет видеть экран по сети. Не пользуешься: лучше выключить."),
    6379: ("База данных Redis", "Нужна программам, которые хранят в ней данные."),
    11434: ("Нейросети на компьютере (Ollama)", "Программы обращаются сюда к локальным моделям."),
}


@dataclass
class Port:
    port: int
    program: str
    addresses: list[str]
    local: bool        # доступен только с этого компьютера
    title: str
    about: str


def address(ip: str):
    """Адрес без зоны (%eth0) и обёртки IPv6 вокруг IPv4."""
    value = ipaddress.ip_address(ip.partition("%")[0])
    return getattr(value, "ipv4_mapped", None) or value


def owners(tables=("/proc/net/tcp", "/proc/net/tcp6")) -> dict:
    """{порт: пользователь}. Видно и для чужих служб, у которых имя программы скрыто."""
    result = {}
    for table in tables:
        try:
            with open(table) as file:
                rows = [line.split() for line in file][1:]
        except OSError:
            continue
        for row in rows:
            if len(row) > 7 and row[3] == "0A":  # LISTEN
                try:
                    user = pwd.getpwuid(int(row[7])).pw_name
                except (KeyError, ValueError):
                    continue
                result[int(row[1].rpartition(":")[2], 16)] = user
    return result


def read() -> tuple[dict, dict]:
    """({(адрес, порт): программа}, {программа: {(адрес, порт) собеседников}})"""
    names, ports, talks, users = {}, {}, {}, None

    def name(pid):
        if pid not in names:
            try:
                names[pid] = psutil.Process(pid).name() if pid else ""
            except psutil.Error:
                names[pid] = ""
        return names[pid]

    for conn in psutil.net_connections(kind="inet"):
        if conn.status == psutil.CONN_LISTEN:
            program = name(conn.pid)
            if not program:
                users = owners() if users is None else users
                user = users.get(conn.laddr.port, "root")
                program = "системная служба" if user == "root" else f"служба {user}"
            ports[(conn.laddr.ip, conn.laddr.port)] = program
        elif conn.raddr and conn.status in (psutil.CONN_ESTABLISHED, psutil.CONN_NONE):
            if not address(conn.raddr.ip).is_loopback:
                talks.setdefault(name(conn.pid) or "системные службы", set()).add(tuple(conn.raddr[:2]))
    return ports, talks


def describe(ports: dict) -> list[Port]:
    """Один порт на разных адресах показывается один раз. Доступные из сети первыми."""
    merged = {}
    for (ip, port), program in ports.items():
        merged.setdefault((port, program), []).append(ip)
    result = []
    for (port, program), ips in merged.items():
        title, about = SERVICES.get(port, ("", ""))
        local = all(address(ip).is_loopback for ip in ips)
        result.append(Port(port, program, sorted(ips), local, title or program[:1].upper() + program[1:],
                           about))
    return sorted(result, key=lambda p: (p.local, p.port))
