import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from sysguard import config, devices, diskuse, startup
from sysguard.monitor import Monitor


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class DevicesTest(Temp):
    def test_new_and_gone(self):
        table = self.root / "mounts"
        table.write_text("/dev/sda1 / btrfs rw 0 0\n")
        watch = devices.Watch(lambda: devices.mounted(str(table)))
        table.write_text("/dev/sda1 / btrfs rw 0 0\n/dev/sdb1 /run/media/me/MY\\040USB vfat rw 0 0\n")
        self.assertEqual(watch.poll(), ({"/run/media/me/MY USB": "MY USB"}, set()))
        self.assertEqual(watch.poll(), ({}, set()))
        table.write_text("")
        self.assertEqual(watch.poll(), ({}, {"/run/media/me/MY USB"}))


class StartupTest(Temp):
    ENTRY = "[Desktop Entry]\nName=App\nExec=app --x\nX-GNOME-Autostart-enabled=true\n[Desktop Action a]\nHidden=true\n"

    def test_switch(self):
        path = self.root / "app.desktop"
        path.write_text(self.ENTRY)
        entry, = startup.entries(self.root, self.root / "none")
        self.assertEqual((entry.name, entry.command, entry.enabled), ("App", "app --x", True))
        startup.switch(entry, False)
        entry, = startup.entries(self.root, self.root / "none")
        self.assertFalse(entry.enabled)
        startup.switch(entry, True)
        entry, = startup.entries(self.root, self.root / "none")
        self.assertTrue(entry.enabled)
        self.assertIn("[Desktop Action a]\nHidden=true", path.read_text())

    def test_services(self):
        (self.root / "default.target.wants").mkdir()
        for name in ("on.service", "off.service"):
            (self.root / name).write_text(f"[Unit]\nDescription=D {name}\n[Service]\nExecStart=/bin/x\n")
        (self.root / "default.target.wants" / "on.service").symlink_to(self.root / "on.service")
        found = startup.entries(self.root / "none", self.root)
        self.assertEqual([(e.name, e.enabled) for e in found], [("D on.service", True), ("D off.service", False)])

    def test_event(self):
        path = self.root / "evil.desktop"
        path.write_text("[Desktop Entry]\nName=Evil: /x\nExec=y\n")
        with mock.patch.object(startup, "DESKTOP", self.root):
            monitor = Monitor(dict(config.DEFAULTS))
            monitor.updates = None
            monitor.check_files({}, 0)
            monitor.check_files({str(path): (1,)}, 1)
            event, = monitor.take_new()
            self.assertEqual((event.level, event.text),
                             ("warn", f"Новая программа в автозапуске «Evil: x»: {path}"))
            monitor.expected.add(str(path))
            monitor.check_files({str(path): (2,)}, 2)
            self.assertEqual(monitor.take_new(), [])
            monitor.check_files({str(path): (3,)}, 3)
            self.assertEqual(len(monitor.take_new()), 1)


class DiskTest(Temp):
    def test_measure(self):
        (self.root / "a" / "b").mkdir(parents=True)
        (self.root / "a" / "b" / "big").write_bytes(os.urandom(300_000))
        (self.root / "a" / "small").write_bytes(os.urandom(50_000))
        os.link(self.root / "a" / "b" / "big", self.root / "copy")
        (self.root / "link").symlink_to("/usr")
        usage = diskuse.measure(str(self.root))
        root, a, b = str(self.root), str(self.root / "a"), str(self.root / "a" / "b")
        self.assertEqual(usage.folders[root], usage.folders[a] + usage.loose[root])
        self.assertTrue(350_000 <= usage.folders[root] < 450_000)
        self.assertIn(b, usage.children[a])
        self.assertEqual(usage.files[0][0] >= 300_000, True)
        self.assertEqual({path for _, path in usage.inside(a)} - {b}, {None})

    def test_cancel(self):
        stop = threading.Event()
        stop.set()
        with self.assertRaises(diskuse.Cancelled):
            diskuse.measure(str(self.root), stop)
