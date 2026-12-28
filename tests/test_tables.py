import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from sysguard.tables import Table


class TableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_selection_follows_row(self):
        table = Table([("PID", ""), ("CPU", ".0f")], 1, Qt.DescendingOrder)
        table.refresh({"a": (1, 50.0), "b": (2, 9.0), "c": (3, 10.0)})
        self.assertEqual([table.proxy.index(i, 0).data() for i in range(3)], ["1", "3", "2"])
        table.selectRow(2)
        self.assertEqual(table.selected_key(), "b")
        table.refresh({"b": (2, 99.0), "c": (3, 10.0), "d": (4, 1.0)})
        self.assertEqual(table.selected_key(), "b")
        self.assertEqual(table.proxy.index(0, 0).data(), "2")
        table.refresh({"c": (3, 10.0)})
        self.assertIsNone(table.selected_key())
