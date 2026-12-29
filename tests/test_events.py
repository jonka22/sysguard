import tempfile
import time
import unittest
from pathlib import Path

from sysguard.events import advice, attention, group
from sysguard.monitor import Event
from sysguard.store import Store

NOW = time.mktime((2026, 12, 29, 15, 0, 0, 0, 0, -1))


def event(text, category="Файлы", level="warn", back=0):
    return Event(NOW - back, level, category, text)


class EventsTest(unittest.TestCase):
    def test_grouping(self):
        events = [event("Процессор: загрузка 91%", "Ресурсы", back=86400 * 2),
                  event("Процесс a (PID 1) грузит CPU: 95%", "Ресурсы", back=30),
                  event("Файл изменён: /etc/a", back=20),
                  event("Процесс a (PID 2) грузит CPU: 99%", "Ресурсы", back=10)]
        groups = group(events)
        self.assertEqual([len(g.events) for g in groups], [2, 1, 1])
        self.assertIn("PID 2", groups[0].last.text)
        self.assertEqual(groups[1].path, "/etc/a")

    def test_attention(self):
        threat = event("Возможная угроза X: /a", "Проверка", "critical", 50)
        gone = event("Возможная угроза X: /gone", "Проверка", "critical", 50)
        load = event("Процессор: загрузка 91%", "Ресурсы", back=700)
        old_scan = event("Файрвол выключен", "Проверка", back=500)
        file = event("Файл изменён: /etc/a", back=40)
        info = event("Закрыт порт 1 на ::", "Сеть", "info")

        def texts(state):
            groups = attention([load, old_scan, threat, gone, file, info], state, NOW,
                               exists=lambda path: path != "/gone")
            return [g.last.text for g in groups]

        self.assertEqual(texts({}), [threat.text, file.text, old_scan.text])
        self.assertEqual(texts({"scan": {"started": NOW - 100}}), [threat.text, file.text])
        self.assertEqual(texts({"resolved": [threat.text], "seen": NOW - 45}), [file.text])
        self.assertEqual(texts({"seen": NOW}), [])

    def test_advice(self):
        self.assertIn("freshclam", advice("Базы вирусов старше недели"))
        self.assertIn("только с этого", advice("Открыт порт 80 на 127.0.0.1 (x)"))
        self.assertEqual(advice("что-то новое"), "")

    def test_damaged_state(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            self.assertEqual((store.load_state(), store.load_ignored()), ({}, []))
            store.state_path.write_text("[1")
            store.ignored_path.write_text('[{"path": "x"}, 5]')
            self.assertEqual((store.load_state(), store.load_ignored()), ({}, []))
