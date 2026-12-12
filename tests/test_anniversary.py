"""月纪念日（behavior/anniversary.py）：领养日起每个月的同一天，冒几颗爱心、说一句。
连着「一百天」的徽章：第 6 章看完，衣柜里多一枚能戴的常驻徽章（unlock 的 story 条件）。

时间全部用固定的本地时间戳，不看测试那天是几号。
"""

from __future__ import annotations

import random
import time

from conftest import Clock

from deskling.behavior.anniversary import due, greeting, months_elapsed
from deskling.behavior.sim import PetSim
from deskling.behavior.story import StoryPlayer, load_stories

ISO = "%Y-%m-%dT%H:%M:%S"


def _at(year, month, day, hour=12):
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


class _Sink:
    def __init__(self) -> None:
        self.said = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        pass


def _make(clk, *, adopted_at=None, story=None):
    sink = _Sink()
    sim = PetSim(sink=sink, rng=random.Random(1), clock=clk, story=story)
    sim.adopted_at = adopted_at
    return sim, sink


# ====================================================================
# 满了几个月
# ====================================================================
def test_months_since_adoption():
    assert months_elapsed("2027-01-10T08:00:00", _at(2027, 1, 10)) == 0, "领养当天是第 0 个月"
    assert months_elapsed("2027-01-10T08:00:00", _at(2027, 2, 10)) == 1
    assert months_elapsed("2027-01-10T08:00:00", _at(2027, 2, 9)) == 0


def test_a_month_end_adoptee_lands_on_the_last_day():
    """1 月 31 日领养，2 月没有 31 日：落在 2 月 28 号。"""
    assert months_elapsed("2027-01-31T08:00:00", _at(2027, 2, 28)) == 1
    assert months_elapsed("2027-01-31T08:00:00", _at(2027, 2, 27)) == 0
    assert months_elapsed("2027-01-31T08:00:00", _at(2027, 3, 31)) == 2


def test_a_feb_29th_adoptee_lands_on_the_28th_in_plain_years():
    assert months_elapsed("2024-02-29T08:00:00", _at(2025, 2, 28)) == 12
    assert months_elapsed("2024-02-29T08:00:00", _at(2025, 3, 29)) == 13


def test_months_survive_a_year_boundary_and_a_bad_string():
    assert months_elapsed("2026-12-12T08:00:00", _at(2027, 1, 12)) == 1
    assert months_elapsed("not-a-date", _at(2027, 2, 10)) == 0, "读不出来当不知道领养日"
    assert months_elapsed("", _at(2027, 2, 10)) == 0


# ====================================================================
# 今天办不办
# ====================================================================
def test_due_on_the_day_and_only_once():
    adopted = "2027-01-10T08:00:00"
    assert due(adopted, _at(2027, 2, 10), 0) == 1
    assert due(adopted, _at(2027, 2, 10), 1) == 0, "这个月已经办过了"
    assert due(adopted, _at(2027, 2, 11), 0) == 0, "过了一天不补"
    assert due(adopted, _at(2027, 3, 10), 1) == 2
    assert due(adopted, _at(2027, 1, 25), 0) == 0, "还没满一个月"
    assert due("", _at(2027, 2, 10), 0) == 0


# ====================================================================
# 那句话
# ====================================================================
def test_the_greeting_names_the_month():
    zh = greeting(3, "zh")
    assert zh == "今天满 3 个月了"
    assert len(zh) <= 14
    assert len(greeting(36, "zh")) <= 14, "满三年也放得进气泡里"
    assert greeting(3, "en") == "Month 3 of us today"


# ====================================================================
# sim 接线
# ====================================================================
def test_the_walk_in_greeting_marks_the_month():
    clk = Clock(_at(2027, 4, 10, 9))
    sim, sink = _make(clk, adopted_at="2027-03-10T08:00:00")
    text = sim.anniversary_greeting(clk())
    assert text == "今天满 1 个月了"
    assert sim.stats.celebrated_months == 1
    assert len(sim.hearts) == 4
    assert sink.said == [], "见面那句由入场去说，这里只记账和冒爱心"
    assert sim.anniversary_greeting(clk()) == "", "同一天再问没有第二遍"


def test_no_greeting_when_it_is_not_the_day():
    clk = Clock(_at(2027, 4, 10, 9))
    sim, _ = _make(clk, adopted_at="2027-03-11T08:00:00")
    assert sim.anniversary_greeting(clk()) == ""
    assert sim.stats.celebrated_months == 0


def test_no_greeting_without_an_adoption_date():
    clk = Clock(_at(2027, 4, 10, 9))
    sim, _ = _make(clk)
    assert sim.anniversary_greeting(clk()) == ""


def test_the_day_turning_mid_run_is_said_when_idle():
    clk = Clock(_at(2027, 4, 10, 12))
    sim, sink = _make(clk, adopted_at="2027-03-10T08:00:00")
    sim.set_state("idle", now=clk())
    sim._anniversary_tick(clk())
    assert sink.said == [], "探看的间隔还没到"
    clk.advance(21)
    sim._anniversary_tick(clk())
    assert sink.said == ["今天满 1 个月了"]
    assert sim.stats.celebrated_months == 1
    assert len(sim.hearts) == 4
    clk.advance(21)
    sim._anniversary_tick(clk())
    assert sink.said == ["今天满 1 个月了"], "办过了就不再说"


def test_the_tick_is_wired_into_the_companion_beat():
    clk = Clock(_at(2027, 4, 10, 12))
    sim, sink = _make(clk, adopted_at="2027-03-10T08:00:00")
    sim.set_state("idle", now=clk())
    sim._companion_tick(clk(), lambda: 0.0)
    assert sink.said == []
    clk.advance(25)
    sim._companion_tick(clk(), lambda: 0.0)
    assert sink.said == ["今天满 1 个月了"], "每秒的那一拍里带着这一眼"


def test_quiet_hours_hold_the_ritual_back():
    """免打扰时段先不办，记号也不落；能说了再办。到了睡觉的点也没说上，这个月就不算了。"""
    clk = Clock(_at(2027, 4, 10, 12))
    sim, sink = _make(clk, adopted_at="2027-03-10T08:00:00")
    sim.set_state("idle", now=clk())
    sim.policy.config.quiet_start = "00:00"
    sim.policy.config.quiet_end = "23:59"
    clk.advance(21)
    sim._anniversary_tick(clk())
    assert sink.said == []
    assert sim.stats.celebrated_months == 0, "没说上就不算办过"
    sim.policy.config.quiet_start = ""
    sim.policy.config.quiet_end = ""
    clk.advance(21)
    sim._anniversary_tick(clk())
    assert sink.said == ["今天满 1 个月了"]


# ====================================================================
# 「一百天」：第 6 章、常驻徽章
# ====================================================================
def _chapter_beats(stories, prefix):
    return {b.id for s in stories for b in s.beats if b.id.startswith(prefix)}


def _play(sim, player, clk, bounds):
    """把排到的一段放到放完（不打扰，让它自己收尾）。"""
    beat = sim.story_due("rest", clk())
    if beat is None:
        return None
    assert sim.start_scene(beat, clk())
    for _ in range(400):
        clk.advance(0.5)
        sim.step(clk(), bounds)
        if not sim.in_scene:
            break
    assert not sim.in_scene
    return beat


def test_the_chapter_arrives_on_day_hundred_and_the_badge_fits_the_wardrobe():
    from deskling.behavior.sim import Bounds

    stories = load_stories(lang="zh")
    player = StoryPlayer(stories)
    clk = Clock(_at(2027, 4, 30, 10))
    sim, _ = _make(clk, adopted_at="2027-01-20T09:00:00", story=player)
    bounds = Bounds(0, 800, 600)
    # 还没满一百天（1-20 领养，这里才到第 99 天）：什么也看不到
    early = Clock(_at(2027, 4, 29, 10))
    sim2, _ = _make(early, adopted_at="2027-01-20T09:00:00", story=StoryPlayer(stories))
    for s in stories:
        for b in s.beats:
            if not b.id.startswith("ch6"):
                sim2.story.seen.append(b.id)
    assert sim2.story_due("rest", early()) is None, "没满一百天：剧情链通了也不放"

    # 老用户：前五章都看过，领养满一百天早于这个版本——第一回排片就放
    for s in stories:
        for b in s.beats:
            if not b.id.startswith("ch6"):
                player.seen.append(b.id)
    beat = sim.story_due("rest", clk())
    assert beat is not None and beat.id == "ch6_notes"
    assert _play(sim, player, clk, bounds) is beat
    assert "hundred_notes" in player.items, "手记交给你了"
    # 隔一天才是下一段
    assert sim.story_due("rest", clk()) is None
    clk.advance(86400)
    sim.step(clk(), bounds)  # 隔夜的这一拍先消化掉：隔 300 秒以上的拍会把没放完的剧情搁下
    beat = sim.story_due("rest", clk())
    assert beat is not None and beat.id == "ch6_badge"
    assert _play(sim, player, clk, bounds) is beat
    assert "hundred_badge" in player.items
    assert "hundred_badge" in sim.wardrobe.granted, "看完了，徽章记成到过手"
    assert "hundred_badge" in sim.owned_accessories(), "衣柜里挑得了"
    assert ("📓", "一百天的手记") in player.keepsakes("zh")
    assert ("🏵️", "常驻徽章") in player.keepsakes("zh")
    # 两段都看过了：不再触发
    assert sim.story_due("rest", clk()) is None


def test_the_badge_waits_for_the_chapter():
    """没看过第二段的，衣柜里没有这枚；看过了、哪怕相处记录被清掉，到过手的还在。"""
    badge = None
    from deskling.characters import accessories as registry

    badge = registry.find("hundred_badge")
    assert not badge.unlock.always
    assert not badge.unlock.level and not badge.unlock.first and not badge.unlock.festival
    assert badge.unlock.story == "ch6_badge"
    from deskling.behavior.unlocks import is_unlocked, satisfied

    assert not satisfied(badge.unlock, level=6, firsts=(), visited=(), seen=("ch6_notes",))
    assert satisfied(badge.unlock, level=1, firsts=(), visited=(), seen=("ch6_badge",))
    assert not is_unlocked(badge, level=1, firsts=(), visited=())
    assert is_unlocked(badge, level=1, firsts=(), visited=(), seen=("ch6_badge",))
    assert is_unlocked(badge, level=1, firsts=(), visited=(), granted=("hundred_badge",))
