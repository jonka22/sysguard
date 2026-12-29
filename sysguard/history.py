"""История нагрузки: сколько и какие программы занимали компьютер. Хранится только здесь.

Записываются имена программ и числа. Окна, сайты, файлы и команды не записываются."""

import os
import sqlite3
import sys
import threading
import time
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from . import programs

SLOT = 300            # секунд в одной точке истории
FLUSH = 60            # как часто писать на диск
KEEP = 30 * 86400
TOP = 6               # программ на точку: по процессору и столько же по памяти
MIN_CPU, MIN_MEMORY = 0.5, 150 * 1024 ** 2   # меньшее не интересно
HEAVY_CPU, HEAVY_RAM = 60, 85                # %, начиная с которых компьютер мог тормозить


@dataclass
class Point:
    time: int
    seconds: float     # сколько из этого времени шло наблюдение
    cpu: float
    peak: float
    ram: float
    programs: list[tuple] = field(default_factory=list)   # (имя, процессор %, память), по убыванию


class History:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()   # пишет фоновый поток, читает и очищает окно
        self.cleaned = 0.0
        self._reset()

    def _reset(self):
        self.last = self.started = None
        self.seconds = self.cpu = self.ram = self.peak = 0.0
        self.usage = defaultdict(lambda: [0.0, 0])

    def add(self, now: float, cpu: float, ram: float, procs: list[dict]) -> None:
        with self.lock:
            if self.last is None or not 0 < now - self.last < 30:  # запуск, сон или перевод часов
                self._flush()
                self.last = self.started = now
                return
            if now // SLOT != self.last // SLOT or now - self.started >= FLUSH:
                last = self.last
                self._flush()
                self.last, self.started = last, now
            step = now - self.last
            self.last = now
            self.seconds += step
            self.cpu += cpu * step
            self.ram += ram * step
            self.peak = max(self.peak, cpu)
            totals = defaultdict(lambda: [0.0, 0])
            for (name, _), program in programs.group(procs, "", os.cpu_count() or 1).items():
                totals[name][0] += program.cpu
                totals[name][1] += program.memory
            for name, (load, memory) in totals.items():
                entry = self.usage[name]
                entry[0] += load * step
                entry[1] = max(entry[1], memory)

    def flush(self) -> None:
        with self.lock:
            self._flush()

    def _flush(self):
        """Прибавляет накопленное к текущей точке, поэтому перезапуск её не портит."""
        if self.seconds:
            slot = int(self.last // SLOT * SLOT)
            by_cpu = sorted(self.usage, key=lambda n: self.usage[n][0], reverse=True)[:TOP]
            by_memory = sorted(self.usage, key=lambda n: self.usage[n][1], reverse=True)[:TOP]
            chosen = [n for n in {*by_cpu, *by_memory} if self.usage[n][0] / self.seconds >= MIN_CPU
                      or self.usage[n][1] >= MIN_MEMORY]

            def write(db):
                db.execute("INSERT INTO load VALUES (?, ?, ?, ?, ?) ON CONFLICT (time) DO UPDATE SET "
                           "seconds = seconds + excluded.seconds, cpu = cpu + excluded.cpu, "
                           "peak = max(peak, excluded.peak), ram = ram + excluded.ram",
                           (slot, self.seconds, self.cpu, self.peak, self.ram))
                db.executemany("INSERT INTO usage VALUES (?, ?, ?, ?) ON CONFLICT (time, name) DO UPDATE "
                               "SET cpu = cpu + excluded.cpu, memory = max(memory, excluded.memory)",
                               [(slot, name, *self.usage[name]) for name in chosen])
                if abs(self.last - self.cleaned) > 3600:
                    self.cleaned = self.last
                    for table in ("load", "usage"):
                        db.execute(f"DELETE FROM {table} WHERE time < ?", (self.last - KEEP,))
            self._run(write)
        self._reset()

    def read(self, start: float, end: float) -> list[Point]:
        def query(db):
            points = {row[0]: Point(row[0], row[1], row[2] / row[1], row[3], row[4] / row[1])
                      for row in db.execute("SELECT * FROM load WHERE time >= ? AND time < ? AND seconds > 0 "
                                            "ORDER BY time", (start, end))}
            for moment, name, cpu, memory in db.execute(
                    "SELECT * FROM usage WHERE time >= ? AND time < ? ORDER BY cpu DESC", (start, end)):
                if moment in points:
                    points[moment].programs.append((name, cpu / points[moment].seconds, memory))
            return list(points.values())
        with self.lock:
            return self._run(query) or []

    def clear(self) -> None:
        with self.lock:
            self._reset()
            for suffix in ("", "-journal"):
                Path(f"{self.path}{suffix}").unlink(missing_ok=True)

    def _run(self, action):
        """Сбой истории не должен мешать наблюдению."""
        try:
            return self._open(action)
        except sqlite3.OperationalError as error:  # занято или нет места: пропускаем
            print(f"SysGuard: история нагрузки: {error}", file=sys.stderr)
        except sqlite3.DatabaseError:              # файл испорчен: начинаем заново
            self.path.unlink(missing_ok=True)
        except OSError as error:
            print(f"SysGuard: история нагрузки: {error}", file=sys.stderr)
        return None

    def _open(self, action):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS load (time INTEGER PRIMARY KEY, seconds REAL, "
                       "cpu REAL, peak REAL, ram REAL)")
            db.execute("CREATE TABLE IF NOT EXISTS usage (time INTEGER, name TEXT, cpu REAL, "
                       "memory INTEGER, PRIMARY KEY (time, name)) WITHOUT ROWID")
            return action(db)


def period(name: str, now: float) -> tuple[float, float]:
    """Границы: today, yesterday, week, month. Сутки считаются по местному времени."""
    def midnight(shift):
        day = time.localtime(now)
        return time.mktime((day.tm_year, day.tm_mon, day.tm_mday + shift, 0, 0, 0, 0, 0, -1))
    first, last = {"today": (0, 1), "yesterday": (-1, 0), "week": (-6, 1), "month": (-29, 1)}[name]
    return midnight(first), midnight(last)


def merge(points: list[Point], size: int) -> list[Point]:
    """Укрупняет точки, например до часа."""
    groups = defaultdict(list)
    for point in points:
        groups[int(point.time // size * size)].append(point)
    return [Point(moment, *_average(group), top(group)[:TOP]) for moment, group in sorted(groups.items())]


def _average(points):
    seconds = sum(p.seconds for p in points)
    return (seconds, sum(p.cpu * p.seconds for p in points) / seconds, max(p.peak for p in points),
            sum(p.ram * p.seconds for p in points) / seconds)


def top(points: list[Point]) -> list[tuple]:
    """[(имя, средний процессор %, наибольшая память)] за всё время точек."""
    seconds = sum(p.seconds for p in points)
    totals = defaultdict(lambda: [0.0, 0])
    for point in points:
        for name, cpu, memory in point.programs:
            totals[name][0] += cpu * point.seconds
            totals[name][1] = max(totals[name][1], memory)
    return sorted(((name, cpu / seconds, memory) for name, (cpu, memory) in totals.items()),
                  key=lambda item: item[1:], reverse=True)


def heavy(points: list[Point]) -> list[list[Point]]:
    """Отрезки, когда компьютер мог тормозить. Сначала самые долгие и тяжёлые."""
    result = []
    for point in points:
        if point.cpu < HEAVY_CPU and point.ram < HEAVY_RAM:
            continue
        if result and point.time - result[-1][-1].time <= SLOT:
            result[-1].append(point)
        else:
            result.append([point])
    return sorted(result, key=lambda part: sum(p.seconds * max(p.cpu, p.ram) for p in part), reverse=True)


def spent(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60} ч {minutes % 60} мин" if minutes >= 60 else f"{minutes} мин"
