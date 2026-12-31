"""Цвета, значки и таблица стилей."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

DARK = dict(ACCENT="#6c8cff", BRIGHT="#829eff", OK="#42d6a4", WARN="#ffb454", CRITICAL="#ff5d73",
            TEXT="#eef0fa", MUTED="#8d93ad", FAINT="#5a6078", BACK="#12141f", CARD="#181b29",
            LINE="#272c40", HOVER="#222638", PRESS="#323852", SELECT="#2f3a66", EDGE="#46507a",
            SCROLL="#394060")
LIGHT = dict(ACCENT="#4867e8", BRIGHT="#3654d1", OK="#15875c", WARN="#a85f00", CRITICAL="#cf2f49",
             TEXT="#1b2033", MUTED="#5b637c", FAINT="#9aa1b5", BACK="#f3f5fa", CARD="#ffffff",
             LINE="#dfe3ee", HOVER="#e9edf7", PRESS="#d0d6e6", SELECT="#dbe3ff", EDGE="#a3b0dc",
             SCROLL="#c0c7da")
C = SimpleNamespace(**DARK)   # текущие цвета, при смене темы меняются на месте
ASSETS = (Path(__file__).parent / "assets").as_posix()


def use(dark: bool) -> None:
    vars(C).update(DARK if dark else LIGHT)


def system_dark() -> bool:
    """Тема рабочего стола. Qt в GNOME сообщает её неверно, поэтому спрашиваем портал."""
    try:
        answer = subprocess.run(
            ["gdbus", "call", "--session", "--timeout", "1", "--dest", "org.freedesktop.portal.Desktop",
             "--object-path", "/org/freedesktop/portal/desktop",
             "--method", "org.freedesktop.portal.Settings.Read",
             "org.freedesktop.appearance", "color-scheme"],
            capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.TimeoutExpired):
        return True
    return "uint32 1" in answer or "uint32" not in answer


def sheet() -> str:
    return f"""
QWidget {{ color: {C.TEXT}; font-size: 14px; }}
QMainWindow, #page, QDialog, QMenu {{ background: {C.BACK}; }}
#sidebar {{ background: {C.CARD}; }}
#sidebar QPushButton {{ text-align: left; border-radius: 10px; padding: 11px 14px;
    background: transparent; color: {C.MUTED}; }}
#sidebar QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}
#sidebar QPushButton:checked {{ background: {C.ACCENT}; color: white; }}
#card, #click {{ background: {C.CARD}; border: 1px solid {C.LINE}; border-radius: 14px; }}
#click:hover, #click:focus {{ border-color: {C.EDGE}; }}
#title {{ font-size: 24px; font-weight: bold; }}
#logo {{ font-size: 19px; font-weight: bold; }}
#heading {{ font-size: 20px; font-weight: bold; }}
#section {{ font-size: 15px; font-weight: bold; }}
#muted {{ color: {C.MUTED}; }}
#small {{ color: {C.MUTED}; font-size: 12px; }}
#value {{ font-size: 20px; font-weight: bold; }}
#step {{ background: {C.SELECT}; border-radius: 15px; font-weight: bold; }}
#stripe {{ border-radius: 2px; }}
#dot {{ border-radius: 6px; }}
#stripe[level="info"], #dot[level="info"] {{ background: {C.MUTED}; }}
#stripe[level="ok"], #dot[level="ok"] {{ background: {C.OK}; }}
#stripe[level="warn"], #dot[level="warn"] {{ background: {C.WARN}; }}
#stripe[level="critical"], #dot[level="critical"] {{ background: {C.CRITICAL}; }}
#line[level="warn"] {{ color: {C.WARN}; }}
#line[level="critical"] {{ color: {C.CRITICAL}; }}
#badge {{ background: {C.LINE}; color: {C.TEXT}; border-radius: 9px; padding: 1px 8px; font-size: 12px; }}
QLineEdit, QPlainTextEdit, QComboBox {{ background: {C.CARD}; border: 1px solid {C.LINE};
    border-radius: 10px; padding: 9px 12px; selection-background-color: {C.ACCENT}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color: {C.ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: url("{ASSETS}/down.svg"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{ background: {C.CARD}; border: 1px solid {C.LINE};
    selection-background-color: {C.ACCENT}; outline: none; }}
QTableView {{ background: {C.CARD}; border: 1px solid {C.LINE}; border-radius: 14px; padding: 6px;
    selection-background-color: {C.SELECT}; selection-color: {C.TEXT}; outline: none; }}
QHeaderView, QTableCornerButton::section {{ background: transparent; }}
QHeaderView::section {{ background: {C.CARD}; color: {C.MUTED}; border: none; padding: 8px; text-align: left; }}
QPushButton {{ background: {C.LINE}; border: 1px solid transparent; border-radius: 9px; padding: 8px 16px; }}
QPushButton:hover {{ background: {C.PRESS}; }}
QPushButton:focus {{ border-color: {C.ACCENT}; }}
QPushButton:disabled {{ color: {C.FAINT}; background: {C.HOVER}; }}
#primary {{ background: {C.ACCENT}; color: white; font-weight: bold; }}
#primary:hover {{ background: {C.BRIGHT}; }}
#primary:focus {{ border-color: white; }}
#primary:disabled {{ background: {C.LINE}; color: {C.FAINT}; }}
#person {{ background: {C.CARD}; border: 2px solid {C.LINE}; border-radius: 14px; padding: 2px; }}
#person:hover, #person:focus {{ border-color: {C.EDGE}; }}
#person:checked {{ background: {C.SELECT}; border-color: {C.ACCENT}; }}
#chip {{ background: transparent; border: 1px solid {C.LINE}; border-radius: 13px; padding: 5px 14px; color: {C.MUTED}; }}
#chip:hover, #chip:focus {{ border-color: {C.EDGE}; color: {C.TEXT}; }}
#chip:checked {{ background: {C.SELECT}; border-color: {C.ACCENT}; color: {C.TEXT}; }}
QCheckBox {{ spacing: 10px; padding: 3px 0; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {C.FAINT}; border-radius: 6px; }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: {C.ACCENT}; }}
QCheckBox::indicator:checked {{ background: {C.ACCENT}; border-color: {C.ACCENT};
    image: url("{ASSETS}/check.svg"); }}
QSlider::groove:horizontal {{ height: 6px; background: {C.LINE}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {C.ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 12px; margin: -5px 0; border-radius: 8px; background: white;
    border: 2px solid {C.ACCENT}; }}
QProgressBar {{ background: {C.LINE}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {C.ACCENT}; border-radius: 4px; }}
#row {{ background: {C.CARD}; border: 1px solid {C.LINE}; border-radius: 10px; }}
#row:hover, #row:focus {{ border-color: {C.EDGE}; }}
QScrollArea, #scroll {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {C.SCROLL}; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: {C.EDGE}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {C.SCROLL}; border-radius: 3px; min-width: 36px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {C.LINE}; color: {C.TEXT}; border: none; padding: 6px; }}
"""


SHIELD = '<path d="M12 3l7.5 2.8v5.4c0 4.700-3.100 8.200-7.500 9.800-4.400-1.600-7.500-5.100-7.500-9.800V5.800z"/>'
ICONS = {
    "overview": '<rect x="4" y="4" width="7" height="7" rx="1.500"/><rect x="13" y="4" width="7" height="7" rx="1.500"/>'
                '<rect x="4" y="13" width="7" height="7" rx="1.500"/><rect x="13" y="13" width="7" height="7" rx="1.500"/>',
    "processes": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "network": '<circle cx="12" cy="12" r="8.500"/><path d="M3.500 12h17M12 3.500c5 5 5 12 0 17M12 3.500c-5 5-5 12 0 17"/>',
    "history": '<path d="M4 12a8 8 0 1 0 2.500-5.800L4 8.500M4 4v4.500h4.500M12 8v4.500l3 2"/>',
    "disk": '<ellipse cx="12" cy="6.500" rx="8" ry="3"/><path d="M4 6.500v11c0 1.700 3.600 3 8 3s8-1.300 8-3v-11M4 12c0 1.700 3.600 3 8 3s8-1.300 8-3"/>',
    "events": '<path d="M6 16V10.500a6 6 0 0 1 12 0V16l1.500 2h-15zM10 21h4"/>',
    "scan": '<circle cx="11" cy="11" r="6.500"/><path d="M16 16l4.500 4.500"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "help": '<circle cx="12" cy="12" r="8.500"/><path d="M9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-.700.300-1 .800-1 1.700M12 16.800v.100"/>',
    "exit": '<path d="M10 4H5v16h5M14 8l4 4-4 4M18 12H9"/>',
    "shield": SHIELD,
    "ok": SHIELD + '<path d="M8.500 12l2.500 2.500 4.500-5"/>',
    "alert": SHIELD + '<path d="M12 8v4.500M12 15.800v.100"/>',
    "unknown": SHIELD + '<path d="M9 12h6"/>',
}


def pixmap(name: str, color: str, size: int) -> QPixmap:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.800" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')
    image = QPixmap(size * 3, size * 3)  # с запасом для экранов с масштабом
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size * 3, size * 3))
    painter.end()
    image.setDevicePixelRatio(3)
    return image


def icon(name: str) -> QIcon:
    result = QIcon(pixmap(name, C.MUTED, 20))
    result.addPixmap(pixmap(name, "#ffffff", 20), QIcon.Normal, QIcon.On)
    return result
