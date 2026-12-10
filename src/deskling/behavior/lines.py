"""台词：角色默认台词之上的自定义台词文件，支持热加载；以及按时段挑台词。

自定义台词放在应用主目录的 ``lines/`` 下，每行一句：

    lines/<角色id>.txt   只给这个角色用（优先）
    lines.txt            所有角色共用（旧版写法，仍然认）

哪个文件都没改的话，就用角色自带的默认台词。保存后约 20 秒内生效。

**分时段。** 一句台词可以带时段标签，写成 ``[标签] 台词``，例如
``[morning] 早安喵``。标签见 ``characters.base.TIME_TAGS``（早晨、午后、傍晚、
深夜、周一、周五、周末）。规则只有两条：

- 带标签的只在对应时段说；
- 不带标签的任何时候都说（所以老的「每行一句」照样能用）。

不认识的标签（或者根本不是标签的方括号）不会被念出来：括号连同里面的字
一起被去掉，只留台词本身。角色方案里的 ``timed`` 一节、所有角色共用的
``resources/lines/shared.json`` 也会按时段并进台词池。

**关系阶段的话风。** 共用的那份里 ``stages`` 按等级号分栏（``"2"``、``"3"``……），
到了哪一级，闲逛时偶尔就多说出那一栏里的话（见 ``PetSim._with_stage``）；
``bond`` 是升级那一刻说的那一句。
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from deskling.characters.base import TIME_TAGS, Character

_TAG_RE = re.compile(r"^\[([a-z_]+)\]\s*(.+)$", re.IGNORECASE)
_ANY_BRACKET_RE = re.compile(r"^\[[^\[\]]{1,24}\]\s*")


def read_line_file(path: Path) -> List[str]:
    """读一个台词文件：每行一句，去掉首尾空白，跳过空行。读不到返回空列表。"""
    try:
        with open(str(path), encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    except OSError:
        return []


def active_time_tags(now: float) -> Tuple[str, ...]:
    """此刻命中的时段与星期标签。凌晨 3 点不会命中 morning，所以不会说「早安」。"""
    lt = time.localtime(now)
    tags: List[str] = []
    hour = lt.tm_hour
    if 5 <= hour < 12:
        tags.append("morning")
    elif 12 <= hour < 18:
        tags.append("afternoon")
    elif 18 <= hour < 23:
        tags.append("evening")
    else:
        tags.append("late_night")
    if lt.tm_wday == 0:
        tags.append("monday")
    elif lt.tm_wday == 4:
        tags.append("friday")
    elif lt.tm_wday >= 5:
        tags.append("weekend")
    return tuple(tags)


def parse_tagged_line(raw: str) -> Tuple[Optional[str], str]:
    """拆开一句带标签的台词，返回 (标签或 None, 台词)。

    认识的标签才当标签用；别的前导方括号一律不念出来——气泡里不该出现
    ``[某个词]`` 这种东西，哪怕它是模型随手写的。
    """
    text = raw.strip()
    m = _TAG_RE.match(text)
    if m:
        tag = m.group(1).lower()
        if tag in TIME_TAGS:
            return tag, m.group(2).strip()
    text = _ANY_BRACKET_RE.sub("", text, count=1).strip()
    return None, text


def filter_lines_for_time(lines: Sequence[str], tags: Sequence[str]) -> List[str]:
    """按命中的标签过滤台词：不带标签的都留着，带标签的只在命中时说。"""
    active = set(tags)
    out: List[str] = []
    for raw in lines:
        tag, text = parse_tagged_line(raw)
        if text and (tag is None or tag in active):
            out.append(text)
    return out


def strip_tags(lines: Sequence[str]) -> List[str]:
    """去掉所有标签只留台词。当前时段把带标签的全过滤掉时用它兜底，保证有话可说。"""
    return [text for text in (parse_tagged_line(raw)[1] for raw in lines) if text]


@dataclass(frozen=True)
class SharedLines:
    """所有角色共用的兜底台词（``resources/lines/shared.json`` 的某一种语言）。"""

    timed: Mapping[str, Tuple[str, ...]]
    mood: Mapping[str, Tuple[str, ...]]
    bond: Mapping[str, Tuple[str, ...]]
    bye: Tuple[str, ...]
    care: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # 关心你的那几句
    personality: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # 性格台词
    feed: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # 投喂台词
    found: Tuple[str, ...] = ()  # 叼着东西回来时说的
    riddle: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # 猜灯谜：right / wrong
    stages: Mapping[str, Tuple[str, ...]] = field(
        default_factory=dict
    )  # 关系阶段的话风，键是等级号
    report: Tuple[str, ...] = ()  # 拿出每周小报时说的
    music: Tuple[str, ...] = ()  # 听见一首没听过的歌时说的
    weather: Tuple[str, ...] = ()  # 外面忽然冷下来了时说的
    calendar: Tuple[str, ...] = ()  # 快开会了时说的
    tasks: Tuple[str, ...] = ()  # 待办清空、撒花的时候说的
    clipboard: Mapping[str, Tuple[str, ...]] = field(
        default_factory=dict
    )  # 你复制了个新东西时好奇的话，按类型分栏：link / code / image / text

    def timed_lines(self, tags: Sequence[str]) -> Tuple[str, ...]:
        out: List[str] = []
        for tag in tags:
            out.extend(self.timed.get(tag, ()))
        return tuple(out)

    def mood_lines(self, mood: str) -> Tuple[str, ...]:
        return self.mood.get(mood, ())

    def bond_lines(self, level: int) -> Tuple[str, ...]:
        return self.bond.get(str(level), ())

    def stage_lines(self, level: int) -> Tuple[str, ...]:
        """到了这个关系阶段之后，闲逛时偶尔会多说的那几句。没有这一级就是空的。"""
        return self.stages.get(str(level), ())

    def care_lines(self, key: str) -> Tuple[str, ...]:
        """关心你的话：夜深了、专注结束、你不在的时候……没有这一类就是空的。"""
        return self.care.get(key, ())

    def personality_lines(self, trait: str) -> Tuple[str, ...]:
        """它偏向哪一栏脾气时多说的话（所有角色通用的那几句）。"""
        return self.personality.get(trait, ())

    def feed_lines(self, taste: str) -> Tuple[str, ...]:
        """喂它吃一口之后说的话：爱吃、还行、不爱吃、吃饱了。"""
        return self.feed.get(taste, ())

    def riddle_lines(self, key: str) -> Tuple[str, ...]:
        """猜灯谜时说的话：``right`` 猜对了（没有小东西可给的时候说）、``wrong`` 猜错了
        （``{answer}`` 换成正确答案）。"""
        return self.riddle.get(key, ())

    def clipboard_lines(self, kind: str) -> Tuple[str, ...]:
        """你复制了个新东西时好奇的话：按类型取（``link`` / ``code`` / ``image`` /
        ``text``）；没配这一类就按一般文字说。"""
        return self.clipboard.get(kind) or self.clipboard.get("text") or ()


EMPTY_SHARED = SharedLines(timed={}, mood={}, bond={}, bye=())
_shared_cache: Dict[str, SharedLines] = {}


def shared_lines(lang: str = "zh") -> SharedLines:
    """读共用的兜底台词。文件缺失或损坏时返回一份全空的，只是少了这些话，不影响运行。"""
    from deskling.core import paths

    key = "en" if str(lang).lower().startswith("en") else "zh"
    hit = _shared_cache.get(key)
    if hit is not None:
        return hit

    def group(raw: Optional[Mapping], name: str) -> Mapping[str, Tuple[str, ...]]:
        section = raw.get(name) if isinstance(raw, Mapping) else None
        out: Dict[str, Tuple[str, ...]] = {}
        if isinstance(section, Mapping):
            for k, items in section.items():
                if isinstance(items, str):
                    items = [items]  # 只有一句时可以直接写成字符串，不必包成列表
                if isinstance(items, list):
                    values = tuple(str(s).strip() for s in items if str(s).strip())
                    if values:
                        out[str(k)] = values
        return out

    result = EMPTY_SHARED
    try:
        with open(str(paths.resource("lines") / "shared.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if isinstance(data, Mapping):
        section = data.get(key)
        if not isinstance(section, Mapping):
            section = data.get("zh")  # 缺的语言回退中文
        if isinstance(section, Mapping):
            bye = section.get("bye")
            # found 是一串台词，不是 {标签: […]}；单独写一句字符串也认
            raw_found = section.get("found")
            if isinstance(raw_found, str):
                raw_found = [raw_found]
            report = section.get("report")
            music = section.get("music")
            weather = section.get("weather")
            calendar = section.get("calendar")
            tasks = section.get("tasks")
            result = SharedLines(
                timed=group(section, "timed"),
                mood=group(section, "mood"),
                bond=group(section, "bond"),
                bye=tuple(str(s).strip() for s in bye if str(s).strip())
                if isinstance(bye, list)
                else (),
                care=group(section, "care"),
                personality=group(section, "personality"),
                feed=group(section, "feed"),
                found=tuple(str(x).strip() for x in raw_found or () if str(x).strip())
                if isinstance(raw_found, list)
                else (),
                riddle=group(section, "riddle"),
                stages=group(section, "stages"),
                report=tuple(str(s).strip() for s in report if str(s).strip())
                if isinstance(report, list)
                else (),
                music=tuple(str(s).strip() for s in music if str(s).strip())
                if isinstance(music, list)
                else (),
                weather=tuple(str(s).strip() for s in weather if str(s).strip())
                if isinstance(weather, list)
                else (),
                calendar=tuple(str(s).strip() for s in calendar if str(s).strip())
                if isinstance(calendar, list)
                else (),
                tasks=tuple(str(s).strip() for s in tasks if str(s).strip())
                if isinstance(tasks, list)
                else (),
                clipboard=group(section, "clipboard"),
            )
    _shared_cache[key] = result
    return result


class LineBook:
    """台词来源。缓存每个文件的修改时间，只在文件变了的时候重读。"""

    def __init__(self, directory: Path, shared_file: Optional[Path] = None) -> None:
        self.directory = Path(directory)
        self.shared_file = Path(shared_file) if shared_file else self.directory.parent / "lines.txt"
        self._cache: Dict[Path, Tuple[float, List[str]]] = {}

    def path_for(self, character_id: str) -> Path:
        return self.directory / (character_id + ".txt")

    def _read(self, path: Path) -> List[str]:
        try:
            mtime = os.path.getmtime(str(path))
        except OSError:
            mtime = 0.0
        hit = self._cache.get(path)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        lines = read_line_file(path) if mtime else []
        self._cache[path] = (mtime, lines)
        return lines

    def custom_lines(self, character_id: str) -> List[str]:
        """用户自定义的闲逛台词；没有自定义就返回空列表。"""
        lines = self._read(self.path_for(character_id))
        if lines:
            return lines
        return self._read(self.shared_file)

    def idle_lines(
        self,
        character: Character,
        lines: Optional[object] = None,
        *,
        now: Optional[float] = None,
        lang: str = "zh",
    ) -> List[str]:
        """闲逛时用的台词池：有自定义就用自定义，否则用角色当前语言的默认台词。

        ``lines`` 传角色当前语言的台词集（sim.voice）；省略时用角色自带的（中文）。

        传了 ``now`` 就按时段来：自定义台词里带标签的只留命中时段的；角色自己的
        分时段台词（没有就用共用的那份）接在后面。不传 ``now`` 是老行为——
        原样返回，不分时段。
        """
        custom = self.custom_lines(character.id)
        current = getattr(lines, "timed", None) if lines is not None else None
        own = getattr(character.lines, "timed", None) or {}
        if now is None:
            if custom:
                return list(custom)
            return list(getattr(lines, "idle", None) or character.lines.idle)

        tags = active_time_tags(now)
        # 角色自己的分时段台词优先；角色没配（比如资源包里的团子）就用共用的那份
        timed_lines: List[str] = []
        source = current if current else own
        for tag in tags:
            timed_lines.extend((source or {}).get(tag, ()))
        if not timed_lines:
            timed_lines.extend(shared_lines(lang).timed_lines(tags))

        if custom:
            pool = filter_lines_for_time(custom, tags)
            if not pool:  # 自定义台词全带着别的时段的标签：宁可不说时段话，也不能没话可说
                pool = strip_tags(custom)
            return pool + timed_lines
        fallback = list(getattr(lines, "idle", None) or character.lines.idle)
        return filter_lines_for_time(fallback, tags) + timed_lines

    def reload_if_changed(self) -> bool:
        """有台词文件在磁盘上变了吗？变了就刷新缓存并返回 True。"""
        changed = False
        for path in list(self._cache):
            try:
                mtime = os.path.getmtime(str(path))
            except OSError:
                mtime = 0.0
            if mtime != self._cache[path][0]:
                del self._cache[path]
                self._read(path)
                changed = True
        return changed
