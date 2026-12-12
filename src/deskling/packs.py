"""资源包：随程序发布的内置包，和主目录 ``packs/`` 下的纯声明式角色包。

一个包 = 一个目录，里面只有 JSON 和 wav，没有任何代码——这是隐私红线
上的决定：包不会联网、不会执行任何东西，加载器只做 ``json.load`` 和
文件查找。包能做这几件事：

1. 给已有角色加配色形态（``variants/<角色id>.json``）
2. 覆盖已有角色的台词（``lines/<角色id>.json``；manifest 里写 ``"lines_overlay": true``
   就是只换写了的那几栏，别的照旧）
3. 换叫声（``sounds/<角色id>.wav`` 或 ``voices/<角色id>.json``）
4. 用通用造型模板声明一只全新角色（``characters/<角色id>.json``）
5. 声明一件配饰（``accessories/<id>.json``：图元拼出来的，进了衣柜就能挑）

只有 ``config.json`` 里 ``packs.enabled`` 列出的包会被加载（设置窗口里
逐个开关）。随程序发布的内置包不用开关：它们放在程序资源目录的 ``packs/``
下，和主目录里的包是同一种写法，每次装载都先装上，也不算进「已启用的包」
里（``loaded()`` 只列用户自己的）。用户包和内置包撞了 id 的跳过，内置的不让盖。
加载是幂等的全量刷新：先卸掉之前所有包贡献的东西，再按包
id 字典序重新装。任何一步出问题都只记进问题清单，绝不抛出——坏包不能
让程序起不来。格式说明见 docs/EXTENSION.md，做法见 docs/MAKE_CHARACTER.md。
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
from deskling.characters import accessories as accessories_registry
from deskling.characters import base as characters_base
from deskling.characters.base import Character, Lines, Variant
from deskling.core import paths
from deskling.render import template as render_template

log = logging.getLogger(__name__)

PACKS_DIR = "packs"
# 资源包 schema 1 已冻结：往后只加可选字段，不改不删，schema 1 的包在后续版本永远能装。
# 破坏性变更只能升到 2，并保留 1 的读取（按包各判各的，见 _load 里的版本检查）。
# 只加字段不动这个常量；真要升版本那天把它改成 2，同时放宽检查、两个版本都收。
SUPPORTED_SCHEMA = 1
PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
VARIANT_ID_RE = re.compile(r"^[a-z0-9]{1,16}$")
# 戴在脖子那一带的配饰：模板角色的戴法（围巾的带子围在哪儿、领结的结落在哪儿）由加载器
# 算出来登记上去，见 _dress_neck
SCARF_ID = "red_scarf"
BOW_ID = "bow_tie"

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
    lines_overlay: bool = False  # manifest 里写了 "lines_overlay": true
    issues: Tuple[str, ...] = ()  # pack.json 本身的毛病；有毛病的包不会被装载
    declared_id: str = ""  # pack.json 里写的 id（和文件夹名字不一致时两者不一样）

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
        loaded = _read_json(manifest)
        if isinstance(loaded, Mapping):
            raw = loaded
        else:
            issues.append("pack.json 顶层应该是对象")
    except (OSError, ValueError) as e:
        # 它的内容读不出来，后面的检查（版本、id、名字）都无从谈起：只说这一句
        return PackInfo(id=path.name, path=path, issues=(_json_problem(e, "pack.json", manifest),))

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
    declared_id = pack_id
    if pack_id and pack_id != path.name:
        issues.append(f"包 id {pack_id!r} 和目录名 {path.name!r} 不一致")
        pack_id = path.name  # 列表里、开关上认的都是文件夹的名字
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
        lines_overlay=bool(raw.get("lines_overlay", False)),
        issues=tuple(issues),
        declared_id=declared_id,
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
    overlays: int = 0  # 登记了几层台词叠加（一个包最多一层）
    accessories: Tuple[str, ...] = ()  # 登记的配饰 id
    voices: Tuple[str, ...] = ()  # 登记过合成配方的角色 id
    head_rects: Dict[str, Tuple[int, int, int, int]] = field(default_factory=dict)
    sound_dir: Optional[Path] = None
    # 被整个换掉过的内置配饰原对象 (配饰 id, 原对象)：卸载时换回去
    redressed: Tuple[Tuple[str, accessories_registry.Accessory], ...] = ()


_APPLIED: List[_Applied] = []  # 按装载顺序；restore 时逆序回滚（内置包在最底下）
_BUILTIN: List[PackInfo] = []  # 当前装着的内置包，按包 id 排序
_HEAD_RECTS: Dict[str, Tuple[int, int, int, int]] = {}  # 模板角色的托盘裁剪框
_SOUND_DIRS: Tuple[Path, ...] = ()
# 上一次 apply() 里每个包各出了什么问题（包 id -> 问题清单）。没出问题的包不在里面。
# 设置窗口照着它把话写在包的那一行下面：只写进日志的话，写包的人没处看
_PACK_ISSUES: Dict[str, List[str]] = {}


def restore_all() -> None:
    """卸掉所有包贡献的一切，内置包也在内。没有包时是无害的空操作。"""
    global _SOUND_DIRS
    for applied in reversed(_APPLIED):
        for _aid, original in applied.redressed:
            try:
                accessories_registry.register(original, replace=True)
            except accessories_registry.AccessoryError:
                log.warning("资源包 %s 卸载时还原配饰 %s 失败", applied.pack_id, original.id)
        for cid in applied.lines:
            characters_base.unregister_lines_source(cid)
        for _ in range(applied.overlays):
            characters_base.unregister_lines_overlay()
        for aid in applied.accessories:
            accessories_registry.unregister(aid)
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
    _BUILTIN.clear()
    _PACK_ISSUES.clear()
    _SOUND_DIRS = ()


def sound_dirs() -> Tuple[Path, ...]:
    """已启用包的 sounds/ 目录，按包装载顺序。给 SoundPlayer 的查找序列用。"""
    return _SOUND_DIRS


def head_rect_for(character_id: str) -> Optional[Tuple[int, int, int, int]]:
    """模板角色的托盘头像裁剪框；不是模板角色返回 None。"""
    return _HEAD_RECTS.get(character_id)


def loaded() -> Tuple[PackInfo, ...]:
    """用户启用的包（``--check`` 和测试用）。随程序发布的内置包不算，见 ``builtin``。"""
    return tuple(_LOADED)


def builtin() -> Tuple[PackInfo, ...]:
    """随程序发布的内置包（当前装着的），按包 id 排序。"""
    return tuple(_BUILTIN)


def last_issues() -> Dict[str, Tuple[str, ...]]:
    """上一次 apply() 装包时每个包各出了什么问题（包 id -> 问题清单），没出问题的包不在里面。

    和 ``PackInfo.issues``（扫描时就看得出的问题，比如 pack.json 写坏了）合起来才是全部。
    """
    return {pid: tuple(lines) for pid, lines in _PACK_ISSUES.items()}


_LOADED: List[PackInfo] = []


# ---------------------------------------------------------------- 装载
def apply(home: Path, enabled: Iterable[str]) -> Tuple[str, ...]:
    """按 enabled 清单装载资源包。幂等：先全部卸掉，先重装内置包，再按包 id 字典序装用户包。

    返回问题清单（同时记日志；内置包出的问题也在里面）。绝不抛异常——坏一个包
    不能影响其他包，更不能影响桌宠本身。
    """
    restore_all()
    issues = _apply_builtin(home)
    wanted = {str(pid).strip() for pid in enabled if str(pid).strip()}
    if not wanted:
        _log_issues(issues)
        return tuple(issues)
    taken = {info.id for info in _BUILTIN}
    scanned = scan(home)
    infos = {info.id: info for info in scanned if not info.issues}
    for pack_id in sorted(wanted):
        if pack_id in taken:
            # 装了也只会撞车：用户包里那个角色和内置的那个一个 id。说清楚往哪儿改
            found = [
                f"资源包 {pack_id} 和随程序发布的内置包撞了 id，已跳过（改一下 pack.json 里的 id 和文件夹名）"
            ]
            _PACK_ISSUES[pack_id] = found
            issues.extend(found)
            continue
        info = infos.get(pack_id)
        if info is None:
            issues.append(f"资源包 {pack_id} {_why_missing(scanned, pack_id)}")
            continue
        found = _apply_pack(info, home)
        if found:
            _PACK_ISSUES[info.id] = found
        issues.extend(found)
    _log_issues(issues)
    return tuple(issues)


def _log_issues(issues: List[str]) -> None:
    for line in issues:
        log.warning("资源包: %s", line)


def _builtin_infos() -> List[PackInfo]:
    """程序资源目录 ``packs/`` 下的每个子目录扫一遍（只读 manifest，不改任何状态）。"""
    try:
        entries = sorted(p for p in paths.resource(PACKS_DIR).iterdir() if p.is_dir())
    except OSError:
        return []
    return [_scan_one(path) for path in entries]


def _apply_builtin(home: Optional[Path]) -> List[str]:
    """装上所有内置包（调用方已经卸过包了）。manifest 本身有毛病的记一笔跳过。"""
    issues: List[str] = []
    for info in _builtin_infos():
        if info.issues:
            issues.append("内置包 {} 没装：{}".format(info.id, "；".join(info.issues)))
            continue
        issues.extend(_apply_pack(info, home, shipped=True))
        _BUILTIN.append(info)
    return issues


def load_builtin(home: Optional[Path] = None) -> Tuple[str, ...]:
    """只装内置包（先卸掉所有已装的）。给不建窗口的入口用：对照图、命令行生成台词。"""
    restore_all()
    issues = _apply_builtin(home)
    _log_issues(issues)
    return tuple(issues)


def _why_missing(scanned: List[PackInfo], pack_id: str) -> str:
    """清单里开着、却没装上的一个包：为什么。找得到它的文件夹就把 pack.json 的毛病说出来
    （id 和文件夹名不一致、JSON 写坏了……），找不到才说「不存在」。"""
    for info in scanned:
        if pack_id in (info.id, info.declared_id) and info.issues:
            return "没装：" + "；".join(info.issues)
    return "不存在或 pack.json 有问题，已跳过"


def _apply_pack(info: PackInfo, home: Optional[Path], shipped: bool = False) -> List[str]:
    """把一个包装上，记进簿记。``shipped`` 的是内置包：不算进用户启用的清单里。"""
    issues: List[str] = []
    applied = _Applied(pack_id=info.id)
    for path in sorted((info.path / "characters").glob("*.json")):
        issues.extend(_load_character(info, path, applied))
    for path in sorted((info.path / "variants").glob("*.json")):
        issues.extend(_apply_variants(info, path, applied))
    if info.lines_overlay:
        issues.extend(_register_overlay(info, applied))
    else:
        for path in sorted((info.path / "lines").glob("*.json")):
            issues.extend(_register_lines(info, path, applied))
    for path in sorted((info.path / "accessories").glob("*.json")):
        issues.extend(_register_accessory(info, path, applied, home))
    for path in sorted((info.path / "voices").glob("*.json")):
        issues.extend(_register_voice(info, path, applied))
    if (info.path / "sounds").is_dir():
        applied.sound_dir = info.path / "sounds"
    _APPLIED.append(applied)
    if not shipped:
        _LOADED.append(info)
    _rebuild_sound_dirs()
    return issues


def _rebuild_sound_dirs() -> None:
    global _SOUND_DIRS
    _SOUND_DIRS = tuple(a.sound_dir for a in _APPLIED if a.sound_dir is not None)


def _load_json(
    path: Path, issues: List[str], pack: str = "", where: Optional[str] = None
) -> Optional[Mapping]:
    """读包里的一个 JSON 文件。读不出来记一笔（带上是哪个包的）返回 None。

    ``where`` 是写给人看的文件名：放在子目录里的连目录一起写（``accessories/x.json``），
    不给就是文件名。不带文件在磁盘上的完整路径——这句话会进「诊断信息」的报告。"""
    shown = where or path.name
    try:
        data = _read_json(path)
    except (OSError, ValueError) as e:
        note = _json_problem(e, shown, path)
        issues.append(f"{pack}: {note}" if pack else note)
        return None
    if not isinstance(data, Mapping):
        note = f"{shown} 顶层应该是对象"
        issues.append(f"{pack}: {note}" if pack else note)
        return None
    return data


def _read_json(path: Path) -> object:
    """读一份 JSON 文件，返回解析出来的东西。读不到、解析不了都抛给调用方。"""
    with open(str(path), encoding="utf-8") as f:
        return json.load(f)


# JSON 解析器报的错是一句英文。这里翻成「多半是什么毛病」，配上出错的行列，
# 写包的人一眼就知道去改哪儿
CURLY_QUOTES = "\u201c\u201d\u2018\u2019\u300c\u300d"
_JSON_HINTS: Tuple[Tuple[str, str], ...] = (
    ("Expecting ',' delimiter", "多半是两项之间少了一个逗号"),
    ("Expecting ':' delimiter", "多半是键和值之间少了冒号"),
    ("Extra data", "多半是最外面的括号闭合以后还留着内容"),
    ("Unterminated string", "多半是有一个引号没配对"),
)


def _json_hint(e: json.JSONDecodeError, text: str) -> str:
    """出错的那个位置上是什么，多半就是什么毛病。"""
    char = text[e.pos : e.pos + 1]
    if char in CURLY_QUOTES:
        return "多半是用成了中文引号"
    if char == "'":
        return "多半是引号用成了单个的"
    if e.msg.startswith("Illegal trailing comma"):
        # 3.13 起解析器自己认得尾逗号，报错点就落在逗号上（旧版本指到后面的括号、
        # 报的是「想要一个键名」）；那句报错里自带是数组还是对象
        if "array" in e.msg:
            return "多半是数组最后一项后面多了一个逗号"
        return "多半是最后一项后面多了一个逗号"
    if e.msg.startswith("Expecting property name"):
        if char == "}":
            return "多半是最后一项后面多了一个逗号"
        return "多半是键名没加英文双引号"
    if e.msg.startswith("Expecting value"):
        if char == "]":
            return "多半是数组最后一项后面多了一个逗号"
        return "多半是值没写，或者值的两边少了英文双引号"
    return next((hint for head, hint in _JSON_HINTS if e.msg.startswith(head)), e.msg)


def _json_problem(e: Exception, name: str, path: Path) -> str:
    """一份 JSON 读不出来的原因，说成写包的人看得懂的话。

    不带文件在磁盘上的完整路径：这句话会出现在「诊断信息」生成的报告里，报告是要拿给
    别人看的。
    """
    if isinstance(e, UnicodeDecodeError):
        return f"{name} 不是 UTF-8 编码（存文件的时候选 UTF-8）"
    if isinstance(e, json.JSONDecodeError):
        hint = _json_hint(e, e.doc)  # e.doc 是解析器读到的那份原文，行列号就是按它数的
        return f"{name} 不是合法的 JSON（第 {e.lineno} 行第 {e.colno} 列：{hint}）"
    if isinstance(e, FileNotFoundError):
        return f"{name} 读不到（文件不在了）"
    reason = getattr(e, "strerror", None) or str(e)
    return f"{name} 读不到（{reason}）"


# ---- 模板角色 --------------------------------------------------------
def _load_character(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    issues: List[str] = []
    data = _load_json(path, issues, info.id)
    if data is None:
        return issues
    cid = path.stem
    if not PACK_ID_RE.match(cid):
        issues.append(f"{info.id}: 角色文件名 {cid!r} 不合法，跳过")
        return issues
    raw_lines = data.get("lines") if isinstance(data.get("lines"), Mapping) else {}
    line_notes: List[str] = []
    inline_lines = _inline_lines(raw_lines, "zh", line_notes, path)
    issues.extend(f"{info.id}: {note}" for note in line_notes)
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
        if "collar" in decor and not render_template.collar_fits(t):
            issues.append(f"{info.id}: 形态 {vid} 的项圈挂不下（身子太矮），没有画")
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
        kid_of=str(data.get("kid_of") or "").strip(),
    )
    problems = character.check()
    if problems:
        # 哪一条不合适直接说哪一条：再套一层「角色 'x' 不合法」只是把它自己的名字再说一遍
        issues.append(f"{info.id}: {path.name} 的角色没装上: " + "；".join(problems))
        return issues
    try:
        characters_base.register(character)  # id 撞现有角色会在这里失败
    except characters_base.CharacterError:
        if characters_base.find(cid) is not None:
            issues.append(
                f"{info.id}: {path.name} 的角色没装上: 角色 id {cid!r} 已经有了，换一个文件名"
                "（文件名就是角色 id，内置的角色也算）"
            )
        else:
            issues.append(f"{info.id}: {path.name} 的角色没装上: 角色 {cid!r} 不合法")
        return issues
    applied.characters = applied.characters + (cid,)
    applied.head_rects[cid] = render_template.head_rect(t)
    _HEAD_RECTS[cid] = applied.head_rects[cid]
    _dress_neck(character, t, applied)
    # 整份角色文件同时是台词方案：注册成台词源，en 段（如果有）就免费生效
    characters_base.register_lines_source(cid, path)
    applied.lines = applied.lines + (cid,)
    return issues


def _dress_neck(character: Character, t: render_template.Template, applied: _Applied) -> None:
    """给模板角色登记戴在脖子那一带的两件配饰的戴法：红围巾的带子围在身子的哪儿
    （``template.scarf_spec``），小领结的结落在哪儿（``template.bow_spot``）。

    没登记的角色是渲染时按量出来的轮廓估的：有耳朵、尾巴的轮廓，估出来的那条带子
    会横在脸上；领结按登记表里默认的落点落在额头上，不在嘴底下。模板自己知道嘴底下
    还有多宽的地方，按它算。放不下的（身子矮、脸靠下）就不登记，照旧走估的那一套，
    带子可能压到眼睛下沿。登记表里那两件被整个换成多了一条的，原来的记进
    ``redressed``，卸包时换回去。
    """
    spec = render_template.scarf_spec(t)
    bow = render_template.bow_spot(t)
    fits: List[Tuple[str, Optional[accessories_registry.Fit]]] = [
        (SCARF_ID, accessories_registry.Fit(params=spec) if spec is not None else None),
        (
            BOW_ID,
            accessories_registry.Fit(anchor=bow[:2], scale=bow[2]) if bow is not None else None,
        ),
    ]
    for accessory_id, fit in fits:
        if fit is not None:
            _dress(character, accessory_id, fit, applied)


def _dress(
    character: Character, accessory_id: str, fit: accessories_registry.Fit, applied: _Applied
) -> None:
    """把 ``fit`` 登记成这个角色戴这一件的戴法：登记表里那一件整个换成多了一条的。
    已经登记过的（别的包登记的）不动。"""
    item = accessories_registry.find(accessory_id)
    if item is None or character.id in item.fits:
        return
    try:
        accessories_registry.register(
            dataclasses.replace(item, fits=dict(item.fits, **{character.id: fit})), replace=True
        )
    except accessories_registry.AccessoryError as e:
        log.warning(
            "资源包 %s: 角色 %s 的%s没登记上: %s", applied.pack_id, character.id, item.zh, e
        )
        return
    applied.redressed = applied.redressed + ((accessory_id, item),)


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
    data = _load_json(path, issues, info.id)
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
            issues.append(f"{info.id}: {path.name} 的形态没装上: {e}")
            continue
        applied.seeded.append((table, vid))
        applied.seeded.append((decors, vid))
        applied.replaced.setdefault(target_id, current)  # 记住替换前的原角色
        current = new_character
    return issues


# ---- 台词 ------------------------------------------------------------
# 台词文件里长得像语言代码的顶层键（zh、en、zh_TW……）。下划线开头的是写给人看的备注
_LANG_KEY = re.compile(r"^[a-z]{2,3}(?:[-_][a-z0-9]{2,8})*$", re.IGNORECASE)


def _register_lines(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    """整份替换一个角色的台词（``lines/<角色id>.json``，包里没写 ``lines_overlay``）。
    必须的几栏（见面话和落地、入睡、睡醒那几句）中文的得写全，少一栏这份文件就不装：
    它到了屏幕上才会发现没话可抽。别的语言少了几栏，那个语言用内置的。"""
    issues: List[str] = []
    cid = path.stem
    data = _load_json(path, issues, info.id)
    if data is None:
        return issues
    if not isinstance(data.get("zh"), Mapping):
        issues.append(f"{info.id}: {path.name} 缺少 zh 段，已跳过")
        return issues
    missing = characters_base.missing_pools(data["zh"])
    if missing:
        return issues + [
            f"{info.id}: {path.name} 缺了必须的台词栏 {missing}，已跳过"
            "（整份替换时见面话和 idle、land、sleep、wake、owner_back 都得写，各至少一句）"
        ]
    for lang, segment in data.items():
        if lang == "zh" or not _LANG_KEY.match(str(lang)):
            continue
        if not isinstance(segment, Mapping):
            issues.append(f"{info.id}: {path.name} 的 {lang} 段不是一个对象，{lang} 段不采用")
        elif characters_base.missing_pools(segment):
            issues.append(
                f"{info.id}: {path.name} 的 {lang} 段缺了必须的台词栏"
                f" {characters_base.missing_pools(segment)}，{lang} 段不采用，用内置的"
            )
    issues.extend(_column_notes(info.id, path.name, data["zh"]))
    characters_base.register_lines_source(cid, path)
    applied.lines = applied.lines + (cid,)
    return issues


def _column_notes(pack: str, name: str, segment: Mapping) -> List[str]:
    """台词文件的 zh 段里，写了却不会生效的东西：拼错的栏目名、写错的时段。"""
    unknown = characters_base.unknown_pools(segment)
    if not unknown:
        return []
    return [f"{pack}: {name} 没有 {'、'.join(unknown)} 这一栏，已忽略（栏目名照扩展规范的表写）"]


def _register_overlay(info: PackInfo, applied: _Applied) -> List[str]:
    """台词叠加包的 ``lines/``：每个文件只写想换的栏，文件名是角色 id。``_default.json``
    先给所有角色垫一层，各角色自己的文件再盖上去。读得进来（合法 JSON、有 zh 段）的
    才登记；坏掉的记一笔跳过。写成空列表的栏等于没写，也记一笔。取词时怎么叠见
    ``characters/base.py`` 的 ``load_lines``。"""
    issues: List[str] = []
    default_path: Optional[Path] = None
    sources: Dict[str, Path] = {}
    for path in sorted((info.path / "lines").glob("*.json")):
        data = _load_json(path, issues, info.id)
        if data is None:
            continue
        if not isinstance(data.get("zh"), Mapping):
            issues.append(f"{info.id}: {path.name} 缺少 zh 段，已跳过")
            continue
        emptied = characters_base.emptied_pools(data["zh"])
        if emptied:
            issues.append(
                f"{info.id}: {path.name} 把 {'、'.join(emptied)} 写成了空列表，当没写"
                "（想让哪一栏照旧，就别写它）"
            )
        issues.extend(_column_notes(info.id, path.name, data["zh"]))
        if path.stem == characters_base.LINES_OVERLAY_DEFAULT:
            default_path = path
        else:
            sources[path.stem] = path
    if default_path is None and not sources:
        issues.append(f"{info.id}: 写了 lines_overlay，可 lines/ 里没有一份能用的台词文件")
        return issues
    characters_base.register_lines_overlay(default_path, sources)
    applied.overlays += 1
    return issues


# ---- 配饰 ------------------------------------------------------------
def _register_accessory(
    info: PackInfo, path: Path, applied: _Applied, home: Optional[Path]
) -> List[str]:
    """资源包里声明的一件配饰（``accessories/<id>.json``）：读成和内置配饰同一个
    ``Accessory``，进了衣柜就能挑。图元怎么写、能写什么见 docs/EXTENSION.md。
    小毛病（一个图元写坏了）照装、记一笔；装不上的跳过；id 和已有配饰撞了不覆盖。
    ``home`` 是主目录（核对解锁条件里的节日要用）；不给就不核这一项。"""
    issues: List[str] = []
    data = _load_json(path, issues, info.id, where=f"accessories/{path.name}")
    if data is None:
        return issues
    accessory, problems = accessories_registry.accessory_from_dict(data)
    issues.extend(f"{info.id}: accessories/{path.name} {problem}" for problem in problems)
    if accessory is None:
        return issues
    note = _unlock_note(accessory, home) if home is not None else None
    if note is not None:
        issues.append(f"{info.id}: accessories/{path.name} {note}")
        accessory = dataclasses.replace(accessory, unlock=accessories_registry.Unlock())
    try:
        accessories_registry.register(accessory)
    except accessories_registry.AccessoryError as e:
        issues.append(f"{info.id}: accessories/{path.name} 配饰没装上: {e}")
        return issues
    applied.accessories = applied.accessories + (accessory.id,)
    return issues


def _unlock_note(accessory: accessories_registry.Accessory, home: Path) -> Optional[str]:
    """包里声明的解锁条件要是写成了一个到不了手的，这里返回一句说明（调用方当不设条件）。

    解锁条件指的是程序里的东西：羁绊等级、做成过的「第一次」、节日表里的节日。写错一个
    字，这件配饰就永远挑不了，可装载的时候什么现象都没有——所以对着真表核一遍。
    ``characters`` 那一层认得这些名字，够不着 ``behavior``（层级不许），核在这儿做。
    """
    from deskling.behavior import bond
    from deskling.behavior import festivals as festival_engine

    unlock = accessory.unlock
    top = len(bond.LEVELS)
    if unlock.level > top:
        return f"unlock.level {unlock.level} 到不了（羁绊最高 {top} 级），已当不设条件"
    if unlock.first and unlock.first not in bond.FIRSTS:
        return f"unlock.first {unlock.first!r} 不认识（只有 {'/'.join(bond.FIRSTS)}），已当不设条件"
    if unlock.festival:
        table = festival_engine.FestivalEngine()
        table.reload(Path(home))
        if unlock.festival not in {festival.id for festival in table._events}:
            return f"unlock.festival {unlock.festival!r} 不在节日表里，已当不设条件"
    return None


# ---- 合成叫声 --------------------------------------------------------
def _register_voice(info: PackInfo, path: Path, applied: _Applied) -> List[str]:
    issues: List[str] = []
    cid = path.stem
    data = _load_json(path, issues, info.id)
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
