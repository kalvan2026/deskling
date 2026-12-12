"""520 的表白和 525「我爱我」：一句看关系阶段的话、一分钟深呼吸、一张卡片。

520 的表白写在节日表的 ``stage_lines``（键是羁绊级）：处到哪一步说几分，
说了不轮换；引擎怎么挑在节日闲话那组测试里。525 的深呼吸是节日表里的 ``breath``：
闲话三句说完闭眼呼吸，节拍是方形呼吸法（吸四拍、屏四拍、呼四拍、停四拍，
放松练习里常用的节拍），做四轮约一分钟；没有任何治疗式的承诺。卡片是 NoteCard，
字都写在 behavior/cards.py。日期用的是内置表里的档期（各只在当天）。
"""

from __future__ import annotations

import time

from deskling.behavior.cards import wellbeing_card
from deskling.behavior.festivals import FestivalEngine


def _at(month, day, hour=14, minute=0, year=2027) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


MAY_20 = _at(5, 20)
MAY_25 = _at(5, 25)
NEITHER = (_at(5, 19), _at(5, 21), _at(5, 24), _at(5, 26))


# ---------------------------------------------------------------- 档期
def test_each_day_is_only_that_one_day():
    eng = FestivalEngine(enabled=True)
    assert [e.id for e in eng.active(MAY_20)] == ["confession_day"]
    assert [e.id for e in eng.active(MAY_25)] == ["wellbeing_day"]
    for other in NEITHER:
        assert [e.id for e in eng.active(other)] == []
        assert eng.take_greeting(other) is None
        assert eng.take_chatter(other, "zh") is None
        assert eng.take_card(other) is None


def test_turning_festivals_off_leaves_nothing():
    eng = FestivalEngine(enabled=False)
    assert eng.active(MAY_20) == ()
    assert eng.active(MAY_25) == ()
    assert eng.take_greeting(MAY_20) is None
    assert eng.take_card(MAY_25) is None


# ---------------------------------------------------------------- 520 的表白
def test_the_confession_greets_by_the_bond_level():
    eng = FestivalEngine(enabled=True)
    fest = eng.take_greeting(MAY_20)
    assert fest is not None and fest.id == "confession_day"
    zh3 = eng.greeting_line(fest, "zh", bond_level=3)
    zh5 = eng.greeting_line(fest, "zh", bond_level=5)
    en3 = eng.greeting_line(fest, "en", bond_level=3)
    assert zh3 and zh5 and en3
    assert zh3 != zh5, "处到哪一步说几分"
    assert len(zh3) <= 14, zh3
    assert eng.take_greeting(MAY_20) is None, "一天只打一次招呼"


# ---------------------------------------------------------------- 525 的深呼吸和卡
def test_the_breathing_day_greets_and_hands_a_card():
    eng = FestivalEngine(enabled=True)
    fest = eng.take_greeting(MAY_25)
    assert fest is not None and fest.id == "wellbeing_day"
    assert eng.greeting_line(fest, "zh", bond_level=None) != "", "见面话不分级，谁都在"
    assert eng.take_card(MAY_25) is not None
    assert eng.take_card(MAY_25) is None, "一天只递一张"


def test_the_wellbeing_card_offers_one_small_thing():
    card = wellbeing_card(MAY_25, "zh", pet_name="团子")
    assert card.title == "五月二十五"
    assert card.sign == "团子"
    assert "今天为自己做一件小事" in card.lines
    assert "都算数" in card.lines
    assert card.closing == "不急，想到了再做"
    text = "".join(card.lines) + card.closing
    assert "治" not in text and "疗" not in text, "没有治疗式的承诺"


def test_the_wellbeing_card_has_an_english_version():
    card = wellbeing_card(MAY_25, "en", pet_name="Dumpling")
    assert card.title == "May 25"
    assert card.sign == "Dumpling"
    assert "One small thing" in card.lines[0]
    assert card.closing == "No rush. Whenever you like"
