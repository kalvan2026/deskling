"""回应策略引擎：决定桌宠什么时候该说话、什么时候该闭嘴。

把主人情境（专注 / 离开 / 深夜 / 免打扰）和发言的分寸收拢到一处。它只回答
「现在这句话能不能说」，不认识台词，也不碰窗口。

说话分四类（``kind``），分寸不一样：

- ``user``   你找它：AI 的回复、菜单里的「说句话」。永远允许。
- ``react``  对你的动作的直接反应：摸头、过来、被摸醒、落地。不占预算，
  但免打扰时段里安静（不冒泡、不出声）。
- ``event``  事件：剧情、回来问候、升级、节日话。不占预算；免打扰和专注时不说。
- ``timer``  你定下的番茄钟到了点。一定提醒，免打扰时段也不例外（是你自己要的）。
- ``auto``   它自己想说的：小憩、睡醒、深夜关怀、提起你说过的事、专注结束的问候。
  受三样约束：每小时上限（滚动一小时窗口）、同一句话一天只说一次、免打扰时段零输出。

「会议免打扰」（日历伴侣递来的：此刻在开会，或者屏幕上是一个全屏应用）压住
react、event、auto 三类和叫声：开会时它一个字都不冒。你找它（user）和你自己
定的番茄钟（timer）照旧。

深夜作息也在这里算：工作日与周末两套就寝时间，过了点算「夜深」，
凌晨两点以后它先睡。
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, Mapping, Optional, Sequence, Set, Tuple

DEFAULT_HOURLY_BUDGET = 2
DEFAULT_BEDTIME_WEEKDAY = "23:30"
DEFAULT_BEDTIME_WEEKEND = "00:30"

BUDGET_WINDOW_SEC = 3600.0
BEDTIME_CARE_COOLDOWN = 1800.0  # 「早点睡」最多半小时一次
BEDTIME_END_HOUR = 5  # 凌晨 5 点之前都算「还没睡」
NIGHT_SLEEP_HOUR = 2  # 凌晨两点以后它先睡
NIGHT_WAKE_HOUR = 7  # …睡到早上 7 点
FOCUS_GREET_MIN_SEC = 600.0  # 专注满这么久，结束时才轻轻问候一句
FOCUS_GREET_COOLDOWN = 600.0  # 问候最多十分钟一次
HEALTH_COOLDOWN_SEC = 3600.0  # 健康提醒每种一小时最多一次，不占闲聊的额度

# 回来仪式分档阈值（秒）
RETURN_SHORT_MAX = 600.0  # 10 分钟内：点个头
RETURN_LONG_MIN = 3600.0  # 1 小时以上：跑到鼠标旁边比心
RETURN_DAY_MIN = 86400.0  # 1 天以上：一个拥抱

KIND_USER = "user"
KIND_REACT = "react"
KIND_EVENT = "event"
KIND_TIMER = "timer"
KIND_AUTO = "auto"


def parse_hhmm(text: str) -> Optional[int]:
    """把 'HH:MM' 转成当天第几分钟（0..1439）。非法或空返回 None。"""
    raw = str(text or "").strip()
    parts = raw.split(":") if raw else ()
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def minute_of_day(now: float) -> int:
    lt = time.localtime(now)
    return lt.tm_hour * 60 + lt.tm_min


def in_time_window(now: float, start_hhmm: str, end_hhmm: str) -> bool:
    """此刻在不在 [start, end) 时间窗内，支持跨午夜（如 22:00 ~ 07:00）。"""
    start = parse_hhmm(start_hhmm)
    end = parse_hhmm(end_hhmm)
    if start is None or end is None or start == end:
        return False
    cur = minute_of_day(now)
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def classify_return(away_sec: float) -> str:
    """按离开多久分档：short（<10 分钟）、medium（10 分钟~1 小时）、
    long（1 小时~1 天）、day（1 天以上）。"""
    if away_sec < RETURN_SHORT_MAX:
        return "short"
    if away_sec < RETURN_LONG_MIN:
        return "medium"
    if away_sec < RETURN_DAY_MIN:
        return "long"
    return "day"


def return_summary_key(
    away_sec: float, away_start: float, away_end: float
) -> Tuple[str, Dict[str, int]]:
    """「你不在的时候」该说哪一句：返回 (台词键, 参数)。

    睡了多久按离开时长算；看了几次日落按离开的这段时间里跨过几次 18:00 算。
    纯算术，不记任何东西。离开不足十分钟不总结（刚走开一下，不必汇报）。
    """
    tier = classify_return(away_sec)
    hours = int(away_sec // 3600)
    if tier == "short":
        return "", {}
    sunsets = 0
    try:
        day = time.localtime(max(0.0, away_start))
        cursor = (day.tm_year, day.tm_mon, day.tm_mday)
        for offset in range(0, 400):
            dusk = time.mktime((cursor[0], cursor[1], cursor[2] + offset, 18, 0, 0, 0, 0, -1))
            if away_start <= dusk <= away_end:
                sunsets += 1
    except (ValueError, OverflowError, OSError):
        sunsets = 0
    if tier == "medium":
        return ("return_sunset" if sunsets else "return_nap"), {"h": max(1, hours)}
    if tier == "long":
        return ("return_sunset" if sunsets else "return_slept"), {"h": max(1, hours)}
    days = max(1, int(away_sec // 86400))
    return "return_days", {"n": max(sunsets, days)}


@dataclass
class ResponseConfig:
    """回应策略的几个旋钮，全部对应设置里的项。"""

    hourly_budget: int = DEFAULT_HOURLY_BUDGET
    dedup: bool = True
    quiet_start: str = ""
    quiet_end: str = ""
    bedtime_enabled: bool = True
    bedtime_weekday: str = DEFAULT_BEDTIME_WEEKDAY
    bedtime_weekend: str = DEFAULT_BEDTIME_WEEKEND

    @classmethod
    def from_app(cls, cfg) -> ResponseConfig:
        """从应用配置（core/config.py 的 AppConfig）里取对应字段。"""
        behavior = getattr(cfg, "behavior", None)
        if behavior is None:
            return cls()
        return cls(
            hourly_budget=int(getattr(behavior, "hourly_line_budget", DEFAULT_HOURLY_BUDGET)),
            dedup=bool(getattr(behavior, "line_dedup_enabled", True)),
            quiet_start=str(getattr(behavior, "quiet_hours_start", "") or ""),
            quiet_end=str(getattr(behavior, "quiet_hours_end", "") or ""),
            bedtime_enabled=bool(getattr(behavior, "bedtime_enabled", True)),
            bedtime_weekday=str(getattr(behavior, "bedtime_weekday", DEFAULT_BEDTIME_WEEKDAY)),
            bedtime_weekend=str(getattr(behavior, "bedtime_weekend", DEFAULT_BEDTIME_WEEKEND)),
        )


@dataclass(frozen=True)
class Decision:
    """一次评估的结果：allow 是能不能说，reason 是为什么不说。"""

    allow: bool
    reason: str = "ok"


ALLOWED = Decision(True)


@dataclass
class ResponsePolicy:
    """管发言预算、去重、免打扰、专注模式与深夜作息。纯逻辑，时间由调用方给。"""

    config: ResponseConfig = field(default_factory=ResponseConfig)
    _spoken: Deque[float] = field(default_factory=deque)  # 这一小时里主动说过的时刻
    _seen_day: str = ""
    _seen_lines: Set[str] = field(default_factory=set)  # 今天说过的主动台词
    _focus_auto: bool = False
    _focus_manual: Optional[bool] = None  # True=强制专注, False=这次先不专注, None=自动
    _focus_started: float = 0.0
    _last_session: float = 0.0  # 刚结束的那一段专注有多长（退出之后还问得到）
    _last_focus_greet: float = -1e9
    _last_bedtime_care: float = -1e9
    _last_health: Dict[str, float] = field(default_factory=dict)  # 每种健康提醒上次说的时刻
    _meeting: bool = False  # 开会中（日历上的会，或者全屏应用在前面）

    # ------------------------------------------------------------ 专注模式
    @property
    def focus_mode(self) -> bool:
        if self._focus_manual is not None:
            return self._focus_manual
        return self._focus_auto

    def set_manual_focus(self, enabled: Optional[bool], now: float = 0.0) -> bool:
        """托盘手动开关。传 True 强制专注；传 False 这一次先不专注（等你停下手里
        的活，自动判断就恢复了）；传 None 交还给自动判断。返回状态有没有变。"""
        prev = self.focus_mode
        self._focus_manual = enabled
        return self._settle_focus(prev, now)

    def toggle_focus(self, now: float = 0.0) -> bool:
        """在「开」和「先不专注」之间切换，返回切换后是否在专注模式。"""
        self.set_manual_focus(not self.focus_mode, now)
        return self.focus_mode

    def update_context(self, state: str, now: float, *, auto: bool = True) -> Tuple[bool, bool]:
        """主人状态变了（behavior/signals.py 的 state）。返回 (进入专注, 离开专注)。

        ``auto`` 是设置里的「自动进入专注」；关掉的话只剩托盘的手动开关。
        """
        if self._focus_manual is False and state != "focusing":
            self._focus_manual = None  # 你停下了：自动判断恢复
        was = self.focus_mode
        self._focus_auto = bool(auto) and state == "focusing"
        changed = self._settle_focus(was, now)
        return (self.focus_mode and changed), (not self.focus_mode and changed)

    def _settle_focus(self, was: bool, now: float) -> bool:
        """开关拨过了：新开的一段从现在算起，刚结束的那一段记下有多长。返回状态有没有变。"""
        on = self.focus_mode
        if on != was:
            if on:
                self._focus_started = now
            else:
                self._last_session = max(0.0, now - self._focus_started)
        return on != was

    def focus_session_sec(self, now: float) -> float:
        """这一段专注有多长；刚退出来的那一段也还问得到（退出时要用它决定问不问候）。"""
        if self.focus_mode:
            return max(0.0, now - self._focus_started)
        return self._last_session

    def can_focus_greet(self, now: float, session_sec: float) -> bool:
        """专注结束时的那句轻轻问候：专注满 10 分钟才说，十分钟内不重复。"""
        if session_sec < FOCUS_GREET_MIN_SEC:
            return False
        if now - self._last_focus_greet < FOCUS_GREET_COOLDOWN:
            return False
        return self.allows(KIND_AUTO, now).allow

    def note_focus_greet(self, now: float) -> None:
        self._last_focus_greet = now

    # ------------------------------------------------------------ 会议免打扰
    def set_meeting(self, on: bool) -> bool:
        """开会了/散会了（日历伴侣或者全屏信号说的）。返回状态有没有变。"""
        on = bool(on)
        if on == self._meeting:
            return False
        self._meeting = on
        return True

    @property
    def meeting(self) -> bool:
        return self._meeting

    # ------------------------------------------------------------ 免打扰与深夜
    def is_quiet_hours(self, now: float) -> bool:
        return in_time_window(now, self.config.quiet_start, self.config.quiet_end)

    def bedtime_minute(self, now: float) -> Optional[int]:
        """今晚（或今天凌晨之前那一晚）的就寝时间。作息关着、或写得不合法返回 None。

        周五、周六两天按周末算（周五晚上晚睡，周六、周日凌晨睡到自然醒）；其余按工作日算。
        所以凌晨时分看的也是「今天」这一天：周六凌晨属于周五晚上，周日凌晨属于周六晚上。
        """
        if not self.config.bedtime_enabled:
            return None
        lt = time.localtime(now)
        weekend = lt.tm_wday in (4, 5)  # time.localtime 的星期：周一 0 … 周日 6
        raw = self.config.bedtime_weekend if weekend else self.config.bedtime_weekday
        return parse_hhmm(raw)

    def is_past_bedtime(self, now: float) -> bool:
        """过了就寝时间、还没到凌晨 5 点：算夜深。"""
        bed = self.bedtime_minute(now)
        if bed is None:
            return False
        return in_time_window(now, f"{bed // 60:02d}:{bed % 60:02d}", f"{BEDTIME_END_HOUR:02d}:00")

    def should_sleep_early(self, now: float) -> bool:
        """凌晨两点到早上七点：它自己先睡。作息关着的话不算。"""
        if not self.config.bedtime_enabled:
            return False
        return NIGHT_SLEEP_HOUR <= time.localtime(now).tm_hour < NIGHT_WAKE_HOUR

    def can_bedtime_care(self, now: float) -> bool:
        """夜深了想提醒你一句「早点睡」：最多半小时一次，而且算进每小时的上限。"""
        if not self.is_past_bedtime(now) or self.should_sleep_early(now):
            return False
        if self.is_quiet_hours(now) or self.focus_mode:
            return False
        if now - self._last_bedtime_care < BEDTIME_CARE_COOLDOWN:
            return False
        return self.within_budget(now)

    def note_bedtime_care(self, now: float) -> None:
        self._last_bedtime_care = now

    # ------------------------------------------------------------ 健康提醒
    def can_health(self, key: str, now: float) -> bool:
        """健康提醒（久坐/喝水/护眼）此刻能不能说：免打扰、开会、专注、夜深都不说，
        每种一小时最多一次，也不占闲聊的额度——开了提醒不该把别的话挤掉。"""
        if self.is_quiet_hours(now) or self._meeting or self.focus_mode:
            return False
        if self.is_past_bedtime(now) or self.should_sleep_early(now):
            return False
        last = self._last_health.get(key, -1e12)
        if last > now:  # 时钟被拨回去了：当作还没说过
            self._last_health[key] = -1e12
            last = -1e12
        return now - last >= HEALTH_COOLDOWN_SEC

    def note_health(self, key: str, now: float) -> None:
        self._last_health[key] = now

    # ------------------------------------------------------------ 预算与去重
    @staticmethod
    def day_key(now: float) -> str:
        lt = time.localtime(now)
        return f"{lt.tm_year:04d}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"

    def _prune(self, now: float) -> None:
        """只留最近一小时、且不晚于此刻的记录（时钟被拨回去时，未来的记录不算数）。"""
        cutoff = now - BUDGET_WINDOW_SEC
        while self._spoken and (self._spoken[0] < cutoff or self._spoken[0] > now):
            self._spoken.popleft()
        if self._last_bedtime_care > now:
            self._last_bedtime_care = -1e9
        if self._last_focus_greet > now:
            self._last_focus_greet = -1e9
        for key, last in self._last_health.items():
            if last > now:
                self._last_health[key] = -1e12

    def within_budget(self, now: float) -> bool:
        """这一小时主动说的话还没到上限。上限写 0 是不限（和设置面板的说法一致）。"""
        self._prune(now)
        limit = int(self.config.hourly_budget)
        return limit <= 0 or len(self._spoken) < limit

    def budget_left(self, now: float) -> int:
        """还能主动说几句；不限额度返回 -1。"""
        self._prune(now)
        limit = int(self.config.hourly_budget)
        return -1 if limit <= 0 else max(0, limit - len(self._spoken))

    def _sync_day(self, now: float) -> None:
        key = self.day_key(now)
        if key != self._seen_day:
            self._seen_day = key
            self._seen_lines = set()  # 「一天只说一次」按日期算，过了零点重新来

    def seen_today(self, line: str, now: float) -> bool:
        self._sync_day(now)
        return line in self._seen_lines

    def fresh(self, pool: Sequence[str], chosen: Optional[str], now: float) -> Optional[str]:
        """从台词池里挑一句今天没说过的。``chosen`` 是已经抽中的那句（不额外消耗
        随机数）：它今天说过，就顺着往下找下一句没说过的；全说过返回 None。"""
        if not pool:
            return None
        if not self.config.dedup:
            return chosen
        self._sync_day(now)
        if chosen is None:
            chosen = pool[0]
        if chosen not in self._seen_lines:
            return chosen
        n = len(pool)
        start = pool.index(chosen)
        for k in range(1, n):
            candidate = pool[(start + k) % n]
            if candidate not in self._seen_lines:
                return candidate
        return None

    def allows(self, kind: str, now: float, *, care: bool = False) -> Decision:
        """此刻这一类话能不能说。"""
        if kind in (KIND_USER, KIND_TIMER):
            return ALLOWED
        if self.is_quiet_hours(now):
            return Decision(False, "quiet_hours")
        if self._meeting:
            return Decision(False, "meeting")
        if kind == KIND_REACT:
            return ALLOWED
        if self.focus_mode:
            return Decision(False, "focus_mode")
        if kind == KIND_EVENT:
            return ALLOWED
        # auto：它自己想说的
        if self.is_past_bedtime(now) and not care:
            return Decision(False, "past_bedtime")
        if not care and not self.within_budget(now):
            return Decision(False, "hourly_budget")
        return ALLOWED

    def allows_sound(self, kind: str, now: float) -> bool:
        """叫声（不是气泡）：开会中只有你自己找它和你定的番茄钟出声；免打扰时段
        一律不出声；它自己想叫的那声还要不在专注里。"""
        if self._meeting and kind not in (KIND_USER, KIND_TIMER):
            return False
        if self.is_quiet_hours(now):
            return False
        if kind == KIND_AUTO and self.focus_mode:
            return False
        return kind in (KIND_USER, KIND_REACT, KIND_EVENT, KIND_TIMER, KIND_AUTO)

    def resync(self, shift: float) -> None:
        """时针被拨回去了：这一小时里说过的话、上次关怀的时刻，整体挪 ``shift`` 秒
        （保住「还剩多久」的意思，免得额度凭空恢复或者永远用不完）。"""
        self._spoken = deque(t + shift for t in self._spoken)
        if self._last_bedtime_care > -1e8:
            self._last_bedtime_care += shift
        if self._last_focus_greet > -1e8:
            self._last_focus_greet += shift
        self._last_health = {k: t + shift for k, t in self._last_health.items()}
        if self._focus_started > 0.0:
            self._focus_started += shift

    def note_spoken(self, line: str, kind: str, now: float) -> None:
        """记下一次已经说出口的话。"""
        if kind != KIND_AUTO:
            return
        self._sync_day(now)
        if line:
            self._seen_lines.add(line)
        self._spoken.append(now)

    def to_dict(self) -> Dict[str, object]:
        return {"seen_day": self._seen_day, "seen_lines": sorted(self._seen_lines)}

    def forget_spoken(self) -> None:
        """隐私中心里删了「今天说过哪些话」：内存里的这一份跟着清掉。
        专注、番茄钟是此刻的状态、不是记录，不动。"""
        self._spoken.clear()
        self._seen_lines.clear()
        self._seen_day = ""

    def load_dict(self, data: Optional[Mapping]) -> None:
        if not isinstance(data, Mapping):
            return
        self._seen_day = str(data.get("seen_day") or "")
        raw = data.get("seen_lines")
        if isinstance(raw, list):
            self._seen_lines = {str(x) for x in raw if isinstance(x, str)}
