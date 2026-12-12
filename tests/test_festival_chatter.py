"""节日闲话：圆周率日它背数字，背着背着睡着了。

节日表里怎么写（``chatter``、``doze``），节日引擎怎么一句一句发，sim 什么时候说、
什么时候不说，最后那一觉什么时候睡、什么时候不睡。所有时刻都是固定时间戳。
"""

from __future__ import annotations

import random
import time

import pytest
from conftest import Clock, Recorder

from deskling.behavior.festivals import Festival, FestivalEngine, _parse_festival, full_day
from deskling.behavior.sim import BUBBLE_AREA, Bounds, PetSim
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus

# 圆周率的前六十位小数，用来核对内置表里的数字没抄错
PI = "3.14159265358979323846264338327950288419716939937510582097494459"
SCREEN = Bounds(0, 1920, 1080)
STEP = 0.07


def at_day(month, day, hour=12):
    """一个固定年份里这一天的某个钟点（本地时间）。"""
    return time.mktime((1970, month, day, hour, 0, 0, 0, 0, -1))


def pi_day(hour=12):
    return at_day(3, 14, hour)


def breathe_day(hour=9):
    """525「我爱我」：说三句闲话，说完做一分钟深呼吸。"""
    return at_day(5, 25, hour)


def breathe_lines():
    eng = FestivalEngine()
    day = next(ev for ev in eng._events if ev.id == "wellbeing_day")
    return list(day.chatter_for("zh"))


def digits(text):
    """一句闲话里的数字（省略号和睡着的那一声不算）。"""
    return "".join(ch for ch in text if ch.isdigit() or ch == ".")


TABLE = (
    Festival(id="ones", name="一", start="03-01", end="03-01", chatter={"zh": ("一", "二", "三")}),
    Festival(
        id="sleepy", name="二", start="03-02", end="03-02", chatter={"zh": ("甲", "乙")}, doze=True
    ),
)


# ---------------------------------------------------------------- 节日表里怎么写
def test_the_entry_is_read_the_way_lines_are():
    entry = _parse_festival(
        {
            "id": "x",
            "name": "甲",
            "start": "03-01",
            "end": "03-01",
            "chatter": {"zh": [" 一 ", "", None, 3, "二"], "en": "不是列表", "ja": []},
            "doze": True,
        }
    )
    assert entry.chatter == {"zh": ("一", "二")}, "空值和数字不算一句话"
    assert entry.doze is True
    bare = {"id": "y", "name": "乙", "start": "03-01", "end": "03-01"}
    assert _parse_festival(bare).chatter == {} and _parse_festival(bare).doze is False


def test_a_missing_language_falls_back_to_the_other_one():
    def one(chatter):
        return Festival(id="x", name="甲", start="03-01", end="03-01", chatter=chatter)

    assert one({"en": ("a",)}).chatter_for("zh") == ("a",)
    assert one({"zh": ("甲",)}).chatter_for("en") == ("甲",)
    both = one({"zh": ("甲",), "en": ("a",)})
    assert both.chatter_for("zh") == ("甲",) and both.chatter_for("en-US") == ("a",)
    assert one({}).chatter_for("zh") == () and one({}).chatter_for("en") == ()


# ---------------------------------------------------------------- 引擎怎么发句
def test_lines_come_in_order_once_a_day_with_a_gap():
    eng = FestivalEngine(events=TABLE)
    noon = at_day(3, 1)
    assert eng.take_chatter(noon, "zh") == ("一", "")
    assert eng.take_chatter(noon + 29, "zh") is None, "两句之间要隔开"
    assert eng.take_chatter(noon + 30, "zh") == ("二", "")
    assert eng.take_chatter(noon + 60, "zh") == ("三", ""), "没标打盹的，最后一句也只是最后一句"
    assert eng.take_chatter(noon + 600, "zh") is None, "一天只说一遍"
    assert eng.take_chatter(at_day(3, 5), "zh") is None, "没有节日的日子什么都没有"
    assert eng.take_chatter(at_day(3, 2, 3), "zh") == ("甲", ""), "别的节日有它自己的一组话"
    next_year = time.mktime((1971, 3, 1, 12, 0, 0, 0, 0, -1))
    assert eng.take_chatter(next_year, "zh") == ("一", ""), "第二年从头说"


def test_the_last_line_of_a_dozy_festival_asks_for_a_nap():
    eng = FestivalEngine(events=TABLE)
    noon = at_day(3, 2)
    assert eng.take_chatter(noon, "zh") == ("甲", "")
    assert eng.take_chatter(noon + 30, "zh") == ("乙", "doze")
    assert eng.take_chatter(noon + 60, "zh") is None


def test_switched_off_nothing_is_taken_and_nothing_is_used_up():
    off = FestivalEngine(events=TABLE, enabled=False)
    noon = at_day(3, 1)
    assert off.take_chatter(noon, "zh") is None
    assert off.to_dict()["chattered"] == {}
    off.set_enabled(True)
    assert off.take_chatter(noon, "zh") == ("一", ""), "关着的时候不算说过"


def test_how_far_it_got_is_saved_and_picked_up_again():
    eng = FestivalEngine(events=TABLE)
    noon = at_day(3, 1)
    eng.take_chatter(noon, "zh")
    eng.take_chatter(noon + 30, "zh")
    day = full_day(noon)
    assert eng.to_dict()["chattered"] == {day + ":ones": 2}

    again = FestivalEngine(events=TABLE)
    again.load_dict(eng.to_dict())
    assert again.take_chatter(noon + 60, "zh") == ("三", ""), "接着往下说，不从头来"
    assert again.take_chatter(noon + 120, "zh") is None

    mended = FestivalEngine(events=TABLE)
    mended.load_dict({"chattered": {day + ":ones": "x", day + ":sleepy": -2}})
    assert mended._chattered == {day + ":sleepy": 0}, "写坏的那条不要，别的照留"
    for junk in (None, "x", 7, [], {"chattered": "abc"}, {"chattered": [1]}):
        fresh = FestivalEngine(events=TABLE)
        fresh.load_dict(junk)
        assert fresh._chattered == {}


def test_only_the_most_recent_days_are_remembered():
    every_day = (
        Festival(id="daily", name="每天", start="03-01", end="04-30", chatter={"zh": ("一",)}),
    )
    eng = FestivalEngine(events=every_day)
    first = at_day(3, 1)
    for n in range(45):
        assert eng.take_chatter(first + n * 86400, "zh") == ("一", "")
    kept = eng.to_dict()["chattered"]
    assert len(kept) == eng.CHATTER_KEPT == 40
    assert full_day(first) + ":daily" not in kept
    assert full_day(first + 44 * 86400) + ":daily" in kept

    bloated = FestivalEngine(events=every_day)
    bloated.load_dict({"chattered": {f"day-{n:02d}:x": 1 for n in range(50)}})
    assert len(bloated._chattered) == 40 and "day-00:x" not in bloated._chattered


def test_winding_the_clock_back_does_not_restart_what_was_said():
    eng = FestivalEngine(events=TABLE)
    noon = at_day(3, 1)
    assert eng.take_chatter(noon, "zh") == ("一", "")
    assert eng.take_chatter(at_day(3, 1, 9), "zh") is None, "拨回上午也不重说"
    assert eng.take_chatter(noon + 30, "zh") == ("二", "")


# ---------------------------------------------------------------- 内置的那一组
def pi_lines(lang="zh"):
    eng = FestivalEngine()
    return eng.find("pi_day").chatter_for(lang)


def test_pi_day_recites_the_real_thing():
    eng = FestivalEngine()
    (event,) = eng.active(pi_day())
    assert event.id == "pi_day" and event.display_name("en") == "Pi Day" and event.doze is True
    for lang in ("zh", "en"):
        words = event.chatter_for(lang)
        assert len(words) == 8, lang
        assert all(0 < len(word) <= (14 if lang == "zh" else 40) for word in words), lang
        cursor = 0
        for word in words:
            if not any(ch.isdigit() for ch in word):
                continue
            found = PI.find(digits(word), cursor)
            assert found >= 0, (lang, word, "和真的圆周率对不上")
            cursor = found
        assert words[-1].endswith("zzz"), (lang, "最后一句是睡着了")
    assert event.chatter_for("zh")[0] == "圆周率，背给你听"
    assert event.chatter_for("en")[0] == "Pi. Reciting it for you"


def test_the_rest_of_the_built_in_table_has_no_chatter():
    eng = FestivalEngine()
    with_words = ("pi_day", "wellbeing_day", "children_day", "dragon_boat")
    for ev in eng._events:
        if ev.id not in with_words:
            assert ev.chatter_for("zh") == () and ev.chatter_for("en") == (), ev.id
    day = time.mktime((2027, 1, 1, 12, 0, 0, 0, 0, -1))
    for _ in range(365):
        for ev in eng.active(day):
            assert all(len(word) <= 14 for word in ev.chatter_for("zh"))
            assert all(len(word) <= 40 for word in ev.chatter_for("en"))
        day += 86400


def test_the_confession_matches_how_close_you_are():
    """520 的表白按羁绊级挑：处到哪一步说几分；不轮换，一年是同一个说法。"""
    eng = FestivalEngine()
    conf = next(ev for ev in eng._events if ev.id == "confession_day")
    assert not conf.lines_for(), "普通见面话没配：表白只从分级的那组里挑"
    assert not conf.lines_for("en")
    for level in range(1, 7):
        line = conf.stage_line(level, "zh")
        assert line and len(line) <= 14, (level, line)
        assert conf.stage_line(level, "en"), level
    assert conf.stage_line(None, "zh") == "", "不知道级数就交回普通见面话的路"
    assert conf.stage_line(0, "zh") == conf.stage_line(1, "zh"), "比配的最低级还低就用最低级"
    assert conf.stage_line(2, "zh") != conf.stage_line(1, "zh")
    assert conf.stage_line(99, "zh") == conf.stage_line(6, "zh"), "比最高级还高就用最高级"

    noon = time.mktime((2027, 5, 20, 9, 0, 0, 0, 0, -1))
    fest = eng.take_greeting(noon)
    assert fest is not None and fest.id == "confession_day"
    first = eng.greeting_line(fest, "zh", bond_level=3)
    again = eng.greeting_line(fest, "zh", bond_level=3)
    assert first == conf.stage_line(3, "zh"), "说分级的那句"
    assert first == again, "不轮换：处到哪一步说哪句，一年是同一个说法"
    assert eng.greeting_line(fest, "zh") == "", "不知道级数就没有见面话（交回去重新走轮换也没句子）"


def test_the_breathing_day_ends_in_a_breath_not_a_nap():
    """525 的闲话说完接的是深呼吸，不是打盹；这一天还递心意卡。"""
    eng = FestivalEngine()
    day = next(ev for ev in eng._events if ev.id == "wellbeing_day")
    assert day.breath and day.card and not day.doze
    noon = time.mktime((2027, 5, 25, 9, 0, 0, 0, 0, -1))
    first = eng.take_chatter(noon, "zh")
    assert first is not None and first[1] == ""
    second = eng.take_chatter(noon + 30, "zh")
    assert second is not None and second[1] == ""
    last = eng.take_chatter(noon + 60, "zh")
    assert last is not None and last[1] == "breath", "最后一句说完，做深呼吸"
    assert eng.take_chatter(noon + 600, "zh") is None


# ---------------------------------------------------------------- sim 什么时候说
def _pet(clock, enabled=True, cfg=None, lang="zh"):
    """圆周率日的一只猫，站在屏幕中间发着呆。记下每一句话和说它的时刻。"""
    sink = Recorder()
    bus = EventBus()
    said = []
    bus.subscribe("pet.said", lambda ev: said.append((ev.at, ev.data["text"])))
    sim = PetSim(
        "cat",
        "f",
        True,
        sink=sink,
        bus=bus,
        rng=random.Random(7),
        clock=clock,
        config=config_from_dict(cfg or {}, env={}),
        festivals=FestivalEngine(enabled=enabled),
    )
    sim.set_language(lang, force=True)
    sim.PAUSE_CHANCE = 0.0
    sim.place_at(960, SCREEN.bottom + 1)
    sim.set_state("idle", 3600)
    return sim, said


def recited(said, lines=None):
    return [text for _, text in said if text in (lines or pi_lines())]


def run(sim, clock, seconds, idle=0.0, watch=None):
    """往前走若干秒。``watch`` 每拍看一眼，返回一个标签或者 None；每种标签头一回
    出现的时刻记在返回的字典里。"""
    seen = {}
    for _ in range(int(seconds / STEP)):
        clock.advance(STEP)
        sim.step(clock(), SCREEN, idle)
        if watch is not None:
            mark = watch(sim)
            if mark and mark not in seen:
                seen[mark] = clock.now
    return seen


def napping(sim):
    return sim.state == "sleep" and sim._sleep_kind == "nap"


def yawning(sim):
    return sim._overlay is not None and sim._overlay[0] == "yawn"


def first_mark(sim):
    """背数字那一段里先记打哈欠、再记躺下（两件事一前一后，不挨着）。"""
    if yawning(sim):
        return "yawn"
    return "slept" if napping(sim) else None


def until(said, text, sim, clock, seconds, idle=0.0):
    """往前走到说了 ``text`` 那一句为止，最多走 ``seconds`` 这么久。返回走没走到。"""
    for _ in range(int(seconds / STEP)):
        if any(t == text for _, t in said):
            return True
        clock.advance(STEP)
        sim.step(clock(), SCREEN, idle)
    return any(t == text for _, t in said)


def test_it_recites_line_by_line_and_falls_asleep_at_the_end():
    clock = Clock(pi_day())
    sim, said = _pet(clock)
    marks = run(sim, clock, 420, watch=first_mark)
    assert recited(said) == list(pi_lines()), "八句都说了，按顺序，一遍"
    start = pi_day()
    times = [at for at, text in said if text in pi_lines()]
    assert times[0] - start < 60, "露面没多久就开始"
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(30 <= gap <= 40 for gap in gaps), gaps
    assert set(marks) == {"yawn", "slept"}, "最后一句之后打了个哈欠，躺下了"
    assert times[-1] + 6 <= marks["yawn"] <= times[-1] + 9, "最后一句说完，隔一小会儿才打哈欠"
    assert marks["slept"] - marks["yawn"] < 3, "哈欠打完就躺下"
    assert sim.state != "sleep", "那一觉是平时的小憩，到点自己起来"
    assert sim.festivals.to_dict()["chattered"] == {full_day(start) + ":pi_day": 8}


@pytest.mark.parametrize("how", ["away", "focus", "quiet_hours", "past_bedtime"])
def test_no_reciting_when_it_would_be_rude(how):
    cfg = (
        {"behavior": {"quiet_hours_start": "00:00", "quiet_hours_end": "23:59"}}
        if how == "quiet_hours"
        else {}
    )
    # 这天是周六，凌晨一点已经过了周末的就寝时间
    clock = Clock(pi_day(1) if how == "past_bedtime" else pi_day())
    idle = 900.0 if how == "away" else 0.0
    sim, said = _pet(clock, cfg=cfg)
    if how == "focus":
        sim.set_focus_manual(True, clock.now)
    run(sim, clock, 300, idle=idle)
    assert recited(said) == [], how
    assert sim.festivals.to_dict()["chattered"] == {}, "没说的也不算说过"


def test_switching_festivals_off_stops_it_and_on_it_goes_on():
    clock = Clock(pi_day())
    sim, said = _pet(clock)
    assert until(said, pi_lines()[2], sim, clock, 150)
    assert recited(said) == list(pi_lines()[:3])
    sim.festivals.set_enabled(False)
    run(sim, clock, 150)
    assert recited(said) == list(pi_lines()[:3]), "关了节日就不背了"
    sim.festivals.set_enabled(True)
    assert until(said, pi_lines()[3], sim, clock, 120), "开了接着往下背，不从头来"
    assert recited(said)[:4] == list(pi_lines()[:4])


def test_it_picks_up_where_it_left_off():
    clock = Clock(pi_day())
    sim, said = _pet(clock)
    sim.festivals.load_dict({"chattered": {full_day(clock.now) + ":pi_day": 3}})
    assert until(said, pi_lines()[3], sim, clock, 90)
    assert recited(said) == [pi_lines()[3]], "前三句重启之前已经说过了"


def test_in_english_it_recites_the_english_lines():
    clock = Clock(pi_day())
    sim, said = _pet(clock, lang="en")
    english = pi_lines("en")
    assert until(said, english[0], sim, clock, 60)
    assert recited(said, english)[:1] == [english[0]]
    assert recited(said) == [], "界面是英文时不冒中文"


@pytest.mark.parametrize("day", [13, 15])
def test_the_other_days_nothing_is_recited(day):
    clock = Clock(at_day(3, day))
    sim, said = _pet(clock)
    run(sim, clock, 240)
    assert recited(said) == [] and sim.festivals.to_dict()["chattered"] == {}


def test_reciting_draws_no_random_numbers():
    class NoDice:
        def __getattr__(self, name):
            raise AssertionError(f"背数字不该抽随机数，抽了 {name}")

    clock = Clock(pi_day())
    sim, said = _pet(clock)
    assert until(said, pi_lines()[0], sim, clock, 60)
    sim._rng = NoDice()
    clock.advance(31)
    sim._chatter_probe = 0.0
    sim._chatter_tick(clock.now, lambda: 0.0)
    assert recited(said) == list(pi_lines()[:2])


# ---------------------------------------------------------------- 最后那一觉
def nearly_done(clock):
    """只剩最后一句没说的猫。返回 (sim, 说过的话)。"""
    sim, said = _pet(clock)
    sim.festivals.load_dict({"chattered": {full_day(clock.now) + ":pi_day": 7}})
    assert until(said, pi_lines()[-1], sim, clock, 90), "最后一句说出来了"
    return sim, said


def assert_no_nap(sim, clock):
    for _ in range(int(60 / STEP)):
        clock.advance(STEP)
        sim.step(clock(), SCREEN, 0.0)
        assert sim.state != "sleep", "这一觉不该睡"
    assert sim._doze_at is None and not sim._dozing


@pytest.mark.parametrize("how", ["pat", "call", "focus"])
def test_a_pat_a_call_or_focus_after_the_last_line_means_no_nap(how):
    clock = Clock(pi_day())
    sim, _ = nearly_done(clock)
    run(sim, clock, 2)
    if how == "pat":
        assert sim.pat(66, BUBBLE_AREA + 10, now=clock())
    elif how == "call":
        sim.command("come", now=clock(), cursor_x=1500)
    else:
        sim.set_focus_manual(True, clock())
    assert_no_nap(sim, clock)


def test_holding_it_after_the_last_line_means_no_nap():
    clock = Clock(pi_day())
    sim, _ = nearly_done(clock)
    run(sim, clock, 2)
    assert sim.start_purr(66, BUBBLE_AREA + 10, now=clock())
    run(sim, clock, 1)
    sim.stop_purr(clock())
    assert_no_nap(sim, clock)


def test_a_little_action_in_the_way_only_delays_the_nap():
    clock = Clock(pi_day())
    sim, _ = nearly_done(clock)
    run(sim, clock, 4)
    listen_until = clock.now + 3.2
    sim._set_overlay("listen", listen_until, clock.now)  # 正好赶上一个侧耳听
    slept = run(sim, clock, 40, watch=lambda s: "slept" if napping(s) else None)
    assert slept, "等侧耳听完了还是睡了"
    assert listen_until <= slept["slept"] <= listen_until + 4
    assert sim._overlay is None or sim._overlay[0] != "listen"


def test_waiting_too_long_means_no_nap():
    clock = Clock(pi_day())
    sim, _ = nearly_done(clock)
    run(sim, clock, 2)
    sim._set_overlay("listen", clock.now + 3600, clock.now)  # 一个做不完的小动作
    run(sim, clock, PetSim.DOZE_DELAY_SEC + PetSim.DOZE_WAIT_SEC + 10)
    assert sim.state != "sleep" and sim._doze_at is None, "等太久就不睡了"


def test_clearing_the_records_starts_the_reciting_over():
    clock = Clock(pi_day())
    sim, said = _pet(clock)
    assert until(said, pi_lines()[1], sim, clock, 120)
    assert sim.festivals.to_dict()["chattered"]
    sim.forget_data(("festivals",))
    assert sim.festivals.to_dict()["chattered"] == {}
    run(sim, clock, 40)
    lines = pi_lines()
    assert recited(said) == [lines[0], lines[1], lines[0]], "清掉记录之后从头背"


# ---------------------------------------------------------------- 525 的深呼吸
def breathing(sim):
    return sim.state == "breathe"


def test_it_breathes_for_about_a_minute_and_stops():
    """三句闲话说完，隔一小会儿闭眼呼吸；四轮方形呼吸做完，自己回发呆。"""
    clock = Clock(breathe_day())
    sim, said = _pet(clock)
    seen = {}
    was_breathing = False
    for _ in range(int(400 / STEP)):
        clock.advance(STEP)
        sim.step(clock(), SCREEN, 0.0)
        if sim.state == "breathe":
            was_breathing = True
            seen.setdefault("breathing", clock.now)
        elif was_breathing and sim.state == "idle":
            seen.setdefault("done", clock.now)
            break
    assert recited(said, breathe_lines()) == list(breathe_lines()), "三句都说完，按顺序"
    assert "breathing" in seen, "闲话说完它开始呼吸"
    last = max(at for at, text in said if text in breathe_lines())
    assert seen["breathing"] - last >= PetSim.BREATH_DELAY_SEC - STEP
    assert "done" in seen, "呼吸完自己收工"
    total = seen["done"] - seen["breathing"]
    assert 0.9 * PetSim.BREATH_SEC <= total <= 1.2 * PetSim.BREATH_SEC, (
        f"呼吸一口约一分钟，实际 {total:.1f} 秒"
    )
    assert sim.state == "idle" and sim._breath_at is None


def test_breathing_runs_one_second_per_frame():
    """呼吸的节拍是一帧一秒：动画帧间隔收敛到 BREATH_MS。切换进去的那一拍还是
    旧状态的帧率，下一拍才对齐，所以从第二拍看起。"""
    clock = Clock(breathe_day())
    sim, _ = _pet(clock)
    rate = []
    for _ in range(int(300 / STEP)):
        clock.advance(STEP)
        sim.step(clock(), SCREEN, 0.0)
        if sim.state == "breathe":
            rate.append(sim.anim_ms)
    assert rate, "闲话说完它开始呼吸"
    assert set(rate[1:]) == {PetSim.BREATH_MS}, "呼吸全程一帧一秒，跟着节拍走"


def test_a_pat_before_it_starts_cancels_the_breath():
    """最后一句之后、开始之前你摸了它，这一口就不做了——互动优先。"""
    clock = Clock(breathe_day())
    sim, said = _pet(clock)
    last = breathe_lines()[-1]
    assert until(said, last, sim, clock, 200)
    assert sim.pat(66, BUBBLE_AREA + 10, now=clock()), "先摸它一下"
    run(sim, clock, PetSim.BREATH_DELAY_SEC + 30)
    assert sim.state != "breathe", "摸过就不呼吸了"
    assert sim._breath_at is None


def test_breathing_stops_when_touched_midway():
    """呼吸做到一半被摸：直接收，不接着做——呼吸是陪着做的事，不是要打卡的功课。"""
    clock = Clock(breathe_day())
    sim, said = _pet(clock)
    marks = run(sim, clock, 300, watch=lambda s: "breathing" if breathing(s) else None)
    assert "breathing" in marks
    assert sim.pat(66, BUBBLE_AREA + 10, now=clock())
    assert sim.state != "breathe", "摸一下状态就换走了"
    run(sim, clock, 5)
    assert sim.state != "breathe", "也不会再回去做完"


def test_the_breathe_pose_matches_the_box_rhythm():
    """深呼吸的帧跟着方形呼吸走：16 帧一轮，吸满在第 4 帧顶到峰值，前后对称。"""
    from deskling.render.poses import BREATH_FRAMES, BREATH_HOLD_LEVEL, POSES

    frames = POSES["breathe"]
    assert len(frames) == BREATH_FRAMES == 16
    half = BREATH_FRAMES // 4
    br = [f["br"] for f in frames]
    assert br[0] > 1.0 and br[half - 1] == round(1.0 + BREATH_HOLD_LEVEL, 4), "吸气四拍鼓到顶"
    assert all(b == round(1.0 + BREATH_HOLD_LEVEL, 4) for b in br[half : half * 2]), "屏住四拍"
    assert br[half * 2] < br[half * 2 - 1] or br[half * 2] <= br[half * 2 - 1], "呼气开始往下走"
    assert br[-1] == 1.0, "停四拍回到原样"
    assert br[half * 2 : half * 3] == sorted(br[half * 2 : half * 3], reverse=True), "呼气只往下"
    assert all(f["eye"] == "closed" for f in frames), "全程闭着眼"
