"""Группировка событий, советы и решение, что требует внимания. Не зависит от интерфейса."""

import os
import re
import time
from dataclasses import dataclass, field

from .monitor import OFFLINE, Event

TRANSIENT = ("Процессор:", "Память:", "Процесс ")   # нагрузка: важна, только пока она есть
TRANSIENT_TIME = 600
THREAT = ("Возможная угроза", "Найдена угроза")
VARIABLE = re.compile(r"PID \d+|\d+(?=%)|(?<=: )\d+")
PATH = re.compile(r": (/.+)$")
ADVICE = (
    (r"^Процессор:|^Память:", "Посмотри в разделе «Процессы», какая программа занимает больше всего. "
                              "Сборка, игра или обновление это нормально."),
    (r"^Процесс ", "Если программа знакома и занята делом, всё в порядке. Зависшую можно завершить "
                   "в разделе «Процессы»."),
    (r"^Диск заполнен", "Удали ненужное или перенеси большие файлы. Без свободного места система "
                        "может работать с ошибками."),
    (r"^Новая программа в автозапуске", "Она будет запускаться при каждом входе. Если ты её не добавлял и не "
                                        "ставил ничего нового, отключи."),
    (r"обновлением пакета", "Файл пришёл с обновлением, содержимое совпало с пакетом. Делать ничего не нужно."),
    (r"во время установки пакета", "Время совпало с установкой пакета. Если ты сам обновлял систему, "
                                   "всё в порядке."),
    (r"^Файл .*/\.ssh/", "Если это сделал не ты, кто-то мог добавить себе доступ. Проверь authorized_keys."),
    (r"^Файл ", "Вспомни, менял ли ты этот файл или настройки сам. Если нет, посмотри, что внутри."),
    (r"^Открыт порт .* на (?:127\.|::1)", "Доступен только с этого компьютера, обычно это безопасно."),
    (r"^Открыт порт", "Проверь, знакома ли программа. Порт может быть доступен другим устройствам в сети."),
    (r"^Подбор пароля", "Отключи SSH, если он не нужен, или разреши вход только по ключу."),
    (r"угроза", "Не открывай файл. Бывают ложные срабатывания, особенно в играх: проверь его на virustotal.com."),
    (r"обновлений безопасности", "Установи: sudo dnf upgrade --security"),
    (r"^Базы вирусов", "Обнови: sudo freshclam"),
)


@dataclass
class Group:
    """Одинаковые события, новые первыми."""
    events: list[Event] = field(default_factory=list)

    @property
    def last(self) -> Event:
        return self.events[0]

    @property
    def path(self) -> str:
        match = PATH.search(self.last.text)
        return match[1] if match and self.last.category in ("Файлы", "Проверка") else ""


def key(event: Event) -> tuple:
    return event.level, event.category, VARIABLE.sub("#", event.text)


def group(events: list[Event], by_day: bool = True) -> list[Group]:
    """events идут от старых к новым, группы: от новых к старым."""
    groups = {}
    for event in reversed(events):
        day = time.strftime("%Y%m%d", time.localtime(event.time)) if by_day else ""
        groups.setdefault((day, *key(event)), Group()).events.append(event)
    return list(groups.values())


def advice(text: str) -> str:
    return next((tip for pattern, tip in ADVICE if re.search(pattern, text)), "")


def attention(events: list[Event], state: dict, now: float, exists=os.path.lexists) -> list[Group]:
    """Важные события, которые ещё не просмотрены и не потеряли смысл."""
    seen, resolved = state.get("seen", 0), set(state.get("resolved", []))
    scanned = (state.get("scan") or {}).get("started", 0)

    def matters(event):
        if event.level == "info" or event.time <= seen or event.text in resolved:
            return False
        if event.text.startswith(TRANSIENT):
            return now - event.time < TRANSIENT_TIME
        if event.text.startswith(THREAT):
            match = PATH.search(event.text)
            return not match or exists(match[1])  # удалённый файл уже не опасен
        # Новая полная проверка заменяет выводы прошлой
        return event.category != "Проверка" or event.time >= scanned

    groups = group([e for e in events if matters(e)], by_day=False)
    return sorted(groups, key=lambda g: g.last.level != "critical")


def day_title(moment: float, now: float) -> str:
    day, today = time.localtime(moment), time.localtime(now)
    if day[:3] == today[:3]:
        return "Сегодня"
    if day[:3] == time.localtime(now - 86400)[:3]:
        return "Вчера"
    return time.strftime("%d.%m.%Y", day)


def ago(moment: float, now: float) -> str:
    return f"{day_title(moment, now).lower()} в {time.strftime('%H:%M', time.localtime(moment))}"
