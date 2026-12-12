"""存档：当前角色和形态、名字、静音、领养时间，以及它慢慢攒下的东西。文件是主目录下的 pet.json。

格式（schema 2）::

    {
      "schema_version": 2,
      "adopted_at": "2000-01-01T00:00:00",      第一次运行的时间，「领养纪念日」
      "updated_at": "2000-01-01T01:00:00",
      "pet":    {"character": "cat", "variant": "f",
                 "name": "皮皮"},               你给它起的名字，没有就不写这一项
      "sound":  {"muted": false},
      "bond":   {...},                          羁绊
      "mood":   {...},                          心情
      "stats":  {"days": {...}},                陪伴统计
      "story":  {"seen": [...], "flags": {...}, "items": [...],
                 "seen_at": {...}, "choices": {...}},   剧情进度、纪念物、你做过的选择
      "respond": {"seen_day": "...", "seen_lines": [...]},  今天说过的主动台词（去重用）
      "memory": {"items": [...]},               它记得的你说过的事（设置里能看、能删）
      "festivals": {...}                        年货、红包、拜过年的日子、猜过的灯谜
      "personality": {"day": "...", ...},       性格：结算到哪一天了、三根轴上的偏移
      "collection": {"items": {...}},          它叼回来的小东西
      "outfit":  {"head": "santa_hat"}         你给它挑的配饰 {位置: 配饰 id}
      "wardrobe": {"granted": ["backpack"]}   到过手、可此刻算不出来的配饰（相处记录清掉后还在）
      "album":  {"hidden": [...], "snapshot": {...}}   相册删掉的条目、里程碑的快照
      "achievements": {"got": {...}}          到了手的小徽章：id -> 到手那天
      "app":     "1.2.3"                      上次写这份存档时的版本（大版本升级前自动备份用）
    }

pet 里还有一项 ``"introduced": false``：领养那一场小仪式还没办过时才写，办过就不写了
（所以老存档里没有这一项，一律当作办过）。领养时你给它挑的性子落在 personality 那一段，
和相处攒出来的是同一份偏移，不另开字段。

后面几段都是有了才写。全部只存在这一份本地文件里，不上传、不联网。

0.1 之前的格式是平铺的 {"species": "cat", "sex": "f", "muted": false}，
读取时照样认。以后加字段只需要在这里加，老存档缺的字段用默认值补上。
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Mapping, Optional

from deskling.characters import find
from deskling.characters.base import DEFAULT_CHARACTER_ID

log = logging.getLogger(__name__)

SCHEMA_VERSION = 2
DEFAULT_VARIANT = "f"  # 默认形态（猫是奶油猫妹妹，鸭是小黄鸭妹妹）
NAME_LIMIT = 16  # 名字最多这么多个字符（手改存档也照这个截断；界面上另有一道按显示宽度的规矩）


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def file_time(path: Path) -> Optional[float]:
    """文件的创建时间；系统不提供创建时间就用修改时间。拿不到返回 None。"""
    try:
        st = os.stat(str(path))
    except OSError:
        return None
    if hasattr(st, "st_birthtime"):  # macOS
        return st.st_birthtime
    return getattr(st, "st_ctime", st.st_mtime)


@dataclass
class PetState:
    character: str = DEFAULT_CHARACTER_ID
    variant: str = DEFAULT_VARIANT
    muted: bool = False
    adopted_at: Optional[str] = None  # 领养时间（本地时间，ISO 8601）
    updated_at: Optional[str] = None
    name: str = ""  # 你给它起的名字；空着就还按形态叫
    introduced: bool = True  # 领养那一场办过没有。老存档没有这一项，一律当作办过
    bond: Dict[str, object] = field(default_factory=dict)
    mood: Dict[str, object] = field(default_factory=dict)
    stats: Dict[str, object] = field(default_factory=dict)
    story: Dict[str, object] = field(default_factory=dict)
    respond: Dict[str, object] = field(default_factory=dict)
    memory: Dict[str, object] = field(default_factory=dict)
    festivals: Dict[str, object] = field(default_factory=dict)
    personality: Dict[str, object] = field(default_factory=dict)
    collection: Dict[str, object] = field(default_factory=dict)
    # 你给它挑的配饰 {位置: 配饰 id}。节日要它戴的不记在这儿（按日期算得出来）
    outfit: Dict[str, str] = field(default_factory=dict)
    # 配饰里「有过、可此刻算不出来」的那几件（behavior/unlocks.py 的 Wardrobe）
    wardrobe: Dict[str, object] = field(default_factory=dict)
    # 回忆相册：删掉的条目和里程碑快照（behavior/album.py）
    album: Dict[str, object] = field(default_factory=dict)
    # 到了手的小徽章（behavior/achievements.py 的 Got）
    achievements: Dict[str, object] = field(default_factory=dict)
    # 上次写这份存档时跑的是哪个版本。大版本升上去之前拿它认「要不要自动备份」（state/backup.py）
    app_version: str = ""

    def to_dict(self) -> dict:
        pet = {"character": self.character, "variant": self.variant}
        if self.name:
            pet["name"] = self.name
        if not self.introduced:  # 只有「还没办过领养」才写，办过以后这一项就没了
            pet["introduced"] = False
        data: dict = {
            "schema_version": SCHEMA_VERSION,
            "adopted_at": self.adopted_at,
            "updated_at": self.updated_at,
            "pet": pet,
            "sound": {"muted": self.muted},
        }
        if self.bond:
            data["bond"] = dict(self.bond)
        if self.mood:
            data["mood"] = dict(self.mood)
        if self.stats:
            data["stats"] = dict(self.stats)
        if self.story:
            data["story"] = dict(self.story)
        for name in SECTIONS:
            section = getattr(self, name)
            if section:
                data[name] = dict(section)
        if self.outfit:
            data["outfit"] = dict(self.outfit)
        if self.app_version:
            data["app"] = self.app_version
        return data

    @classmethod
    def from_dict(cls, data: Mapping) -> PetState:
        """从字典读存档。兼容平铺的旧格式；不认识的角色 / 形态回退默认值。"""
        data = data if isinstance(data, Mapping) else {}
        pet = data.get("pet") if isinstance(data.get("pet"), Mapping) else {}
        sound = data.get("sound") if isinstance(data.get("sound"), Mapping) else {}
        character = str(pet.get("character") or data.get("species") or DEFAULT_CHARACTER_ID)
        variant = str(pet.get("variant") or data.get("sex") or DEFAULT_VARIANT)
        ch = find(character)
        if ch is None:  # 存档里的角色已下线（比如卸了皮肤包）
            ch = find(DEFAULT_CHARACTER_ID)
            variant = DEFAULT_VARIANT
        if not ch.has_variant(variant):
            variant = DEFAULT_VARIANT if ch.has_variant(DEFAULT_VARIANT) else ch.variant_ids[0]
        return cls(
            character=ch.id,
            variant=variant,
            muted=bool(sound.get("muted", data.get("muted", False))),
            adopted_at=(str(data.get("adopted_at")) if data.get("adopted_at") else None),
            updated_at=(str(data.get("updated_at")) if data.get("updated_at") else None),
            name=_name(pet.get("name")),
            # 只有明明白白写成 false 才算「还没办过领养」；别的一律当作办过
            introduced=pet.get("introduced", True) is not False,
            bond=dict(data["bond"]) if isinstance(data.get("bond"), Mapping) else {},
            mood=dict(data["mood"]) if isinstance(data.get("mood"), Mapping) else {},
            stats=dict(data["stats"]) if isinstance(data.get("stats"), Mapping) else {},
            story=dict(data["story"]) if isinstance(data.get("story"), Mapping) else {},
            **{name: dict(data[name]) for name in SECTIONS if isinstance(data.get(name), Mapping)},
            outfit=_outfit(data.get("outfit")),
            app_version=(str(data["app"]) if data.get("app") else ""),
        )


# 有一样才写的几段（里面各有自己的样子，原样存、原样读）
SECTIONS = (
    "respond",
    "memory",
    "festivals",
    "personality",
    "collection",
    "wardrobe",
    "album",
    "achievements",
)


def _name(raw: object) -> str:
    """存档里的名字：只收字符串，空白收成一个空格、首尾去掉，太长的截断。

    界面上起名的时候有更紧的一道（领养小窗里）；这里是防手改存档。
    """
    text = " ".join(raw.split()) if isinstance(raw, str) else ""
    return text[:NAME_LIMIT]


def _outfit(raw: object) -> Dict[str, str]:
    """存档里的配饰那一段：只收「位置和配饰 id 都是字符串」的条目，别的当没写。

    配饰还认不认识、位置对不对得上，交给 sim 去筛（它手里有配饰登记表）。
    """
    if not isinstance(raw, Mapping):
        return {}
    return {
        slot: item for slot, item in raw.items() if isinstance(slot, str) and isinstance(item, str)
    }


class StateStore:
    """读写 pet.json。写入是原子的：先写临时文件再替换，断电也不会留下半个文件。"""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._clock = clock

    def exists(self) -> bool:
        return self.path.is_file()

    def restore(self, data: dict) -> bool:
        """把一份原始存档字典原样写到存档文件上（导入迁移用的：下次启动读到的就是它）。
        写之前不做字段检查——读的时候 PetState.from_dict 自会认。失败只记日志，返回 False。"""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with open(str(tmp), "w", encoding="utf-8") as f:
                json.dump(dict(data), f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(str(tmp), str(self.path))
            return True
        except (OSError, TypeError, ValueError):
            log.exception("存档恢复失败: %s", self.path)
            return False

    def load(self) -> PetState:
        """读存档。文件不存在或损坏时返回默认值（不崩溃，只记日志）。"""
        if not self.path.is_file():
            return PetState()
        try:
            with open(str(self.path), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            log.warning("存档 %s 读取失败，使用默认值: %s", self.path, e)
            return PetState()
        return PetState.from_dict(data)

    def save(
        self,
        state: PetState,
        now: Optional[float] = None,
        adopted: Optional[float] = None,
    ) -> bool:
        """保存存档。第一次保存时写入领养时间（adopted 给了就以它为准，
        比如迁移来的旧存档用文件创建时间）。失败只记日志，返回 False。"""
        ts = self._clock() if now is None else now
        if not state.adopted_at:
            state.adopted_at = _iso(adopted if adopted is not None else ts)
        state.updated_at = _iso(ts)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with open(str(tmp), "w", encoding="utf-8") as f:
                json.dump(state.to_dict(), f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(str(tmp), str(self.path))
            return True
        except OSError:
            log.exception("存档写入失败: %s", self.path)
            return False


__all__ = ["PetState", "StateStore", "SCHEMA_VERSION"]
