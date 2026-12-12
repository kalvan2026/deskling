"""成就：判定用已经记下的数据；到手记进存档；那句「得了个小徽章」等闲下来说；
可以关；重启不重复给。判定函数在 behavior/achievements.py 单测，接在 sim 上的
一拍一拍在后面几条。"""

from __future__ import annotations

import random
import time
from datetime import date

from conftest import Clock, Recorder, drive

from deskling.behavior.achievements import ACHIEVEMENTS, Got, due, evaluate
from deskling.behavior.achievements import due as due_fn
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.stats import CompanionStats, DayStat
from deskling.core import i18n
from deskling.core.config import config_from_dict
from deskling.state import PetState, StateStore
from deskling.ui.achievements import AchievementsDialog

SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1


def at(year, month, day, hour=12, minute=0, second=0):
    """本地时间的某个时刻。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


NOON = at(2027, 5, 6)  # 一切判定的「今天」
TODAY = date(2027, 5, 6)  # NOON 那天的日历日（测试机和它在同一个时区）


class FakeFest:
    """节日引擎的替身：evaluate 只问 ``to_dict()``。"""

    def __init__(self, data=None):
        self._d = dict(data or {})

    def to_dict(self):
        return dict(self._d)


def stats_with(**day_kwargs) -> CompanionStats:
    """一天的陪伴统计（昨天的）。字段照 DayStat 的名字给。"""
    stats = CompanionStats()
    stats.days["2027-05-05"] = DayStat(**day_kwargs)
    return stats


def judge(stats=None, **kw):
    """evaluate 的顺手封装：不关心的维度给空值。"""
    kw.setdefault("stats", stats or CompanionStats())
    kw.setdefault("bond_level", 1)
    kw.setdefault("trinkets", 0)
    kw.setdefault("memories", ())
    kw.setdefault("festival_state", None)
    kw.setdefault("story_progress", {})
    kw.setdefault("adopted_at", None)
    kw.setdefault("today", TODAY)
    return evaluate(**kw)


# ------------------------------------------------------------ 判定


def test_night_thresholds():
    ids = judge(stats_with(night=3600.0))
    assert "night_owl" in ids
    assert "dawn" not in ids  # 单日还没到四小时
    long_night = judge(stats_with(night=10 * 3600.0))
    assert {"night_owl", "night_long", "dawn"} <= set(long_night)


def test_together_and_one_hundred_days():
    ids = judge(stats_with(seconds=25 * 3600.0))
    assert "together_1d" in ids and "together_1w" not in ids
    assert "days_100" in judge(adopted_at="2027-01-20T09:00:00")  # 到 05-06 整 106 天
    assert "days_100" not in judge(adopted_at="2027-03-01T09:00:00")
    assert "days_100" not in judge(adopted_at="写坏了")


def test_interactions_collections():
    ids = judge(stats_with(pats=120, chats=120, pomodoros=12, feeds=12))
    assert {"pats_100", "chats_100", "pomo_10", "feeds_10"} <= set(ids)
    assert "pats_1000" not in ids and "chats_500" not in ids
    more = judge(stats_with(pats=1200, chats=600, pomodoros=120))
    assert {"pats_1000", "chats_500", "pomo_100"} <= set(more)
    assert "trinkets_3" in judge(trinkets=3)
    assert "trinkets_10" in judge(trinkets=11) and "trinkets_3" in judge(trinkets=11)


def test_festivals_story_memory_bond():
    fest = FakeFest(
        {
            "greeted": {"a": "2027-01-01", "b": "2027-02-01", "c": "2027-03-01"},
            "rewards": ["lantern"],
            "spring_goods": ["g1", "g2", "g3", "g4", "g5"],
        }
    )
    ids = judge(festival_state=fest)
    assert {"fest_3", "riddle_win", "spring_5"} <= set(ids)
    assert "fest_10" not in ids
    ten = judge(festival_state=FakeFest({"greeted": {f"f{i}": "2027-01-01" for i in range(10)}}))
    assert "fest_10" in ten
    stories = judge(story_progress={"seen": ["s1"], "items": ["medal"]})
    assert {"story_1", "keepsake_1"} <= set(stories) and "story_5" not in stories
    mems = [{"id": i, "kind": "fact", "content": "x"} for i in range(3)]
    assert "memory_3" in judge(memories=mems)
    assert "memory_name" in judge(memories=[{"id": "n", "kind": "name", "content": "小陈"}])
    assert "bond_2" in judge(bond_level=2) and "bond_5" not in judge(bond_level=2)
    assert "bond_5" in judge(bond_level=5)


def test_due_only_returns_the_new_ones():
    got = Got()
    assert "night_owl" in dict(due(got, stats=stats_with(night=3600.0), **_plain_kw()))
    got.add("night_owl", "2027-05-05")
    assert "night_owl" not in dict(due_fn(got, stats=stats_with(night=3600.0), **_plain_kw()))


def _plain_kw():
    """due() 要的其余维度：都给空。"""
    return dict(
        bond_level=1,
        trinkets=0,
        memories=(),
        festival_state=None,
        story_progress={},
        adopted_at=None,
        today=TODAY,
    )


# ------------------------------------------------------------ 到手的记号


def test_got_rejects_doubles_and_bad_records():
    got = Got()
    assert got.add("night_owl", "2027-05-05") is True
    assert got.add("night_owl", "2027-05-06") is False  # 已经有了
    assert got.add("not_a_badge", "2027-05-06") is True  # add 不查名单，读回的时候滤掉
    assert got.add("dawn", "") is False  # 写不出日子的宁可不记
    again = Got.from_dict(got.to_dict())
    assert again.got == {"night_owl": "2027-05-05"}


def test_got_from_dict_drops_unknown_ids():
    got = Got.from_dict({"got": {"night_owl": "2027-05-05", "ghost": "2027-05-05", "dawn": "坏的"}})
    assert got.got == {"night_owl": "2027-05-05"}


def test_achievements_section_roundtrips(tmp_path):
    store = StateStore(tmp_path / "pet.json")
    state = PetState(adopted_at="2026-01-01T09:00:00")
    got = Got()
    got.add("night_owl", "2027-05-05")
    state.achievements = got.to_dict()
    store.save(state)
    assert store.load().achievements == state.achievements


def test_the_bubble_word_is_always_short():
    """「得了个小徽章：{name}」按规矩不超过 14 个字——最长的名字也要装得下。"""
    for badge in ACHIEVEMENTS:
        text = i18n.tr("ach_bubble", name=badge.name("zh"))
        assert len(text) <= 14, f"{badge.id} 的气泡超了：{text}"
        en = i18n.tr("ach_bubble", name=badge.name("en"))
        assert len(en) <= 60  # 英文没有那条规矩，只要不是一篇作文


# ------------------------------------------------------------ 接在 sim 上


class Stage(Recorder):
    """接住 sim 说的话。"""

    def __init__(self):
        super().__init__()
        self.sim = None


def make_sim(clock, cfg=None, seed=7, **kwargs):
    sim = PetSim(
        config=config_from_dict(cfg or {}, env={}),
        sink=Stage(),
        rng=random.Random(seed),
        clock=clock,
        **kwargs,
    )
    sim.PAUSE_CHANCE = 0.0
    sim.FETCH_CHANCE = 0.0
    sim.place_at(960, FLOOR)
    sim.set_state("idle", duration=3600, now=clock())
    return sim


def test_a_badge_is_said_once_and_kept():
    clk = Clock(NOON)
    sim = make_sim(clk)
    sim.stats.days["2027-05-05"] = DayStat(night=3600.0)  # 昨夜陪了一个小时
    drive(sim, clk, SCREEN, 40)  # 一个判定周期（30 秒）过去
    assert "night_owl" in sim.achievements.got
    said = "\n".join(sim._sink.said)
    assert "夜猫子同伴" in said


def test_busy_now_said_when_idle_again():
    clk = Clock(NOON)
    sim = make_sim(clk)
    sim.stats.days["2027-05-05"] = DayStat(night=3600.0)
    sim.set_fullscreen(True)  # 前台是全屏应用：开会免打扰，话等着
    drive(sim, clk, SCREEN, 40)
    assert "night_owl" in sim.achievements.got, "记号先落下来"
    assert sim._sink.said == [], "但话等着"
    sim.set_fullscreen(False)
    drive(sim, clk, SCREEN, 40)
    assert any("夜猫子同伴" in line for line in sim._sink.said)


def test_switched_off_means_no_badges():
    clk = Clock(NOON)
    sim = make_sim(clk, cfg={"behavior": {"achievements_enabled": False}})
    sim.stats.days["2027-05-05"] = DayStat(night=3600.0)
    drive(sim, clk, SCREEN, 40)
    assert sim.achievements.got == {} and sim._sink.said == []


def test_remembered_across_restarts():
    clk = Clock(NOON)
    first = make_sim(clk)
    first.stats.days["2027-05-05"] = DayStat(night=3600.0)
    drive(first, clk, SCREEN, 40)
    saved = first.achievements.to_dict()
    second = make_sim(clk, achievements=saved)
    drive(second, clk, SCREEN, 40)
    assert second._sink.said == [], "已经给过的不再说第二遍"


# ------------------------------------------------------------ 成就页


def test_an_empty_page_says_one_calm_line(qtbot):
    dialog = AchievementsDialog()
    qtbot.addWidget(dialog)
    assert dialog.badges() == ()
    assert dialog._intro.text() == "还没有小徽章。不急。"
    assert dialog._title.text() == "小徽章"
    named = AchievementsDialog("皮皮")
    qtbot.addWidget(named)
    assert named._title.text() == "皮皮的小徽章"
    dialog.close()
    named.close()


def test_the_page_shows_earned_badges_in_order(qtbot):
    dialog = AchievementsDialog()
    qtbot.addWidget(dialog)
    dialog.set_items(
        [("night_owl", "2027-05-01"), ("together_1w", "2027-05-05"), ("ghost", "2027-05-06")]
    )
    badges = dialog.badges()
    assert len(badges) == 2, "名单里已经没有的不摆一个空壳"
    assert "夜猫子同伴" in badges[0].text() and "5月1日" in badges[0].text()
    assert "相伴一周" in badges[1].text() and "5月5日" in badges[1].text()
    assert dialog._intro.text() == "到了 2 个。都是相处里自然来的。"
    dialog.close()
