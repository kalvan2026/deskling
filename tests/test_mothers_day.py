"""母亲节：它替你起草的一句话，发给在意的人。

档期、发放都在 FestivalEngine（``card`` 到点递，一天一张，档期是 05-08 起两天，
赶在正日子之前就开始）；卡是 NoteCard，字写在 behavior/cards.py，
``draft`` 是可以直接复制去发的那句。不预设收信人是谁。
"""

from __future__ import annotations

import time

from PySide6.QtWidgets import QApplication, QPushButton

from deskling.behavior.cards import NoteCard, mothers_day_card
from deskling.behavior.festivals import FestivalEngine
from deskling.ui.note_card import NoteCardDialog, full_text


def _at(month, day, hour=14, minute=0, year=2027) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


EVE = _at(5, 8)
DAY = _at(5, 9)
BEFORE = _at(5, 7)
AFTER = _at(5, 10)


# ---------------------------------------------------------------- 档期
def test_it_starts_the_day_before_and_ends_on_the_day():
    eng = FestivalEngine(enabled=True)
    assert [e.id for e in eng.active(EVE)] == ["mothers_day"]
    assert [e.id for e in eng.active(DAY)] == ["mothers_day"]
    assert eng.lines(DAY, "zh") == ["想起谁了，就说一声"]
    assert eng.lines(DAY, "en") == ["Thought of someone? Say hi"]
    for other in (BEFORE, AFTER, _at(12, 1)):
        assert [e.id for e in eng.active(other)] == []
        assert eng.lines(other, "zh") == []
        assert eng.take_card(other) is None


def test_turning_festivals_off_leaves_nothing():
    eng = FestivalEngine(enabled=False)
    assert eng.active(DAY) == ()
    assert eng.lines(DAY, "zh") == []
    assert eng.take_card(DAY) is None


def test_a_card_each_day_of_the_window():
    eng = FestivalEngine(enabled=True)
    assert eng.take_card(EVE) is not None
    assert eng.take_card(EVE + 3600) is None, "一天只给一张"
    assert eng.take_card(DAY) is not None, "第二天是新的一天，再给一张"
    assert eng.take_card(DAY + 3600) is None


# ---------------------------------------------------------------- 卡上的字
def test_the_card_is_a_draft_you_can_send_as_it_is():
    card = mothers_day_card(EVE, "zh", pet_name="团子")
    assert card.title == "母亲节"
    assert card.to == "", "收信人不预设：写给谁，你自己说了算"
    assert card.draft == "好久没说话了，最近还好吗"
    assert card.draft in card.lines[1], "草稿就印在卡上"
    assert "妈" not in full_text(card), "不预设家庭结构"
    assert "催" not in full_text(card)
    assert card.sign == "团子"
    for line in (*card.lines, card.closing):
        assert len(line) <= 14, line


def test_the_draft_changes_on_the_day_itself():
    eve = mothers_day_card(EVE, "zh", pet_name="")
    day = mothers_day_card(DAY, "zh", pet_name="")
    assert eve.draft != day.draft, "前一天和正日子各一句草稿"
    assert day.draft == "没别的，就是想你了"
    assert "妈" not in full_text(day)


def test_the_card_has_an_english_version():
    card = mothers_day_card(DAY, "en", pet_name="Dumpling")
    assert card.title == "Mother's Day"
    assert card.to == ""
    assert card.draft, "英文也有草稿"
    assert card.draft.lower().find("thinking") >= 0
    assert "mom" not in full_text(card).lower()
    assert card.draft in card.lines[1]
    assert card.sign == "Dumpling"


# ---------------------------------------------------------------- 复制草稿
def test_the_dialog_offers_to_copy_the_draft(qtbot):
    card = mothers_day_card(EVE, "zh", pet_name="团子")
    dialog = NoteCardDialog(card)
    qtbot.addWidget(dialog)
    buttons = dialog.findChildren(QPushButton)
    copy_btn = next((b for b in buttons if "复制" in b.text()), None)
    assert copy_btn is not None, "有复制草稿的按钮"

    clipboard = QApplication.clipboard()
    clipboard.setText("")
    copy_btn.click()
    assert clipboard.text() == card.draft, "复制走的就是草稿那一句，拿去就能发"
    assert dialog._status.text() == "草稿复制好了"


def test_cards_without_a_draft_have_no_copy_button(qtbot):
    bare = NoteCard("心意卡", "", ("一句",), "收尾", "")
    dialog = NoteCardDialog(bare)
    qtbot.addWidget(dialog)
    shown = [b.text() for b in dialog.findChildren(QPushButton) if not b.isHidden()]
    assert shown == ["存成图片", "收好"], "没有草稿就没有复制按钮"
