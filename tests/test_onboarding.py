"""领养的小窗和改名的小窗：三页怎么翻、点了哪一格就换成哪一只、名字怎么规整、「先这样」
怎么收尾、回调出错不挂、窗口摆在哪儿、屏幕小了怎么滚动。

这儿只看窗口自己，不开整个应用（「只在没有存档的第一次开」「名字进存档、托盘和 AI 那边
跟着叫」在 tests/test_app_wiring.py）。换一只、它现在是谁都从 ``Rig`` 走，照 app.py 的接法。
"""

from __future__ import annotations

import json
import sys

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QValidator
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFrame, QPushButton, QScrollArea

from deskling.behavior.personality import AXES, describe
from deskling.characters import registered
from deskling.core import i18n, paths
from deskling.ui import onboarding
from deskling.ui.onboarding import (
    BIG_PIC_W,
    CARD_W,
    MIN_H,
    MIN_W,
    NAME_CHARS,
    NAME_UNITS,
    NEAR_GAP,
    AdoptionDialog,
    RenameDialog,
    choices,
    clean_name,
    name_units,
    preview,
)

FAILED = "这会儿没换上，过会儿再点。"  # 换不成时窗口底下那一句（和衣柜共用一条词条）
CAT, DUCK, PENGUIN = ("cat", "f"), ("duck", "f"), ("penguin", "f")
ACCEPTED, REJECTED = QDialog.DialogCode.Accepted.value, QDialog.DialogCode.Rejected.value


class Rig:
    """照 app.py 的接法：「它现在是谁」和「换成这一只」都从这儿走。"""

    def __init__(self) -> None:
        self.look = CAT
        self.calls = []  # 窗口转达过来的 (角色, 形态)
        self.broken = False  # 打开它：换角色出故障
        self.refused = False  # 打开它：换角色没成（不抛，只是没换成）
        self.near = QRect(600, 560, 200, 200)  # 桌宠的窗口
        self.room = QRect(0, 0, 1600, 900)  # 它所在的那块屏幕

    def pick(self, character_id, variant_id):
        self.calls.append((character_id, variant_id))
        if self.broken:
            raise OSError("磁盘只读")
        if self.refused:
            return False
        self.look = (character_id, variant_id)
        return True

    def anchor(self):
        return self.near, self.room

    def adopt(self, **instead) -> AdoptionDialog:
        hooks = dict(pick=self.pick, look=lambda: self.look, anchor=self.anchor)
        hooks.update(instead)
        return AdoptionDialog(**hooks)

    def rename(self, name="", **instead) -> RenameDialog:
        hooks = dict(name=name, look=lambda: self.look, anchor=self.anchor)
        hooks.update(instead)
        return RenameDialog(**hooks)


@pytest.fixture
def rig():
    return Rig()


def open_it(qtbot, dialog):
    """开出来、等它摆稳。"""
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.wait(60)
    return dialog


def tile_of(dialog, character_id, variant_id):
    return next(
        tile
        for tile in dialog.tiles()
        if (tile.character_id, tile.variant_id) == (character_id, variant_id)
    )


def checked(dialog) -> list:
    return [(tile.character_id, tile.variant_id) for tile in dialog.tiles() if tile.isChecked()]


def button_named(dialog, text):
    return next(button for button in dialog.findChildren(QPushButton) if button.text() == text)


def echo(dialog) -> str:
    """名字框底下那一句话。"""
    page = getattr(dialog, "_name", None) or dialog._page  # noqa: SLF001
    return page._echo.text()  # noqa: SLF001


def painted(dialog) -> int:
    """窗口截图里和左上角底色不一样的像素有多少（看的是画没画出东西）。

    Windows 的离屏渲染抓这种大窗口的图会把整个测试进程带崩（只在 macOS 上
    试通过），那边的 CI 先跳过像素断言，别把同进程的其他测试一起拖下水。
    """
    if sys.platform == "win32":
        pytest.skip("Windows 离屏抓窗口图会崩（只在 macOS 上试通过）")
    raw = bytes(dialog.grab().toImage().constBits())
    corner = raw[:4]
    return sum(1 for i in range(0, len(raw), 4) if raw[i : i + 4] != corner)


def catalog(lang: str) -> dict:
    return json.loads((paths.resource("i18n") / f"{lang}.json").read_text(encoding="utf-8"))


def characters(text: str) -> int:
    """一句话里有几个字（标点不算）。"""
    return sum(1 for ch in text if ch.isalnum())


def longest_variant() -> str:
    """字最多的那个形态名（起名、改名时它说的一句话要把这个名字放进去）。"""
    names = [ch.variant(vid).display("zh") for ch in registered() for vid in ch.variant_ids]
    return max(names, key=characters)


# ==================================================================== 能挑的几只、预览图
def test_every_character_is_there_once_per_variant_in_order():
    pairs = [(ch.id, vid) for ch in registered() for vid in ch.variant_ids]
    assert choices() == pairs
    assert {CAT, DUCK, PENGUIN} <= set(pairs), "猫猫、鸭鸭、企鹅各自的形态都在"


def test_the_preview_is_a_picture_of_that_one(qtbot):
    cat, ginger = preview("cat", "f"), preview("cat", "m")
    assert cat.toImage() != ginger.toImage(), "形态不一样，画出来也不一样"
    assert cat.deviceIndependentSize().width() == pytest.approx(100.0)
    assert cat.toImage().width() == 200, "位图按两倍画，高分屏上也清楚"
    # 没说是谁、或者说了个不认识的：按默认那只（鸭鸭的第一个形态）画，不出错
    for who in ((None, None), ("no_such_pack_pet", "nope")):
        assert preview(*who).toImage() == preview("duck", "m").toImage()
    big = preview("penguin", "f", BIG_PIC_W)
    assert abs(big.deviceIndependentSize().width() - BIG_PIC_W) <= 1  # 按比例取整，差不到一像素


# ==================================================================== 名字
def test_a_name_is_counted_by_how_wide_it_is():
    assert name_units("皮皮") == 2.0 and name_units("ab") == 1.0
    assert name_units("！") == 1.0, "全角标点占一格"
    assert name_units("e\u0301") == 0.5, "组合符号跟着前一个字，不占地方"
    assert name_units("a\u200bb") == 1.0, "零宽的东西不占地方"
    assert name_units("") == 0.0 and name_units(None) == 0.0


def test_a_name_is_cleaned_up_and_never_wider_than_eight_characters():
    assert NAME_UNITS == 8.0
    assert clean_name("  皮皮\t ") == "皮皮"
    assert clean_name("皮 皮\n") == "皮 皮", "中间的空白收成一个空格"
    assert clean_name("皮\x00皮") == "皮皮", "控制字符不留"
    assert clean_name("皮\u200b皮") == "皮皮"
    assert clean_name("e\u0301lan") == "e\u0301lan", "带重音的字母整个留下"
    assert clean_name(None) == "" and clean_name(123) == "123"
    assert clean_name("一二三四五六七八九十") == "一二三四五六七八"
    assert clean_name("一二三四五六七八九abc") == "一二三四五六七八"
    assert clean_name("abcdefghijklmnopq") == "abcdefghijklmnop", "半个宽的字算半个"
    assert clean_name("一二三四五六七abc") == "一二三四五六七ab"
    assert clean_name("一二三四五六七ab\u0301c") == "一二三四五六七ab\u0301"


def test_the_name_box_refuses_control_characters_and_holds_overlong_ones(qtbot, rig):
    validator = onboarding._NameValidator()
    assert validator.validate("皮皮", 0)[0] == QValidator.State.Acceptable
    assert validator.validate("\t皮 皮", 0)[0] == QValidator.State.Acceptable, "空格、制表符照收"
    assert validator.validate("", 0)[0] == QValidator.State.Acceptable, "空着也行"
    assert validator.validate("一二三四五六七八", 0)[0] == QValidator.State.Acceptable
    overlong = validator.validate("一二三四五六七八九", 0)[0]
    assert overlong == QValidator.State.Intermediate, "太长的先让看着，落盘时截到八个宽"
    assert validator.validate("皮\x01皮", 0)[0] == QValidator.State.Invalid
    edit = open_it(qtbot, rig.adopt())._name._edit  # noqa: SLF001
    assert edit.maxLength() == NAME_CHARS == 16 and edit.isClearButtonEnabled()


# ==================================================================== 领养：摆出来的是什么
def test_the_first_page_lists_everyone_with_the_one_on_screen_ticked(qtbot, rig):
    rig.look = DUCK
    dialog = open_it(qtbot, rig.adopt())
    assert dialog.windowTitle() == dialog._title.text() == "带它回家"  # noqa: SLF001
    assert dialog._intro.text() == "先挑一只。点一下它就变过去。"  # noqa: SLF001
    assert dialog._top.text() == "先这样", "右上角随时能先这样"  # noqa: SLF001
    assert dialog.page() == 0
    assert dialog._back.isHidden(), "第一页没有「上一步」"  # noqa: SLF001
    assert dialog._next.text() == "下一步" and dialog._next.isDefault()  # noqa: SLF001
    assert dialog._status.text() == "" and dialog._status.objectName() == "hint"  # noqa: SLF001
    assert checked(dialog) == [DUCK], "屏幕上是哪只，哪一格就打着勾"
    duck, penguin = tile_of(dialog, *DUCK), tile_of(dialog, *PENGUIN)
    assert duck.text() == "鸭鸭 小黄鸭妹妹" and penguin.text() == "冰冰 企鹅妹妹"
    assert duck.accessibleName() == duck.text(), "读屏软件念得出来这一格是谁"
    assert painted(dialog) > 5000
    assert dialog.windowModality() == Qt.WindowModality.NonModal, "开着也不挡着逗它"


def test_clicking_a_tile_changes_the_pet_at_once_and_the_tick_follows(qtbot, rig):
    rig.look = CAT
    dialog = open_it(qtbot, rig.adopt())
    before = dialog._name._pic.pixmap().toImage()  # noqa: SLF001
    tile_of(dialog, *PENGUIN).click()
    assert rig.calls == [PENGUIN], "点了哪一格，就把 (角色, 形态) 交给调用方"
    assert rig.look == PENGUIN and checked(dialog) == [PENGUIN], "换上了：勾挪过去"
    after = dialog._name._pic.pixmap().toImage()  # noqa: SLF001
    assert after != before, "起名那一页的大图也换成它了"

    tile_of(dialog, *PENGUIN).click()  # 点的就是屏幕上这一只：不用再换
    assert rig.calls == [PENGUIN] and checked(dialog) == [PENGUIN]
    tile_of(dialog, "penguin", "m").click()
    assert rig.calls == [PENGUIN, ("penguin", "m")], "同一个角色的另一个形态也算一格"


def test_three_pages_and_what_the_buttons_do(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    dialog.next()
    assert dialog.page() == 1 and not dialog._back.isHidden()  # noqa: SLF001
    assert dialog._intro.text() == "给它起个名字。空着也行，随时能改。"  # noqa: SLF001
    assert dialog._next.text() == "下一步" and dialog._back.text() == "上一步"  # noqa: SLF001
    QTest.keyClick(dialog._name._edit, Qt.Key.Key_Return)  # noqa: SLF001
    assert dialog.page() == 2, "名字框里按回车也是「下一步」"
    assert dialog._next.text() == "就是它了"  # noqa: SLF001
    assert dialog._intro.text() == "它刚来时的性子。只是个开头。"  # noqa: SLF001
    dialog.back()
    assert dialog.page() == 1
    dialog.show_page(99)
    assert dialog.page() == 2, "翻过头的停在最后一页"
    dialog.show_page(-3)
    assert dialog.page() == 0, "翻回头的停在第一页"
    done = []
    dialog.finished.connect(done.append)
    dialog.next()
    dialog.next()
    assert dialog.page() == 2
    dialog.next()
    assert dialog.result() == ACCEPTED and done == [ACCEPTED], "最后一页上「就是它了」：办完了"


def test_skip_is_always_one_click_away_and_keeps_what_was_picked(qtbot, rig):
    """每一页右上角都是「先这样」，Esc 一样。跳过了什么不少：跳之前起了的名、挑的性子
    窗口都还留着，由调用方来取。从开到办完最多点三下，从任何一页先这样只点一下。"""
    dialog = open_it(qtbot, rig.adopt())
    results = []
    dialog.finished.connect(results.append)
    dialog._name._edit.setText("皮皮")  # noqa: SLF001
    dialog._temper.rows()[0]._plus.setChecked(True)  # noqa: SLF001
    assert dialog.page() == 0, "起了名、挑了性子都还在第一页"
    button_named(dialog, "先这样").click()
    assert dialog.result() == REJECTED and results == [REJECTED]
    assert dialog.name() == "皮皮" and dialog.picks() == {"clingy": 1}

    second = open_it(qtbot, rig.adopt())
    second.next()
    second.next()
    assert button_named(second, "先这样").isVisible(), "最后一页上也有「先这样」"
    QTest.keyClick(second, Qt.Key.Key_Escape)
    assert second.result() == REJECTED, "Esc 也是先这样"
    third = open_it(qtbot, rig.adopt())
    third.close()  # 标题栏上的关闭
    assert third.result() == REJECTED and third.name() == "" and third.picks() == {}


def test_the_echo_under_the_name_box_is_what_it_will_say(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    assert echo(dialog) == "它一开口就是：那我先住下啦"
    edit = dialog._name._edit  # noqa: SLF001
    edit.setText("  皮皮  ")
    assert echo(dialog) == "它一开口就是：皮皮，请多指教", "照规整过以后的名字写"
    assert dialog.name() == "皮皮"
    edit.setText("一二三四五六七八九十")
    assert dialog.name() == "一二三四五六七八"
    assert echo(dialog) == "它一开口就是：一二三四五六七八，请多指教"
    edit.setText("   ")
    assert dialog.name() == "" and echo(dialog) == "它一开口就是：那我先住下啦"


def test_temper_starts_even_and_reports_only_what_you_picked(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    rows = dialog._temper.rows()  # noqa: SLF001
    assert [row.axis for row in rows] == list(AXES)
    assert [row._ask.text() for row in rows] == [  # noqa: SLF001
        "挨着你，还是自己待着？",
        "爱动爱闹，还是安安静静？",
        "嘴上不老实，还是有话直说？",
    ]
    ends = (("黏人", "独立"), ("活泼", "安静"), ("傲娇", "直率"))
    for row, (plus, minus) in zip(rows, ends):
        assert row.pick() == 0, "一上来都是「顺其自然」"
        assert [radio.text() for radio in row.radios()] == [
            f"{plus}一点",
            "顺其自然",
            f"{minus}一点",
        ]
        assert [radio.isChecked() for radio in row.radios()] == [False, True, False]
    assert dialog.picks() == {}, "都是顺其自然：什么都不改"

    rows[0]._plus.setChecked(True)  # noqa: SLF001
    rows[2]._minus.setChecked(True)  # noqa: SLF001
    rows[1]._plus.setChecked(True)  # noqa: SLF001
    rows[1]._minus.setChecked(True)  # noqa: SLF001
    assert dialog.picks() == {"clingy": 1, "lively": -1, "tsundere": -1}
    assert [radio.isChecked() for radio in rows[1].radios()] == [False, False, True], (
        "一行里的三个只能挑一个"
    )
    rows[0].radios()[1].setChecked(True)  # 改回顺其自然
    assert dialog.picks() == {"lively": -1, "tsundere": -1}


# ==================================================================== 出错不挂
def test_a_pick_that_fails_only_leaves_a_line_under_the_window(qtbot, rig, caplog):
    rig.broken = True
    dialog = open_it(qtbot, rig.adopt())
    with caplog.at_level("ERROR"):
        tile_of(dialog, *DUCK).click()
    assert dialog._status.text() == FAILED and dialog._status.objectName() == "error"  # noqa: SLF001
    assert checked(dialog) == [CAT] and dialog.isVisible(), "没换上：勾还在原来那只上，窗口照常开着"
    assert rig.calls == [DUCK] and any("换角色出错" in record.message for record in caplog.records)

    rig.broken, rig.refused = False, True
    tile_of(dialog, *DUCK).click()  # 这回没抛，只是说没换成
    assert dialog._status.text() == FAILED and checked(dialog) == [CAT]
    rig.refused = False
    tile_of(dialog, *DUCK).click()
    assert dialog._status.text() == "" and dialog._status.objectName() == "hint"  # noqa: SLF001
    assert checked(dialog) == [DUCK], "换上了：那句收走"


def test_nobody_can_tell_who_it_is_and_the_window_still_opens(qtbot, rig):
    def boom():
        raise OSError("问不出来")

    dialog = open_it(qtbot, rig.adopt(look=boom))
    assert checked(dialog) == [] and dialog.isVisible()
    assert dialog._status.text() == FAILED, "窗口底下说一句，不出别的声"  # noqa: SLF001
    for odd in (None, "ab", 7):
        window = open_it(qtbot, rig.rename(name="皮皮", look=lambda odd=odd: odd))
        assert window.isVisible() and window.name() == "皮皮", "给得不像就当没给，窗口照开"
        window.close()


def test_an_anchor_that_cannot_answer_puts_the_window_in_the_middle_of_the_screen(qtbot, rig):
    def boom():
        raise OSError("问不出来")

    dialog = open_it(qtbot, rig.adopt(anchor=boom))
    room = onboarding.screen_of(dialog).availableGeometry()
    assert room.contains(dialog.frameGeometry())
    center, mine = room.center(), dialog.frameGeometry().center()
    assert abs(center.x() - mine.x()) <= 2 and abs(center.y() - mine.y()) <= 2


# ==================================================================== 摆在哪儿、装不下怎么滚
def test_the_window_sits_beside_the_pet_bottom_to_bottom(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    frame = dialog.frameGeometry()
    assert frame.right() == rig.near.left() - NEAR_GAP - 1, "在桌宠的左边"
    assert frame.bottom() == rig.near.bottom(), "底边对齐"
    assert rig.room.contains(frame) and dialog.width() == CARD_W


def test_when_the_left_is_taken_it_goes_to_the_pets_right(qtbot, rig):
    rig.near = QRect(0, 600, 200, 200)  # 桌宠贴着屏幕左边
    dialog = open_it(qtbot, rig.adopt())
    frame = dialog.frameGeometry()
    assert frame.left() == rig.near.right() + 1 + NEAR_GAP
    assert frame.bottom() == rig.near.bottom()
    assert rig.room.contains(frame)


def test_without_a_pet_to_sit_next_to_it_takes_the_middle_of_the_screen(qtbot, rig):
    dialog = open_it(qtbot, AdoptionDialog(pick=rig.pick, look=lambda: rig.look))
    room = onboarding.screen_of(dialog).availableGeometry()
    assert room.contains(dialog.frameGeometry())
    center, mine = room.center(), dialog.frameGeometry().center()
    assert abs(center.x() - mine.x()) <= 2 and abs(center.y() - mine.y()) <= 2


def test_turning_pages_does_not_make_the_window_jump(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    heights = [dialog.height()]
    for page in (1, 2, 0, 2):
        dialog.show_page(page)
        qtbot.wait(40)
        heights.append(dialog.height())
    assert len(set(heights)) == 1, f"翻页时窗口长高缩短了: {heights}"
    assert heights[0] > MIN_H


def test_on_a_small_screen_it_shrinks_and_scrolls_instead_of_running_off(qtbot, rig):
    small = QRect(0, 0, 700, 430)
    dialog = open_it(qtbot, rig.adopt())
    dialog.fit_screen(small)
    qtbot.wait(60)
    frame = dialog.frameGeometry()
    assert small.contains(frame), "连标题栏一起算，都在屏幕里"
    assert frame.height() == 430 and frame.width() <= 700
    stage = dialog._stage  # noqa: SLF001
    bar = stage.verticalScrollBar()
    assert bar.maximum() > 0, "第一页装不下：在里头滚动"
    assert stage._holder.height() > stage.viewport().height()  # noqa: SLF001
    bar.setValue(bar.maximum())  # 滚到底：最后一排也看得到
    qtbot.wait(40)
    assert bar.value() == bar.maximum() and painted(dialog) > 5000

    dialog.next()
    qtbot.wait(60)
    assert bar.maximum() == 0, "翻到矮的那一页：不用滚了，滚动条跟着收回去"
    dialog.show_page(0)
    qtbot.wait(60)
    assert bar.maximum() > 0, "翻回来：又得滚"


def test_a_screen_smaller_than_the_window_itself_still_leaves_something_usable(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    dialog.fit_screen(QRect(40, 30, 200, 100))  # 比「再小也不比这更小」还小
    frame = dialog.frameGeometry()
    # 标题、说明、底下那排按钮怎么都得留一行，再矮布局自己也不肯缩
    assert dialog.width() == MIN_W and MIN_H <= dialog.height() <= MIN_H + 60
    assert (frame.left(), frame.top()) == (40, 30), "挪回屏幕的左上角"
    assert button_named(dialog, "先这样").isVisible() and painted(dialog) > 5000


# ==================================================================== 两种语言、话都不长
def test_the_pages_speak_english(qtbot, rig):
    i18n.set_language("en")
    try:
        dialog = open_it(qtbot, rig.adopt())
        assert dialog.windowTitle() == "Bring it home"  # noqa: SLF001
        assert dialog._top.text() == "Skip for now" and dialog._back.text() == "Back"  # noqa: SLF001
        assert dialog._intro.text() == "Pick one first. Click one and it changes."  # noqa: SLF001
        assert tile_of(dialog, *DUCK).text() == "Ducky Ducky girl"
        assert echo(dialog) == "The first thing it says: I'll move in, then"
        dialog.next()
        assert dialog._back.text() == "Back" and dialog._next.text() == "Next"  # noqa: SLF001
        dialog.next()
        assert dialog._next.text() == "Take it home"  # noqa: SLF001
        rows = dialog._temper.rows()  # noqa: SLF001
        assert [row._ask.text() for row in rows] == [  # noqa: SLF001
            "Close to you, or happy on its own?",
            "Bouncy and playful, or calm and quiet?",
            "A bit sharp-tongued, or says what it means?",
        ]
        assert [radio.text() for radio in rows[0].radios()] == [
            "A bit clingy",
            "Let it be",
            "A bit independent",
        ]
        assert painted(dialog) > 5000
    finally:
        i18n.set_language("zh")


def test_switching_the_language_rewords_the_open_window(qtbot, rig):
    dialog = open_it(qtbot, rig.adopt())
    dialog._name._edit.setText("Pip")  # noqa: SLF001
    i18n.set_language("en")
    try:
        dialog.retranslate()
        assert dialog.windowTitle() == "Bring it home"  # noqa: SLF001
        assert echo(dialog) == "The first thing it says: Pip, nice to meet you"
    finally:
        i18n.set_language("zh")
        dialog.retranslate()
    assert dialog.windowTitle() == "带它回家" and echo(dialog) == "它一开口就是：Pip，请多指教"


def test_every_line_it_says_stays_short_whatever_the_name():
    """它开口说的那几句不超过 14 个字：名字按最长的（八个汉字宽）、形态名也按最长的算。"""
    zh = catalog("zh")
    longest_name = "一二三四五六七八"
    for key in ("adopt_line_named", "adopt_line_renamed"):
        assert characters(zh[key].format(name=longest_name)) <= 14, key
    for key in ("adopt_line_cleared", "rename_intro"):
        assert characters(zh[key].format(variant=longest_variant())) <= 14, key
    assert characters(zh["adopt_line_unnamed"]) <= 14


def test_the_interface_copy_is_short_too():
    """窗口上的文案不超过 14 个字（标点不算）：和衣柜那个小窗一个规矩。"""
    zh, en = catalog("zh"), catalog("en")
    mine = {key for key in zh if key.startswith(("adopt_", "rename_"))}
    assert mine == {key for key in en if key.startswith(("adopt_", "rename_"))}
    assert mine >= {
        "adopt_title",
        "adopt_skip",
        "adopt_back",
        "adopt_next",
        "adopt_finish",
        "adopt_pick_hint",
        "adopt_name_hint",
        "adopt_name_preview",
        "adopt_temper_hint",
        "adopt_row_clingy",
        "adopt_row_lively",
        "adopt_row_tsundere",
        "adopt_opt_more",
        "adopt_opt_even",
        "rename_title",
        "rename_intro",
        "rename_ok",
    }
    for key in mine | {"menu_rename"}:
        # 名字框底下那句里嵌着它要说的话（另一条词条，单独数过）：这里只数前半句
        filled = zh[key].format(
            name="一二三四五六七八",
            trait="傲娇",
            variant=longest_variant(),
            line="",
        )
        assert characters(filled) <= 14, (key, zh[key])


def test_the_trait_names_on_the_options_are_the_ones_the_settings_page_uses():
    assert describe("clingy", True, "zh") == "黏人"
    assert describe("clingy", False, "en") == "Independent"
    assert describe("tsundere", True, "zh") == "傲娇"


# ==================================================================== 改名
def test_renaming_opens_with_the_name_it_has_now(qtbot, rig):
    rig.look = CAT
    dialog = open_it(qtbot, rig.rename(name=" 皮皮 "))
    assert dialog.windowTitle() == "给它改名"
    assert dialog._top.text() == "关闭"  # noqa: SLF001
    assert dialog._intro.text() == "清空的话，它还叫奶油猫妹妹。"  # noqa: SLF001
    page = dialog._page  # noqa: SLF001
    assert page._edit.text() == "皮皮" and dialog.name() == "皮皮"  # noqa: SLF001
    assert page._pic.pixmap().deviceIndependentSize().width() == pytest.approx(BIG_PIC_W)  # noqa: SLF001
    assert echo(dialog) == "以后叫皮皮了"
    ok, cancel = button_named(dialog, "就叫这个"), button_named(dialog, "取消")
    assert ok.isDefault() and not cancel.isDefault()
    assert dialog.windowModality() == Qt.WindowModality.NonModal
    assert painted(dialog) > 5000


def test_renaming_is_decided_by_the_two_buttons_or_the_door(qtbot, rig):
    dialog = open_it(qtbot, rig.rename(name="皮皮"))
    results = []
    dialog.finished.connect(results.append)
    button_named(dialog, "取消").click()
    assert dialog.result() == REJECTED and dialog.name() == "皮皮"
    dialog.show()
    dialog._page._edit.setText("毛毛")  # noqa: SLF001
    button_named(dialog, "就叫这个").click()
    assert dialog.result() == ACCEPTED and dialog.name() == "毛毛"
    dialog.show()
    QTest.keyClick(dialog._page._edit, Qt.Key.Key_Return)  # noqa: SLF001
    assert dialog.result() == ACCEPTED, "名字框里按回车就是「就叫这个」"
    dialog.show()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.result() == REJECTED
    dialog.show()
    dialog._top.click()  # 右上角的「关闭」  # noqa: SLF001
    assert dialog.result() == REJECTED
    assert results == [REJECTED, ACCEPTED, ACCEPTED, REJECTED, REJECTED]


def test_clearing_the_name_goes_back_to_what_the_variant_is_called(qtbot, rig):
    dialog = open_it(qtbot, rig.rename(name="皮皮"))
    dialog._page._edit.setText("")  # noqa: SLF001
    assert dialog.name() == "" and echo(dialog) == "那就还叫奶油猫妹妹"
    dialog.accept()
    assert dialog.result() == ACCEPTED
    rig.look = DUCK
    duck = open_it(qtbot, rig.rename())
    assert echo(duck) == "那就还叫小黄鸭妹妹"
    assert duck._intro.text() == "清空的话，它还叫小黄鸭妹妹。"  # noqa: SLF001


def test_renaming_speaks_english(qtbot, rig):
    i18n.set_language("en")
    try:
        dialog = open_it(qtbot, rig.rename(name="皮皮"))
        assert dialog.windowTitle() == "Rename it" and dialog._top.text() == "Close"  # noqa: SLF001
        assert dialog._intro.text() == "Leave it blank and it stays Cream."  # noqa: SLF001
        assert button_named(dialog, "Call it that").isDefault()
        assert button_named(dialog, "Cancel")
        assert echo(dialog) == "Call me 皮皮 from now on"
        dialog._page._edit.setText("")  # noqa: SLF001
        assert echo(dialog) == "Back to Cream, then"
    finally:
        i18n.set_language("zh")


def test_renaming_shows_the_one_on_screen_even_if_it_has_no_name(qtbot, rig):
    rig.look = PENGUIN
    dialog = open_it(qtbot, rig.rename())
    assert dialog.name() == "" and echo(dialog) == "那就还叫企鹅妹妹"
    rig.look = CAT
    assert open_it(qtbot, rig.rename()).grab().toImage() != dialog.grab().toImage(), (
        "大图是屏幕上那一只"
    )


def test_the_scroll_area_never_shows_a_frame(qtbot, rig):
    stage = open_it(qtbot, rig.adopt()).findChild(QScrollArea)
    assert stage is not None and stage.frameShape() == QFrame.Shape.NoFrame
    assert stage.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff


# ==================================================================== 字号
def test_a_bigger_text_makes_the_window_taller_and_keeps_it_usable(qtbot, rig):
    from deskling.ui import fonts

    dialog = open_it(qtbot, rig.adopt())
    before = dialog.height()
    try:
        was = fonts.set_text_size("l")
        fonts.refresh_text(dialog, was)
        qtbot.wait(120)
        assert dialog.height() > before, "字大了，窗口跟着长"
        assert dialog._next.text() == "下一步" and painted(dialog) > 5000  # noqa: SLF001
        dialog.next()
        assert dialog.page() == 1 and painted(dialog) > 5000
    finally:
        fonts.set_text_size("m")
    assert fonts.text_factor() == pytest.approx(1.0)
