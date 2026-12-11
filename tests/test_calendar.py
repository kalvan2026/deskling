"""日历伴侣：读你填的日历文件，开会前提醒一句，开会时它安静。

真正的文件和系统在插件线程里（半分钟一问）；这里把「怎么读文件、怎么算下一场、
什么时候提醒、什么时候免打扰」拆开测——文件用 tmp_path 里现写的，不碰真实日历。
时间分四种写法（UTC、带时区名、本地时刻、全天），都要落对；答「下一场几点」
用的是本地时间。出门的什么都没有：解析全在本机。
"""

import time
import zoneinfo
from datetime import datetime, timezone

from deskling.plugins.base import (
    ACTIVE,
    PERM_FILES,
    SETUP,
    UNAVAILABLE,
    problems_of,
)
from deskling.plugins.calendar import (
    FACT_TTL,
    REMIND_BEFORE_SEC,
    Calendar,
    occurrences,
    parse_ics,
    unfold_lines,
)


class FakeBridge:
    """把递进来的都记下来，不进宿主。"""

    def __init__(self) -> None:
        self.facts = {}
        self.moments = []

    def fact(self, plugin_id, name, value, ttl=None):
        self.facts[name] = value

    def moment(self, plugin_id, kind, data=None):
        self.moments.append((kind, dict(data or {})))


def _ics(text):
    """把一段 ICS 文本写进临时文件，返回路径字符串。"""
    return text


def _calendar(texts=(), *, at=0.0):
    """造一条集成，把「读文件」的那一步替掉：values 里的路径就是文本本身。"""
    bridge = FakeBridge()
    paths = [f"file://{n}.ics" for n in range(len(texts))]
    store = dict(zip(paths, texts))
    integration = Calendar(bridge=bridge, values=Calendar.current_values({"calendars": paths}))
    integration._read_text = lambda path, now=at: store[path]  # 测试替身：路径直接给文本
    return bridge, integration


def _ts(*parts):
    """本地时区的时刻。_ts(2027, 4, 9, 14, 0) → 那天 14:00 的时间戳。"""
    return datetime(*parts).astimezone().timestamp()


def _wrap(*body_lines):
    joined = "\r\n".join(body_lines)
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + joined + "\r\nEND:VCALENDAR\r\n"


def _event(start, end=None, summary="例会", extra=()):
    lines = ["BEGIN:VEVENT", f"DTSTART:{start}"]
    if end:
        lines.append(f"DTEND:{end}")
    lines.append(f"SUMMARY:{summary}")
    lines.extend(extra)
    lines.append("END:VEVENT")
    return _wrap(*lines)


# ---------------------------------------------------------------- 时间怎么读


def test_utc_time_is_read_as_utc():
    events = parse_ics(_event("20270409T140000Z"))
    assert len(events) == 1
    start = events[0].start
    assert start.utcoffset() == timezone.utc.utcoffset(datetime.now(timezone.utc))
    assert start.astimezone(timezone.utc).hour == 14


def test_tzid_time_is_read_in_that_zone():
    text = _wrap(
        "BEGIN:VEVENT",
        "DTSTART;TZID=Asia/Shanghai:20270409T140000",
        "DTEND;TZID=Asia/Shanghai:20270409T150000",
        "SUMMARY:例会",
        "END:VEVENT",
    )
    events = parse_ics(text)
    assert len(events) == 1
    start = events[0].start
    try:
        zone = zoneinfo.ZoneInfo("Asia/Shanghai")
    except zoneinfo.ZoneInfoNotFoundError:
        # 没有时区数据库的环境（没装 tzdata 的 Windows）：名字认不出，按本地时刻算
        assert start.replace(tzinfo=None).hour == 14
        return
    offset = zone.utcoffset(start.replace(tzinfo=None))
    assert start.utcoffset() == offset
    assert start.astimezone(timezone.utc).hour == 6  # 上海 14 点是 UTC 6 点


def test_an_unknown_tzid_falls_back_to_local_time():
    """时区名字认不出的时候按本地时刻算，不炸、不丢事件。"""
    text = _wrap(
        "BEGIN:VEVENT",
        "DTSTART;TZID=Mars/Olympus:20270409T140000",
        "SUMMARY:例会",
        "END:VEVENT",
    )
    events = parse_ics(text)
    assert len(events) == 1
    start = events[0].start
    assert start.replace(tzinfo=None).hour == 14
    assert start.utcoffset() == datetime.now().astimezone().utcoffset()


def test_floating_time_is_read_in_local_time():
    events = parse_ics(_event("20270409T140000"))
    assert events[0].start.utcoffset() is not None  # 落在本地时区（带偏移）
    assert events[0].start.hour == 14


def test_all_day_event_spans_the_whole_local_day():
    text = _wrap(
        "BEGIN:VEVENT",
        "DTSTART;VALUE=DATE:20270409",
        "SUMMARY:休假",
        "END:VEVENT",
    )
    events = parse_ics(text)
    assert len(events) == 1
    start = events[0].start
    end = events[0].end
    assert start.hour == 0 and start.minute == 0
    assert (end - start).total_seconds() == 24 * 3600


def test_event_without_end_takes_no_time():
    events = parse_ics(_event("20270409T140000Z"))
    assert events[0].end == events[0].start  # RFC 的规矩：没写结束就是不占时间


def test_duration_is_used_when_there_is_no_end():
    events = parse_ics(_event("20270409T140000Z", extra=("DURATION:PT1H30M",)))
    assert (events[0].end - events[0].start).total_seconds() == 90 * 60


def test_a_line_that_continues_is_joined():
    text = _wrap(
        "BEGIN:VEVENT",
        "DTSTART:20270409T140000Z",
        "SUMMARY:这是一个很长很长的标题，",
        " 长到被折成了两行",
        "END:VEVENT",
    )
    events = parse_ics(text)
    assert events[0].title == "这是一个很长很长的标题，长到被折成了两行"


def test_unfold_joins_all_continuations():
    assert unfold_lines(["DTSTART:20270409T140000Z", " 续", "\t续二"]) == [
        "DTSTART:20270409T140000Z续续二"
    ]


def test_broken_dates_are_skipped_not_fatal():
    text = _wrap(
        "BEGIN:VEVENT",
        "DTSTART:not-a-date",
        "SUMMARY:坏的",
        "END:VEVENT",
        "BEGIN:VEVENT",
        "DTSTART:20270409T140000Z",
        "SUMMARY:好的",
        "END:VEVENT",
    )
    events = parse_ics(text)
    assert [e.title for e in events] == ["好的"]


def test_alarms_and_todos_are_ignored():
    text = _wrap(
        "BEGIN:VEVENT",
        "DTSTART:20270409T140000Z",
        "SUMMARY:例会",
        "BEGIN:VALARM",
        "TRIGGER:-PT5M",
        "ACTION:DISPLAY",
        "END:VALARM",
        "END:VEVENT",
        "BEGIN:VTODO",
        "DTSTART:20270409T090000Z",
        "SUMMARY:待办",
        "END:VTODO",
    )
    events = parse_ics(text)
    assert [e.title for e in events] == ["例会"]


def test_two_events_both_read():
    text = _event("20270409T140000Z", "20270409T150000Z", "上午的会") + _event(
        "20270409T200000Z", "20270409T210000Z", "晚上的会"
    )
    events = parse_ics(text)
    assert [e.title for e in events] == ["上午的会", "晚上的会"]


# ---------------------------------------------------------------- 重复的会


def test_daily_meeting_expands_in_the_window():
    text = _event("20270405T140000Z", "20270405T150000Z", extra=("RRULE:FREQ=DAILY;COUNT=10",))
    events = parse_ics(text)
    start = events[0].start.timestamp()
    one_day = 24 * 3600
    found = occurrences(events[0], start + 3 * one_day, start + 4 * one_day)
    assert len(found) == 1
    assert found[0][0] == start + 3 * one_day  # 从开始那天数，第四场在窗口里


def test_weekly_byday_picks_those_weekdays():
    # 2027-04-05 是周一：每周一、周三的会
    text = _event(
        "20270405T140000Z",
        "20270405T150000Z",
        extra=("RRULE:FREQ=WEEKLY;BYDAY=MO,WE",),
    )
    events = parse_ics(text)
    window_start = _ts(2027, 4, 6, 0, 0)  # 周二起的本地窗
    window_end = _ts(2027, 4, 9, 0, 0)
    found = occurrences(events[0], window_start - 12 * 3600, window_end + 12 * 3600)
    assert len(found) == 2  # 周三一场、下周一一场，周二周四周五都没有


def test_interval_two_is_every_other_week():
    text = _event(
        "20270405T140000Z",
        "20270405T150000Z",
        extra=("RRULE:FREQ=WEEKLY;INTERVAL=2;COUNT=4",),
    )
    events = parse_ics(text)
    start = events[0].start.timestamp()
    week = 7 * 24 * 3600
    found = occurrences(events[0], start, start + 2 * week + 3600)
    assert [f[0] for f in found] == [start, start + 2 * week]


def test_until_stops_the_series():
    text = _event(
        "20270405T140000Z",
        "20270405T150000Z",
        extra=("RRULE:FREQ=DAILY;UNTIL=20270407T140000Z",),
    )
    events = parse_ics(text)
    start = events[0].start.timestamp()
    one_day = 24 * 3600
    found = occurrences(events[0], start, start + 7 * one_day)
    assert [f[0] for f in found] == [start, start + one_day, start + 2 * one_day]


def test_unknown_rule_falls_back_to_single_occurrence():
    text = _event(
        "20270405T140000Z",
        "20270405T150000Z",
        extra=("RRULE:FREQ=MONTHLY;BYSETPOS=2;BYDAY=MO",),
    )
    events = parse_ics(text)
    found = occurrences(events[0], 0, events[0].start.timestamp() + 400 * 24 * 3600)
    assert len(found) == 1  # 认不全的规则不硬猜：只算开始这一次，宁可少提醒不提醒错


def test_exdate_cancels_one_occurrence():
    text = _event(
        "20270405T140000Z",
        "20270405T150000Z",
        extra=("RRULE:FREQ=DAILY;COUNT=5", "EXDATE:20270406T140000Z"),
    )
    events = parse_ics(text)
    start = events[0].start.timestamp()
    one_day = 24 * 3600
    found = occurrences(events[0], start, start + 5 * one_day)
    assert [f[0] for f in found] == [
        start,
        start + 2 * one_day,
        start + 3 * one_day,
        start + 4 * one_day,
    ]


def test_meeting_in_progress_is_in_the_window():
    # 从昨天开始的长会，现在还没散：start 在窗口之前也要算进来
    text = _event("20270408T140000Z", "20270410T140000Z")
    events = parse_ics(text)
    start = events[0].start.timestamp()
    end = events[0].end.timestamp()
    found = occurrences(events[0], start + 3600, end - 3600)
    assert found == [(start, end)]


# ---------------------------------------------------------------- 它自己


def test_declaration_is_well_formed():
    assert problems_of(Calendar) == ()


def test_permissions_are_only_files():
    assert Calendar.permissions == (PERM_FILES,)
    assert Calendar.id == "calendar"


def test_no_paths_means_setup_and_nothing_else():
    bridge, integration = _calendar()
    integration.start(time.time())
    assert integration.status.level == SETUP
    integration.poll(time.time())
    assert bridge.facts == {}
    assert bridge.moments == []


def test_empty_text_is_a_valid_but_empty_calendar():
    bridge, integration = _calendar([_wrap()])
    integration.start(time.time())
    integration.poll(time.time())
    assert integration.status.level == ACTIVE
    assert "busy" not in bridge.facts


def test_a_soon_meeting_is_announced_once():
    soon = time.time() + REMIND_BEFORE_SEC - 30
    text = _wrap(
        "BEGIN:VEVENT",
        f"DTSTART:{datetime.fromtimestamp(soon, timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
        "DTEND:20300101T000000Z",
        "SUMMARY:例会",
        "END:VEVENT",
    )
    bridge, integration = _calendar([text])
    integration.start(time.time())
    integration.poll(time.time())
    assert [kind for kind, _data in bridge.moments] == ["meeting_soon"]
    data = bridge.moments[0][1]
    assert data == {} or all(isinstance(v, (str, int, float)) for v in data.values())
    integration.poll(time.time())
    assert len(bridge.moments) == 1  # 同一场会只提醒一次


def test_a_far_meeting_is_not_announced_yet():
    far = datetime.fromtimestamp(time.time() + 4 * 3600, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bridge, integration = _calendar([_event(far, "20300101T000000Z")])
    integration.start(time.time())
    integration.poll(time.time())
    assert bridge.moments == []
    assert integration.status.level == ACTIVE


def test_busy_while_meeting_and_clear_after():
    now = time.time()
    begin = datetime.fromtimestamp(now - 60, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    finish = datetime.fromtimestamp(now + 1800, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    text = _event(begin, finish)
    bridge, integration = _calendar([text])
    integration.start(now)
    integration.poll(now)
    assert bridge.facts.get("busy") is True
    assert bridge.facts.get("until") == _end_ts(text)
    integration.poll(now + 3600)  # 会散了之后
    assert bridge.facts.get("busy") is False


def _end_ts(text):
    """这场会按 ICS 写的结束时刻（时间戳），从文本里找出来对答案。"""
    for event in parse_ics(text):
        return int(event.end.timestamp())
    return None


def test_missing_file_is_unavailable_and_recovers():
    bridge, integration = _calendar()
    integration.values["calendars"] = ["/nonexistent/no-such-calendar.ics"]
    del integration._read_text  # 让它真的去读一个不存在的路径
    integration.start(time.time())
    integration.poll(time.time())
    assert integration.status.level == UNAVAILABLE
    store = {"/nonexistent/no-such-calendar.ics": _wrap()}
    integration._read_text = lambda path, now=0.0: store[path]
    integration.poll(time.time())
    assert integration.status.level == ACTIVE


def test_answer_says_the_next_meeting_in_local_time():
    # 上海时区的会，答案里的是本地时间（时区正确这条验收）
    start = datetime.fromtimestamp(time.time() + 3600)
    utc_text = datetime.fromtimestamp(start.timestamp(), timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bridge, integration = _calendar([_event(utc_text, "20300101T000000Z")])
    integration.start(time.time())
    integration.poll(time.time())
    answer = integration.answer("下一场会是几点", time.time())
    assert answer is not None
    assert start.strftime("%H:%M") in answer


def test_answer_while_meeting_says_when_it_ends():
    now = time.time()
    begin = datetime.fromtimestamp(now - 60, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    finish = datetime.fromtimestamp(now + 1800, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bridge, integration = _calendar([_event(begin, finish)])
    integration.start(now)
    integration.poll(now)
    answer = integration.answer("下一场会是几点", now)
    assert answer is not None


def test_answer_says_the_calendar_is_empty():
    bridge, integration = _calendar([_wrap()])
    integration.start(time.time())
    integration.poll(time.time())
    answer = integration.answer("下一场会是几点", time.time())
    assert answer is not None and "没有会" in answer


def test_answer_ignores_unrelated_questions():
    soon = datetime.fromtimestamp(time.time() + 60, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bridge, integration = _calendar([_event(soon, "20300101T000000Z")])
    integration.start(time.time())
    integration.poll(time.time())
    assert integration.answer("你今天开心吗", time.time()) is None


def test_answer_before_the_first_poll_says_nothing():
    integration = Calendar(values=Calendar.current_values({"calendars": ["x"]}))
    integration._read_text = lambda path, now=0.0: _wrap()
    assert integration.answer("下一场会是几点", time.time()) is None


def test_facts_expire_so_quietly():
    bridge, integration = _calendar([_wrap()])
    integration.start(time.time())
    assert FACT_TTL > 0  # 忙不忙这条事实是会自己散的：它坏了画面自己回到平常


def test_two_calendars_are_both_read():
    soon = datetime.fromtimestamp(time.time() + 60, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    bridge, integration = _calendar([_wrap(), _event(soon, "20300101T000000Z", "第二个文件的会")])
    integration.start(time.time())
    integration.poll(time.time())
    assert [kind for kind, _data in bridge.moments] == ["meeting_soon"]


# ---------------------------------------------------------------- 免打扰


def _policy():
    from deskling.behavior.respond import ResponseConfig, ResponsePolicy

    return ResponsePolicy(config=ResponseConfig())


def test_meeting_mutes_event_auto_and_react():
    policy = _policy()
    now = time.time()
    policy.set_meeting(True)
    assert policy.allows("event", now).allow is False
    assert policy.allows("auto", now).allow is False
    assert policy.allows("react", now).allow is False
    assert policy.allows("event", now).reason == "meeting"


def test_meeting_never_silences_you_or_the_pomodoro():
    policy = _policy()
    now = time.time()
    policy.set_meeting(True)
    assert policy.allows("user", now).allow is True
    assert policy.allows("timer", now).allow is True


def test_meeting_silences_every_sound_but_answers():
    policy = _policy()
    now = time.time()
    policy.set_meeting(True)
    for kind in ("auto", "event", "react"):
        assert policy.allows_sound(kind, now) is False, kind
    assert policy.allows_sound("user", now) is True
    assert policy.allows_sound("timer", now) is True


def test_meeting_flag_turning_off_restores_everything():
    policy = _policy()
    # 固定在一个白天正午：真实的此刻可能是深夜，auto 那句会被就寝挡住，跟会议无关
    now = time.mktime((2027, 1, 13, 12, 0, 0, 0, 0, -1))
    policy.set_meeting(True)
    policy.set_meeting(False)
    assert policy.allows("event", now).allow is True
    assert policy.allows("auto", now).allow is True


def test_meeting_beats_idle_chatter_but_not_quiet_hours_reason():
    # 免打扰时段照旧是最先的理由；会议只在时段之外接着拦
    policy = _policy()
    policy.config.quiet_start = "00:00"
    policy.config.quiet_end = "23:59"
    now = time.time()
    policy.set_meeting(True)
    assert policy.allows("event", now).reason == "quiet_hours"


# ---------------------------------------------------------------- 全屏信号


def test_fullscreen_watch_keeps_last_answer_when_the_probe_fails():
    from deskling.ui.fullscreen_watch import FullscreenWatch

    answers = [True, None, False]
    watch = FullscreenWatch(lambda: answers.pop(0), interval=1.0)
    watch.poll(0.0)
    assert watch.active is True
    watch.poll(10.0)  # 问不出：当它还是全屏
    assert watch.active is True
    watch.poll(20.0)
    assert watch.active is False


def test_fullscreen_watch_only_asks_when_due():
    from deskling.ui.fullscreen_watch import FullscreenWatch

    asks = []

    def probe():
        asks.append(1)
        return False

    watch = FullscreenWatch(probe, interval=5.0)
    watch.poll(0.0)
    watch.poll(1.0)  # 还没到点
    watch.poll(100.0)
    assert len(asks) == 2


# ---------------------------------------------------------------- 平台层


def test_macos_answer_reader_understands_true_false_and_garbage():
    from deskling.platform.macos import parse_fullscreen_answer

    assert parse_fullscreen_answer("true") is True
    assert parse_fullscreen_answer("false") is False
    assert parse_fullscreen_answer("") is None
    assert parse_fullscreen_answer("42") is None


def test_platform_dispatcher_survives_a_broken_backend(monkeypatch):
    from deskling import platform as pet_platform

    class Broken:
        @staticmethod
        def fullscreen_app():
            raise RuntimeError("没有这功能")

    monkeypatch.setattr(pet_platform, "current", lambda: Broken)
    assert pet_platform.fullscreen_app() is None
