"""低频维护：台词热加载、每日台词、时段刷新、存档落盘、主人状态感知、剧情、节日话与元旦陪伴卡。"""

from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from deskling.ai.daily_lines import DailyLinesService
from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.lines import LineBook
from deskling.behavior.signals import STATE_FOCUSING, OwnerSignals
from deskling.behavior.sim import PetSim
from deskling.core import i18n
from deskling.core.events import EventBus

log = logging.getLogger(__name__)


class Upkeep:
    INTERVAL = 20.0  # 台词热加载、每日台词、时段刷新
    PERSIST_INTERVAL = 60.0  # 羁绊/统计等进度变化时，最多每分钟落盘一次
    SIGNAL_INTERVAL = 1.0  # 主人状态感知每秒采一次空闲秒数

    def __init__(
        self,
        sim: PetSim,
        linebook: Optional[LineBook],
        daily_lines: Optional[DailyLinesService] = None,
        *,
        persist: Optional[Callable[[], None]] = None,
        signals: Optional[OwnerSignals] = None,
        idle_fn: Optional[Callable[[], float]] = None,
        bus: Optional[EventBus] = None,
        festivals: Optional[FestivalEngine] = None,
        on_new_year_card: Optional[Callable[[], None]] = None,
    ) -> None:
        self.sim = sim
        self.linebook = linebook
        self.daily_lines = daily_lines
        self._persist = persist
        self._signals = signals
        self._idle_fn = idle_fn
        self._bus = bus
        self._festivals = festivals
        self._on_new_year_card = on_new_year_card
        self._last = 0.0
        self._last_persist = 0.0
        self._last_signal = 0.0

    def tick(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now

        # 1. 主人状态感知（每秒一次，只用空闲秒数，不改任何行为）
        if self._signals is not None and now - self._last_signal >= self.SIGNAL_INTERVAL:
            self._last_signal = now
            idle = self._idle_fn() if self._idle_fn is not None else 0.0
            ctx = self._signals.update(now, idle)
            if ctx is not None:
                log.debug("主人状态变化: %s", ctx.describe())
                if self._bus is not None:
                    self._bus.emit(
                        "owner.context_changed",
                        now,
                        state=ctx.state,
                        slot=ctx.slot,
                        late_night=ctx.late_night,
                        idle_sec=ctx.idle_sec,
                    )
                self.sim.apply_context(ctx, now)

        # 2. 进度落盘（有变动才写，最多每分钟一次）
        if (
            self._persist is not None
            and self.sim.progress_dirty
            and now - self._last_persist >= self.PERSIST_INTERVAL
        ):
            self._last_persist = now
            self.sim.progress_dirty = False
            self._persist()

        # 3. 低频维护（每 20 秒一次）
        if now - self._last < self.INTERVAL:
            return
        self._last = now
        if self.linebook is not None and self.linebook.reload_if_changed():
            before = self.sim.lines
            self.sim.refresh_lines()
            if self.sim.lines != before:
                self.sim.speak(i18n.tr("lines_reloaded"))
        else:
            self.sim.refresh_lines_if_due(now)
        if self.daily_lines is not None:
            self.daily_lines.tick(self.sim.character, now)

        # 午夜里程碑
        lt = time.localtime(now)
        if lt.tm_hour == 0:
            self.sim.note_milestone("first_midnight", now)
        # 节日：第一次过节的纪念、到点的拜年和跨年那一句、一天一次的小动效
        if self._festivals is not None and self._festivals.active(now):
            self.sim.note_milestone("first_festival", now)
            self.sim.festival_lines(now)
            self.sim.festival_reaction(now)

        # 元旦陪伴卡（一年只弹一次）
        if self._on_new_year_card is not None and self.sim.stats.should_show_new_year_card(now):
            self.sim.progress_dirty = True
            self._on_new_year_card()

        # 休息时刻的剧情检查（主人连续工作时不打扰）
        focusing = (
            self._signals is not None
            and self._signals.context is not None
            and self._signals.context.state == STATE_FOCUSING
        )
        if not focusing:
            beat = self.sim.story_due("rest", now)
            if beat is not None:
                self.sim.start_scene(beat, now)
