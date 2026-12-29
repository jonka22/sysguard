"""Цвета, значки и таблица стилей."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

ACCENT, OK, WARN, CRITICAL = "#6c8cff", "#42d6a4", "#ffb454", "#ff5d73"
TEXT, MUTED = "#eef0fa", "#8d93ad"
BACK, CARD, LINE = "#12141f", "#181b29", "#272c40"
COLORS = {"info": MUTED, "ok": OK, "warn": WARN, "critical": CRITICAL}
ASSETS = (Path(__file__).parent / "assets").as_posix()

STYLE = f"""
QWidget {{ color: {TEXT}; font-size: 14px; }}
QMainWindow, #page, QDialog, QMenu {{ background: {BACK}; }}
#sidebar {{ background: {CARD}; }}
#sidebar QPushButton {{ text-align: left; border-radius: 10px; padding: 11px 14px;
    background: transparent; color: {MUTED}; }}
#sidebar QPushButton:hover {{ background: #222638; color: {TEXT}; }}
#sidebar QPushButton:checked {{ background: {ACCENT}; color: white; }}
#card, #click {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; }}
#click:hover, #click:focus {{ border-color: #46507a; }}
#title {{ font-size: 24px; font-weight: bold; }}
#logo {{ font-size: 19px; font-weight: bold; }}
#heading {{ font-size: 20px; font-weight: bold; }}
#section {{ font-size: 15px; font-weight: bold; }}
#muted {{ color: {MUTED}; }}
#small {{ color: {MUTED}; font-size: 12px; }}
#value {{ font-size: 20px; font-weight: bold; }}
#step {{ background: #2f3a66; border-radius: 15px; font-weight: bold; }}
#badge {{ background: {LINE}; color: {TEXT}; border-radius: 9px; padding: 1px 8px; font-size: 12px; }}
QLineEdit, QPlainTextEdit, QComboBox {{ background: {CARD}; border: 1px solid {LINE};
    border-radius: 10px; padding: 9px 12px; selection-background-color: {ACCENT}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: url("{ASSETS}/down.svg"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {LINE};
    selection-background-color: {ACCENT}; outline: none; }}
QTableView {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 14px; padding: 6px;
    selection-background-color: #2f3a66; selection-color: {TEXT}; outline: none; }}
QHeaderView, QTableCornerButton::section {{ background: transparent; }}
QHeaderView::section {{ background: {CARD}; color: {MUTED}; border: none; padding: 8px; text-align: left; }}
QPushButton {{ background: {LINE}; border: 1px solid transparent; border-radius: 9px; padding: 8px 16px; }}
QPushButton:hover {{ background: #323852; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #5a6078; background: #1e2233; }}
#primary {{ background: {ACCENT}; color: white; font-weight: bold; }}
#primary:hover {{ background: #829eff; }}
#primary:focus {{ border-color: white; }}
#primary:disabled {{ background: {LINE}; color: #5a6078; }}
#chip {{ background: transparent; border: 1px solid {LINE}; border-radius: 15px; padding: 5px 14px; color: {MUTED}; }}
#chip:hover, #chip:focus {{ border-color: #46507a; color: {TEXT}; }}
#chip:checked {{ background: #2f3a66; border-color: {ACCENT}; color: {TEXT}; }}
QCheckBox {{ spacing: 10px; padding: 3px 0; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid #5a6078; border-radius: 6px; }}
QCheckBox::indicator:hover, QCheckBox::indicator:focus {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT};
    image: url("{ASSETS}/check.svg"); }}
QSlider::groove:horizontal {{ height: 6px; background: {LINE}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 16px; margin: -5px 0; border-radius: 8px; background: white; }}
QProgressBar {{ background: {LINE}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QScrollArea, #scroll {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #394060; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: #4d5680; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #394060; border-radius: 3px; min-width: 36px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QToolTip {{ background: {LINE}; color: {TEXT}; border: none; padding: 6px; }}
"""

SHIELD = '<path d="M12 3l7.5 2.8v5.4c0 4.700-3.100 8.200-7.500 9.800-4.400-1.600-7.500-5.100-7.500-9.800V5.800z"/>'
ICONS = {
    "overview": '<rect x="4" y="4" width="7" height="7" rx="1.500"/><rect x="13" y="4" width="7" height="7" rx="1.500"/>'
                '<rect x="4" y="13" width="7" height="7" rx="1.500"/><rect x="13" y="13" width="7" height="7" rx="1.500"/>',
    "processes": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "network": '<circle cx="12" cy="12" r="8.500"/><path d="M3.500 12h17M12 3.500c5 5 5 12 0 17M12 3.500c-5 5-5 12 0 17"/>',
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
    result = QIcon(pixmap(name, MUTED, 20))
    result.addPixmap(pixmap(name, "#ffffff", 20), QIcon.Normal, QIcon.On)
    return result
