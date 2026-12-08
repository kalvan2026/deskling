"""资源包：主目录 ``packs/`` 下的纯声明式角色包。

一个包 = 一个目录，里面只有 JSON 和 wav，没有任何代码——这是隐私红线
上的决定：包不会联网、不会执行任何东西，加载器只做 ``json.load`` 和
文件查找。包能做四件事：

1. 给已有角色加配色形态（``variants/<角色id>.json``）
2. 覆盖已有角色的台词（``lines/<角色id>.json``）
3. 换叫声（``sounds/<角色id>.wav`` 或 ``voices/<角色id>.json``）
4. 用通用造型模板声明一只全新角色（``characters/<角色id>.json``）

只有 ``config.json`` 里 ``packs.enabled`` 列出的包会被加载（设置窗口里
逐个开关）。加载是幂等的全量刷新：先卸掉之前所有包贡献的东西，再按包
id 字典序重新装。任何一步出问题都只记进问题清单，绝不抛出——坏包不能
让程序起不来。格式说明见 docs/EXTENSION.md。
"""

from __future__ import annotations

import dataclasses
import hashlib
import importlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from deskling.audio import synth
from deskling.characters import base as characters_base
from deskling.characters.base import Character, Lines, Variant
from deskling.render import template as render_template

log = logging.getLogger(__name__)

PACKS_DIR = "packs"
SUPPORTED_SCHEMA = 1  # 只认 1；更大的版本号整包跳过（为以后的官方包市场预留）
PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
VARIANT_ID_RE = re.compile(r"^[a-z0-9]{1,16}$")

# 声明式形态只支持登记在表里的角色：绘制函数按「模块里的查表」取配色，
# 所以包的 palette 要种进同一张表，原 draw 才认识新形态 id。
# 缺表的角色明确报「不支持」，绝不猜。
_VARIANT_TABLES = {
    "cat": ("deskling.characters.cat", "CAT_PALS", "_DECOR"),
    "duck": ("deskling.characters.duck", "DUCK_PALS", "_DECOR"),
    "penguin": ("deskling.characters.penguin", "PENGUIN_PALS", "_DECOR"),
}


@dataclass(frozen=True)
class PackInfo:
    """扫到一个包：manifest 的内容 + manifest 级的问题（非空则整包不可用）。"""

    id: str
    path: Path
    name: str = ""
    names: Mapping[str, str] = field(default_factory=dict)
    description: str = ""
    emoji: str = "🧩"
    issues: Tuple[str, ...] = ()

    def display(self, lang: str = "") -> str:
        return self.names.get(lang) or self.name or self.id


def packs_dir(home: Path) -> Path:
    return Path(home) / PACKS_DIR


# ---------------------------------------------------------------- 扫描
def scan(home: Path) -> List[PackInfo]:
    """列出主目录 packs/ 下的包。只读 manifest，绝不注册、不改任何状态。"""
    root = packs_dir(home)
    infos: List[PackInfo] = []
    try:
        entries = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        return infos
    for path in entries:
        infos.append(_scan_one(path))
    return infos


def _scan_one(path: Path) -> PackInfo:
    issues: List[str] = []
    raw: Mapping = {}
    manifest = path / "pack.json"
    try:
        with open(str(manifest), encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, Mapping):
            raw = loaded
        else:
            issues.append("pack.json 顶层应该是对象")
    except (OSError, ValueError) as e:
        issues.append(f"pack.json 读不到或不是合法 JSON ({e})")

    schema = raw.get("schema_version", SUPPORTED_SCHEMA)
    try:
        schema_num = int(schema)
    except (TypeError, ValueError):
        schema_num = -1
    if schema_num != SUPPORTED_SCHEMA:
        if schema_num > SUPPORTED_SCHEMA:
            issues.append(f"schema_version {schema_num} 比这个版本能认的新，请升级 Deskling")
        else:
            issues.append(f"schema_version {schema!r} 不认识")

    pack_id = str(raw.get("id") or "").strip()
    if not PACK_ID_RE.match(pack_id):
        issues.append(f"包 id {pack_id!r} 不合法（小写字母开头，只用小写字母、数字、下划线）")
    elif pack_id != path.name:
        issues.append(f"包 id {pack_id!r} 和目录名 {path.name!r} 不一致")
        pack_id = path.name
    name = str(raw.get("name") or "").strip()
    if not name:
        issues.append("pack.json 缺少 name")

    names = raw.get("names") if isinstance(raw.get("names"), Mapping) else {}
    description = str(raw.get("description") or "").strip()
    emoji = str(raw.get("emoji") or "🧩").strip() or "🧩"
    if issues and not pack_id:
        pack_id = path.name
    return PackInfo(
        id=pack_id,
        path=path,
        name=name,
        names={str(k): str(v) for k, v in names.items()},
        description=description,
        emoji=emoji,
        issues=tuple(issues),
    )


# ---------------------------------------------------------------- 簿记
@dataclass
class _Applied:
    """一个包装上之后动过的所有全局状态，restore 按逆序回滚。"""

    pack_id: str
    seeded: List[Tuple[dict, str]] = field(default_factory=list)  # (查表, 键) 种进去的形态配色
    characters: Tuple[str, ...] = ()  # 注册的模板角色 id
    replaced: Dict[str, Character] = field(default_factory=dict)  # 被整体替换的内置角色原对象
    lines: Tuple[str, ...] = ()  # 登记过台词源的角色 id
    voices: Tuple[str, ...] = ()  # 登记过合成配方的角色 id
    head_rects: Dict[str, Tuple[int, int, int, int]] = field(default_factory=dict)
    sound_dir: Optional[Path] = None


_APPLIED: List[_Applied] = []  # 按装载顺序；restore 时逆序回滚
_HEAD_RECTS: Dict[str, Tuple[int, int, int, int]] = {}  # 模板角色的托盘裁剪框
_SOUND_DIRS: Tuple[Path, ...] = ()


def restore_all() -> None:
    """卸掉所有包贡献的一切。没有包时是无害的空操作。"""
    global _SOUND_DIRS
    for applied in reversed(_APPLIED):
        for cid in applied.lines:
            characters_base.unregister_lines_source(cid)
        for vid in applied.voices:
            synth.unregister(vid)
        for table, key in applied.seeded:
            table.pop(key, None)
        for cid, old in applied.replaced.items():
            try:
                characters_base.register(old, replace=True)
            except characters_base.CharacterError:
                log.warning("资源包 %s 卸载时还原角色 %s 失败", applied.pack_id, cid)
        for cid in applied.characters:
            characters_base.unregister(cid)
        for cid in applied.head_rects:
            _HEAD_RECTS.pop(cid, None)
    _APPLIED.clear()
    _LOADED.clear()
    _SOUND_DIRS = ()


def sound_dirs() -> Tuple[Path, ...]:
    """已启用包的 sounds/ 目录，按包装载顺序。给 SoundPlayer 的查找序列用。"""
    return _SOUND_DIRS


def head_rect_for(character_id: str) -> Optional[Tuple[int, int, int, int]]:
    """模板角色的托盘头像裁剪框；不是模板角色返回 None。"""
    return _HEAD_RECTS.get(character_id)


def loaded() -> Tuple[PackInfo, ...]:
    """当前生效的包（--check 和测试用）。"""
    return tuple(_LOADED)


_LOADED: List[PackInfo] = []


# ---------------------------------------------------------------- 装载
def apply(home: Path, enabled: Iterable[str]) -> Tuple[str, ...]:
    """按 enabled 清单装载资源包。幂等：先全部卸掉，再按包 id 字典序重装。

    返回问题清单（同时记日志）。绝不抛异常——坏一个包不能影响其他包，
    更不能影响桌宠本身。
    """
    restore_all()
    issues: List[str] = []
    wanted = {str(pid).strip() for pid in enabled if str(pid).strip()}
    if not wanted:
        return ()
    infos = {info.id: info for info in scan(home) if not info.issues}
    for pack_id in sorted(wanted):
        info = infos.get(pack_id)
        if info is None:
            issues.append(f"资源包 {pack_id} 不存在或 pack.json 有问题，已跳过")
            continue
        issues.extend(_apply_pack(info))
    if issues:
        for line in issues:
            log.warning("资源包: %s", line)
    return tuple(issues)


def _apply_pack(info: PackInfo) -> List[str]:
    issues: List[str] = []
    applied = _Applied(pack_id=info.id)
    for path in sorted((info.path / "characters").glob("*.json")):
        issues.extend(_load_character(info, path, applied))
    for path in sorted((info.path / "variants").glob("*.json")):
        issues.extend(_apply_variants(info, path, applied))
    for path in sorted((info.path / "lines").glob("*.json")):
        issues.extend(_register_lines(info, path, applied))
    for path in sorted((info.path / "voices").glob("*.json")):
        issues.extend(_register_voice(info, path, applied))
    if (info.path / "sounds").is_dir():
        applied.sound_dir = info.path / "sounds"
    _APPLIED.append(applied)
    _LOADED.append(info)
    _rebuild_sound_dirs()
    return issues


def _rebuild_sound_dirs() -> None:
    global _SOUND_DIRS
    _SOUND_DIRS = tuple(a.sound_dir for a in _APPLIED if a.sound_dir is not None)


def _load_json(path: Path, issues: List[str]) -> Optional[Mapping]:
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        issues.append(f"{path.name} 读不到或不是合法 JSON ({e})")
        return None
    if not isinstance(data, Mapping):
        issues.append(f"{path.name} 顶层应该是对象")
        return None
    return data


# ---- 模板角色 --------------------------------------------------------
def _load_character(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    issues: List[str] = []
    data = _load_json(path, issues)
    if data is None:
        return issues
    cid = path.stem
    if not PACK_ID_RE.match(cid):
        issues.append(f"角色文件名 {cid!r} 不合法，跳过")
        return issues
    raw_lines = data.get("lines") if isinstance(data.get("lines"), Mapping) else {}
    inline_lines = _inline_lines(raw_lines, "zh", issues, path)
    if inline_lines is None:
        return issues

    t, notes = render_template.normalize_template(data.get("template") or {})
    issues.extend(f"{info.id}: {n}" for n in notes)

    variants: List[Variant] = []
    raw_variants = data.get("variants")
    if not isinstance(raw_variants, list) or not raw_variants:
        raw_variants = [{"id": "m", "name": str(data.get("name") or cid)}]
    seen = set()
    for spec in raw_variants:
        if not isinstance(spec, Mapping):
            issues.append(f"{info.id}: variants 里有不是对象的项，已跳过")
            continue
        vid = str(spec.get("id") or "").strip()
        name = str(spec.get("name") or "").strip()
        if not VARIANT_ID_RE.match(vid):
            issues.append(f"{info.id}: 形态 id {vid!r} 不合法（小写字母或数字），已跳过")
            continue
        if vid in seen:
            issues.append(f"{info.id}: 形态 id {vid!r} 重复，已跳过")
            continue
        if not name:
            issues.append(f"{info.id}: 形态 {vid!r} 缺少名字，已跳过")
            continue
        seen.add(vid)
        pal = dict(t.palette)
        colors = spec.get("palette") if isinstance(spec.get("palette"), Mapping) else {}
        bad = [str(k) for k in colors if str(k) not in pal]
        if bad:
            issues.append(f"{info.id}: 形态 {vid} 的 palette 不认识的键已忽略: {', '.join(bad)}")
        for key in render_template.PALETTE_KEYS:
            if key in colors:
                pal[key] = _color(colors[key])
        decor = tuple(
            d for d in _as_str_list(spec.get("decor")) if d in render_template.DECOR_NAMES
        )
        unknown_decor = [
            d for d in _as_str_list(spec.get("decor")) if d not in render_template.DECOR_NAMES
        ]
        if unknown_decor:
            issues.append(
                f"{info.id}: 形态 {vid} 的装饰不认识已忽略: {', '.join(unknown_decor)}"
                f"（可选: {'/'.join(render_template.DECOR_NAMES)}）"
            )
        t.pals[vid] = pal
        t.decors[vid] = decor
        names = spec.get("names") if isinstance(spec.get("names"), Mapping) else {}
        variants.append(
            Variant(
                id=vid, name=name, palette=pal, names={str(k): str(v) for k, v in names.items()}
            )
        )

    names = data.get("names") if isinstance(data.get("names"), Mapping) else {}
    character = Character(
        id=cid,
        name=str(data.get("name") or "").strip(),
        names={str(k): str(v) for k, v in names.items()},
        emoji=str(data.get("emoji") or "🧩").strip() or "🧩",
        variants=tuple(variants),
        draw=render_template.make_draw(t),
        lines=inline_lines,
        catchphrase=str(data.get("catchphrase") or "…").strip() or "…",
        persona=str(data.get("persona") or "").strip(),
        hat_anchor=render_template.hat_anchor(t),
    )
    try:
        characters_base.register(character)  # id 撞现有角色会在这里失败
    except characters_base.CharacterError as e:
        issues.append(f"{info.id}: 角色没装上: {e}")
        return issues
    applied.characters = applied.characters + (cid,)
    _HEAD_RECTS[cid] = render_template.head_rect(t)
    # 整份角色文件同时是台词方案：注册成台词源，en 段（如果有）就免费生效
    characters_base.register_lines_source(cid, path)
    applied.lines = applied.lines + (cid,)
    return issues


def _inline_lines(raw: Mapping, lang: str, issues: List[str], path: Path) -> Optional[Lines]:
    """模板角色文件里 lines 段的 zh 部分（就是角色自带的中文台词）。"""
    pools = raw.get(lang)
    if not isinstance(pools, Mapping):
        issues.append(f"{path.name} 缺少 lines.{lang} 段（角色自带的中文台词）")
        return None

    def pool(event: str) -> Tuple[str, ...]:
        items = pools.get(event, ())
        if not isinstance(items, (list, tuple)):
            return ()
        return tuple(str(s).strip() for s in items if str(s).strip())

    def group(section: str) -> Dict[str, Tuple[str, ...]]:
        """{标签: (台词, ...)} 的一节：心情、性格、投喂台词都是这个写法。"""
        out: Dict[str, Tuple[str, ...]] = {}
        raw_group = pools.get(section)
        if isinstance(raw_group, Mapping):
            for name, items in raw_group.items():
                if isinstance(items, (list, tuple)):
                    values = tuple(str(s).strip() for s in items if str(s).strip())
                    if values:
                        out[str(name)] = values
        return out

    # 分时段和心情台词也认（和内置角色的方案同一个写法）
    timed: Dict[str, Tuple[str, ...]] = {}
    raw_timed = pools.get("timed")
    if isinstance(raw_timed, Mapping):
        for tag, items in raw_timed.items():
            if isinstance(items, (list, tuple)) and str(tag) in characters_base.TIME_TAGS:
                values = tuple(str(s).strip() for s in items if str(s).strip())
                if values:
                    timed[str(tag)] = values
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


def _color(value) -> Tuple[int, int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return (255, 255, 255)
    try:
        return tuple(min(255, max(0, int(round(float(v))))) for v in value)  # type: ignore[return-value]
    except (TypeError, ValueError):
        return (255, 255, 255)


def _as_str_list(value) -> List[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(v).strip() for v in value if str(v).strip()]


# ---- 给已有角色加形态 ------------------------------------------------
def _apply_variants(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    issues: List[str] = []
    target_id = path.stem
    data = _load_json(path, issues)
    if data is None:
        return issues
    entry = _VARIANT_TABLES.get(target_id)
    character = characters_base.find(target_id)
    if entry is None or character is None:
        issues.append(
            f"{info.id}: 角色 {target_id} 不存在或不支持声明式形态，已跳过"
            f"（目前支持: {'、'.join(_VARIANT_TABLES)}）"
        )
        return issues
    module = importlib.import_module(entry[0])
    try:
        table = getattr(module, entry[1])
        decors = getattr(module, entry[2])
    except AttributeError:
        issues.append(f"{info.id}: 角色 {target_id} 不支持声明式形态，已跳过")
        return issues

    raw_variants = data.get("variants")
    if not isinstance(raw_variants, list) or not raw_variants:
        issues.append(f"{info.id}: {path.name} 缺少 variants 列表")
        return issues

    current = character
    for spec in raw_variants:
        if not isinstance(spec, Mapping):
            issues.append(f"{info.id}: {path.name} 里有不是对象的项，已跳过")
            continue
        vid = str(spec.get("id") or "").strip()
        name = str(spec.get("name") or "").strip()
        if not VARIANT_ID_RE.match(vid):
            issues.append(f"{info.id}: 形态 id {vid!r} 不合法（小写字母或数字），已跳过")
            continue
        if current.has_variant(vid):
            issues.append(f"{info.id}: {target_id} 的形态 {vid} 与现有形态撞名，已跳过")
            continue
        base_id = str(spec.get("base") or current.variant_ids[0])
        if base_id not in table:
            issues.append(f"{info.id}: 底形态 {base_id!r} 不存在，已跳过")
            continue
        if not name:
            issues.append(f"{info.id}: 形态 {vid!r} 缺少名字，已跳过")
            continue
        merged = dict(table[base_id])
        colors = spec.get("palette") if isinstance(spec.get("palette"), Mapping) else {}
        unknown = [str(k) for k in colors if str(k) not in merged]
        if unknown:
            issues.append(f"{info.id}: palette 不认识的键已忽略: {', '.join(unknown)}")
        for key, value in colors.items():
            if key in merged:
                merged[key] = _color(value)
        known_decor = {d for ds in decors.values() for d in ds}
        decor = tuple(d for d in _as_str_list(spec.get("decor")) if d in known_decor)
        unknown_decor = [d for d in _as_str_list(spec.get("decor")) if d not in known_decor]
        if unknown_decor:
            issues.append(
                f"{info.id}: 装饰不认识已忽略: {', '.join(unknown_decor)}"
                f"（这个角色有: {'/'.join(sorted(known_decor))}）"
            )
        # 先种表再注册：register 失败（名字空等）就把种子撤掉，不留半吊子状态
        table[vid] = merged
        decors[vid] = decor
        names = spec.get("names") if isinstance(spec.get("names"), Mapping) else {}
        new_variant = Variant(
            id=vid, name=name, palette=merged, names={str(k): str(v) for k, v in names.items()}
        )
        new_character = dataclasses.replace(current, variants=current.variants + (new_variant,))
        try:
            characters_base.register(new_character, replace=True)
        except characters_base.CharacterError as e:
            table.pop(vid, None)
            decors.pop(vid, None)
            issues.append(f"{info.id}: 形态没装上: {e}")
            continue
        applied.seeded.append((table, vid))
        applied.seeded.append((decors, vid))
        applied.replaced.setdefault(target_id, current)  # 记住替换前的原角色
        current = new_character
    return issues


# ---- 台词 ------------------------------------------------------------
def _register_lines(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    issues: List[str] = []
    cid = path.stem
    data = _load_json(path, issues)
    if data is None:
        return issues
    pools = data.get("zh")
    if not isinstance(pools, Mapping):
        issues.append(f"{info.id}: {path.name} 缺少 zh 段，已跳过")
        return issues
    characters_base.register_lines_source(cid, path)
    applied.lines = applied.lines + (cid,)
    return issues


# ---- 合成叫声 --------------------------------------------------------
def _register_voice(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    issues: List[str] = []
    cid = path.stem
    data = _load_json(path, issues)
    if data is None:
        return issues
    voice, syllables, note = _parse_voice(data, path.name)
    if note:
        issues.append(f"{info.id}: {note}")
    if voice is None:
        return issues
    synth.register_voice(cid, voice, syllables)
    digest = hashlib.sha1(path.read_bytes()).hexdigest()[:8]
    synth.set_voice_version(cid, digest)
    applied.voices = applied.voices + (cid,)
    return issues


def _parse_voice(data: Mapping, name: str):
    """voices JSON -> (Voice, syllables, 说明)。不合法时 Voice 为 None。"""
    raw_keys = data.get("keys")
    keys = []
    if isinstance(raw_keys, list):
        for item in raw_keys:
            if isinstance(item, Mapping):
                try:
                    keys.append(
                        synth.Key(
                            t=max(0.0, float(item.get("t", 0.0))),
                            f0=_num(item.get("f0"), 500.0, 40.0, 15000.0),
                            amp=min(1.0, max(0.0, _num(item.get("amp"), 0.8, 0.0, 1.0))),
                            f1=_num(item.get("f1"), 1500.0, 40.0, 15000.0),
                            f2=_num(item.get("f2"), 2500.0, 40.0, 15000.0),
                            f3=_num(item.get("f3"), 0.0, 0.0, 15000.0),
                        )
                    )
                    continue
                except (TypeError, ValueError):
                    pass
            elif isinstance(item, (list, tuple)) and len(item) >= 5:
                try:
                    keys.append(
                        synth.Key(
                            t=max(0.0, float(item[0])),
                            f0=_num(item[1], 500.0, 40.0, 15000.0),
                            amp=min(1.0, max(0.0, _num(item[2], 0.8, 0.0, 1.0))),
                            f1=_num(item[3], 1500.0, 40.0, 15000.0),
                            f2=_num(item[4], 2500.0, 40.0, 15000.0),
                            f3=_num(item[5], 0.0, 0.0, 15000.0) if len(item) > 5 else 0.0,
                        )
                    )
                    continue
                except (TypeError, ValueError):
                    pass
    if not keys:
        return None, ((0.0, 1.0),), f"{name} 的 keys 里没有一个合法关键帧，已跳过"
    keys.sort(key=lambda k: k.t)
    voice = synth.Voice(
        keys=tuple(keys),
        tilt=_num(data.get("tilt"), 1.0, 0.1, 4.0),
        breath=_num(data.get("breath"), 0.04, 0.0, 0.5),
        jitter=_num(data.get("jitter"), 0.008, 0.0, 0.06),
        q=_num(data.get("q"), 8.0, 1.0, 20.0),
        gains=_gains(data.get("gains")),
    )
    syllables = _syllables(data.get("syllables"))
    return voice, syllables, ""


def _num(value, default: float, lo: float, hi: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:
        return default
    return min(hi, max(lo, v))


def _gains(value) -> Tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return (1.0, 0.7, 0.3)
    return tuple(min(1.0, max(0.0, _num(v, 1.0, 0.0, 1.0))) for v in value)  # type: ignore[return-value]


def _syllables(value) -> Tuple[Tuple[float, float], ...]:
    if not isinstance(value, (list, tuple)) or not value:
        return ((0.0, 1.0),)
    out = []
    for item in value:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            try:
                start = max(0.0, float(item[0]))
                gain = min(1.0, max(0.0, float(item[1])))
                out.append((start, gain))
            except (TypeError, ValueError):
                continue
    return tuple(out) or ((0.0, 1.0),)
