"""劳动节：一枚勤劳奖章、一天躺平、一张可以存的卡片。

档期、发放、存档在 FestivalEngine（这一层的规矩和元宵的小灯笼同一个：一生一枚）；
躺平是发呆小动作的一种，画面的事；卡片是 NoteCard，字都写在 behavior/cards.py。
日期用的是内置表里的档期（只在 05-01 当天）。
"""

from __future__ import annotations

import random
import time

from deskling.behavior.cards import labor_card
from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.idle_actions import IdleActionScheduler
from deskling.render.poses import POSES


def _at(month, day, hour=14, minute=0, year=2027) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


MAY_DAY = _at(5, 1)
DAY_BEFORE = _at(4, 30)
DAY_AFTER = _at(5, 2)


# ---------------------------------------------------------------- 只在 05-01 当天
def test_may_day_is_only_that_one_day():
    eng = FestivalEngine(enabled=True)
    assert [e.id for e in eng.active(MAY_DAY)] == ["labor_day"]
    assert eng.lines(MAY_DAY, "zh") == ["奖章给你，我去躺了"]
    assert eng.lines(MAY_DAY, "en") == ["A medal for you. I'm off today"]

    for other in (DAY_BEFORE, DAY_AFTER, _at(12, 1)):
        assert [e.id for e in eng.active(other)] == []
        assert eng.lines(other, "zh") == []
        assert eng.idle_actions(other) == ()
        assert eng.grant_reward(other) is None
        assert eng.take_card(other) is None


def test_turning_festivals_off_leaves_nothing():
    eng = FestivalEngine(enabled=False)
    assert eng.active(MAY_DAY) == ()
    assert eng.lines(MAY_DAY, "zh") == []
    assert eng.idle_actions(MAY_DAY) == ()
    assert eng.grant_reward(MAY_DAY) is None
    assert eng.take_card(MAY_DAY) is None


# ---------------------------------------------------------------- 奖章
def test_the_medal_is_granted_once_and_stays():
    eng = FestivalEngine(enabled=True)
    medal = eng.grant_reward(MAY_DAY)
    assert medal is not None
    assert medal.emoji == "🏅" and medal.label("zh") == "勤劳奖章"
    assert medal.label("en") == "Diligence Medal"
    assert medal.line("zh") == "勤劳奖章，给你的"
    assert eng.grant_reward(MAY_DAY) is None, "一天之内不重发"
    assert eng.grant_reward(_at(5, 1, year=2028)) is None, "明年同一天也不重发：一生一枚"

    again = FestivalEngine(enabled=True)
    again.load_dict(eng.to_dict())
    assert again.grant_reward(MAY_DAY) is None, "重启之后它还认得发过了"
    assert again.reward_pocket("zh") == [("🏅", "勤劳奖章")], "发到手的进口袋"


def test_the_medal_goes_into_the_collection_shelf():
    """收藏册「它送你的」那一组：赢来的小东西（元宵的小灯笼）和发到手的奖章都在。"""
    eng = FestivalEngine(enabled=True)
    assert eng.reward_pocket("zh") == []
    assert eng.grant_reward(MAY_DAY) is not None
    assert ("🏅", "勤劳奖章") in eng.reward_pocket("zh")
    # 元宵猜对的小灯笼走同一条架子
    t_lantern = _at(2, 20)
    assert eng.riddles(t_lantern), "元宵那天有灯谜"
    eng.note_riddle(t_lantern, "lantern_festival", 0)
    good = eng.riddle_solved(t_lantern, "lantern_festival")
    assert good is not None and good.label("zh") == "小灯笼"
    assert ("🏮", "小灯笼") in eng.reward_pocket("zh")


# ---------------------------------------------------------------- 躺平
def test_lying_down_is_offered_only_on_may_day():
    eng = FestivalEngine(enabled=True)
    assert eng.idle_actions(MAY_DAY) == ("lie",)


def test_lying_down_is_drawn_like_any_other_idle_action():
    """抽得到、也只是一次发呆的画面：和平时的伸懒腰一个抽法。"""

    def sample(extra, seed=5):
        sched = IdleActionScheduler(rng=random.Random(seed))
        started, now = [], 0.0
        for _ in range(300):
            for _tick in range(50):
                now += 0.07
                _state, action = sched.tick("idle", now, extra, close=True)
                if action:
                    started.append(action)
            now += 1.0
            sched.tick("walk", now, extra, close=True)
        return started

    started = sample(("lie",))
    assert started and set(started) <= {"stretch", "groom", "chase", "lie"}
    lain = started.count("lie")
    assert 0.1 <= lain / len(started) <= 0.4, (lain, len(started))


def test_lying_down_is_awake_lying_not_sleep():
    frames = POSES.get("lie")
    assert frames, "lie 得有帧（姿势表是照着状态名建的）"
    assert all(f["lying"] for f in frames), "躺平是趴着的姿势"
    assert all(f["eye"] == "open" for f in frames), "睁着眼歇着：睡着走的是 sleep（闭眼）"


# ---------------------------------------------------------------- 奖章卡片
def test_the_medal_card_says_what_it_is():
    card = labor_card(MAY_DAY, "zh", pet_name="团子")
    assert card.title == "五月一日"
    assert card.to == "", "收信人留空：奖章发给谁，收的人自己说了算"
    assert any("勤劳奖章" in line for line in card.lines)
    assert "躺" in card.closing
    assert card.sign == "团子"
    for line in (*card.lines, card.closing):
        assert len(line) <= 14, line


def test_the_medal_card_has_an_english_version():
    card = labor_card(MAY_DAY, "en", pet_name="Dumpling")
    assert card.title == "May Day"
    assert card.to == ""
    assert any("medal" in line.lower() for line in card.lines)
    assert card.sign == "Dumpling"
