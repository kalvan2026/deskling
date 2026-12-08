"""角色定义与注册表：新增一只桌宠，只需写一个文件并注册。

最小示例见 docs/EXTENSION.md。内置角色在 cat.py / duck.py / penguin.py，它们的台词
不在代码里，在 ``resources/lines/<角色id>.json`` 的语言方案里。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Tuple

from PySide6.QtGui import QPainter

# 台词的时段标签。角色台词方案和用户的 lines/<角色id>.txt 里都可以用
# ``[标签] 台词`` 的写法，带标签的只在对应时段说（见 behavior/lines.py）。
TIME_TAGS = (
    "morning",  # 早晨 5~12 点
    "afternoon",  # 午后 12~18 点
    "evening",  # 傍晚 18~23 点
    "late_night",  # 深夜 23~次日 5 点
    "monday",  # 周一
    "friday",  # 周五
    "weekend",  # 周六、周日
)


@dataclass(frozen=True)
class Lines:
    """一个语言下的默认台词。``lines/<角色id>.txt`` 可以覆盖 idle 这一栏。

    come / morph / morph_variant 是指令与变身的回应，可选（空池就不说话），
    内置角色在 ``resources/lines/<角色id>.json`` 里按语言配好。
    personality / feed 两节也是可选的，缺了就用所有角色共用的那几句。
    """

    idle: Tuple[str, ...] = ()  # 平时闲逛
    land: Tuple[str, ...] = ()  # 落地
    sleep: Tuple[str, ...] = ()  # 入睡
    wake: Tuple[str, ...] = ()  # 睡醒
    owner_back: Tuple[str, ...] = ()  # 主人回来把它惊醒
    greeting: str = "..."  # 启动见面
    come: Tuple[str, ...] = ()  # 被叫过来的回应
    morph: Tuple[str, ...] = ()  # 变身成另一个角色（说的是新角色的话）
    morph_variant: Tuple[str, ...] = ()  # 换形态
    bye: Tuple[str, ...] = ()  # 退出时回桌外前说的道别
    # 分时段闲逛台词：{时段标签: (台词, ...)}。带标签的只在对应时段说，见 TIME_TAGS
    timed: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    # 心情台词：{心情名: (台词, ...)}，见 behavior/mood.py 的 MOODS
    mood: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    # 性格台词：{偏向: (台词, ...)}，偏向见 behavior/personality.py 的 TRAITS
    personality: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    # 投喂台词：{爱吃程度: (台词, ...)}，键是 love / ok / no / full；另有 tsundere、direct
    # 两栏可选：脾气把「还行」的那一口改了口味时说的（见 behavior/personality.py 的 taste）
    feed: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)

    def timed_lines(self, tags) -> Tuple[str, ...]:
        """当前命中的几个时段标签各自的台词，按标签顺序接起来。"""
        out: List[str] = []
        for tag in tags:
            out.extend(self.timed.get(tag, ()))
        return tuple(out)

    def mood_lines(self, mood: str) -> Tuple[str, ...]:
        """某种心情下的台词；没配就是空的。"""
        return self.mood.get(mood, ())


@dataclass(frozen=True)
class Variant:
    """同一只桌宠的不同形态（公仔 / 姑娘、配色、装饰）。"""

    id: str  # "m" / "f"，存档里记的是它
    name: str  # 显示名，也是 AI 人格里的自称
    palette: Mapping[str, Tuple[int, ...]]
    names: Mapping[str, str] = field(default_factory=dict)  # 各语言显示名，缺的回退 name

    def display(self, lang: str) -> str:
        """按语言取形态显示名；没这种语言就回退默认名。"""
        return self.names.get(lang) or self.name


@dataclass(frozen=True)
class Character:
    id: str  # 唯一 ID：存档、台词文件、叫声文件名都用它
    name: str  # 菜单里显示的名字
    emoji: str
    variants: Tuple[Variant, ...]
    draw: Callable[[QPainter, dict, str], None]  # (painter, 姿态参数, 形态 id)
    lines: Lines
    catchphrase: str = "…"  # 口癖，每日台词生成时用
    persona: str = ""  # 一句话人设，给 AI 的提示词用
    names: Mapping[str, str] = field(default_factory=dict)  # 各语言显示名，缺的回退 name
    # 站立时头顶的位置（画面坐标）。节日配饰（圣诞帽）戴在这里；
    # 不填就不戴——第三方的角色没有登记落点，不能把帽子画到半空里去。
    hat_anchor: Optional[Tuple[float, float]] = None
    # 头心的位置（画面坐标）。点头、仰头时头绕着它转，戴在头上的配饰（圣诞帽）
    # 要跟着一起动，就得知道它在哪儿。不填的，配饰只跟着头上下挪。
    head_pivot: Optional[Tuple[float, float]] = None

    def display_name(self, lang: str) -> str:
        """按语言取角色显示名；没这种语言就回退默认名。"""
        return self.names.get(lang) or self.name

    def variant(self, variant_id: Optional[str]) -> Variant:
        """按 id 取形态；没这个 id 就退回第一个。"""
        for v in self.variants:
            if v.id == variant_id:
                return v
        return self.variants[0]

    def has_variant(self, variant_id: Optional[str]) -> bool:
        return any(v.id == variant_id for v in self.variants)

    @property
    def variant_ids(self) -> Tuple[str, ...]:
        return tuple(v.id for v in self.variants)

    def role_name(self, variant_id: Optional[str]) -> str:
        """AI 人格里的称呼，比如「奶油猫妹妹」。"""
        return self.variant(variant_id).name

    def check(self) -> List[str]:
        """自检，返回问题列表（空列表表示合法）。注册时和测试里都会调用。"""
        problems = []
        if not re.match(r"^[a-z][a-z0-9_]{0,31}$", self.id):
            problems.append(f"角色 id 只能是小写字母、数字、下划线，且以字母开头: {self.id!r}")
        if not self.variants:
            problems.append("至少要有一个形态")
        ids = [v.id for v in self.variants]
        if len(set(ids)) != len(ids):
            problems.append(f"形态 id 重复: {ids}")
        for v in self.variants:
            if not re.match(r"^[a-z0-9]{1,16}$", v.id or ""):
                problems.append(f"形态 id 只能是小写字母或数字: {v.id!r}")
            if not v.name:
                problems.append(f"形态 {v.id!r} 缺少名字")
        for event in ("idle", "land", "sleep", "wake", "owner_back"):
            pool = getattr(self.lines, event)
            if not pool or not all(isinstance(s, str) and s.strip() for s in pool):
                problems.append(f"台词 lines.{event} 不能为空")
        if not self.lines.greeting.strip():
            problems.append("台词 lines.greeting 不能为空")
        if not self.name.strip():
            problems.append("缺少角色名字")
        return problems


_REGISTRY: Dict[str, Character] = {}
DEFAULT_CHARACTER_ID = "duck"  # 第一次领养的是鸭鸭


class CharacterError(ValueError):
    pass


def _read_lines_file(path, lang: str) -> Lines:
    """读一份台词方案文件，取其中一个语言的段。

    台词是内容，不写在代码里：每种语言一段，缺哪个事件就用不上那份方案。
    文件缺失、不是合法 JSON、缺语言段都会抛 ``CharacterError``——让角色在
    登记时就失败，而不是到了屏幕上才哑掉。
    """
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise CharacterError(f"台词方案读不到: {path} ({e})") from e
    if not isinstance(data, Mapping):
        raise CharacterError(f"台词方案顶层应该是对象: {path}")
    pools = data.get(lang)
    if not isinstance(pools, Mapping):
        # 模板角色文件的语言段嵌在 lines 键下（一份文件既是角色声明又是台词方案）
        nested = data.get("lines")
        pools = nested.get(lang) if isinstance(nested, Mapping) else None
    if not isinstance(pools, Mapping):
        raise CharacterError(f"台词方案里没有 {lang!r} 这份: {path}")

    def pool(event: str) -> Tuple[str, ...]:
        items = pools.get(event, ())
        if not isinstance(items, (list, tuple)):
            return ()
        return tuple(str(s).strip() for s in items if str(s).strip())

    def group(section: str) -> Dict[str, Tuple[str, ...]]:
        """{标签: (台词, ...)} 形式的一节；不是对象、或者哪一栏不是列表，就当没写。"""
        raw = pools.get(section)
        out: Dict[str, Tuple[str, ...]] = {}
        if isinstance(raw, Mapping):
            for key, items in raw.items():
                if isinstance(items, (list, tuple)):
                    values = tuple(str(s).strip() for s in items if str(s).strip())
                    if values:
                        out[str(key)] = values
        return out

    # 分时段台词既认 ``"timed": {"morning": [...]}`` 的写法，也认直接写在外层的
    # ``"morning": [...]``（和 idle、land 这些事件并列）。外层的优先。
    timed = group("timed")
    for tag in TIME_TAGS:
        values = pool(tag)
        if values:
            timed[tag] = values

    return Lines(
        idle=pool("idle"),
        land=pool("land"),
        sleep=pool("sleep"),
        wake=pool("wake"),
        owner_back=pool("owner_back"),
        greeting=str(pools.get("greeting", "")).strip(),
        come=pool("come"),
        morph=pool("morph"),
        morph_variant=pool("morph_variant"),
        bye=pool("bye"),
        timed=timed,
        mood=group("mood"),
        personality=group("personality"),
        feed=group("feed"),
    )


# 资源包登记的台词方案文件（角色 id → 文件路径）。取词时先看这里，
# 缺哪个语言再落到内置方案；没有资源包时它是空的，行为与从前完全一致。
_LINES_SOURCES: Dict[str, Path] = {}


def register_lines_source(character_id: str, path) -> None:
    """登记一个角色的台词方案文件（资源包用）。"""
    _LINES_SOURCES[character_id] = Path(path)


def unregister_lines_source(character_id: str) -> None:
    _LINES_SOURCES.pop(character_id, None)


def load_lines(character_id: str, lang: str = "zh") -> Lines:
    """读一个角色一个语言的台词方案。

    依次看资源包登记的方案文件和内置的 ``lines/<角色id>.json``，第一份
    能取到这个语言的就是它——资源包只译了中文时，英文自动落回内置方案。
    两边都取不到时抛 ``CharacterError``（有包源时报包源的错误，更接近病因）。
    """
    from deskling.core import paths

    pack_error = None
    source = _LINES_SOURCES.get(character_id)
    if source is not None:
        try:
            return _read_lines_file(source, lang)
        except CharacterError as e:
            pack_error = e
    path = paths.resource("lines") / f"{character_id}.json"
    try:
        return _read_lines_file(path, lang)
    except CharacterError:
        if pack_error is not None:
            raise pack_error from None
        raise


def localized_lines(character: Character, lang: str) -> Lines:
    """按语言取角色的台词：方案里有这份语言就用它，没有就退回角色自带的。"""
    try:
        return load_lines(character.id, lang)
    except CharacterError:
        return character.lines


def register(character: Character, *, replace: bool = False) -> Character:
    """登记一个角色。id 重复会报错，除非 replace=True（皮肤包覆盖内置角色）。"""
    problems = character.check()
    if problems:
        raise CharacterError("角色 {!r} 不合法: {}".format(character.id, "; ".join(problems)))
    if character.id in _REGISTRY and not replace:
        raise CharacterError(f"角色 id {character.id!r} 已被占用，换一个，或用 replace=True 覆盖")
    _REGISTRY[character.id] = character
    return character


def unregister(character_id: str) -> Optional[Character]:
    """把角色从注册表摘除（资源包禁用时用）。返回被摘掉的角色，没有返回 None。"""
    return _REGISTRY.pop(character_id, None)


def get(character_id: Optional[str]) -> Character:
    """按 id 取角色；不认识的 id 退回默认角色（duck）。"""
    return _REGISTRY.get(character_id) or _REGISTRY[DEFAULT_CHARACTER_ID]


def find(character_id: str) -> Optional[Character]:
    """按 id 取角色，没有就返回 None。"""
    return _REGISTRY.get(character_id)


def registered() -> Tuple[Character, ...]:
    """全部已登记角色，按登记顺序。"""
    return tuple(_REGISTRY.values())


def ids() -> Tuple[str, ...]:
    return tuple(_REGISTRY)


def default() -> Character:
    return _REGISTRY[DEFAULT_CHARACTER_ID]
