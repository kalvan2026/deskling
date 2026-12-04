"""低频维护：台词热加载、每日台词。每 20 秒看一眼。"""

from __future__ import annotations

import time
from typing import Optional

from deskling.ai.daily_lines import DailyLinesService
from deskling.behavior.lines import LineBook
from deskling.behavior.sim import PetSim
from deskling.core import i18n


class Upkeep:
    INTERVAL = 20.0

    def __init__(
        self,
        sim: PetSim,
        linebook: Optional[LineBook],
        daily_lines: Optional[DailyLinesService] = None,
    ) -> None:
        self.sim = sim
        self.linebook = linebook
        self.daily_lines = daily_lines
        self._last = 0.0

    def tick(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        if now - self._last < self.INTERVAL:
            return
        self._last = now
        if self.linebook is not None and self.linebook.reload_if_changed():
            before = self.sim.lines
            self.sim.refresh_lines()
            if self.sim.lines != before:
                self.sim.speak(i18n.tr("lines_reloaded"))
        if self.daily_lines is not None:
            self.daily_lines.tick(self.sim.character, now)
