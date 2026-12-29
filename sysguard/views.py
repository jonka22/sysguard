"""Карточки и мелкие элементы окна."""

import re
import shutil
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QVBoxLayout, QWidget)

from . import events as logic
from .style import C, pixmap


def label(text="", name="", wrap=False) -> QLabel:
    """Обычный текст: имена файлов не должны превращаться в разметку."""
    return QLabel(text, objectName=name, wordWrap=wrap, textFormat=Qt.PlainText)


def marked(widget, level):
    """Цвет уровня берётся из таблицы стилей, поэтому меняется вместе с темой."""
    widget.setProperty("level", level)
    return widget


def breakable(text: str, mark="\u200b") -> str:
    """Разрешает перенос длинных путей невидимыми пробелами. Только для показа.

    С пустым mark лишь заменяет символы, которые нельзя вывести."""
    text = text.encode("utf-8", "replace").decode()
    return re.sub(r"([/_.\-])", "\\1" + mark, text)


def plural(number: int, one: str, few: str, many: str) -> str:
    if 10 < number % 100 < 15:
        return many
    return one if number % 10 == 1 else few if number % 10 in (2, 3, 4) else many


def button(text, action, name="") -> QPushButton:
    result = QPushButton(text, objectName=name)
    result.clicked.connect(lambda: action())
    return result


def show_in_folder(path: str):
    """Открывает папку и выделяет файл, сам файл не запускается."""
    target = Path(path)
    if shutil.which("gdbus") and target.exists():
        done = subprocess.run(
            ["gdbus", "call", "--session", "--timeout", "3", "--dest", "org.freedesktop.FileManager1",
             "--object-path", "/org/freedesktop/FileManager1",
             "--method", "org.freedesktop.FileManager1.ShowItems", f"['{target.as_uri()}']", ""],
            capture_output=True)
        if done.returncode == 0:
            return
    while not target.is_dir():
        target = target.parent
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


class Card(QFrame):
    def __init__(self, title="", layout=QVBoxLayout):
        super().__init__(objectName="card")
        self.box = layout(self)
        self.box.setContentsMargins(18, 14, 18, 14)
        self.box.setSpacing(10)
        if title:
            self.box.addWidget(label(title, "section"))


class Elided(QLabel):
    """Одна строка, длинный путь сокращается посередине."""

    def __init__(self, name="small"):
        super().__init__(objectName=name, textFormat=Qt.PlainText)
        self.full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def set_full(self, text):
        self.full = text
        self.setText(self.fontMetrics().elidedText(text, Qt.ElideMiddle, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_full(self.full)


class Slider(QSlider):
    """Не перехватывает колёсико: страница прокручивается, а порог не сбивается."""

    def wheelEvent(self, event):
        event.ignore()


class Scroll(QScrollArea):
    """Прокручиваемый столбик карточек."""

    def __init__(self, spacing=8):
        super().__init__(widgetResizable=True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)
        inner = QWidget(objectName="scroll")
        self.box = QVBoxLayout(inner)
        self.box.setContentsMargins(0, 0, 8, 0)
        self.box.setSpacing(spacing)
        self.box.setAlignment(Qt.AlignTop)
        self.setWidget(inner)

    def clear(self):
        while self.box.count():
            item = self.box.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()


class Tile(Card):
    """Одно крупное число с подписью."""

    def __init__(self, title):
        super().__init__()
        self.box.setSpacing(2)
        self.value = label("…", "value")
        self.box.addWidget(self.value)
        self.box.addWidget(label(title, "small"))


class CardList(Scroll):
    """Карточки, которые перерисовываются только при изменении данных и помнят, что раскрыто."""

    def __init__(self):
        super().__init__()
        self.opened, self.shown = set(), None

    def show_items(self, items: list):
        """items: строки-заголовки разделов и словари с полем key и параметрами ItemCard."""
        if items == self.shown:
            return
        self.shown = items
        place = self.verticalScrollBar().value()
        self.clear()
        for item in items:
            if isinstance(item, str):
                self.box.addWidget(label(item, "section"))
            elif "text" in item:
                self.box.addWidget(label(item["text"], "muted", wrap=True))
            else:
                values = {k: v for k, v in item.items() if k != "key"}
                card = ItemCard(**values, opened=item["key"] in self.opened)
                card.toggled.connect(lambda on, k=item["key"]: self.opened.add(k) if on
                                     else self.opened.discard(k))
                self.box.addWidget(card)
        self.verticalScrollBar().setValue(place)


class SizeRow(QFrame):
    """Папка или файл с полоской размера. По клику открывается."""

    def __init__(self, name, size, share, action=None, buttons=()):
        super().__init__(objectName="row")
        self.action = action
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 8, 14, 8)
        row.setSpacing(14)
        title = Elided("")
        title.set_full(name)
        title.setToolTip(breakable(name))
        row.addWidget(title, 3)
        bar = QProgressBar(textVisible=False, maximum=1000, value=round(share * 1000))
        row.addWidget(bar, 2)
        value = label(size)
        value.setFixedWidth(80)
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(value)
        for text, action in buttons:
            row.addWidget(button(text, action))
        if self.action:
            self.setCursor(Qt.PointingHandCursor)
            self.setFocusPolicy(Qt.StrongFocus)
            self.setAccessibleName(f"{name}, {size}")

    def mouseReleaseEvent(self, event):
        if self.action and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.action()

    def keyPressEvent(self, event):
        if self.action and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.action()
        else:
            super().keyPressEvent(event)


class StatusCard(Card):
    """Ответ на вопрос «всё ли в порядке?»."""

    def __init__(self, scan, details, seen):
        super().__init__(layout=QHBoxLayout)
        self.box.setSpacing(16)
        self.picture = QLabel()
        texts = QVBoxLayout()
        texts.setSpacing(4)
        self.heading, self.note = label(name="heading"), label(name="muted", wrap=True)
        texts.addWidget(self.heading)
        texts.addWidget(self.note)
        self.scan_button = button("Проверить сейчас", scan, "primary")
        self.details_button = button("Посмотреть", details)
        self.seen_button = button("Просмотрено", seen)
        self.seen_button.setToolTip("Убрать эти предупреждения отсюда. В «Событиях» они останутся.")
        self.box.addWidget(self.picture)
        self.box.addLayout(texts, 1)
        for item in (self.details_button, self.seen_button, self.scan_button):
            self.box.addWidget(item)

    def show_state(self, groups, scan, scanning, now):
        if groups:
            critical = any(g.last.level == "critical" for g in groups)
            color, name = (C.CRITICAL if critical else C.WARN), "alert"
            heading = f"Нужно внимание: {len(groups)}"
        elif scan:
            color, name, heading = C.OK, "ok", "Замечаний нет"
        else:
            color, name, heading = C.ACCENT, "unknown", "Наблюдение включено"
        if scanning:
            note = "Идёт проверка…"
        elif not scan:
            note = "Полная картина появится после первой проверки"
        else:
            note = f"Последняя проверка: {logic.ago(scan['ended'], now)}"
            if scan.get("remaining"):
                note += ", прошли не все файлы"
            elif now - scan["ended"] > 14 * 86400:
                note += ", пора повторить"
        self.picture.setPixmap(pixmap(name, color, 52))
        self.heading.setText(heading)
        self.note.setText(note)
        self.details_button.setVisible(bool(groups))
        self.seen_button.setVisible(bool(groups))
        self.scan_button.setText("Открыть проверку" if scanning else "Проверить сейчас")


class ItemCard(QFrame):
    """Событие или находка: цветная полоса, заголовок и раскрывающиеся подробности."""

    toggled = Signal(bool)

    def __init__(self, level, title, subtitle="", count=1, advice="", details="", path="",
                 actions=(), opened=False, badge=""):
        super().__init__(objectName="click")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(title)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 11, 16, 11)
        row.setSpacing(12)
        stripe = marked(QFrame(objectName="stripe"), level)
        stripe.setFixedWidth(4)
        row.addWidget(stripe)
        body = QVBoxLayout()
        body.setSpacing(4)
        row.addLayout(body, 1)
        head = QHBoxLayout()
        head.addWidget(label(breakable(title), wrap=True), 1)
        if count > 1:
            badge = f"{count} {plural(count, 'раз', 'раза', 'раз')}"
        if badge:
            head.addWidget(label(badge, "badge"), 0, Qt.AlignTop)
        body.addLayout(head)
        if subtitle:
            body.addWidget(label(subtitle, "small"))
        self.more = QWidget()
        more = QVBoxLayout(self.more)
        more.setContentsMargins(0, 6, 0, 2)
        more.setSpacing(8)
        if advice:
            tip = label(advice, wrap=True)
            tip.setTextInteractionFlags(Qt.TextSelectableByMouse)
            tip.setCursor(Qt.IBeamCursor)
            more.addWidget(tip)
        if details:
            more.addWidget(label(details, "small", wrap=True))
        buttons = QHBoxLayout()
        if path:
            buttons.addWidget(button("Показать в папке", lambda: show_in_folder(path)))
            buttons.addWidget(button("Скопировать путь",
                                     lambda: QGuiApplication.clipboard().setText(path)))
        for text, action in actions:
            buttons.addWidget(button(text, action))
        if buttons.count():
            buttons.addStretch()
            more.addLayout(buttons)
        body.addWidget(self.more)
        self.more.setVisible(opened)
        self.expandable = bool(more.count())

    def toggle(self):
        if self.expandable:
            self.more.setVisible(self.more.isHidden())
            self.toggled.emit(not self.more.isHidden())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.toggle()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.toggle()
        else:
            super().keyPressEvent(event)


class EventList(Scroll):
    """События по дням, одинаковые собраны вместе."""

    LIMIT = 100

    def __init__(self, actions=lambda event: ()):
        super().__init__()
        self.actions = actions  # кнопки для события
        self.opened = set()

    def show_events(self, events, empty="Событий пока нет"):
        place = self.verticalScrollBar().value()
        self.clear()
        groups, now, day = logic.group(events), time.time(), None
        if not groups:
            self.box.addWidget(label(empty, "muted"), 0, Qt.AlignHCenter)
        for group in groups[:self.LIMIT]:
            title = logic.day_title(group.last.time, now)
            if title != day:
                day = title
                self.box.addWidget(label(title, "section"))
            self.box.addWidget(self.card(group, day))
        if len(groups) > self.LIMIT:
            self.box.addWidget(label(f"Показаны последние {self.LIMIT}. Более старые можно найти "
                                     "через фильтр.", "muted"))
        self.verticalScrollBar().setValue(place)

    def card(self, group, day):
        event, count = group.last, len(group.events)
        clock = [time.strftime("%H:%M:%S", time.localtime(e.time)) for e in group.events]
        details = "Когда: " + ", ".join(clock[:12]) + (" и раньше" if count > 12 else "") if count > 1 else ""
        name = (day, logic.key(event))
        card = ItemCard(event.level, event.text, f"{event.category}  •  {clock[0]}", count,
                        logic.advice(event.text), details, group.path, self.actions(event), opened=name in self.opened)
        card.toggled.connect(lambda on: self.opened.add(name) if on else self.opened.discard(name))
        return card
