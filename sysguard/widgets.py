"""Анимированные виджеты и переходы."""

from PySide6.QtCore import (QEasingCurve, QParallelAnimationGroup, QPoint, QPointF,
                            QPropertyAnimation, QRectF, Qt, QVariantAnimation)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget

from .style import ACCENT, CRITICAL, WARN


class Ring(QWidget):
    def __init__(self, title: str):
        super().__init__()
        self.title, self.value = title, 0.0
        self.setMinimumSize(110, 140)
        self.anim = QVariantAnimation(self, duration=800, easingCurve=QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._step)

    def _step(self, value):
        self.value = float(value)
        self.update()

    def set_value(self, value: float):
        self.anim.stop()
        if not self.isVisible():  # в фоне анимация только тратит CPU
            self.value = float(value)
            return
        self.anim.setStartValue(self.value)
        self.anim.setEndValue(float(value))
        self.anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height() - 28) - 16
        rect = QRectF((self.width() - side) / 2, (self.height() - side - 32) / 2, side, side)
        color = QColor(CRITICAL if self.value >= 90 else WARN if self.value >= 70 else ACCENT)
        pen = max(8, side // 13)
        p.setPen(QPen(QColor("#272c40"), pen, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 0, 360 * 16)
        p.setPen(QPen(color, pen, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 90 * 16, int(-self.value / 100 * 360 * 16))
        p.setPen(QColor("#eef0fa"))
        p.setFont(QFont(self.font().family(), max(12, int(side / 7)), QFont.Bold))
        p.drawText(rect, Qt.AlignCenter, f"{self.value:.0f}%")
        p.setPen(QColor("#8d93ad"))
        p.setFont(QFont(self.font().family(), 11))
        p.drawText(QRectF(0, rect.bottom() + 8, self.width(), 24), Qt.AlignCenter, self.title)


class Chart(QWidget):
    """График за последние полторы минуты, плавно сдвигается."""

    POINTS = 60

    def __init__(self, first: str, second: str, label=lambda v: f"{v:.0f}%", top=100.0):
        """top=None: высота подстраивается под данные."""
        super().__init__()
        self.names, self.label, self.top = (first, second), label, top
        self.setMinimumHeight(120)
        self.series = {ACCENT: [0.0] * self.POINTS, "#42d6a4": [0.0] * self.POINTS}
        self.shift = 1.0
        self.anim = QVariantAnimation(self, duration=1400, startValue=0.0, endValue=1.0)
        self.anim.valueChanged.connect(self._step)

    def _step(self, value):
        self.shift = float(value)
        self.update()

    def push(self, first: float, second: float):
        for values, new in zip(self.series.values(), (first, second)):
            values.append(new)
            del values[:-self.POINTS]
        self.anim.stop()
        if self.isVisible():
            self.anim.start()
        else:
            self.shift = 1.0

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height() - 24
        x = 0
        for name, (color, values) in zip(self.names, self.series.items()):
            text = f"● {name}: {self.label(values[-1])}"
            p.setPen(QColor(color))
            p.drawText(x, 14, text)
            x += p.fontMetrics().horizontalAdvance(text) + 24
        top = self.top or max(1024.0, *(v * 1.1 for vs in self.series.values() for v in vs))
        if not self.top:
            p.setPen(QColor("#8d93ad"))
            text = f"макс. {self.label(top)}"
            if x + p.fontMetrics().horizontalAdvance(text) < w:
                p.drawText(QRectF(0, 0, w, 20), Qt.AlignRight, text)
        p.setClipRect(0, 22, w, h + 2)
        p.setPen(QColor("#272c40"))
        for i in range(5):
            p.drawLine(0, int(22 + h * i / 4), w, int(22 + h * i / 4))
        step = w / (self.POINTS - 2)
        for color, values in self.series.items():
            points = [QPointF((i - self.shift) * step, 22 + h - v / top * h)
                      for i, v in enumerate(values)]
            path = QPainterPath(points[0])
            for point in points[1:]:
                path.lineTo(point)
            area = QPainterPath(path)
            area.lineTo(points[-1].x(), 22 + h)
            area.lineTo(points[0].x(), 22 + h)
            fill = QLinearGradient(0, 22, 0, 22 + h)
            shade = QColor(color)
            shade.setAlpha(60)
            fill.setColorAt(0, shade)
            shade.setAlpha(0)
            fill.setColorAt(1, shade)
            p.fillPath(area, fill)
            p.setPen(QPen(QColor(color), 2))
            p.drawPath(path)


class Pages(QStackedWidget):
    """Переход между разделами: выезд снизу с проявлением."""

    group = None

    def go(self, index: int):
        if index == self.currentIndex():
            return
        if self.group:
            self.group.stop()
            self._finish()
        self.setCurrentIndex(index)
        page = self.currentWidget()
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        fade = QPropertyAnimation(effect, b"opacity", startValue=0.0, endValue=1.0, duration=280)
        slide = QPropertyAnimation(page, b"pos", startValue=QPoint(0, 28), endValue=QPoint(0, 0),
                                   duration=320, easingCurve=QEasingCurve.OutCubic)
        self.group = QParallelAnimationGroup(self)
        self.group.addAnimation(fade)
        self.group.addAnimation(slide)
        self.group.finished.connect(self._finish)
        self.group.start()

    def _finish(self):
        for i in range(self.count()):
            self.widget(i).setGraphicsEffect(None)
