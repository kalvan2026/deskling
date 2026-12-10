"""节日事件引擎：冬至、圣诞、元旦假日期测试与总开关测试；外加 2027 年春节的全套。"""

from __future__ import annotations

import json
import random
import time

import pytest
from conftest import Clock, Recorder
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from deskling.behavior.festivals import Festival, FestivalEngine, Good
from deskling.behavior.sim import BODY_SPOT, Bounds, PetSim
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.render.accessories import draw_santa_hat, draw_snow


def _date(year: int, month: int, day: int) -> float:
    return time.mktime((year, month, day, 12, 0, 0, 0, 0, -1))


def test_festival_dates_and_non_festival_dates():
    eng = FestivalEngine(enabled=True)

    # 12-21 冬至 + 圣诞区间
    t_solstice = _date(2026, 12, 21)
    ids = [e.id for e in eng.active(t_solstice)]
    assert "winter_solstice" in ids
    assert eng.accessory(t_solstice) == "santa_hat"
    assert eng.effect(t_solstice) == "snow"
    assert any("今晚最长，我陪你" in s for s in eng.lines(t_solstice, "zh"))

    # 12-25 圣诞
    t_xmas = _date(2026, 12, 25)
    assert [e.id for e in eng.active(t_xmas)] == ["christmas"]
    assert eng.accessory(t_xmas) == "santa_hat"

    # 01-01 元旦
    t_ny = _date(2027, 1, 1)
    assert [e.id for e in eng.active(t_ny)] == ["new_year"]
    assert eng.accessory(t_ny) is None
    assert eng.lines(t_ny, "zh")

    # 普通日期：什么都不出现
    t_plain = _date(2026, 11, 15)
    assert eng.active(t_plain) == ()
    assert eng.accessory(t_plain) is None
    assert eng.effect(t_plain) is None
    assert eng.lines(t_plain, "zh") == []


def test_festival_disabled_has_zero_residual():
    eng = FestivalEngine(enabled=False)
    for t in (_date(2026, 12, 21), _date(2026, 12, 25), _date(2027, 1, 1)):
        assert eng.active(t) == ()
        assert eng.accessory(t) is None
        assert eng.effect(t) is None
        assert eng.lines(t, "zh") == []


def test_santa_hat_and_snow_render(qtbot):
    pm = QPixmap(180, 180)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw_santa_hat(p, 90, 60)
    draw_snow(p, 0.0, 0.0, 180.0, 96.0, 100.0)
    p.end()
    assert not pm.toImage().isNull()


# ====================================================================
# 2027 年的春节：年味、年货、红包、跨年那一句、存档、总开关
# 所有时刻都是固定时间戳（本地时间）；不写任何文件。
# ====================================================================
DAY = 86400
SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1


def _at(year, month, day, hour=12, minute=0, second=0):
    """本地时间的某个时刻，默认正午。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


FIRST_GOOD_DAY = _at(2027, 1, 26)  # 年味第一天
EVE = _at(2027, 2, 5)  # 除夕
NEW_YEAR_MORNING = _at(2027, 2, 6, 0, 0, 30)  # 初一零点刚过


def _ids(eng, now):
    return [ev.id for ev in eng.active(now)]


def _pet(now, cfg=None):
    """一只带着节日引擎的小家伙，站在屏幕中间发呆。返回 (sim, clock, sink)。"""
    clk = Clock(now)
    sink = Recorder()
    bus = EventBus()
    sim = PetSim(
        sink=sink,
        bus=bus,
        rng=random.Random(7),
        clock=clk,
        config=config_from_dict(cfg or {}, env={}),
        festivals=FestivalEngine(),
    )
    sim.PAUSE_CHANCE = 0.0
    sim.place_at(960, FLOOR)
    sim.set_state("idle", 3600)
    return sim, clk, sink


class TestCalendar:
    """内置的节日表里 2027 年春节各节的日期。"""

    @pytest.mark.parametrize(
        "festival, first, last, weekday",
        [
            ("laba", (1, 14), (1, 16), 3),  # 腊八：01-14 ~ 01-16，01-14 是周四
            ("spring_atmosphere", (1, 26), (2, 20), None),  # 年味
            ("spring_eve", (2, 5), (2, 5), 4),  # 除夕：周五
            ("red_packet", (2, 5), (2, 9), None),  # 红包
            ("midnight", (2, 6), (2, 6), 5),  # 跨年那句在正月初一：周六
            ("wealth_day", (2, 10), (2, 10), 2),  # 初五迎财神：周三
            ("lantern_festival", (2, 20), (2, 20), 5),  # 元宵：周六
        ],
    )
    def test_builtin_festival_dates_of_2027(self, festival, first, last, weekday):
        eng = FestivalEngine()
        assert eng.find(festival) is not None, "内置表里要有这个节"
        start = _at(2027, *first)
        end = _at(2027, *last)
        assert festival in _ids(eng, start), "头一天在档"
        assert festival in _ids(eng, end), "最后一天在档"
        assert festival not in _ids(eng, start - DAY), "前一天不在档"
        assert festival not in _ids(eng, end + DAY), "后一天不在档"
        if weekday is not None:
            assert time.localtime(start).tm_wday == weekday, "周五除夕、周六初一、周三初五"

    def test_laba_is_january_the_fifteenth(self):
        eng = FestivalEngine()
        assert "腊八啦，好想喝热粥" in eng.lines(_at(2027, 1, 15), "zh"), "腊八想喝粥"
        assert eng.lines(_at(2027, 1, 13), "zh") == []
        assert eng.lines(_at(2027, 1, 18), "zh") == []

    def test_spring_atmosphere_comes_and_goes(self):
        eng = FestivalEngine()
        before = _at(2027, 1, 25)
        assert eng.accessory(before) is None and eng.effect(before) is None, "01-25 还没有年味"
        assert eng.lines(before, "zh") == [] and not eng.in_spring_season(before)
        first = _at(2027, 1, 26)
        assert eng.accessory(first) == "red_scarf", "01-26 戴上红围巾"
        assert "lantern" in eng.effects(first)
        assert eng.idle_actions(first) == ("sweep",) and eng.in_spring_season(first)
        last = _at(2027, 2, 20)
        assert eng.accessory(_at(2027, 2, 19)) == "red_scarf", "年味的最后一天之前都是围巾"
        assert eng.accessory(last) == "lantern", "元宵这天还留着年味，但它提的是小灯笼"
        after = _at(2027, 2, 21)
        assert eng.active(after) == () and eng.accessory(after) is None, "02-21 撤掉"
        assert eng.effects(after) == () and eng.lines(after, "zh") == []
        assert eng.idle_actions(after) == () and not eng.in_spring_season(after)

    def test_new_years_eve_has_the_fu_sticker_and_the_scarf(self):
        eng = FestivalEngine()
        effects = eng.effects(EVE)
        assert "fu_sticker" in effects and "lantern" in effects, "除夕：福字和灯笼都有"
        assert eng.accessory(EVE) == "red_scarf"
        assert any("守岁" in s for s in eng.lines(EVE, "zh"))

    def test_every_line_of_the_table_fits_the_bubble(self):
        eng = FestivalEngine()
        day = _at(2027, 1, 1)
        long_ones = []
        for _ in range(365):
            for text in eng.lines(day, "zh"):
                if len(text) > 14:
                    long_ones.append((time.strftime("%m-%d", time.localtime(day)), text))
            day += DAY
        assert long_ones == [], "内置表里的台词都不超过 14 个字"


class TestSpringGoods:
    """年货：每天有互动就置办一样，五样攒满就不再发。"""

    def test_one_good_a_day_and_no_more_once_you_have_all_five(self):
        eng = FestivalEngine()
        goods = eng.find("spring_atmosphere").collect
        assert len(goods) == 5, "内置表里有五样年货"
        got = []
        for day in range(26, 31):  # 01-26 ~ 01-30，一天一样
            line = eng.collect_spring_good(_at(2027, 1, day))
            assert line == goods[day - 26].line("zh"), f"01-{day} 置办一样：实际 {line}"
            got.append(line)
            again = eng.collect_spring_good(_at(2027, 1, day, 20))
            assert again is None, "同一天第二次：不再发"
        assert eng.spring_goods == [g.id for g in goods], "按表里的顺序置办"
        assert eng.collect_spring_good(_at(2027, 1, 31)) is None, "五样攒满了：不再发"
        assert eng.collect_spring_good(_at(2027, 2, 20)) is None
        assert eng.pocket("zh") == [g.pocket("zh") for g in goods], "口袋里五样"

    def test_nothing_to_collect_outside_the_season(self):
        eng = FestivalEngine()
        assert eng.collect_spring_good(_at(2027, 1, 25)) is None
        assert eng.collect_spring_good(_at(2027, 2, 21)) is None
        assert eng.pocket("zh") == []


class TestRedPackets:
    """红包：每天第一次摸头拆一个，五样拆完就不再给。"""

    def test_one_a_day_for_five_days_and_then_no_more(self):
        eng = FestivalEngine()
        gifts = eng.find("red_packet").gifts
        assert len(gifts) == 5
        for day in range(5, 10):  # 02-05 ~ 02-09
            line = eng.open_red_packet(_at(2027, 2, day))
            assert line == gifts[day - 5].line("zh"), f"02-{day} 拆一个：实际 {line}"
            assert eng.open_red_packet(_at(2027, 2, day, 20)) is None, "同一天第二次：不再给"
        assert eng.red_packets == [g.id for g in gifts]
        assert eng.open_red_packet(_at(2027, 2, 10)) is None, "五样都拆完了：不再给"
        assert eng.open_red_packet(_at(2027, 2, 4)) is None, "还没到除夕"

    def test_with_a_short_table_they_run_out_early(self):
        gifts = (Good(id="a", line_zh="红包里是颗糖"), Good(id="b", line_zh="红包里是张贴纸"))
        table = (Festival(id="red", name="红包", start="02-01", end="02-10", gifts=gifts),)
        eng = FestivalEngine(events=table)
        assert eng.open_red_packet(_at(2027, 2, 1)) == "红包里是颗糖"
        assert eng.open_red_packet(_at(2027, 2, 2)) == "红包里是张贴纸"
        assert eng.open_red_packet(_at(2027, 2, 3)) is None, "两样都拆完了：第三天起不再给"


class TestMidnightWish:
    """跨年那一刻的「新年快乐」。"""

    @pytest.mark.parametrize(
        "moment, expected",
        [
            ((2, 5, 23, 59, 59), None),  # 除夕 23:59:59 还不到
            ((2, 6, 0, 0, 0), "新年快乐"),  # 零点整
            ((2, 6, 0, 0, 30), "新年快乐"),
            ((2, 6, 5, 59, 59), "新年快乐"),
            ((2, 6, 6, 0, 0), None),  # 六点整就结束
            ((2, 6, 12, 0, 0), None),
            ((2, 7, 0, 0, 30), None),  # 初二零点不算
        ],
    )
    def test_the_wish_only_fits_in_its_window(self, moment, expected):
        eng = FestivalEngine()
        assert eng.take_wish(_at(2027, *moment)) == expected

    def test_happy_new_year_is_said_once_a_year(self):
        eng = FestivalEngine()
        assert eng.take_wish(NEW_YEAR_MORNING) == "新年快乐"
        assert eng.take_wish(NEW_YEAR_MORNING + 60) is None, "同一年：不说第二遍"
        assert eng.take_wish(_at(2027, 2, 6, 5, 59)) is None
        assert eng.take_wish(_at(2027, 2, 5, 23, 59, 59)) is None, "拨回除夕也不行"
        assert eng.take_wish(NEW_YEAR_MORNING) is None, "拨回来再来一遍也不行"
        assert eng.to_dict()["midnight_years"] == ["2027"]
        # 内置表按月-日排：第二年的同一天会再说过年的话
        next_year = _at(2028, 2, 6, 0, 0, 30)
        assert eng.take_wish(next_year) == "新年快乐", "新的一年重新说"
        assert eng.to_dict()["midnight_years"] == ["2027", "2028"]

    def test_in_english(self):
        eng = FestivalEngine()
        assert eng.take_wish(NEW_YEAR_MORNING, "en") == "Happy New Year!"

    def test_daily_greetings_are_one_a_day_and_yield_to_the_midnight_wish(self):
        eng = FestivalEngine()
        assert eng.take_daily(_at(2027, 2, 6, 12)) == "大年初一，新年好呀"
        assert eng.take_daily(_at(2027, 2, 6, 20)) is None, "一天只说一次"
        assert eng.take_daily(_at(2027, 2, 7, 9)) == "初二啦，多吃点好吃的"
        assert eng.take_daily(_at(2027, 2, 13)) is None, "初七过了就没了"
        fresh = FestivalEngine()
        assert fresh.take_wish(NEW_YEAR_MORNING) == "新年快乐"
        assert fresh.take_daily(_at(2027, 2, 6, 12)) is None, (
            "刚说过「新年快乐」，不隔一会儿再拜一遍年"
        )
        assert fresh.take_daily(_at(2027, 2, 7, 12)) == "初二啦，多吃点好吃的", "初二照常"

    @pytest.mark.parametrize(
        "day, festival_id, line",
        [
            ((12, 21), "winter_solstice", "今晚最长，我陪你"),  # 圣诞期里的冬至
            ((1, 26), "spring_atmosphere", "快过年啦，围巾暖暖的"),  # 年味头一天，没人抢
            ((2, 4), "spring_atmosphere", "快过年啦，围巾暖暖的"),  # 年味期里平日的见面话
            ((2, 5), "spring_eve", "今晚我陪你守岁"),  # 年味期里的除夕
            ((2, 14), "valentine", "今天好多人在送花"),  # 年味期里的情人节
            ((2, 20), "lantern_festival", "元宵节，吃汤圆啦"),  # 年味最后一天是元宵
        ],
    )
    def test_the_hello_goes_to_the_shortest_season(self, day, festival_id, line):
        """同一天叠着几个带台词的节日：见面说档期最短的那个的，和戴什么配饰是同一条规则。
        不然年味期里的除夕、情人节、元宵，见面话全是「快过年啦」。"""
        eng = FestivalEngine()
        hello = eng.take_greeting(_at(2027, day[0], day[1], 18))
        assert hello is not None and hello.id == festival_id
        assert hello.lines_for("zh")[0] == line

    def test_equal_seasons_keep_the_one_listed_first(self):
        table = (
            Festival(id="first", name="甲", start="03-01", end="03-03", lines={"zh": ("甲好",)}),
            Festival(id="second", name="乙", start="03-01", end="03-03", lines={"zh": ("乙好",)}),
        )
        assert FestivalEngine(events=table).take_greeting(_at(2027, 3, 2, 9)).id == "first"

    def test_greeting_lines_take_turns_year_by_year(self):
        """表里写了几句见面话就轮着说：今年第一句，明年第二句，轮完从头再来。
        说的次序记在存档里，重启不从头数。写别的语言的句数不够就一直说它的第一句。"""
        eng = FestivalEngine()
        t_2027 = _at(2027, 1, 1, 18)
        fest = eng.take_greeting(t_2027)
        assert fest is not None
        assert eng.greeting_line(fest, "zh") == "新年好，今年也在一起"

        again = FestivalEngine()
        again.load_dict(eng.to_dict())
        fest = again.take_greeting(_at(2028, 1, 1, 18))
        assert fest is not None, "明年同一天照常打招呼"
        assert again.greeting_line(fest, "zh") == "新的一年，慢慢来", "明年轮到第二句"
        assert again.greeting_line(fest, "en") == "New year, no rush", "英文也两句：一起轮到第二句"

        third = FestivalEngine()
        third.load_dict(again.to_dict())
        fest = third.take_greeting(_at(2029, 1, 1, 18))
        assert third.greeting_line(fest, "zh") == "新年好，今年也在一起", "两句轮完，从头再来"

    def test_a_greeting_with_a_single_line_always_says_it(self):
        table = (
            Festival(id="one", name="一句", start="03-01", end="03-01", lines={"zh": ("就一句",)}),
        )
        eng = FestivalEngine(events=table)
        fest = eng.take_greeting(_at(2027, 3, 1, 9))
        assert eng.greeting_line(fest, "zh") == "就一句"
        again = FestivalEngine(events=table)
        again.load_dict(eng.to_dict())
        fest = again.take_greeting(_at(2028, 3, 1, 9))
        assert again.greeting_line(fest, "zh") == "就一句", "只有一句的年年都说它"

    def test_a_broken_date_counts_as_a_long_season_and_does_not_win(self):
        """日期写坏的节日（2 月 30 日）照样按字面比出档期来，只是算不出有几天：当作一整年，
        抢不过只过一天的那个。"""
        table = (
            Festival(
                id="broken", name="写坏了的日子", start="02-30", end="03-05", lines={"zh": ("坏",)}
            ),
            Festival(id="day", name="一天", start="03-01", end="03-01", lines={"zh": ("好",)}),
        )
        at = _at(2027, 3, 1, 9)
        both = FestivalEngine(events=table)
        assert [ev.id for ev in both.active(at)] == ["broken", "day"]
        assert both.take_greeting(at).id == "day"

    def test_the_hello_is_said_once_a_day_even_when_festivals_stack_up(self):
        """除夕那天叠着好几个带台词的节日：见面只说一个，说了就记到这一天，
        同一天重启也不换成另一个再说一遍。"""
        eng = FestivalEngine()
        eve = _at(2027, 2, 5, 18)
        assert [ev.id for ev in eng.active(eve) if ev.lines_for()] == [
            "spring_atmosphere",
            "spring_eve",
        ]
        first = eng.take_greeting(eve)
        assert first is not None and first.id == "spring_eve"
        assert eng.take_greeting(eve + 3600) is None, "年味的那句也不再说"
        again = FestivalEngine()
        again.load_dict(eng.to_dict())  # 同一天重启：从存档读回来
        assert again.take_greeting(eve + 7200) is None
        assert (
            again.take_greeting(_at(2027, 2, 6, 18)).lines_for("zh")[0] == "快过年啦，围巾暖暖的"
        ), "第二天照常"
        assert again.take_greeting(_at(2028, 2, 5, 18)) is not None, "明年照常打招呼"

    def test_the_reunion_dinner_menu(self):
        eng = FestivalEngine()
        assert eng.feed_line("fish", _at(2027, 2, 5)) == "年年有余，真香"
        assert eng.feed_line("fish", _at(2027, 2, 3)) is None, "年夜饭之前不做鱼"
        assert eng.menu_foods(_at(2027, 2, 5), "zh") == [
            ("fish", "一条鱼"),
            ("tangyuan", "一碗汤圆"),
            ("dumpling", "一盘饺子"),
        ]
        assert eng.menu_foods(_at(2027, 2, 10), "zh") == []


class TestClockTinkering:
    """来回改系统时间：不卡住、不重复给。"""

    def test_moving_the_clock_back_and_forth_never_repeats_a_gift(self):
        eng = FestivalEngine()
        goods = eng.find("spring_atmosphere").collect
        gifts = eng.find("red_packet").gifts
        got_goods, got_packets = [], []
        for month, day in ((2, 6), (2, 5), (2, 6), (1, 26), (2, 9), (1, 30), (2, 20)):
            now = _at(2027, month, day)
            g = eng.collect_spring_good(now)
            p = eng.open_red_packet(now)
            if g is not None:
                assert g not in got_goods, f"改时间也置办不出重复的年货：{g}"
                got_goods.append(g)
            if p is not None:
                assert p not in got_packets, f"改时间也拆不出重复的红包：{p}"
                got_packets.append(p)
            assert len(eng.spring_goods) <= 5 and len(eng.red_packets) <= 5
        assert set(got_goods) <= {g.line("zh") for g in goods}
        assert set(got_packets) <= {g.line("zh") for g in gifts}

    def test_the_wish_is_not_repeated_when_the_clock_dances(self):
        eng = FestivalEngine()
        assert eng.take_wish(NEW_YEAR_MORNING) == "新年快乐"
        for moment in ((2, 5, 23, 0), (2, 6, 0, 0, 30), (2, 6, 3), (2, 5, 12), (2, 6, 5, 59)):
            assert eng.take_wish(_at(2027, *moment)) is None, "来回改时间不说第二遍"

    def test_going_back_to_an_earlier_day_does_not_hand_out_two_goods_for_one_day(self):
        eng = FestivalEngine()
        sixth = _at(2027, 2, 6)
        assert eng.collect_spring_good(sixth) == "置办了一袋饺子"
        assert eng.collect_spring_good(_at(2027, 2, 5)) == "买了一盏小灯笼", (
            "回到前一天：那一天的还没置办"
        )
        assert eng.collect_spring_good(_at(2027, 2, 5, 18)) is None, "前一天当天只置办一样"
        again = eng.collect_spring_good(sixth)
        assert again is None, f"02-06 这一天已经置办过了：实际又拿到了「{again}」"
        assert len(eng.spring_goods) == 2


class TestMasterSwitch:
    def test_off_means_nothing_at_all(self):
        eng = FestivalEngine(enabled=False)
        for now in (EVE, NEW_YEAR_MORNING, FIRST_GOOD_DAY, _at(2027, 2, 10), _at(2027, 1, 15)):
            assert eng.active(now) == ()
            assert eng.accessory(now) is None
            assert eng.effects(now) == () and eng.effect(now) is None
            assert eng.lines(now, "zh") == []
            assert eng.collect_spring_good(now) is None
            assert eng.open_red_packet(now) is None
            assert eng.take_wish(now) is None and eng.take_daily(now) is None
            assert eng.take_greeting(now) is None and eng.take_reaction(now) is None
            assert eng.feed_line("fish", now) is None and eng.menu_foods(now, "zh") == []
            assert not eng.in_spring_season(now) and eng.idle_actions(now) == ()
        assert eng.pocket("zh") == []

    def test_turning_it_back_on_gives_back_what_was_never_used_up(self):
        eng = FestivalEngine(enabled=False)
        assert eng.take_wish(NEW_YEAR_MORNING) is None, "关着的时候不说"
        assert eng.collect_spring_good(FIRST_GOOD_DAY) is None
        eng.set_enabled(True)
        assert eng.take_wish(NEW_YEAR_MORNING) == "新年快乐", "关着的时候没白白用掉"
        assert eng.collect_spring_good(FIRST_GOOD_DAY) == "置办了一袋饺子"
        assert eng.accessory(EVE) == "red_scarf"


class TestSaveFile:
    def test_progress_survives_the_save_file(self):
        eng = FestivalEngine()
        for day in (26, 27):
            eng.collect_spring_good(_at(2027, 1, day))
        eng.open_red_packet(EVE)
        eng.take_wish(NEW_YEAR_MORNING)
        saved = json.loads(json.dumps(eng.to_dict()))
        other = FestivalEngine()
        other.load_dict(saved)
        assert other.to_dict() == saved, "存了再读，一模一样"
        assert other.pocket("zh") == eng.pocket("zh")
        assert other.collect_spring_good(_at(2027, 1, 28)) == "写了一副春联", "接着攒，不重样"
        assert other.take_wish(NEW_YEAR_MORNING) is None, "说过的新年快乐不重说"

    @pytest.mark.parametrize(
        "bad",
        [
            None,
            "坏了",
            42,
            [],
            {
                "spring_goods": "不是数组",
                "red_packets": [1, None],
                "greeted": "x",
                "reacted": 7,
                "season_year": "明年",
                "goods_day": 5,
            },
        ],
    )
    def test_broken_saved_data_does_not_raise(self, bad):
        eng = FestivalEngine()
        eng.load_dict(bad)
        assert eng.spring_goods == [] and eng.red_packets == []
        assert eng.collect_spring_good(FIRST_GOOD_DAY) == "置办了一袋饺子", "之后照样能置办"

    def test_a_new_year_starts_collecting_from_scratch(self):
        eng = FestivalEngine()
        for day in range(26, 31):
            eng.collect_spring_good(_at(2027, 1, day))
        for day in range(5, 10):
            eng.open_red_packet(_at(2027, 2, day))
        assert len(eng.spring_goods) == 5 and len(eng.red_packets) == 5
        assert eng.collect_spring_good(_at(2028, 1, 26)) == "置办了一袋饺子", "新的一年重新置办"
        assert eng.spring_goods == ["dumplings"] and eng.red_packets == [], "去年的清空"
        assert eng.open_red_packet(_at(2028, 2, 5)) == "红包里是个小铃铛"


class TestOnThePet:
    """桌宠这一层：摸头、聊天、到点的节日话。"""

    def _tick(self, sim, clk, seconds, step=0.5):
        for _ in range(int(round(seconds / step))):
            clk.advance(step)
            sim.step(clk(), SCREEN)

    def test_the_first_pat_of_the_day_brings_a_red_packet_and_a_good(self):
        sim, clk, sink = _pet(_at(2027, 2, 5, 10))
        eng = sim.festivals
        gifts = eng.find("red_packet").gifts
        goods = eng.find("spring_atmosphere").collect
        self._tick(sim, clk, 2)
        sim.pat(BODY_SPOT[0], BODY_SPOT[1], clk())
        assert len(sink.said) == 1, "先说摸头的那一句"
        assert eng.red_packets == ["bell"] and eng.spring_goods == ["dumplings"], "东西当场入口袋"
        assert sim.festivals.pocket("zh") == [("🥟", "一袋饺子"), ("🔔", "小铃铛")], (
            "口袋先列年货再列红包"
        )
        self._tick(sim, clk, 14)
        extra = sink.said[1:]
        assert [t for t in extra if t in {g.line("zh") for g in gifts}] == ["红包里是个小铃铛"], (
            f"补一句红包话：实际 {extra}"
        )
        assert [t for t in extra if t in {g.line("zh") for g in goods}] == ["置办了一袋饺子"], (
            f"再补一句年货话：实际 {extra}"
        )
        assert len(eng.red_packets) == 1 and len(eng.spring_goods) == 1
        assert sim.progress_dirty, "口袋变了，该存盘"
        sink.said.clear()
        self._tick(sim, clk, 10)
        sim.pat(BODY_SPOT[0], BODY_SPOT[1], clk())
        self._tick(sim, clk, 14)
        assert len(eng.red_packets) == 1 and len(eng.spring_goods) == 1, "当天再摸：什么都不补"

    def test_a_chat_buys_a_good_too(self):
        sim, clk, sink = _pet(_at(2027, 1, 27))
        sim.note_chat(clk())
        assert sink.said == [], "先让 AI 的回话说，年货这句等一下"
        self._tick(sim, clk, 10)
        assert sink.said == ["置办了一袋饺子"]
        assert sim.festivals.spring_goods == ["dumplings"]

    def test_leaving_goods_uncollected_costs_nothing(self):
        eager, clk_a, _ = _pet(FIRST_GOOD_DAY)
        lazy, clk_b, _ = _pet(FIRST_GOOD_DAY)
        for day in range(26, 31):
            eager.festivals.collect_spring_good(_at(2027, 1, day))
        after = _at(2027, 2, 21)
        for sim, clk in ((eager, clk_a), (lazy, clk_b)):
            clk.now = after
            sim.step(clk(), SCREEN)
            sim.pat(BODY_SPOT[0], BODY_SPOT[1], clk())
        assert eager.bond.points == lazy.bond.points, "没置办年货，羁绊一点不少"
        assert eager.bond.level == lazy.bond.level
        assert eager.mood.name == lazy.mood.name, "心情也一样"

    def test_the_pet_says_happy_new_year_at_midnight_once(self):
        sim, clk, sink = _pet(NEW_YEAR_MORNING)
        assert sim.festival_lines(clk()) is True
        assert sink.said == ["新年快乐"]
        assert sim.festival_lines(clk()) is False, "只说一次"
        focused, clk2, sink2 = _pet(NEW_YEAR_MORNING)
        focused.set_focus_manual(True, clk2())
        assert focused.festival_lines(clk2()) is False, "专注里不说"
        assert sink2.said == []
        focused.set_focus_manual(False, clk2())
        assert focused.festival_lines(clk2()) is True, "没白白用掉"
        assert sink2.said == ["新年快乐"]

    def test_a_daily_greeting_is_said_once_a_day(self):
        sim, clk, sink = _pet(_at(2027, 2, 7, 9))
        assert sim.festival_lines(clk()) is True and sink.said == ["初二啦，多吃点好吃的"]
        assert sim.festival_lines(clk()) is False

    def test_feeding_the_reunion_dinner(self):
        sim, clk, sink = _pet(EVE)
        assert sim.feed("fish", clk()) is True and sink.said == ["年年有余，真香"]
        assert sim.feed("pizza", clk()) is False, "菜单上没有的不喂"
        assert len(sim.hearts) >= 4, "喂一口出爱心"

    def test_switching_festivals_off_stops_everything_on_the_pet_too(self):
        sim, clk, sink = _pet(_at(2027, 2, 6, 10))
        sim.festivals.set_enabled(False)
        assert sim.festival_lines(clk()) is False and sink.said == []
        assert sim.feed("fish", clk()) is False
        sim.pat(BODY_SPOT[0], BODY_SPOT[1], clk())
        self._tick(sim, clk, 10)
        assert sim.festivals.pocket("zh") == [], "关着的时候摸头，口袋里什么都没有"
        sim.festivals.set_enabled(True)
        assert sim.festival_lines(clk()) is True and sink.said[-1] == "大年初一，新年好呀", (
            "打开之后照常说"
        )


# ====================================================================
# 元宵灯谜、情人节心意卡：都是固定时间戳，不写任何文件
# ====================================================================
LANTERN = _at(2027, 2, 20, 19)
VALENTINE = _at(2027, 2, 14, 10)


class TestLanternRiddles:
    """灯谜：三选一，猜对给一盏小灯笼，一天里同一条不问第二遍。"""

    def test_the_table_has_enough_riddles_and_they_fit_the_bubble(self):
        eng = FestivalEngine()
        riddles = eng.find("lantern_festival").riddles
        assert len(riddles) >= 10, "十条起步：猜几条就见底了不像个灯会"
        for riddle in riddles:
            assert 2 <= riddle.size <= 3 and 0 <= riddle.answer < riddle.size
            assert 0 < len(riddle.question()) <= 14
            assert all(0 < len(riddle.option(i)) <= 14 for i in range(riddle.size))
            assert riddle.question("en") and all(riddle.option(i, "en") for i in range(riddle.size))
            assert len(set(riddle.options_zh)) == riddle.size, "选项不重复"
        assert len({riddle.question() for riddle in riddles}) == len(riddles), "谜面不重复"

    def test_each_riddle_is_offered_once_a_day_and_only_on_the_day(self):
        eng = FestivalEngine()
        total = len(eng.find("lantern_festival").riddles)
        assert eng.riddles(LANTERN - DAY) == [] and eng.riddles(LANTERN + DAY) == []
        offered = eng.riddles(LANTERN)
        assert [(fid, index) for fid, index, _ in offered] == [
            ("lantern_festival", index) for index in range(total)
        ]
        eng.note_riddle(LANTERN, "lantern_festival", 0)
        assert [index for _, index, _ in eng.riddles(LANTERN + 60)] == list(range(1, total)), (
            "问过的今天不再问"
        )
        assert eng.riddles(_at(2028, 2, 20, 19)), "明年元宵重新问"

    def test_solving_gives_the_lantern_once_and_only_on_the_day(self):
        eng = FestivalEngine()
        reward = eng.riddle_solved(LANTERN, "lantern_festival")
        assert reward is not None and reward.id == "lantern_charm"
        assert reward.line() == "小灯笼拿好，你猜对了"
        assert eng.reward_pocket("zh") == [("🏮", "小灯笼")] and eng.reward_pocket("en") == [
            ("🏮", "Little lantern")
        ]
        assert eng.pocket("zh") == [("🏮", "小灯笼")], "口袋里也看得到"
        assert eng.riddle_solved(LANTERN + 60, "lantern_festival") is None, "已经有了一盏：不再给"
        assert eng.riddle_solved(LANTERN + DAY, "lantern_festival") is None, "过了元宵不给"
        assert eng.riddle_solved(LANTERN, "no_such_festival") is None

    def test_with_festivals_off_there_are_no_riddles(self):
        eng = FestivalEngine(enabled=False)
        assert eng.riddles(LANTERN) == []
        assert eng.riddle_solved(LANTERN, "lantern_festival") is None
        assert eng.take_card(VALENTINE) is None

    def test_it_survives_the_save_file_and_bad_data(self):
        eng = FestivalEngine()
        eng.note_riddle(LANTERN, "lantern_festival", 3)
        eng.riddle_solved(LANTERN, "lantern_festival")
        again = FestivalEngine()
        again.load_dict(eng.to_dict())
        assert [index for _, index, _ in again.riddles(LANTERN)] == [0, 1, 2] + list(
            range(4, len(eng.find("lantern_festival").riddles))
        )
        assert again.rewards == ["lantern_charm"]
        broken = FestivalEngine()
        broken.load_dict(
            {"rewards": "x", "riddle_asked": [1, None, "2027-02-20:lantern_festival:0"]}
        )
        assert broken.rewards == [] and broken._riddle_asked == ["2027-02-20:lantern_festival:0"]

    def test_riddles_from_your_own_table_override_and_broken_ones_are_skipped(self, tmp_path):
        table = {
            "events": [
                {
                    "id": "lantern_festival",
                    "name": "灯节",
                    "start": "02-20",
                    "end": "02-20",
                    "reward": {"id": "candy", "emoji": "🍬", "label_zh": "一颗糖"},
                    "riddles": [
                        {"q": "站着写，躺着也能写", "options": ["代码", "梦"], "answer": 0},
                        {"q": "只有两个选项答案却是 5", "options": ["甲", "乙"], "answer": 5},
                        {"q": "答案没写", "options": ["甲", "乙", "丙"]},
                        {"q": "一个选项都没有", "options": [], "answer": 0},
                        "不是一条灯谜",
                        {
                            "q": {"zh": "白天睡夜里醒", "en": "Asleep by day"},
                            "options": [{"zh": "咖啡"}, {"zh": "熬夜"}, {"zh": "鼠标"}],
                            "answer": 1,
                        },
                    ],
                }
            ]
        }
        (tmp_path / "festivals.json").write_text(
            json.dumps(table, ensure_ascii=False), encoding="utf-8"
        )
        eng = FestivalEngine(home=tmp_path)
        offered = eng.riddles(LANTERN)
        assert [(index, riddle.question(), riddle.size) for _, index, riddle in offered] == [
            (0, "站着写，躺着也能写", 2),
            (1, "白天睡夜里醒", 3),
        ], "写坏的三条跳过，其余照留（序号是剩下的第几条）"
        second = offered[1][2]
        assert second.question("en") == "Asleep by day", "写了英文谜面：要英文给英文"
        assert second.answer_text() == "熬夜" and second.answer_text("en") == ""
        assert second.option(1) == "熬夜" and second.option(9) == "", "没写英文选项：要英文也给中文"
        assert offered[0][2].question("en") == "站着写，躺着也能写", "没写英文：回退中文"
        assert eng.riddle_solved(LANTERN, "lantern_festival").pocket("zh") == ("🍬", "一颗糖")
        assert eng.pocket("zh") == [("🍬", "一颗糖")], "主目录的表把内置的元宵整个盖掉了"


class TestValentineCard:
    """情人节心意卡：一年给一次，只在那天。"""

    def test_the_card_comes_once_a_year_and_only_on_the_day(self):
        eng = FestivalEngine()
        assert eng.take_card(VALENTINE - DAY) is None
        card = eng.take_card(VALENTINE)
        assert card is not None and card.id == "valentine"
        assert card.lines_for("zh") == ("今天好多人在送花", "你忙你的，我陪着")
        assert eng.take_card(VALENTINE + 3600) is None, "一天只给一张"
        assert eng.take_card(VALENTINE - 60) is None, "把钟拨回去也不给第二张"
        assert eng.take_card(_at(2028, 2, 14, 10)) is not None, "明年再来一张"

    def test_it_survives_the_save_file_and_a_restart(self):
        eng = FestivalEngine()
        assert eng.take_card(VALENTINE) is not None
        again = FestivalEngine()
        again.load_dict(eng.to_dict())
        assert again.take_card(VALENTINE + 7200) is None, "同一天重启：不再给"
        assert again.take_card(VALENTINE + DAY) is None
        broken = FestivalEngine()
        broken.load_dict({"card_days": "x"})
        assert broken.take_card(VALENTINE) is not None
