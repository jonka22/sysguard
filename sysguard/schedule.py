"""Когда запускать проверку по расписанию: только если компьютер не занят."""

from collections import deque

PERIODS = {"off": 0, "daily": 86400, "weekly": 7 * 86400, "monthly": 30 * 86400}
QUIET_CPU = 25      # %, при большей нагрузке компьютер занят
QUIET_TIME = 180    # секунд подряд
RETRY = 3600        # не чаще после прерванной попытки


class Schedule:
    def __init__(self):
        self.loads = deque()
        self.tried = 0.0

    def ready(self, period: str, last: float, now: float, cpu: float, on_battery: bool) -> bool:
        """last: когда закончилась прошлая проверка или началось наблюдение."""
        if self.loads and not 0 <= now - self.loads[-1][0] < 30:
            self.loads.clear()  # компьютер спал или перевели часы
        self.loads.append((now, cpu))
        while now - self.loads[0][0] > QUIET_TIME + 30:
            self.loads.popleft()
        seconds = PERIODS.get(period, 0)
        if not seconds or now - last < seconds or now - self.tried < RETRY or on_battery:
            return False
        recent = [load for moment, load in self.loads if now - moment <= QUIET_TIME]
        if now - self.loads[0][0] < QUIET_TIME or sum(recent) / len(recent) > QUIET_CPU:
            return False
        self.tried = now
        return True
