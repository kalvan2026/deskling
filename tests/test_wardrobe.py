"""衣柜窗口：按位置分组摆开、点一下戴上再点摘下、节日占的位置说明一句、回调出错不挂。

衣柜的八条词条已经并进 zh.json / en.json。这儿照样抄一份并进测试用的目录（目录里
已经有了就用目录里的），断言的是「每一处用对了键」；另有一条测试核对抄的这份和语言包
一致，改了措辞那边会提醒。
"""

from __future__ import annotations

import pytest
from conftest import Clock
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QAbstractButton, QLabel, QPushButton, QScrollArea

from deskling.behavior.sim import PetSim
from deskling.characters import accessories as registry
from deskling.characters.accessories import FOLLOW_HEAD, SLOT_HEAD, Accessory
from deskling.core import i18n
from deskling.core.events import EventBus
from deskling.render import accessories as painting
from deskling.ui.wardrobe import MIN_H, WARDROBE_W, WardrobeDialog, slot_name, states

# 和 zh.json / en.json 里的那八条一致（见 test_the_words_are_in_both_catalogs）
WORDS = {
    "wardrobe_title": ("给它打扮", "Dress it up"),
    "wardrobe_intro": (
        "点一下就戴上，不戴也一样。",
        "Tap one to put it on. It's just as lovely without.",
    ),
    "wardrobe_slot_head": ("头上", "On the head"),
    "wardrobe_slot_neck": ("脖子上", "Around the neck"),
    "wardrobe_wearing": ("戴着", "On"),
    "wardrobe_festival_wearing": ("过节这几天它自己戴着", "Its holiday look, on these days"),
    "wardrobe_empty": ("现在没什么可挑的。", "Nothing to pick for now."),
    "wardrobe_failed": (
        "这会儿没换上，过会儿再点。",
        "Didn't change just now. Try again in a moment.",
    ),
}
LANTERN_DAY = ("lantern", "red_scarf")  # 元宵那天节日表要它戴的
XMAS = ("santa_hat",)


@pytest.fixture(autouse=True)
def words(monkeypatch):
    """把衣柜的词条并进测试用的目录。目录里已经有了就用目录里的（setdefault）。"""
    i18n._ensure_loaded()
    for code in (i18n.ZH, i18n.EN):
        merged = dict(i18n._catalogs.get(code, {}))
        for key, pair in WORDS.items():
            merged.setdefault(key, pair[int(code == i18n.EN)])
        monkeypatch.setitem(i18n._extra, code, merged)


@pytest.fixture
def extra_hat():
    """头顶的位置上再登记一顶帽子，画法借圣诞帽的。"""
    registry.register(
        Accessory(
            id="party_hat", slot=SLOT_HEAD, z=5, follow=FOLLOW_HEAD, zh="派对帽", en="Party hat"
        )
    )
    painting.register_painter("party_hat", painting.painter_for("santa_hat").draw)
    yield "party_hat"
    registry.unregister("party_hat")
    painting._PAINTERS.pop("party_hat", None)


class Rig:
    """照 app.py 的接法把窗口搭起来：真的 sim、拨得动的节日表，记下每一次转达。"""

    def __init__(self, qtbot) -> None:
        self.qtbot = qtbot
        self.clock = Clock()
        self.bus = EventBus()
        self.seen = []  # sim 发出来的 pet.outfit_changed
        self.bus.subscribe("pet.outfit_changed", self.seen.append)
        self.sim = PetSim("cat", "f", True, clock=self.clock, bus=self.bus)
        self.festival = ()
        self.look = (self.sim.character_id, self.sim.variant)
        self.calls = []  # 窗口转达过来的：(wear, 位置, 配饰) / (take_off, 位置)

    def wear(self, slot, accessory_id):
        self.calls.append(("wear", slot, accessory_id))
        return self.sim.wear(slot, accessory_id)

    def take_off(self, slot):
        self.calls.append(("take_off", slot))
        return self.sim.take_off(slot)

    def open(self, **instead) -> WardrobeDialog:
        """开一扇衣柜窗。``instead`` 里写哪个回调就换掉哪个（出错的那几种）。"""
        hooks = dict(
            wear=self.wear,
            take_off=self.take_off,
            outfit=lambda: self.sim.outfit,
            look=lambda: self.look,
            festival=lambda: self.festival,
        )
        hooks.update(instead)
        dialog = WardrobeDialog(**hooks)
        self.qtbot.addWidget(dialog)
        return dialog

    def show(self, dialog) -> WardrobeDialog:
        dialog.show()
        self.qtbot.waitExposed(dialog)
        self.qtbot.wait(50)
        return dialog


@pytest.fixture
def rig(qtbot, home):
    return Rig(qtbot)


def bare_dialog(qtbot, look=("cat", "f")) -> WardrobeDialog:
    """不开 sim 的一扇窗：只看它摆出来什么，不点。"""
    dialog = WardrobeDialog(wear=None, take_off=None, outfit=lambda: {}, look=lambda: look)
    qtbot.addWidget(dialog)
    return dialog


def tile_of(dialog, accessory_id):
    return next(tile for tile in dialog.tiles() if tile.item.id == accessory_id)


def notes(dialog):
    """每一格名字底下的小字。"""
    return {tile.item.id: tile._note.text() for tile in dialog.tiles()}  # noqa: SLF001


def picture(tile) -> QPixmap:
    return tile._pic.pixmap().toImage()  # noqa: SLF001


def buttons(dialog):
    return [button.text() for button in dialog.findChildren(QPushButton)]


def titles(dialog):
    return [row._title.text() for row in dialog._rows]  # noqa: SLF001


def painted(dialog) -> int:
    """窗口截图里和左上角底色不一样的像素有多少（看的是画没画出东西）。"""
    raw = bytes(dialog.grab().toImage().constBits())
    corner = raw[:4]
    return sum(1 for i in range(0, len(raw), 4) if raw[i : i + 4] != corner)


# ==================================================================== 摆出来的是什么
def test_it_lists_what_can_be_worn_by_slot(qtbot):
    """能挑的按位置分组：头上一组、脖子上一组；小灯笼是节日专属的，不进来。"""
    dialog = bare_dialog(qtbot)
    assert [row.slot for row in dialog._rows] == ["head", "neck"]  # noqa: SLF001
    assert [tile.item.id for tile in dialog.tiles()] == ["santa_hat", "red_scarf"]
    assert [dialog.slot_of(tile) for tile in dialog.tiles()] == ["head", "neck"]
    assert titles(dialog) == [WORDS["wardrobe_slot_head"][0], WORDS["wardrobe_slot_neck"][0]]
    assert dialog._title.text() == dialog.windowTitle() == WORDS["wardrobe_title"][0]  # noqa: SLF001
    assert dialog._intro.text() == WORDS["wardrobe_intro"][0]  # noqa: SLF001
    assert dialog._status.text() == "" and dialog._status.objectName() == "hint"  # noqa: SLF001
    assert buttons(dialog) == [i18n.tr("companion_card_close")], "只有关闭一个按钮"
    hat, scarf = dialog.tiles()
    assert hat.text() == "圣诞帽\n" and scarf.text() == "红围巾\n", "名字取自登记表；没戴就不写小字"
    assert not hat.isChecked() and not scarf.isChecked()
    assert hat.isCheckable() and not hat.is_locked()
    assert isinstance(hat, QAbstractButton)
    # 预览图是它戴着这一件的样子：两张都有东西，又不是同一张
    assert painted(dialog) > 1000
    assert picture(hat) != picture(scarf)
    assert picture(hat).width() > 100


def test_the_names_follow_the_language(qtbot):
    i18n.set_language("en")
    assert [tile.text() for tile in bare_dialog(qtbot).tiles()] == ["Santa hat\n", "Red scarf\n"]


def test_states_is_a_picture_of_right_now():
    """``states`` 只管算：每件配饰此刻戴没戴、它的位置是不是节日说了算。"""
    assert states({}, ()) == {
        "santa_hat": (False, False),
        "red_scarf": (False, False),
        "lantern": (False, False),
    }
    # 元宵：头上是节日的小灯笼（主人挑的帽子先收着），脖子上是节日的围巾
    assert states({"head": "santa_hat"}, LANTERN_DAY) == {
        "santa_hat": (False, True),
        "red_scarf": (True, True),
        "lantern": (True, True),
    }
    # 圣诞：帽子是节日的；脖子上主人挑的照戴
    assert states({"head": "santa_hat", "neck": "red_scarf"}, XMAS) == {
        "santa_hat": (True, True),
        "red_scarf": (True, False),
        "lantern": (False, True),
    }
    # 主人挑不了节日专属的：记着也不显示
    assert states({"neck": "lantern"}, ()) == {
        "santa_hat": (False, False),
        "red_scarf": (False, False),
        "lantern": (False, False),
    }


def test_nothing_to_pick_says_one_calm_line(qtbot, monkeypatch):
    monkeypatch.setattr(registry, "_REGISTRY", {})
    dialog = bare_dialog(qtbot)
    assert dialog.tiles() == () and dialog._rows == []  # noqa: SLF001
    empty = next(w for w in dialog._rack.widgets() if isinstance(w, QLabel))  # noqa: SLF001
    assert empty.text() == WORDS["wardrobe_empty"][0] and not empty.isHidden()
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.wait(50)
    assert painted(dialog) > 200
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0


def test_every_line_is_short_enough():
    """界面文案不超过 14 个字（标点不算）。"""
    for key, (zh, _) in WORDS.items():
        count = sum(1 for ch in zh if ch.isalnum())
        assert count <= 14, (key, zh)


def test_a_slot_without_a_word_shows_its_id(qtbot):
    """位置的名字跟着界面语言走；没写词条的位置原样显示它的 id，不空着。"""
    assert slot_name("head") == WORDS["wardrobe_slot_head"][0]
    assert slot_name("back") == "back"
    i18n.set_language("en")
    assert slot_name("neck") == WORDS["wardrobe_slot_neck"][1]


# ==================================================================== 点一下
def test_a_click_puts_it_on_and_another_takes_it_off(rig):
    """点一下戴上、再点一下摘下：转达给 sim，格子照 sim 说的摆回去。"""
    dialog = rig.open()
    hat, scarf = dialog.tiles()
    hat.click()
    assert rig.calls == [("wear", "head", "santa_hat")]
    assert rig.sim.outfit == {"head": "santa_hat"}
    assert [(e.data["slot"], e.data["accessory"]) for e in rig.seen] == [("head", "santa_hat")]
    assert hat.isChecked() and notes(dialog)["santa_hat"] == WORDS["wardrobe_wearing"][0]
    assert not scarf.isChecked() and notes(dialog)["red_scarf"] == ""
    scarf.click()
    assert rig.sim.outfit == {"head": "santa_hat", "neck": "red_scarf"}
    assert scarf.isChecked() and hat.isChecked()
    hat.click()
    assert rig.calls[-1] == ("take_off", "head")
    assert rig.sim.outfit == {"neck": "red_scarf"}
    assert not hat.isChecked() and notes(dialog)["santa_hat"] == ""
    assert rig.seen[-1].data == {"slot": "head", "accessory": None}
    assert dialog._status.text() == ""  # noqa: SLF001


def test_a_toggle_without_a_window_counts_as_a_click(rig):
    """窗口没显示的时候 ``toggle()`` 也算人点的（程序里也能用它换配饰）。"""
    dialog = rig.open()
    dialog.tiles()[0].toggle()
    assert rig.sim.outfit == {"head": "santa_hat"}


def test_two_in_one_slot_and_the_picture_follows_who_it_is(rig, extra_hat):
    """同一个位置再点一件是换下来，不是两件都戴；换了角色，预览图跟着换。"""
    dialog = rig.open()
    assert [tile.item.id for tile in dialog.tiles()] == ["santa_hat", "party_hat", "red_scarf"]
    before = [picture(tile) for tile in dialog.tiles()]
    tile_of(dialog, "santa_hat").click()
    tile_of(dialog, "party_hat").click()
    assert rig.sim.outfit == {"head": "party_hat"}
    assert [tile.isChecked() for tile in dialog.tiles()] == [False, True, False]
    rig.look = ("duck", "m")
    dialog.refresh()
    assert [tile.item.id for tile in dialog.tiles()] == ["santa_hat", "party_hat", "red_scarf"]
    after = [picture(tile) for tile in dialog.tiles()]
    assert all(a != b for a, b in zip(before, after)), "换成鸭子：三张预览图都换了"
    assert [tile.isChecked() for tile in dialog.tiles()] == [False, True, False], "挑过的还是挑过的"
    # 别处改了打扮（存档读回来了、别的窗口里改了）：调一下 refresh 就对上
    rig.sim.take_off("head")
    rig.sim.wear("neck", "red_scarf")
    dialog.refresh()
    assert [tile.isChecked() for tile in dialog.tiles()] == [False, False, True]


def test_clicking_the_picture_or_the_name_counts_as_clicking_the_tile(rig):
    dialog = rig.show(rig.open())
    tile = dialog.tiles()[0]
    rig.qtbot.mouseClick(tile._pic, Qt.MouseButton.LeftButton)  # noqa: SLF001
    assert rig.sim.outfit == {"head": "santa_hat"}
    rig.qtbot.mouseClick(tile._name, Qt.MouseButton.LeftButton)  # noqa: SLF001
    assert rig.sim.outfit == {}, "再点一下（点在名字上）摘下"


def test_a_festival_owns_its_slot(rig):
    """过节这几天，节日占的位置点了不动、旁边说明一句；另一个位置照常能点。"""
    dialog = rig.open()
    hat, scarf = dialog.tiles()
    rig.festival = LANTERN_DAY
    dialog.refresh()
    assert hat.is_locked() and scarf.is_locked()
    assert hat.isEnabled() and scarf.isEnabled(), "点不动是摆回来，不是禁用、置灰"
    assert notes(dialog) == {
        "santa_hat": WORDS["wardrobe_festival_wearing"][0],
        "red_scarf": WORDS["wardrobe_festival_wearing"][0],
    }, "脖子上戴的是节日的围巾；头上这会儿是小灯笼，圣诞帽那格也说明一句"
    assert scarf.isChecked() and not hat.isChecked(), "照实情勾：围巾戴着，帽子没戴"
    for tile in (hat, scarf):
        tile.click()
    assert rig.calls == [] and rig.sim.outfit == {}, "没转达出去"
    assert [tile.isChecked() for tile in dialog.tiles()] == [False, True], "点了照实摆回去"

    rig.festival = XMAS
    dialog.refresh()
    assert hat.isChecked() and hat.is_locked() and not scarf.is_locked()
    assert notes(dialog)["santa_hat"] == WORDS["wardrobe_festival_wearing"][0]
    scarf.click()
    assert rig.sim.outfit == {"neck": "red_scarf"} and scarf.isChecked()
    assert notes(dialog)["red_scarf"] == WORDS["wardrobe_wearing"][0]


def test_what_the_owner_picked_comes_back_after_the_holiday(rig):
    dialog = rig.open()
    tile_of(dialog, "santa_hat").click()
    rig.festival = LANTERN_DAY
    dialog.refresh()
    hat = tile_of(dialog, "santa_hat")
    assert rig.sim.outfit == {"head": "santa_hat"}, "主人挑的先收着，不动它"
    assert not hat.isChecked() and hat.is_locked(), "这几天画面上是小灯笼，不是这顶帽子"
    rig.festival = ()
    dialog.refresh()
    assert hat.isChecked() and not hat.is_locked()
    assert notes(dialog)["santa_hat"] == WORDS["wardrobe_wearing"][0]


# ==================================================================== 出错不挂
def _boom(*args):
    raise RuntimeError("回调坏了")


def _status(dialog, failed):
    assert dialog._status.text() == (WORDS["wardrobe_failed"][0] if failed else "")  # noqa: SLF001
    assert dialog._status.objectName() == ("error" if failed else "hint")  # noqa: SLF001


def test_a_broken_wear_is_reported_and_the_window_carries_on(rig, caplog):
    dialog = rig.open(wear=_boom)
    dialog.tiles()[0].click()
    _status(dialog, True)
    assert rig.sim.outfit == {} and not dialog.tiles()[0].isChecked(), "格子照实摆回去"
    assert "换配饰 santa_hat 出错" in caplog.text
    # 接回去再来一下：成了就把那句收走
    dialog._wear = rig.wear  # noqa: SLF001
    dialog.tiles()[0].click()
    assert rig.sim.outfit == {"head": "santa_hat"}
    _status(dialog, False)


def test_a_wear_that_says_no_is_reported_too(rig, caplog):
    dialog = rig.open(wear=lambda slot, accessory_id: False)
    dialog.tiles()[0].click()
    _status(dialog, True)
    assert "换配饰 santa_hat 没成" in caplog.text
    assert not dialog.tiles()[0].isChecked()


def test_a_broken_take_off_is_reported(rig, caplog):
    dialog = rig.open(take_off=_boom)
    tile = dialog.tiles()[0]
    tile.click()
    assert rig.sim.outfit == {"head": "santa_hat"}
    _status(dialog, False)
    tile.click()
    _status(dialog, True)
    assert "换配饰 santa_hat 出错" in caplog.text
    assert tile.isChecked(), "没摘掉，照实还戴着"
    assert rig.sim.outfit == {"head": "santa_hat"}


def test_broken_readers_do_not_stop_it_from_opening(rig, caplog):
    """读打扮、读角色、读节日的回调出错：窗口照常开出来、照常能点，底下说一句。"""
    dialog = rig.open(outfit=_boom, look=_boom, festival=_boom)
    assert [tile.item.id for tile in dialog.tiles()] == ["santa_hat", "red_scarf"]
    _status(dialog, True)
    for what in ("看它现在是谁", "读它挑的配饰", "看节日要它戴什么"):
        assert f"{what} 出错" in caplog.text
    assert all(not tile.is_locked() for tile in dialog.tiles())
    dialog.tiles()[0].click()
    assert rig.sim.outfit == {"head": "santa_hat"}, "转达照旧走通"
    _status(dialog, True), "读打扮的回调还坏着：每次重读都说一句"


def test_refresh_survives_a_broken_reader(rig):
    dialog = rig.open()
    dialog._outfit = _boom  # noqa: SLF001
    rig.sim.wear("head", "santa_hat")
    dialog.refresh()
    _status(dialog, True)
    assert not dialog.tiles()[0].isChecked(), "读不出来就当没挑"
    dialog._outfit = lambda: rig.sim.outfit  # noqa: SLF001
    dialog.refresh()
    _status(dialog, True), "读不出来的那句留到下一次换配饰成功"
    assert dialog.tiles()[0].isChecked()
    dialog.tiles()[0].click()
    assert rig.sim.outfit == {}
    _status(dialog, False)


def test_a_look_that_is_not_a_pair_keeps_the_last_one(rig, caplog):
    dialog = rig.open()
    for junk in (None, ("cat",), 42, {"a": 1}):
        rig.look = junk
        dialog.refresh()
        assert dialog._look_now == ("cat", "f"), junk  # noqa: SLF001
    assert "角色回调给的不是 (角色, 形态)" in caplog.text
    rig.look = ("no-such-character", None)
    dialog.refresh()
    assert dialog._look_now == ("no-such-character", "")  # noqa: SLF001
    assert len(dialog.tiles()) == 2, "角色不认识：预览图退回默认角色，窗口照常"


# ==================================================================== 大小
def test_the_window_fits_its_content_and_scrolls_on_a_small_screen(rig):
    dialog = rig.show(rig.open())
    rack = dialog._rack  # noqa: SLF001
    bar = rack.verticalScrollBar()
    assert dialog.width() == WARDROBE_W
    assert bar.maximum() == 0, "平时不出滚动条"
    assert abs(dialog.height() - dialog._wanted_height()) <= 2  # noqa: SLF001
    assert dialog.height() < 600
    small = QRect(0, 0, 1000, 300)
    dialog.fit_screen(small)
    rig.qtbot.wait(50)
    assert dialog.height() <= small.height() and bar.maximum() > 0, "装不下的在里头滚动"
    assert small.contains(dialog.frameGeometry())
    dialog.fit_screen(QRect(0, 0, 1000, 900))
    rig.qtbot.wait(50)
    assert bar.maximum() == 0, "屏幕够大：滚动条收回去"
    assert abs(dialog.height() - dialog._wanted_height()) <= 2  # noqa: SLF001
    dialog.fit_screen(QRect(0, 0, 100, 100))
    assert dialog.width() >= 280 and dialog.height() >= MIN_H, "屏幕再小也得摆得下一格"


def test_the_window_grows_and_shrinks_with_its_content(rig):
    """开着的时候能挑的东西多了、少了：窗口跟着长高、缩回去。"""
    dialog = rig.show(rig.open())
    was = dialog.height()
    for name in ("cone_hat", "party_hat"):
        registry.register(
            Accessory(id=name, slot=SLOT_HEAD, z=6, follow=FOLLOW_HEAD, zh=name, en=name)
        )
        painting.register_painter(name, painting.painter_for("santa_hat").draw)
    try:
        dialog.refresh()
        rig.qtbot.wait(50)
        assert [tile.item.id for tile in dialog.tiles()] == [
            "santa_hat",
            "cone_hat",
            "party_hat",
            "red_scarf",
        ]
        assert dialog.height() > was, "头上三件、摆到第二行：窗口长高"
    finally:
        for name in ("cone_hat", "party_hat"):
            registry.unregister(name)
            painting._PAINTERS.pop(name, None)
    dialog.refresh()
    rig.qtbot.wait(50)
    assert [tile.item.id for tile in dialog.tiles()] == ["santa_hat", "red_scarf"]
    assert abs(dialog.height() - was) <= 2, "东西少了，窗口缩回去"


def test_a_window_reopened_after_a_change_fits_again(rig):
    """关着的时候换了打扮：格子底下多了说明，再打开窗口刚好装下，不出滚动条。"""
    dialog = rig.show(rig.open())
    was = dialog.height()
    dialog.close()
    rig.festival = LANTERN_DAY
    dialog.refresh()
    assert dialog.height() == was, "关着的时候不自己动尺寸"
    rig.show(dialog)
    assert dialog.height() > was, "节日那句折成两行，格子高了"
    assert abs(dialog.height() - dialog._wanted_height()) <= 2  # noqa: SLF001
    assert tile_of(dialog, "santa_hat").is_locked()
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0


def test_two_things_in_a_slot_sit_side_by_side(rig, extra_hat):
    """默认宽度下一个位置摆得下两件，不必换行，也不出滚动区的右边。"""
    dialog = rig.show(rig.open())
    head = dialog._rows[0].tiles()  # noqa: SLF001
    viewport = dialog._rack.viewport()  # noqa: SLF001
    assert len(head) == 2 and head[0].y() == head[1].y() and head[1].x() > head[0].x()
    right = head[1].mapTo(viewport, QPoint(0, 0)).x() + head[1].width()
    assert right <= viewport.width() + 1
    assert dialog._rack.verticalScrollBar().maximum() == 0  # noqa: SLF001


# ==================================================================== 语言
def test_english_and_back(rig):
    i18n.set_language("en")
    dialog = rig.open()
    assert dialog.windowTitle() == WORDS["wardrobe_title"][1]
    assert dialog._intro.text() == WORDS["wardrobe_intro"][1]  # noqa: SLF001
    assert titles(dialog) == [WORDS["wardrobe_slot_head"][1], WORDS["wardrobe_slot_neck"][1]]
    assert [tile.text() for tile in dialog.tiles()] == ["Santa hat\n", "Red scarf\n"]
    assert buttons(dialog) == [i18n.tr("companion_card_close")]
    dialog.tiles()[0].click()
    assert notes(dialog)["santa_hat"] == WORDS["wardrobe_wearing"][1]
    rig.festival = LANTERN_DAY
    dialog.refresh()
    assert set(notes(dialog).values()) == {WORDS["wardrobe_festival_wearing"][1]}
    i18n.set_language("zh")
    dialog.retranslate()
    assert dialog.windowTitle() == WORDS["wardrobe_title"][0]
    assert dialog._intro.text() == WORDS["wardrobe_intro"][0]  # noqa: SLF001
    assert titles(dialog) == [WORDS["wardrobe_slot_head"][0], WORDS["wardrobe_slot_neck"][0]]
    assert notes(dialog)["santa_hat"] == WORDS["wardrobe_festival_wearing"][0]
    assert buttons(dialog) == [i18n.tr("companion_card_close")]


def test_the_words_are_in_both_catalogs():
    """这八条并进语言包了：中英文都有，和这儿抄的一份一致。"""
    i18n._ensure_loaded()
    for key, pair in WORDS.items():
        assert i18n._catalogs[i18n.ZH].get(key) == pair[0], key
        assert i18n._catalogs[i18n.EN].get(key) == pair[1], key


def test_without_the_words_it_still_opens(qtbot, monkeypatch):
    """语言包缺了这几条（比如别人带进来的旧方案）：拿不到就显示键名，窗口照样开、照样能点。"""
    i18n._ensure_loaded()
    for code in (i18n.ZH, i18n.EN):
        kept = {k: v for k, v in i18n._catalogs.get(code, {}).items() if "wardrobe_" not in k}
        monkeypatch.setitem(i18n._catalogs, code, kept)
        monkeypatch.setitem(i18n._extra, code, dict(kept))
    worn = []
    dialog = WardrobeDialog(
        wear=lambda slot, accessory_id: worn.append((slot, accessory_id)) or True,
        take_off=lambda slot: True,
        outfit=lambda: {},
        look=lambda: ("cat", "f"),
    )
    qtbot.addWidget(dialog)
    assert dialog._title.text() == i18n.tr("wardrobe_title") == "wardrobe_title"  # noqa: SLF001
    assert titles(dialog) == ["head", "neck"], "没写词条的位置原样显示它的 id"
    dialog.tiles()[0].click()
    assert worn == [("head", "santa_hat")]
