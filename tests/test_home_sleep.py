"""小窝：它自己要睡的时候，先走回垫子再躺下。

没有小窝、小窝不在脚下这块屏上、小窝收起来了、专注里——都原地睡，和没有小窝的
时候一模一样（整份行为轨迹的逐拍比对另见 ``scripts/behavior_trace.py``）。
不开窗口：受控时钟、固定随机种子，垫子在哪由测试直接告诉它
（运行时是窗口层每一拍报一次）。
"""

import random
import time

import pytest
from conftest import CLOCK_START, Clock, Recorder, drive

from deskling.behavior.festivals import FestivalEngine, full_day
from deskling.behavior.foods import FoodBook
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import StoryPlayer, parse_story
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA

SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1
HOME = (1700, FLOOR)  # 右下角的垫子：垫子上脚底中点的屏幕坐标
FAR_HOME = (220, FLOOR)  # 左下角的垫子
ARRIVE = PetSim.HOME_ARRIVE_PX
NAP_ALWAYS = {"behavior": {"nap_chance": 1.0}}  # 一停下就小憩
THREE_AM = CLOCK_START + 5 * 3600 + 13 * 60 + 20  # 受控时钟的起点是晚上，这是同一天的凌晨
PI_DAY = time.mktime((1970, 3, 14, 12, 0, 0, 0, 0, -1))  # 圆周率日的正午：它背数字的那天
SLEEP_KINDS = ("nap", "night", "away")


def make(clock, recorder=None, bus=None, cfg=None, x=400, **kwargs):
    """一只站在地上的猫，一小时里不会自己走开。"""
    kwargs.setdefault("character", "cat")
    sim = PetSim(
        config=config_from_dict(cfg or {}, env={}),
        sink=recorder if recorder is not None else Recorder(),
        bus=bus,
        rng=random.Random(7),
        clock=clock,
        foods=FoodBook.load(None),
        **kwargs,
    )
    sim.PAUSE_CHANCE = 0.0  # 不许随机停下：要它小憩的用例自己打开
    sim.FETCH_CHANCE = 0.0  # 也不叼东西回来
    sim.place_at(x, FLOOR)
    sim.set_state("idle", duration=3600, now=clock())
    return sim


def about_to_sleep(how, clock, recorder, home=None, **kwargs):
    """让它自己起了要睡的念头：``nap`` 散着步打盹、``night`` 凌晨两点以后、
    ``away`` 等你回来。返回起了念头那一拍之后的它。"""
    focus = kwargs.pop("focus", False)
    cfg = kwargs.pop("cfg", None)
    if how == "nap":
        sim = make(clock, recorder, cfg=cfg or NAP_ALWAYS, **kwargs)
        sim._nap_chance = 1.0
        sim.PAUSE_CHANCE = 1.0
        sim.set_state("walk", now=clock())
    elif how == "night":
        sim = make(clock, recorder, cfg=cfg, **kwargs)
    else:
        sim = make(clock, recorder, cfg=cfg or {"sleep": {"idle_sleep_sec": 5}}, **kwargs)
    sim.set_home(home)
    if focus:
        sim.set_focus_manual(True, clock())
    drive(sim, clock, SCREEN, 3.0, idle=60.0 if how == "away" else 0.0)
    return sim


def first_sleep(sim, clock, seconds, idle=0.0):
    """一拍一拍推，记下它头一回睡着时的位置。路上一直没睡就返回 None。"""
    for _ in range(int(seconds / 0.07)):
        clock.advance(0.07)
        sim.step(clock(), SCREEN, idle)
        if sim.state == "sleep":
            return sim.x
    return None


def asleep(sim, kind):
    return sim.state == "sleep" and sim.sleep_kind == kind


# ---------------------------------------------------------------- 没有小窝
@pytest.mark.parametrize("how", SLEEP_KINDS)
@pytest.mark.parametrize(
    "home",
    [None, (3000, FLOOR), (1700, FLOOR - 200)],
    ids=["none", "other-screen", "off-the-floor"],
)
def test_without_a_mat_on_this_screen_it_sleeps_where_it_is(clock, recorder, how, home):
    """没有小窝、小窝在别的屏上、垫子还没落回地面（屏幕刚变过大小）：原地睡。"""
    if how == "night":
        clock.now = THREE_AM
    sim = about_to_sleep(how, clock, recorder, home=home)
    assert asleep(sim, how), "念头一起就原地躺下"
    assert not sim.going_home and sim.come_x is None
    assert abs(sim.x - 400) <= PetSim.WALK_SPEED * 3 + 2, "没有为这一觉走到别处去"


@pytest.mark.parametrize("how", SLEEP_KINDS)
def test_it_walks_back_to_the_mat_before_it_sleeps(clock, recorder, how):
    """小憩、夜睡、等你回来：都是先往垫子走，走到了才躺下。"""
    if how == "night":
        clock.now = THREE_AM
    sim = about_to_sleep(how, clock, recorder, home=HOME)
    assert sim.going_home and sim.state == "walk", "起了念头：先不睡，往小窝走"
    assert sim.come_x == HOME[0] and sim.x > 400
    where = first_sleep(sim, clock, 80, idle=60.0 if how == "away" else 0.0)
    assert where is not None, "总能走到"
    assert abs(where - HOME[0]) < ARRIVE, "头一回睡着就已经在垫子上了"
    assert asleep(sim, how)
    assert not sim.going_home and sim.come_x is None, "躺下了，这一趟就算走完"


@pytest.mark.parametrize("home,face", [(HOME, -1), (FAR_HOME, 1)], ids=["right", "left"])
def test_on_the_mat_it_turns_to_face_the_room(clock, recorder, home, face):
    sim = about_to_sleep("nap", clock, recorder, home=home)
    assert first_sleep(sim, clock, 80) is not None
    assert sim.dir == face and sim.flip is (face < 0), "背靠着墙角，脸朝屋里"


def test_the_nap_on_the_mat_ends_by_itself(clock, recorder):
    sim = about_to_sleep(
        "nap", clock, recorder, home=HOME, cfg={"sleep": {"auto_min": 3, "auto_max": 3}}
    )
    assert first_sleep(sim, clock, 80) is not None
    sim.PAUSE_CHANCE = 0.0  # 醒了以后只看它走不走，不要再起念头
    drive(sim, clock, SCREEN, 4.0)
    assert sim.state == "walk" and not sim.going_home, "睡够了，起来接着散步"
    assert sim.x < HOME[0], "从垫子上走开了"
    assert recorder.said[-1] in sim.character.lines.wake


def test_night_sleep_on_the_mat_says_nothing(clock, recorder):
    clock.now = THREE_AM
    sim = about_to_sleep("night", clock, recorder, home=HOME)
    assert first_sleep(sim, clock, 80) is not None
    assert recorder.said == [], "夜里走回去、躺下都不出声"


# ---------------------------------------------------------------- 等你回来
def test_you_come_back_while_it_is_still_walking_home(clock, recorder):
    """正走回去睡「等你回来」的那一觉，你先回来了：回头迎上去，和睡下以后惊醒一样。"""
    bus = EventBus()
    back = []
    bus.subscribe("pet.owner_back", lambda ev: back.append(ev.at))
    sim = about_to_sleep("away", clock, recorder, home=HOME, bus=bus)
    drive(sim, clock, SCREEN, 5.0, idle=60.0)
    assert sim.going_home and sim.state == "walk", "人还没回来：接着往垫子走"
    drive(sim, clock, SCREEN, 1.0, idle=0.5)  # 你碰了键鼠
    assert sim.state == "idle" and not sim.going_home and sim.come_x is None
    assert len(back) == 1, "「你回来了」照常发出去：心意卡、回归剧情都靠它"
    assert recorder.said[-1] in sim.character.lines.owner_back


def test_sleeping_on_the_mat_it_still_wakes_when_you_return(clock, recorder):
    sim = about_to_sleep("away", clock, recorder, home=HOME)
    where = first_sleep(sim, clock, 80, idle=60.0)
    assert where is not None and abs(where - HOME[0]) < ARRIVE
    drive(sim, clock, SCREEN, 5.0, idle=60.0)
    assert asleep(sim, "away"), "人没回来就一直睡"
    drive(sim, clock, SCREEN, 1.0, idle=0.5)
    assert sim.state == "idle"
    assert recorder.said[-1] in sim.character.lines.owner_back


# ---------------------------------------------------------------- 小窝变了
def test_a_hidden_mat_on_the_way_there_means_no_nap(clock, recorder):
    """走到一半你把小窝收起来了：这一觉不睡了，接着在附近散步。"""
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    sim.PAUSE_CHANCE = 0.0
    before = sim.x
    sim.set_home(None)
    drive(sim, clock, SCREEN, 1.0)
    assert not sim.going_home and sim.come_x is None and sim.state == "walk"
    drive(sim, clock, SCREEN, 5.0)
    assert sim.state != "sleep" and sim.x > before, "照刚才的方向接着走"


def test_a_moved_mat_is_walked_to_where_it_is_now(clock, recorder):
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    sim.set_home(FAR_HOME)
    assert sim.going_home and sim.come_x == FAR_HOME[0]
    where = first_sleep(sim, clock, 80)
    assert where is not None and abs(where - FAR_HOME[0]) < ARRIVE


def test_already_on_the_mat_it_just_lies_down(clock, recorder):
    sim = make(clock, recorder, cfg=NAP_ALWAYS, x=HOME[0] - 6)
    sim.set_home(HOME)
    sim._nap_chance = 1.0
    sim.PAUSE_CHANCE = 1.0
    sim.set_state("walk", now=clock())
    drive(sim, clock, SCREEN, 1.0)
    assert asleep(sim, "nap") and not sim.going_home
    assert abs(sim.x - HOME[0]) < ARRIVE


def test_telling_it_the_same_spot_again_changes_nothing(clock, recorder):
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    was_going = sim.going_home
    sim.set_home(HOME)
    drive(sim, clock, SCREEN, 1.0)
    assert sim.going_home == was_going and sim.come_x == HOME[0]


def test_getting_sleepy_draws_no_numbers(clock, recorder):
    """起念头、往回走这两步不碰主随机流：睡多久、睡前说不说，都留到躺下再抽。"""
    sim = make(clock, recorder, cfg=NAP_ALWAYS)
    sim.set_home(HOME)
    before = sim._rng.getstate()
    sim._turn_in("nap", clock(), SCREEN)
    assert sim._rng.getstate() == before
    assert sim.going_home and sim.state == "walk"


# ---------------------------------------------------------------- 专注
@pytest.mark.parametrize("how", ("night", "away"))
def test_in_focus_mode_it_sleeps_where_it_stands(clock, recorder, how):
    """专注里不走动：夜深了、等你回来，都在角落里原地睡。"""
    if how == "night":
        clock.now = THREE_AM
    sim = about_to_sleep(how, clock, recorder, home=HOME, focus=True)
    assert asleep(sim, how) and not sim.going_home
    assert abs(sim.x - HOME[0]) >= ARRIVE


def test_focus_mode_call_off_the_walk_back(clock, recorder):
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    sim.set_focus_manual(True, clock())
    drive(sim, clock, SCREEN, 1.0)
    assert not sim.going_home and sim.come_x is None, "专注一开始就不往小窝走了"


# ---------------------------------------------------------------- 你打断它
@pytest.mark.parametrize("how", ["pat", "hold", "call", "pick_up", "feed", "walk", "sleep"])
def test_you_interrupt_the_walk_back(clock, recorder, how):
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    sim.PAUSE_CHANCE = 0.0
    where = sim.x
    if how == "pat":
        assert sim.pat(66, BUBBLE_AREA + 10, now=clock())
    elif how == "hold":
        assert sim.start_purr(66, BUBBLE_AREA + 10, now=clock())
    elif how == "call":
        sim.command("jump", now=clock())
    elif how == "pick_up":
        sim.pick_up(now=clock())
    elif how == "feed":
        assert sim.feed("dried_fish", now=clock())
    elif how == "walk":
        sim.start_walk(now=clock())
    else:
        sim.manual_sleep(now=clock())
    assert not sim.going_home and sim.come_x is None, how
    expected = {
        "pat": "walk",  # 散步时摸它它不停下，照旧
        "hold": "purr",
        "call": "walk",  # 蹲一下再跳
        "pick_up": "held",
        "feed": "idle",  # 停下来吃
        "walk": "walk",
        "sleep": "sleep",
    }[how]
    assert sim.state == expected, how
    if how == "sleep":
        assert sim.sleep_kind == "manual" and sim.x == where, "叫它睡就原地睡"


def test_a_pat_on_the_way_means_no_nap_for_a_while(clock, recorder):
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    sim.pat(66, BUBBLE_AREA + 10, now=clock())  # PAUSE_CHANCE 还开着：一停就想睡
    drive(sim, clock, SCREEN, 30.0)
    assert sim.state != "sleep" and not sim.going_home, "被你摸了：这一觉不睡了"


def test_at_night_a_pat_on_the_way_keeps_it_up_for_five_minutes(clock, recorder):
    clock.now = THREE_AM
    sim = about_to_sleep("night", clock, recorder, home=HOME)
    sim.pat(66, BUBBLE_AREA + 10, now=clock())
    drive(sim, clock, SCREEN, 290)
    assert sim.state != "sleep" and not sim.going_home
    drive(sim, clock, SCREEN, 20)
    assert sim.going_home or asleep(sim, "night"), "过了五分钟，又困了"


def test_a_scene_on_the_way_means_no_more_walking_back(clock, recorder):
    """走着回去的时候来了剧情：放完也不再接着往小窝走。"""
    sim = about_to_sleep("nap", clock, recorder, home=HOME)
    sim.PAUSE_CHANCE = 0.0
    story = parse_story(
        {"id": "demo", "beats": [{"id": "one", "scene": [{"do": "idle", "say": "今天风很好"}]}]}
    )
    sim.story = StoryPlayer([story])
    assert sim.start_scene(story.beats[0], clock())
    assert not sim.going_home and sim.come_x is None
    for _ in range(600):
        if not sim.in_scene:
            break
        clock.advance(0.07)
        sim.step(clock(), SCREEN, 0.0)
    assert not sim.in_scene
    drive(sim, clock, SCREEN, 2.0)
    assert not sim.going_home and sim.state != "sleep", "剧情放完就在附近，不再往垫子走"


def test_the_nap_after_the_festival_chatter_goes_to_the_mat_too(recorder):
    """节日闲话说完的那个盹，也是走回垫子上睡。"""
    clock = Clock(PI_DAY)
    said = []
    bus = EventBus()
    bus.subscribe("pet.said", lambda ev: said.append(ev.data["text"]))
    sim = make(clock, recorder, bus=bus, festivals=FestivalEngine(enabled=True))
    lines = FestivalEngine().find("pi_day").chatter_for("zh")
    sim.festivals.load_dict({"chattered": {full_day(clock.now) + ":pi_day": len(lines) - 1}})
    for _ in range(int(90 / 0.07)):
        if lines[-1] in said:
            break
        clock.advance(0.07)
        sim.step(clock(), SCREEN, 0.0)
    assert lines[-1] in said, "最后一句说出来了"
    sim.set_home(HOME)
    where = first_sleep(sim, clock, 90)
    assert where is not None and abs(where - HOME[0]) < ARRIVE
    assert asleep(sim, "nap"), "还是那个到点自己醒的小憩"
