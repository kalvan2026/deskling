"""番茄钟：专注伙伴。

25 分钟专注 + 5 分钟休息（时长可调）。
专注时自动配合专注模式在旁边安静守着；休息时伸懒腰提醒喝水；
一个番茄钟结束后只说一句；中途打断没有任何惩罚。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

PHASE_IDLE = "idle"
PHASE_WORK = "work"
PHASE_BREAK = "break"

DEFAULT_WORK_MIN = 25
DEFAULT_BREAK_MIN = 5


@dataclass
class PomodoroEvent:
    """番茄钟状态切换时发出的通知。"""

    kind: str  # "started" | "work_done" | "break_done" | "stopped"
    line_zh: str = ""
    line_en: str = ""

    def line(self, lang: str = "zh") -> str:
        return self.line_en if str(lang or "").lower().startswith("en") else self.line_zh


class PomodoroTimer:
    """纯逻辑番茄钟，不依赖 Qt，时钟由调用方传入。"""

    def __init__(self, work_min: int = DEFAULT_WORK_MIN, break_min: int = DEFAULT_BREAK_MIN):
        self.work_sec = max(60.0, float(work_min) * 60.0)
        self.break_sec = max(60.0, float(break_min) * 60.0)
        self.phase: str = PHASE_IDLE
        self._end_at: float = 0.0
        self.completed_session: int = 0

    @property
    def active(self) -> bool:
        return self.phase != PHASE_IDLE

    @property
    def working(self) -> bool:
        return self.phase == PHASE_WORK

    @property
    def on_break(self) -> bool:
        return self.phase == PHASE_BREAK

    def set_durations(self, work_min: int, break_min: int) -> None:
        self.work_sec = max(60.0, float(work_min) * 60.0)
        self.break_sec = max(60.0, float(break_min) * 60.0)

    def remaining(self, now: float) -> float:
        if not self.active:
            return 0.0
        return max(0.0, self._end_at - now)

    def start(self, now: float) -> PomodoroEvent:
        self.phase = PHASE_WORK
        self._end_at = now + self.work_sec
        return PomodoroEvent("started", "好，我陪你专注", "Focusing with you")

    def shift(self, seconds: float) -> None:
        """时针被拨回去了：正在计的这一段跟着挪，剩下的时长不变。"""
        if self.active:
            self._end_at += float(seconds)

    def stop(self) -> PomodoroEvent:
        """中途打断：清零计时，无任何惩罚。"""
        self.phase = PHASE_IDLE
        self._end_at = 0.0
        return PomodoroEvent("stopped")

    def tick(self, now: float) -> Optional[PomodoroEvent]:
        if not self.active or now < self._end_at:
            return None
        if self.phase == PHASE_WORK:
            self.completed_session += 1
            self.phase = PHASE_BREAK
            self._end_at = now + self.break_sec
            return PomodoroEvent(
                "work_done",
                "辛苦啦，起来喝口水",
                "Nice work! Grab some water",
            )
        self.phase = PHASE_IDLE
        self._end_at = 0.0
        return PomodoroEvent(
            "break_done",
            "休息好了，随时继续",
            "Break's over, ready anytime",
        )
