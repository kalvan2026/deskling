"""角色定义与注册表：新增一只桌宠，只需写一个文件并注册。

最小示例见 docs/EXTENSION.md。内置角色在 cat.py / duck.py / penguin.py，它们的台词
不在代码里，在 ``resources/lines/<角色id>.json`` 的语言方案里。
"""

from __future__ import annotations

import dataclasses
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
    # 这是谁的小时候（原型角色的 id）。空串是平常的角色。幼年版只在儿童节当天
    # 替补上场（behavior/sim.py 的 settle_kid），不进右键菜单，不能长期当角色。
    kid_of: str = ""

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


def _read_pools(path, lang: str) -> Mapping:
    """读一份台词方案文件，取其中一个语言的段（原始的字典：栏名 → 台词）。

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
    return pools


# 一个语言的台词段里的栏：前几栏是一串台词（greeting 是一句），后四节是 {键: 一串台词}
_EVENTS = (
    "idle",
    "land",
    "sleep",
    "wake",
    "owner_back",
    "greeting",
    "come",
    "morph",
    "morph_variant",
    "bye",
)
GROUPS = ("timed", "mood", "personality", "feed")
# 一份台词方案在每个语言下都得有的栏：和 ``Character.check`` 查的是同一批。落地、入睡、
# 睡醒的时候是从这些栏里抽一句的，栏是空的就抽不出来
REQUIRED_POOLS = ("idle", "land", "sleep", "wake", "owner_back")


def _missing(lines: Lines) -> Optional[str]:
    """必须的几栏里哪一栏是空的；都写了返回 None。"""
    for event in REQUIRED_POOLS:
        if not getattr(lines, event):
            return event
    return None if lines.greeting.strip() else "greeting"


def _lines_from_pools(pools: Mapping, fallback: Optional[Lines] = None) -> Lines:
    """一个语言的台词段 → ``Lines``。哪一栏不是列表就当没写。

    ``fallback`` 是底下那一份台词（叠加之前的，或者角色自带的）：没写、写坏了、写成了
    空列表的栏，照旧用它那一栏。想让哪一栏照旧就别写它——写个空列表抹不掉它。
    """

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

    lines = Lines(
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
    if fallback is not None:
        kept = {name: getattr(fallback, name) for name in _EVENTS if not getattr(lines, name)}
        if kept:
            lines = dataclasses.replace(lines, **kept)
    return lines


def missing_pools(segment: Mapping) -> Optional[str]:
    """一个语言的台词段（JSON 里那一段原始的字典）缺了必须的哪一栏：没写、写坏了、
    写成了空列表都算。写全了返回 None。资源包装台词文件的时候用它把关。"""
    return _missing(_lines_from_pools(segment))


def emptied_pools(segment: Mapping) -> Tuple[str, ...]:
    """台词段里哪几栏被写成了空列表（按栏的声明顺序）。"""
    return tuple(name for name in _EVENTS if segment.get(name) == [])


def unknown_pools(segment: Mapping) -> Tuple[str, ...]:
    """台词段里哪些键不是台词栏：拼错的栏目名、写错了位置的时段（``timed`` 里的小栏目）。
    下划线开头的是写给人看的备注，不算。这些键会被悄悄忽略，不说道一声没人知道。"""
    known = set(_EVENTS) | set(GROUPS) | set(TIME_TAGS)
    unknown = [
        str(key) for key in segment if str(key) not in known and not str(key).startswith("_")
    ]
    timed = segment.get("timed")
    if isinstance(timed, Mapping):
        unknown.extend(
            f"timed.{key}"
            for key in timed
            if str(key) not in TIME_TAGS and not str(key).startswith("_")
        )
    return tuple(unknown)


def _pools_of(lines: Lines) -> Mapping:
    """``Lines`` 换回一个语言的台词段（给自带的台词往上叠加用）。"""
    pools: Dict[str, object] = {}
    for name in _EVENTS:
        value = getattr(lines, name)
        if value:
            pools[name] = value
    for name in GROUPS:
        value = getattr(lines, name)
        if value:
            pools[name] = dict(value)
    return pools


# 资源包登记的台词方案文件（角色 id → 文件路径）。取词时先看这里，
# 缺哪个语言再落到内置方案；没有资源包时它是空的，行为与从前完全一致。
_LINES_SOURCES: Dict[str, Path] = {}


def register_lines_source(character_id: str, path) -> None:
    """登记一个角色的台词方案文件（资源包用）。"""
    _LINES_SOURCES[character_id] = Path(path)


def unregister_lines_source(character_id: str) -> None:
    _LINES_SOURCES.pop(character_id, None)


# 台词叠加（资源包用）：一层一层往后叠，每层是 (给所有角色的那一份, {角色 id: 文件})。
# 取词时先读底下的方案（上一段那两处），再按层的先后把写了的栏换掉。没有包时是空的。
_LINES_OVERLAYS: List[Tuple[Optional[Path], Dict[str, Path]]] = []

LINES_OVERLAY_DEFAULT = "_default"  # 台词叠加包里给所有角色的那一份：lines/_default.json


def register_lines_overlay(default_path, sources) -> None:
    """登记一层台词叠加：``sources`` 是 ``{角色 id: 方案文件}``。``default_path`` 先给
    所有角色垫一层，有专属文件的再盖上去（没有就 None）。后登记的盖前面的。"""
    _LINES_OVERLAYS.append(
        (
            Path(default_path) if default_path is not None else None,
            {str(cid): Path(path) for cid, path in dict(sources or {}).items()},
        )
    )


def unregister_lines_overlay() -> None:
    """卸掉最后登记的那一层台词叠加。"""
    if _LINES_OVERLAYS:
        _LINES_OVERLAYS.pop()


def _overlay(base: Mapping, top: Mapping) -> Mapping:
    """``top`` 写了哪一栏就换掉哪一栏，没写的照旧。整栏换，不是往里添几句。
    分组的四节（timed、mood……）按里面的键算栏：写了一个键只换那一个，别的键照旧。
    写成空的一栏等于没写（见 ``_lines_from_pools``）。"""
    out = dict(base)
    for key, value in top.items():
        if key in GROUPS and isinstance(value, Mapping):
            merged = dict(out[key]) if isinstance(out.get(key), Mapping) else {}
            merged.update({name: items for name, items in value.items() if items})
            out[key] = merged
        else:
            out[key] = value
    return out


def _base_pools(character_id: str, lang: str) -> Tuple[Optional[Mapping], Optional[CharacterError]]:
    """底下的方案：``(这个语言的台词段, None)``；两处都取不到是 ``(None, 错误)``。"""
    from deskling.core import paths

    pack_error = None
    source = _LINES_SOURCES.get(character_id)
    if source is not None:
        try:
            pools = _read_pools(source, lang)
            # 少了必须的栏：这份在这个语言下用不了，落到内置的那份。装包的时候加载器
            # 已经说过一声，这里是不让它带病上屏的最后一道
            if _missing(_lines_from_pools(pools)) is None:
                return pools, None
            pack_error = CharacterError(f"台词方案缺了必须的栏: {source}")
        except CharacterError as e:
            pack_error = e
    path = paths.resource("lines") / f"{character_id}.json"
    try:
        return _read_pools(path, lang), None
    except CharacterError as e:
        # 有包源时报包源的错误，更接近病因
        return None, pack_error or e


def _with_overlays(character_id: str, lang: str, pools: Optional[Mapping]) -> Optional[Mapping]:
    """把登记的台词叠加一层层换上去。读不到、或者没这个语言的叠加跳过（那一层只译了
    中文时，英文照旧）。底下的方案没有、一层叠加也没用上就是 None。"""
    for default_path, sources in _LINES_OVERLAYS:
        for overlay in (default_path, sources.get(character_id)):
            if overlay is None:
                continue
            try:
                top = _read_pools(overlay, lang)
            except CharacterError:
                continue
            pools = _overlay(pools, top) if pools is not None else dict(top)
    return pools


def load_lines(character_id: str, lang: str = "zh") -> Lines:
    """读一个角色一个语言的台词方案。

    底下的方案依次看资源包登记的方案文件和内置的 ``lines/<角色id>.json``，第一份
    能取到这个语言、必须的栏都齐的就是它——资源包只译了中文时，英文自动落回内置方案。
    再往上把登记的台词叠加按先后换上去（见 ``register_lines_overlay``），叠加里没写的栏
    照旧。两边都取不到时抛 ``CharacterError``。
    """
    pools, error = _base_pools(character_id, lang)
    below = _lines_from_pools(pools) if pools is not None else None
    pools = _with_overlays(character_id, lang, pools)
    if pools is None:
        assert error is not None  # 一层叠加都没用上，错误就一定在
        raise error
    lines = _lines_from_pools(pools, fallback=below)
    if below is None and _missing(lines) is not None:
        assert error is not None
        raise error  # 只有叠加、底下没有方案：叠出来的缺栏，交给调用方去回退
    return lines


def localized_lines(character: Character, lang: str) -> Lines:
    """按语言取角色的台词：方案里有这份语言就用它，没有就退回角色自带的。
    登记过台词叠加的话，退回去的那份也要把叠加换上去。"""
    try:
        return load_lines(character.id, lang)
    except CharacterError:
        if not _LINES_OVERLAYS:
            return character.lines
        # 没有方案文件（代码里写的角色，台词是自带的）：叠加照样换在自带的这份上
        pools = _with_overlays(character.id, lang, _pools_of(character.lines))
        return character.lines if pools is None else _lines_from_pools(pools, character.lines)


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
