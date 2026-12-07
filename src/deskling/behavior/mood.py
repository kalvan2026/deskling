"""心情：此刻的情绪，几分钟到十几分钟就过去，决定它说话的调子和走路的快慢。

六种心情（``MOODS``）::

    calm     平静   默认
    happy    开心   被摸、被摸了很久
    sleepy   困倦   深夜。走得很慢，睡一觉就好
    excited  兴奋   主人回来了。走得轻快
    curious  好奇   发呆时发现了什么（追蝴蝶）
    sulking  委屈   被摔到地上。最长两分钟，摸一下立刻好

委屈是唯一带一点负面色彩的心情，它满足设计理念里的三个条件：很小、很短、
会自己好。它**不写进存档**——过了就过了，不留任何记录；任何心情都不会累积，
更没有会因为「你不够关心」而变坏的东西。

心情影响三样：说什么（心情台词，角色方案里的 ``mood`` 一节）、怎么动
（``walk_speed_scale``）、AI 怎么答（``prompt_hint`` 拼进对话的系统提示词）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

MOODS = ("calm", "happy", "sleepy", "excited", "curious", "sulking")
SULK_MAX_SEC = 120.0  # 委屈最长两分钟，到点自己好

# 每种心情持续多久（秒）。calm 一直到有别的事发生为止。
DURATION: Dict[str, float] = {
    "happy": 300.0,
    "sleepy": 600.0,
    "excited": 600.0,
    "curious": 120.0,
    "sulking": SULK_MAX_SEC,
}

# 走路速度的倍率。困倦和委屈走得慢，开心和兴奋走得快。
# 步态的帧率跟着速度一起变，所以不会滑步。
WALK_SPEED_SCALE: Dict[str, float] = {
    "calm": 1.0,
    "happy": 1.12,
    "sleepy": 0.72,
    "excited": 1.25,
    "curious": 0.9,
    "sulking": 0.6,
}

# 心情的轻重。新的心情要盖过当前的，得不比它轻：好奇冲淡不了开心的兴头，
# 困倦压不过委屈。只有委屈（最重）和摸一下带来的开心（on_pat）是例外。
_WEIGHT: Dict[str, int] = {
    "calm": 0,
    "curious": 1,
    "sleepy": 2,
    "happy": 3,
    "excited": 3,
    "sulking": 4,
}

# 给 AI 的提示词：让它答话的调子跟着心情走
PROMPT_HINTS: Dict[str, Dict[str, str]] = {
    "zh": {
        "calm": "它此刻心情平静放松。",
        "happy": "它此刻很开心，语气轻快。",
        "sleepy": "它此刻有点困倦，说话慢悠悠的、句子更短。",
        "excited": "它此刻很兴奋，语气活泼雀跃。",
        "curious": "它此刻充满好奇，对什么都想凑近看看。",
        "sulking": "它刚才被摔了一下，有点小委屈，但摸一下就会立刻好起来。",
    },
    "en": {
        "calm": "Right now it feels calm and relaxed.",
        "happy": "Right now it feels happy and light-hearted.",
        "sleepy": "Right now it feels sleepy: slow, short sentences.",
        "excited": "Right now it feels excited and bouncy.",
        "curious": "Right now it is curious about everything.",
        "sulking": "It was just dropped and is a tiny bit sulky; a pat cheers it right up.",
    },
}


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def prompt_hint(mood: str, lang: str = "zh") -> str:
    bucket = PROMPT_HINTS["en" if _is_en(lang) else "zh"]
    return bucket.get(mood, bucket["calm"])


@dataclass
class MoodTracker:
    """当前的心情。``until`` 是它自然结束的时刻；calm 没有结束时刻（记 0）。"""

    name: str = "calm"
    until: float = 0.0

    def current(self, now: float) -> str:
        """此刻的心情。到点了就自己回到平静，不留痕迹。"""
        if self.name != "calm" and self.until > 0.0 and now >= self.until:
            self.name, self.until = "calm", 0.0
        return self.name

    def set(self, name: str, now: float, duration: Optional[float] = None) -> bool:
        """换一种心情。被更重的心情压着、或者本来就是这种心情时什么都不做。

        返回心情有没有变。委屈的时长被封顶在两分钟，谁也延长不了。
        """
        if name not in MOODS or name == "calm":
            return self.clear()
        self.current(now)
        if name == self.name:
            self.until = now + DURATION[name]  # 同一种心情：续一会儿
            return False
        if _WEIGHT[name] < _WEIGHT.get(self.name, 0):
            return False
        span = DURATION[name] if duration is None else float(duration)
        if name == "sulking":
            span = min(span, SULK_MAX_SEC)
        self.name, self.until = name, now + max(1.0, span)
        return True

    def clear(self) -> bool:
        """回到平静。"""
        if self.name == "calm":
            return False
        self.name, self.until = "calm", 0.0
        return True

    # ------------------------------------------------------------ 触发
    def on_pat(self, now: float) -> bool:
        """摸一下：委屈立刻好，心情变好。"""
        if self.name == "sulking":
            self.clear()
        return self.set("happy", now)

    def on_fall_land(self, now: float) -> bool:
        """被摔到地上：委屈最多两分钟。委屈比哪种心情都重，直接盖掉。"""
        return self.set("sulking", now)

    def on_owner_back(self, now: float) -> bool:
        """主人回来了：兴奋。"""
        return self.set("excited", now)

    def on_woke_up(self) -> bool:
        """睡醒了，精神了：不困了。"""
        if self.name == "sleepy":
            return self.clear()
        return False

    def on_late_night(self, late: bool, now: float) -> bool:
        """深夜让它发困（主人状态的信号告诉它的）；天亮了就不困了。"""
        if late:
            return self.set("sleepy", now)
        if self.name == "sleepy":
            return self.clear()
        return False

    # ------------------------------------------------------------ 心情带来的差别
    def walk_speed_scale(self, now: float) -> float:
        return WALK_SPEED_SCALE.get(self.current(now), 1.0)

    def to_dict(self, now: Optional[float] = None) -> dict:
        """写进存档的内容。委屈不存：它是会自己好的小事，过了就不该还在。"""
        mood = self.name if now is None else self.current(now)
        if mood == "sulking" or mood not in MOODS:
            return {"name": "calm", "until": 0.0}
        return {"name": mood, "until": float(self.until)}

    @classmethod
    def from_dict(cls, data: Optional[Mapping]) -> MoodTracker:
        """从存档读。没有 mood 段的老存档、或者写坏了，都是平静。"""
        if not isinstance(data, Mapping):
            return cls()
        name = str(data.get("name") or "calm")
        if name not in MOODS or name == "sulking":
            return cls()
        try:
            until = float(data.get("until") or 0.0)
        except (TypeError, ValueError):
            until = 0.0
        tracker = cls(name=name, until=until)
        # 存的时候是开心，隔了三天才再打开：早就自己好了
        tracker.current(time.time() + 1.0)
        return tracker


def mood_lines_for(
    mood: str,
    own: Optional[Mapping[str, Tuple[str, ...]]],
    shared: Mapping[str, Tuple[str, ...]],
) -> Tuple[str, ...]:
    """某种心情的台词：角色自己配的优先，没配就用共用的。"""
    pool = (own or {}).get(mood) or shared.get(mood) or ()
    return tuple(pool)
