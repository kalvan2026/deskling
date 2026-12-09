"""主人状态：只凭「键鼠空闲了多少秒」这一个数字，猜主人此刻在做什么。

**隐私红线。** 这个模块只接收数字：每次 ``update(now, idle_sec)`` 传进来
一个时间戳和一个空闲秒数，别的什么都不知道、也什么都拿不到。它不读按键、
不读鼠标位置、不看屏幕、不看窗口标题，也不联网。``tests/test_privacy_guard.py``
里有一条测试守着：这个文件的 import 只允许是标准库里这几个纯计算的模块。

四种判断，拼成一个「此刻」（``OwnerContext``）::

    连续工作   focusing   最近一分钟里，大部分时间都有键鼠输入
    长时间离开  away       空闲超过 away_sec（和它睡下等你同一个门槛）
    深夜       late_night 23 点到次日 5 点
    时段       slot       早晨 / 午后 / 傍晚 / 深夜

判断结果通过事件总线 ``owner.context_changed`` 广播出去，谁爱听谁听。

它怎么回应在别处（``behavior/respond.py`` 和 ``behavior/sim.py``）：你连续工作时
它进入专注模式——走到屏幕下角看书，不冒泡、不叫、不小憩；停下来时回到平时的节奏。
这里只负责「猜」，一行回应的代码都没有。

**外面的事实**（``WorldSignals``）。你亲手打开的集成（``plugins/``，比如以后的音乐、
天气、日历）会把「此刻外面是什么样」放进这里：在放音乐、外面在下雨、这个点在开会。
行为那边的代码问一句 ``world.get("music.playing")`` 就知道，不用认识是哪个集成放的。
这个模块照样什么都不读：放进来什么就是什么；谁放的、凭什么放、放到什么时候，
在 ``plugins/`` 那边按权限管。事实只在界面线程上改（宿主每一拍送一次），所以这里
没有锁；事实会过期，放它的集成一旦不出声，它们自己就散了。
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, Mapping, Optional, Tuple

from deskling.behavior.lines import active_time_tags

ACTIVE_SEC = 5.0  # 空闲不到这么多秒，算「刚刚还在输入」
FOCUS_WINDOW_SEC = 60.0  # 看最近这么久
FOCUS_RATIO = 0.6  # 这段时间里至少这么大的比例在输入，才算连续工作
FOCUS_MIN_SAMPLES = 10  # 至少攒够这么多采样再下结论，刚启动时不说人家在专注
AWAY_SEC = 300.0  # 离开这么久算「长时间离开」
UNKNOWN_AFTER_SEC = 12.0  # 空闲一直是精确的 0 这么久：这个系统读不到空闲时间

STATE_ACTIVE = "active"
STATE_FOCUSING = "focusing"
STATE_AWAY = "away"
STATE_UNKNOWN = "unknown"

STATE_LABELS = {
    STATE_ACTIVE: "在场",
    STATE_FOCUSING: "连续工作中",
    STATE_AWAY: "离开了",
    STATE_UNKNOWN: "读不到键鼠空闲",
}


@dataclass(frozen=True)
class OwnerContext:
    """主人此刻的状态。它是不可变的快照，可以放心到处传。"""

    state: str
    slot: str  # morning / afternoon / evening / late_night
    late_night: bool
    idle_sec: float

    def same_situation(self, other: Optional[object]) -> bool:
        """和上一刻比，情形（状态、时段、深夜）有没有变。空闲秒数变了不算。"""
        if not isinstance(other, OwnerContext):
            return False
        return (self.state, self.slot, self.late_night) == (
            other.state,
            other.slot,
            other.late_night,
        )

    def describe(self) -> str:
        return f"{STATE_LABELS.get(self.state, self.state)}（{self.slot}，空闲 {self.idle_sec:.0f} 秒）"


class OwnerSignals:
    """把一串空闲秒数变成 ``OwnerContext``。"""

    def __init__(self, *, away_sec: float = AWAY_SEC, clock=time.time) -> None:
        self._away_sec = max(10.0, float(away_sec or AWAY_SEC))
        self._samples: Deque[Tuple[float, bool]] = deque()  # (时刻, 那一刻是否在输入)
        self._last_sample_at: Optional[float] = None
        self._prev_idle: Optional[float] = None  # 上一个采样的空闲秒数
        self._zero_since: Optional[float] = None  # 空闲从什么时候开始一直是精确的 0
        self.context: Optional[OwnerContext] = None

    def reset(self) -> None:
        """忘了之前的一切（时钟跳变、电脑睡醒之后）。"""
        self._samples.clear()
        self._last_sample_at = self._prev_idle = self._zero_since = None

    def update(self, now: Optional[float] = None, idle_sec: float = 0.0) -> Optional[OwnerContext]:
        """喂进一个空闲秒数。情形变了就返回新的「此刻」，没变返回 None。

        调用方大约每秒调一次；调得太密（半秒以内）会被忽略，免得同一段空闲
        被重复计数。
        """
        now = time.time() if now is None else float(now)
        try:
            idle = float(idle_sec)
        except (TypeError, ValueError):
            idle = 0.0
        if not (idle >= 0.0):  # 负数和 NaN 都当 0
            idle = 0.0

        last = self._last_sample_at
        if last is not None and now - last < 0.5:
            return None
        if last is not None and now - last > 2.0 * FOCUS_WINDOW_SEC:
            self.reset()  # 隔了很久才再来（电脑睡了一觉）：旧样本不作数
        self._last_sample_at = now
        self._samples.append((now, idle < ACTIVE_SEC))

        # 刚恢复输入（上一刻还停着，这一刻动了）：窗口里那些「停着」的样本已经
        # 不代表现在了，清掉，重新数——这样连续打字十秒左右就能认出来
        if idle < ACTIVE_SEC and self._prev_idle is not None and self._prev_idle >= ACTIVE_SEC:
            self._samples.clear()
            self._samples.append((now, True))
        self._prev_idle = idle

        cutoff = now - FOCUS_WINDOW_SEC
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

        if idle == 0.0:
            if self._zero_since is None:
                self._zero_since = now
        else:
            self._zero_since = None
        unknown = self._zero_since is not None and now - self._zero_since >= UNKNOWN_AFTER_SEC

        if unknown:
            state = STATE_UNKNOWN
        elif idle >= self._away_sec:
            state = STATE_AWAY
        elif self._focusing(now):
            state = STATE_FOCUSING
        else:
            state = STATE_ACTIVE

        tags = active_time_tags(now)
        context = OwnerContext(
            state=state,
            slot=tags[0],
            late_night="late_night" in tags,
            idle_sec=idle,
        )
        previous, self.context = self.context, context
        return None if context.same_situation(previous) else context

    def _focusing(self, now: float) -> bool:
        """最近一分钟里，输入所占的时间比例够不够。"""
        samples = self._samples
        if len(samples) < FOCUS_MIN_SAMPLES:
            return False
        engaged = sum(1.0 for _t, on in samples if on)
        return engaged / len(samples) >= FOCUS_RATIO

    @property
    def known(self) -> bool:
        return self.context is not None and self.context.state != STATE_UNKNOWN


# ---------------------------------------------------------------- 外面的事实

FACT_TEXT_MAX = 200  # 一条事实里的文字最长这么多，超了的截掉
FACT_ITEMS_MAX = 16  # 一条事实里最多装这么多项（列表的元素、字典的键）
FACT_NAME_MAX = 48  # 事实的名字最长这么多


@dataclass(frozen=True)
class Fact:
    """外面的一件事：谁放的、什么时候放的、放到什么时候。"""

    name: str
    value: Any
    source: str
    at: float
    until: Optional[float]  # None：一直作数，等放的人来撤

    def alive(self, now: float) -> bool:
        return self.until is None or now < self.until


def _tidy(value: Any) -> Any:
    """把一条事实的值整理成小块的纯数据：文字、数字、是/否，或者由它们拼成的一层
    列表和字典。别的（对象、字节、更深的一层）一律当成「没有」。"""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return max(-(2**53), min(2**53, value))
    if isinstance(value, float):
        return value if value == value and -1e308 < value < 1e308 else None
    if isinstance(value, str):
        return value[:FACT_TEXT_MAX]
    if isinstance(value, Mapping):
        out: Dict[str, Any] = {}
        for key, item in list(value.items())[:FACT_ITEMS_MAX]:
            scalar = (
                _tidy(item) if isinstance(item, (str, int, float, bool)) or item is None else None
            )
            if scalar is not None:
                out[str(key)[:FACT_TEXT_MAX]] = scalar
        return out or None
    if isinstance(value, (list, tuple)):
        items = [
            _tidy(item)
            for item in list(value)[:FACT_ITEMS_MAX]
            if isinstance(item, (str, int, float, bool)) or item is None
        ]
        return tuple(items) if items else None
    return None


def _fact_name(name: Any) -> str:
    """事实的名字：去两头空白、最长 48 个字。不是文字的（数字、对象）当没有名字。"""
    return name.strip()[:FACT_NAME_MAX] if isinstance(name, str) else ""


class WorldSignals:
    """外面的事实：``{名字: Fact}``。只在界面线程上用，没有锁。"""

    def __init__(self) -> None:
        self._facts: Dict[str, Fact] = {}

    def set(
        self,
        name: str,
        value: Any,
        *,
        source: str,
        now: float,
        ttl: Optional[float] = None,
    ) -> Optional[Fact]:
        """放一条事实（或者改它）。值整理完是「没有」的，等于撤掉。

        ``ttl`` 是它还能作数多久（秒）；不写就一直作数，等放的人来撤。
        值和原来一样、又没有 ``ttl`` 就不动、返回 None；变了（放上了、改了）返回现在
        这一条；撤掉了、或者放进去的东西本来就是「没有」，也返回 None——想分清
        「没变」和「撤了」看 ``fact()``。带 ``ttl`` 的每一回都算续命，都会返回。
        """
        name = _fact_name(name)
        if not name:
            return None
        old = self._facts.get(name)
        if old is not None and not old.alive(now):
            old = None
        tidy = _tidy(value)
        if old is not None and tidy == old.value and old.until is None:
            return None
        if tidy is None:
            self._facts.pop(name, None)
            return None
        until = None
        if ttl is not None:
            try:
                seconds = float(ttl)
            except (TypeError, ValueError):
                seconds = 0.0
            until = now + max(0.0, seconds)
            if until <= now:
                self._facts.pop(name, None)
                return None
        fact = Fact(name, tidy, str(source or ""), float(now), until)
        self._facts[name] = fact
        return fact

    def clear(self, name: str, *, source: Optional[str] = None) -> Optional[Fact]:
        """撤掉一条事实。写了 ``source`` 就只撤那个来源放的（别的集成放的同名事实不动）。"""
        name = _fact_name(name)
        fact = self._facts.get(name)
        if fact is None or (source is not None and fact.source != source):
            return None
        del self._facts[name]
        return fact

    def drop(self, source: str) -> Tuple[str, ...]:
        """把某个来源放的事实全收走：它停了、出错了，或者权限没了。"""
        source = str(source or "")
        names = tuple(sorted(name for name, fact in self._facts.items() if fact.source == source))
        for name in names:
            del self._facts[name]
        return names

    def prune(self, now: float) -> Tuple[str, ...]:
        """收走过期的，返回收走了哪些名字。"""
        stale = tuple(sorted(name for name, fact in self._facts.items() if not fact.alive(now)))
        for name in stale:
            del self._facts[name]
        return stale

    def fact(self, name: str, now: Optional[float] = None) -> Optional[Fact]:
        """此刻作数的那一条；没有、过期了都是 None。"""
        fact = self._facts.get(_fact_name(name))
        if fact is None or not fact.alive(time.time() if now is None else now):
            return None
        return fact

    def get(self, name: str, now: Optional[float] = None) -> Any:
        """此刻的值；没有、过期了都是 None。"""
        fact = self.fact(name, now)
        return None if fact is None else fact.value

    def alive(self, name: str, now: Optional[float] = None) -> bool:
        return self.fact(name, now) is not None

    def names(self, now: Optional[float] = None) -> Tuple[str, ...]:
        """此刻作数的全部名字，按字母排。"""
        at = time.time() if now is None else now
        return tuple(sorted(name for name, fact in self._facts.items() if fact.alive(at)))

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        """此刻作数的全部事实的值：``{名字: 值}``。给诊断和测试看的。"""
        at = time.time() if now is None else now
        return {name: fact.value for name, fact in sorted(self._facts.items()) if fact.alive(at)}

    def clear_all(self) -> None:
        self._facts.clear()

    def music_actions(self, now: Optional[float] = None) -> Tuple[str, ...]:
        """放音乐时它发呆时愿意多做的小动作（跟着点点头）。没在放就是空的。
        「有没有在放」看的是 ``music.playing`` 这条事实（音乐伴侣放的）。"""
        return ("nod",) if bool(self.get("music.playing", now)) else ()


__all__ = [
    "Fact",
    "FACT_ITEMS_MAX",
    "FACT_NAME_MAX",
    "FACT_TEXT_MAX",
    "OwnerContext",
    "OwnerSignals",
    "WorldSignals",
    "STATE_ACTIVE",
    "STATE_AWAY",
    "STATE_FOCUSING",
    "STATE_UNKNOWN",
    "STATE_LABELS",
]
