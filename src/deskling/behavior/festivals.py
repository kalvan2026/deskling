"""节日：按日期触发的节日表。节日是数据，不写在代码里。

内置的表在 ``resources/festivals.json``；主目录下再放一份 ``festivals.json``
可以覆盖同 id 的节日、或者加自己的（比如只过其中一个节）。日期写错了、
或者换了一年，改数据就行，不用改代码。

一个节日长这样（全部可选，除了 ``id`` 和日期）::

    {
      "id": "spring_eve", "name": "除夕", "name_en": "New Year's Eve", "start": "02-05", "end": "02-05",
      "accessory": "red_scarf",            // 配饰 id（配饰登记表里有的，见 characters/accessories.py）
      "effect": "fu_sticker",              // 环境效果（灯笼、福字、雪……）
      "reaction": "hearts",                // 打招呼时顺带的小动效：hop | hearts | dance
      "lines": {"zh": ["今晚我陪你守岁"], "en": ["…"]},
      "collect": [ … ],                    // 这段时间里，每天有互动就置办一样（年货）
      "gifts": [ … ],                      // 这段时间里，每天第一次摸头给一个（红包）
      "feed": { … },                       // 右键菜单里多出来的投喂项（年夜饭）
      "riddles": [ … ],                    // 灯谜（元宵）：三选一，猜对了给 reward
      "reward": { … },                     // 猜对灯谜给的小东西（进了口袋）
      "card": true,                        // 这一天给你一张心意卡（情人节）
      "chatter": {"zh": ["…", "…"], "en": ["…"]},   // 节日闲话：这一天按顺序、一句一句说的
      "doze": true,                        // 闲话整组说完之后，它打个哈欠、眯一觉
      "breath": true,                      // 闲话整组说完之后，它做一分钟深呼吸（525）
      "stage_lines": {"3": {"zh": "…", "en": "…"}, …},  // 按羁绊级挑的见面话：处到哪一步说哪句（520）
      "daily": {"02-06": {"zh": "…", "en": "…"}},   // 每天一句（拜年）
      "wish": {"zh": "新年快乐", "en": "…"}, "wish_window": "00:00-06:00",  // 跨年那一刻
      "fools": [ … ],                     // 小玩笑（愚人节）：装三秒乱码、原地翻个面
      "laugh": {"zh": "…", "en": "…"},    // 玩笑开完它笑的那一句
      "kid": true                         // 这一天它变回小时候的样子（儿童节），天一过就换回来
    }

只用来给剧情定档期、什么效果都没有的条目也可以写（不写 lines / accessory / effect）：
剧情的 ``trigger.festival`` 指到它，那段故事就只在这几天里排。

愚人节的小玩笑写在 ``fools`` 里，一年每个只开一回，开过了按年记在存档的节日那一段::

    {
      "id": "fools_day", "name": "愚人节", "start": "04-01", "end": "04-01",
      "laugh": {"zh": "…", "en": "…"},
      "fools": [
        {"id": "garble", "act": "garble", "reveal": {"zh": "…", "en": "…"},
         "pieces": {"zh": ["#", "%"], "en": ["#", "%"]}, "tell": {"zh": "嘻嘻", "en": "hehe"}},
        {"id": "flip", "act": "flip", "reveal": {"zh": "…", "en": "…"}}
      ]
    }

``act`` 现在有两种。``garble``：气泡先乱三秒，是用 ``pieces`` 里的字拼的，当中一定
夹着 ``tell`` 这个破绽，看得出是它在装。``flip``：它自己原地轻轻翻个面，翻的是它，
不是屏幕。两种都不弹窗、不出声；开完说一句 ``reveal``，再笑着说节日的 ``laugh``。
什么时候开由 sim 决定（它发着呆、你在电脑前、不在专注 / 免打扰 / 夜深的时候）。

设置里可以一键关掉所有节日（``behavior.festivals_enabled``）。关了之后
这里所有查询都返回「什么都没有」：没有帽子，没有雪，没有台词，不留残留。
"""

from __future__ import annotations

import json
import logging
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

log = logging.getLogger(__name__)

FESTIVALS_FILE = "festivals.json"
ACCESSORIES = ("santa_hat", "red_scarf", "lantern")  # 内置的配饰；别的名字登记过才算
REGISTRY_MODULE = "deskling.characters.accessories"  # 配饰登记表在哪个模块里
EFFECTS = ("snow", "lantern", "fu_sticker")
REACTIONS = ("hop", "hearts", "dance")
FOOL_ACTS = ("garble", "flip")  # 小玩笑的花样：装乱码、原地翻个面
GARBLE_PIECES = 7  # 装出来的那句「乱码」用几个字拼（破绽另算）


def drawable(name: str) -> bool:
    """节日表里写的配饰名认不认识：内置的那三件，或者配饰登记表
    （``characters/accessories.py``）里登记过的。

    这儿不导入登记表，只问已经加载过的那一份。登记表自己不依赖 Qt，可它所在的
    ``deskling.characters`` 包一导入就把角色的绘制代码、连着 PySide6 一起带进来，
    而隐私中心是在干净的进程里读节日表的（导出数据，见 core/privacy.py）。
    不会因此漏掉：登记过一件配饰，那个模块就一定已经加载了。
    """
    if name in ACCESSORIES:
        return True
    registry = sys.modules.get(REGISTRY_MODULE)
    return registry is not None and registry.find(name) is not None


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def month_day(now: float) -> str:
    return time.strftime("%m-%d", time.localtime(now))


def full_day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


def in_window(today: str, start: str, end: str) -> bool:
    """今天在不在 ``start ~ end`` 里（含两端）。start 比 end 大的话是跨年的区间。"""
    if not start or not end:
        return False
    if start <= end:
        return start <= today <= end
    return today >= start or today <= end


def in_day_window(now: float, window: str) -> bool:
    """此刻在不在 ``"HH:MM-HH:MM"`` 这段时间里（比如零点到早上六点）。写得不合法算不在。"""
    try:
        start_raw, end_raw = str(window or "").split("-")
        start_h, start_m = (int(x) for x in start_raw.strip().split(":"))
        end_h, end_m = (int(x) for x in end_raw.strip().split(":"))
    except ValueError:
        return False
    if not (0 <= start_h <= 23 and 0 <= start_m <= 59 and 0 <= end_h <= 23 and 0 <= end_m <= 59):
        return False
    lt = time.localtime(now)
    cur = lt.tm_hour * 60 + lt.tm_min
    start, end = start_h * 60 + start_m, end_h * 60 + end_m
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end


@dataclass(frozen=True)
class Good:
    """一样拿得到手的小东西（年货、红包里的小玩意）：说什么、口袋里长什么样。"""

    id: str
    line_zh: str = ""
    line_en: str = ""
    emoji: str = ""
    label_zh: str = ""
    label_en: str = ""

    def line(self, lang: str = "zh") -> str:
        return self.line_en if _is_en(lang) else self.line_zh

    def label(self, lang: str = "zh") -> str:
        return self.label_en if _is_en(lang) and self.label_en else self.label_zh or self.id

    def pocket(self, lang: str = "zh") -> Tuple[str, str]:
        """(图标, 名字)，给菜单里的「口袋」用。"""
        return self.emoji or "🎁", self.label(lang)


@dataclass(frozen=True)
class Food:
    """投喂菜单里的一样吃的。"""

    id: str
    line_zh: str = ""
    line_en: str = ""
    label_zh: str = ""
    label_en: str = ""

    def line(self, lang: str = "zh") -> str:
        return self.line_en if _is_en(lang) and self.line_en else self.line_zh

    def label(self, lang: str = "zh") -> str:
        return self.label_en if _is_en(lang) and self.label_en else self.label_zh or self.id


@dataclass(frozen=True)
class Riddle:
    """一条灯谜：一句谜面，三个选项，``answer`` 是对的那个的下标。"""

    question_zh: str = ""
    question_en: str = ""
    options_zh: Tuple[str, ...] = ()
    options_en: Tuple[str, ...] = ()
    answer: int = 0

    def question(self, lang: str = "zh") -> str:
        return self.question_en if _is_en(lang) and self.question_en else self.question_zh

    def option(self, index: int, lang: str = "zh") -> str:
        options = self.options_en if _is_en(lang) and self.options_en else self.options_zh
        if 0 <= index < len(options):
            return options[index]
        return ""

    @property
    def size(self) -> int:
        return len(self.options_zh)

    def answer_text(self, lang: str = "zh") -> str:
        return self.option(self.answer, lang)


def _riddles(value: object) -> Tuple[Riddle, ...]:
    """解析一节灯谜。选项不足两个、答案下标不对的条目跳过。
    谜面和选项直接写成字符串也认（当中文用）；要英文就写成 ``{"zh": "…", "en": "…"}``。"""
    out: List[Riddle] = []
    for raw in value if isinstance(value, list) else ():
        if not isinstance(raw, Mapping):
            continue
        question = raw.get("q")
        if isinstance(question, str):
            question = {"zh": question}
        elif not isinstance(question, Mapping):
            question = {}
        zh, en = [], []
        for option in raw.get("options") or ():
            if isinstance(option, str):
                zh.append(option.strip())
            elif isinstance(option, Mapping):
                zh.append(str(option.get("zh") or "").strip())
                en.append(str(option.get("en") or "").strip())
        try:
            answer = int(raw.get("answer", -1))
        except (TypeError, ValueError):
            answer = -1
        if len(zh) < 2 or not all(zh) or not 0 <= answer < len(zh):
            continue
        out.append(
            Riddle(
                question_zh=str(question.get("zh") or "").strip(),
                question_en=str(question.get("en") or "").strip(),
                options_zh=tuple(zh),
                options_en=tuple(en),
                answer=answer,
            )
        )
    return tuple(out)


@dataclass(frozen=True)
class Festival:
    id: str
    name: str
    start: str
    end: str
    name_en: str = ""  # 英文名；没写的话英文界面也用 name
    accessory: Optional[str] = None
    effect: Optional[str] = None
    lines: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)
    reaction: str = ""  # 打招呼时的小动效：hop | hearts | dance
    collect: Tuple[Good, ...] = ()  # 每天有互动就置办一样
    gifts: Tuple[Good, ...] = ()  # 每天第一次摸头给一个
    feed: Mapping[str, Food] = field(default_factory=dict)  # 投喂菜单
    daily: Mapping[str, Tuple[str, str]] = field(default_factory=dict)  # 月-日 -> (zh, en)
    wish: Tuple[str, str] = ()  # 跨年那一刻的一句 (zh, en)
    wish_window: str = ""
    riddles: Tuple[Riddle, ...] = ()  # 灯谜（元宵）
    reward: Optional[Good] = None  # 猜对灯谜给的小东西
    card: bool = False  # 这一天给你一张心意卡（情人节）
    chatter: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # 节日闲话，按顺序
    doze: bool = False  # 闲话整组说完之后它打个盹（圆周率日背到后面睡着了）
    breath: bool = False  # 闲话整组说完之后它做一分钟深呼吸（525，爱我）
    stage_lines: Mapping[str, Tuple[str, str]] = field(
        default_factory=dict
    )  # 羁绊级 -> 一句：按你们处到哪一步挑的见面话（520）
    fools: Tuple[Fool, ...] = ()  # 小玩笑（愚人节），按开出的先后
    laugh: Tuple[str, str] = ()  # 玩笑开完它笑的那一句 (zh, en)
    idle: Tuple[str, ...] = ()  # 这几天发呆时多出来的小动作（劳动节躺平）
    kid: bool = False  # 这一天它变回小时候的样子（儿童节；天一过就换回来）

    def chatter_for(self, lang: str = "zh") -> Tuple[str, ...]:
        """这个节日的闲话，按说的先后。要的语言没配就说中文的。"""
        if _is_en(lang):
            return self.chatter.get("en") or self.chatter.get("zh") or ()
        return self.chatter.get("zh") or self.chatter.get("en") or ()

    def laugh_for(self, lang: str = "zh") -> str:
        """玩笑开完它笑的那一句。要的语言没配就说中文的。"""
        if not self.laugh:
            return ""
        return self.laugh[1] if _is_en(lang) and self.laugh[1] else self.laugh[0]

    def lines_for(self, lang: str = "zh") -> Tuple[str, ...]:
        """这个节日的台词。要的语言没配就说中文的。"""
        if _is_en(lang):
            return self.lines.get("en") or self.lines.get("zh") or ()
        return self.lines.get("zh") or self.lines.get("en") or ()

    def stage_line(self, level: Optional[int], lang: str = "zh") -> str:
        """按羁绊级挑的那句见面话（520 的表白：处到哪一步，说几分）。
        配了几档算几档：挑不高于这一级的最大那档；比配的最低档还低就用最低档。
        没配、不知道级数，返回空串，照旧走普通的见面话。"""
        if not self.stage_lines or level is None:
            return ""
        keys: List[int] = []
        for key in self.stage_lines:
            try:
                keys.append(int(str(key).strip()))
            except ValueError:
                continue
        if not keys:
            return ""
        pick = min(keys)
        for key in sorted(keys):
            if key <= level:
                pick = key
        zh, en = self.stage_lines[str(pick)]
        return en if _is_en(lang) and en else zh

    def display_name(self, lang: str = "zh") -> str:
        """节日的名字，跟着语言走；没写英文名就用中文的。"""
        return self.name_en if _is_en(lang) and self.name_en else self.name


def _pairs(value: object) -> Dict[str, Tuple[str, str]]:
    """``{"02-06": {"zh": "…", "en": "…"}}`` → ``{"02-06": ("…", "…")}``。写坏的条目跳过。"""
    out: Dict[str, Tuple[str, str]] = {}
    if not isinstance(value, Mapping):
        return out
    for key, item in value.items():
        if not isinstance(item, Mapping):
            continue
        zh, en = str(item.get("zh") or "").strip(), str(item.get("en") or "").strip()
        if zh or en:
            out[str(key).strip()] = (zh, en)
    return out


def _goods(value: object) -> Tuple[Good, ...]:
    goods: List[Good] = []
    seen: set = set()
    for item in value if isinstance(value, list) else ():
        if not isinstance(item, Mapping):
            continue
        gid = str(item.get("id") or "").strip()
        if not gid or gid in seen:
            continue
        seen.add(gid)
        goods.append(
            Good(
                id=gid,
                line_zh=str(item.get("zh") or "").strip(),
                line_en=str(item.get("en") or "").strip(),
                emoji=str(item.get("emoji") or "").strip(),
                label_zh=str(item.get("label_zh") or item.get("label") or "").strip(),
                label_en=str(item.get("label_en") or "").strip(),
            )
        )
    return tuple(goods)


def _foods(value: object) -> Dict[str, Food]:
    foods: Dict[str, Food] = {}
    if not isinstance(value, Mapping):
        return foods
    for key, item in value.items():
        if not isinstance(item, Mapping):
            continue
        fid = str(key).strip()
        if fid:
            foods[fid] = Food(
                id=fid,
                line_zh=str(item.get("zh") or "").strip(),
                line_en=str(item.get("en") or "").strip(),
                label_zh=str(item.get("label_zh") or fid).strip(),
                label_en=str(item.get("label_en") or "").strip(),
            )
    return foods


def _words(value: object) -> Tuple[str, str]:
    """``{"zh": "…", "en": "…"}`` → ``("…", "…")``。直接写成字符串的算中文。
    写坏的、两种语言都空的返回 ()。"""
    if isinstance(value, str):
        value = {"zh": value}
    if not isinstance(value, Mapping):
        return ()
    zh, en = str(value.get("zh") or "").strip(), str(value.get("en") or "").strip()
    return (zh, en) if (zh or en) else ()


def _strings(value: object) -> Tuple[str, ...]:
    """一串非空的字符串。别的不要。"""
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(v).strip() for v in value if isinstance(v, str) and v.strip())


@dataclass(frozen=True)
class Fool:
    """愚人节的一个小玩笑。

    ``act`` 是哪种花样：``garble`` 先装三秒钟「乱码」再说真话，``flip`` 原地翻个面。
    ``reveal`` 是开完交代的那一句；之后笑的那一句写在节日上（``laugh``）。
    乱码用 ``pieces`` 里的字拼出来，当中一定夹着 ``tell``：一眼看得出是它在装。
    """

    id: str
    act: str
    reveal_zh: str = ""
    reveal_en: str = ""
    pieces_zh: Tuple[str, ...] = ()
    pieces_en: Tuple[str, ...] = ()
    tell_zh: str = ""  # 破绽
    tell_en: str = ""

    def reveal(self, lang: str = "zh") -> str:
        return self.reveal_en if _is_en(lang) and self.reveal_en else self.reveal_zh

    def pieces(self, lang: str = "zh") -> Tuple[str, ...]:
        if _is_en(lang) and self.pieces_en:
            return self.pieces_en
        return self.pieces_zh or self.pieces_en

    def tell(self, lang: str = "zh") -> str:
        return self.tell_en if _is_en(lang) and self.tell_en else self.tell_zh


def _fools(value: object) -> Tuple[Fool, ...]:
    """解析一节小玩笑（愚人节）。花样不认识的、没写交代那句的、装乱码却没给字的都跳过：
    玩笑一年只开一回，不能开成一个什么都看不见的。id 重复的留排在前面那个。"""
    out: List[Fool] = []
    seen: set = set()
    for raw in value if isinstance(value, list) else ():
        if not isinstance(raw, Mapping):
            continue
        fid = str(raw.get("id") or "").strip()
        act = str(raw.get("act") or "").strip()
        reveal = _words(raw.get("reveal"))
        raw_pieces = raw.get("pieces") if isinstance(raw.get("pieces"), Mapping) else {}
        pieces_zh = _strings(raw_pieces.get("zh"))
        pieces_en = _strings(raw_pieces.get("en"))
        if not fid or fid in seen or act not in FOOL_ACTS or not reveal:
            continue
        if act == "garble" and not (pieces_zh or pieces_en):
            continue
        seen.add(fid)
        tell = _words(raw.get("tell"))
        out.append(
            Fool(
                id=fid,
                act=act,
                reveal_zh=reveal[0],
                reveal_en=reveal[1],
                pieces_zh=pieces_zh,
                pieces_en=pieces_en,
                tell_zh=tell[0] if tell else "",
                tell_en=tell[1] if tell else "",
            )
        )
    return tuple(out)


def garbled(fool: Fool, lang: str = "zh", rng: Optional[random.Random] = None) -> str:
    """装出来的那句「乱码」：从 ``pieces`` 里抽几个，当中夹着破绽 ``tell``。
    ``rng`` 不传就自己掷一份（只有开这个玩笑的时候才会调，平时不抽任何数）。"""
    pieces = fool.pieces(lang)
    if not pieces:
        return ""
    rng = rng or random.Random()
    shown = [rng.choice(pieces) for _ in range(GARBLE_PIECES)]
    tell = fool.tell(lang)
    if tell:
        shown.insert(rng.randrange(len(shown) + 1), tell)
    return "".join(shown)


def _parse_festival(item: object) -> Optional[Festival]:
    if not isinstance(item, Mapping):
        return None
    fid = str(item.get("id") or "").strip()
    if not fid:
        return None
    accessory = str(item.get("accessory")).strip() if item.get("accessory") else ""
    effect = str(item.get("effect")).strip() if item.get("effect") else ""
    reaction = str(item.get("reaction") or "").strip()
    lines: Dict[str, Tuple[str, ...]] = {}
    raw_lines = item.get("lines")
    if isinstance(raw_lines, Mapping):
        for lang, values in raw_lines.items():
            if isinstance(values, list):
                clean = tuple(str(v).strip() for v in values if str(v).strip())
                if clean:
                    lines[str(lang)] = clean
    chatter: Dict[str, Tuple[str, ...]] = {}
    raw_chatter = item.get("chatter")
    if isinstance(raw_chatter, Mapping):
        for lang, values in raw_chatter.items():
            if isinstance(values, list):
                clean = tuple(s.strip() for s in values if isinstance(s, str) and s.strip())
                if clean:
                    chatter[str(lang)] = clean
    raw_wish = item.get("wish") if isinstance(item.get("wish"), Mapping) else {}
    wish = (
        str(raw_wish.get("zh") or "").strip(),
        str(raw_wish.get("en") or "").strip(),
    )
    reward = _goods([item.get("reward")])
    laugh = _words(item.get("laugh"))
    return Festival(
        id=fid,
        name=str(item.get("name") or fid),
        name_en=str(item.get("name_en") or "").strip(),
        start=str(item.get("start") or ""),
        end=str(item.get("end") or ""),
        accessory=accessory if drawable(accessory) else None,
        effect=effect if effect in EFFECTS else None,
        lines=lines,
        reaction=reaction if reaction in REACTIONS else "",
        collect=_goods(item.get("collect")),
        gifts=_goods(item.get("gifts")),
        feed=_foods(item.get("feed")),
        daily=_pairs(item.get("daily")),
        wish=wish if (wish[0] or wish[1]) else (),
        wish_window=str(item.get("wish_window") or "").strip(),
        riddles=_riddles(item.get("riddles")),
        reward=reward[0] if reward else None,
        card=bool(item.get("card")),
        chatter=chatter,
        doze=bool(item.get("doze")),
        breath=bool(item.get("breath")),
        stage_lines=_pairs(item.get("stage_lines")),
        fools=_fools(item.get("fools")),
        laugh=laugh,
        idle=_strings(item.get("idle")),
        kid=bool(item.get("kid")),
    )


def _read_table(path: Path) -> Tuple[Festival, ...]:
    """读一份节日表。读不到、不是 JSON、不是对象，都当成空的并记一条日志。"""
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return ()
    except (OSError, ValueError) as e:
        log.warning("节日表读取失败（%s）: %s", path, e)
        return ()
    if not isinstance(data, Mapping):
        log.warning("节日表顶层应该是对象: %s", path)
        return ()
    events = data.get("events")
    found = [f for f in (_parse_festival(item) for item in events or ()) if f is not None]
    return tuple(found)


def _clean_list(raw: object) -> List[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(x) for x in raw if isinstance(x, str)]


def _span_days(ev: Festival) -> int:
    """这个节日的档期有几天。算不出来（日期写坏了）当作一整年。"""
    try:
        first = time.strptime(ev.start, "%m-%d").tm_yday
        last = time.strptime(ev.end, "%m-%d").tm_yday
    except ValueError:
        return 366
    return (last - first) % 365 + 1


class FestivalEngine:
    """按日期查今天过什么节、戴什么、说什么、能玩什么。"""

    def __init__(
        self,
        events: Optional[Tuple[Festival, ...]] = None,
        *,
        enabled: bool = True,
        home: Optional[Path] = None,
    ) -> None:
        self.enabled = bool(enabled)
        self._events: Tuple[Festival, ...] = ()
        self._greeted: Dict[str, str] = {}  # 节日 id -> 上次问候的完整日期
        self._reacted: Dict[str, str] = {}  # 节日 id -> 上次做小动效的完整日期
        self.spring_goods: List[str] = []  # 攒到的年货（今年的）
        self.red_packets: List[str] = []  # 拆到的红包小玩意（今年的）
        self._midnight_years: List[str] = []
        self._daily_greeted: List[str] = []
        self._goods_days: List[str] = []  # 哪些天置办过年货（一天只置办一样）
        self._packet_days: List[str] = []  # 哪些天拆过红包（一天只拆一个）
        self.rewards: List[str] = []  # 节日里赢来的小东西（猜对灯谜的小灯笼）
        self._riddle_asked: List[str] = []  # 问过哪些灯谜（完整日期 : 节日 id : 序号）
        self._card_days: List[str] = []  # 哪些天给过心意卡
        self._season_year = 0  # 年货和红包是哪一年的；换了一年重新攒
        self._visited: List[str] = []  # 陪它过过的节日 id：配饰靠它到手（behavior/unlocks.py）
        self._chattered: Dict[str, int] = {}  # 哪天的哪个节日，闲话说到了第几句
        self._chatter_at = float("-inf")  # 上一句闲话是什么时候说的（不落盘）
        self._fooled: Dict[str, str] = {}  # 玩笑 id -> 哪一年开过的
        self._greeting_turn: Dict[str, int] = {}  # 节日 id -> 下次见面话说第几句（轮着说）
        if events is not None:
            self._events = tuple(events)
        else:
            self.reload(home)

    def reload(self, home: Optional[Path] = None) -> None:
        """重读节日表：内置的在前，主目录里的那份按 id 覆盖。"""
        from deskling.core import paths

        sources = [paths.resource(FESTIVALS_FILE)]
        if home is not None:
            sources.append(Path(home) / FESTIVALS_FILE)
        merged: Dict[str, Festival] = {}
        for source in sources:
            for festival in _read_table(source):
                merged[festival.id] = festival
        self._events = tuple(merged.values())

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def active(self, now: float) -> Tuple[Festival, ...]:
        """今天生效的节日（包括只定档期、没有台词的条目）。节日关着的话永远是空的。"""
        if not self.enabled:
            return ()
        today = month_day(now)
        return tuple(ev for ev in self._events if in_window(today, ev.start, ev.end))

    def accessory(self, now: float) -> Optional[str]:
        """此刻戴的配饰。好几个节日叠在一起的时候（元宵那天还在年味期里），
        档期最短的那个说了算：那一天它提的是小灯笼，不是红围巾。"""
        worn = [ev for ev in self.active(now) if ev.accessory]
        if not worn:
            return None
        return min(worn, key=_span_days).accessory

    def accessories(self, now: float) -> Tuple[str, ...]:
        """此刻在档的节日各自要它戴的配饰：档期短的在前，重复的只留一个。

        好几个节日叠在一起的时候（元宵那天还在年味期里）两样都戴：小灯笼和
        红围巾各在一个位置。同一个位置挤了两件（帽子和灯笼都在头上）留哪件，
        由配饰登记表说了算（见 ``characters.accessories.dress``）。
        第一个就是 ``accessory()`` 的那个。节日关着的话是空的。
        """
        worn = [ev for ev in self.active(now) if ev.accessory]
        out: List[str] = []
        for ev in sorted(worn, key=_span_days):
            if ev.accessory not in out:
                out.append(ev.accessory)
        return tuple(out)

    def effects(self, now: float) -> Tuple[str, ...]:
        """此刻全部生效的环境效果（除夕可能同时有灯笼和福字）。"""
        out: List[str] = []
        for ev in self.active(now):
            if ev.effect and ev.effect not in out:
                out.append(ev.effect)
        return tuple(out)

    def effect(self, now: float) -> Optional[str]:
        """第一个生效的环境效果（兼容老调用）；要看全用 ``effects()``。"""
        effects = self.effects(now)
        return effects[0] if effects else None

    def lines(self, now: float, lang: str = "zh") -> List[str]:
        out: List[str] = []
        for ev in self.active(now):
            out.extend(ev.lines_for(lang))
        return out

    def find(self, festival_id: str) -> Optional[Festival]:
        for ev in self._events:
            if ev.id == festival_id:
                return ev
        return None

    def name_table(self) -> Dict[str, Tuple[str, str]]:
        """节日 id -> (中文名, 英文名)：相册摆「一起过的」条目用。
        表里没有的节日不在这张表上，调用方自己拿 id 兜底。"""
        return {ev.id: (ev.name, ev.name_en) for ev in self._events}

    def reaction_for(self, festival_id: str) -> str:
        """这个节日打招呼时的小动效（hop / hearts / dance）；没有就返回 ""。"""
        ev = self.find(festival_id)
        return ev.reaction if ev is not None else ""

    @property
    def visited(self) -> Tuple[str, ...]:
        """陪它过过的节日 id（只往上走：过过的不会退回去）。"""
        return tuple(self._visited)

    def visit(self, festival_ids: Iterable[str]) -> bool:
        """记下这几个节日是陪着一起过的。返回有没有新记下的。"""
        changed = False
        for festival_id in festival_ids:
            if not isinstance(festival_id, str) or not festival_id:
                continue  # 只认非空的字符串（和 load_dict 收存档时一个规矩）
            fid = festival_id
            if fid not in self._visited:
                self._visited.append(fid)
                changed = True
        return changed

    def take_greeting(self, now: float) -> Optional[Festival]:
        """今天还没打过招呼的节日里挑一个，取走并记下（一天只主动说一次节日话）。

        同一天叠着好几个节日（除夕那天还在年味期里）：说档期最短的那个的，和戴什么
        配饰是同一条规则——除夕那天说的是「守岁」，不是「快过年啦」。档期一样长的，
        说排在前面那个的。说了就记到这一天，重启也不换成另一个再说一遍。
        按完整日期记，所以明年同一天还会再打招呼。
        说哪一句看 ``greeting_line``：表里写了几句就轮着说，一年往前走一句。"""
        today = full_day(now)
        active = self.active(now)
        if any(
            (ev.lines_for() or ev.stage_lines) and self._greeted.get(ev.id) == today
            for ev in active
        ):
            return None
        due = [ev for ev in active if ev.lines_for() or ev.stage_lines]
        if not due:
            return None
        ev = min(due, key=_span_days)  # 档期一样长的时候，min 留下的是排在前面那个
        self._greeted[ev.id] = today
        self._greeting_turn[ev.id] = self._greeting_turn.get(ev.id, 0) + 1  # 说过的那句不再说第一遍
        return ev

    def greeting_line(
        self, festival: Festival, lang: str = "zh", *, bond_level: Optional[int] = None
    ) -> str:
        """这个节日的见面话。配了按羁绊级挑的（520 的表白）就按级取那一句，
        不轮换——处到哪一步说几分，一年是同一个说法；没配的照旧：表里写了几句
        就轮着说，一年往前走一句。要的语言没配回退中文。"""
        staged = festival.stage_line(bond_level, lang)
        if staged:
            return staged
        lines = festival.lines_for(lang)
        if not lines:
            return ""
        turn = max(0, int(self._greeting_turn.get(festival.id, 0)) - 1)
        return lines[turn % len(lines)]

    # ------------------------------------------------------------ 春节限定互动
    def take_reaction(self, now: float) -> Optional[str]:
        """今天还没做过的第一个节日小动效（初五迎财神蹦两下），取走并记下。"""
        today = full_day(now)
        for ev in self.active(now):
            if ev.reaction and self._reacted.get(ev.id) != today:
                self._reacted[ev.id] = today
                return ev.reaction
        return None

    def in_spring_season(self, now: float) -> bool:
        """年味期（有年货可置办的那段时间，内置表里是 01-26 ~ 02-20）；节日关闭时永远 False。"""
        if not self.enabled:
            return False
        return any(ev.collect for ev in self.active(now))

    def idle_actions(self, now: float) -> Tuple[str, ...]:
        """此刻发呆时多出来的小动作（年味期拿小扫帚扫尘、劳动节躺平）。画面上的事，
        不碰行为：和平时的小动作一起抽，所以是「偶尔多出来的一下」。节日关着就是空的。
        画面不认识的姿势画的时候自己会回退，这儿不校验。"""
        if not self.enabled:
            return ()
        out: List[str] = []
        if self.in_spring_season(now):
            out.append("sweep")
        for ev in self.active(now):
            for act in ev.idle:
                if act and act not in out:
                    out.append(act)
        return tuple(out)

    def _roll_year(self, now: float) -> None:
        year = time.localtime(now).tm_year
        if year > self._season_year:  # 只往前翻：时间被拨回去年，不重新发一遍
            self._season_year = year
            self.spring_goods = []
            self.red_packets = []
            self._goods_days = []
            self._packet_days = []

    def collect_spring_good(self, now: float, lang: str = "zh") -> Optional[str]:
        """年货：每天有互动（聊天、摸头）就置办一样，五样攒满就不再发。攒不齐没有任何损失。
        返回它说的一句话；今天已经置办过、或者不在年味期，返回 None。"""
        if not self.enabled:
            return None
        active = [ev for ev in self.active(now) if ev.collect]
        if not active:
            return None
        self._roll_year(now)
        today = full_day(now)
        if today in self._goods_days:
            return None
        for ev in active:
            for good in ev.collect:
                if good.id not in self.spring_goods:
                    self.spring_goods.append(good.id)
                    self._goods_days.append(today)
                    return good.line(lang) or None
        return None

    def open_red_packet(self, now: float, lang: str = "zh") -> Optional[str]:
        """红包：发红包的那几天（内置表里是除夕到初四），每天第一次摸头拆一个，
        里面是五样小玩意里的一样。返回它说的一句话；今天拆过了、或者不在档期，返回 None。"""
        if not self.enabled:
            return None
        active = [ev for ev in self.active(now) if ev.gifts]
        if not active:
            return None
        self._roll_year(now)
        today = full_day(now)
        if today in self._packet_days:
            return None
        for ev in active:
            for gift in ev.gifts:
                if gift.id not in self.red_packets:
                    self.red_packets.append(gift.id)
                    self._packet_days.append(today)
                    return gift.line(lang) or None
        return None

    def feed_line(self, food: str, now: float, lang: str = "zh") -> Optional[str]:
        """年夜饭投喂：鱼 / 汤圆 / 饺子。不在饭点返回 None。"""
        if not self.enabled:
            return None
        for ev in self.active(now):
            item = ev.feed.get(food)
            if item is not None:
                return item.line(lang) or None
        return None

    def feed_reunion(self, food: str, now: float, lang: str = "zh") -> Optional[str]:
        """年夜饭投喂（老名字，和 ``feed_line`` 一样）。"""
        return self.feed_line(food, now, lang)

    def menu_foods(self, now: float, lang: str = "zh") -> List[Tuple[str, str]]:
        """右键菜单里此刻该出现的投喂项：``[(id, 名字), …]``。"""
        out: List[Tuple[str, str]] = []
        for ev in self.active(now):
            for food in ev.feed.values():
                out.append((food.id, food.label(lang)))
        return out

    def take_wish(self, now: float, lang: str = "zh") -> Optional[str]:
        """跨年那一刻的一句「新年快乐」：只在除夕过后的那一小段时间里（内置表里是
        初一 00:00~06:00），每年只说一次。来回改系统时间也不会说第二遍。"""
        if not self.enabled:
            return None
        for ev in self.active(now):
            if not ev.wish:
                continue
            if ev.wish_window and not in_day_window(now, ev.wish_window):
                continue
            year = str(time.localtime(now).tm_year)
            if year in self._midnight_years:
                return None
            self._midnight_years.append(year)
            self._trim_years()
            return ev.wish[1] if _is_en(lang) and ev.wish[1] else ev.wish[0]
        return None

    # 老名字：零点的那句
    take_midnight_wish = take_wish

    def _wished_today(self, now: float) -> bool:
        """今天那句拜年已经被跨年那一句顶替了：刚说过「新年快乐」，不隔二十秒再拜一遍年。
        只认「一整天只有一个节日、它带着跨年那句」的那一天；半夜没开着桌宠、
        错过了那一句，白天的拜年照常说。"""
        if str(time.localtime(now).tm_year) not in self._midnight_years:
            return False
        today = month_day(now)
        return any(ev.wish and ev.start == ev.end == today for ev in self._events)

    def take_daily(self, now: float, lang: str = "zh") -> Optional[str]:
        """拜年：节日期间每天一句（初一到初七），一天只说一次。"""
        if not self.enabled or self._wished_today(now):
            return None
        md = month_day(now)
        for ev in self.active(now):
            pair = ev.daily.get(md)
            if pair is None:
                continue
            key = full_day(now) + ":" + ev.id
            if key in self._daily_greeted:
                return None
            self._daily_greeted.append(key)
            self._trim_years()
            return pair[1] if _is_en(lang) and pair[1] else pair[0]
        return None

    # 老名字：初一到初七的每日一句
    take_new_year_daily_line = take_daily

    CHATTER_GAP_SEC = 30.0  # 节日闲话两句之间至少隔这么久
    CHATTER_KEPT = 40  # 闲话说到第几句，只留最近这么多天的

    def take_chatter(self, now: float, lang: str = "zh") -> Optional[Tuple[str, str]]:
        """节日闲话的下一句，和说完接什么：``""`` 没有尾巴、``"doze"`` 打个盹、
        ``"breath"`` 做一分钟深呼吸。今天都说完了、没有闲话，返回 None。

        一天只说一遍，按顺序，一句一句来，两句之间至少隔 ``CHATTER_GAP_SEC``。说到第几句
        记在存档里：中途退出，回来接着往下说，不从头再来。什么时候取由 sim 决定
        （它发着呆、你在电脑前），这儿只管顺序和次数。"""
        if not self.enabled or now - self._chatter_at < self.CHATTER_GAP_SEC:
            return None
        today = full_day(now)
        for ev in self.active(now):
            words = ev.chatter_for(lang)
            if not words:
                continue
            key = today + ":" + ev.id
            said = self._chattered.get(key, 0)
            if said >= len(words):
                continue
            self._chattered[key] = said + 1
            while len(self._chattered) > self.CHATTER_KEPT:
                self._chattered.pop(next(iter(self._chattered)))
            self._chatter_at = now
            tail = ""
            if said + 1 == len(words):
                tail = "doze" if ev.doze else ("breath" if ev.breath else "")
            return words[said], tail
        return None

    # ------------------------------------------------------------ 愚人节的小玩笑
    FOOL_KEPT_YEARS = 3  # 开过的玩笑按年记：只留最近这么多年的

    def fools_pending(self, now: float) -> Tuple[Fool, ...]:
        """今天还没开过的玩笑，按节日表里的先后。节日关着、不是那天，是空的。"""
        year = str(time.localtime(now).tm_year)
        return tuple(
            fool
            for ev in self.active(now)
            for fool in ev.fools
            if self._fooled.get(fool.id) != year
        )

    def note_fool(self, now: float, fool_id: str) -> None:
        """记下这个玩笑今年开过了：一年一回，时针来回拨也不会再开一次。"""
        self._fooled[str(fool_id)] = str(time.localtime(now).tm_year)
        years = sorted(set(self._fooled.values()))[-self.FOOL_KEPT_YEARS :]
        self._fooled = {k: v for k, v in self._fooled.items() if v in years}

    def laugh_for(self, now: float, lang: str = "zh") -> str:
        """此刻在档的节日里，玩笑开完它笑的那一句（第一个写了 ``laugh`` 的）；没有就是空的。"""
        for ev in self.active(now):
            if ev.fools and ev.laugh:
                return ev.laugh_for(lang)
        return ""

    def pocket(self, lang: str = "zh") -> List[Tuple[str, str]]:
        """口袋里的年货和红包小玩意：``[(图标, 名字), …]``。"""
        out: List[Tuple[str, str]] = []
        for owned, kind in ((self.spring_goods, "collect"), (self.red_packets, "gifts")):
            for gid in owned:
                good = next(
                    (g for ev in self._events for g in getattr(ev, kind) if g.id == gid), None
                )
                if good is not None:
                    out.append(good.pocket(lang))
        out.extend(self.reward_pocket(lang))
        return out

    # ------------------------------------------------------------ 灯谜与心意卡
    def riddles(self, now: float) -> List[Tuple[str, int, Riddle]]:
        """今天还没问过的灯谜：``[(节日 id, 第几条, 谜面), …]``。节日关着、或者不是元宵，是空的。"""
        today = full_day(now)
        out: List[Tuple[str, int, Riddle]] = []
        for ev in self.active(now):
            for index, riddle in enumerate(ev.riddles):
                if f"{today}:{ev.id}:{index}" not in self._riddle_asked:
                    out.append((ev.id, index, riddle))
        return out

    def note_riddle(self, now: float, festival_id: str, index: int) -> None:
        """记下「这条问过了」：一天里同一条不问第二遍。"""
        key = f"{full_day(now)}:{festival_id}:{index}"
        if key not in self._riddle_asked:
            self._riddle_asked.append(key)
            self._riddle_asked = self._riddle_asked[-400:]

    def riddle_solved(self, now: float, festival_id: str) -> Optional[Good]:
        """猜对了：把这个节日的小奖励给你（已经有过的不再给）。返回那样东西。"""
        ev = next((e for e in self.active(now) if e.id == festival_id), None)
        if ev is None or ev.reward is None or ev.reward.id in self.rewards:
            return None
        self.rewards.append(ev.reward.id)
        return ev.reward

    def grant_reward(self, now: float) -> Optional[Good]:
        """此刻在档的节日里，有该发给你的奖励（劳动节的勤劳奖章）就发一枚：
        发过的不重发（一生一枚，明年同一天也不会再来一枚）。
        什么时候递给你由外面决定（挑个不打扰的时候）；这儿只管发没发过。"""
        if not self.enabled:
            return None
        for ev in self.active(now):
            if ev.reward is not None and ev.reward.id not in self.rewards:
                self.rewards.append(ev.reward.id)
                return ev.reward
        return None

    def reward_pocket(self, lang: str = "zh") -> List[Tuple[str, str]]:
        """赢来的小东西，给口袋和收藏册用。"""
        out: List[Tuple[str, str]] = []
        for rid in self.rewards:
            good = next(
                (ev.reward for ev in self._events if ev.reward and ev.reward.id == rid), None
            )
            if good is not None:
                out.append(good.pocket(lang))
        return out

    def take_card(self, now: float) -> Optional[Festival]:
        """今天要给你一张心意卡的节日（一年一天只给一次），取走并记下。"""
        today = full_day(now)
        if today in self._card_days:
            return None
        for ev in self.active(now):
            if ev.card:
                self._card_days.append(today)
                self._card_days = self._card_days[-30:]
                return ev
        return None

    def _trim_years(self) -> None:
        """只留最近几年的记录（跨年那句、每日拜年），存档不至于越长越长。"""
        years = sorted(set(self._midnight_years))[-3:]
        self._midnight_years = [y for y in self._midnight_years if y in years]
        self._daily_greeted = self._daily_greeted[-40:]

    def to_dict(self) -> Dict[str, object]:
        return {
            "spring_goods": list(self.spring_goods),
            "red_packets": list(self.red_packets),
            "midnight_years": list(self._midnight_years),
            "daily_greeted": list(self._daily_greeted[-40:]),
            "greeted": dict(self._greeted),
            "reacted": dict(self._reacted),
            "goods_days": list(self._goods_days[-40:]),
            "packet_days": list(self._packet_days[-40:]),
            "season_year": self._season_year,
            "rewards": list(self.rewards),
            "riddle_asked": list(self._riddle_asked[-400:]),
            "card_days": list(self._card_days[-30:]),
            "visited": list(self._visited),
            "chattered": dict(self._chattered),
            "fooled": dict(self._fooled),
            "greeting_turn": dict(self._greeting_turn),
        }

    def load_dict(self, data: Optional[Mapping]) -> None:
        if not isinstance(data, Mapping):
            return
        for attr, key in (
            ("spring_goods", "spring_goods"),
            ("red_packets", "red_packets"),
            ("_midnight_years", "midnight_years"),
            ("_daily_greeted", "daily_greeted"),
        ):
            setattr(self, attr, _clean_list(data.get(key)))
        for attr, key in (("_greeted", "greeted"), ("_reacted", "reacted")):
            raw = data.get(key)
            if isinstance(raw, Mapping):
                setattr(self, attr, {str(k): str(v) for k, v in raw.items()})
        for attr, key in (("rewards", "rewards"), ("_riddle_asked", "riddle_asked")):
            setattr(self, attr, _clean_list(data.get(key)))
        self._card_days = _clean_list(data.get("card_days"))[-30:]
        # 记的是「哪些天」而不是「上一次是哪天」：来回改系统时间，同一天也拿不到第二样
        self._goods_days = _clean_list(data.get("goods_days"))[-40:]
        self._packet_days = _clean_list(data.get("packet_days"))[-40:]
        try:
            self._season_year = int(data.get("season_year") or 0)
        except (TypeError, ValueError):
            self._season_year = 0
        self._visited = []
        self.visit(_clean_list(data.get("visited")))  # 空的、重复的、不是字符串的都不要
        # 这一段是后来才有的：打过招呼的节日一定是陪它过的，给老存档补上
        self.visit(data.get("greeted") if isinstance(data.get("greeted"), Mapping) else ())
        self._chattered = {}
        raw_chatter = data.get("chattered")
        if isinstance(raw_chatter, Mapping):
            for key, value in raw_chatter.items():
                try:
                    self._chattered[str(key)] = max(0, int(value))
                except (TypeError, ValueError):
                    continue  # 写坏的那一条不要，别的照留
            while len(self._chattered) > self.CHATTER_KEPT:
                self._chattered.pop(next(iter(self._chattered)))
        self._fooled = {}
        raw_fooled = data.get("fooled")
        if isinstance(raw_fooled, Mapping):
            for key, value in raw_fooled.items():
                # 年份只认字符串和整数：写成别的（空值、小数、对象）的那条不要，别的照留
                year = (
                    str(value).strip()
                    if isinstance(value, (str, int)) and not isinstance(value, bool)
                    else ""
                )
                if str(key).strip() and year:
                    self._fooled[str(key).strip()] = year
            years = sorted(set(self._fooled.values()))[-self.FOOL_KEPT_YEARS :]
            self._fooled = {k: v for k, v in self._fooled.items() if v in years}
        self._greeting_turn = {}
        raw_turn = data.get("greeting_turn")
        if isinstance(raw_turn, Mapping):
            for key, value in raw_turn.items():
                try:
                    self._greeting_turn[str(key).strip()] = max(0, int(value))
                except (TypeError, ValueError):
                    continue  # 写坏的那一条不要，别的照留
