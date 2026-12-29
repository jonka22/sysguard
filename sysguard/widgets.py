"""Анимированные виджеты и переходы."""

import time

from PySide6.QtCore import (QEasingCurve, QParallelAnimationGroup, QPoint, QPointF,
                            QPropertyAnimation, QRectF, Qt, QVariantAnimation)
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QToolTip, QWidget

from .style import C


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
        color = QColor(C.CRITICAL if self.value >= 90 else C.WARN if self.value >= 70 else C.ACCENT)
        pen = max(8, side // 13)
        p.setPen(QPen(QColor(C.LINE), pen, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 0, 360 * 16)
        p.setPen(QPen(color, pen, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 90 * 16, int(-self.value / 100 * 360 * 16))
        p.setPen(QColor(C.TEXT))
        p.setFont(QFont(self.font().family(), max(12, int(side / 7)), QFont.Bold))
        p.drawText(rect, Qt.AlignCenter, f"{self.value:.0f}%")
        p.setPen(QColor(C.MUTED))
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
        self.series = ([0.0] * self.POINTS, [0.0] * self.POINTS)
        self.shift = 1.0
        self.anim = QVariantAnimation(self, duration=1400, startValue=0.0, endValue=1.0)
        self.anim.valueChanged.connect(self._step)

    def _step(self, value):
        self.shift = float(value)
        self.update()

    def push(self, first: float, second: float):
        for values, new in zip(self.series, (first, second)):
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
        colors = (C.ACCENT, C.OK)
        for name, color, values in zip(self.names, colors, self.series):
            text = f"● {name}: {self.label(values[-1])}"
            p.setPen(QColor(color))
            p.drawText(x, 14, text)
            x += p.fontMetrics().horizontalAdvance(text) + 24
        top = self.top or max(1024.0, *(v * 1.1 for vs in self.series for v in vs))
        if not self.top:
            p.setPen(QColor(C.MUTED))
            text = f"макс. {self.label(top)}"
            if x + p.fontMetrics().horizontalAdvance(text) < w:
                p.drawText(QRectF(0, 0, w, 20), Qt.AlignRight, text)
        p.setClipRect(0, 22, w, h + 2)
        p.setPen(QColor(C.LINE))
        for i in range(5):
            p.drawLine(0, int(22 + h * i / 4), w, int(22 + h * i / 4))
        step = w / (self.POINTS - 2)
        for color, values in zip(colors, self.series):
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


class Timeline(QWidget):
    """Процессор и память за выбранное время. Пропуски остаются пустыми."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        self.setMouseTracking(True)
        self.points, self.start, self.end, self.size = [], 0, 1, 1
        self.describe = lambda point: ""
        self.hover = None

    def set_points(self, points, start, end, size):
        """size: сколько секунд занимает одна точка."""
        self.points, self.start, self.end, self.size = points, start, end, size
        self.hover = None
        self.update()

    def area(self):
        return QRectF(38, 24, self.width() - 46, self.height() - 48)

    def x(self, moment):
        area = self.area()
        return area.left() + (moment - self.start) / (self.end - self.start) * area.width()

    def ticks(self):
        """[(время, подпись)]: часы для суток, даты для недели и месяца."""
        days = round((self.end - self.start) / 86400)
        first = time.localtime(self.start)
        result = []
        steps = [(0, hour) for hour in range(0, 24, 3)] if days <= 1 else \
            [(day, 0) for day in range(0, days, 1 if days <= 7 else 5)]
        for day, hour in steps:
            moment = time.mktime((first.tm_year, first.tm_mon, first.tm_mday + day, hour, 0, 0, 0, 0, -1))
            result.append((moment, time.strftime("%H:%M" if days <= 1 else "%d.%m", time.localtime(moment))))
        return result

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        area, x = self.area(), 0
        for name, color in (("Процессор", C.ACCENT), ("Память", C.OK)):
            p.setPen(QColor(color))
            p.drawText(x, 14, f"● {name}")
            x += p.fontMetrics().horizontalAdvance(f"● {name}") + 24
        font = p.font()
        font.setPixelSize(12)
        p.setFont(font)
        for percent in (0, 50, 100):
            y = area.bottom() - area.height() * percent / 100
            p.setPen(QColor(C.LINE))
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            p.setPen(QColor(C.MUTED))
            p.drawText(QRectF(0, y - 9, 32, 18), Qt.AlignRight | Qt.AlignVCenter, f"{percent}%")
        for moment, text in self.ticks():
            p.drawText(QRectF(self.x(moment) - 30, area.bottom() + 6, 60, 16),
                       Qt.AlignLeft if moment == self.start else Qt.AlignCenter,
                       text if moment != self.start else "      " + text)
        for value, color in ((lambda i: i.ram, C.OK), (lambda i: i.cpu, C.ACCENT)):
            p.setPen(QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path, previous = QPainterPath(), None
            for point in self.points:
                y = area.bottom() - area.height() * min(100, value(point)) / 100
                left, right = self.x(point.time), min(self.x(point.time + self.size), area.right())
                middle = QPointF((left + right) / 2, y)
                if previous is None or point.time - previous > self.size * 1.5:
                    path.moveTo(QPointF(left, y))   # начало после пропуска
                path.lineTo(middle)
                previous = point.time
                if point is self.points[-1]:
                    path.lineTo(QPointF(max(right, left + 2), y))
            p.drawPath(path)
        if self.hover:
            x = self.x(self.hover.time + self.size / 2)
            p.setPen(QPen(QColor(C.MUTED), 1, Qt.DashLine))
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))

    def mouseMoveEvent(self, event):
        area = self.area()
        moment = self.start + (event.position().x() - area.left()) / area.width() * (self.end - self.start)
        near = min(self.points, key=lambda i: abs(i.time + self.size / 2 - moment), default=None)
        reach = max(self.size, 6 / area.width() * (self.end - self.start))
        if near and abs(near.time + self.size / 2 - moment) > reach:
            near = None
        if near is not self.hover:
            self.hover = near
            self.update()
        if near:
            QToolTip.showText(event.globalPosition().toPoint(), self.describe(near), self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _):
        self.hover = None
        self.update()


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
