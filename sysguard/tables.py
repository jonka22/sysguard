"""Таблица с сортировкой и поиском, которая обновляется, не сбивая выделение."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QStyledItemDelegate, QTableView

from .style import ACCENT, CRITICAL, LINE, WARN


class RowModel(QAbstractTableModel):
    """Строки опознаются по ключу, поэтому выделение остаётся на том же процессе."""

    def __init__(self, columns: list[tuple], parent=None):
        super().__init__(parent)
        self.columns = columns  # (заголовок, формат)
        self.keys, self.rows = [], {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.keys)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role not in (Qt.DisplayRole, Qt.UserRole):
            return None
        value = self.rows[self.keys[index.row()]][index.column()]
        if role == Qt.UserRole:  # для сортировки: числа как числа
            return value.lower() if isinstance(value, str) else value
        shown = self.columns[index.column()][1]
        return shown(value) if callable(shown) else format(value, shown)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section][0]
        return None

    def rename(self, column: int, title: str):
        if self.columns[column][0] != title:
            self.columns[column] = (title, *self.columns[column][1:])
            self.headerDataChanged.emit(Qt.Horizontal, column, column)

    def update(self, rows: dict):
        for i in range(len(self.keys) - 1, -1, -1):
            if self.keys[i] not in rows:
                self.beginRemoveRows(QModelIndex(), i, i)
                del self.rows[self.keys.pop(i)]
                self.endRemoveRows()
        new = [key for key in rows if key not in self.rows]
        self.rows.update({key: rows[key] for key in self.keys})
        if self.keys:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self.keys) - 1, len(self.columns) - 1))
        if new:
            self.beginInsertRows(QModelIndex(), len(self.keys), len(self.keys) + len(new) - 1)
            self.keys += new
            self.rows.update({key: rows[key] for key in new})
            self.endInsertRows()


class Bar(QStyledItemDelegate):
    """Полоска под числом: сразу видно, кто занимает больше всех."""

    def __init__(self, whole, parent=None):
        super().__init__(parent)
        self.whole = whole

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        share = min(1.0, (index.data(Qt.UserRole) or 0) / self.whole)
        area = option.rect.adjusted(8, option.rect.height() - 7, -24, -4)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(LINE))
        painter.drawRoundedRect(area, 1.5, 1.5)
        if share > 0.004:
            area.setWidth(max(3, int(area.width() * share)))
            painter.setBrush(QColor(CRITICAL if share >= 0.9 else WARN if share >= 0.5 else ACCENT))
            painter.drawRoundedRect(area, 1.5, 1.5)
        painter.restore()


class Table(QTableView):
    def __init__(self, columns, sort_column, order=Qt.AscendingOrder):
        super().__init__()
        self.source = RowModel(columns, self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.source)
        self.proxy.setSortRole(Qt.UserRole)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.setModel(self.proxy)
        self.setSortingEnabled(True)
        self.sortByColumn(sort_column, order)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setShowGrid(False)

    def refresh(self, rows: dict):
        # Иначе Qt перенёс бы выделение исчезнувшей строки на соседнюю
        key = self.selected_key()
        if key is not None and key not in rows:
            self.selectionModel().clear()
        self.source.update(rows)

    def selected_key(self):
        rows = self.selectionModel().selectedRows()
        return self.source.keys[self.proxy.mapToSource(rows[0]).row()] if rows else None
