"""隐私中心的逻辑：它知道我什么，一目了然，想删就删。

三件事，都只在这台电脑上做，不联网：

- :func:`inventory`：把主目录里「关于用户的数据」一类一类点清楚——在哪、多大、
  几条、能不能删；
- :func:`export_data`：把这些数据写进用户选的文件夹，想删之前先留一份；
- :func:`delete_data`：按类别删，说好不动的原样不动。

类别只有一份名单（:data:`CATEGORIES`），界面、文档、测试都认它。``pet.json``
里的几样，类别 id 就是段名；对话历史是主目录下的 ``chat-history.json``；日志和
缓存在各自的文件夹里；``config.json`` 只盘点、永远不删（删配置不算「删隐私」）。

这个模块不依赖 Qt，也不动内存里的状态：删完之后 sim 里还留着的那一份
（记忆、羁绊……）得由调用方重置，不然下一次写盘又把它写回去。

它知道的到底是哪些，写在 ``docs/PRIVACY.md``，这里的实现要跟那份说明对得上。

一处破例：导出的「一览.md」要用阶段名、章节名这些只有 behavior 层知道的词，
所以 :func:`export_data` 在用到时才 import behavior 的几个纯模块（bond、story、
stats、memory、festivals），为的是导出里写的名字和界面上看到的完全一样。
按 ARCHITECTURE.md，core 本来不该依赖 behavior；这个模块哪天挪到 state/ 或
app 层，这几行 import 不用改。
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from deskling import APP_NAME, VERSION
from deskling.core import i18n, paths
from deskling.core.config import ENV_API_KEY

if TYPE_CHECKING:  # 只为类型标注：真去 import behavior 就成了 core 依赖 behavior
    from deskling.behavior.story import StoryPlayer

log = logging.getLogger(__name__)

ALL = "all"

CHAT_HISTORY_FILE = "chat-history.json"

# pet.json 里属于「关于用户的数据」的段，类别 id 就是段名。这里只管盘点和删，
# 不解释里面的内容（personality 是性格、collection 是它叼回来的小东西，各有自己的模块）
STATE_SECTIONS: Tuple[str, ...] = (
    "bond",
    "mood",
    "stats",
    "story",
    "respond",
    "memory",
    "festivals",
    "personality",
    "collection",
)

# 盘点的顺序，也是隐私中心里从上到下的顺序
CATEGORIES: Tuple[str, ...] = (*STATE_SECTIONS, "chat", "logs", "cache", "config")

# 只盘点、不可删的类别
KEEP: Tuple[str, ...] = ("config",)

# 日志和缓存在主目录的哪个文件夹里
_FOLDERS: Dict[str, str] = {"logs": paths.LOGS_DIR, "cache": paths.CACHE_DIR}

# 存档里哪几段数得出整数条数，条数藏在哪个键下面
_COUNTED: Dict[str, str] = {
    "stats": "days",
    "story": "seen",
    "respond": "seen_lines",
    "memory": "items",
    "collection": "items",
}

EXPORT_SUMMARY = "一览.md"
EXPORT_DATA = "数据.json"
EXPORT_README = "说明.txt"

# 字段名看着像密钥的，导出时一律清空。max_tokens 这种带复数的量不是密钥，放过去
_SECRET_KEY = re.compile(
    r"api[_-]?key|secret|token(?!s)|passw(?:or)?d|credential|access[_-]?key|private[_-]?key"
    r"|authorization",
    re.IGNORECASE,
)
# 自由文本里长得像密钥的串（OpenAI 那一族的写法），导出时换成 ***
_KEY_SHAPED = re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{16,}")
MASK = "***"


@dataclass(frozen=True)
class DataItem:
    """一类数据盘点出来的样子。

    ``bytes`` 是它占多少字节（尽量准：存档里的段按内容摊，文件夹递归求和）；
    ``count`` 是条数，数不出整数条数的类别（羁绊、心情、性格、配置）给 ``None``；
    ``where`` 是它在主目录里的位置，给程序看的（``pet.json#memory``、``logs/``），
    界面上的说明文字另走 i18n；``deletable`` 说它能不能在隐私中心里删。
    """

    id: str
    bytes: int
    count: Optional[int]
    where: str
    deletable: bool

    @property
    def empty(self) -> bool:
        """这儿现在有没有东西。"""
        return self.bytes <= 0


class DeleteError(OSError):
    """有类别没能删掉。

    删成了的在 ``deleted``，没删成的在 ``failed``（类别 -> 原因代码）。
    原因代码有三种：``corrupt``（存档读不出来，为了不弄坏它没有动）、
    ``io``（系统不让删）、``link``（那是个指到别处的链接，没有跟着去删）。
    """

    def __init__(self, deleted: Sequence[str], failed: Mapping[str, str]) -> None:
        super().__init__("; ".join(f"{cat}: {why}" for cat, why in failed.items()))
        self.deleted = list(deleted)
        self.failed = dict(failed)


# ---------------------------------------------------------------- 读文件


def _load_json(path: Path) -> Tuple[Optional[object], bool]:
    """读一个 JSON 文件，给 (内容, 文件在不在)。读不了、不是合法 JSON 都算内容是 None。

    不抛异常：盘点一个空的主目录、导出一份坏掉的存档，都不该因此失败。
    """
    if not os.path.lexists(str(path)):
        return None, False
    try:
        with open(str(path), encoding="utf-8") as f:
            return json.load(f), True
    except (OSError, ValueError):
        return None, True


def _read_json(path: Path) -> Optional[object]:
    """只关心内容的场合。"""
    return _load_json(path)[0]


def _mapping(value: object) -> Mapping:
    """不是对象的一律当空对象。"""
    return value if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence:
    """不是数组的一律当空的。"""
    return value if isinstance(value, (list, tuple)) else ()


def _int(value: object) -> int:
    """存档里该是整数的东西：不是数字算 0。"""
    if isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _number_text(value: float) -> str:
    """给人看的数字：整数不带小数点，其余留一位。"""
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}"


# ---------------------------------------------------------------- 盘点


def _entry_bytes(path: Path) -> int:
    """一个文件（或者一个链接本身）占多少字节。读不了算 0。"""
    try:
        return max(0, os.lstat(str(path)).st_size)
    except OSError:
        return 0


def _walk(top: Path) -> Iterator[Tuple[Path, bool]]:
    """由深到浅列出一个文件夹里的每一项：``(路径, 是不是文件夹)``。

    不跟着符号链接走（链接自己算一项，删的时候只删链接）；文件夹不存在就是空的。
    """
    try:
        with os.scandir(str(top)) as it:
            entries = sorted(it, key=lambda entry: entry.name)
    except OSError:
        return
    for entry in entries:
        try:
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            is_dir = False
        child = Path(entry.path)
        if is_dir:
            yield from _walk(child)
            yield child, True
        else:
            yield child, False


def _tree_stats(top: Path) -> Tuple[int, int]:
    """一个文件夹里的文件一共多少字节、有几个（递归，文件夹本身不算）。"""
    size = files = 0
    for path, is_dir in _walk(top):
        if not is_dir:
            size += _entry_bytes(path)
            files += 1
    return size, files


def _state_sizes(path: Path, state: Mapping) -> Dict[str, int]:
    """存档文件的大小按内容摊到每个顶层键上。

    缩进和括号也算在里头，所以各键相加差不多正好是文件大小；向下取整，
    保证不会报得比文件还大。
    """
    try:
        total_file = max(0, os.path.getsize(str(path)))
        weights = {
            str(key): len(
                json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            )
            for key, value in state.items()
        }
    except (OSError, TypeError, ValueError):
        return {}
    total = sum(weights.values())
    if total <= 0:
        return {}
    return {key: int(weight * total_file / total) for key, weight in weights.items()}


def _state_count(cat: str, section: object) -> Optional[int]:
    """存档里一段有几「条」。数不出整数条数的给 None；缺一段算 0。"""
    if cat in _COUNTED:
        value = _mapping(section).get(_COUNTED[cat])
        return len(value) if isinstance(value, (Mapping, list, tuple)) else 0
    if cat == "festivals":
        # 年货、红包、拜过年的日子……每一样都是一条记录，加起来
        return sum(
            len(value)
            for value in _mapping(section).values()
            if isinstance(value, (Mapping, list, tuple))
        )
    return None


def _chat_count(data: object) -> int:
    """对话历史一共几条消息。形状是 {角色 id: [消息, …]}；直接是一个数组的也认。"""
    if isinstance(data, Mapping):
        return sum(len(_sequence(value)) for value in data.values())
    return len(_sequence(data))


def inventory(home: Path) -> List[DataItem]:
    """把主目录里关于用户的数据一类一类点清楚，顺序同 :data:`CATEGORIES`。

    缺文件、空存档、坏掉的 JSON 都不抛异常：对应的类别算 0 条、0 字节。
    """
    home = Path(home)
    state_path = home / paths.STATE_FILE
    state = _mapping(_read_json(state_path))
    sizes = _state_sizes(state_path, state)

    items: List[DataItem] = []
    for cat in STATE_SECTIONS:
        items.append(
            DataItem(
                id=cat,
                bytes=sizes.get(cat, 0),
                count=_state_count(cat, state.get(cat)),
                where=f"{paths.STATE_FILE}#{cat}",
                deletable=True,
            )
        )

    chat_path = home / CHAT_HISTORY_FILE
    items.append(
        DataItem(
            id="chat",
            bytes=_entry_bytes(chat_path),
            count=_chat_count(_read_json(chat_path)),
            where=CHAT_HISTORY_FILE,
            deletable=True,
        )
    )

    for cat, folder in _FOLDERS.items():
        size, files = _tree_stats(home / folder)
        items.append(DataItem(id=cat, bytes=size, count=files, where=f"{folder}/", deletable=True))

    items.append(
        DataItem(
            id="config",
            bytes=_entry_bytes(home / paths.CONFIG_FILE),
            count=None,
            where=paths.CONFIG_FILE,
            deletable=False,
        )
    )
    return items


def human_size(num: int) -> str:
    """字节数写成给人看的短样子：``512 B``、``1.4 KB``、``23 KB``、``1.2 MB``。"""
    size = float(max(0, int(num)))
    if size < 1:
        return "0 B"
    for unit in ("B", "KB", "MB"):
        text = f"{size:.0f}" if size >= 9.95 else f"{size:.1f}"
        if float(text) < 1024:
            return f"{text} {unit}"
        size /= 1024
    return f"{size:.0f} GB"


def privacy_doc_path() -> Optional[Path]:
    """隐私说明（``docs/PRIVACY.md``）在哪；找不到给 None（比如没带文档的打包版）。"""
    from_repo = Path(paths.__file__).resolve().parents[3] / "docs" / "PRIVACY.md"
    for candidate in (paths.resource("PRIVACY.md"), from_repo):
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return None


# ---------------------------------------------------------------- 导出


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


# 导出文件里的文字：这是写给用户看的文件内容，不是界面文案，所以跟着导出时的
# 语言走，中英两份写在这里（和 companion_card.card_text 一个做法）。
_WORDS: Dict[str, Tuple[str, str]] = {
    "title": ("Deskling 的一览", "Deskling at a glance"),
    "exported_at": ("导出时间", "Exported"),
    "version": ("程序版本", "Version"),
    "only_here": (
        "这份汇总和旁边的「数据.json」「说明.txt」是 Deskling 写进这个文件夹的，没有发到任何地方。",
        "This summary, “数据.json” and “说明.txt” next to it were written into this folder "
        "by Deskling. Nothing was sent anywhere.",
    ),
    "corrupt": (
        "存档文件读不出来（不是合法的 JSON），这次的导出里没有它。",
        "The save file could not be read (not valid JSON), so it is not in this export.",
    ),
    "nothing_yet": ("它还没有记下任何东西。", "It has not written anything down yet."),
    "together": ("相伴", "Time together"),
    "adopted": ("领养于 {date}，到今天 {days} 天", "Adopted on {date}, {days} days ago"),
    "days_together": ("在一起 {n} 天（它陪着你的日子）", "{n} days together"),
    "hours": ("累计陪伴 {n} 小时", "{n} hours of company in total"),
    "interactions": ("互动 {n} 次", "{n} interactions"),
    "pomodoros": ("一起专注 {n} 个番茄钟", "{n} pomodoros together"),
    "stage": ("它的阶段：{name}（累计 {points} 点）", "Its stage: {name} ({points} points)"),
    "h_memories": ("它记住的事（{n} 条）", "What it remembers ({n})"),
    "noted": ("记下", "noted"),
    "h_chat": ("对话历史（{n} 条）", "Chat history ({n} messages)"),
    "chat_note": ("全文在「数据.json」里。", "The full text is in “数据.json”."),
    "h_stories": ("看过的剧情（{n} 段）", "Scenes it played for you ({n})"),
    "orphans": ("（找不到对应章节的片段：{ids}）", "(Scenes whose chapter is gone: {ids})"),
    "keepsakes": ("它送你的纪念物：{list}", "Keepsakes it gave you: {list}"),
    "h_collection": ("收藏", "Collection"),
    "picked": ("捡到的小东西：{list}", "Little things it picked up: {list}"),
    "festival": ("过节攒下的：{list}", "From festivals: {list}"),
    "h_personality": ("它的性格", "Its personality"),
    "kind_name": ("称呼", "Name"),
    "kind_todo": ("待办", "To-do"),
    "kind_preference": ("喜好", "Likes"),
    "kind_fact": ("其他", "Other"),
    "h_not_exported": ("没有导出的", "Not exported"),
    "not_exported": (
        "运行日志、合成叫声的缓存和台词：里面没有你的事，留在程序的主目录里。",
        "Logs, the synthesized-sound cache and lines: they say nothing about you and stay "
        "in the app's home folder.",
    ),
    "not_exported_key": (
        "config.json 里的 API Key：一律清空。",
        "The API key in config.json: always left empty.",
    ),
}

_README: Dict[str, str] = {
    "zh": """这是 Deskling 导出的数据

一只住在屏幕边缘的桌宠 Deskling，把它知道的关于你的事导出到了这个文件夹。
只存在这里，没有发到任何地方。

导出时间：{time}
程序版本：{version}

里面有什么

  一览.md    给人看的汇总：在一起多久、它记住的事、看过的剧情、收藏了什么。
  数据.json  原样的数据：存档（pet.json）的全部内容、对话历史（chat-history.json）
             的全文、配置（config.json）。配置里的 API Key 已经清空。
             运行日志、合成叫声的缓存和台词没有导出，里面没有你的事。

怎么用

  留底：把这个文件夹拷到别的地方。
  恢复：先退出 Deskling，把「数据.json」里 "pet.json" 下面的内容另存为 pet.json，
        放回程序的主目录。对话历史和配置同理，API Key 要重新填。
  不想要了：把这个文件夹删掉就行。

这个文件夹里有你告诉它的话，别随手发给别人。
""",
    "en": """Data exported by Deskling

Deskling, a little desk pet that lives at the edge of your screen, exported what it
knows about you into this folder. It lives only here; nothing was sent anywhere.

Exported: {time}
Version: {version}

What is inside

  一览.md    A summary for humans: time together, what it remembers, scenes played,
             what it has collected.
  数据.json  The raw data: the whole save file (pet.json), the full chat history
             (chat-history.json) and your settings (config.json). The API key in the
             settings has been cleared. Logs, the synthesized-sound cache and lines are
             not exported; they say nothing about you.

What to do with it

  Keep it: copy this folder somewhere else.
  Restore: quit Deskling first, then save what is under "pet.json" in 数据.json as
           pet.json in the app's home folder. Same for the chat history and the settings;
           enter the API key again.
  Done with it: delete this folder.

This folder holds things you told it. Think twice before sharing it.
""",
}


def _say(key: str, lang: str, **kw) -> str:
    zh, en = _WORDS[key]
    text = en if _is_en(lang) else zh
    return text.format(**kw) if kw else text


def _join(items: Sequence[str], lang: str) -> str:
    return ", ".join(items) if _is_en(lang) else "、".join(items)


def _punct(lang: str) -> Tuple[str, str, str]:
    """中文用全角冒号和圆括号，英文用半角的：``(冒号, 左括号, 右括号)``。"""
    return (": ", " (", ")") if _is_en(lang) else ("：", "（", "）")


def _stamp(now: float, pattern: str) -> str:
    try:
        return time.strftime(pattern, time.localtime(now))
    except (ValueError, OverflowError, OSError):
        return ""


def _mask_by_name(node: object) -> None:
    """把对象里字段名像密钥的字符串值就地清空，一层层都看。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and value and _SECRET_KEY.search(str(key)):
                node[key] = ""
            else:
                _mask_by_name(value)
    elif isinstance(node, list):
        for value in node:
            _mask_by_name(value)


def _secret_values(node: object, out: List[str]) -> None:
    """记下字段名像密钥的那些值，等会儿要在整份导出里按值找一遍。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and value and _SECRET_KEY.search(str(key)):
                out.append(value)
            else:
                _secret_values(value, out)
    elif isinstance(node, list):
        for value in node:
            _secret_values(value, out)


def _scrub_text(text: str, secrets: Sequence[str]) -> str:
    """一段文字里不让出现密钥：配置里那几个值原样出现就换掉，长得像密钥的也换掉。

    太短的值不按值找（「1234」这种在正常文字里太常见，按字段名清空已经管住了）。
    """
    for secret in secrets:
        if len(secret) >= 8:
            text = text.replace(secret, MASK)
    return _KEY_SHAPED.sub(MASK, text)


def _scrub(node: object, secrets: Sequence[str]) -> object:
    """对整份要写出去的数据过一遍 :func:`_scrub_text`。"""
    if isinstance(node, str):
        return _scrub_text(node, secrets)
    if isinstance(node, dict):
        return {key: _scrub(value, secrets) for key, value in node.items()}
    if isinstance(node, list):
        return [_scrub(value, secrets) for value in node]
    return node


def _companionship(state_raw: object, state_exists: bool, lang: str, now: float) -> str:
    """「相伴」那一节：在一起多久、互动多少、它的阶段。没有存档就说没有。"""
    if state_raw is None:
        text = _say("corrupt" if state_exists else "nothing_yet", lang)
        return f"{text}\n\n"

    from deskling.behavior import bond, story
    from deskling.behavior.stats import CompanionStats

    state = _mapping(state_raw)
    lines = [f"## {_say('together', lang)}", ""]
    adopted = str(state.get("adopted_at") or "").strip()[:19]
    if adopted:
        days = story.days_since(adopted, now)
        if days < 9999:
            lines.append("- " + _say("adopted", lang, date=adopted[:10], days=days))
    stats = CompanionStats.from_dict(state.get("stats"))
    lines.append("- " + _say("days_together", lang, n=stats.days_together()))
    lines.append("- " + _say("hours", lang, n=_number_text(stats.hours())))
    lines.append("- " + _say("interactions", lang, n=stats.interactions()))
    if stats.pomodoros():
        lines.append("- " + _say("pomodoros", lang, n=stats.pomodoros()))
    points = max(0, _int(_mapping(state.get("bond")).get("points")))
    name = bond.level_for(points).display_name(lang)
    lines.append("- " + _say("stage", lang, name=name, points=points))
    return "\n".join(lines) + "\n\n"


def _memories(state: Mapping, lang: str) -> str:
    """它记住的每一件事。"""
    from deskling.behavior.memory import MemoryStore

    items = MemoryStore.from_dict(state.get("memory")).items
    if not items:
        return ""
    colon, left, right = _punct(lang)
    lines = [f"## {_say('h_memories', lang, n=len(items))}", ""]
    for item in items:
        kind = _say("kind_" + item.kind, lang)
        date = _stamp(item.created_at, "%Y-%m-%d") if item.created_at > 0 else ""
        when = f"{left}{date} {_say('noted', lang)}{right}" if date else ""
        lines.append(f"- {kind}{colon}{item.content}{when}")
    return "\n".join(lines) + "\n\n"


def _chat_summary(chat_raw: object, lang: str) -> str:
    count = _chat_count(chat_raw)
    if not count:
        return ""
    return f"## {_say('h_chat', lang, n=count)}\n\n{_say('chat_note', lang)}\n\n"


def _story_player(state: Mapping, lang: str) -> StoryPlayer:
    """拿着存档里的剧情进度，对着现在的章节文件建一个播放器（只读进度，不推进）。"""
    from deskling.behavior.story import StoryPlayer, load_stories

    return StoryPlayer(load_stories(lang=lang), state.get("story"))


def _stories(state: Mapping, lang: str) -> str:
    """看过的剧情：哪一章的哪一段、哪天看的。"""
    player = _story_player(state, lang)
    en = _is_en(lang)
    _colon, left, right = _punct(lang)
    seen = set(player.seen)
    watched: List[str] = []
    known: set = set()
    for story in player.stories:
        for beat in story.beats:
            known.add(beat.id)
            if beat.id in seen:
                when = str(player.seen_at.get(beat.id, ""))[:10]
                title = (
                    f"{story.title} — {beat.title}" if en else f"《{story.title}》· {beat.title}"
                )
                watched.append(f"{title}{left}{when}{right}" if when else title)
    lost = seen - known
    if not watched and not lost:
        return ""
    lines = [f"## {_say('h_stories', lang, n=len(watched))}", ""]
    lines.extend(f"- {title}" for title in watched)
    if lost:
        lines.append("- " + _say("orphans", lang, ids=_join(sorted(lost), lang)))
    return "\n".join(lines) + "\n\n"


def _trinket(item_id: str, lang: str) -> str:
    """一件小东西的名字：认得就写「图标 名字」，认不得（或者那个模块不在）就写 id。"""
    try:
        from deskling.behavior.collection import find_trinket

        thing = find_trinket(item_id)
    except Exception:  # noqa: BLE001 - 别的功能的模块：它不在、它出错，都不该挡住导出
        return item_id
    if thing is None:
        return item_id
    return f"{thing.emoji} {thing.name(lang)}"


def _collection(home: Path, state: Mapping, lang: str) -> str:
    """收藏：剧情里送出的纪念物、捡到的小东西、过节攒下的年货和红包。"""
    from deskling.behavior.festivals import FestivalEngine

    _colon, left, right = _punct(lang)
    lines: List[str] = []
    keepsakes = [f"{emoji} {label}" for emoji, label in _story_player(state, lang).keepsakes(lang)]
    if keepsakes:
        lines.append("- " + _say("keepsakes", lang, list=_join(keepsakes, lang)))

    found: List[str] = []
    for item_id, when in sorted(
        _mapping(_mapping(state.get("collection")).get("items")).items(),
        key=lambda pair: str(pair[1]),
    ):
        day = str(when)[:10]
        name = _trinket(str(item_id), lang)
        found.append(f"{name}{left}{day}{right}" if day else name)
    if found:
        lines.append("- " + _say("picked", lang, list=_join(found, lang)))

    engine = FestivalEngine(home=home)
    engine.load_dict(state.get("festivals"))
    goods = [f"{emoji} {label}" for emoji, label in engine.pocket(lang)]
    if goods:
        lines.append("- " + _say("festival", lang, list=_join(goods, lang)))
    if not lines:
        return ""
    return "\n".join([f"## {_say('h_collection', lang)}", ""] + lines) + "\n\n"


# 性格的三根轴，每根轴两头各叫什么（和 behavior/personality.py 的 describe 对得上；
# 这里自己留一份小的，不去 import 它：别的功能不在或者出错，都不该挡住导出。
# 两边对不对得上，tests/test_privacy_center.py 里有测试看着）
_AXES: Dict[str, Tuple[str, str, str, str]] = {
    "clingy": ("黏人", "独立", "Clingy", "Independent"),
    "lively": ("活泼", "安静", "Lively", "Quiet"),
    "tsundere": ("傲娇", "直率", "Tsundere", "Direct"),
}
_CLEAR_AT = 0.08  # 偏过了这条线才看得出来，和那边是同一个数


def _personality(state: Mapping, lang: str) -> str:
    """性格：三根轴各偏了多少。正的朝前一个名字偏，负的朝后一个。"""
    en = _is_en(lang)
    lines: List[str] = []
    for key, value in _mapping(state.get("personality")).items():
        axis = _AXES.get(str(key))
        # 只写那三根轴；day 这种记账用的日子不写
        if axis is None or not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        amount = float(value)
        plus, minus = (axis[2], axis[3]) if en else (axis[0], axis[1])
        sign = "+" if amount > 0 else "−" if amount < 0 else ""
        text = f"{sign}{abs(amount):.2f}"
        if abs(amount) >= _CLEAR_AT:
            leaning = plus if amount > 0 else minus
            text += f" (leans {leaning.lower()})" if en else f"（偏{leaning}）"
        lines.append(f"- {plus} ↔ {minus}: {text}" if en else f"- {plus} ↔ {minus}：{text}")
    if not lines:
        return ""
    return "\n".join([f"## {_say('h_personality', lang)}", ""] + lines) + "\n\n"


def _summary_text(
    home: Path, state_raw: object, state_exists: bool, chat_raw: object, lang: str, now: float
) -> str:
    state = _mapping(state_raw)
    head = [
        f"# {_say('title', lang)}",
        "",
        f"{_say('exported_at', lang)}：{_stamp(now, '%Y-%m-%d %H:%M')}",
        f"{_say('version', lang)}：{VERSION}",
        "",
        _say("only_here", lang),
    ]
    foot = ["## " + _say("h_not_exported", lang), ""]
    foot.append("- " + _say("not_exported", lang))
    foot.append("- " + _say("not_exported_key", lang))
    blocks = (
        "\n".join(head) + "\n",
        _companionship(state_raw, state_exists, lang, now),
        _memories(state, lang),
        _chat_summary(chat_raw, lang),
        _stories(state, lang),
        _collection(home, state, lang),
        _personality(state, lang),
        "\n".join(foot) + "\n",
    )
    # 一节挨着一节，中间空一行；没有什么可写的节整个不出现
    return "\n\n".join(block.strip("\n") for block in blocks if block) + "\n"


def export_data(
    home: Path,
    dest: Path,
    *,
    lang: Optional[str] = None,
    now: Optional[float] = None,
) -> Path:
    """把主目录里关于用户的数据导出到 ``dest``（没有这个文件夹就建一个）。

    写三个文件：``一览.md``（给人看的汇总：在一起几天、陪了几小时、互动几次、
    它的阶段、记住的每一件事、看过的剧情、收藏、对话几条——有什么写什么）、
    ``数据.json``（存档的全部内容、对话历史全文、配置）、``说明.txt``。
    **API Key 不导出**：配置里的清空，别处出现的（比如你曾经在对话里打过）也换掉。

    只在本机上写文件，不联网；三个文件都是先写临时文件再换名，不会留下写了一半
    的；``dest`` 里已经有同名文件的，一个都不覆盖，直接抛 :class:`FileExistsError`
    ——导出是为了留底，不能反过来把上一份底稿冲掉。

    目标建不出来、写不进去，抛 ``OSError``。返回 ``一览.md`` 的路径。
    """
    home, dest = Path(home), Path(dest)
    lang = lang or i18n.language()
    now = time.time() if now is None else float(now)

    state_raw, state_exists = _load_json(home / paths.STATE_FILE)
    chat_raw, chat_exists = _load_json(home / CHAT_HISTORY_FILE)
    config_raw, config_exists = _load_json(home / paths.CONFIG_FILE)

    # 先把密钥的值记下来（等会儿按值在整份导出里找），再把配置里的清空
    secrets: List[str] = []
    _secret_values(config_raw, secrets)
    env_key = os.environ.get(ENV_API_KEY, "")
    if env_key:
        secrets.append(env_key)
    _mask_by_name(config_raw)

    payload = {
        "_程序": APP_NAME,
        "_版本": VERSION,
        "_导出时间": _stamp(now, "%Y-%m-%d %H:%M:%S"),
        paths.STATE_FILE: _exported(state_raw, state_exists),
        CHAT_HISTORY_FILE: _exported(chat_raw, chat_exists),
        paths.CONFIG_FILE: _exported(config_raw, config_exists),
    }
    text = _scrub(payload, secrets)
    files = (
        (EXPORT_SUMMARY, _summary_text(home, state_raw, state_exists, chat_raw, lang, now)),
        (EXPORT_DATA, json.dumps(text, ensure_ascii=False, indent=2) + "\n"),
        (
            EXPORT_README,
            _README["en" if _is_en(lang) else "zh"].format(
                time=_stamp(now, "%Y-%m-%d %H:%M:%S"), version=VERSION
            ),
        ),
    )
    # 写出去的每一个字都过一遍：密钥不管出现在哪儿（比如你曾经在对话里打过）都不留
    _write_export(dest, [(name, _scrub_text(body, secrets)) for name, body in files])
    return dest / EXPORT_SUMMARY


def _exported(raw: object, exists: bool) -> object:
    """导出里怎么记一个文件：读不出来的记 ``null``（并在一览里说明），还没有的记
    空对象——程序读到的本来就是「什么都没有」。"""
    if raw is not None:
        return raw
    return None if exists else {}


def _write_text(tmp: Path, text: str) -> None:
    """写一个临时文件：只让本人读（权限 0600），换名之后导出件也是私密的。"""
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_TRUNC
        | getattr(os, "O_BINARY", 0)  # Windows：换行原样写出去
        | getattr(os, "O_NOFOLLOW", 0)
    )
    fd = os.open(str(tmp), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _discard(path: Path) -> None:
    """删一个临时文件；已经不在了就算了。"""
    with contextlib.suppress(OSError):
        os.unlink(str(path))


def _write_export(dest: Path, files: Sequence[Tuple[str, str]]) -> None:
    """把几个文件写进 ``dest``：先全部写成 ``<名字>.tmp``，再逐个换名。

    中途出错的，已经换上名字的也撤掉，不在那儿留半份导出。
    """
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise OSError(f"建不出导出的文件夹：{e.strerror or e}") from e
    plan = [(dest / (name + ".tmp"), dest / name, text) for name, text in files]
    for _tmp, final, _text in plan:
        if final.exists() or final.is_symlink():
            raise FileExistsError(errno.EEXIST, "那里已经有同名的文件", str(final))
    written: List[Path] = []
    placed: List[Path] = []
    try:
        for tmp, _final, text in plan:
            _write_text(tmp, text)
            written.append(tmp)
        for tmp, final, _text in plan:
            os.replace(str(tmp), str(final))
            placed.append(final)
    except OSError:
        for path in placed:
            _discard(path)
        raise
    finally:
        for tmp in written:
            _discard(tmp)


# ---------------------------------------------------------------- 删除


def _wanted(category_ids: Iterable[str]) -> List[str]:
    """把调用方给的类别整理成一份按 :data:`CATEGORIES` 排好序的名单。

    ``"all"`` 是除 ``config`` 外的全部；不认识的、不可删的，直接忽略。
    """
    if isinstance(category_ids, str):
        category_ids = (category_ids,)
    ids = {str(cat).strip() for cat in category_ids}
    if ALL in ids:
        return [cat for cat in CATEGORIES if cat not in KEEP]
    return [cat for cat in CATEGORIES if cat in ids and cat not in KEEP]


def _atomic_write_json(path: Path, data: Mapping) -> None:
    """原子写回一个 JSON 文件，约定照 ``StateStore.save``：先写同目录的 ``<名字>.tmp``
    （存档就是 ``pet.tmp``），再换名；格式也一样（缩进 2、不转义中文、末尾一个换行）。
    """
    tmp = path.with_suffix(".tmp")
    try:
        with open(str(tmp), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(str(tmp), str(path))
    except OSError:
        _discard(tmp)
        raise


def _delete_sections(path: Path, sections: Sequence[str]) -> Tuple[List[str], Dict[str, str]]:
    """删掉存档里的几段，别的段和顶层字段（角色、形态、领养时间……）原样保留。

    存档读不出来（不在了除外）就一段都不动：拿不准里面是什么的时候，不去覆盖它。
    """
    data, exists = _load_json(path)
    if not exists:
        return [], {}
    if not isinstance(data, dict):
        return [], dict.fromkeys(sections, "corrupt")
    victims = [cat for cat in sections if cat in data]
    if not victims:
        return [], {}
    for cat in victims:
        data.pop(cat)
    try:
        _atomic_write_json(path, data)
    except OSError:
        return [], dict.fromkeys(victims, "io")
    return victims, {}


def _delete_file(path: Path, cat: str, deleted: List[str], failed: Dict[str, str]) -> None:
    if not os.path.lexists(str(path)):
        return
    try:
        path.unlink()
    except FileNotFoundError:
        return
    except OSError:
        failed[cat] = "io"
        return
    deleted.append(cat)


def _empty_dir(top: Path, cat: str, deleted: List[str], failed: Dict[str, str]) -> None:
    """拿走一个文件夹里的文件（一层层都看），文件夹自己和子文件夹的壳都留着。

    那个文件夹自己是个链接的话不动它：不知道它指到哪儿去，不跟着去删外面的东西。
    """
    if not os.path.lexists(str(top)):
        return
    if os.path.islink(str(top)):
        failed[cat] = "link"
        return
    if not os.path.isdir(str(top)):
        failed[cat] = "io"
        return
    touched = False
    for path, is_dir in _walk(top):
        if is_dir:
            continue
        try:
            os.unlink(str(path))
            touched = True
        except FileNotFoundError:
            continue
        except OSError:
            failed[cat] = "io"
    if touched:
        deleted.append(cat)


def delete_data(home: Path, category_ids: Iterable[str]) -> List[str]:
    """按类别删掉主目录里的数据，返回**真的删掉了东西**的类别。

    ``category_ids`` 里给 ``"all"`` 就是除 ``config`` 外的全部；``config`` 和不认识的
    id 直接忽略。各类别的做法：

    - ``pet.json`` 里的段：读出来、删掉这几段、再原子写回。别的段和顶层字段原样
      保留，角色、形态、领养时间都不受影响；
    - ``chat``：删掉整个文件；
    - ``logs``、``cache``：拿走文件夹里的文件，文件夹（连同子文件夹）都留着。

    本来就不在的类别不算失败，也不出现在返回值里。有一类没删成不会拦着别的：
    能删的都删，最后抛 :class:`DeleteError`（里面记着哪些删成了、哪些没删成、
    为什么）。**存档读不出来的时候不覆盖它**（哪怕是为了删掉别的好删的段），
    整个存档都原样留着。
    """
    home = Path(home)
    wanted = _wanted(category_ids)
    deleted: List[str] = []
    failed: Dict[str, str] = {}

    sections = [cat for cat in wanted if cat in STATE_SECTIONS]
    if sections:
        gone, bad = _delete_sections(home / paths.STATE_FILE, sections)
        deleted.extend(gone)
        failed.update(bad)

    if "chat" in wanted:
        _delete_file(home / CHAT_HISTORY_FILE, "chat", deleted, failed)
    for cat, folder in _FOLDERS.items():
        if cat in wanted:
            _empty_dir(home / folder, cat, deleted, failed)

    if failed:
        raise DeleteError(deleted, failed)
    return deleted
