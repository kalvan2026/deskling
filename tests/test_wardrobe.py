"""衣柜窗口：按位置分页摆开、点一下戴上再点摘下、还没到手的只说怎么来、节日占的位置说明一句、
回调出错不挂。

衣柜的词条已经并进 zh.json / en.json。这儿照样抄一份并进测试用的目录（目录里已经有了就用
目录里的），断言的是「每一处用对了键」；另有一条测试核对抄的这份和语言包一致，改了措辞
那边会提醒。
"""

from __future__ import annotations

import sys

import pytest
from conftest import Clock
from PySide6.QtCore import QAbstractAnimation, QPoint, QRect, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QScrollArea,
)

from deskling.behavior.sim import PetSim
from deskling.characters import accessories as registry
from deskling.characters.accessories import FOLLOW_HEAD, SLOT_HEAD, Accessory
from deskling.core import i18n
from deskling.core.events import EventBus
from deskling.render import accessories as painting
from deskling.ui import wardrobe
from deskling.ui.wardrobe import (
    EDGE_PENDING,
    FIELD_EDGE,
    MIN_H,
    PAGE_FADE_FROM,
    PAPER,
    TAB_MS,
    TAB_PILL_H,
    TAB_PILL_INSET,
    WARDROBE_W,
    WardrobeDialog,
    hint,
    slot_name,
    states,
)

# 和 zh.json / en.json 里的那几条一致（见 test_the_words_are_in_both_catalogs）
WORDS = {
    "wardrobe_title": ("给它打扮", "Dress it up"),
    "wardrobe_intro": (
        "点一下就戴上，不戴也一样。",
        "Tap one to put it on. It's just as lovely without.",
    ),
    "wardrobe_slot_head": ("头上", "On the head"),
    "wardrobe_slot_face": ("脸上", "On the face"),
    "wardrobe_slot_neck": ("脖子上", "Around the neck"),
    "wardrobe_slot_back": ("背上", "On the back"),
    "wardrobe_wearing": ("戴着", "On"),
    "wardrobe_festival_wearing": ("过节这几天它自己戴着", "Its holiday look, on these days"),
    "wardrobe_empty": ("现在没什么可挑的。", "Nothing to pick for now."),
    "wardrobe_failed": (
        "这会儿没换上，过会儿再点。",
        "Didn't change just now. Try again in a moment.",
    ),
    "wardrobe_hint_level": ("处到「{level}」就有了", "Yours at “{level}”"),
    "wardrobe_hint_pat": ("摸摸它就有了", "Yours after a pat"),
    "wardrobe_hint_chat": ("跟它聊过一次就有了", "Yours after your first chat"),
    "wardrobe_hint_morph": ("换一次角色就有了", "Yours after a character switch"),
    "wardrobe_hint_midnight": ("一起跨过午夜就有了", "Yours after a midnight together"),
    "wardrobe_hint_holiday": ("陪它过个节就有了", "Yours after a holiday together"),
    "wardrobe_hint_festival": ("过了{festival}就有了", "Yours after {festival}"),
    "wardrobe_hint_any": ("和它多待一阵就有了", "Yours as you keep it company"),
}

# 内置的十二件在衣柜里的先后（按位置；小灯笼是节日专属的，不进来）
BUILTIN = {
    "head": ("santa_hat", "star_clip", "flower", "crown", "beret", "straw_hat"),
    "face": ("glasses", "sunglasses"),
    "neck": ("red_scarf", "bow_tie", "hundred_badge"),
    "back": ("backpack", "cape"),
}
SLOTS = list(BUILTIN)
ALWAYS = ("santa_hat", "red_scarf")  # 刚领养就有的两件；别的要慢慢处出来
# 刚领养的时候每一格底下的小字（还没到手的写一句怎么来；中文）
FRESH = {
    "santa_hat": "",
    "star_clip": "一起跨过午夜就有了",
    "flower": "陪它过个节就有了",
    "crown": "陪它过个节就有了",
    "beret": "处到「亲近」就有了",
    "straw_hat": "处到「默契」就有了",
    "glasses": "跟它聊过一次就有了",
    "sunglasses": "陪它过个节就有了",
    "red_scarf": "",
    "bow_tie": "换一次角色就有了",
    "hundred_badge": "一起数满一百天就有了",
    "backpack": "处到「熟络」就有了",
    "cape": "处到「家人」就有了",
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
        self.have = None  # 不为 None 就不问 sim，拿它当「到了手的」
        self.calls = []  # 窗口转达过来的：(wear, 位置, 配饰) / (take_off, 位置)

    def wear(self, slot, accessory_id):
        self.calls.append(("wear", slot, accessory_id))
        return self.sim.wear(slot, accessory_id)

    def take_off(self, slot):
        self.calls.append(("take_off", slot))
        return self.sim.take_off(slot)

    def owned(self):
        return self.sim.owned_accessories() if self.have is None else tuple(self.have)

    def open(self, **instead) -> WardrobeDialog:
        """开一扇衣柜窗。``instead`` 里写哪个回调就换掉哪个（出错的那几种）。"""
        hooks = dict(
            wear=self.wear,
            take_off=self.take_off,
            outfit=lambda: self.sim.outfit,
            look=lambda: self.look,
            festival=lambda: self.festival,
            owned=self.owned,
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


def bare_dialog(qtbot, look=("cat", "f"), owned=None, festival_name=None) -> WardrobeDialog:
    """不开 sim 的一扇窗：只看它摆出来什么，不点。``owned`` 给了就当只有这几件到了手。"""
    dialog = WardrobeDialog(
        wear=None,
        take_off=None,
        outfit=lambda: {},
        look=lambda: look,
        owned=(lambda: owned) if owned is not None else None,
        festival_name=festival_name,
    )
    qtbot.addWidget(dialog)
    return dialog


def tile_of(dialog, accessory_id):
    return next(tile for tile in dialog.tiles() if tile.item.id == accessory_id)


def notes(dialog):
    """每一格名字底下的小字（翻到别的页签上的也算）。"""
    return {tile.item.id: tile._note.text() for tile in dialog.tiles()}  # noqa: SLF001


def picture(tile) -> QPixmap:
    return tile._pic.pixmap().toImage()  # noqa: SLF001


def buttons(dialog):
    return [button.text() for button in dialog.findChildren(QPushButton)]


def tabs(dialog):
    """页签上写的字。"""
    return list(dialog._tabs.tab_texts())  # noqa: SLF001


def shown(dialog):
    """这一页上摆出来的格子（藏在别的页签上的不算）。"""
    return [
        tile.item.id
        for row in dialog._rows
        if not row.isHidden()
        for tile in row.tiles()  # noqa: SLF001
    ]


def to_page(rig, dialog, slot, settle=True):
    """像人一样翻到某个位置的页签上。``settle`` 是等换页那点淡入走完。"""
    dialog._tabs._bar.setCurrentIndex(SLOTS.index(slot))  # noqa: SLF001
    rig.qtbot.wait(200 if settle else 0)


def under(dialog, slot) -> QRect:
    """页签底下那道短线该在的地方（页签两头各短一截）。"""
    rect = dialog._tabs._bar.tabRect(SLOTS.index(slot))  # noqa: SLF001
    return QRect(
        rect.x() + TAB_PILL_INSET,
        rect.bottom() - TAB_PILL_H + 1,
        rect.width() - TAB_PILL_INSET * 2,
        TAB_PILL_H,
    )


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


# ==================================================================== 摆出来的是什么
def test_it_lists_what_can_be_worn_by_slot(qtbot):
    """能挑的按位置分四组，顶上一条页签一次摆一组；小灯笼是节日专属的，不进来。"""
    dialog = bare_dialog(qtbot)
    assert [row.slot for row in dialog._rows] == SLOTS  # noqa: SLF001
    assert [tile.item.id for tile in dialog.tiles()] == [
        name for group in BUILTIN.values() for name in group
    ]
    assert [dialog.slot_of(tile) for tile in dialog.tiles()] == [
        slot for slot, group in BUILTIN.items() for _ in group
    ]
    assert tabs(dialog) == [WORDS[f"wardrobe_slot_{slot}"][0] for slot in SLOTS]
    assert shown(dialog) == list(BUILTIN["head"]), "一次只摆一个位置，头一回是头上"
    assert all(row._title.isHidden() for row in dialog._rows), "位置名写在页签上了"  # noqa: SLF001
    assert dialog._title.text() == dialog.windowTitle() == WORDS["wardrobe_title"][0]  # noqa: SLF001
    assert dialog._intro.text() == WORDS["wardrobe_intro"][0]  # noqa: SLF001
    assert dialog._status.text() == "" and dialog._status.objectName() == "hint"  # noqa: SLF001
    assert buttons(dialog) == [i18n.tr("companion_card_close")], "只有关闭一个按钮"
    hat, beret = tile_of(dialog, "santa_hat"), tile_of(dialog, "beret")
    assert hat.text() == "圣诞帽\n" and beret.text() == "贝雷帽\n", "名字取自登记表"
    assert not hat.isChecked() and not hat.is_locked() and not hat.is_pending()
    assert hat.isCheckable() and isinstance(hat, QAbstractButton)
    # 预览图是它戴着这一件的样子：两张都有东西，又不是同一张
    assert painted(dialog) > 1000
    assert picture(hat) != picture(beret)
    assert picture(hat).width() > 100


def test_the_names_follow_the_language(qtbot):
    i18n.set_language("en")
    dialog = bare_dialog(qtbot)
    assert [tile.text() for tile in dialog.tiles()][:2] == ["Santa hat\n", "Star clip\n"]
    assert tabs(dialog) == [WORDS[f"wardrobe_slot_{slot}"][1] for slot in SLOTS]


def test_states_is_a_picture_of_right_now():
    """``states`` 只管算：每件配饰此刻戴没戴、它的位置是不是节日说了算、到没到手。"""
    every = {item.id: (False, False, True) for item in registry.all()}
    assert states({}, ()) == every, "没给「到了手的」就当都能挑"
    fresh = dict(every, **{name: (False, False, False) for name in FRESH if name not in ALWAYS})
    assert states({}, (), ALWAYS) == fresh
    # 元宵：头上是节日的小灯笼（主人挑的帽子先收着），脖子上是节日的围巾
    lantern = {
        name: (name in ("lantern", "red_scarf"), slot in ("head", "neck"), True)
        for slot, group in BUILTIN.items()
        for name in group
    }
    lantern["lantern"] = (True, True, True)
    # 天气给的两件（伞、扇）和灯笼一样是节日专属的待遇：这天不该在场，也谈不上到不到手
    lantern["umbrella"] = lantern["fan"] = (False, False, True)
    assert states({"head": "santa_hat"}, LANTERN_DAY) == lantern
    # 圣诞：头上那一格都归节日（帽子戴着，同位置的先收着）；脖子上主人挑的照戴
    xmas = {
        item.id: (item.id in ("santa_hat", "red_scarf"), item.slot == "head", True)
        for item in registry.all()
    }
    assert states({"head": "santa_hat", "neck": "red_scarf"}, XMAS) == xmas
    # 主人挑不了节日专属的：记着也不显示
    assert states({"neck": "lantern"}, ()) == every


def test_nothing_to_pick_says_one_calm_line(qtbot, monkeypatch):
    monkeypatch.setattr(registry, "_REGISTRY", {})
    dialog = bare_dialog(qtbot)
    assert dialog.tiles() == () and dialog._rows == []  # noqa: SLF001
    assert dialog._tabs.isHidden(), "没有可挑的，页签也不摆"  # noqa: SLF001
    empty = next(w for w in dialog._rack.widgets() if isinstance(w, QLabel))  # noqa: SLF001
    assert empty.text() == WORDS["wardrobe_empty"][0] and not empty.isHidden()
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.wait(50)
    assert painted(dialog) > 200
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0


def test_every_line_is_short_enough():
    """界面文案不超过 14 个字（标点不算）；带占位的按最长的那个名字算。"""
    for key, (zh, _) in WORDS.items():
        count = sum(1 for ch in zh.format(level="默契", festival="元宵节") if ch.isalnum())
        assert count <= 14, (key, zh)


def test_a_slot_without_a_word_shows_its_id():
    """位置的名字跟着界面语言走；没写词条的位置原样显示它的 id，不空着。"""
    assert slot_name("head") == WORDS["wardrobe_slot_head"][0]
    assert slot_name("face") == WORDS["wardrobe_slot_face"][0]
    assert slot_name("wing") == "wing"
    i18n.set_language("en")
    assert slot_name("neck") == WORDS["wardrobe_slot_neck"][1]


# ==================================================================== 还没到手的
def test_what_is_not_unlocked_yet_stays_bright_and_says_how(qtbot):
    """还没到手的格子：图和名字照常亮着，只把描边换成虚线；小字写一句怎么来。
    不加上锁的图标，不置灰，不摆进度。"""
    everything = bare_dialog(qtbot)
    dialog = bare_dialog(qtbot, owned=ALWAYS)
    assert notes(dialog) == FRESH
    assert notes(everything) == dict.fromkeys(FRESH, ""), "都到手了就不写怎么来"
    hat = tile_of(dialog, "santa_hat")
    clip = tile_of(dialog, "star_clip")
    assert not hat.is_pending() and clip.is_pending()
    assert clip.isEnabled(), "不是禁用，也没有置灰"
    assert clip.text() == "星星发夹\n" + FRESH["star_clip"]
    assert clip.edge()[:2] == (EDGE_PENDING, 1.0) and clip.edge()[2:] == (
        PAPER,
        Qt.PenStyle.DashLine,
    )
    assert tile_of(everything, "star_clip").edge() == (
        FIELD_EDGE,
        1.0,
        PAPER,
        Qt.PenStyle.SolidLine,
    ), "到了手就是平平常常的一格"
    assert picture(clip) == picture(tile_of(everything, "star_clip")), "预览图不置灰"
    assert clip.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert hat.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert painted(dialog) > 1000


def test_clicking_what_is_not_unlocked_only_says_how_again(rig):
    """点还没到手的那一格：不转达、格子不勾，底下用提示色把「怎么来」再说一遍。"""
    dialog = rig.open()
    beret = tile_of(dialog, "beret")
    beret.click()
    assert rig.calls == [] and rig.sim.outfit == {}, "没转达出去"
    assert not beret.isChecked() and beret.is_pending()
    assert dialog._status.text() == FRESH["beret"]  # noqa: SLF001
    assert dialog._status.objectName() == "hint", "这是提示，不是出错"
    # 处到亲近那一级：这一格就能点了，底下那句在戴上的时候收走
    rig.sim.bond.award("accompany", rig.clock.now, units=7500)
    dialog.refresh()
    assert not beret.is_pending() and notes(dialog)["beret"] == ""
    beret.click()
    assert rig.sim.outfit == {"head": "beret"} and beret.isChecked()
    assert dialog._status.text() == "", "戴上了，底下那句收走"  # noqa: SLF001


def test_the_sim_has_the_last_word(rig):
    """窗口只管摆：哪怕它以为到了手，sim 说还没有，点了也不戴，底下照实说没换上。"""
    rig.have = (*ALWAYS, "beret")
    dialog = rig.open()
    assert not tile_of(dialog, "beret").is_pending()
    tile_of(dialog, "beret").click()
    assert rig.calls == [("wear", "head", "beret")], "照常转达，由 sim 说了算"
    assert rig.sim.outfit == {} and not tile_of(dialog, "beret").isChecked()
    _status(dialog, True)


def test_what_an_old_save_left_on_can_still_come_off(rig, home):
    """老存档里带着一件此刻还没到手的（相处记录被清过）：它照旧戴在身上，衣柜里那格
    点一下摘得掉——摘永远摘得了；摘了再点，只是再说一遍怎么来。"""
    sim = PetSim("cat", "f", True, clock=Clock(), outfit={"head": "beret"}, bus=EventBus())
    rig.sim = sim
    dialog = rig.open()
    beret = tile_of(dialog, "beret")
    assert beret.isChecked() and beret.is_pending()
    beret.click()
    assert rig.calls == [("take_off", "head")] and sim.outfit == {}
    beret.click()
    assert rig.calls == [("take_off", "head")], "没到手：想戴上这一下不算"
    assert dialog._status.text() == "处到「亲近」就有了"  # noqa: SLF001


def test_it_becomes_wearable_as_you_get_to_know_each_other(rig):
    """真的 sim：处到熟络那一级，背包那格就从虚线变成能点的了。"""
    dialog = rig.open()
    pack = tile_of(dialog, "backpack")
    assert pack.is_pending()
    rig.sim.bond.award("accompany", rig.clock.now, units=2100)
    dialog.refresh()
    assert not pack.is_pending() and notes(dialog)["backpack"] == ""
    assert pack.edge()[3] == Qt.PenStyle.SolidLine
    pack.click()
    assert rig.sim.outfit == {"back": "backpack"}


def test_the_festival_one_names_the_holiday_when_someone_can_say_it(qtbot):
    """「过了哪个节就有了」：有人能说出节日的名字就说（跟着语言走），说不出就说「过个节」。"""

    def say(festival_id, lang):
        return {"valentine": ("情人节", "Valentine's Day")}.get(festival_id, ("", ""))[
            int(lang == i18n.EN)
        ]

    dialog = bare_dialog(qtbot, owned=ALWAYS, festival_name=say)
    assert notes(dialog)["flower"] == "过了情人节就有了"
    assert notes(dialog)["crown"] == "陪它过个节就有了", "节日表里没这个节：不说一个认不出的名字"
    i18n.set_language("en")
    dialog.retranslate()
    assert notes(dialog)["flower"] == "Yours after Valentine's Day"


def test_hint_only_says_how_never_hurry():
    """``hint`` 是个小纯函数：按条件说一句怎么来，一直都有的是空串。"""
    item = registry.find
    assert hint(item("santa_hat")) == "" and hint(item("red_scarf")) == ""
    assert hint(item("beret")) == "处到「亲近」就有了"
    assert hint(item("glasses")) == "跟它聊过一次就有了"
    assert hint(item("bow_tie")) == "换一次角色就有了"
    assert hint(item("star_clip")) == "一起跨过午夜就有了"
    assert hint(item("sunglasses")) == "陪它过个节就有了"
    assert hint(item("flower")) == "陪它过个节就有了", "没人能说出节日的名字"
    i18n.set_language("en")
    assert hint(item("beret")) == "Yours at “Close”"
    assert hint(item("flower")) == "Yours after a holiday together"
    assert hint(item("flower"), lambda festival_id, lang: "Valentine's Day") == (
        "Yours after Valentine's Day"
    )
    assert hint(item("flower"), lambda festival_id, lang: festival_id) == (
        "Yours after a holiday together"
    ), "回调把 id 原样还回来：当叫不出名字"
    assert hint(item("flower"), lambda festival_id, lang: "") == "Yours after a holiday together"


def test_a_festival_name_reader_that_breaks_only_costs_the_name(qtbot, caplog):
    def boom(festival_id, lang):
        raise RuntimeError("节日表坏了")

    dialog = bare_dialog(qtbot, owned=ALWAYS, festival_name=boom)
    assert notes(dialog)["flower"] == "陪它过个节就有了"
    assert "问节日的名字出错" in caplog.text


# ==================================================================== 页签
def test_the_tabs_show_one_slot_at_a_time(rig):
    dialog = rig.show(rig.open())
    assert shown(dialog) == list(BUILTIN["head"]) and dialog._slot_now == "head"  # noqa: SLF001
    tall = dialog.height()
    to_page(rig, dialog, "back")
    assert shown(dialog) == list(BUILTIN["back"])
    assert dialog._slot_now == "back"  # noqa: SLF001
    assert dialog.height() < tall, "背上两件、头上六件：这一页矮"
    assert dialog._rack.graphicsEffect() is None and dialog._fade is None, "淡入走完就收掉"  # noqa: SLF001
    # 格子还在：翻回去还是那几件，挑过的还勾着
    tile_of(dialog, "santa_hat").click()
    to_page(rig, dialog, "head")
    assert shown(dialog) == list(BUILTIN["head"])
    assert tile_of(dialog, "santa_hat").isChecked()


def test_the_short_line_sits_under_the_selected_tab(rig, monkeypatch):
    monkeypatch.setattr(wardrobe.platform, "reduce_motion_enabled", lambda: True)
    dialog = rig.show(rig.open())
    pill = dialog._tabs._pill  # noqa: SLF001
    assert pill.isVisible() and pill.geometry() == under(dialog, "head")
    to_page(rig, dialog, "neck", settle=False)
    assert pill.geometry() == under(dialog, "neck"), "减弱动态效果：直接落位"


def test_the_line_slides_from_where_it_is(rig, monkeypatch):
    monkeypatch.setattr(wardrobe.platform, "reduce_motion_enabled", lambda: False)
    dialog = rig.show(rig.open())
    tabs_now, pill = dialog._tabs, dialog._tabs._pill  # noqa: SLF001
    start = pill.geometry()
    tabs_now._bar.setCurrentIndex(1)  # noqa: SLF001
    rig.qtbot.wait(TAB_MS // 3)
    mid = pill.geometry()
    assert start.x() < mid.x() < under(dialog, "face").x(), "半道上：不在起点，也没到终点"
    tabs_now._bar.setCurrentIndex(2)  # noqa: SLF001
    rig.qtbot.wait(TAB_MS + 80)
    assert pill.geometry() == under(dialog, "neck"), "中途再点一下：接着滑到新选的那枚"
    assert tabs_now._anim.state() != QAbstractAnimation.State.Running  # noqa: SLF001


def test_a_new_page_fades_in(rig):
    dialog = rig.show(rig.open())
    to_page(rig, dialog, "face", settle=False)
    effect = dialog._rack.graphicsEffect()  # noqa: SLF001
    assert isinstance(effect, QGraphicsOpacityEffect) and effect.opacity() == PAGE_FADE_FROM
    rig.qtbot.wait(260)
    assert dialog._rack.graphicsEffect() is None  # noqa: SLF001


def test_switching_while_the_last_fade_is_still_running_is_quiet(rig):
    dialog = rig.show(rig.open())
    to_page(rig, dialog, "face", settle=False)
    to_page(rig, dialog, "neck", settle=False)
    rig.qtbot.wait(260)
    assert dialog._rack.graphicsEffect() is None and dialog._fade is None  # noqa: SLF001


def test_a_page_switched_while_the_window_is_closed_does_not_fade(rig):
    dialog = rig.open()
    to_page(rig, dialog, "back", settle=False)
    assert dialog._rack.graphicsEffect() is None  # noqa: SLF001
    rig.show(dialog)
    assert shown(dialog) == list(BUILTIN["back"])


def test_one_slot_needs_no_tabs_and_the_row_says_where(qtbot, monkeypatch):
    monkeypatch.setattr(
        registry, "_REGISTRY", {k: v for k, v in registry._REGISTRY.items() if v.slot == "neck"}
    )
    dialog = bare_dialog(qtbot)
    assert dialog._tabs.isHidden(), "只有一个位置：不用页签"  # noqa: SLF001
    assert shown(dialog) == list(BUILTIN["neck"])
    assert [row._title.text() for row in dialog._rows] == ["脖子上"]  # noqa: SLF001
    assert not dialog._rows[0]._title.isHidden()  # noqa: SLF001


def test_tabs_come_back_with_a_second_slot_and_keep_what_was_chosen(qtbot, monkeypatch):
    monkeypatch.setattr(
        registry, "_REGISTRY", {k: v for k, v in registry._REGISTRY.items() if v.slot == "neck"}
    )
    dialog = bare_dialog(qtbot)
    registry.register(
        Accessory(
            id="party_hat", slot=SLOT_HEAD, z=5, follow=FOLLOW_HEAD, zh="派对帽", en="Party hat"
        )
    )
    painting.register_painter("party_hat", painting.painter_for("santa_hat").draw)
    try:
        dialog.refresh()
        assert tabs(dialog) == ["头上", "脖子上"], "位置按登记表里的先后排页签"
        assert dialog._tabs._bar.currentIndex() == 1  # noqa: SLF001
        assert dialog._slot_now == "neck" and shown(dialog) == list(BUILTIN["neck"])  # noqa: SLF001
        assert dialog._rows[1]._title.isHidden(), "位置名挪到页签上了"  # noqa: SLF001
    finally:
        registry.unregister("party_hat")
        painting._PAINTERS.pop("party_hat", None)


def test_a_rebuilt_window_stays_on_the_page_you_were_on(rig, extra_hat):
    dialog = rig.open()
    to_page(rig, dialog, "back", settle=False)
    rig.look = ("duck", "m")
    dialog.refresh()  # 换了角色：格子重画，页签还在背上
    assert shown(dialog) == list(BUILTIN["back"]) and dialog._slot_now == "back"  # noqa: SLF001


# ==================================================================== 点一下
def test_a_click_puts_it_on_and_another_takes_it_off(rig):
    """点一下戴上、再点一下摘下：转达给 sim，格子照 sim 说的摆回去。"""
    dialog = rig.open()
    hat = tile_of(dialog, "santa_hat")
    hat.click()
    assert rig.calls == [("wear", "head", "santa_hat")]
    assert rig.sim.outfit == {"head": "santa_hat"}
    assert [(e.data["slot"], e.data["accessory"]) for e in rig.seen] == [("head", "santa_hat")]
    assert hat.isChecked() and notes(dialog)["santa_hat"] == WORDS["wardrobe_wearing"][0]
    hat.click()
    assert rig.calls[-1] == ("take_off", "head")
    assert rig.sim.outfit == {}
    assert not hat.isChecked() and notes(dialog)["santa_hat"] == ""
    assert rig.seen[-1].data == {"slot": "head", "accessory": None}
    assert dialog._status.text() == ""  # noqa: SLF001
    to_page(rig, dialog, "neck", settle=False)
    scarf = tile_of(dialog, "red_scarf")
    scarf.click()
    assert rig.sim.outfit == {"neck": "red_scarf"}
    assert scarf.isChecked() and notes(dialog)["red_scarf"] == WORDS["wardrobe_wearing"][0]


def test_a_toggle_without_a_window_counts_as_a_click(rig):
    """窗口没显示的时候 ``toggle()`` 也算人点的（程序里也能用它换配饰）。"""
    dialog = rig.open()
    tile_of(dialog, "santa_hat").toggle()
    assert rig.sim.outfit == {"head": "santa_hat"}


def test_two_in_one_slot_and_the_picture_follows_who_it_is(rig, extra_hat):
    """同一个位置再点一件是换下来，不是两件都戴；换了角色，预览图跟着换。"""
    dialog = rig.open()
    head = [tile.item.id for tile in dialog.tiles() if tile.item.slot == "head"]
    assert head == ["santa_hat", "star_clip", "flower", "crown", "beret", "straw_hat", "party_hat"]
    before = {tile.item.id: picture(tile) for tile in dialog.tiles()}
    tile_of(dialog, "santa_hat").click()
    tile_of(dialog, "party_hat").click()
    assert rig.sim.outfit == {"head": "party_hat"}
    assert [tile_of(dialog, name).isChecked() for name in head] == [False] * 6 + [True]
    rig.look = ("duck", "m")
    dialog.refresh()
    assert [tile.item.id for tile in dialog.tiles() if tile.item.slot == "head"] == head
    after = {tile.item.id: picture(tile) for tile in dialog.tiles()}
    assert all(before[name] != after[name] for name in head), "换成鸭子：这一页的预览图都换了"
    assert [tile_of(dialog, name).isChecked() for name in head] == [False] * 6 + [True]
    # 别处改了打扮（存档读回来了、别的窗口里改了）：调一下 refresh 就对上
    rig.sim.take_off("head")
    rig.sim.wear("neck", "red_scarf")
    dialog.refresh()
    assert not tile_of(dialog, "party_hat").isChecked()
    assert tile_of(dialog, "red_scarf").isChecked()


def test_clicking_the_picture_or_the_name_counts_as_clicking_the_tile(rig):
    dialog = rig.show(rig.open())
    tile = tile_of(dialog, "santa_hat")
    rig.qtbot.mouseClick(tile._pic, Qt.MouseButton.LeftButton)  # noqa: SLF001
    assert rig.sim.outfit == {"head": "santa_hat"}
    rig.qtbot.mouseClick(tile._name, Qt.MouseButton.LeftButton)  # noqa: SLF001
    assert rig.sim.outfit == {}, "再点一下（点在名字上）摘下"


def test_a_festival_owns_its_slot(rig):
    """过节这几天，节日占的位置点了不动、旁边说明一句；另一个位置照常能点。"""
    dialog = rig.open()
    hat, beret = tile_of(dialog, "santa_hat"), tile_of(dialog, "beret")
    rig.festival = LANTERN_DAY
    dialog.refresh()
    assert hat.is_locked() and beret.is_locked()
    assert hat.isEnabled() and beret.isEnabled(), "点不动是摆回来，不是禁用、置灰"
    assert notes(dialog)["santa_hat"] == WORDS["wardrobe_festival_wearing"][0]
    assert notes(dialog)["beret"] == WORDS["wardrobe_festival_wearing"][0], "节日那句在先"
    assert hat.isChecked() is False
    for tile in (hat, beret):
        tile.click()
    assert rig.calls == [] and rig.sim.outfit == {}, "没转达出去"
    assert not hat.isChecked() and not beret.isChecked(), "点了照实摆回去"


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
    tile_of(dialog, "santa_hat").click()
    _status(dialog, True)
    assert rig.sim.outfit == {} and not tile_of(dialog, "santa_hat").isChecked()
    assert "换配饰 santa_hat 出错" in caplog.text
    # 接回去再来一下：成了就把那句收走
    dialog._wear = rig.wear  # noqa: SLF001
    tile_of(dialog, "santa_hat").click()
    assert rig.sim.outfit == {"head": "santa_hat"}
    _status(dialog, False)


def test_a_wear_that_says_no_is_reported_too(rig, caplog):
    dialog = rig.open(wear=lambda slot, accessory_id: False)
    tile_of(dialog, "santa_hat").click()
    _status(dialog, True)
    assert "换配饰 santa_hat 没成" in caplog.text
    assert not tile_of(dialog, "santa_hat").isChecked()


def test_a_broken_take_off_is_reported(rig, caplog):
    dialog = rig.open(take_off=_boom)
    tile = tile_of(dialog, "santa_hat")
    tile.click()
    assert rig.sim.outfit == {"head": "santa_hat"}
    _status(dialog, False)
    tile.click()
    _status(dialog, True)
    assert "换配饰 santa_hat 出错" in caplog.text
    assert tile.isChecked(), "没摘掉，照实还戴着"
    assert rig.sim.outfit == {"head": "santa_hat"}


def test_a_broken_owned_reader_does_not_stop_it_from_opening(rig, caplog):
    """问「哪些到了手」的回调出错：照常开出来，这一回先当都能挑；点下去由 sim 说了算。"""
    dialog = rig.open(owned=_boom)
    _status(dialog, True)
    assert "看哪些配饰到了手 出错" in caplog.text
    assert not any(tile.is_pending() for tile in dialog.tiles())
    tile_of(dialog, "beret").click()
    assert rig.calls == [("wear", "head", "beret")], "转达照旧走通"
    assert rig.sim.outfit == {}, "sim 知道它还没到手：不给戴"
    _status(dialog, True), "回调还坏着：每次重读都说一句"


def test_broken_readers_do_not_stop_it_from_opening(rig, caplog):
    """读打扮、读角色、读节日的回调出错：窗口照常开出来、照常能点，底下说一句。"""
    dialog = rig.open(outfit=_boom, look=_boom, festival=_boom)
    assert [tile.item.id for tile in dialog.tiles()] == [
        name for group in BUILTIN.values() for name in group
    ]
    _status(dialog, True)
    for what in ("看它现在是谁", "读它挑的配饰", "看节日要它戴什么"):
        assert f"{what} 出错" in caplog.text
    assert all(not tile.is_locked() for tile in dialog.tiles())
    tile_of(dialog, "santa_hat").click()
    assert rig.sim.outfit == {"head": "santa_hat"}, "转达照旧走通"
    _status(dialog, True), "读打扮的回调还坏着：每次重读都说一句"


def test_refresh_survives_a_broken_reader(rig):
    dialog = rig.open()
    dialog._outfit = _boom  # noqa: SLF001
    rig.sim.wear("head", "santa_hat")
    dialog.refresh()
    _status(dialog, True)
    assert not tile_of(dialog, "santa_hat").isChecked(), "读不出来就当没挑"
    dialog._outfit = lambda: rig.sim.outfit  # noqa: SLF001
    dialog.refresh()
    _status(dialog, True), "读不出来的那句留到下一次换配饰成功"
    assert tile_of(dialog, "santa_hat").isChecked()
    tile_of(dialog, "santa_hat").click()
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
    assert len(dialog.tiles()) == 13, "角色不认识：预览图退回默认角色，窗口照常"


def test_an_error_outshouts_the_hint(rig):
    """底下正说着「怎么来」的时候别的回调出了错：出错的那句要紧，留着。"""
    dialog = rig.open()
    tile_of(dialog, "beret").click()
    assert dialog._status.text() == FRESH["beret"]  # noqa: SLF001
    dialog._outfit = _boom  # noqa: SLF001
    dialog.refresh()
    _status(dialog, True)


# ==================================================================== 大小
def test_the_window_fits_its_content_and_scrolls_on_a_small_screen(rig):
    dialog = rig.show(rig.open())
    rack = dialog._rack  # noqa: SLF001
    bar = rack.verticalScrollBar()
    assert dialog.width() == WARDROBE_W
    assert bar.maximum() == 0, "平时不出滚动条"
    assert abs(dialog.height() - dialog._wanted_height()) <= 2  # noqa: SLF001
    assert dialog.height() < 640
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
        assert [t.item.id for t in dialog.tiles() if t.item.slot == "head"] == [
            *BUILTIN["head"],
            "cone_hat",
            "party_hat",
        ]
        assert dialog.height() > was, "头上八件、摆到第三行：窗口长高"
    finally:
        for name in ("cone_hat", "party_hat"):
            registry.unregister(name)
            painting._PAINTERS.pop(name, None)
    dialog.refresh()
    rig.qtbot.wait(50)
    assert [t.item.id for t in dialog.tiles() if t.item.slot == "head"] == list(BUILTIN["head"])
    assert abs(dialog.height() - was) <= 2, "东西少了，窗口缩回去"


def test_a_window_reopened_after_a_change_fits_again(rig, extra_hat):
    """关着的时候能挑的东西多了：窗口关着时不自己动，再打开刚好装下，不出滚动条。"""
    dialog = rig.show(rig.open())
    # 测试用的那块屏只有 800 高：先给它一块够高的地方，量的才是「刚好装下」
    dialog.fit_screen(QRect(0, 0, 1600, 2400))
    was = dialog.height()
    dialog.close()
    added = []
    for i in range(4):  # 多到不管一排摆几件都得另起一行
        registry.register(
            Accessory(
                id=f"cone_hat{i}",
                slot=SLOT_HEAD,
                z=6,
                follow=FOLLOW_HEAD,
                zh="蛋筒帽",
                en="Cone hat",
            )
        )
        painting.register_painter(f"cone_hat{i}", painting.painter_for("santa_hat").draw)
        added.append(f"cone_hat{i}")
    try:
        dialog.refresh()
        assert dialog.height() == was, "关着的时候不自己动尺寸"
        rig.show(dialog)
        assert dialog.height() > was, "头上多了四件：窗口长高"
        assert abs(dialog.height() - dialog._wanted_height()) <= 2  # noqa: SLF001
        assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0
    finally:
        for name in added:
            registry.unregister(name)
            painting._PAINTERS.pop(name, None)


def test_a_row_holds_three_side_by_side(rig):
    """默认宽度下一个位置一排摆得下三件，摆不下的换一行；都不出滚动区的右边。"""
    dialog = rig.show(rig.open())
    head = dialog._rows[0].tiles()  # noqa: SLF001
    viewport = dialog._rack.viewport()  # noqa: SLF001
    assert len(head) == 6
    assert head[0].y() == head[1].y() == head[2].y()
    assert head[0].x() < head[1].x() < head[2].x()
    assert head[3].y() > head[0].y(), "第四件换到下一行"
    right = head[2].mapTo(viewport, QPoint(0, 0)).x() + head[2].width()
    assert right <= viewport.width() + 1
    assert dialog._rack.verticalScrollBar().maximum() == 0  # noqa: SLF001


# ==================================================================== 语言
def test_english_and_back(rig):
    i18n.set_language("en")
    dialog = rig.open()
    assert dialog.windowTitle() == WORDS["wardrobe_title"][1]
    assert dialog._intro.text() == WORDS["wardrobe_intro"][1]  # noqa: SLF001
    assert tabs(dialog) == [WORDS[f"wardrobe_slot_{slot}"][1] for slot in SLOTS]
    assert tile_of(dialog, "santa_hat").text() == "Santa hat\n"
    assert buttons(dialog) == [i18n.tr("companion_card_close")]
    assert notes(dialog)["beret"] == "Yours at “Close”"
    tile_of(dialog, "santa_hat").click()
    assert notes(dialog)["santa_hat"] == WORDS["wardrobe_wearing"][1]
    rig.festival = LANTERN_DAY
    dialog.refresh()
    assert notes(dialog)["beret"] == WORDS["wardrobe_festival_wearing"][1]
    assert notes(dialog)["backpack"] == "Yours at “Warm”", "没被节日占的位置照旧"
    i18n.set_language("zh")
    dialog.retranslate()
    assert dialog.windowTitle() == WORDS["wardrobe_title"][0]
    assert dialog._intro.text() == WORDS["wardrobe_intro"][0]  # noqa: SLF001
    assert tabs(dialog) == [WORDS[f"wardrobe_slot_{slot}"][0] for slot in SLOTS]
    assert notes(dialog)["beret"] == WORDS["wardrobe_festival_wearing"][0]
    assert notes(dialog)["backpack"] == "处到「熟络」就有了"
    assert buttons(dialog) == [i18n.tr("companion_card_close")]


def test_the_said_hint_follows_the_language_too(rig):
    """底下正说着「怎么来」，换了语言：那一句也换成新的语言。"""
    dialog = rig.show(rig.open())
    tile_of(dialog, "beret").click()
    assert dialog._status.text() == FRESH["beret"]  # noqa: SLF001
    i18n.set_language("en")
    dialog.retranslate()
    assert dialog._status.text() == "Yours at “Close”"  # noqa: SLF001
    assert dialog._status.objectName() == "hint"  # noqa: SLF001


def test_the_words_are_in_both_catalogs():
    """这几条并进语言包了：中英文都有，和这儿抄的一致。"""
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
    assert tabs(dialog) == SLOTS, "没写词条的位置原样显示它的 id"
    dialog.tiles()[0].click()
    assert worn == [("head", "santa_hat")]


def test_a_missing_hint_word_falls_back_to_the_generic_one(qtbot, monkeypatch):
    """「第一次」写了个没见过的 id，或者那一条词条缺了：用一句通用的顶上，不露键名。"""
    i18n._ensure_loaded()
    for code in (i18n.ZH, i18n.EN):
        for shelf in (i18n._catalogs, i18n._extra):
            merged = dict(shelf.get(code, {}))
            merged.pop("wardrobe_hint_midnight", None)
            monkeypatch.setitem(shelf, code, merged)
    assert hint(registry.find("star_clip")) == "和它多待一阵就有了"
    odd = Accessory(
        id="odd_pin",
        slot="face",
        z=1,
        follow=FOLLOW_HEAD,
        zh="胸针",
        en="Pin",
        unlock=registry.Unlock(first="first_sneeze"),
    )
    assert hint(odd) == "和它多待一阵就有了"
