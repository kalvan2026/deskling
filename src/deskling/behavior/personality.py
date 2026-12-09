"""性格：三根轴上的缓慢偏移。以周计，主要看你们怎么相处。

它的底色在每个角色自己的台词里，这里记的只是一点点偏向：刚领养时你给它挑的那一口性子
（``tint``，很轻，几天不管就淡回去），和跟你处久了以后慢慢显出来的那一部分。
偏移是 0 的时候，它的言行和以前一模一样。挑的那一口只是个开头，之后照样按相处结算。

- 黏人 ←→ 独立：话多它就黏你，陪着却不怎么说话，它就自己待着也自在。
- 活泼 ←→ 安静：常摸它、常跟它玩，它就爱动爱闹；不然就安安静静。
- 傲娇 ←→ 直率：只摸不聊，它嘴上会有点不老实；有话直说的人，它也有话直说。
  这一根还管着嘴：傲娇的那阵子挑食，直率的那阵子不装（见 ``taste``）。

一天结算一次，只看刚过去的那一天。你不在的日子不算，离开一周回来不会有任何负担。
"""

from __future__ import annotations

import time
from typing import Any, Dict, Mapping, Optional, Tuple

AXES = ("clingy", "lively", "tsundere")
# 每根轴的两头：偏得明显时，正端、负端各取台词文件 personality 一节里的哪一栏
POLES: Dict[str, Tuple[str, str]] = {
    "clingy": ("clingy", "independent"),
    "lively": ("lively", "quiet"),
    "tsundere": ("tsundere", "direct"),
}
TRAITS = ("clingy", "independent", "lively", "quiet", "tsundere", "direct")

MAX_OFFSET = 0.25  # 偏移的绝对值最多这么多
TIME_CONSTANT_DAYS = 7.0  # 每天朝「这一天的样子」靠近七分之一
CLEAR_AT = 0.08  # 偏移过了这条线才看得出来（大约连着三天都这样）
MIN_DAY_SECONDS = 20 * 60  # 这天至少陪了这么久，才算「在一起相处的一天」
# 领养时你给它挑的那一口性子落在哪：满偏移的一半。一来看得出，二来不碍事——
# 中性的日子三天左右就淡回线内，相处反着来一天就看不出、不到一周翻到另一头，
# 顺着来就照常慢慢涨满
START_OFFSET = MAX_OFFSET / 2

# 每小时几次：低于下限算少，高于上限算多，中间是过渡带
_CHATS_PER_HOUR = (0.3, 1.5)
_PATS_PER_HOUR = (0.5, 3.0)
_MIN_INTERACTIONS = 3
_PAT_SHARE = (0.4, 0.6)  # 摸占四成以下算「有话直说」，六成以上算「嘴硬」

HOLD_BACK = 0.4  # 安静的它：自己想说的话有这么多概率咽回去
BOOST = 1.5  # 活泼的它：主动找你的小事（比如叼东西回来）更容易发生

_HINTS: Dict[str, Tuple[str, str]] = {
    "clingy": (
        "它最近有点黏你，喜欢挨着你，你一走开它就惦记",
        "Lately it is a bit clingy: it likes staying close to you",
    ),
    "independent": (
        "它最近很独立，自己待着也自在，不缠人",
        "Lately it is independent: happy on its own, never clingy",
    ),
    "lively": ("它最近很活泼，爱动爱闹", "Lately it is lively: bouncy and playful"),
    "quiet": (
        "它最近很安静，话少，喜欢静静待着",
        "Lately it is quiet: few words, happy just sitting nearby",
    ),
    "tsundere": (
        "它有点傲娇，嘴上不老实，心里是向着你的",
        "Lately it is a little tsundere: sharp tongue, soft heart",
    ),
    "direct": ("它有话直说，不绕弯子", "Lately it is direct: it says what it means"),
}


def _clamp(value: float) -> float:
    return max(-MAX_OFFSET, min(MAX_OFFSET, value))


def _band(value: float, low: float, high: float) -> float:
    """把一个数折成 -1 到 1：不高于 low 是 -1，不低于 high 是 1，中间线性过渡。"""
    if value <= low:
        return -1.0
    if value >= high:
        return 1.0
    return (value - low) / (high - low) * 2.0 - 1.0


def daily_targets(seconds: float, pats: int, chats: int) -> Dict[str, float]:
    """这一天往哪边偏：每根轴一个 -1 到 1 的数。纯函数，方便对着数。"""
    hours = seconds / 3600.0
    if hours <= 0.0:
        return dict.fromkeys(AXES, 0.0)
    total = pats + chats
    # 一天连三次互动都不到，看不出嘴硬不嘴硬
    tsundere = 0.0 if total < _MIN_INTERACTIONS else _band(pats / total, *_PAT_SHARE)
    return {
        "clingy": _band(chats / hours, *_CHATS_PER_HOUR),
        "lively": _band(pats / hours, *_PATS_PER_HOUR),
        "tsundere": tsundere,
    }


def yesterday_key(now: float) -> str:
    """now 的前一天是哪天（本地时间）。取中午往回数，避开夏令时那一小时。"""
    lt = time.localtime(now)
    noon = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 12, 0, 0, 0, 0, -1))
    return time.strftime("%Y-%m-%d", time.localtime(noon - 86400))


class Personality:
    """三根轴上的偏移。不依赖 Qt，也不带随机数。"""

    def __init__(self, offset: Optional[Mapping[str, float]] = None, day: str = "") -> None:
        self.offset: Dict[str, float] = {}
        for axis in AXES:
            try:
                self.offset[axis] = _clamp(float((offset or {}).get(axis, 0.0)))
            except (TypeError, ValueError):
                self.offset[axis] = 0.0
        self.day = str(day or "")
        # 结算的节奏（天）：跟着关系阶段变，见 behavior/bond.py 的 pace_days。不存盘，每次启动重新给。
        self.pace = TIME_CONSTANT_DAYS

    # ---- 读 ----
    def value(self, axis: str) -> float:
        return self.offset.get(axis, 0.0)

    def trait(self, axis: str) -> str:
        """这根轴偏向哪一栏；偏得不明显返回空串。"""
        value = self.offset.get(axis, 0.0)
        if value >= CLEAR_AT:
            return POLES[axis][0]
        if value <= -CLEAR_AT:
            return POLES[axis][1]
        return ""

    def traits(self) -> Tuple[str, ...]:
        return tuple(t for t in (self.trait(axis) for axis in AXES) if t)

    @property
    def changed(self) -> bool:
        return any(self.offset[axis] for axis in AXES)

    def hold_back(self) -> float:
        """它自己想说的话，有多大概率咽回去。"""
        return HOLD_BACK if "quiet" in self.traits() else 0.0

    def boost(self) -> float:
        """它主动找你的小事，乘上这个数。"""
        return BOOST if "lively" in self.traits() else 1.0

    def taste(self, like: str) -> Tuple[str, str]:
        """喂它一口，它爱不爱吃：→ (这一口的口味, 让口味变了的脾气；没变是空串)。

        ``like`` 是食物表上写的（love / ok / no）。脾气只动「还行」的那一档：傲娇的它嘴挑，
        还行的咬一口就摇头；有话直说的它不装，还行的也吃得香。最爱吃和绝不吃的，什么脾气
        都一样——那是它本来的口味。"""
        if like == "love" or like == "no":
            return like, ""
        trait = self.trait("tsundere")
        if like != "ok":  # 表上写坏的：当「还行」算，也不跟着脾气变
            return "ok", ""
        if trait == "tsundere":
            return "no", trait
        if trait == "direct":
            return "love", trait
        return "ok", ""

    def prompt(self, lang: str = "zh") -> str:
        """给 AI 的一句话：它最近是什么脾气。没有明显偏向时是空串。"""
        parts = [_pick(_HINTS[trait], lang) for trait in self.traits()]
        if not parts:
            return ""
        if lang.startswith("en"):
            return "; ".join(parts) + "."
        return "；".join(parts) + "。"

    # ---- 写 ----
    def settle(self, stats: Any, now: float) -> bool:
        """跨过一天了，就按昨天的相处结算一次。返回这次动没动。"""
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        if not self.day:
            # 第一次见面：只记下日子，不翻旧账
            self.day = today
            return False
        if today == self.day:
            return False
        yesterday = yesterday_key(now)
        moved = False
        if yesterday >= self.day:
            stat = None
            if stats is not None:
                stat = getattr(stats, "days", {}).get(yesterday)
            if stat is not None and stat.seconds >= MIN_DAY_SECONDS:
                targets = daily_targets(stat.seconds, stat.pats, stat.chats)
                for axis, target in targets.items():
                    self.offset[axis] = _move(self.offset[axis], target, self.pace)
                moved = True
        # 时钟往回拨、或者昨天它没在：都只把日子翻过去，不动偏移
        self.day = today
        return moved

    def reset(self) -> bool:
        """调回默认。"""
        changed = self.changed
        for axis in AXES:
            self.offset[axis] = 0.0
        return changed

    def tint(self, picks: Optional[Mapping[str, object]]) -> bool:
        """领养时你给它挑的那一口性子：``picks`` 是 ``{轴: -1、0 或 1}``（0 是没挑）。

        挑了的那几根落在 ``START_OFFSET`` 上，没挑的不动。之后照样按相处结算，这里不再管。
        返回这次动没动。
        """
        picks = picks if isinstance(picks, Mapping) else {}
        moved = False
        for axis in AXES:
            try:
                side = float(picks.get(axis, 0))
            except (TypeError, ValueError):
                side = 0.0
            if side == 0.0:
                continue
            value = START_OFFSET if side > 0 else -START_OFFSET
            if value != self.offset.get(axis, 0.0):
                self.offset[axis] = value
                moved = True
        return moved

    # ---- 存 ----
    def to_dict(self) -> Dict[str, Any]:
        # 「结算到哪一天了」总是要存：不然重启以后每次都被当成第一天，永远不结算
        data: Dict[str, Any] = {"day": self.day} if self.day else {}
        for axis in AXES:
            if self.offset[axis]:
                data[axis] = round(self.offset[axis], 4)
        return data  # 领养时挑的那一口也要在第一次结算之前就落盘，不然重启一次就没了

    @classmethod
    def from_dict(cls, data: Any) -> Personality:
        if not isinstance(data, Mapping):
            return cls()
        return cls(data, str(data.get("day", "") or ""))


def _move(current: float, target: float, pace: float = TIME_CONSTANT_DAYS) -> float:
    return _clamp(
        current + (target * MAX_OFFSET - current) / max(1.0, float(pace or TIME_CONSTANT_DAYS))
    )


def _pick(pair: Tuple[str, str], lang: str) -> str:
    return pair[1] if lang.startswith("en") else pair[0]


def describe(axis: str, positive: bool, lang: str = "zh") -> str:
    """设置页上每根轴两头的名字。"""
    names = {
        "clingy": ("黏人", "独立", "Clingy", "Independent"),
        "lively": ("活泼", "安静", "Lively", "Quiet"),
        "tsundere": ("傲娇", "直率", "Tsundere", "Direct"),
    }[axis]
    if lang.startswith("en"):
        return names[2] if positive else names[3]
    return names[0] if positive else names[1]
