"""Таблица с сортировкой и поиском, которая обновляется, не сбивая выделение."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView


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
        return format(value, self.columns[index.column()][1])

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section][0]
        return None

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
