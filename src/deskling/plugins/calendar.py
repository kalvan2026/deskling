"""日历伴侣：读你填的日历文件（ICS），开会前提醒一句，开会时安静。

你把日历导出成 ICS 文件（几乎每个日历应用都能导），路径一行一行填进设置——
填路径就是授权：一个路径都不填，它一行代码都不跑。只读，不写，不上传；
会议标题不出插件（答话也不带，怕气泡上露出你不想要的字），提醒和免打扰
只看时刻。

日历文件的「会」分两种：写死时刻的一次会，和按规则重复的会（每周例会那种）。
重复的规则认最常用的几样（每天、每周几、每几个月、每几年，带间隔、次数、
截止、单次取消）；认不全的规则不硬猜，只算开始那一次——宁可少提醒，不提醒错。

时间落对是硬要求（验收项）：UTC（结尾带 Z）、带时区名（TZID）、本地时刻、
全天（VALUE=DATE）四种写法都读，答「下一场几点」时按这台机器的时区说。

和宿主的约定照旧：``poll``（它自己的线程）里读文件、算窗口、攒好「忙不忙」
和「下一场是什么时候」，``answer``（界面线程）只报现成的，必须立刻返回。
"""

from __future__ import annotations

import contextlib
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from deskling.core import i18n
from deskling.plugins.base import (
    ACTIVE,
    LINES,
    PERM_FILES,
    SETUP,
    UNAVAILABLE,
    Integration,
    Setting,
)

ID = "calendar"

POLL_SEC = 30.0  # 半分钟看一眼日历：会议以分钟计，再慢就错过提醒了
REMIND_BEFORE_SEC = 300.0  # 开会前五分钟提醒（卡上写的）
FACT_TTL = 120.0  # 忙不忙这条事实作数四拍：偶尔一拍慢了也不断档
LOOKBACK_SEC = 12 * 3600.0  # 往前看这么多：正在进行的会也要算「忙」
LOOKAHEAD_SEC = 31 * 24 * 3600.0  # 往后看这么多：「下一场」一个月内总有
RULE_ATTEMPTS_MAX = 5000  # 一条重复规则最多试这么多次：十几年前的每日例会也到头了


class CalendarReadError(Exception):
    """日历文件读不了：挪走了、删掉了、没有权限。"""


# ---------------------------------------------------------------- 时刻的四种写法

_DATE = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})(Z)?)?$")
_DURATION = re.compile(r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def _read_datetime(value: str, params: Dict[str, str]) -> Optional[datetime]:
    """一个 DTSTART/DTEND/EXDATE 的值，按 ICS 的规矩读成带时区的时刻。

    结尾 ``Z`` 是 UTC；``TZID=…`` 按那个时区（名字不认识就当本地时刻——认不出
    时区提醒错比不提醒糟，大多数陌生的 TZID 其实就是本地的另一个写法）；
    ``VALUE=DATE`` 是全天，落在当天零点；裸写就是本地时刻。读不懂返回 None。
    """
    match = _DATE.match(str(value).strip())
    if match is None:
        return None
    year, month, day, hour, minute, second, zulu = match.groups()
    if params.get("VALUE") == "DATE" or (hour is None):
        hour = hour or "0"
        minute = minute or "0"
        second = second or "0"
        return datetime(
            int(year), int(month), int(day), int(hour), int(minute), int(second)
        ).astimezone()
    try:
        moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
    except ValueError:
        return None
    if zulu:
        return moment.replace(tzinfo=timezone.utc)
    tzid = str(params.get("TZID") or "")
    if tzid:
        try:
            return moment.replace(tzinfo=ZoneInfo(tzid))
        except Exception:  # noqa: BLE001 - 时区名字不认识：当本地时刻
            return moment.astimezone()
    return moment.astimezone()


def _read_duration(value: str) -> Optional[timedelta]:
    """DURATION:PT1H30M 这样的时长。读不懂返回 None。"""
    match = _DURATION.match(str(value).strip())
    if match is None:
        return None
    sign, weeks, days, hours, minutes, seconds = match.groups()
    total = timedelta(
        weeks=int(weeks or 0),
        days=int(days or 0),
        hours=int(hours or 0),
        minutes=int(minutes or 0),
        seconds=int(seconds or 0),
    )
    return -total if sign == "-" else total


def _split_property(line: str) -> Optional[Tuple[str, Dict[str, str], str]]:
    """一行属性拆成（名字，参数，值）：``DTSTART;TZID=X:20270409T140000``。
    不是属性行（没有冒号）返回 None。"""
    head, sep, value = str(line).partition(":")
    if not sep:
        return None
    pieces = head.split(";")
    name = pieces[0].strip().upper()
    params: Dict[str, str] = {}
    for piece in pieces[1:]:
        key, _, val = piece.partition("=")
        params[key.strip().upper()] = val.strip()
    return name, params, value


def unfold_lines(lines: List[str]) -> List[str]:
    """把折行的 ICS 拼回一行：续行以空格或 tab 开头，剥掉第一个字符接上去（RFC 5545）。"""
    out: List[str] = []
    for line in lines:
        if line[:1] in (" ", "\t") and out:
            out[-1] = out[-1] + line[1:]
        else:
            out.append(line)
    return out


# ---------------------------------------------------------------- 事件


@dataclass(frozen=True)
class VEvent:
    """一个会：标题只是给它自己的，出门的只有时刻。"""

    title: str
    start: datetime
    end: datetime
    rule: str = ""  # RRULE 的原样内容，空着是只此一次
    exdates: Tuple[datetime, ...] = ()  # 单次取消的时刻列表


def parse_ics(text: str) -> List[VEvent]:
    """一个日历文件里的全部会。读不懂时刻的跳过，别的照读。"""
    events: List[VEvent] = []
    in_event = False
    depth = 0  # VEVENT 里嵌着 VALARM 这类子组件：子组件里的行不算数
    props: Dict[str, Tuple[Dict[str, str], str]] = {}
    exdates: List[datetime] = []
    for line in unfold_lines(str(text).splitlines()):
        stripped = line.strip()
        upper = stripped.upper()
        if upper == "BEGIN:VEVENT":
            in_event, depth, props, exdates = True, 0, {}, []
            continue
        if upper == "END:VEVENT":
            if in_event:
                event = _build_event(props, exdates)
                if event is not None:
                    events.append(event)
            in_event = False
            continue
        if not in_event:
            continue
        if upper.startswith("BEGIN:"):
            depth += 1
            continue
        if upper.startswith("END:"):
            depth = max(0, depth - 1)
            continue
        if depth:
            continue
        parsed = _split_property(stripped)
        if parsed is None:
            continue
        name, params, value = parsed
        if name == "EXDATE":
            for piece in value.split(","):
                moment = _read_datetime(piece, params)
                if moment is not None:
                    exdates.append(moment)
            continue
        props[name] = (params, value)
    return events


def _build_event(
    props: Dict[str, Tuple[Dict[str, str], str]], exdates: List[datetime]
) -> Optional[VEvent]:
    start = _read_datetime(props.get("DTSTART", ({}, ""))[1], props.get("DTSTART", ({}, ""))[0])
    if start is None:
        return None  # 连什么时候开始都没有：这不算一个会
    all_day = props.get("DTSTART", ({}, ""))[0].get("VALUE") == "DATE"
    end: Optional[datetime] = None
    if "DTEND" in props:
        params, value = props["DTEND"]
        end = _read_datetime(value, params)
    elif "DURATION" in props:
        span = _read_duration(props["DURATION"][1])
        if span is not None:
            end = start + span
    if end is None:
        # RFC 的规矩：没写结束就是不占时间；全天的事占一整天
        end = start + (timedelta(days=1) if all_day else timedelta())
    if end < start:
        end = start
    title = props.get("SUMMARY", ({}, ""))[1].strip()
    rule = props.get("RRULE", ({}, ""))[1].strip()
    return VEvent(title=title, start=start, end=end, rule=rule, exdates=tuple(exdates))


# ---------------------------------------------------------------- 重复的会

_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _rule_parts(rule: str) -> Dict[str, str]:
    parts: Dict[str, str] = {}
    for piece in str(rule).split(";"):
        key, _, value = piece.partition("=")
        if key.strip():
            parts[key.strip().upper()] = value.strip()
    return parts


def _push(
    out: List[Tuple[float, float]],
    start: datetime,
    duration: float,
    from_ts: float,
    to_ts: float,
    exdates: Tuple[datetime, ...],
) -> float:
    """窗口里就收下这一场，返回它的开始时刻（供 COUNT 和提前停用）。"""
    start_ts = start.timestamp()
    end_ts = start_ts + duration
    if (
        start_ts not in {moment.timestamp() for moment in exdates}
        and start_ts < to_ts
        and end_ts > from_ts
    ):
        out.append((start_ts, end_ts))
    return start_ts


def occurrences(event: VEvent, from_ts: float, to_ts: float) -> List[Tuple[float, float]]:
    """这个会落进 [from_ts, to_ts) 窗口的每一场（开始、结束），按时间排好。

    窗口之前开始、还没散的会也算（开会的时候问「下一场」要答得出散会时刻）。
    """
    out: List[Tuple[float, float]] = []
    duration = (event.end - event.start).total_seconds()
    base = event.start
    if not event.rule:
        _push(out, base, duration, from_ts, to_ts, event.exdates)
        return sorted(out)
    parts = _rule_parts(event.rule)
    freq = parts.get("FREQ", "")
    try:
        interval = max(1, int(parts.get("INTERVAL", "1") or 1))
    except ValueError:
        interval = 1
    until: Optional[datetime] = None
    if parts.get("UNTIL"):
        until = _read_datetime(parts["UNTIL"], {})
    count: Optional[int] = None
    if parts.get("COUNT"):
        try:
            count = max(1, int(parts["COUNT"]))
        except ValueError:
            return sorted(out)  # 次数都写不对的规则不硬猜
    byday = tuple(_WEEKDAYS[d] for d in parts.get("BYDAY", "").split(",") if d in _WEEKDAYS)
    # 只认得了「按哪个频率、隔几步、到哪儿为止」和 WEEKLY 的「每周几」；别的 BY*
    # 修饰（第几个周几、按月几号……）认不全就不硬猜：只算开始那一次
    known_by = ("BYDAY",) if freq == "WEEKLY" else ()
    unknown_by = [k for k in parts if k.startswith("BY") and k not in known_by]
    recognized = freq in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY") and not unknown_by
    if not recognized:
        _push(out, base, duration, from_ts, to_ts, event.exdates)
        return sorted(out)

    attempts = 0
    candidates = _candidates(base, freq, interval, byday)
    for attempts, start in enumerate(candidates, start=1):
        if attempts > RULE_ATTEMPTS_MAX:
            break
        if until is not None and start > until:
            break
        start_ts = start.timestamp()
        if start_ts >= to_ts:
            break  # 单调的：后面的只会更晚
        _push(out, start, duration, from_ts, to_ts, event.exdates)
        if count is not None and attempts >= count:
            break
    return sorted(out)


def _candidates(base: datetime, freq: str, interval: int, byday: Tuple[int, ...]):
    """按规则生成一个个候选时刻，从 DTSTART 起，越排越晚。"""
    if freq == "DAILY":
        n = 0
        while True:
            yield base + timedelta(days=n * interval)
            n += 1
    elif freq == "WEEKLY":
        days = sorted(byday) or (base.weekday(),)
        week_start = (base - timedelta(days=base.weekday())).date()
        week = 0
        while True:
            monday = week_start + timedelta(weeks=week * interval)
            for weekday in days:
                date = monday + timedelta(days=weekday)
                moment = datetime.combine(date, base.timetz())
                if moment < base:
                    continue  # 第一周里 DTSTART 之前的不算
                yield moment
            week += 1
    elif freq == "MONTHLY":
        n = 0
        while True:
            moment = months_add(base, n * interval)
            if moment is not None:
                yield moment
            n += 1
    else:  # YEARLY
        n = 0
        while True:
            with contextlib.suppress(ValueError):
                # 2 月 29 日的年会：碰上没有的那年跳过
                yield base.replace(year=base.year + n * interval)
            n += 1


def months_add(moment: datetime, months: int) -> Optional[datetime]:
    """往后挪几个月、日子不变。那个月没有这一天的（1 月 31 日 → 2 月）返回 None。"""
    total = moment.month - 1 + months
    year = moment.year + total // 12
    month = total % 12 + 1
    try:
        return moment.replace(year=year, month=month)
    except ValueError:
        return None


# ---------------------------------------------------------------- 它自己


@dataclass
class _Meeting:
    """攒给 answer 用的现成答案（poll 写，answer 读，都是一次一读）。"""

    start: float = 0.0
    end: float = 0.0


class Calendar(Integration):
    id = ID
    permissions = (PERM_FILES,)
    watches: Tuple[str, ...] = ()
    poll_interval = POLL_SEC
    settings = (Setting("calendars", kind=LINES, default=()),)

    def __init__(self, bridge=None, values=None) -> None:
        super().__init__(bridge, values)
        self._current = _Meeting()  # 正在进行的会；start 是 0 就是没有
        self._next = _Meeting()  # 下一场会；start 是 0 就是没有
        self._reminded: set = set()  # 提醒过的那些开始时刻：一场会只提醒一次（涨得很慢，不清）
        self._polled = False  # 日历还没看过一眼的时候，问它什么都不答
        self._busy_sent: Optional[bool] = None  # 上一拍报的忙不忙；None 是还没报过

    # ------------------------------------------------------------ 它的日子
    def start(self, now: float) -> None:
        if not self._paths():
            self.set_status(SETUP)
            return
        self.set_status(ACTIVE)

    def poll(self, now: float) -> None:
        if not self._paths():
            self.set_status(SETUP)
            return
        meetings: List[Tuple[float, float]] = []
        broken = 0
        for path in self._paths():
            try:
                text = self._read_text(path, now)
            except (OSError, ValueError):
                broken += 1  # 坏一个不拖累别的日历
                continue
            for event in parse_ics(text):
                meetings.extend(occurrences(event, now - LOOKBACK_SEC, now + LOOKAHEAD_SEC))
        meetings.sort()
        self._polled = True
        self._publish(meetings, now)
        if broken and broken == len(self._paths()):
            self.set_status(UNAVAILABLE)
        else:
            self.set_status(ACTIVE)

    def answer(self, question: str, now: float) -> Optional[str]:
        text = str(question or "")
        low = text.lower()
        about = any(w in text for w in ("会", "日程", "日历")) or any(
            w in low for w in ("meeting", "calendar", "schedule")
        )
        if not about or not self._polled:
            return None  # 没看过日历（还没起稳）：答不上，让别的路子接
        if self._current.start and self._current.start <= now < self._current.end:
            return i18n.tr(
                "plug_answer_calendar_now",
                hm=time.strftime("%H:%M", time.localtime(self._current.end)),
            )
        if self._next.start:
            return i18n.tr(
                "plug_answer_calendar_next",
                hm=time.strftime("%H:%M", time.localtime(self._next.start)),
            )
        return i18n.tr("plug_answer_calendar_none")

    # ------------------------------------------------------------ 手上的活
    def _paths(self) -> List[str]:
        """你填的日历文件：一行一个，空行和首尾空白不要。"""
        raw = self.values.get("calendars") or ()
        if isinstance(raw, str):
            raw = (raw,)
        return [line.strip() for line in raw if isinstance(line, str) and line.strip()]

    def _read_text(self, path: str, now: float = 0.0) -> str:
        """读一个日历文件。读不了（挪走了、删了）就说话算话地失败。"""
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def _publish(self, meetings: List[Tuple[float, float]], now: float) -> None:
        """把这一拍算出来的报上去：忙不忙、下一场是什么时候、该不该提醒。

        「忙不忙」变了才说（散会要立刻让世界回到平常，不能等事实过期）；一直闲着
        就什么都不放——空日历放一条「不忙」没有意义。
        """
        current = next(((s, e) for s, e in meetings if s <= now < e), None)
        upcoming = next(((s, e) for s, e in meetings if s > now), None)
        if current is not None:
            self._current = _Meeting(start=current[0], end=current[1])
        else:
            self._current = _Meeting()
        if upcoming is not None:
            self._next = _Meeting(start=upcoming[0], end=upcoming[1])
        else:
            self._next = _Meeting()
        busy = current is not None
        if busy and self._busy_sent:
            # 一直在忙：给报上去的「忙」和「到几点」续命
            self.fact("busy", True, ttl=FACT_TTL)
            self.fact("until", int(current[1]), ttl=FACT_TTL)
        elif busy:
            self.fact("busy", True, ttl=FACT_TTL)
            self.fact("until", int(current[1]), ttl=FACT_TTL)
            self._busy_sent = True
        elif self._busy_sent is not None:
            self.fact("busy", False, ttl=FACT_TTL)  # 散会了：说一声，别多等两分钟
            self._busy_sent = False
        if (
            upcoming is not None
            and upcoming[0] not in self._reminded
            and upcoming[0] - now <= REMIND_BEFORE_SEC
        ):
            self._reminded.add(upcoming[0])
            self.moment("meeting_soon")


INTEGRATION = Calendar
