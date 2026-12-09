"""愚人节：它跟你开两个小小的玩笑，开完自己先笑。

节日表里怎么写（``fools``、``laugh``），节日引擎怎么记「今年开过了」，sim 什么时候开、
什么时候不开，窗口怎么画那三秒「乱码」和那一下翻面。所有时刻都是固定时间戳。
"""

from __future__ import annotations

import random
import time

import pytest
from conftest import Clock, Recorder
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from test_stage_wiring import STEP, Stage, _at

from deskling.behavior.festivals import (
    FOOL_ACTS,
    GARBLE_PIECES,
    Festival,
    FestivalEngine,
    Fool,
    _parse_festival,
    garbled,
)
from deskling.behavior.sim import Bounds, PetSim
from deskling.characters import accessories
from deskling.core import i18n
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA
from deskling.render.motion import FOOL_FLIP_LIFT_PX, fool_flip
from deskling.ui import pet_window

SCREEN = Bounds(0, 1920, 1080)
YEAR = 2000  # 测试用的年份：存档里记的就是它。前后拨一年都还在 Windows 的 mktime 范围里
REVEAL_ZH, REVEAL_EN = "逗你玩呢，我好好的", "Just kidding, I'm fine"
FLIP_ZH, FLIP_EN = "翻了个面，毫发无伤", "Flipped over! Not a scratch"
LAUGH_ZH, LAUGH_EN = "嘿嘿，愚人节快乐", "Hehe, happy April Fools'"


def at(hour=12, day=1, year=YEAR):
    """四月头一天（固定年份）的某个钟点，或者它前后随便哪一天。"""
    return time.mktime((year, 4, day, hour, 0, 0, 0, 0, -1))


def has_cjk(text: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in text)


def pieces_used(text: str, tell: str) -> int:
    """那句「乱码」拼了几个字（去掉破绽再数；下面测试用的字里只有 meow 不是一个字符）。"""
    stripped = text.replace(tell, "")
    return stripped.count("meow") + len(stripped.replace("meow", ""))


GARBLE = Fool(
    id="garble",
    act="garble",
    reveal_zh="逗你玩呢",
    reveal_en="Just kidding",
    pieces_zh=("#", "%", "喵"),
    pieces_en=("#", "%", "meow"),
    tell_zh="嘻嘻",
    tell_en="hehe",
)
FLIP = Fool(id="flip", act="flip", reveal_zh="翻了个面", reveal_en="Flipped")
TABLE = (
    Festival(
        id="jokes",
        name="愚人节",
        start="04-01",
        end="04-01",
        fools=(GARBLE, FLIP),
        laugh=("哈哈", "Ha ha"),
    ),
)


def builtin():
    """内置表里的愚人节。"""
    return FestivalEngine().find("fools_day")


# ---------------------------------------------------------------- 节日表里怎么写
def test_the_entry_is_read_and_the_ones_it_cannot_play_are_skipped():
    raw = [
        "不是对象",
        {
            "id": "a",
            "act": "garble",
            "reveal": {"zh": "甲", "en": "A"},
            "pieces": {"zh": ["#"], "en": ["%"]},
        },
        {"id": "b", "act": "flip", "reveal": "乙"},
        {"id": "c", "act": "dance", "reveal": "丙"},  # 不认识的花样
        {"id": "d", "act": "flip"},  # 没写交代那句
        {"id": "e", "act": "garble", "reveal": "戊"},  # 装乱码却没给字
        {"id": "e", "act": "flip", "reveal": "己"},  # 前面那个 e 被跳过了，没占住 id：这个算数
        {"id": "f", "act": "flip", "reveal": "庚"},
        {"id": "a", "act": "flip", "reveal": "辛"},  # id 重复：留排在前面那个
    ]
    entry = _parse_festival(
        {
            "id": "x",
            "name": "甲",
            "start": "04-01",
            "end": "04-01",
            "fools": raw,
            "laugh": {"zh": "哈", "en": "Ha"},
        }
    )
    assert [(f.id, f.act) for f in entry.fools] == [
        ("a", "garble"),
        ("b", "flip"),
        ("e", "flip"),
        ("f", "flip"),
    ]
    assert entry.fools[0].pieces("zh") == ("#",) and entry.fools[0].pieces("en") == ("%",)
    assert entry.fools[0].tell("en") == "", "没写破绽就没有"
    assert entry.fools[1].reveal("zh") == "乙" and entry.fools[1].reveal("en") == "乙", (
        "没配英文就说中文"
    )
    assert (
        entry.laugh == ("哈", "Ha")
        and entry.laugh_for("en-US") == "Ha"
        and entry.laugh_for("zh") == "哈"
    )
    bare = {
        "id": "y",
        "name": "乙",
        "start": "04-01",
        "end": "04-01",
        "fools": "不是列表",
        "laugh": 7,
    }
    assert _parse_festival(bare).fools == () and _parse_festival(bare).laugh == ()
    spoken = _parse_festival(
        {"id": "z", "name": "丙", "start": "04-01", "end": "04-01", "laugh": "哈哈"}
    )
    assert spoken.laugh == ("哈哈", ""), "笑的那句直接写成字符串算中文"


def test_the_feigned_text_is_made_of_its_pieces_and_always_carries_the_tell():
    for lang, pieces, tell in (("zh", set("#%喵"), "嘻嘻"), ("en", set("#%meow"), "hehe")):
        seen = set()
        for seed in range(60):
            text = garbled(GARBLE, lang, random.Random(seed))
            assert tell in text, (lang, text, "破绽一定在")
            assert all(ch in pieces for ch in text.replace(tell, "")), (lang, text)
            assert pieces_used(text, tell) == GARBLE_PIECES, (lang, text)
            seen.add(text)
        assert len(seen) > 20, lang  # 每回拼得都不一样
    one_side = Fool(id="g", act="garble", reveal_zh="甲", pieces_zh=("#", "@"), tell_zh="嘻嘻")
    assert garbled(one_side, "en", random.Random(1)) == garbled(one_side, "zh", random.Random(1)), (
        "英文没配就用中文的"
    )
    bare = Fool(id="g", act="garble", reveal_zh="甲")
    assert garbled(bare, "zh") == "", "没给字就拼不出来（节日表里这样的条目根本读不进来）"


def test_the_builtin_day_has_two_gentle_jokes_with_short_words():
    event = builtin()
    assert event.name == "愚人节" and event.display_name("en") == "April Fools' Day"
    assert event.start == event.end == "04-01" and event.accessory is None and event.effect is None
    assert event.chatter == {} and event.card is False, "只是开两个玩笑，不添别的东西"
    assert [(f.id, f.act) for f in event.fools] == [("garble", "garble"), ("flip", "flip")]
    assert set(FOOL_ACTS) == {"garble", "flip"}
    first, second = event.fools
    for lang, limit in (("zh", 14), ("en", 40)):
        words = [first.reveal(lang), second.reveal(lang), event.laugh_for(lang)]
        assert all(0 < len(word) <= limit for word in words), (lang, words)
        text = garbled(first, lang, random.Random(3))
        assert first.tell(lang) in text and len(text) <= limit
        assert has_cjk(text) == (lang == "zh"), "英文界面不冒中文"
    assert (first.reveal("zh"), second.reveal("zh")) == (REVEAL_ZH, FLIP_ZH)
    assert (first.reveal("en"), second.reveal("en")) == (REVEAL_EN, FLIP_EN)
    assert (event.laugh_for("zh"), event.laugh_for("en")) == (LAUGH_ZH, LAUGH_EN)
    assert has_cjk(event.laugh_for("zh")) and not has_cjk(second.reveal("en"))
    eng = FestivalEngine()
    for other in (at() - 86400, at(day=2), at(day=2) + 86400 * 300):  # 前一天、后一天、隔年的二月
        assert eng.fools_pending(other) == (), "别的日子没有玩笑"
        assert eng.laugh_for(other) == ""
    for ev in eng._events:
        if ev.id != "fools_day":
            assert ev.fools == () and ev.laugh == (), ev.id


# ---------------------------------------------------------------- 引擎怎么记
def test_a_joke_is_played_once_a_year_and_it_is_written_down():
    eng = FestivalEngine(events=TABLE)
    assert eng.fools_pending(at()) == (GARBLE, FLIP), "按表里的先后"
    assert eng.laugh_for(at()) == "哈哈" and eng.laugh_for(at(), "en") == "Ha ha"
    eng.note_fool(at(), "garble")
    assert eng.fools_pending(at(20)) == (FLIP,), "拨到晚上也不重开"
    assert eng.fools_pending(at(9)) == (FLIP,), "拨回上午也不重开"
    assert eng.to_dict()["fooled"] == {"garble": str(YEAR)}
    eng.note_fool(at(21), "flip")
    assert eng.fools_pending(at(22)) == (), "两个都开过了"
    assert eng.fools_pending(at(year=YEAR + 1)) == (GARBLE, FLIP), "第二年从头来"
    assert eng.fools_pending(at(year=YEAR - 1)) == (GARBLE, FLIP), "拨回去年：那年没开过的照开"


def test_switched_off_nothing_is_pending_and_nothing_is_used_up():
    off = FestivalEngine(events=TABLE, enabled=False)
    assert off.fools_pending(at()) == () and off.laugh_for(at()) == ""
    off.set_enabled(True)
    assert off.fools_pending(at()) == (GARBLE, FLIP), "关着的时候不算开过"


def test_which_ones_were_played_survive_the_save_file_and_bad_data_is_dropped():
    eng = FestivalEngine(events=TABLE)
    eng.note_fool(at(), "garble")
    again = FestivalEngine(events=TABLE)
    again.load_dict(eng.to_dict())
    assert again.fools_pending(at(3)) == (FLIP,) and again.to_dict()["fooled"] == {
        "garble": str(YEAR)
    }

    mended = FestivalEngine(events=TABLE)
    mended.load_dict(
        {
            "fooled": {
                "garble": str(YEAR),
                " flip ": "  ",
                "": str(YEAR),
                "x": 7,
                "y": None,
                "z": 1970.5,
            }
        }
    )
    assert mended._fooled == {"garble": str(YEAR), "x": "7"}, "写坏的不要，别的照留"
    for junk in ({"fooled": "abc"}, {"fooled": ["garble"]}, {}):
        fresh = FestivalEngine(events=TABLE)
        fresh.note_fool(at(), "garble")
        fresh.load_dict(junk)
        assert fresh._fooled == {}, "存档里没有这一段（或者写坏了）就是没开过"
    kept = FestivalEngine(events=TABLE)
    kept.note_fool(at(), "garble")
    for not_a_save in (None, "x", 7, []):
        kept.load_dict(not_a_save)
        assert kept._fooled == {"garble": str(YEAR)}, "根本不是存档的内容：什么都不动"


def test_only_the_most_recent_years_are_remembered():
    eng = FestivalEngine(events=TABLE)
    for year, fool in ((YEAR, "a"), (YEAR + 1, "b"), (YEAR + 2, "c"), (YEAR + 3, "d")):
        eng.note_fool(at(year=year), fool)
    assert eng._fooled == {"b": str(YEAR + 1), "c": str(YEAR + 2), "d": str(YEAR + 3)}
    bloated = FestivalEngine(events=TABLE)
    bloated.load_dict({"fooled": {f"f{n}": str(YEAR + n) for n in range(9)}})
    assert len(bloated._fooled) == 3 and set(bloated._fooled.values()) == {
        str(YEAR + n) for n in (6, 7, 8)
    }


# ---------------------------------------------------------------- sim 什么时候开
def _pet(clock, cfg=None, lang="zh", enabled=True):
    """愚人节的一只猫，站在屏幕中间发着呆。记下每一句话、说它的时刻，和每一个事件。
    一看到空档就开（不等露面后那三分钟）。"""
    bus = EventBus()
    said, events = [], []
    bus.subscribe("pet.said", lambda ev: said.append((ev.at, ev.data["text"])))
    bus.subscribe("pet.fool", lambda ev: events.append((ev.at, ev.data)))
    sim = PetSim(
        "cat",
        "f",
        True,
        sink=Recorder(),
        bus=bus,
        rng=random.Random(7),
        clock=clock,
        config=config_from_dict({"behavior": {"nap_chance": 0.0}, **(cfg or {})}, env={}),
        festivals=FestivalEngine(enabled=enabled),
    )
    sim.set_language(lang, force=True)
    sim.PAUSE_CHANCE = 0.0
    sim.FOOL_WARMUP_SEC = 0.0
    sim.FOOL_CHANCE = 1.0
    sim.place_at(960, SCREEN.bottom + 1)
    sim.set_state("idle", 3600)
    return sim, said, events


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


def until(condition, sim, clock, seconds, idle=0.0):
    """往前走到 ``condition()`` 成立为止（最多 ``seconds`` 这么久），返回那一刻。"""
    for _ in range(int(seconds / STEP)):
        if condition():
            return clock.now
        clock.advance(STEP)
        sim.step(clock(), SCREEN, idle)
    raise AssertionError(f"跑了 {seconds:g} 秒还没等到")


def jokes(said):
    """说的话里跟玩笑有关的那几句（乱码那句、两句交代、笑的那句）。"""
    return [text for _, text in said if text in (REVEAL_ZH, FLIP_ZH, LAUGH_ZH) or "嘻嘻" in text]


def test_first_it_feigns_a_broken_bubble_then_tells_you_and_laughs():
    clock = Clock(at())
    sim, said, events = _pet(clock)
    sim.progress_dirty = False
    start = clock.now
    run(sim, clock, 19)
    assert jokes(said) == [] and events == [], "刚露面那阵子先不开：它挑空档"
    began = until(lambda: sim.fool is not None, sim, clock, 10)
    assert 20 <= began - start <= 26, "等够了才开"
    (garble,) = jokes(said)
    assert "嘻嘻" in garble and set(garble) - set("嘻嘻") <= set(builtin().fools[0].pieces("zh"))
    assert events == [(began, {"fool": "garble", "act": "garble"})]
    assert sim.fool[1] == "garble" and sim.progress_dirty, "开过了就落盘"
    assert sim.festivals.to_dict()["fooled"] == {"garble": str(YEAR)}
    assert sim.hearts == [] and sim.mood.current(clock.now) != "happy", "装的时候还不笑"

    marks = run(sim, clock, 4, watch=lambda s: "told" if len(jokes(said)) > 1 else None)
    told = marks["told"]
    assert PetSim.FOOL_GARBLE_SEC <= told - began <= PetSim.FOOL_GARBLE_SEC + 1.0, "乱三秒就交代"
    assert jokes(said)[1] == REVEAL_ZH
    assert len(sim.hearts) == PetSim.FOOL_HEARTS and sim.mood.current(clock.now) == "happy"
    until(lambda: len(jokes(said)) > 2, sim, clock, 8)
    gap = said[[text for _, text in said].index(LAUGH_ZH)][0] - told
    assert PetSim.FOOL_LAUGH_DELAY_SEC - 1 <= gap <= PetSim.FOOL_LAUGH_DELAY_SEC + 1.0
    assert sim.fool is None
    run(sim, clock, 30)
    assert jokes(said) == [garble, REVEAL_ZH, LAUGH_ZH], "交代一句、笑一句，就完了"
    assert len(events) == 1
    assert sim._sink.calls == 0, "不发声"


def test_later_in_the_day_it_flips_over_in_place_and_that_is_all_for_the_year():
    clock = Clock(at())
    sim, said, events = _pet(clock)
    sim.FOOL_GAP_SEC = 30.0
    until(lambda: sim.fool is not None, sim, clock, 40)
    began = until(lambda: sim.fool is not None and sim.fool[1] == "flip", sim, clock, 90)
    assert began - events[0][0] >= sim.FOOL_GAP_SEC, "两个之间隔着一段"
    _fid, act, since, until_ = sim.fool
    assert act == "flip" and until_ - since == pytest.approx(PetSim.FOOL_FLIP_SEC)
    assert began == since and sim.state == "idle" and sim.overlay == "flip" and sim.come_x is None
    run(sim, clock, PetSim.FOOL_FLIP_SEC - 2 * STEP)
    assert sim.state == "idle", "翻的工夫它不走开"
    until(lambda: sim.fool is None, sim, clock, 4)
    until(lambda: LAUGH_ZH in jokes(said), sim, clock, 8)
    assert sim.mood.current(clock.now) == "happy", "笑的时候是开心的"
    run(sim, clock, 400)
    assert jokes(said)[-2:] == [FLIP_ZH, LAUGH_ZH] and len(jokes(said)) == 5, "一年就这两个"
    assert [(d["fool"], d["act"]) for _, d in events] == [("garble", "garble"), ("flip", "flip")]
    assert sim.festivals.to_dict()["fooled"] == {"garble": str(YEAR), "flip": str(YEAR)}
    assert sim.overlay is None, "翻完手头就空了"
    assert sim._sink.calls == 0, "翻面也不发声"


def test_next_year_it_starts_over_and_until_then_nothing():
    clock = Clock(at())
    sim, said, events = _pet(clock)
    sim.festivals.load_dict({"fooled": {"garble": str(YEAR), "flip": str(YEAR)}})
    run(sim, clock, 40)
    assert jokes(said) == [] and events == [], "今年的都开过了"

    clock = Clock(at(year=YEAR + 1))
    sim, _said, _events = _pet(clock)
    sim.festivals.load_dict({"fooled": {"garble": str(YEAR), "flip": str(YEAR)}})
    until(lambda: sim.fool is not None, sim, clock, 40)
    assert sim.fool[1] == "garble" and sim.festivals.to_dict()["fooled"] == {
        "garble": str(YEAR + 1),
        "flip": str(YEAR),
    }


class Tallied:
    """包一层随机数：数一数抽了几回。"""

    def __init__(self, rng):
        self.rng, self.draws = rng, 0

    def random(self):
        self.draws += 1
        return self.rng.random()


@pytest.mark.parametrize("day", [31, 2])
def test_the_other_days_it_does_not_even_roll_the_dice(day):
    clock = Clock(time.mktime((YEAR, 3 if day == 31 else 4, day, 12, 0, 0, 0, 0, -1)))
    sim, said, events = _pet(clock)
    sim._vrng = Tallied(sim._vrng)
    for _ in range(8):  # 每回都过了「隔多久看一次」的间隔
        sim._fool_probe = 0.0
        sim._fool_tick(clock.now, lambda: 0.0)
        clock.advance(6)
    assert sim._vrng.draws == 0, "没有玩笑的日子不抽任何数"
    assert jokes(said) == [] and events == []


def test_switched_off_nothing_is_played_and_switched_back_on_it_goes_on():
    clock = Clock(at())
    sim, said, events = _pet(clock, enabled=False)
    sim._vrng = Tallied(sim._vrng)
    run(sim, clock, 40)
    assert jokes(said) == [] and events == [] and sim.festivals.to_dict()["fooled"] == {}
    assert sim._vrng.draws == 0, "节日关着的时候不抽任何数"
    sim._vrng = sim._vrng.rng  # 接下来真要开了：把原来的随机流换回来
    sim.festivals.set_enabled(True)
    until(lambda: sim.fool is not None, sim, clock, 40)
    assert len(events) == 1 and sim.fool[1] == "garble"


@pytest.mark.parametrize(
    "how", ["away", "focus", "quiet_hours", "past_bedtime", "walking", "busy", "dozing"]
)
def test_no_joke_when_it_would_be_rude_or_it_is_in_the_middle_of_something(how):
    quiet = {"behavior": {"quiet_hours_start": "00:00", "quiet_hours_end": "23:59"}}
    awake = {"sleep": {"idle_sleep_sec": 0}}  # 你不在的时候它也不睡下：单看「你在不在」
    clock = Clock(at(1) if how == "past_bedtime" else at())
    sim, said, events = _pet(
        clock, cfg=quiet if how == "quiet_hours" else (awake if how == "away" else None)
    )
    if how == "focus":
        sim.set_focus_manual(True, clock.now)
    elif how == "walking":
        sim.set_state("walk", now=clock.now)
    elif how == "busy":
        sim._set_overlay("stretch", clock.now + 600.0, clock.now)
    elif how == "dozing":
        sim._doze_since, sim._doze_at = clock.now, clock.now + 600.0  # 闲话说完，等着打个盹
    run(sim, clock, 40, idle=900.0 if how == "away" else 0.0)
    assert events == [] and sim.festivals.to_dict()["fooled"] == {}, how
    assert jokes(said) == [], "也不交代、不笑"
    # 你回来了、忙完了、免打扰关了、夜过去了：这才开
    if how == "focus":
        sim.set_focus_manual(False, clock.now)
    elif how == "quiet_hours":
        sim.apply_config(config_from_dict({"behavior": {"nap_chance": 0.0}}, env={}))
    elif how == "past_bedtime":
        sim.policy.config.bedtime_enabled = False
    elif how == "walking":
        sim.set_state("idle", 600.0, now=clock.now)
    elif how == "busy":
        sim._overlay = None
    elif how == "dozing":
        sim._doze_at = None
    until(lambda: sim.fool is not None, sim, clock, 80)
    assert len(events) == 1


def test_if_you_start_focusing_midway_it_never_punchlines():
    clock = Clock(at())
    sim, said, events = _pet(clock)
    until(lambda: sim.fool is not None, sim, clock, 40)
    sim.set_focus_manual(True, clock.now)
    run(sim, clock, 12)
    assert REVEAL_ZH not in jokes(said) and LAUGH_ZH not in jokes(said), (
        "对不想被打扰的人笑不合时宜"
    )
    assert len(events) == 1 and sim.fool is None and sim.hearts == []
    assert sim.festivals.to_dict()["fooled"] == {"garble": str(YEAR)}, "开过了就是开过了"


def test_restarting_midway_does_not_replay_a_joke():
    clock = Clock(at())
    sim, _said, _events = _pet(clock)
    sim.festivals.load_dict({"fooled": {"garble": str(YEAR)}})
    until(lambda: sim.fool is not None, sim, clock, 40)
    assert sim.fool[1] == "flip" and sim.overlay == "flip"


def test_clearing_the_festival_records_clears_the_jokes_too():
    clock = Clock(at())
    sim, _said, _events = _pet(clock)
    sim.festivals.note_fool(clock.now, "garble")
    sim.forget_data(("festivals",))
    assert (
        sim.festivals.to_dict()["fooled"] == {} and len(sim.festivals.fools_pending(clock.now)) == 2
    )


def test_the_jokes_draw_no_main_random_numbers():
    class NoDice:
        def __getattr__(self, name):
            raise AssertionError(f"开玩笑不该动主随机流，动了 {name}")

    clock = Clock(at())
    sim, said, events = _pet(clock)
    sim._rng = NoDice()
    clock.advance(30)  # 刚露面那阵子过去了
    sim._fool_probe = 0.0
    sim._fool_tick(clock.now, lambda: 0.0)  # 开「乱码」
    assert len(jokes(said)) == 1 and len(events) == 1
    clock.advance(4)
    sim._fool_tick(clock.now, lambda: 0.0)  # 交代、排一句笑、冒爱心
    assert jokes(said) == [jokes(said)[0], REVEAL_ZH] and len(sim.hearts) == PetSim.FOOL_HEARTS
    sim._followup_tick(clock.now + 3)
    assert jokes(said)[-1] == LAUGH_ZH


def test_winding_the_clock_back_moves_the_joke_along_too():
    clock = Clock(at())
    sim, _said, _events = _pet(clock)
    until(lambda: sim.fool is not None, sim, clock, 40)
    before = sim._fool
    sim._resync_clock(-100.0)
    after = sim._fool
    assert after[0] is before[0] and after[1:] == (before[1] - 100.0, before[2] - 100.0)
    assert sim._fool_at == before[1] - 100.0


def test_in_english_it_feigns_english_and_tells_you_in_english():
    clock = Clock(at())
    sim, said, _events = _pet(clock, lang="en")
    until(lambda: sim.fool is not None, sim, clock, 40)
    until(lambda: any(text == LAUGH_EN for _, text in said), sim, clock, 12)
    mine = [text for _, text in said if text in (REVEAL_EN, LAUGH_EN) or "hehe" in text]
    assert mine[1:] == [REVEAL_EN, LAUGH_EN]
    assert "hehe" in mine[0] and not has_cjk(mine[0]) and len(mine[0]) <= 40
    assert all(ch in "#%&@?*~" or ch.isalpha() for ch in mine[0].replace("hehe", ""))


# ---------------------------------------------------------------- 翻个面的曲线
def test_the_flip_curve_tosses_turns_once_and_lands_back():
    duration = PetSim.FOOL_FLIP_SEC
    assert fool_flip(-0.1, duration) == (1.0, 0.0) and fool_flip(0.0, duration) == (1.0, 0.0)
    assert fool_flip(duration, duration) == (1.0, 0.0) and fool_flip(99, duration) == (1.0, 0.0)
    assert fool_flip(1.0, 0.0) == (1.0, 0.0), "时长写坏了也不崩"
    assert fool_flip(duration / 2, duration) == (-1.0, FOOL_FLIP_LIFT_PX), (
        "半空里四脚朝天，离地最高"
    )
    turns = [fool_flip(duration * n / 24, duration) for n in range(25)]
    signs = [1 if scale > 0 else -1 for scale, _ in turns]
    assert signs[:8] == [1] * 8 and signs[9:16] == [-1] * 7 and signs[17:] == [1] * 8, (
        "转过去、转回来"
    )
    assert all(abs(scale) >= 0.02 for scale, _ in turns), "没有哪一帧薄成一条线"
    lifts = [lift for _, lift in turns]
    assert lifts[:13] == sorted(lifts[:13]) and lifts[12:] == sorted(lifts[12:], reverse=True), (
        "起来、到顶、落下"
    )
    assert max(lifts) == FOOL_FLIP_LIFT_PX and min(lifts) >= 0.0
    speed = [abs(b[0] - a[0]) for a, b in zip(turns, turns[1:])]
    assert speed[0] < max(speed) / 100 and speed[-1] < max(speed) / 100, "头尾几乎不动：缓入缓出"
    assert max(speed) == max(speed[7:10]) or max(speed) == max(speed[14:17]), (
        "转得最快是半空里翻面那一下"
    )


def test_with_reduced_motion_it_is_just_upside_down_for_a_moment():
    duration = PetSim.FOOL_FLIP_SEC

    def held(part):
        return fool_flip(duration * part, duration, reduced_motion=True)

    assert [held(n) for n in (0.0, 0.1, 0.29, 0.7, 0.9, 1.0)] == [(1.0, 0.0)] * 6
    assert held(0.3) == (-1.0, 0.0) and held(0.5) == (-1.0, 0.0) and held(0.69) == (-1.0, 0.0)


# ---------------------------------------------------------------- 窗口怎么画
def paint(win) -> QImage:
    """把窗口此刻的样子画到一张图上（和屏幕上看到的是同一套画法）。"""
    image = QImage(win.width(), win.height(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    try:
        win._paint(p)
    finally:
        p.end()
    return image


def body(image: QImage) -> QImage:
    """它的身体那一块（头顶气泡区以下）。"""
    return image.copy(0, BUBBLE_AREA, image.width(), image.height() - BUBBLE_AREA)


def lowest_row(image: QImage) -> int:
    """最后一条不透明像素所在的行。"""
    for y in range(image.height() - 1, -1, -1):
        if any(image.pixelColor(x, y).alpha() > 0 for x in range(image.width())):
            return y
    return -1


@pytest.fixture(autouse=True)
def no_guard_errors():
    pet_window._GUARD_ERRORS.clear()
    yield
    assert pet_window.guard_errors() == []


def fools_stage(qtbot):
    """愚人节的一只看得见的猫：一有空档就开玩笑。"""
    stage = Stage(qtbot, now=_at(4, 1))
    sim = stage.win.sim
    sim.festivals = FestivalEngine()
    sim.FOOL_WARMUP_SEC = 0.0
    sim.FOOL_CHANCE = 1.0
    return stage


def test_the_feigned_bubble_stays_three_seconds_and_screen_readers_get_the_truth(qtbot):
    stage = fools_stage(qtbot)
    win = stage.win
    stage.until(lambda: win._garbled is not None, limit=40)
    text, name = win.bubble, win._a11y_name
    assert "嘻嘻" in text and text == win._garbled
    assert win.accessibleDescription() == f"{name}在装乱码逗你玩，一会儿就好", "读屏软件念实话"
    began = stage.clk.now
    assert win.bubble_until >= began + PetSim.FOOL_GARBLE_SEC - STEP, (
        "句子这么短本来待不了三秒，替它留住"
    )
    stage.run(2.5)
    assert win.bubble == text and win.bubble_showing(), "还在装"
    stage.until(lambda: win.bubble == REVEAL_ZH, limit=4)
    assert win.bubble_showing() and win.accessibleDescription() == REVEAL_ZH, "真话照常念"
    stage.until(lambda: win.bubble == LAUGH_ZH, limit=8)
    assert win.accessibleDescription() == LAUGH_ZH
    assert stage.of("pet.fool") == [{"fool": "garble", "act": "garble"}]


def test_screen_readers_get_the_english_truth_too(qtbot):
    stage = fools_stage(qtbot)
    win = stage.win
    win.sim.set_language("en", force=True)
    i18n.set_language("en")
    stage.until(lambda: win._garbled is not None, limit=40)
    assert "hehe" in win.bubble and not has_cjk(win.bubble)
    assert (
        win.accessibleDescription()
        == f"{win._a11y_name} is pretending to glitch. Just a joke, it passes"
    )
    stage.until(lambda: win.bubble == REVEAL_EN, limit=6)


def test_the_flip_is_drawn_as_a_little_toss_that_lands_back_where_it_stood(qtbot):
    stage = fools_stage(qtbot)
    win = stage.win
    win.sim.festivals.note_fool(stage.clk.now, "garble")  # 「乱码」那个开过了：这回直接翻面
    stage.until(lambda: win.sim.fool is not None, limit=40)
    _fid, act, since, until_ = win.sim.fool
    assert act == "flip"
    mid = since + (until_ - since) / 2
    assert win._fool_flip(since - 0.5, "idle") is None, "还没翻：和平时一样"
    assert win._fool_flip(mid, "idle") == pytest.approx((-1.0, FOOL_FLIP_LIFT_PX))
    assert win._fool_flip(mid, "walk") is None and win._fool_flip(mid, "held") is None, (
        "不是站着的样子就不翻"
    )

    def taken(moment):  # 把时针拨到翻面的某一刻，画一张它身体的样子
        stage.clk.now = moment
        return body(paint(win))

    normal, tossed, landed = taken(since - 0.5), taken(mid), taken(until_ + 0.1)
    assert lowest_row(tossed) <= lowest_row(normal) - 6, "四脚朝天悬在半空：脚底下空出来了"
    assert lowest_row(tossed) > 0, "还在画面里"
    assert abs(lowest_row(landed) - lowest_row(normal)) <= 2, "落回原处"
    assert win._fool_flip(until_ + 0.1, "idle") is None
    stage.until(lambda: FLIP_ZH in stage.said(), limit=6)
    assert win._garbled is None, "翻面不装乱码"


def test_with_reduced_motion_the_window_only_holds_it_upside_down(qtbot):
    stage = fools_stage(qtbot)
    win = stage.win
    win.sim.festivals.note_fool(stage.clk.now, "garble")
    stage.until(lambda: win.sim.fool is not None, limit=40)
    _fid, _act, since, until_ = win.sim.fool
    win._reduced_motion = True
    span = until_ - since
    assert win._fool_flip(since + span * 0.1, "idle") == (1.0, 0.0), "前头照常"
    assert win._fool_flip(since + span * 0.5, "idle") == (-1.0, 0.0), "不转、不离地，只是倒着"
    stage.clk.now = since - 0.5
    normal = body(paint(win))
    stage.clk.now = since + span * 0.5
    assert lowest_row(body(paint(win))) <= lowest_row(normal) - 6, "倒着画：脚朝天了"


def test_no_matter_what_it_is_wearing_the_flip_stays_inside_the_window(qtbot):
    stage = fools_stage(qtbot)
    win = stage.win
    win.sim.festivals.note_fool(stage.clk.now, "garble")
    stage.until(lambda: win.sim.fool is not None, limit=40)
    _fid, _act, since, until_ = win.sim.fool
    stage.clk.now = since + (until_ - since) / 2
    worn = ("",) + tuple(sorted(item.id for item in accessories.all()))
    for reduced in (False, True):
        win._reduced_motion = reduced
        for item in worn:
            win._accessories = (item,) if item else ()
            spare = win.height() - 1 - lowest_row(paint(win))
            assert spare >= 2, (reduced, item, "倒过来那一面被窗口下沿切掉了")
