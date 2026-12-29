import os
import stat
import tempfile
import unittest
from pathlib import Path

from sysguard.quarantine import Quarantine, QuarantineError
from sysguard.scanner import Scanner
from sysguard.schedule import QUIET_TIME, Schedule


class QuarantineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.box = Quarantine(self.root / "box")
        self.file = self.root / "docs" / "bad.exe"
        self.file.parent.mkdir()
        self.file.write_text("virus")
        self.file.chmod(0o755)

    def test_add_and_restore(self):
        item = self.box.add(str(self.file), "Eicar")
        self.assertFalse(self.file.exists())
        stored = self.root / "box" / f"{item['id']}.bin"
        self.assertEqual(stat.S_IMODE(stored.stat().st_mode), 0)
        self.assertEqual(self.box.path(self.box.items()[0]), str(self.file))
        self.file.parent.rmdir()  # папку тем временем удалили
        self.assertEqual(self.box.restore(item), str(self.file))
        self.assertEqual((self.file.read_text(), stat.S_IMODE(self.file.stat().st_mode)), ("virus", 0o755))
        self.assertEqual(self.box.items(), [])

    def test_restore_keeps_existing_file(self):
        item = self.box.add(str(self.file), "Eicar")
        self.file.write_text("new")
        self.assertEqual(self.box.restore(item), str(self.file.with_name("bad (2).exe")))
        self.assertEqual(self.file.read_text(), "new")

    def test_delete(self):
        item = self.box.add(str(self.file), "Eicar")
        self.box.delete(item)
        self.assertEqual((self.box.items(), list((self.root / "box").glob("*.bin"))), ([], []))

    def test_refuses(self):
        link = self.root / "link"
        link.symlink_to(self.file)
        for path in (link, self.root / "none", self.file.parent):
            with self.assertRaises(QuarantineError):
                self.box.add(str(path), "x")
        self.assertTrue(self.file.exists())

    @unittest.skipIf(os.geteuid() == 0, "администратору запреты не мешают")
    def test_failed_move_keeps_file(self):
        self.file.parent.chmod(0o500)
        self.addCleanup(self.file.parent.chmod, 0o700)
        with self.assertRaises(QuarantineError):
            self.box.add(str(self.file), "x")
        self.assertEqual(self.file.read_text(), "virus")
        self.assertEqual(self.box.items(), [])

    def test_damaged_index_is_not_overwritten(self):
        self.box.add(str(self.file), "Eicar")
        self.box.index.write_text("{oops")
        self.file.write_text("other")
        with self.assertRaises(QuarantineError):
            self.box.add(str(self.file), "x")
        self.assertEqual((self.box.index.read_text(), self.file.read_text()), ("{oops", "other"))

    def test_scan_skips_quarantine(self):
        self.box.add(str(self.file), "Eicar")
        (self.root / "ok").write_text("1")
        files, _ = Scanner([str(self.root)], skip=self.root / "box").collect()
        self.assertEqual(list(files), [str(self.root / "ok")])


class ScheduleTest(unittest.TestCase):
    def run_for(self, seconds, cpu=5, period="weekly", last=0, battery=False, start=10**9, schedule=None):
        schedule = schedule or Schedule()
        return [t for t in range(0, seconds, 2) if schedule.ready(period, last, start + t, cpu, battery)]

    def test_waits_for_quiet(self):
        self.assertEqual(self.run_for(QUIET_TIME + 60), [QUIET_TIME])
        self.assertEqual(self.run_for(600, cpu=60), [])
        self.assertEqual(self.run_for(600, battery=True), [])
        self.assertEqual(self.run_for(600, period="off"), [])
        self.assertEqual(self.run_for(600, last=10**9 - 86400), [])
        self.assertEqual(self.run_for(600, last=10**9 - 86400 - 1, period="daily"), [QUIET_TIME])

    def test_retry_and_sleep(self):
        schedule = Schedule()
        self.assertEqual(len(self.run_for(3000, schedule=schedule)), 1)
        after = self.run_for(400, schedule=schedule, start=10**9 + 50000)  # после сна счёт с начала
        self.assertEqual(after, [QUIET_TIME])
