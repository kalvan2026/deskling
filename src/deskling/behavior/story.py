"""剧情：一串「动作 + 台词」，在合适的时刻放一小段，讲它自己的故事。

剧情是数据（``resources/stories/<章节>.json``），不是代码。一章由几个片段
（beat）组成，每个片段写清楚三件事：

- **什么时候讲**（``trigger``）：关系上的条件——陪着满多少分钟、领养满几天、
  有过什么里程碑（比如「主人离开又回来过」），以及允许开讲的时刻。
- **做什么、说什么**（``scene``）：一串步骤，每步一个动作配一句台词。
- **留下的东西**：下一个片段的条件（标记）、纪念物、你做过的选择。

时刻只有三种，都是主人本来就会看它一眼的时候：``startup``（刚开机走进来）、
``return``（主人刚回来）、``rest``（主人停下手里的活）。主人连续工作的时候
剧情永远不会插进来。

规矩（来自设计理念和世界观里的叙事红线）：每句不超过 14 个字；可以跳过，
跳过之后不再放；可以回看；主线只跟着关系走，不看日历——晚装的人不会错过。
节日篇是例外：它只在对应节日生效的那几天里排，过了档期就让路，不挡主线。

一个片段的写法（字段都是可选的，除了 ``id`` 和 ``scene``）::

    {
      "id": "ch2_morning", "title": {"zh": "早晨", "en": "Morning"},
      "trigger": {
        "moments": ["rest"],          // 允许开讲的时刻
        "after_minutes": 60,          // 陪着满这么多分钟
        "after_days": 1,              // 领养满这么多天
        "gap_days": 1,                // 离本章上一个片段至少隔这么多天（排成一连几天的小故事）
        "needs_flag": "first_return", // 需要的里程碑标记
        "forbids_flag": "",           // 有这个标记就不放（互斥分支）
        "festival": "spring_eve",     // 只在这个节日生效的那几天里排（"" 是主线）
        "after_beat": "ch1_first_day", // 看过这几段之后才排（接在别的章后面也行）
        "avoid_festival": false,      // true：有节日在档的那几天不排，让节日的话先说
        "characters": [],             // 只给这几只放（角色 id）；"except_characters" 反过来
      },
      "scene": [
        {"do": "walk_left", "distance": 60},
        {"do": "idle", "say": "今天想跟你说件事"},
        {"do": "npc_enter", "npc": "snail"},            // 配角上场（画面另开一个小窗）
        {"who": "snail", "say": "慢慢来，不急"},         // 这句是配角说的
        {"do": "go_edge", "edge": "right"},             // 走到屏幕边（去送它）
        {"do": "npc_exit", "npc": "snail"},
        {"do": "idle", "say": "你选哪个？", "choices": [
          {"id": "tea", "label": "喝茶", "flag": "ch2_tea", "reply": "那我泡茶"},
          {"id": "walk", "label": "散步", "flag": "ch2_walk", "reply": "走吧，就一圈"}
        ]},
        {"do": "idle", "say": "茶还是热的", "if_flag": "ch2_tea"},   // 按你选的走
        {"do": "idle", "say": "风很舒服", "if_not_flag": "ch2_tea"},
        {"do": "hearts", "give": "paper_star"}          // 送你一件纪念物
      ]
    }

送你的纪念物（``give``）要在章节顶层的 ``items`` 里起名字，口袋里才显示得出来::

    "items": {"paper_star": {"emoji": "⭐", "zh": "纸星星", "en": "Paper star"}}

动作（``do``）：``idle``、``look_left`` / ``look_right``、``walk_left`` / ``walk_right``
（配 ``distance``）、``hop``、``hearts``、``go_edge``（配 ``edge``）、``npc_enter`` /
``npc_exit``（配 ``npc``），以及几个小动作 ``read``、``nod``、``hug``、``yawn``、
``sweep``、``stretch``、``listen``（侧着耳朵听，不说话）。选项最多三个，选哪个都不会
被记恨，之后它会记得你选过什么。

还有三样是给「一章连着讲好几天」用的：

- ``trigger.hours``：这一段只在一天里的某段时间开讲（``"16:00-21:00"``）。
  它说的是钟点，不是日历——晚装的人到了那个钟点照样看得到。
- ``trigger.min_level``：羁绊到了这一级才讲。
- ``recap``：这一段讲了什么的一句话。你没看完就跳过去了，下一段开讲前它先补这一句。

还有四个条件管的是「排不排得上」：

- ``trigger.after_beat``：看过这几段之后才排。每一章各排各的，要让它接着另一章的
  某一段讲（比如下一章的开头），靠它。写的片段得真的看过，没看过就一直等着；
  同时写了 ``gap_days`` 的话，离那几段里最晚看过的那段也要隔够天数。
- ``trigger.avoid_festival``：写 ``true`` 的话，有节日在档的那几天不排，让节日的话
  先说；节过了接着排，不会错过。
- ``trigger.characters`` / ``trigger.except_characters``：只给哪几只放、不给哪几只放
  （角色 id）。台词里点了别的角色的名、而那只自己也能当主角的时候用得上。

章末的 ``signal`` 是留着悬念的那几天它偶尔的小动作（只是画面，不说话）::

    "signal": {"after": "ch3_secret", "until": "ch4", "hours": "17:00-20:00"}

看过 ``after`` 那一段之后才有，看过以 ``until`` 开头的任何一段（下一章）之后就停。
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from deskling.behavior.festivals import in_day_window

log = logging.getLogger(__name__)

MOMENTS = ("startup", "return", "rest")
STEP_KINDS = (
    "idle",
    "look_left",
    "look_right",
    "walk_left",
    "walk_right",
    "hop",
    "hearts",
    "go_edge",
    "npc_enter",
    "npc_exit",
    "read",
    "nod",
    "hug",
    "yawn",
    "sweep",
    "stretch",
    "listen",
    "guard",
)
POSE_STEPS = (
    "read",
    "nod",
    "hug",
    "yawn",
    "sweep",
    "stretch",
    "listen",
    "guard",
)  # 只是画面上的姿势
EDGES = ("left", "right")
SPEAKERS = ("pet", "snail")  # 一句话谁说：桌宠，还是配角蜗牛
NPCS = ("snail",)  # 配角：现在只有蜗牛邮递员「慢慢」（画面在 ui/npc_window.py）
BUILT_IN_FLAGS = ("first_return",)  # 引擎自己会记的里程碑：剧情文件里可以引用，不用自己设置
MAX_CHOICES = 3  # 一段剧情里的选项最多三个（灯谜要三选一）：再多就是问卷，不是陪伴
MAX_RECAPS = 3  # 开讲前最多补几句前情
MAX_BEAT_STEPS = 60
DEFAULT_HOLD = 3.0  # 一步停多久：要盖过气泡显示一句台词的时间
MAX_LINE_LEN = 14  # 中文一句的上限；超了的不念，宁可少一句
MAX_LINE_EN_LEN = 40  # 英文一句的宽松上限

# 叙事红线：不卖惨、不愧疚、不情感绑架。写了这些词的台词，校验器（严格模式）会报出来
GUILT_WORDS = (
    "对不起",
    "抱歉",
    "怪我",
    "我的错",
    "我错了",
    "都是我",
    "没用",
    "讨厌我",
    "别丢下",
    "丢下我",
    "抛弃",
    "不要我",
    "离开我",
    "别走",
    "求你",
    "不乖",
    "失望",
    "好孤单",
    "没人要",
    "sorry",
    "my fault",
    "useless",
    "don't leave",
    "abandon",
)
HINT_WORDS = ("记得", "想", "要是", "下次")  # 章末钩子里常见的话；只给写作的人看，不参与校验


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


@dataclass(frozen=True)
class Item:
    """一件纪念物：右键菜单「口袋」里显示的图标和名字。"""

    id: str
    emoji: str = ""
    label_zh: str = ""
    label_en: str = ""

    def label(self, lang: str = "zh") -> str:
        if _is_en(lang) and self.label_en:
            return self.label_en
        return self.label_zh or self.id

    def pocket(self, lang: str = "zh") -> Tuple[str, str]:
        """(图标, 名字)。"""
        return self.emoji or "🎁", self.label(lang)


@dataclass(frozen=True)
class Choice:
    """剧情里的一个选项：选中后记下标记，并说一句对应的回应。没有惩罚。"""

    id: str
    label: str
    flag: str = ""
    reply: str = ""


@dataclass(frozen=True)
class Signal:
    """一段悬念留着的那几天，它偶尔会有的小动作（只是画面，不说话）：
    看过 ``after`` 那一段之后才有，看过以 ``until`` 开头的任何一段之后就停，
    而且只在一天里的 ``hours``（``"17:00-20:00"``）这段时间。"""

    after: str = ""
    until: str = ""
    hours: str = ""


@dataclass(frozen=True)
class Step:
    """一步：一个动作配一句台词，可选配角、纪念物、选项，以及这一步的条件。"""

    do: str = "idle"
    say: str = ""
    hold: float = DEFAULT_HOLD
    distance: int = 36  # walk_* 走多远（像素）
    npc: str = ""  # 配角 id（如 "snail"）
    give: str = ""  # 给主人的纪念物 id
    choices: Tuple[Choice, ...] = ()
    who: str = "pet"  # 这句话谁说：pet | snail
    edge: str = ""  # go_edge 走向哪一边：left | right
    if_flag: Tuple[str, ...] = ()  # 有其中任何一个标记才做这一步
    if_not_flag: Tuple[str, ...] = ()  # 有其中任何一个标记就跳过这一步


@dataclass(frozen=True)
class Beat:
    """一个剧情片段。"""

    id: str
    title: str
    steps: Tuple[Step, ...]
    moments: Tuple[str, ...] = MOMENTS  # 允许在哪些时刻开讲
    after_minutes: float = 0.0  # 陪着满这么多分钟（0 = 不管）
    after_days: int = 0  # 领养满这么多天（0 = 不管）
    gap_days: int = 0  # 离本章上一个片段至少隔这么多天（0 = 不管；写了 after_beat 见 _gap_ok）
    needs_flag: str = ""  # 需要的里程碑标记（"" = 不管）
    forbids_flag: str = ""  # 不能有的标记（用于互斥分支）
    festival: str = ""  # 仅在对应节日生效时触发（"" = 主线，不看日历）
    hours: str = ""  # 只在一天里的这段时间开讲（"" = 不管几点）
    min_level: int = 0  # 羁绊到了这一级才讲（0 = 不管）
    after_beat: Tuple[str, ...] = ()  # 看过这几段之后才排（可以是别的章里的片段）
    avoid_festival: bool = False  # 有节日在档的那几天不排：让节日的话先说
    characters: Tuple[str, ...] = ()  # 只给这几只放（角色 id；空 = 都放）
    except_characters: Tuple[str, ...] = ()  # 这几只不放（空 = 都放）
    recap: str = ""  # 这一段讲了什么的一句话：你跳过了它，下一段开讲前先补这一句

    def for_character(self, character: str) -> bool:
        """这一段给不给这只桌宠放。``characters`` / ``except_characters`` 都没写就都放；
        没说是谁（``character`` 是空的）也不按角色筛。"""
        if not character:
            return True
        if self.except_characters and character in self.except_characters:
            return False
        return not (self.characters and character not in self.characters)

    def due(
        self,
        moment: str,
        *,
        minutes: float,
        days: int,
        flags: Sequence[str],
        active_festivals: Sequence[str] = (),
        now: float = 0.0,
        level: int = 0,
        seen: Sequence[str] = (),
    ) -> bool:
        """此刻这个片段该不该放（除「与上一个片段隔几天」和「给不给这只桌宠放」
        之外的条件）。``hours`` 要看钟点，所以给了 ``now``（大于 0）才判；没给就当不限时间。
        ``seen`` 是已经看过的片段，``after_beat`` 要用。"""
        if moment not in self.moments:
            return False
        if self.hours and now and not in_day_window(now, self.hours):
            return False
        if self.min_level and level < self.min_level:
            return False
        if self.festival and self.festival not in active_festivals:
            return False
        if self.avoid_festival and active_festivals:
            return False  # 让节日的话先说
        if self.after_minutes and minutes + 1e-6 < self.after_minutes:
            return False
        if self.after_days and days < self.after_days:
            return False
        if self.forbids_flag and self.forbids_flag in flags:
            return False
        if self.needs_flag and self.needs_flag not in flags:
            return False
        return not any(bid not in seen for bid in self.after_beat)

    @property
    def seasonal(self) -> bool:
        """是不是节日篇的片段（只在节日的档期里排）。"""
        return bool(self.festival)


TOP_FIELDS = ("_说明", "id", "title", "items", "beats", "signal")  # 章节文件顶层认得的字段
BEAT_FIELDS = ("id", "title", "trigger", "scene", "recap")  # 一个片段认得的字段
ITEM_FIELDS = ("emoji", "zh", "en")


def _parse_items(raw: object) -> Dict[str, Item]:
    """``{"id": {"emoji", "zh", "en"}}`` → ``{id: Item}``。写坏的条目跳过。"""
    out: Dict[str, Item] = {}
    for key, value in raw.items() if isinstance(raw, Mapping) else ():
        if not isinstance(value, Mapping):
            continue
        iid = str(key).strip()
        if iid:
            out[iid] = Item(
                id=iid,
                emoji=str(value.get("emoji") or "").strip(),
                label_zh=str(value.get("zh") or "").strip(),
                label_en=str(value.get("en") or "").strip(),
            )
    return out


def _signal(raw: object) -> Optional[Signal]:
    if not isinstance(raw, Mapping):
        return None
    signal = Signal(
        after=str(raw.get("after") or "").strip(),
        until=str(raw.get("until") or "").strip(),
        hours=str(raw.get("hours") or "").strip(),
    )
    return signal if signal.after else None


@dataclass(frozen=True)
class Story:
    id: str
    title: str
    beats: Tuple[Beat, ...] = ()
    items: Mapping[str, Item] = field(default_factory=dict)  # 这一章送得出手的纪念物
    signal: Optional[Signal] = None  # 章末留着悬念的那几天，它偶尔的小动作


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


def _hours_ok(window: str) -> bool:
    """``"17:00-20:00"`` 这样的写法对不对（只看格式，不看现在几点）。"""
    try:
        start_raw, end_raw = str(window or "").split("-")
        start_h, start_m = (int(x) for x in start_raw.strip().split(":"))
        end_h, end_m = (int(x) for x in end_raw.strip().split(":"))
    except ValueError:
        return False
    return 0 <= start_h <= 23 and 0 <= end_h <= 23 and 0 <= start_m <= 59 and 0 <= end_m <= 59


def _flag_list(value: object) -> Tuple[str, ...]:
    """``"a"``、``["a", "b"]`` 都认，去重去空。别的东西当没写。"""
    if isinstance(value, str):
        items: Sequence[object] = [value]
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        return ()
    out: List[str] = []
    for item in items:
        text = str(item).strip() if isinstance(item, str) else ""
        if text and text not in out:
            out.append(text)
    return tuple(out)


def _limit(lang: str) -> int:
    return MAX_LINE_EN_LEN if _is_en(lang) else MAX_LINE_LEN


def _trim(text: str, lang: str, story_id: str, where: str) -> str:
    """太长的一句不念（宁可少一句），并记一条日志。"""
    if text and len(text) > _limit(lang):
        log.warning("剧情 %s 有一句太长（%d 字），这一句不念: %s", story_id, len(text), text)
        return ""
    return text


def _parse_choices(raw: object, lang: str, story_id: str, where: str) -> Tuple[Choice, ...]:
    choices: List[Choice] = []
    for rc in raw if isinstance(raw, list) else ():
        if not isinstance(rc, Mapping):
            continue
        cid = str(rc.get("id") or "").strip()
        label = _text(rc.get("label"), lang)
        if not cid or not label:
            continue
        reply = _text(rc.get("reply"), lang)
        if len(reply) > _limit(lang):
            reply = reply[: _limit(lang)]
        choices.append(
            Choice(id=cid, label=label, flag=str(rc.get("flag") or "").strip(), reply=reply)
        )
    if len(choices) > MAX_CHOICES:
        log.warning(
            "剧情 %s %s 有 %d 个选项，只留前 %d 个", story_id, where, len(choices), MAX_CHOICES
        )
        choices = choices[:MAX_CHOICES]
    return tuple(choices)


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
            say = _trim(_text(item.get("say"), lang), lang, story_id, f"beats[{raw['id']}]")
            who = str(item.get("who") or "pet").strip()
            if who not in SPEAKERS:
                who = "pet"
            edge = str(item.get("edge") or "").strip()
            if edge not in EDGES:
                edge = "right"
            npc = str(item.get("npc") or "").strip()
            if not npc and (kind in ("npc_enter", "npc_exit") or who == "snail"):
                npc = "snail"
            steps.append(
                Step(
                    do=kind,
                    say=say,
                    hold=max(1.0, _number(item.get("hold"), DEFAULT_HOLD)),
                    distance=int(_number(item.get("distance"), 36)),
                    npc=npc,
                    give=str(item.get("give") or "").strip(),
                    choices=_parse_choices(
                        item.get("choices"), lang, story_id, f"scene[{len(steps)}]"
                    ),
                    who=who,
                    edge=edge if kind == "go_edge" else "",
                    if_flag=_flag_list(item.get("if_flag")),
                    if_not_flag=_flag_list(item.get("if_not_flag")),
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
                gap_days=int(_number(trigger.get("gap_days"), 0.0)),
                needs_flag=str(trigger.get("needs_flag") or "").strip(),
                forbids_flag=str(trigger.get("forbids_flag") or "").strip(),
                festival=str(trigger.get("festival") or "").strip(),
                hours=str(trigger.get("hours") or "").strip(),
                min_level=int(_number(trigger.get("min_level"), 0.0)),
                after_beat=_flag_list(trigger.get("after_beat")),
                avoid_festival=trigger.get("avoid_festival") is True,
                characters=_flag_list(trigger.get("characters")),
                except_characters=_flag_list(trigger.get("except_characters")),
                recap=_trim(
                    _text(raw.get("recap"), lang), lang, story_id, f"beats[{raw['id']}].recap"
                ),
            )
        )
    if not beats:
        return None
    return Story(
        id=story_id,
        title=_text(data.get("title"), lang) or story_id,
        beats=tuple(beats),
        items=_parse_items(data.get("items")),
        signal=_signal(data.get("signal")),
    )


def _guilt_hits(text: str) -> List[str]:
    low = text.lower()
    return [word for word in GUILT_WORDS if word.lower() in low]


def validate_story(data: object, *, strict: bool = False) -> List[str]:
    """校验一份剧情 JSON，返回所有问题列表；空列表表示格式完全合法。

    ``strict`` 再多管几样：叙事红线（愧疚、卖惨的词）、一步里的废话字段、
    一个片段的句子数。内置的剧情按严格模式过，``make lint`` 里跑的
    ``scripts/story_check.py`` 就是它。
    """
    errors: List[str] = []
    if not isinstance(data, Mapping):
        return ["顶层必须是 JSON 对象"]
    if not str(data.get("id") or "").strip():
        errors.append("缺少章节 id")
    if strict:
        for key in data:
            if str(key) not in TOP_FIELDS:
                errors.append(f"顶层.{key}: 不认识的字段")
    items = data.get("items")
    if items is not None and not isinstance(items, Mapping):
        errors.append("items: 必须是对象（纪念物 id -> 图标和名字）")
    known_items: set = set()
    if isinstance(items, Mapping):
        for key, value in items.items():
            iid = str(key).strip()
            if not iid:
                errors.append("items: 纪念物的 id 不能是空的")
                continue
            known_items.add(iid)
            if not isinstance(value, Mapping):
                errors.append(f"items.{iid}: 必须是对象")
                continue
            # 名字只认 zh / en 两个字段：只写了图标的不算有名字（口袋里会显示成 id）
            named = any(
                isinstance(value.get(key), str) and value.get(key).strip() for key in ("zh", "en")
            )
            if not named:
                errors.append(f"items.{iid}: 缺少名字（zh 或 en）")
            if strict:
                for field_name in value:
                    if str(field_name) not in ITEM_FIELDS:
                        errors.append(f"items.{iid}.{field_name}: 不认识的字段")
    signal = data.get("signal")
    if signal is not None:
        if not isinstance(signal, Mapping):
            errors.append("signal: 必须是对象")
        else:
            for key, rule in (
                ("after", "要写看过哪一段之后才有"),
                ("until", "要写看过以什么开头的片段之后就停"),
                ("hours", '要写成 "17:00-20:00" 这样'),
            ):
                value = signal.get(key)
                if not isinstance(value, str) or not value.strip():
                    errors.append(f"signal.{key}: {rule}")
            for key in signal:
                if str(key) not in ("after", "until", "hours"):
                    errors.append(f"signal.{key}: 不认识的字段")
            hours = str(signal.get("hours") or "")
            if not _hours_ok(hours):
                errors.append(f'signal.hours: 写法不对（要写成 "17:00-20:00"）: {hours}')
    raw_beats = data.get("beats")
    if not isinstance(raw_beats, list) or not raw_beats:
        errors.append("beats 必须是非空数组")
        return errors
    seen_ids: set = set()
    story_label = str(data.get("id") or "").strip() or "章节"
    given: set = set()  # 这一章送出去的纪念物
    step_fields = {
        "do",
        "say",
        "hold",
        "distance",
        "npc",
        "give",
        "choices",
        "who",
        "edge",
        "if_flag",
        "if_not_flag",
    }
    trigger_fields = {
        "moments",
        "after_minutes",
        "after_days",
        "gap_days",
        "needs_flag",
        "forbids_flag",
        "festival",
        "hours",
        "min_level",
        "after_beat",
        "avoid_festival",
        "characters",
        "except_characters",
    }
    for bi, raw in enumerate(raw_beats):
        prefix = f"beats[{bi}]"
        if not isinstance(raw, Mapping):
            errors.append(f"{prefix}: 必须是对象")
            continue
        bid = str(raw.get("id") or "").strip()
        if not bid:
            errors.append(f"{prefix}: 缺少 id")
        elif bid in seen_ids:
            errors.append(f"{prefix}: 重复的片段 id '{bid}'")
        else:
            seen_ids.add(bid)
        if strict:
            for key in raw:
                if str(key) not in BEAT_FIELDS:
                    errors.append(f"{prefix}.{key}: 不认识的字段")
        recap_zh = _text(raw.get("recap"), "zh")
        if recap_zh and len(recap_zh) > MAX_LINE_LEN:
            errors.append(f"{prefix}.recap: 中文超过 {MAX_LINE_LEN} 字（{len(recap_zh)} 字）")
        recap_en = _text(raw.get("recap"), "en")
        if recap_en and len(recap_en) > MAX_LINE_EN_LEN:
            errors.append(f"{prefix}.recap: 英文超过 {MAX_LINE_EN_LEN} 个字符")
        trigger = raw.get("trigger")
        if trigger is not None:
            if not isinstance(trigger, Mapping):
                errors.append(f"{prefix}.trigger: 必须是对象")
            else:
                for key in trigger:
                    if str(key) not in trigger_fields:
                        errors.append(f"{prefix}.trigger.{key}: 不认识的字段")
                hours = str(trigger.get("hours") or "")
                if hours.strip() and not _hours_ok(hours):
                    errors.append(
                        f'{prefix}.trigger.hours: 写法不对（要写成 "16:00-21:00"）: {hours}'
                    )
                min_level = trigger.get("min_level")
                if min_level is not None and (
                    not isinstance(min_level, int) or isinstance(min_level, bool) or min_level < 0
                ):
                    errors.append(f"{prefix}.trigger.min_level: 必须是非负整数")
                for m in trigger.get("moments", ()) or ():
                    if str(m) not in MOMENTS:
                        errors.append(f"{prefix}.trigger.moments: 不认识的时刻 '{m}'")
                if "gap_days" in trigger:
                    gap = trigger.get("gap_days")
                    if not isinstance(gap, int) or isinstance(gap, bool) or gap < 0:
                        errors.append(f"{prefix}.trigger.gap_days: 必须是非负整数")
                for key in ("after_beat", "characters", "except_characters"):
                    value = trigger.get(key)
                    if value is not None and not _flag_list(value):
                        errors.append(f"{prefix}.trigger.{key}: 要写成字符串或字符串数组")
                if "avoid_festival" in trigger and not isinstance(
                    trigger.get("avoid_festival"), bool
                ):
                    errors.append(f"{prefix}.trigger.avoid_festival: 必须是 true 或 false")
                if (
                    str(trigger.get("festival") or "").strip()
                    and trigger.get("avoid_festival") is True
                ):
                    errors.append(
                        f"{prefix}.trigger: 又写 festival 又写 avoid_festival，这样永远轮不到"
                    )
        scene = raw.get("scene")
        if not isinstance(scene, list) or not scene:
            errors.append(f"{prefix}.scene: 必须是非空数组")
            continue
        if len(scene) > MAX_BEAT_STEPS:
            errors.append(f"{prefix}.scene: 一步数太多（{len(scene)}，上限 {MAX_BEAT_STEPS}）")
        spoken = 0
        for si, item in enumerate(scene):
            sp = f"{prefix}.scene[{si}]"
            if not isinstance(item, Mapping):
                errors.append(f"{sp}: 必须是对象")
                continue
            if strict:
                for key in item:
                    if str(key) not in step_fields:
                        errors.append(f"{sp}.{key}: 不认识的字段")
            kind = str(item.get("do") or "idle")
            if kind not in STEP_KINDS:
                errors.append(f"{sp}.do: 不认识的动作 '{kind}'")
            who = str(item.get("who") or "pet")
            if who not in SPEAKERS:
                errors.append(f"{sp}.who: 不认识的说话人 '{who}'")
            edge = str(item.get("edge") or "")
            if edge and edge not in EDGES:
                errors.append(f"{sp}.edge: 只能是 left 或 right")
            npc = str(item.get("npc") or "").strip()
            if kind in ("npc_enter", "npc_exit") and not npc:
                errors.append(f"{sp}.npc: 配角上场 / 退场要写 npc")
            if npc and npc not in NPCS:
                errors.append(f"{sp}.npc: 不认识的配角 '{npc}'")
            for key in ("if_flag", "if_not_flag"):
                value = item.get(key)
                if value is not None and not _flag_list(value):
                    errors.append(f"{sp}.{key}: 要写成字符串或字符串数组")
            give = str(item.get("give") or "").strip()
            if give:
                given.add(give)
            say_zh = _text(item.get("say"), "zh")
            if say_zh and len(say_zh) > MAX_LINE_LEN:
                errors.append(f"{sp}.say: 中文超过 {MAX_LINE_LEN} 字（{len(say_zh)} 字）")
            if say_zh:
                spoken += 1
            say_en = _text(item.get("say"), "en")
            if say_en and len(say_en) > MAX_LINE_EN_LEN:
                errors.append(f"{sp}.say: 英文超过 {MAX_LINE_EN_LEN} 个字符")
            raw_choices = item.get("choices")
            if raw_choices is not None:
                if not isinstance(raw_choices, list) or not raw_choices:
                    errors.append(f"{sp}.choices: 必须是非空数组")
                else:
                    spoken += 1  # 选了之后它会回一句
                    if len(raw_choices) > MAX_CHOICES:
                        errors.append(f"{sp}.choices: 最多 {MAX_CHOICES} 个选项")
                    for ci, rc in enumerate(raw_choices):
                        if not isinstance(rc, Mapping):
                            errors.append(f"{sp}.choices[{ci}]: 必须是对象")
                            continue
                        if not str(rc.get("id") or "").strip():
                            errors.append(f"{sp}.choices[{ci}]: 缺少 id")
                        if not _text(rc.get("label"), "zh"):
                            errors.append(f"{sp}.choices[{ci}]: 缺少 label")
                        reply_zh = _text(rc.get("reply"), "zh")
                        if reply_zh and len(reply_zh) > MAX_LINE_LEN:
                            errors.append(f"{sp}.choices[{ci}].reply: 超过 {MAX_LINE_LEN} 字")
                        if strict:
                            label_zh = _text(rc.get("label"), "zh")
                            for word in _guilt_hits(label_zh):
                                errors.append(
                                    f"{sp}.choices[{ci}].label: 叙事红线，不要出现「{word}」"
                                )
                            for word in _guilt_hits(reply_zh):
                                errors.append(
                                    f"{sp}.choices[{ci}].reply: 叙事红线，不要出现「{word}」"
                                )
            if strict and say_zh:
                for word in _guilt_hits(say_zh):
                    errors.append(f"{sp}.say: 叙事红线，不要出现「{word}」")
        if strict and spoken > 12:
            errors.append(f"{prefix}: 一段里说了 {spoken} 句，太长了（建议不超过 12 句）")
    # 纪念物要有名字，口袋里才显示得出来
    for iid in sorted(given - known_items):
        errors.append(f"{story_label}: 纪念物 '{iid}' 没有在 items 里起名字")
    return errors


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


def stamp_of(now: float) -> str:
    """本地时间的「年-月-日 时:分:秒」，存档里记「这一段是什么时候看的」。"""
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))
    except (ValueError, OverflowError, OSError):
        return ""


class StoryPlayer:
    """放剧情的人。它只管「什么时候放、放哪一段、放到第几步」；
    每一步落到桌宠身上（走、看、跳、说话）由 sim 执行。"""

    def __init__(self, stories: Sequence[Story], progress: Optional[Mapping] = None) -> None:
        self.stories: Tuple[Story, ...] = tuple(stories)
        self.seen: List[str] = []
        self.seen_at: Dict[str, str] = {}  # 片段 id -> 看过的时刻
        self.flags: Dict[str, float] = {}
        self.items: List[str] = []
        self.choices_made: Dict[str, str] = {}  # 片段 id -> 选了哪个
        self.skipped: List[str] = []  # 没看完就跳过的片段（下一段开讲前先补一句前情）
        self._playing: Optional[Beat] = None
        self._replay = False
        self._index = 0
        self._unstamped: Optional[Beat] = None  # 刚放完、还没记下时刻的那一段
        self.changed = False  # 进度变了，该存盘了
        self.load_progress(progress)

    # ------------------------------------------------------------ 进度
    def load_progress(self, progress: Optional[Mapping]) -> None:
        self.seen, self.flags, self.items = [], {}, []
        self.seen_at, self.choices_made, self.skipped = {}, {}, []
        if isinstance(progress, Mapping):
            raw_seen = progress.get("seen")
            if isinstance(raw_seen, (list, tuple)):
                self.seen = [str(x) for x in raw_seen if isinstance(x, str)]
            raw_skipped = progress.get("skipped")
            if isinstance(raw_skipped, (list, tuple)):
                self.skipped = [str(x) for x in raw_skipped if isinstance(x, str)]
            raw_flags = progress.get("flags")
            if isinstance(raw_flags, Mapping):
                for key, value in raw_flags.items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        self.flags[str(key)] = float(value)
            raw_items = progress.get("items")
            if isinstance(raw_items, (list, tuple)):
                self.items = [str(x) for x in raw_items if isinstance(x, str)]
            for target, key in ((self.seen_at, "seen_at"), (self.choices_made, "choices")):
                raw = progress.get(key)
                if isinstance(raw, Mapping):
                    for name, value in raw.items():
                        if isinstance(value, str) and value.strip():
                            target[str(name)] = value.strip()

    def progress(self) -> dict:
        out: dict = {"seen": list(self.seen), "flags": dict(sorted(self.flags.items()))}
        if self.items:
            out["items"] = list(self.items)
        if self.seen_at:
            out["seen_at"] = dict(sorted(self.seen_at.items()))
        if self.choices_made:
            out["choices"] = dict(sorted(self.choices_made.items()))
        if self.skipped:
            out["skipped"] = list(self.skipped)
        return out

    def has_progress(self) -> bool:
        return bool(self.seen or self.flags or self.items)

    def note_skipped(self, beat_id: str) -> None:
        """这一段没看完就过去了：记下来，下一段开讲前先补一句它讲了什么。"""
        if beat_id and beat_id not in self.skipped:
            self.skipped.append(beat_id)
            self.changed = True

    def note_replayed(self, beat_id: str) -> None:
        """你回看过了这一段：不用再给你补它的前情。"""
        if beat_id in self.skipped:
            self.skipped.remove(beat_id)
            self.changed = True

    def recap_for(self, beat: Beat) -> Tuple[str, ...]:
        """开讲这一段之前该补的几句前情：紧挨着它前面的那几段里，你没看完就跳过去的，
        各自的一句话（片段没写 recap 就不补）。

        只往回看到第一段你好好看完的为止：更早的早补过了，不再翻旧账；最多补
        ``MAX_RECAPS`` 句，免得下一段还没开讲先念一大段。补过之后由 ``note_recapped``
        把它们从存档里划掉。"""
        for story in self.stories:
            for index, prev in enumerate(story.beats):
                if prev.id != beat.id:
                    continue
                out: List[str] = []
                for earlier in reversed(story.beats[:index]):
                    if earlier.id not in self.skipped:
                        break
                    if earlier.recap:
                        out.append(earlier.recap)
                    if len(out) >= MAX_RECAPS:
                        break
                out.reverse()
                return tuple(out)
        return ()

    def note_recapped(self, beat: Beat) -> None:
        """这一段开讲前的几句前情补过了：它前面的旧账翻篇，不再补，也不留在存档里。
        （这一段自己要是也没看完，随后由 ``note_skipped`` 记上。）"""
        for story in self.stories:
            ids = [other.id for other in story.beats]
            if beat.id not in ids:
                continue
            settled = set(ids[: ids.index(beat.id) + 1])
            if any(old in settled for old in self.skipped):
                self.skipped = [old for old in self.skipped if old not in settled]
                self.changed = True
            return

    def grant_item(self, item_id: str) -> bool:
        """发一件纪念物；已经有了不重复发。"""
        item_id = str(item_id or "").strip()
        if not item_id or item_id in self.items:
            return False
        self.items.append(item_id)
        self.changed = True
        return True

    def find_item(self, item_id: str) -> Optional[Item]:
        """按 id 找一件纪念物（哪一章定义的都行）。"""
        for story in self.stories:
            item = story.items.get(str(item_id or "").strip())
            if item is not None:
                return item
        return None

    def keepsakes(self, lang: str = "zh") -> List[Tuple[str, str]]:
        """剧情里送你的纪念物，按拿到的先后：``[(图标, 名字), …]``。给右键菜单的「口袋」用。"""
        out: List[Tuple[str, str]] = []
        for item_id in self.items:
            item = self.find_item(item_id)
            out.append(item.pocket(lang) if item is not None else ("🎁", item_id))
        return out

    def choose(self, choice_id: str, now: float = 0.0) -> Optional[Choice]:
        """在当前步骤里选一个分支：记下标记和「你选了这个」，返回选中的 Choice。"""
        beat = self._playing
        if beat is None or not (0 <= self._index < len(beat.steps)):
            return None
        step = beat.steps[self._index]
        for ch in step.choices:
            if ch.id == choice_id:
                if ch.flag:
                    self.note(ch.flag, now)
                if self.choices_made.get(beat.id) != ch.id:
                    self.choices_made[beat.id] = ch.id
                    self.changed = True
                return ch
        return None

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

    @property
    def is_replay(self) -> bool:
        """正在放的是不是回看。回看不动进度，也不显示选项。"""
        return self._replay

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
    def _gap_ok(self, beats: Sequence[Beat], index: int, now: float) -> bool:
        """「离上一个片段至少隔几天」满足没有。上一个片段是什么时候看的没有记录
        （老存档）就不拦。

        片段写了 ``after_beat``（接在别的章后面）的话，隔的是那几段里最晚看过的那段：
        它说要想想，就真的隔上一天。"""
        beat = beats[index]
        if not beat.gap_days:
            return True
        if beat.after_beat:
            stamps = [self.seen_at.get(bid) for bid in beat.after_beat]
            return all(days_since(stamp, now) >= beat.gap_days for stamp in stamps if stamp)
        if index == 0:
            return True
        stamp = self.seen_at.get(beats[index - 1].id)
        if not stamp:
            return True
        return days_since(stamp, now) >= beat.gap_days

    def due(
        self,
        moment: str,
        *,
        minutes: float,
        days: int,
        active_festivals: Sequence[str] = (),
        now: float = 0.0,
        level: int = 0,
        character: str = "",
    ) -> Optional[Beat]:
        """此刻有没有该放的片段：按章节、按顺序，第一个没看过又满足条件的那一个。

        ``level`` 是现在的羁绊等级（片段可以写 ``min_level``），``now`` 现在几点
        （片段可以写只在黄昏讲），``character`` 是这只桌宠的角色 id（片段可以写
        只给哪几只放；不给就都不按角色筛）。

        主线片段没轮到，就挡住同一章后面的片段；被互斥标记跳过的、不是给这只
        桌宠写的、以及不在档期里的节日片段不挡——过完年回来，节日的故事让路，
        主线接着讲。
        """
        if self._playing is not None:
            return None
        for story in self.stories:
            beats = story.beats
            for index, beat in enumerate(beats):
                if beat.id in self.seen:
                    continue
                if beat.forbids_flag and beat.forbids_flag in self.flags:
                    continue  # 互斥分支：你已经走了另一条路
                if beat.seasonal and beat.festival not in active_festivals:
                    continue  # 不在节日的档期里：让路，不挡后面的
                if not beat.for_character(character):
                    continue  # 不是给这只桌宠写的：让路，不挡后面的
                if beat.due(
                    moment,
                    minutes=minutes,
                    days=days,
                    flags=list(self.flags),
                    active_festivals=active_festivals,
                    now=now,
                    level=level,
                    seen=self.seen,
                ) and self._gap_ok(beats, index, now):
                    return beat
                break
        return None

    @staticmethod
    def _in_waiting(signal: Optional[Signal], seen: Sequence[str]) -> bool:
        """这一章的等待期开始了吗、还没走完：看过留下悬念的那一段（``after``），
        下一章（``until`` 开头的任何一段）还没开讲。"""
        if signal is None or signal.after not in seen:
            return False
        return not any(seen_id.startswith(signal.until) for seen_id in seen if signal.until)

    def waiting(self) -> bool:
        """章末留着悬念的那几天（见 ``_in_waiting``）。只是画面上的事：它偶尔朝屏幕那边
        听一听、睡着时偶尔梦到那个剪影，都只在这几天里。"""
        return any(self._in_waiting(story.signal, self.seen) for story in self.stories)

    def signal_due(self, now: float) -> bool:
        """章末留着悬念的那几天：此刻它会不会偶尔朝屏幕那边听一听（只是画面）。
        看过 ``after`` 那一段才有，看过以 ``until`` 开头的任何一段就停。"""
        for story in self.stories:
            signal = story.signal
            if not self._in_waiting(signal, self.seen):
                continue
            if not signal.hours or in_day_window(now, signal.hours):
                return True
        return False

    # ------------------------------------------------------------ 放
    def begin(self, beat: Beat, replay: bool = False) -> None:
        self._playing, self._replay, self._index = beat, replay, -1
        self._unstamped: Optional[Beat] = None

    def next_step(self) -> Optional[Step]:
        """下一步；放完了返回 None，这一段算看过。

        它不知道现在几点，所以「是什么时候看的」由调用方随后 ``finish(now)`` 时补记。"""
        beat = self._playing
        if beat is None:
            return None
        self._index += 1
        if self._index < len(beat.steps):
            return beat.steps[self._index]
        self._unstamped = None if self._replay else beat
        self.finish()
        return None

    def finish(self, now: Optional[float] = None) -> None:
        """这一段到此为止（放完了，或者被跳过——两种都算看过，都不会再放）。
        ``now`` 给了的话，顺手记下是什么时候看的（排「隔几天再讲下一段」要用）；
        ``next_step`` 已经把这一段记成看过、只差时刻的时候，也在这一步补上。"""
        beat, self._playing = self._playing, None
        if beat is not None and not self._replay and beat.id not in self.seen:
            self.seen.append(beat.id)
            self.changed = True
            self._unstamped = beat
        pending = self._unstamped
        if pending is not None and now is not None:
            stamp = stamp_of(now)
            if stamp:
                self.seen_at[pending.id] = stamp
            self._unstamped = None
        self._replay = False

    def cancel(self) -> None:
        """这段先搁下，不算看过（专注开始、电脑睡了一觉回来）：以后还会排上。"""
        self._playing, self._replay, self._index = None, False, 0
        self._unstamped = None
