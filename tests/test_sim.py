"""PetSim 的行为测试：不开窗口，用受控时钟和固定随机种子。

这些测试锁的是「手感」：走多快、什么时候睡、怎么醒、每条指令干什么。
如果你是有意改手感，改对应的断言，并在 CHANGELOG 里写清楚。
"""

import random

import pytest
from conftest import Clock, Recorder, drive

from deskling.behavior.sim import ACTIONS, Bounds, PetSim
from deskling.characters import default, get
from deskling.characters.base import DEFAULT_CHARACTER_ID, localized_lines
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA, walk_speed_for

EDGE = 10  # 离屏幕边这么远就掉头
SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1  # 脚底的落点
MID_X = 960


def make_sim(
    clock,
    recorder=None,
    character=DEFAULT_CHARACTER_ID,
    variant="f",
    cfg=None,
    bus=None,
    seed=7,
    **kwargs,
):
    sim = PetSim(
        character,
        variant,
        config=config_from_dict(cfg or {}, env={}),
        sink=recorder or Recorder(),
        bus=bus,
        rng=random.Random(seed),
        clock=clock,
        **kwargs,
    )
    sim.PAUSE_CHANCE = 0.0  # 默认不许随机停下，专门测停走的用例自己打开
    return sim


def stand(sim, clock, x=MID_X):
    """让桌宠站在地上发呆。"""
    sim.place_at(x, FLOOR)
    sim.set_state("idle", now=clock())


# ---------------------------------------------------------------- 走路
class TestWalking:
    def test_speed_matches_gait(self):
        """速度 = 4 × 步幅 / 步态周期，否则会滑步。"""
        assert abs(PetSim.WALK_SPEED - walk_speed_for()) < 1e-6

    def test_walks_about_40_pixels_per_second(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.set_state("walk", now=clock())
        start = sim.x
        drive(sim, clock, SCREEN, 10.0)
        assert sim.state == "walk"
        assert abs(abs(sim.x - start) - PetSim.WALK_SPEED * 10) <= 4

    @pytest.mark.parametrize("edge,first_dir", [("right", 1), ("left", -1)])
    def test_turns_around_at_screen_edges(self, clock, recorder, edge, first_dir):
        sim = make_sim(clock, recorder)
        start_x = SCREEN.right - EDGE if edge == "right" else EDGE
        stand(sim, clock, start_x)
        sim.dir = first_dir
        sim.set_state("walk", now=clock())
        drive(sim, clock, SCREEN, 2.0)
        assert sim.dir == -first_dir
        assert SCREEN.left <= sim.x <= SCREEN.right
        assert sim.flip is (sim.dir < 0)  # 朝左时画镜像帧

    def test_random_pauses_happen_on_a_long_walk(self, clock, recorder):
        sim = make_sim(clock, recorder)
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE
        stand(sim, clock)
        sim.set_state("walk", now=clock())
        seen = set()
        for _ in range(int(240 / 0.07)):
            clock.advance(0.07)
            sim.step(clock(), SCREEN, 0.0)
            seen.add(sim.state)
        assert {"walk", "idle"} <= seen  # 4 分钟里总该停下来发会儿呆


# ---------------------------------------------------------------- 下落
class TestFalling:
    def test_drop_falls_to_floor_and_lands(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.pick_up(now=clock())
        assert sim.state == "held"
        assert recorder.calls == 1  # 被拎起来会抗议
        sim.drag_to(500, 300)
        assert (sim.x, sim.y) == (500, 300)
        calls_before = recorder.calls
        sim.drop(now=clock())
        assert sim.state == "fall"
        drive(sim, clock, SCREEN, 1.5)
        assert sim.y == FLOOR
        assert sim.state == "idle"  # 落地后先发会儿呆
        assert recorder.said[-1] in default().lines.land
        assert recorder.calls == calls_before + 1  # 摔得嗷嗷叫

    def test_pick_up_twice_only_protests_once(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.pick_up(now=clock())
        sim.pick_up(now=clock())
        assert recorder.calls == 1

    def test_jump_goes_up_then_lands(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.command("jump", now=clock())
        # 先蹲一下预备，再起跳
        drive(sim, clock, SCREEN, 0.2)
        assert sim.state == "fall" and sim.vy < 0
        highest = sim.y
        for _ in range(40):
            clock.advance(0.07)
            sim.step(clock(), SCREEN, 0.0)
            highest = min(highest, sim.y)
        assert highest < FLOOR - 30  # 确实跳起来了
        assert sim.y == FLOOR
        assert sim.state in ("idle", "walk")  # 落地后发会儿呆，然后接着走
        assert any(line in default().lines.land for line in recorder.said)


# ---------------------------------------------------------------- 睡觉
class TestSleep:
    def test_manual_sleep_needs_a_pat(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.manual_sleep(now=clock())
        assert sim.state == "sleep" and sim.sleep_kind == "manual"
        assert recorder.said[-1] in default().lines.sleep
        drive(sim, clock, SCREEN, 120.0)  # 两分钟也不会自己醒
        assert sim.state == "sleep"
        assert sim.pat(66, BUBBLE_AREA + 10, now=clock())
        assert sim.state == "idle"
        assert recorder.said[-1] in default().lines.wake

    def test_nap_ends_by_itself(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"sleep": {"auto_min": 3, "auto_max": 3}})
        stand(sim, clock)
        sim.set_state("sleep", kind="nap", now=clock())
        drive(sim, clock, SCREEN, 2.5)
        assert sim.state == "sleep"
        drive(sim, clock, SCREEN, 1.0)
        assert sim.state == "walk"
        assert recorder.said[-1] in default().lines.wake

    def test_sleeps_when_owner_is_idle_and_greets_on_return(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"sleep": {"idle_sleep_sec": 5}})
        stand(sim, clock)
        drive(sim, clock, SCREEN, 3.0, idle=60.0)
        assert sim.state == "sleep" and sim.sleep_kind == "away"
        drive(sim, clock, SCREEN, 5.0, idle=60.0)
        assert sim.state == "sleep"  # 人还没回来就一直睡
        calls_before = recorder.calls
        drive(sim, clock, SCREEN, 1.0, idle=0.5)
        assert sim.state == "idle"
        assert recorder.said[-1] in default().lines.owner_back
        assert recorder.calls == calls_before + 1

    def test_language_switch_changes_the_voice(self, clock, recorder):
        """保存语言设置后立刻生效：下一句话就是目标语言的。"""
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.manual_sleep(now=clock())
        recorder.said.clear()
        sim.set_language("en")
        sim.pat(66, BUBBLE_AREA + 10, now=clock())
        expected = localized_lines(get("duck"), "en").wake
        assert recorder.said[-1] in expected
        assert recorder.said[-1] not in get("duck").lines.wake  # 真的换了，不是中文

    def test_owner_idle_sleep_can_be_turned_off(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"sleep": {"idle_sleep_sec": 0}})
        stand(sim, clock)
        drive(sim, clock, SCREEN, 60.0, idle=9999.0)
        assert sim.state != "sleep" or sim.sleep_kind != "away"

    def test_sleeping_lowers_frame_rate_until_hearts_appear(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        assert sim.anim_ms == PetSim.ANIM_MS
        sim.manual_sleep(now=clock())
        clock.advance(0.07)
        sim.step(clock(), SCREEN, 0.0)
        assert sim.anim_ms == PetSim.SLEEP_MS
        sim.pat(66, BUBBLE_AREA + 10, now=clock())  # 摸醒：爱心冒出来
        clock.advance(0.07)
        sim.step(clock(), SCREEN, 0.0)
        assert sim.anim_ms == PetSim.ANIM_MS
        sim.manual_sleep(now=clock())
        drive(sim, clock, SCREEN, 3.0)  # 爱心飘完
        assert sim.hearts == []
        assert sim.anim_ms == PetSim.SLEEP_MS


# ---------------------------------------------------------------- 摸
class TestPat:
    def test_pat_in_bubble_area_is_ignored(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        assert sim.pat(30, 5, now=clock()) is False
        assert sim.hearts == [] and recorder.said == [] and recorder.calls == 0

    def test_pat_makes_hearts_talks_and_calls(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        assert sim.pat(66, BUBBLE_AREA + 10, now=clock()) is True
        assert 3 <= len(sim.hearts) <= 5
        allowed = set(sim.lines) | set(sim._mood_lines("happy"))
        assert len(recorder.said) == 1 and recorder.said[0] in allowed
        assert recorder.calls == 1

    def test_hearts_float_up_and_fade(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.pet(60, 90)
        y_before = [h.y for h in sim.hearts]
        drive(sim, clock, SCREEN, 0.5)
        assert all(h.y < y for h, y in zip(sim.hearts, y_before))
        drive(sim, clock, SCREEN, 1.0)
        assert sim.hearts == []


# ---------------------------------------------------------------- 指令
class TestCommands:
    @pytest.mark.parametrize("action", sorted(ACTIONS) + ["bogus", "", None])
    def test_every_action_is_safe(self, clock, recorder, action):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.command(action, now=clock(), cursor_x=300)
        drive(sim, clock, SCREEN, 1.0)
        assert SCREEN.left <= sim.x <= SCREEN.right

    def test_come_walks_to_cursor_and_celebrates(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock, x=900)
        sim.command("come", now=clock(), cursor_x=600)
        assert sim.state == "walk" and recorder.said[-1] == sim.voice.come[0]
        drive(sim, clock, SCREEN, 8.0)
        assert sim.state == "idle"
        assert abs(sim.x - 600) < 14 + PetSim.WALK_SPEED * 0.07

    def test_dance_lasts_about_four_seconds(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.command("dance", now=clock())
        assert sim.state == "dance"
        drive(sim, clock, SCREEN, 3.5)
        assert sim.state == "dance"
        drive(sim, clock, SCREEN, 1.0)
        assert sim.state == "idle"

    def test_command_wakes_sleeping_pet_silently(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.manual_sleep(now=clock())
        said = len(recorder.said)
        sim.command("dance", now=clock())
        assert recorder.said[said:] == []  # 不播起床台词
        assert sim.state == "dance"

    def test_hearts_action_spawns_seven(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.command("hearts", now=clock())
        assert len(sim.hearts) == 7

    def test_unknown_action_changes_nothing(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        before = (sim.state, sim.x, sim.y, len(recorder.said))
        sim.command("bogus", now=clock())
        assert (sim.state, sim.x, sim.y, len(recorder.said)) == before


# ---------------------------------------------------------------- 角色 / 形态 / 静音
class TestAppearance:
    def test_switch_character_keeps_variant_and_transforms(self, clock, recorder):
        sim = make_sim(clock, recorder, character="cat", variant="m")
        assert sim.set_character("duck", now=clock())
        assert sim.character_id == "duck" and sim.variant == "m"
        assert recorder.said[-1] == sim.voice.morph[0]  # 变身台词用新角色的口吻说
        assert recorder.said[-1] == "嘎！变身鸭鸭~"  # 台词来自台词方案，不是写死在代码里
        assert recorder.calls == 1
        assert sim.set_character("cat", now=clock())
        assert recorder.said[-1] == sim.voice.morph[0] == "变身！"

    def test_switch_character_to_same_one_is_a_noop(self, clock, recorder):
        sim = make_sim(clock, recorder)
        assert sim.set_character(default().id, now=clock()) is False
        assert recorder.said == []

    def test_unknown_character_becomes_default(self, clock, recorder):
        sim = make_sim(clock, recorder, character="cat")  # 先用一个非默认角色
        assert sim.set_character("no-such-pet", now=clock())
        assert sim.character_id == default().id

    def test_variant_must_exist(self, clock, recorder):
        sim = make_sim(clock, recorder, variant="m")
        assert sim.set_variant("x9", now=clock()) is False
        assert sim.variant == "m"
        assert sim.set_variant("f", now=clock())
        assert sim.variant == "f" and recorder.said[-1] == sim.voice.morph_variant[0]

    def test_mute_suppresses_calls(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.set_muted(True, now=clock())
        sim.pat(66, BUBBLE_AREA + 10, now=clock())
        assert recorder.calls == 0  # 静音时摸它不叫
        assert recorder.said  # 但照样说话
        sim.set_muted(False, now=clock())
        assert recorder.calls == 1  # 取消静音会叫一声

    def test_frame_count_falls_back_for_unknown_state(self, clock, recorder):
        sim = make_sim(clock, recorder)
        assert sim.frame_count("idle") == 6
        assert sim.frame_count("moonwalk") == sim.frame_count("idle")


# ---------------------------------------------------------------- 事件
class TestEvents:
    def test_bus_receives_state_changes(self, clock, recorder):
        seen = []
        bus = EventBus()
        bus.subscribe("pet.state_changed", lambda e: seen.append((e.data["old"], e.data["new"])))
        sim = make_sim(clock, recorder, bus=bus)
        stand(sim, clock)
        sim.manual_sleep(now=clock())
        sim.command("dance", now=clock())
        # 先入睡；指令把它静默唤醒（sleep → idle），再开始跳舞
        assert seen[0] == ("idle", "sleep")
        assert seen[-1] == ("idle", "dance")
        assert len(seen) == 3

    def test_interaction_events(self, clock, recorder):
        types = []
        bus = EventBus()
        bus.subscribe_all(lambda e: types.append(e.type))
        sim = make_sim(clock, recorder, bus=bus)
        stand(sim, clock)
        sim.pat(66, BUBBLE_AREA + 10, now=clock())
        sim.pick_up(now=clock())
        sim.drag_to(500, 300)
        sim.drop(now=clock())
        drive(sim, clock, SCREEN, 3.0)
        sim.set_muted(True, now=clock())
        sim.set_variant("m", now=clock())
        sim.set_character("cat", now=clock())  # 换到另一个角色才有事件
        for expected in (
            "pet.said",
            "pet.patted",
            "pet.state_changed",
            "pet.picked_up",
            "pet.dropped",
            "pet.landed",
            "pet.mute_changed",
            "pet.variant_changed",
            "pet.character_changed",
        ):
            assert expected in types, expected


# ---------------------------------------------------------------- 设置变了
class TestApplyConfig:
    def test_new_settings_take_effect_without_a_restart(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"sleep": {"idle_sleep_sec": 0}})
        stand(sim, clock)
        drive(sim, clock, SCREEN, 3.0, idle=900.0)
        assert sim.state != "sleep"  # 原设置：离开也不睡

        sim.apply_config(config_from_dict({"sleep": {"idle_sleep_sec": 60}}, env={}))
        drive(sim, clock, SCREEN, 3.0, idle=900.0)
        assert sim.state == "sleep"  # 新设置：离开一分钟就睡

    def test_nap_length_follows_the_new_range(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"sleep": {"auto_min": 60, "auto_max": 60}})
        stand(sim, clock)
        sim.apply_config(config_from_dict({"sleep": {"auto_min": 3, "auto_max": 3}}, env={}))
        sim.set_state("sleep", kind="nap", now=clock())
        drive(sim, clock, SCREEN, 2.0)
        assert sim.state == "sleep"
        drive(sim, clock, SCREEN, 1.5)
        assert sim.state == "walk"  # 按新的 3 秒醒了

    def test_random_calls_follow_the_new_interval(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"behavior": {"random_call_interval": 0}})
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE
        stand(sim, clock)
        sim.apply_config(config_from_dict({"behavior": {"random_call_interval": 86400}}, env={}))
        drive(sim, clock, SCREEN, 600.0)
        # 「最小间隔」只约束两次叫声之间；启动后的第一声不受限，所以最多只会有一声
        assert recorder.calls <= 1

    def test_nap_chance_follows_the_new_value(self, clock, recorder):
        sim = make_sim(clock, recorder, cfg={"behavior": {"nap_chance": 0.0}})
        stand(sim, clock)
        sim.PAUSE_CHANCE = PetSim.PAUSE_CHANCE  # 允许它散步时随机停下来
        sim.set_state("walk", now=clock())
        sim.apply_config(config_from_dict({"behavior": {"nap_chance": 1.0}}, env={}))
        seen = set()
        for _ in range(int(300 / 0.07)):
            clock.advance(0.07)
            sim.step(clock(), SCREEN, 0.0)
            seen.add(sim.state)
        assert "sleep" in seen  # 每次停下都睡：五分钟里一定睡过


# ------------------------------------------------- 停步行为按优先级表挑
class TestPauseBehaviors:
    """散步停下时按 `_PAUSE_BEHAVIORS` 的表序从上往下问：小憩、跟着音乐晃，
    谁都摇头兜底原地发呆。表加档时骰子的消费顺序跟着表序走，这里锁着这个语义。"""

    def test_nap_wins_over_groove_when_cooldown_passed(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim._music_on = lambda: True
        sim._nap_chance = 1.0  # 小憩这一档必中
        sim._last_nap_end = clock() - sim.NAP_COOLDOWN - 1.0  # 冷却过了
        sim._pick_pause_behavior(clock(), SCREEN, random.Random(1))
        assert sim.state == "sleep"  # 先问小憩，轮不到音乐

    def test_groove_gets_its_turn_while_nap_is_cooling(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim._music_on = lambda: True
        sim.GROOVE_CHANCE = 1.0
        sim._last_nap_end = clock()  # 刚睡醒：冷却中，小憩这档轮不到
        sim._pick_pause_behavior(clock(), SCREEN, random.Random(1))
        assert sim.state == "dance"  # 跳过冷却里的小憩，直接问音乐

    def test_fallback_rests_without_rolling_again(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim._music_on = lambda: True
        sim._nap_chance = 0.0  # 冷却过了但骰子必拒
        sim.GROOVE_CHANCE = 0.0  # 音乐放着也必拒
        sim._last_nap_end = clock() - sim.NAP_COOLDOWN - 1.0
        sim._pick_pause_behavior(clock(), SCREEN, random.Random(1))
        assert sim.state == "idle"  # 兜底原地发呆


# ---------------------------------------------------------------- AI 的回复不被盖掉
class TestAnnounce:
    def test_sleeping_on_request_keeps_the_reply_visible(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.speak("那我睡啦，回来叫我~")
        sim.command("sleep", now=clock(), announce=False)
        assert sim.state == "sleep"
        assert recorder.said == ["那我睡啦，回来叫我~"]  # 没有再叠一句「先睡会儿」

    def test_waking_up_for_a_walk_keeps_the_reply_visible(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.manual_sleep(now=clock())
        recorder.said.clear()
        sim.speak("好嘞，散步去咯~")
        sim.command("walk", now=clock(), announce=False)
        assert sim.state == "walk"
        assert recorder.said == ["好嘞，散步去咯~"]  # 没有再叠一句「睡饱了」

    def test_menu_and_everything_else_still_announce(self, clock, recorder):
        sim = make_sim(clock, recorder)
        stand(sim, clock)
        sim.command("sleep", now=clock())
        assert recorder.said[-1] in default().lines.sleep

        recorder.said.clear()
        sim.command("walk", now=clock())  # 指令把它叫醒：静默醒，接着就走
        assert recorder.said == [] and sim.state == "walk"

        sim.manual_sleep(now=clock())  # 菜单「去散步」走的是这一条，会先哼一声
        recorder.said.clear()
        sim.start_walk(now=clock())
        assert recorder.said[-1] in default().lines.wake


# ---------------------------------------------------------------- 可复现
def test_same_seed_and_clock_give_identical_trajectories():
    """行为轨迹工具（scripts/behavior_trace.py）依赖这一点。"""

    def trace(seed):
        clock = Clock()  # 起点要是一个白天的钟点：换一个时区跑，它也不能正睡着
        rng = random.Random(seed)
        sim = PetSim("cat", "f", rng=rng, clock=clock, sink=Recorder())
        sim.place_at(SCREEN.right - EDGE, FLOOR)
        sim.set_state("walk", now=clock())
        out = []
        for i in range(3000):
            clock.now += 0.07
            idle = 400.0 if 1500 < i < 1800 else 3.0
            sim.step(clock.now, SCREEN, idle)
            out.append(
                (
                    sim.state,
                    sim.x,
                    sim.y,
                    sim.frame_i,
                    round(sim.blink_until, 3),
                    len(sim.hearts),
                    len(sim.hearts) and round(sim.hearts[0].x, 6),
                )
            )
        return out

    assert trace(42) == trace(42)
    assert trace(42) != trace(43)
