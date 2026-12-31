"""Объёмный персонаж: VRM-модель в отдельном процессе QtWebEngine. Доступа к сети у неё нет."""

import json
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineSettings,
                                     QWebEngineUrlRequestInterceptor)
from PySide6.QtWebEngineWidgets import QWebEngineView

PAGE = Path(__file__).parent / "assets" / "mascot3d"


class Gate(QWebEngineUrlRequestInterceptor):
    """Пропускает только саму страницу и выбранную модель."""

    def __init__(self, model, parent):
        super().__init__(parent)
        self.allowed = {str(PAGE / name) for name in ("index.html", "lib.js", "stage.js")} | {model}

    def interceptRequest(self, info):
        url = info.requestUrl()
        if url.scheme() in ("blob", "data"):     # текстуры изнутри модели
            return
        if not (url.isLocalFile() and url.toLocalFile() in self.allowed):
            info.block(True)


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == QWebEnginePage.ErrorMessageLevel:
            print("Персонаж:", message[:300])


class Model(QWebEngineView):
    ready = Signal()
    failed = Signal()

    def __init__(self, path: str, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)   # нажатия получает Mascot
        self.setFocusPolicy(Qt.NoFocus)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.path, self.loaded = path, False
        self.profile = QWebEngineProfile(self)               # без имени: на диск ничего не пишет
        self.gate = Gate(path, self)
        self.profile.setUrlRequestInterceptor(self.gate)
        page = Page(self.profile, self)
        page.setBackgroundColor(Qt.transparent)
        page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
        page.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)
        page.titleChanged.connect(self._title)
        page.renderProcessTerminated.connect(lambda *_: self.failed.emit())
        page.loadFinished.connect(self._open)
        self.setPage(page)
        self.load(QUrl.fromLocalFile(str(PAGE / "index.html")))

    def _open(self, ok):
        if ok:
            self.call("load", QUrl.fromLocalFile(self.path).toString(QUrl.FullyEncoded))
        else:
            self.failed.emit()

    def _title(self, title):
        if title == "ready":
            self.loaded = True
            self.ready.emit()
        elif title == "failed":
            self.failed.emit()

    def call(self, name, *values):
        self.page().runJavaScript(f"stage.{name}({', '.join(json.dumps(v) for v in values)})")

    def close_model(self):
        """Страница должна исчезнуть раньше профиля."""
        page = self.page()
        self.hide()
        self.setPage(None)
        page.deleteLater()
        self.deleteLater()
