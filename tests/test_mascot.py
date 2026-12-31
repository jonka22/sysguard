import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from sysguard import character, config, mascot, models, motion
from sysguard.mascot_editor import MascotDialog


class MoodTest(unittest.TestCase):
    def test_important_first(self):
        self.assertEqual(mascot.choose("critical", True, 100, 100, 999), "critical")
        self.assertEqual(mascot.choose("warn", True, 100, 100, 999), "scan")
        self.assertEqual(mascot.choose("warn", False, 100, 100, 999), "warn")
        self.assertEqual(mascot.choose("", False, 100, 10, 999), "tired")
        self.assertEqual(mascot.choose("", False, 5, 10, 999), "sleep")
        self.assertEqual(mascot.choose("", False, 5, 10, 0), "calm")

    def test_no_flicker_near_limit(self):
        self.assertEqual(mascot.choose("", False, 70, 10, 0, "calm"), "calm")
        self.assertEqual(mascot.choose("", False, 70, 10, 0, "tired"), "tired")


def vrm(folder, name, tree):
    text = json.dumps(tree).encode()
    path = Path(folder) / name
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(text), len(text), b"JSON") + text)
    return path


class ModelsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_about(self):
        new = vrm(self.root, "a.vrm", {"extensions": {"VRMC_vrm": {"meta": {"name": "Аня", "authors": ["Я", "Ты"]}}}})
        old = vrm(self.root, "b.vrm", {"extensions": {"VRM": {"meta": {"title": "Боря", "author": "Он"}}}})
        vrm(self.root, "c.vrm", {"asset": {}})
        (self.root / "d.vrm").write_text("не модель")
        self.assertEqual(models.found(self.root), {str(new): {"name": "Аня", "author": "Я, Ты"},
                                                   str(old): {"name": "Боря", "author": "Он"}})

    def test_add_keeps_both(self):
        first = vrm(self.root, "a.vrm", {"extensions": {"VRM": {"meta": {"title": "1"}}}})
        folder = self.root / "models"
        self.assertEqual(models.add(first, folder), models.add(first, folder))
        first = vrm(self.root, "a.vrm", {"extensions": {"VRM": {"meta": {"title": "2"}}}})
        models.add(first, folder)
        self.assertEqual([i["name"] for i in models.found(folder).values()], ["2", "1"])

    def test_drawn_after_crash(self):
        """Метка с прошлого запуска: 3D не включается, пока пользователь не попросит снова."""
        app = QApplication.instance() or QApplication([])
        model = vrm(self.root, "a.vrm", {"extensions": {"VRM": {"meta": {"title": "1"}}}})
        mark = self.root / "mark"
        mark.touch()
        with mock.patch.object(models, "MARK", mark), mock.patch.object(models.Guard, "crashed", None):
            widget = mascot.Mascot(dict(config.DEFAULTS, mascot_who="vrm", mascot_model=str(model)))
            widget.resize(186, 200)
            widget.show()
            app.processEvents()
            self.assertIsNone(widget.model)
            self.assertTrue(mark.exists() and widget.text)
            widget.hide()
            widget.dress(dict(config.DEFAULTS, mascot_who="vrm", mascot_model=str(model)), retry=True)
            self.assertFalse(mark.exists())
            self.assertEqual(widget.model_path, str(model))


class MotionTest(unittest.TestCase):
    def test_smooth_even_when_mood_changes(self):
        motor, moods, last, speed = motion.Motion(seed=1), list(motion.HABITS), None, None
        self.assertEqual(set(moods), set(character.MOODS))
        for frame in range(30 * 120):
            if frame % 70 == 0:
                motor.feel(moods[frame // 70 % len(moods)])
            motor.step(1 / 30, (1, 1) if frame % 200 > 150 else None)
            pose = motor.pose()
            now = [v for name in motion.DEPTH for v in pose["layers"][name]] + [pose["sway"] * 100]
            if last:
                moved = [a - b for a, b in zip(now, last)]
                self.assertLess(max(map(abs, moved)), 1.5)          # точек за кадр
                if speed:
                    self.assertLess(max(abs(a - b) for a, b in zip(moved, speed)), 0.6)   # толчок
                speed = moved
            last = now
            self.assertTrue(0 <= pose["lid"] <= 1)

    def test_long_pause_does_not_jump(self):
        motor = motion.Motion(seed=1)
        motor.step(1)
        before = motor.pose()["layers"]["eyes"]
        motor.step(3600)
        self.assertLess(max(abs(a - b) for a, b in zip(before, motor.pose()["layers"]["eyes"])), 1)


class MascotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def config(self, **changes):
        return dict(config.DEFAULTS, **changes)

    def test_every_part_is_drawn(self):
        self.assertEqual(set(character.MOODS), set(mascot.PHRASES))
        looks = list(character.PRESETS.values())
        for key, (_, options) in character.PARTS.items():
            looks += [character.PRESETS["safi"] | {key: value} for value in options]
        for look in looks:
            self.assertEqual(character.clean(look), look)
            for mood in character.MOODS:
                for svg in character.layers(look, mood, blink=True).values():
                    self.assertTrue(QSvgRenderer(QByteArray(svg.encode())).isValid())

    def test_bad_look_is_replaced(self):
        look = character.clean({"hair": '#fff"/><image', "style": ["long"], "name": " ", "eyes": "#112233"})
        self.assertEqual(look, character.PRESETS["safi"] | {"eyes": "#112233"})
        self.assertEqual(character.clean(None), character.PRESETS["safi"])

    def test_timer_stops_when_hidden(self):
        widget = mascot.Mascot(self.config())
        widget.resize(186, 200)
        widget.show()
        self.assertTrue(widget.moving.isActive())
        widget.hide()
        self.assertFalse(widget.moving.isActive())

    def test_no_motion_when_disabled(self):
        widget = mascot.Mascot(self.config(mascot_motion=False))
        widget.resize(186, 200)
        widget.show()
        self.assertFalse(widget.moving.isActive())

    def test_short_spike_is_ignored(self):
        widget = mascot.Mascot(self.config())
        widget.watch(cpu=100)
        self.assertEqual(widget.mood, "calm")
        for _ in range(10):
            widget.watch(cpu=100)
        self.assertEqual(widget.mood, "tired")

    def test_own_images(self):
        with tempfile.TemporaryDirectory() as folder:
            path, gif = os.path.join(folder, "a.png"), os.path.join(folder, "a.gif")
            image = QPixmap(20, 30)
            image.fill("#ff0000")
            image.save(path)
            frame = b"!\xf9\x04\x00\x0a\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00"
            with open(gif, "wb") as file:
                file.write(b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\x00\x00\x00\x00\xff" + frame * 2 + b";")
            widget = mascot.Mascot(self.config(mascot_who="image", mascot_images={
                "calm": path, "warn": gif, "scan": "/нет/такого.png"}))
            self.assertIsNotNone(widget.still)
            widget.feel("warn")
            self.assertIsNotNone(widget.movie)
            widget.feel("scan")   # файла нет: берётся спокойная
            self.assertEqual(widget.source, path)
            widget.dress(self.config())
            self.assertIsNone(widget.source)

    def test_editing_preset_makes_own(self):
        dialog = MascotDialog(self.config(mascot_who="hana"))
        dialog.edit("ears", "cat")
        dialog.accept()
        self.assertEqual(dialog.result_config["mascot_who"], "own")
        self.assertEqual(dialog.result_config["mascot_look"], character.PRESETS["hana"] | {"ears": "cat"})
        self.assertEqual(character.PRESETS["hana"]["ears"], "bow")
