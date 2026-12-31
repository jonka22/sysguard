"""Движение персонажа. Поза не задаётся формулой, а догоняет цель на пружинах, поэтому рывков нет."""

import math
import random

STEP = 1 / 120               # шаг расчёта, секунд
CLOSING, SHUT, OPENING = 0.08, 0.04, 0.16   # моргание, секунд
# Чем ближе слой к зрителю, тем сильнее он сдвигается при повороте головы
DEPTH = {"hair": -1.6, "base": 0.8, "cheeks": 2.4, "eyes": 2.4, "glasses": 2.8, "front": 1.7, "marks": 2.6}
# настроение: вдох и выдох в секундах, глубина, сколько держать взгляд, размах поворота, наклон вниз, наклон вбок
HABITS = {
    "calm": (4.2, 1.0, (2.0, 5.5), 0.55, 0.0, 2.2),
    "sleep": (5.5, 1.7, (6.0, 9.0), 0.08, 0.9, 1.0),
    "tired": (1.9, 1.9, (2.0, 4.0), 0.25, 0.45, 2.0),
    "scan": (3.6, 0.8, (1.1, 1.9), 0.8, 0.25, 1.2),
    "warn": (2.6, 1.0, (0.8, 2.0), 0.7, 0.0, 1.5),
    "critical": (2.2, 1.2, (1.5, 3.0), 0.2, 0.2, 0.8),
    "happy": (2.8, 1.1, (1.2, 2.2), 0.25, -0.1, 3.5),
}
LEAN = {"sleep": 4.0, "happy": 2.0}      # постоянный наклон головы, градусы


class Spring:
    """Догоняет цель. damp=1: без перелёта, меньше: с покачиванием."""

    def __init__(self, rate, damp=1.0):
        self.pull, self.drag = (2 * math.pi * rate) ** 2, 4 * math.pi * rate * damp
        self.value = self.speed = 0.0

    def step(self, target, dt):
        self.speed += ((target - self.value) * self.pull - self.speed * self.drag) * dt
        self.value += self.speed * dt


def breath(phase: float) -> float:
    """0..1: вдох быстрее выдоха."""
    if phase < 0.4:
        return (1 - math.cos(math.pi * phase / 0.4)) / 2
    return (1 + math.cos(math.pi * (phase - 0.4) / 0.6)) / 2


class Motion:
    def __init__(self, seed=None):
        self.random = random.Random(seed)
        self.mood = "calm"
        self.turn, self.nod, self.tilt = Spring(0.75), Spring(0.7), Spring(0.55)
        self.eye_x, self.eye_y = Spring(2.2), Spring(2.2)
        self.sway = Spring(0.8, 0.4)            # волосы отстают и мягко докачиваются
        self.trunk = Spring(0.8)
        self.chest, self.head = Spring(2), Spring(1.2)
        self.rate, self.depth = Spring(0.4), Spring(0.4)
        self.rate.value, self.depth.value = 1 / HABITS["calm"][0], 1.0
        self.goal, self.hold, self.side = (0.0, 0.0, 0.0), 1.5, 1
        self.phase = self.time = self.since = 0.0
        self.blinking, self.next_blink = None, 2.5

    def feel(self, mood):
        if mood != self.mood:
            self.mood, self.since, self.hold = mood, 0.0, 0.0

    def blink(self):
        if self.blinking is None:
            self.blinking = 0.0

    @property
    def lid(self) -> float:
        """0: глаза открыты, 1: закрыты."""
        t = self.blinking
        if t is None:
            return 0.0
        if t < CLOSING:
            return math.sin(math.pi / 2 * t / CLOSING)
        if t < CLOSING + SHUT:
            return 1.0
        return (1 + math.cos(math.pi * min(1, (t - CLOSING - SHUT) / OPENING))) / 2

    def _glance(self):
        """Куда посмотреть дальше и сколько там задержаться."""
        _, _, hold, reach, down, tilt = HABITS[self.mood]
        self.hold = self.random.uniform(*hold)
        if self.mood == "scan":
            self.side = -self.side
            turn = self.side * reach * self.random.uniform(0.7, 1)
        elif self.mood in ("calm", "happy") and self.random.random() < 0.35:
            turn = 0.0                          # часто смотрит прямо
        else:
            turn = self.random.uniform(-reach, reach)
        self.goal = (turn, down + self.random.uniform(-0.2, 0.2),
                     LEAN.get(self.mood, 0) + turn * tilt * 0.6 + self.random.uniform(-tilt, tilt) * 0.5)
        if abs(turn - self.turn.value) > 0.45 and self.random.random() < 0.5:
            self.blink()                        # при большом повороте люди часто моргают

    def step(self, dt: float, gaze=None):
        """gaze: (x, y) от -1 до 1, если есть за чем следить."""
        dt = min(dt, 0.1)                       # после паузы продолжаем с того же места
        for _ in range(max(1, round(dt / STEP))):
            self._step(dt / max(1, round(dt / STEP)), gaze)

    def _step(self, dt, gaze):
        self.time += dt
        self.since += dt
        self.hold -= dt
        if self.hold <= 0:
            self._glance()
        turn, nod, tilt = self.goal
        if gaze and self.mood in ("calm", "happy", "warn"):
            turn, nod, tilt = gaze[0] * 0.8, gaze[1] * 0.6, gaze[0] * 2
        period, depth = HABITS[self.mood][:2]
        self.rate.step(1 / period, dt)
        self.depth.step(depth, dt)
        self.phase = (self.phase + self.rate.value * dt) % 1
        air = breath(self.phase) * self.depth.value
        if self.mood == "happy":                # смешок, который быстро затихает
            fade = min(1, self.since / 0.25) * math.exp(-max(0, self.since - 0.8) * 1.6)
            air += 0.9 * fade * math.sin(2 * math.pi * 2.4 * self.since)
        self.eye_x.step(turn, dt)               # сначала глаза, за ними голова
        self.eye_y.step(nod, dt)
        self.turn.step(turn, dt)
        self.nod.step(nod, dt)
        self.tilt.step(tilt, dt)
        self.chest.step(air, dt)
        self.head.step(air, dt)                 # голова поднимается чуть позже груди
        self.trunk.step(self.turn.value, dt)    # корпус тянется за головой
        self.sway.step(-0.45 * self.turn.speed + 0.08 * self.tilt.speed + 0.28 * self.tilt.value   # вес тянет вниз
                       + 0.2 * math.sin(self.time * 0.9), dt)
        if self.blinking is not None:
            self.blinking += dt
            if self.blinking >= CLOSING + SHUT + OPENING:
                self.blinking = None
        self.next_blink -= dt
        if self.next_blink <= 0:
            self.blink()
            again = self.random.random() < 0.15     # иногда моргает дважды
            self.next_blink = 0.35 if again else self.random.uniform(2.2, 6.5)

    def pose(self) -> dict:
        """Слой: (сдвиг x, сдвиг y, наклон в градусах) в точках рисунка."""
        up = -1.1 * self.head.value
        result = {}
        for name, depth in DEPTH.items():
            x, y = self.turn.value, self.nod.value
            if name == "eyes":
                x, y = (x + self.eye_x.value) / 2, (y + self.eye_y.value) / 2
            result[name] = depth * x, depth * 0.7 * y + up, self.tilt.value
        extra, fade = (0.0, up, 0.0), 1.0
        if self.mood == "sleep":
            cycle = self.time / 3.6 % 1
            extra, fade = (2.5 * math.sin(cycle * 2 * math.pi), 8 - 16 * cycle, 0), math.sin(math.pi * cycle) ** 2
        elif self.mood in ("tired", "warn"):
            cycle = self.time / 2.6 % 1
            extra, fade = (0, up + 18 * cycle ** 2, 0), min(1, cycle * 6) * min(1, (1 - cycle) * 3)
        elif self.mood == "scan":
            extra = (-17 + 22 * self.turn.value, up + 1.5 * self.nod.value, 3 * self.turn.value)
        # у шеи корпус сдвигается почти как голова, у нижнего края стоит на месте
        result.update(body=(1.6 * self.trunk.value + 0.12 * self.tilt.value, 0, 0), extra=extra)
        return {"layers": result, "chest": 1 + 0.014 * self.chest.value, "sway": self.sway.value * 0.05,
                "fade": fade * min(1, self.since / 0.3), "lid": self.lid}
