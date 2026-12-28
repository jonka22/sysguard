import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sysguard import autostart, config
from sysguard import monitor as monitor_module
from sysguard.monitor import Event, Monitor, Sustain, diff, snapshot
from sysguard.store import MAX_EVENTS, Store


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.monitor = Monitor(dict(config.DEFAULTS))

    def texts(self):
        return [e.text for e in self.monitor.take_new()]

    def test_sustain_fires_once(self):
        s = Sustain()
        self.assertFalse(s.check("a", True, 0, 10))
        self.assertTrue(s.check("a", True, 10, 10))
        self.assertFalse(s.check("a", True, 20, 10))
        s.check("a", False, 21, 10)
        self.assertFalse(s.check("a", True, 22, 10))

    def test_cpu_alert(self):
        for now in (0, 5, 10, 15):
            self.monitor.check_resources(99, 10, [], now)
        self.assertEqual(len(self.texts()), 1)

    def test_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a")
            Path(path).write_text("1")
            before, _ = snapshot([folder])
            Path(path).write_text("22")
            self.assertEqual(diff(before, snapshot([folder])[0]), [("изменён", path)])
            os.remove(path)
            self.assertEqual(diff(before, snapshot([folder])[0]), [("удалён", path)])

    def test_new_port(self):
        self.monitor.check_ports({}, 0)
        self.monitor.check_ports({("0.0.0.0", 4444): "nc"}, 1)
        self.assertEqual(self.texts(), ["Открыт порт 4444 на 0.0.0.0 (nc)"])

    def test_bruteforce(self):
        line = "Failed password for invalid user admin from 10.0.0.5 port 5555 ssh2"
        for now in range(8):
            self.monitor.check_login(line, now)
        self.assertEqual(len(self.texts()), 1)

    def test_bad_config_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "c.json"
            path.write_text('{"cpu_limit": "много", "sustain": 20}')
            loaded = config.load(path)
            self.assertEqual((loaded["cpu_limit"], loaded["sustain"]), (90, 20))

    def test_forged_mtime_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a"
            path.write_text("1")
            before, _ = snapshot([folder])
            info = path.stat()
            path.write_text("2")
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertEqual(diff(before, snapshot([folder])[0]), [("изменён", str(path))])

    def test_big_folder_does_not_hide_others(self):
        with tempfile.TemporaryDirectory() as big, tempfile.TemporaryDirectory() as small, \
                mock.patch.object(monitor_module, "MAX_FILES", 3):
            for i in range(5):
                (Path(big) / str(i)).touch()
            target = Path(small) / "b"
            target.touch()
            files, truncated = snapshot([big, small])
            self.assertIn(str(target), files)
            self.assertEqual(truncated, [big])

    def test_new_watch_list_is_baseline(self):
        self.monitor.check_files({"/a": (1,)}, 0, ["/a"])
        self.monitor.check_files({"/b": (1,)}, 1, ["/b"])
        self.assertEqual(self.texts(), [])
        self.monitor.check_files({}, 2, ["/b"])
        self.assertEqual(self.texts(), ["Файл удалён: /b"])

    def test_disk_alert(self):
        for now in (0, 10, 20):
            self.monitor.check_resources(0, 0, [], now, 95)
        self.assertEqual(self.texts(), ["Диск заполнен на 95%"])

    def test_speed(self):
        self.assertEqual(self.monitor.speed((100, 100), 0), (0.0, 0.0))
        self.assertEqual(self.monitor.speed((300, 50), 2), (100.0, 0.0))

    def test_offline_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            Monitor(dict(config.DEFAULTS), store).check_files({"/a": (1, 2)}, 0, ["/a"])
            second = Monitor(dict(config.DEFAULTS), store)
            second.check_files({"/a": (1, 3)}, 1, ["/a"])
            texts = [e.text for e in second.take_new()]
            self.assertEqual(texts, ["Файл изменён (пока SysGuard был закрыт): /a"])
            self.assertEqual([e.text for e in store.load_events()], texts)

    def test_history_limit_and_damage(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            for i in range(MAX_EVENTS + 5):
                store.add_event(Event(i, "info", "Сеть", str(i)))
            with open(store.events_path, "a") as file:
                file.write('{"time": 1, "lev')
            events = store.load_events()
            self.assertEqual((len(events), events[-1].text), (MAX_EVENTS, str(MAX_EVENTS + 4)))
            store.clear_events()
            self.assertEqual(store.load_events(), [])

    def test_autostart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "autostart" / "s.desktop"
            autostart.set_enabled(True, path)
            self.assertIn("--hidden", path.read_text())
            autostart.set_enabled(False, path)
            self.assertFalse(autostart.enabled(path))
