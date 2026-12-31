"""Персонаж в боковом меню. Показывает состояние компьютера и никуда не вылезает.

Слои рисунка готовятся один раз на настроение, при движении они только сдвигаются.
Движется персонаж, лишь пока окно активно, а когда окна не видно, не работает ничего.
"""

import math
import os
import random
import time

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QImageReader, QMovie, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QMenu, QSizePolicy, QWidget

from . import models
from .character import AREAS, HEIGHT, PRESETS, WIDTH, blinks, clean, layers
from .motion import Motion
from .style import C

BUBBLE = 46                   # место под реплику
SMALLEST = 100                # ниже этого рисунок не разобрать
FRAME, IDLE = 33, 500         # мс между кадрами: окно активно и нет
SLEEP_AFTER = 180             # секунд тишины
TIRED, RESTED = 75, 60        # средняя загрузка: устала и отдохнула
RAM_FULL = 90
MAX_IMAGE = 30 * 2 ** 20      # байт

PHRASES = {
    "calm": ("Всё спокойно", "Я на посту!", "Следить за портами: моё хобби", "Как дела?",
             "Не забудь попить воды", "Чай, тишина и ни одного вируса"),
    "sleep": ("Хр-р… порты… закрыты…", "Ещё пять минуточек…"),
    "tired": ("Уф, жарковато…", "Кто столько ест?!", "Загляни в «Процессы»"),
    "scan": ("Ищу, не отвлекай!", "Так-так, что тут у нас…", "Каждый файл посмотрю"),
    "warn": ("Глянь «События»", "Хм, что-то изменилось", "Мне это не нравится…"),
    "critical": ("Опасность! Смотри «События»", "Это серьёзно, проверь!"),
    "happy": ("Хи-хи, щекотно!", "Рада тебя видеть!", "Мы отличная команда!"),
}


def look_of(config: dict) -> dict:
    who = config["mascot_who"]
    return PRESETS[who] if who in PRESETS else clean(config["mascot_look"])


def render(svg: str, size: QSize) -> QPixmap:
    image = QPixmap(size)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(image.rect()))
    painter.end()
    return image


def pictures(look: dict, mood: str, shut: bool, size: QSize) -> dict:
    """Готовые слои. Тень ложится только на лицо, не вылезая за его контур."""
    result = {name: render(svg, size) for name, svg in layers(look, mood, shut).items()}
    painter = QPainter(result["base"])
    painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    painter.drawPixmap(0, 0, result.pop("shadow"))
    painter.end()
    return result


def portrait(look: dict, size: QSize, mood: str = "calm") -> QPixmap:
    """Неподвижный рисунок, например для кнопки выбора."""
    image = QPixmap(size)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    for layer in pictures(look, mood, False, size).values():
        painter.drawPixmap(0, 0, layer)
    painter.end()
    return image


def readable(path: str) -> bool:
    """Картинка есть, её размер разумный, и формат понятен."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > MAX_IMAGE:
            return False
    except OSError:
        return False
    return QImageReader(path).canRead()


def choose(level: str, scanning: bool, load: float, ram: float, quiet: float, now: str = "") -> str:
    """Настроение: сначала важное. now нужно, чтобы на границе нагрузки лицо не дёргалось."""
    if level == "critical":
        return "critical"
    if scanning:
        return "scan"
    if level == "warn":
        return "warn"
    if load >= (RESTED if now == "tired" else TIRED) or ram >= RAM_FULL:
        return "tired"
    return "sleep" if quiet >= SLEEP_AFTER else "calm"


class Mascot(QWidget):
    change_asked = Signal()
    hide_asked = Signal()

    def __init__(self, config: dict):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)  # окно можно сжимать как раньше
        self.level, self.scanning, self.load, self.ram = "", False, 0.0, 0.0
        self.mood, self.text, self.happy = "calm", "", False
        self.touched = self.ticked = time.monotonic()
        self.model, self.model_path, self.sent, self.opening = None, "", {}, False
        self.trusted = QTimer(self, singleShot=True, interval=8000)   # проработала столько: запуск удался
        self.trusted.timeout.connect(self._unmark)
        self.motor, self.expression = Motion(), "calm"   # expression: лицо, которое сейчас нарисовано
        self.cursor, self.cursor_moved = None, 0.0
        self.cache, self.movie, self.still, self.source = {}, None, None, None
        self.moving = QTimer(self, interval=FRAME, timerType=Qt.PreciseTimer)   # обычный таймер даёт рывки
        self.moving.timeout.connect(self._move)
        self.silence = QTimer(self, singleShot=True, interval=5000)
        self.silence.timeout.connect(self._quiet)
        self.dress(config)

    def dress(self, config, retry=False):
        """Применяет выбранного персонажа. retry: снова попробовать 3D после сбоя."""
        if retry:
            self._unmark()
        path = models.chosen(config["mascot_model"]) if config["mascot_who"] == "vrm" else ""
        if path != self.model_path or retry and not self.model:
            self._close_model()
            self.model_path = path
        self.look, self.motion = look_of(config), config["mascot_motion"]
        images = config["mascot_images"] if config["mascot_who"] == "image" else {}
        self.images = {mood: path for mood, path in images.items()
                       if mood in PHRASES and isinstance(path, str) and readable(path)}
        self.setAccessibleName(self.look["name"])
        self.source = None
        self._load()
        self._pace()
        self.restyle()

    def _open_model(self):
        """Запускает 3D при первом показе: программа, скрытая в фоне, память на него не тратит."""
        path = self.model_path
        try:
            self.opening = True      # создание окна вызывает события, второй раз сюда не заходим
            if not models.Guard.begin():
                self._model_failed("В прошлый раз 3D дало сбой, пока побуду рисованной")
                return
            from .model3d import Model
            self.model, self.sent = Model(path, self), {}
        except (ImportError, OSError):
            models.Guard.end()
            self._model_failed("3D здесь не работает")
            return
        finally:
            self.opening = False
        self.model.ready.connect(self._model_ready)
        self.model.failed.connect(lambda: self._model_failed("Модель не открылась"))
        self._place_model()
        self.model.show()

    def _model_ready(self):
        self.trusted.start()
        self._pace()
        if self.text:
            self.model.call("say", len(self.text))

    def _model_failed(self, text):
        had = self.model is not None
        self._close_model()
        if had:              # ошибка, а не падение программы: метка не нужна
            self._unmark()
        self.say(text)
        self._pace()

    def _close_model(self):
        self.trusted.stop()
        if self.model:
            self._unmark()
            self.model.close_model()
        self.model, self.model_path = None, ""

    @staticmethod
    def _unmark():
        models.Guard.end()

    def _place_model(self):
        top = max(0, min(BUBBLE, self.height() - SMALLEST))
        self.model.setGeometry(0, top, self.width(), self.height() - top)

    def _tell_model(self, shown, active):
        """Передаёт модели только изменения."""
        state = {"mood": self.face(), "fps": 0 if not (shown and self.motion) else 60 if active else 30}
        changed = {key: value for key, value in state.items() if self.sent.get(key) != value}
        if changed:
            self.model.call("set", changed)
            self.sent.update(changed)

    def shutdown(self):
        self._close_model()

    def face(self):
        return "happy" if self.happy and self.mood == "calm" else self.mood

    def _load(self):
        """Готовит картинку для настроения. Если своей нет, берётся картинка для спокойного."""
        path = self.images.get(self.face()) or self.images.get("calm")
        if path == self.source:
            return
        self.source = path
        if self.movie:
            self.movie.stop()
            self.movie.deleteLater()
        self.movie = self.still = None
        if not path:
            return
        reader = QImageReader(path)
        if reader.supportsAnimation() and reader.imageCount() != 1:
            self.movie = QMovie(path, parent=self)
            self.movie.frameChanged.connect(lambda _: self.update())
            self.movie.jumpToFrame(0)
        else:
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and max(size.width(), size.height()) > 600:  # большая картинка не нужна в памяти
                reader.setScaledSize(size.scaled(600, 600, Qt.KeepAspectRatio))
            self.still = QPixmap.fromImage(reader.read())
            if self.still.isNull():
                self.still = None

    def watch(self, level=None, scanning=None, cpu=None, ram=None):
        """Новые данные о компьютере."""
        self.level = self.level if level is None else level
        self.scanning = self.scanning if scanning is None else scanning
        self.ram = self.ram if ram is None else ram
        if cpu is not None:
            self.load += (cpu - self.load) * 0.2   # короткий всплеск не повод уставать
        mood = choose(self.level, self.scanning, self.load, self.ram,
                      time.monotonic() - self.touched, self.mood)
        if mood != self.mood:
            self.feel(mood)
            if mood not in ("calm", "sleep"):
                self.say(random.choice(PHRASES[mood]))

    def feel(self, mood):
        self.mood = mood
        self._refresh()

    def _refresh(self):
        self._load()
        self._pace()
        self.update()

    def wake(self):
        self.touched = time.monotonic()
        self.watch()

    def say(self, text):
        self.text = text
        self.silence.start()
        if self.model and self.model.loaded:
            self.model.call("say", len(text))
        self.update()

    def restyle(self):
        self.cache.clear()
        self.update()

    def _quiet(self):
        self.text, self.happy = "", False
        self._refresh()

    def _pace(self):
        """Включает только то, что сейчас нужно."""
        shown = self.isVisible() and self.fits()
        active = shown and self.motion and self.isActiveWindow()
        if shown and self.model_path and not self.model and not self.opening:
            self._open_model()
        if self.model:
            self.model.setVisible(shown)
            if self.model.loaded:
                self._tell_model(shown, active)
        if self.movie:
            if active and self.movie.state() == QMovie.NotRunning:
                self.movie.start()
            self.movie.setPaused(not active)
        if shown and self.motion:
            pace = FRAME if active and not self.movie else IDLE   # вне окна только ждём возвращения
            if not self.moving.isActive() or self.moving.interval() != pace:
                self.moving.start(pace)
        else:
            self.moving.stop()
        if not self.animated():
            self.expression = self.face()

    def animated(self):
        return self.moving.isActive() and self.moving.interval() == FRAME

    def _move(self):
        self._pace()
        now = time.monotonic()
        passed, self.ticked = now - self.ticked, now
        if not self.animated():
            return
        if self.model:
            if self.model.loaded:
                gaze = self._gaze(now)
                if gaze != self.sent.get("gaze"):
                    self.sent["gaze"] = gaze
                    self.model.call("look", *(gaze or (None, None)))
            return
        face = self.face()
        self.motor.feel(face)
        self.motor.step(passed, self._gaze(now))
        if face != self.expression:   # лицо меняется, пока глаза закрыты
            self.motor.blink()
            if self.motor.lid > 0.9 or not blinks(self.expression):
                self.expression = face
        self.update()

    def _gaze(self, now):
        """Направление на курсор, если он над окном и недавно двигался."""
        window, cursor = self.window(), QCursor.pos()
        if cursor != self.cursor:
            self.cursor, self.cursor_moved = cursor, now
        if now - self.cursor_moved > 2.5 or not window.rect().contains(window.mapFromGlobal(cursor)):
            return None
        place = self.mapFromGlobal(cursor)
        x, y = (place.x() - self.width() / 2) / 300, (place.y() - self.height() * 0.65) / 300
        return math.tanh(x), math.tanh(y)

    def showEvent(self, _):
        self._pace()

    def hideEvent(self, _):
        self._pace()

    def resizeEvent(self, _):
        if self.model:
            self._place_model()
        self._pace()

    def fits(self):
        return self.height() >= SMALLEST

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or not self.fits():
            return
        self.wake()
        self.happy = self.mood == "calm"   # при тревоге не до шуток
        self._refresh()
        self.say(random.choice(PHRASES["happy" if self.happy and random.random() < 0.5 else self.mood]))

    def contextMenuEvent(self, event):
        if not self.fits():
            return
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.addAction("Сменить персонажа…", self.change_asked.emit)
        menu.addAction("Спрятать", self.hide_asked.emit)
        menu.popup(event.globalPos())

    def frames(self, size, shut):
        """Слои для текущего лица."""
        key = self.expression, shut, size.width(), size.height()
        if key not in self.cache:
            if len(self.cache) >= 4:   # старые настроения и размеры не копим
                self.cache.clear()
            self.cache[key] = pictures(self.look, self.expression, shut, size)
        return self.cache[key]

    def paintEvent(self, _):
        if not self.fits():
            return
        height = min(HEIGHT * 0.9, max(SMALLEST, self.height() - BUBBLE), self.height())
        width = height * WIDTH / HEIGHT
        place = QRectF((self.width() - width) / 2, self.height() - height, width, height)
        now = self.motor.pose()   # в неактивном окне персонаж замирает там, где был
        if not self.motion:
            now = Motion().pose()
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        image = self.movie.currentPixmap() if self.movie else self.still
        if self.model:
            pass                 # модель рисует себя сама
        elif image is not None and not image.isNull():
            box = QRectF(QPointF(), image.size().scaled(QSize(self.width(), int(height)), Qt.KeepAspectRatio))
            box.moveCenter(place.center())
            box.moveBottom(place.bottom())
            p.save()
            if not self.movie:   # неподвижная картинка покачивается целиком
                dx, dy, tilt = now["layers"]["base"]
                p.translate(box.center().x() + dx, box.bottom())
                p.rotate(tilt * 0.5)
                p.scale(1, now["chest"])
                p.translate(-box.center().x(), -box.bottom())
            p.drawPixmap(box, image, QRectF(image.rect()))
            p.restore()
        else:
            self.paint_layers(p, place, now)
        if self.text:
            self.paint_text(p, place)

    def paint_layers(self, p, place, now):
        unit = place.width() / WIDTH
        lid = now["lid"] if self.animated() and blinks(self.expression) else 0
        shut = lid > 0.8
        images = self.frames((place.size() * self.devicePixelRatioF()).toSize(), shut)
        for name, image in images.items():
            dx, dy, tilt = now["layers"][name]
            p.save()
            p.translate(place.left(), place.top())
            p.scale(unit, unit)
            if name == "body":                    # дышит: растёт от нижнего края
                p.translate(0, HEIGHT)
                p.shear(-dx / 40, 0)              # верх идёт за головой
                p.scale(1, 1.08 * now["chest"])   # плечи вплотную к подбородку
                p.translate(0, -HEIGHT)
            else:
                p.translate(90 + dx, 128 + dy)    # наклон вокруг шеи
                p.rotate(tilt)
                p.translate(-90, -128)
            if name == "hair":                    # корни на месте, кончики отстают
                p.translate(0, 45)
                p.shear(now["sway"], 0)
                p.translate(0, -45)
            elif name == "eyes" and not shut:
                p.translate(0, 93)
                p.scale(1, 1 - lid)
                p.translate(0, -93)
            elif name == "extra":
                p.setOpacity(now["fade"] if self.animated() else 1)
            x, y, w, h = AREAS.get(name, (0, 0, WIDTH, HEIGHT))
            k, m = image.width() / WIDTH, image.height() / HEIGHT
            p.drawPixmap(QRectF(x, y, w, h), image, QRectF(x * k, y * m, w * k, h * m))
            p.restore()

    def paint_text(self, p, place):
        font = p.font()
        font.setPixelSize(12)
        p.setFont(font)
        room = QRectF(0, 0, self.width() - 16, 40)
        text = p.boundingRect(room, Qt.AlignCenter | Qt.TextWordWrap, self.text)
        box = text.adjusted(-8, -4, 8, 4)
        box.moveCenter(place.center())
        box.moveTop(max(1, place.top() - box.height() - 2))
        p.setPen(QColor(C.EDGE))
        p.setBrush(QColor(C.HOVER))
        p.drawRoundedRect(box, 9, 9)
        p.setPen(QColor(C.TEXT))
        p.drawText(box, Qt.AlignCenter | Qt.TextWordWrap, self.text)
