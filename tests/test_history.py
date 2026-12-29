import stat
import tempfile
import time
import unittest
from pathlib import Path

from sysguard import history
from sysguard.history import SLOT, History, Point

BASE = 10 ** 9 // SLOT * SLOT


def proc(name, cpu, memory, **more):
    return {"pid": 1, "name": name, "user": "me", "cpu": cpu, "rss": memory, **more}


class HistoryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "h.db"
        self.history = History(self.path)

    def feed(self, start, seconds, cpu=50, procs=(), target=None):
        for shift in range(0, seconds + 1, 2):
            (target or self.history).add(BASE + start + shift, cpu, 40, list(procs))
        (target or self.history).flush()

    def read(self):
        return self.history.read(BASE - 10 ** 6, BASE + 10 ** 6)

    def test_slots_and_restart(self):
        big = proc("brave", 80, 10 ** 9)
        self.feed(0, 100, 20, [big])
        self.feed(120, 100, 60, [big, proc("tiny", 0, 5)], target=History(self.path))
        point, = self.read()
        self.assertEqual((point.time, point.seconds, point.cpu, point.peak), (BASE, 200, 40, 60))
        self.assertEqual([p[0] for p in point.programs], ["brave"])
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_sleep_is_not_counted(self):
        self.feed(0, 20)
        self.feed(4000, 20)
        self.assertEqual([p.seconds for p in self.read()], [20, 20])

    def test_continuous_time_is_not_lost(self):
        self.feed(0, 900)
        self.assertEqual(sum(p.seconds for p in self.read()), 900)

    def test_old_removed(self):
        self.feed(-history.KEEP - 10 ** 5, 20)
        self.feed(0, 20)
        self.assertEqual(len(self.history.read(0, BASE + 10 ** 6)), 1)

    def test_clear_and_damage(self):
        self.feed(0, 20)
        self.history.clear()
        self.assertEqual(self.read(), [])
        self.path.write_bytes(b"not a database at all" * 100)
        self.assertEqual(self.read(), [])
        self.feed(0, 20)
        self.assertEqual(len(self.read()), 1)

    def test_analysis(self):
        def point(slot, cpu, ram=40, name="a"):
            return Point(BASE + slot * SLOT, 300, cpu, cpu, ram, [(name, cpu, 100)])
        points = [point(0, 10), point(1, 90), point(2, 80, name="b"), point(3, 10), point(5, 5, 90)]
        parts = history.heavy(points)
        self.assertEqual([[p.cpu for p in part] for part in parts], [[90, 80], [5]])
        self.assertEqual([item[:2] for item in history.top(points)], [("a", 23.0), ("b", 16.0)])
        self.assertEqual([(p.seconds, p.cpu) for p in history.merge(points, SLOT * 100)][0][0] > 0, True)
        self.assertEqual(sum(p.seconds for p in history.merge(points, 3600)), 1500)

    def test_period(self):
        now = time.mktime((2026, 12, 29, 15, 0, 0, 0, 0, -1))
        start, end = history.period("yesterday", now)
        self.assertEqual(time.localtime(start)[:4], (2026, 12, 28, 0))
        self.assertEqual(time.localtime(end)[:4], (2026, 12, 29, 0))
        self.assertEqual(round((history.period("month", now)[1] - history.period("month", now)[0]) / 86400), 30)

    def test_spent(self):
        self.assertEqual((history.spent(59 * 60), history.spent(3600 * 2 + 300)), ("59 мин", "2 ч 5 мин"))
