"""心意卡：情人节那天它递给你的一张小卡片。

卡上的每一行都从本地的记录里来——领养那天、陪伴统计、它记住的事。记录里没有的
就不写，不编；也不说酸话，它只是把一起待过的日子念一遍。有没有对象都一样收到。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable, Optional, Tuple

NIGHT_MIN_SEC = 1800.0  # 深夜（22 点到次日 5 点）陪满这么多秒，才算「一起熬过一个夜」
MEMORY_MAX_ZH = 18  # 卡片窄，记得的事只抄前这么多字（英文按 44 个字母算）
MEMORY_MAX_EN = 44
MONTHS_EN = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


@dataclass(frozen=True)
class NoteCard:
    """一张写好的卡。``to`` 是写给谁（不知道名字就是空串）。"""

    title: str
    to: str
    lines: Tuple[str, ...]
    closing: str
    sign: str
    draft: str = ""  # 替你起草的那句话（可以直接复制去发）；空是没有草稿


def _en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def _adopted(adopted_at: Any) -> Optional[date]:
    """领养那天的日期（存档里写的是 ISO 格式；也可能是时间戳）。认不出返回 None。"""
    text = str(adopted_at or "").strip()
    try:
        num = float(text)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        num = None
    if num is not None:
        # 纯数字只能是时间戳，不能先拿去试日期：3.11 起 date.fromisoformat("1798102800")
        # 能读出一个 1798 年的日期来。
        if not -1e12 < num < 1e12:
            return None
        lt = time.localtime(num)
        return date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _meeting_line(now: float, adopted_at: Any, en: bool) -> str:
    forgot = "I forgot to note down the day we met" if en else "哪天见的第一面，我忘了记账"
    met = _adopted(adopted_at)
    if met is None:
        return forgot
    lt = time.localtime(now)
    today = date(lt.tm_year, lt.tm_mon, lt.tm_mday)
    days = (today - met).days  # 按日历日算，不经过时钟
    if days < 0:
        return forgot  # 日期在将来：系统时间被往回调过，不说胡话
    if days == 0:
        return "Today counts as day one" if en else "今天算我们认识的第一天"
    if days == 1:
        return "We met yesterday. Feels longer" if en else "我们是昨天见的面，像认识了很久"
    same_year = met.year == today.year
    if en:
        when = f"{MONTHS_EN[met.month - 1]} {met.day}"
        return f"We first met on {when}" if same_year else f"We first met on {when}, {met.year}"
    when = f"{met.month}月{met.day}日"
    return f"我们是 {when} 见的第一面" if same_year else f"我们是 {met.year}年{when} 见的第一面"


def _nights_line(stats: Any, en: bool) -> str:
    days = getattr(stats, "days", {}) or {}
    nights = sum(
        1 for d in days.values() if float(getattr(d, "night", 0.0) or 0.0) >= NIGHT_MIN_SEC
    )
    if not nights:
        return "You hardly stay up late. Good" if en else "你基本不熬夜，这点很好"
    if en:
        return f"{nights} late night{'s' if nights != 1 else ''} together"
    return f"一起熬过 {nights} 个夜"


def _clip(text: str, en: bool) -> str:
    text = " ".join(str(text or "").split())
    limit = MEMORY_MAX_EN if en else MEMORY_MAX_ZH
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _count(stats: Any, name: str) -> int:
    """从陪伴统计里取一个数。统计不是那个东西、或者取不出来，就是 0。"""
    try:
        return int(max(0, int(getattr(stats, name)())))
    except (AttributeError, TypeError, ValueError):
        return 0


def _small_thing_line(stats: Any, memories: Iterable[Any], en: bool) -> str:
    """它记得的一件小事：先挑你告诉过它的偏好，其次是要办的事，再次是别的；
    都没有就从陪伴统计里挑一样说得出口的。"""
    try:
        candidates = [it for it in (memories or ()) if getattr(it, "kind", "") != "name"]
    except TypeError:  # 给进来的东西不能一条条看：就当它什么都没记住
        candidates = []
    items = [it for it in candidates if str(getattr(it, "content", "") or "").strip()]
    for kind in ("preference", "todo", "fact"):
        hit = next((it for it in items if it.kind == kind), None)
        if hit is not None:
            content = _clip(hit.content, en)
            return f"I still remember: {content}" if en else f"我还记得：{content}"
    pomodoros = _count(stats, "pomodoros")
    if pomodoros:
        return (
            f"We focused through {pomodoros} pomodoro{'s' if pomodoros != 1 else ''}"
            if en
            else f"陪你专注了 {pomodoros} 个番茄钟"
        )
    pats = sum(int(getattr(d, "pats", 0) or 0) for d in (getattr(stats, "days", {}) or {}).values())
    if pats:
        return f"{pats} pats. Not one wasted" if en else f"被你摸了 {pats} 下，都没白摸"
    days = _count(stats, "days_together")
    if days > 1:
        return f"{days} days together, as of today" if en else f"到今天，在一起 {days} 天了"
    return "First note: you got this card" if en else "先记一笔：你收到了这张卡"


def valentine_card(
    now: float,
    lang: str = "zh",
    *,
    pet_name: str = "",
    owner_name: str = "",
    adopted_at: Any = None,
    stats: Any = None,
    memories: Iterable[Any] = (),
) -> NoteCard:
    """情人节的心意卡。``adopted_at`` 是存档里的领养时间，``stats`` 是陪伴统计
    （``CompanionStats``），``memories`` 是它记住的事（``MemoryItem``）。
    ``owner_name`` 是你告诉过它的称呼，不知道就留空。"""
    en = _en(lang)
    return NoteCard(
        title="Feb 14, written to you" if en else "二月十四，写给你",
        to=str(owner_name or "").strip(),
        lines=(
            _meeting_line(now, adopted_at, en),
            _nights_line(stats, en),
            _small_thing_line(stats, memories, en),
        ),
        closing="No flowers. I'm at the edge of your screen" if en else "花就不送了，我在屏幕边上",
        sign=str(pet_name or "").strip(),
    )


def labor_card(now: float, lang: str = "zh", *, pet_name: str = "") -> NoteCard:
    """劳动节的奖章卡片：和奖章一起递给你的那张，可以存成图片。

    卡上不提你做了多少活儿——奖章是发给「今天也在」的人的，不是发给「干得多」的。
    收信人没写：奖章发给谁，你自己说了算。
    """
    en = _en(lang)
    return NoteCard(
        title="May Day" if en else "五月一日",
        to="",
        lines=(
            "A diligence medal, awarded to you" if en else "这枚勤劳奖章，发给你",
            "For being here, today too" if en else "理由是：今天你也在",
        ),
        closing="I'm off duty today. You do you" if en else "我去躺了，你随意",
        sign=str(pet_name or "").strip(),
    )


def mothers_day_card(now: float, lang: str = "zh", *, pet_name: str = "") -> NoteCard:
    """母亲节的感恩卡：它替你起草的一句话，发给在意的人——妈妈、朋友，谁都想。

    不预设家庭结构：卡上不写「妈」，写给谁、发不发，你自己说了算。草稿可以照着
    发（``draft``，复制走就能用），也可以自己写。提前一天和正日子各一句：前一天的
    是问候，正日子是想念。
    """
    en = _en(lang)
    eve = time.localtime(now).tm_mday < 9  # 档期是 05-08 起两天，08 是前一天
    draft = (
        ("It's been a while — how have you been?" if en else "好久没说话了，最近还好吗")
        if eve
        else ("Just thinking of you. That's all" if en else "没别的，就是想你了")
    )
    quoted = f"“{draft}”" if en else f"「{draft}」"
    return NoteCard(
        title="Mother's Day" if en else "母亲节",
        to="",
        lines=(
            "A draft, written for you" if en else "替你起好了一句草稿",
            quoted,
            "Send it as is, or write your own" if en else "照着发，或者自己写",
        ),
        closing="No rush. Whenever you're ready" if en else "不急，想到了就发",
        sign=str(pet_name or "").strip(),
        draft=draft,
    )


def wellbeing_card(now: float, lang: str = "zh", *, pet_name: str = "") -> NoteCard:
    """525「我爱我」的心意卡：替你写下一件今天可以做的小事。

    不劝、不许诺，也不提你哪里辛苦——只是提醒：爱自己是一件一件具体的小事，
    倒杯水、开个窗都算。做不做、什么时候做，你自己说了算。
    """
    en = _en(lang)
    return NoteCard(
        title="May 25" if en else "五月二十五",
        to="",
        lines=(
            "One small thing, just for you today" if en else "今天为自己做一件小事",
            "Some water, an open window, a short walk" if en else "倒杯水，开个窗，走一走",
            "All of them count" if en else "都算数",
        ),
        closing="No rush. Whenever you like" if en else "不急，想到了再做",
        sign=str(pet_name or "").strip(),
    )
