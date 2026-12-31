"""Окно выбора персонажа: 3D-модель, готовые, свой из редактора или своя картинка."""

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImageReader
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QDialog, QFileDialog, QGridLayout, QHBoxLayout,
                               QLineEdit, QMessageBox, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout,
                               QWidget)

from . import models
from .character import COLORS, PARTS, PRESETS, clean, surprise
from .mascot import Mascot, portrait, readable
from .views import Elided, button, label

THUMB = QSize(72, 68)
MOODS = {"calm": "Спокойно", "happy": "Радость", "sleep": "Сон", "tired": "Устаёт", "scan": "Проверка",
         "warn": "Тревога", "critical": "Угроза"}


class MascotDialog(QDialog):
    """После accept() выбор лежит в result_config."""

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Персонаж")
        self.who = config["mascot_who"]
        if self.who not in ("vrm", *PRESETS, "own", "image"):
            self.who = "safi"
        self.own = clean(config["mascot_look"]) if config["mascot_look"] else dict(PRESETS["safi"], name="Мой")
        self.images = {m: p for m, p in config["mascot_images"].items() if m in MOODS and isinstance(p, str)}
        self.motion = config["mascot_motion"]
        self.model = models.chosen(config["mascot_model"])

        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(14)
        row = QHBoxLayout()
        self.people = QButtonGroup(self)
        self.buttons = {}
        for who in ("vrm", *PRESETS, "own", "image"):
            item = QPushButton(checkable=True, objectName="person")
            item.setIconSize(THUMB)
            item.setFixedSize(92, 84)
            self.people.addButton(item)
            self.buttons[who] = item
            item.clicked.connect(lambda _, w=who: self.pick(w))
            title = "Объёмный" if who == "vrm" else "Свой" if who == "own" else "Картинка" if who == "image" else PRESETS[who]["name"]
            item.setAccessibleName(title)
            cell = QVBoxLayout()
            cell.setSpacing(4)
            cell.addWidget(item)
            cell.addWidget(label(title, "small"), 0, Qt.AlignHCenter)
            row.addLayout(cell)
            if who in PRESETS:
                item.setIcon(self.picture(PRESETS[who]))
        self.buttons["image"].setText("GIF\nPNG")
        self.buttons["vrm"].setText("3D")
        box.addLayout(row)

        middle = QHBoxLayout()
        middle.setSpacing(20)
        left = QVBoxLayout()
        self.preview = Mascot(self.choice())
        self.preview.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.preview.setFixedSize(220, 210)
        left.addWidget(self.preview, 0, Qt.AlignHCenter)
        left.addWidget(label("Посмотреть настроение:", "small"))
        moods = QGridLayout()
        moods.setSpacing(6)
        self.mood_group = QButtonGroup(self)
        for index, (mood, title) in enumerate(MOODS.items()):
            chip = QPushButton(title, checkable=True, objectName="chip", checked=mood == "calm")
            chip.clicked.connect(lambda _, m=mood: self.preview.feel(m))
            self.mood_group.addButton(chip)
            moods.addWidget(chip, index // 2, index % 2)
        left.addLayout(moods)
        left.addStretch()
        middle.addLayout(left)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.editor())
        self.pages.addWidget(self.image_page())
        self.pages.addWidget(self.model_page())
        middle.addWidget(self.pages, 1)
        box.addLayout(middle, 1)

        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("Отмена", self.reject))
        row.addWidget(button("Сохранить", self.accept, "primary"))
        box.addLayout(row)
        self.pick(self.who)

    def picture(self, look):
        ratio = self.devicePixelRatioF()
        image = portrait(look, (THUMB * ratio))
        image.setDevicePixelRatio(ratio)
        return QIcon(image)

    def editor(self):
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(10)
        self.name = QLineEdit(maxLength=20)
        self.name.textEdited.connect(lambda text: self.edit("name", text))
        grid.addWidget(label("Имя"), 0, 0)
        grid.addWidget(self.name, 0, 1)
        self.chips, self.swatches = {}, {}
        for line, (key, (title, options)) in enumerate(PARTS.items(), 1):
            group, row = QButtonGroup(self), QHBoxLayout()
            row.setSpacing(6)
            for value, text in options.items():
                chip = QPushButton(text, checkable=True, objectName="chip")
                chip.clicked.connect(lambda _, k=key, v=value: self.edit(k, v))
                group.addButton(chip)
                self.chips[key, value] = chip
                row.addWidget(chip)
            row.addStretch()
            grid.addWidget(label(title), line, 0)
            grid.addLayout(row, line, 1)
        for line, (key, title) in enumerate(COLORS.items(), len(PARTS) + 1):
            swatch = QPushButton()
            swatch.setAccessibleName(title)
            swatch.setFixedSize(84, 28)
            swatch.clicked.connect(lambda _, k=key: self.paint(k))
            self.swatches[key] = swatch
            grid.addWidget(label(title), line, 0)
            grid.addWidget(swatch, line, 1)
        line = grid.rowCount()
        grid.addWidget(button("Случайная внешность", self.shuffle), line, 1, Qt.AlignLeft)
        grid.addWidget(label("Если поменять готового персонажа, изменения сохранятся как «Свой».",
                             "small", wrap=True), line + 1, 0, 1, 2)
        grid.setRowStretch(line + 2, 1)
        return page

    def image_page(self):
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(10)
        grid.addWidget(label("Выбери GIF или картинку с любимым персонажем. Лучше всего смотрится прозрачный фон. "
                             "Хватит одной, для «Спокойно», остальные по желанию. Файлы остаются на своих местах "
                             "и никуда не отправляются.", "muted", wrap=True), 0, 0, 1, 4)
        self.image_rows = {}
        for line, (mood, title) in enumerate(MOODS.items(), 1):
            path = Elided("small")
            remove = button("Убрать", lambda m=mood: self.set_image(m, None))
            grid.addWidget(label(title), line, 0)
            grid.addWidget(path, line, 1)
            grid.addWidget(button("Выбрать…", lambda m=mood: self.browse(m)), line, 2)
            grid.addWidget(remove, line, 3)
            self.image_rows[mood] = path, remove
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(len(MOODS) + 1, 1)
        return page

    def model_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        box.addWidget(label("Живая 3D-модель: волосы и одежда движутся сами, есть мимика и жесты. "
                            "Нагружает компьютер сильнее рисованных.", "muted", wrap=True))
        self.model_group, self.model_box = QButtonGroup(self), QVBoxLayout()
        self.model_box.setSpacing(6)
        box.addLayout(self.model_box)
        box.addWidget(button("Добавить модель VRM…", self.add_model), 0, Qt.AlignLeft)
        box.addWidget(label("Своего персонажа можно сделать в бесплатной программе VRoid Studio, готовые есть на "
                            "сайте hub.vroid.com. Смотри на условия автора модели.", "small", wrap=True))
        box.addStretch()
        self.list_models()
        return page

    def list_models(self):
        while self.model_box.count():
            old = self.model_box.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        items = models.found()
        if self.model and self.model not in items:
            items[self.model] = models.about(self.model)
        for path, info in items.items():
            chip = QPushButton(info["name"] + (f"  •  {info['author']}" if info["author"] else ""),
                               checkable=True, objectName="chip", checked=path == self.model)
            chip.clicked.connect(lambda _, p=path: self.pick_model(p))
            self.model_group.addButton(chip)
            self.model_box.addWidget(chip, 0, Qt.AlignLeft)
        if not items:
            self.model_box.addWidget(label("Моделей пока нет", "muted"))

    def pick_model(self, path):
        self.model = path
        self.show_choice()

    def add_model(self):
        path, _ = QFileDialog.getOpenFileName(self, "Модель персонажа", os.path.expanduser("~"), "Модели (*.vrm)")
        if not path:
            return
        if not models.about(path):
            QMessageBox.warning(self, "SysGuard", "Это не модель VRM, или она больше 200 МБ.")
            return
        try:
            self.model = models.add(path)
        except OSError as error:
            QMessageBox.warning(self, "SysGuard", f"Не удалось скопировать модель: {error.strerror}")
            return
        self.list_models()
        self.show_choice()

    def look(self):
        return PRESETS.get(self.who, self.own)

    def choice(self):
        return {"mascot_who": self.who, "mascot_look": dict(self.own), "mascot_images": dict(self.images),
                "mascot_motion": self.motion, "mascot_model": self.model}

    def pick(self, who):
        self.who = who
        self.pages.setCurrentIndex({"image": 1, "vrm": 2}.get(who, 0))
        self.show_choice()

    def show_choice(self):
        look = self.look()
        self.buttons[self.who].setChecked(True)
        self.buttons["own"].setIcon(self.picture(self.own))
        if self.name.text() != look["name"]:
            self.name.setText(look["name"])
        for key in PARTS:
            self.chips[key, look[key]].setChecked(True)
        for key, swatch in self.swatches.items():
            swatch.setStyleSheet(f"background: {look[key]}; border: 1px solid #808080; border-radius: 8px;")
        for mood, (path, remove) in self.image_rows.items():
            chosen = self.images.get(mood)
            path.set_full(os.path.basename(chosen) if chosen else "не выбрана")
            remove.setVisible(chosen is not None)
        self.preview.dress(self.choice())

    def edit(self, key, value):
        self.own = dict(self.look()) | {key: value}
        self.who = "own"
        self.show_choice()

    def paint(self, key):
        color = QColorDialog.getColor(QColor(self.look()[key]), self, COLORS[key])
        if color.isValid():
            self.edit(key, color.name())

    def shuffle(self):
        self.own, self.who = surprise(self.own["name"]), "own"
        self.show_choice()

    def browse(self, mood):
        formats = {bytes(f).decode() for f in QImageReader.supportedImageFormats()}
        masks = " ".join(f"*.{f}" for f in ("gif", "webp", "png", "jpg", "jpeg") if f in formats)
        path, _ = QFileDialog.getOpenFileName(self, "Картинка для персонажа", os.path.expanduser("~"),
                                              f"Картинки ({masks})")
        if path:
            self.set_image(mood, path)

    def set_image(self, mood, path):
        if path is None:
            self.images.pop(mood, None)
        elif readable(path):
            self.images[mood] = path
        else:
            QMessageBox.warning(self, "SysGuard", "Эту картинку не открыть: она повреждена или больше 30 МБ.")
            return
        self.show_choice()

    def done(self, result):
        self.preview.shutdown()
        super().done(result)

    def accept(self):
        if self.who == "vrm" and not self.model:
            QMessageBox.information(self, "SysGuard", "Сначала добавь модель VRM.")
            return
        if self.who == "image" and not self.images.get("calm"):
            QMessageBox.information(self, "SysGuard", "Выбери картинку хотя бы для «Спокойно».")
            return
        self.own = clean(self.own)
        self.result_config = self.choice()
        super().accept()
