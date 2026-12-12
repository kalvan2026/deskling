"""低频维护：集成递来的东西落地、台词热加载、每日台词、时段刷新、存档落盘、主人状态感知、剧情、节日话、元旦陪伴卡与情人节心意卡。"""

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
        on_note_card: Optional[Callable[[float], bool]] = None,
        on_motion_pref: Optional[Callable[[], None]] = None,
        pump: Optional[Callable[[float], None]] = None,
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
        self._on_note_card = on_note_card
        self._on_motion_pref = on_motion_pref
        self._pump = pump
        self._last: Optional[float] = None  # 上一回低频维护是什么时候；还没跑过是 None
        self._last_persist = 0.0
        self._last_signal = 0.0

    def tick(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now

        # 0. 集成递来的东西（外面的事实、发生的事）在界面线程上落地。放在最前面：
        #    这一拍里 sim 和别的人问「外面现在怎么样」，拿到的是最新的一手
        if self._pump is not None:
            self._pump(now)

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

        # 3. 低频维护（每 20 秒一次）。启动后的第一拍不跑：这会儿它还在从屏幕边上往里走，
        #    招呼也没打完——剧情、节日话、心意卡都等它站定再说（走进来之后那一段另有安排）。
        #    不然一段正巧到点的剧情会在半道上把它拦下来，招呼被顶掉，站定之后的事也没了
        if self._last is None:
            self._last = now
            return
        if now - self._last < self.INTERVAL:
            return
        self._last = now
        self._housekeeping(now)

    def _housekeeping(self, now: float) -> None:
        """每 20 秒一轮的那些事：减弱动态效果的开关、台词、每日台词、节日话、心意卡、陪伴卡、休息时刻的剧情。"""
        # 主人可能去系统设置里改过「减弱动态效果」：重新问一遍，不用重启就跟上
        if self._on_motion_pref is not None:
            self._on_motion_pref()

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
        # 主人连续工作着的时候，剧情和心意卡都不打扰
        focusing = (
            self._signals is not None
            and self._signals.context is not None
            and self._signals.context.state == STATE_FOCUSING
        )
        # 节日：第一次过节的纪念、到点的拜年和跨年那一句、一天一次的小动效
        # 儿童节的变回小时候 / 天过之后的换回来：每轮都先对一次表（幂等，不用记账）
        if self._festivals is not None:
            self.sim.settle_kid(any(ev.kid for ev in self._festivals.active(now)), now)
        if self._festivals is not None and self._festivals.active(now):
            self.sim.note_milestone("first_festival", now)
            # 陪它过过的节记下来：有的配饰过了哪个节才到手（behavior/unlocks.py）
            self.sim.note_festival([ev.id for ev in self._festivals.active(now)], now)
            self.sim.festival_lines(now)
            self.sim.festival_reaction(now)

        # 情人节的心意卡：今天该给的话，挑这一刻递上来（合不合适由回调自己看，
        # 不合适就等下一轮；所以开着不重启，跨到那一天也递得到）
        if self._on_note_card is not None and not focusing:
            self._on_note_card(now)

        # 元旦陪伴卡（一年只弹一次）
        if self._on_new_year_card is not None and self.sim.stats.should_show_new_year_card(now):
            self.sim.progress_dirty = True
            self._on_new_year_card()

        # 休息时刻的剧情检查
        if not focusing:
            beat = self.sim.story_due("rest", now)
            if beat is not None:
                self.sim.start_scene(beat, now)
