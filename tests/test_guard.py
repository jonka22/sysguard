import os
import tempfile
import time
import unittest
from pathlib import Path

from sysguard import config, packages
from sysguard.guard import FolderWatch
from sysguard.monitor import Monitor
from sysguard.packages import Updates


class FolderWatchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "old").write_text("1")
        self.now = time.time()
        self.watch = FolderWatch(folder.name, now=self.now)

    def poll(self, after):
        return [os.path.relpath(p, self.root) for p in self.watch.poll(self.now + after)]

    def test_new_file_once(self):
        self.assertEqual(self.poll(1), [])
        (self.root / "new").write_text("1")
        self.assertEqual([self.poll(t) for t in (2, 4, 7, 10)], [[], [], ["new"], []])

    def test_waits_for_download(self):
        path = self.root / "f"
        path.write_text("1")
        self.poll(1)
        path.write_text("12")
        self.assertEqual([self.poll(t) for t in (6, 7, 11)], [[], [], ["f"]])
        path.write_text("123")  # дописали после проверки
        self.assertEqual([self.poll(t) for t in (12, 13, 18)], [[], [], ["f"]])

    def test_partial_then_renamed(self):
        (self.root / "f.zip").touch()
        part = self.root / "f.zip.part"
        part.write_text("1")
        self.assertEqual([self.poll(t) for t in (1, 2, 9)], [[], [], []])
        part.rename(self.root / "f.zip")
        self.assertEqual([self.poll(t) for t in (10, 11, 16)], [[], [], ["f.zip"]])

    def test_moved_folder(self):
        with tempfile.TemporaryDirectory() as other:
            inner = Path(other) / "game" / "bin"
            inner.mkdir(parents=True)
            (inner / "x").write_text("1")
            (Path(other) / "game").rename(self.root / "game")
        self.poll(1)
        self.assertEqual(self.poll(6), ["game/bin/x"])

    def test_downloaded_while_closed(self):
        watch = FolderWatch(str(self.root), since=self.now - 100, now=self.now)
        watch.poll(self.now)
        self.assertEqual(watch.poll(self.now + 5), [str(self.root / "old")])


class UpdatesTest(unittest.TestCase):
    def rpm(self, *args):
        if args[0] == "-qf":
            return {"/etc/sudoers": "sudo 1000\n", "/etc/issue": "release 1000\n",
                    "/etc/passwd": "setup 5\n"}.get(args[-1], f"file {args[-1]} is not owned\n")
        if args[0] == "-qa":
            return "5 setup\n1000 sudo\n2000 clamd\n"
        return "..?......  c /etc/sudoers\n" if args[-1] == "sudo" else ""

    def test_explain(self):
        updates = Updates(self.rpm)
        self.assertEqual(updates.explain("/etc/issue", 995.5), ("release", True))
        self.assertEqual(updates.explain("/etc/sudoers", 1000), ("sudo", False))
        self.assertEqual(updates.explain("/etc/passwd", 2001.0), ("clamd", False))
        self.assertIsNone(updates.explain("/etc/passwd", 1500))
        self.assertIsNone(updates.explain("/etc/issue", 1500))

    def test_levels(self):
        monitor = Monitor(dict(config.DEFAULTS))
        monitor.updates = lambda: Updates(self.rpm)
        monitor.check_files({p: (0, 1) for p in ("/etc/issue", "/etc/passwd", "/etc/x")}, 0)
        monitor.check_files({"/etc/issue": (0, 1000 * 10**9), "/etc/passwd": (0, 2000 * 10**9),
                             "/etc/x": (0, 1500 * 10**9)}, 1)
        self.assertEqual([e.level for e in monitor.take_new()], ["info", "warn", "critical"])

    def test_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            lock, locks = Path(folder) / "lock", Path(folder) / "locks"
            lock.touch()
            inode = lock.stat().st_ino
            locks.write_text(f"1: POSIX  ADVISORY  READ 5 00:26:{inode} 0 EOF\n")
            self.assertFalse(packages.transaction_running(str(lock), str(locks)))
            locks.write_text(f"1: POSIX  ADVISORY  WRITE 5 00:26:{inode} 0 EOF\n")
            self.assertTrue(packages.transaction_running(str(lock), str(locks)))
