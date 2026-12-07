"""剧情：一串「动作 + 台词」，在合适的时刻放一小段，讲它自己的故事。

剧情是数据（``resources/stories/<章节>.json``），不是代码。一章由几个片段
（beat）组成，每个片段写清楚三件事：

- **什么时候讲**（``trigger``）：关系上的条件——陪着满多少分钟、领养满几天、
  有过什么里程碑（比如「主人离开又回来过」），以及允许开讲的时刻。
- **做什么、说什么**（``scene``）：一串步骤，每步一个动作配一句台词。
- **留下的东西**：下一个片段的条件。

时刻只有三种，都是主人本来就会看它一眼的时候：``startup``（刚开机走进来）、
``return``（主人刚回来）、``rest``（主人停下手里的活）。主人连续工作的时候
剧情永远不会插进来。

规矩（来自设计理念和世界观里的叙事红线）：每句不超过 14 个字；可以跳过，
跳过之后不再放；可以回看；主线只跟着关系走，不看日历——晚装的人不会错过。
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

MOMENTS = ("startup", "return", "rest")
STEP_KINDS = ("idle", "look_left", "look_right", "walk_left", "walk_right", "hop", "hearts")
DEFAULT_HOLD = 3.0  # 一步停多久：要盖过气泡显示一句台词的时间
MAX_LINE_LEN = 14  # 中文一句的上限；超了的不念，宁可少一句
MAX_LINE_EN_LEN = 40  # 英文一句的宽松上限


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


@dataclass(frozen=True)
class Step:
    """一步：一个动作配一句台词。"""

    do: str = "idle"
    say: str = ""
    hold: float = DEFAULT_HOLD
    distance: int = 36  # walk_* 走多远（像素）


@dataclass(frozen=True)
class Beat:
    """一个剧情片段。"""

    id: str
    title: str
    steps: Tuple[Step, ...]
    moments: Tuple[str, ...] = MOMENTS  # 允许在哪些时刻开讲
    after_minutes: float = 0.0  # 陪着满这么多分钟（0 = 不管）
    after_days: int = 0  # 领养满这么多天（0 = 不管）
    needs_flag: str = ""  # 需要的里程碑标记（"" = 不管）

    def due(self, moment: str, *, minutes: float, days: int, flags: Sequence[str]) -> bool:
        """此刻这个片段该不该放。"""
        if moment not in self.moments:
            return False
        if self.after_minutes and minutes + 1e-6 < self.after_minutes:
            return False
        if self.after_days and days < self.after_days:
            return False
        return not (self.needs_flag and self.needs_flag not in flags)


@dataclass(frozen=True)
class Story:
    id: str
    title: str
    beats: Tuple[Beat, ...] = ()


def _text(value: object, lang: str) -> str:
    """``"一句话"`` 或者 ``{"zh": "…", "en": "…"}`` 都认；要的语言没有就回退中文。"""
    if isinstance(value, Mapping):
        for key in (lang, "zh", "en"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
        for text in value.values():
            if isinstance(text, str) and text.strip():
                return text.strip()
        return ""
    return str(value).strip() if isinstance(value, str) else ""


def _number(value: object, default: float) -> float:
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return num if num == num and num >= 0 else default


def parse_story(data: object, lang: str = "zh") -> Optional[Story]:
    """把一份章节 JSON 解析成 ``Story``。顶层不是对象、或者一个片段都没有，返回 None。

    永远不抛异常：写坏的一步被跳过，写坏的一个片段被跳过，其它的照放。
    """
    if not isinstance(data, Mapping):
        return None
    story_id = str(data.get("id") or "").strip()
    if not story_id:
        return None
    beats: List[Beat] = []
    raw_beats = data.get("beats")
    for raw in raw_beats if isinstance(raw_beats, list) else ():
        if not isinstance(raw, Mapping) or not str(raw.get("id") or "").strip():
            continue
        steps: List[Step] = []  # 这个片段的步骤（每个片段从空列表开始）
        raw_steps = raw.get("scene")
        for item in raw_steps if isinstance(raw_steps, list) else ():
            if not isinstance(item, Mapping):
                continue
            kind = str(item.get("do") or "idle")
            if kind not in STEP_KINDS:
                continue
            say = _text(item.get("say"), lang)
            limit = MAX_LINE_EN_LEN if _is_en(lang) else MAX_LINE_LEN
            if say and len(say) > limit:
                log.warning("剧情 %s 有一句太长（%d 字），这一句不念: %s", story_id, len(say), say)
                say = ""
            steps.append(
                Step(
                    do=kind,
                    say=say,
                    hold=max(1.0, _number(item.get("hold"), DEFAULT_HOLD)),
                    distance=int(_number(item.get("distance"), 36)),
                )
            )
        trigger = raw.get("trigger") if isinstance(raw.get("trigger"), Mapping) else {}
        moments = tuple(
            m for m in (str(x) for x in trigger.get("moments", MOMENTS)) if m in MOMENTS
        )
        beats.append(
            Beat(
                id=str(raw["id"]).strip(),
                title=_text(raw.get("title"), lang) or str(raw["id"]).strip(),
                steps=tuple(steps),
                moments=moments or MOMENTS,
                after_minutes=_number(trigger.get("after_minutes"), 0.0),
                after_days=int(_number(trigger.get("after_days"), 0.0)),
                needs_flag=str(trigger.get("needs_flag") or "").strip(),
            )
        )
    if not beats:
        return None
    return Story(id=story_id, title=_text(data.get("title"), lang) or story_id, beats=tuple(beats))


def load_stories(directory: Optional[Path] = None, lang: str = "zh") -> Tuple[Story, ...]:
    """读一个目录下的全部章节（``*.json``，按文件名排序）。目录没有就是空的。"""
    from deskling.core import paths

    folder = Path(directory) if directory is not None else paths.resource("stories")
    stories: List[Story] = []
    try:
        files = sorted(folder.glob("*.json"))
    except OSError:
        return ()
    for path in files:
        try:
            with open(str(path), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            log.warning("剧情 %s 读取失败，已跳过: %s", path.name, e)
            continue
        story = parse_story(data, lang)
        if story is not None:
            stories.append(story)
    return tuple(stories)


def days_since(iso: str, now: float) -> int:
    """从存档里的领养时间到今天过了几个日历日。读不出来就当成很久以前。"""
    try:
        adopted = time.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S")
        today = time.localtime(now)
        start = time.mktime((adopted.tm_year, adopted.tm_mon, adopted.tm_mday, 12, 0, 0, 0, 0, -1))
        day = time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 12, 0, 0, 0, 0, -1))
    except (ValueError, OverflowError, TypeError):
        return 9999
    return max(0, int(round((day - start) / 86400.0)))


class StoryPlayer:
    """放剧情的人。它只管「什么时候放、放哪一段、放到第几步」；
    每一步落到桌宠身上（走、看、跳、说话）由 sim 执行。"""

    def __init__(self, stories: Sequence[Story], progress: Optional[Mapping] = None) -> None:
        self.stories: Tuple[Story, ...] = tuple(stories)
        self.seen: List[str] = []
        self.flags: Dict[str, float] = {}
        self._playing: Optional[Beat] = None
        self._replay = False
        self._index = 0
        self.changed = False  # 进度变了，该存盘了
        self.load_progress(progress)

    # ------------------------------------------------------------ 进度
    def load_progress(self, progress: Optional[Mapping]) -> None:
        self.seen, self.flags = [], {}
        if isinstance(progress, Mapping):
            raw_seen = progress.get("seen")
            if isinstance(raw_seen, (list, tuple)):
                self.seen = [str(x) for x in raw_seen if isinstance(x, str)]
            raw_flags = progress.get("flags")
            if isinstance(raw_flags, Mapping):
                for key, value in raw_flags.items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        self.flags[str(key)] = float(value)

    def progress(self) -> dict:
        return {"seen": list(self.seen), "flags": dict(sorted(self.flags.items()))}

    def has_progress(self) -> bool:
        return bool(self.seen or self.flags)

    def note(self, flag: str, now: float) -> bool:
        """记一个里程碑（比如「主人离开又回来过」）。第一次记到才返回 True。"""
        if flag in self.flags:
            return False
        self.flags[flag] = now
        self.changed = True
        return True

    @property
    def playing(self) -> Optional[Beat]:
        return self._playing

    def find(self, beat_id: str) -> Optional[Beat]:
        for story in self.stories:
            for beat in story.beats:
                if beat.id == beat_id:
                    return beat
        return None

    def replayable(self) -> Tuple[Beat, ...]:
        """看过的片段，按顺序。给右键菜单的「回看」用。"""
        out: List[Beat] = []
        for story in self.stories:
            out.extend(beat for beat in story.beats if beat.id in self.seen)
        return tuple(out)

    # ------------------------------------------------------------ 什么时候放
    def due(self, moment: str, *, minutes: float, days: int) -> Optional[Beat]:
        """此刻有没有该放的片段：按章节、按顺序，第一个没看过又满足条件的那一个。"""
        if self._playing is not None:
            return None
        for story in self.stories:
            pending = [beat for beat in story.beats if beat.id not in self.seen]
            if not pending:
                continue
            beat = pending[0]  # 前面的还没看，后面的不许先放
            if beat.due(moment, minutes=minutes, days=days, flags=list(self.flags)):
                return beat
            return None
        return None

    # ------------------------------------------------------------ 放
    def begin(self, beat: Beat, replay: bool = False) -> None:
        self._playing, self._replay, self._index = beat, replay, -1

    def next_step(self) -> Optional[Step]:
        """下一步；放完了返回 None，并把这一段记成看过。"""
        beat = self._playing
        if beat is None:
            return None
        self._index += 1
        if self._index < len(beat.steps):
            return beat.steps[self._index]
        self.finish()
        return None

    def finish(self) -> None:
        """这一段到此为止（放完了，或者被跳过——两种都算看过，都不会再放）。"""
        beat, self._playing = self._playing, None
        if beat is not None and not self._replay and beat.id not in self.seen:
            self.seen.append(beat.id)
            self.changed = True
        self._replay = False
