import os
import tempfile
import unittest

from sysguard import network, programs


class NetworkTest(unittest.TestCase):
    def test_describe(self):
        found = network.describe({("127.0.0.1", 631): "системная служба", ("::1", 631): "системная служба",
                                  ("0.0.0.0", 9000): "app", ("::ffff:127.0.0.1", 9001): "java",
                                  ("fe80::1%eth0", 9002): "x"})
        self.assertEqual([(p.port, p.local) for p in found],
                         [(9000, False), (9002, False), (631, True), (9001, True)])
        self.assertEqual(found[0].title, "App")
        self.assertIn("CUPS", found[2].title)
        self.assertEqual(len(found[2].addresses), 2)

    def test_owners(self):
        with tempfile.NamedTemporaryFile("w") as file:
            file.write("head\n 0: 0100007F:0277 00000000:0000 0A 0:0 00:0 0 0 0 1\n"
                       " 1: 0100007F:0050 00000000:0000 01 0:0 00:0 0 0 0 1\n")
            file.flush()
            self.assertEqual(network.owners((file.name, "/no/file")), {631: "root"})

    def test_read(self):
        ports, talks = network.read()
        self.assertTrue(all(ports.values()))
        self.assertTrue(all(talks))


class ProgramsTest(unittest.TestCase):
    def test_group(self):
        procs = [{"pid": 1, "name": "brave", "user": "me", "cpu": 40.0, "rss": 100},
                 {"pid": 2, "name": "brave", "user": "me", "cpu": 40.0, "rss": 50},
                 {"pid": 3, "name": "kworker/1", "user": "root", "cpu": 0.0, "kernel": True},
                 {"pid": 4, "name": "kworker/2", "user": "root", "cpu": 0.0, "kernel": True},
                 {"pid": 5, "name": "xyz", "user": "root", "cpu": 0.0},
                 {"pid": os.getpid(), "name": "python3", "user": "me", "cpu": 0.0, "own": True}]
        found = programs.group(procs, "me", 8)
        brave = found[("brave", "me")]
        self.assertEqual((brave.cpu, brave.memory, len(brave.members), brave.about),
                         (10.0, 150, 2, "Браузер"))
        self.assertEqual(len(found[(programs.KERNEL, "root")].members), 2)
        self.assertEqual(found[("xyz", "root")].about, "Системная служба")
        self.assertIn((programs.SELF, "me"), found)

    def test_size(self):
        self.assertEqual((programs.size(68), programs.size(0)), ("1 КБ", "0 МБ"))
        self.assertEqual((programs.size(5 * 1024 ** 2), programs.size(1.5 * 1024 ** 3)), ("5 МБ", "1.5 ГБ"))
