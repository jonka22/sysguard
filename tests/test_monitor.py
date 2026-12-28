import os
import tempfile
import unittest
from pathlib import Path

from sysguard import config
from sysguard.monitor import Monitor, Sustain, diff, snapshot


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
            before = snapshot([folder])
            Path(path).write_text("22")
            self.assertEqual(diff(before, snapshot([folder])), [("изменён", path)])
            os.remove(path)
            self.assertEqual(diff(before, snapshot([folder])), [("удалён", path)])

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
