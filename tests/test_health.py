"""健康提醒：久坐、喝水、护眼（behavior/respond.py 的节流 + sim.py 的到点动作）。

三种提醒全部默认关；开着的时候到点用一个小动作加一句话说，不用系统通知。
每种一小时至多一次；免打扰、开会、专注、夜深里不说，也不占它自己想说话的额度。
"""

from __future__ import annotations

import time

from deskling.behavior.lines import shared_lines
from deskling.behavior.respond import HEALTH_COOLDOWN_SEC, KIND_AUTO, ResponsePolicy
from deskling.behavior.sim import Bounds, PetSim
from deskling.core.config import config_from_dict, config_from_values, persisted_keys

SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1

NOON = time.mktime((2027, 1, 13, 12, 0, 0, 0, 0, -1))  # 周三正午：白天、工作日、免打扰关着
LATE_NIGHT = time.mktime((2027, 1, 13, 23, 45, 0, 0, 0, -1))  # 周三深夜：过了就寝时间

CARE = shared_lines("zh").care
HEALTH_LINES = ("health_sit", "health_water", "health_eyes")
HEALTH_WORDS = set().union(*(CARE.get(k, ()) for k in HEALTH_LINES))


def stand(sim, x=960):
    """站在地上发呆，人在电脑前。"""
    sim.place_at(x, FLOOR)
    sim.set_state("idle", now=sim._now)


# ---------------------------------------------------------------- respond 层
class TestHealthThrottle:
    def test_each_kind_at_most_once_an_hour(self):
        """每种一小时至多一次：说过以后 59 分钟内不再说，过了冷却又能说。"""
        policy = ResponsePolicy()
        assert policy.can_health("sitting", NOON)
        policy.note_health("sitting", NOON)
        assert not policy.can_health("sitting", NOON + HEALTH_COOLDOWN_SEC - 60)
        assert policy.can_health("sitting", NOON + HEALTH_COOLDOWN_SEC + 1)

    def test_kinds_are_throttled_independently(self):
        """三种各自计时：说了久坐，喝水和护眼照样轮得上。"""
        policy = ResponsePolicy()
        policy.note_health("sitting", NOON)
        assert policy.can_health("water", NOON + 1)
        assert policy.can_health("eyes", NOON + 1)

    def test_stays_silent_in_focus_quiet_meeting_and_late_night(self):
        """专注、免打扰时段、开会、夜深都不说。"""
        from deskling.behavior.respond import ResponseConfig

        policy = ResponsePolicy(config=ResponseConfig(quiet_start="00:00", quiet_end="23:59"))
        policy.note_health("sitting", NOON)
        assert not policy.can_health("sitting", NOON + HEALTH_COOLDOWN_SEC + 1), "免打扰时段"
        policy.config = ResponseConfig()
        policy._meeting = True
        assert not policy.can_health("sitting", NOON + HEALTH_COOLDOWN_SEC + 1), "开会中"
        policy._meeting = False
        policy.set_manual_focus(True, NOON)
        assert not policy.can_health("sitting", NOON + HEALTH_COOLDOWN_SEC + 1), "专注里"
        policy.set_manual_focus(False, NOON)
        assert not policy.can_health("sitting", LATE_NIGHT), "夜深了"

    def test_does_not_use_the_chatter_budget(self):
        """健康提醒不占闲聊的额度：说了提醒，它自己想说的话一句不少；
        闲聊额度用完了，到点的提醒照样轮得上。"""
        policy = ResponsePolicy()
        assert policy.can_health("water", NOON)
        policy.note_health("water", NOON)
        assert policy.within_budget(NOON), "提醒不占额度"
        for i in range(2):
            policy.note_spoken(f"第{i}句", KIND_AUTO, NOON)
        assert not policy.within_budget(NOON), "闲聊额度已用完"
        assert policy.can_health("sitting", NOON + 1), "提醒不看闲聊的额度"

    def test_clock_shift_back_keeps_the_cooldown(self):
        """时针被拨回去：冷却跟着挪，不会立刻又说一遍。"""
        policy = ResponsePolicy()
        policy.note_health("eyes", NOON)
        policy.resync(-1800.0)  # 时钟往回拨半小时：上次提醒也跟着挪
        assert not policy.can_health("eyes", NOON), "拨回去之后冷却还没过"
        policy.resync(-1900.0)  # 累计拨回一个多小时：冷却过完了
        assert policy.can_health("eyes", NOON)


# ---------------------------------------------------------------- 配置层
class TestHealthConfig:
    def test_all_off_by_default(self):
        cfg = config_from_dict({}, env={})
        assert (cfg.health.sitting, cfg.health.water, cfg.health.eyes) == (False, False, False)

    def test_round_trip(self):
        cfg = config_from_dict({"health": {"sitting": True, "eyes": True}}, env={})
        assert cfg.health.sitting and not cfg.health.water and cfg.health.eyes
        assert config_from_values(health_water=True).health.water
        for key in ("sitting", "water", "eyes"):
            assert ("health", key) in persisted_keys(), "窗口里必须有得改"


# ---------------------------------------------------------------- sim 层
def quiet_cfg(**health):
    """开着某些健康提醒、别的都安静下来的配置：夜里不犯困（不然过了就寝时间它躺下、
    还会劝你睡），发呆也不小憩（小憩那几秒会挡掉到点的提醒）。"""
    return config_from_dict(
        {"behavior": {"bedtime_enabled": False, "nap_chance": 0.0}, "health": dict(health)},
        env={},
    )


def run_for(sim, clock, seconds, idle=0.0, step=60.0):
    """按大步长推进：站着的它不走路，大步长只是把等待快进。"""
    for _ in range(int(round(seconds / step))):
        clock.advance(step)
        sim.step(clock(), SCREEN, idle)


class TestHealthTick:
    def test_all_off_means_zero_output(self, clock, recorder):
        """三种全关（默认）：跑两个小时，一个字都不说。"""
        sim = PetSim("cat", "f", config=quiet_cfg(), sink=recorder, clock=clock)
        stand(sim)
        run_for(sim, clock, 2 * 3600)
        assert recorder.said == []

    def test_when_due_it_speaks_and_strikes_a_pose(self, clock, recorder):
        """到点：久坐那句说出来，同时摆出伸懒腰的姿势。"""
        sim = PetSim(
            "cat",
            "f",
            config=quiet_cfg(sitting=True, water=True, eyes=True),
            sink=recorder,
            clock=clock,
        )
        sim.HEALTH_PROBE_SEC = 0.0  # 每一拍都看一眼到没到点
        stand(sim)
        pool = set(CARE.get("health_sit", ()))
        for _ in range(3600 + 5):
            clock.advance(1.0)
            sim.step(clock(), SCREEN, 0.0)
            if recorder.said:
                break
        assert recorder.said and recorder.said[0] in pool, f"说的该是久坐那句：{recorder.said}"
        assert sim.overlay == "stretch", f"久坐该伸懒腰，实际 {sim.overlay}"

    def test_once_an_hour_inside_a_simulation(self, clock, recorder):
        """开两个半小时：久坐说一两次，每句都是久坐那句、不掺别的健康提醒。"""
        sim = PetSim("cat", "f", config=quiet_cfg(sitting=True), sink=recorder, clock=clock)
        sim.HEALTH_PROBE_SEC = 0.0
        stand(sim)
        run_for(sim, clock, 5 * 1800)
        assert 1 <= len(recorder.said) <= 2, (
            f"两个半小时里说了 {len(recorder.said)} 次：{recorder.said}"
        )
        assert set(recorder.said) <= set(CARE.get("health_sit", ())), "只该说久坐那句"

    def test_focus_keeps_it_silent(self, clock, recorder):
        """专注里到点也不说；退出专注后下一个间隔照常。
        （它自己犯困睡下的那句话不归这里管：只看健康提醒一句都没说。）"""
        sim = PetSim("cat", "f", config=quiet_cfg(water=True), sink=recorder, clock=clock)
        sim.HEALTH_PROBE_SEC = 0.0
        stand(sim)
        sim.policy.set_manual_focus(True, clock())
        run_for(sim, clock, 2 * 3600)
        assert HEALTH_WORDS.isdisjoint(recorder.said), f"专注里不该说健康提醒：{recorder.said}"
        sim.policy.set_manual_focus(False, clock())
        pool = set(CARE.get("health_water", ()))
        for _ in range(int(2 * 3600)):
            clock.advance(1.0)
            sim.step(clock(), SCREEN, 0.0)
            if pool & set(recorder.said):
                break
        assert pool & set(recorder.said), "退出专注后到点该说"

    def test_not_at_the_desk_no_reminder(self, clock, recorder):
        """你不在电脑前：对空椅子说「坐好久了」没有意义，一句健康提醒都不说。"""
        sim = PetSim("cat", "f", config=quiet_cfg(sitting=True), sink=recorder, clock=clock)
        sim.HEALTH_PROBE_SEC = 0.0
        stand(sim)
        run_for(sim, clock, 2 * 3600, idle=9999.0)
        assert HEALTH_WORDS.isdisjoint(recorder.said), f"人不在不该提醒：{recorder.said}"

    def test_busy_pets_do_not_remind(self, clock, recorder):
        """它睡着了的时候不说。人一直不在，免得「回来了」的迎接把它叫醒。"""
        sim = PetSim("cat", "f", config=quiet_cfg(sitting=True), sink=recorder, clock=clock)
        sim.HEALTH_PROBE_SEC = 0.0
        stand(sim)
        sim.set_state("sleep", kind="away", now=clock())  # 睡下就不自己醒
        run_for(sim, clock, 2 * 3600, idle=9999.0)
        assert HEALTH_WORDS.isdisjoint(recorder.said), f"睡着不该提醒：{recorder.said}"
