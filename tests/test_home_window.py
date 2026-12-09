"""小窝：屏幕角上的一块小垫子（``ui/home.py``），和它在整个应用里接上的线。

默认没有小窝：窗口不显示，它也不用回去睡。从右键菜单摆出来之后，垫子贴在所选屏幕的
所选角上、垫在别的窗口底下；藏得起来、找得回来；拔了显示器、改了分辨率会回到屏幕里；
点食盆等于「喂它吃点东西」，点玩具它玩一小下；收藏册里最近叼回来的几件摆在垫子边上。

离屏平台上，把窗口垫到底下的真办法一律回答「垫不了」，所以这里的小窝都换成假的。
"""

import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import Clock
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMenu, QWidget
from test_menu_extra import PLAIN_MENU, builder, full, submenu_named, texts

from deskling import app
from deskling import platform as pet_platform
from deskling.behavior import collection
from deskling.characters import get
from deskling.core import i18n, paths
from deskling.core.config import HomeConfig, config_from_dict
from deskling.ui import home as nest_ui
from deskling.ui import pet_window
from deskling.ui.home import HomeActions, HomeWindow, fill_home_menu

DINNER = [("fish", "一条鱼", "🐟"), ("tangyuan", "一碗汤圆", "🍡")]
BOWL_X = 270  # 食盆的中心（按贴着右下角画的样子）
BALL_X = 74  # 毛线球的中心
MAT_X = 182  # 垫子的中心
STEP = 0.07  # 动画帧间隔（秒）
HOME_SOURCES = ("ui", "home.py")


class FakeScreen:
    """一块假屏幕：小窝会问的只有名字和可用区域。``gone`` 之后像刚被拔掉的真屏幕，再问就抛。"""

    def __init__(self, name, rect):
        self._name = name
        self.rect = QRect(rect)
        self.gone = False

    def name(self):
        return self._name

    def availableGeometry(self):
        if self.gone:
            raise RuntimeError("Internal C++ object (QScreen) already deleted.")
        return QRect(self.rect)


def primary_rect() -> QRect:
    return QApplication.primaryScreen().availableGeometry()


def mat_x_of(nest) -> int:
    """垫子中心的屏幕坐标 x。"""
    return nest.x() + round(nest._mx(nest_ui.MAT[0]))


def nest_of(qtbot, cfg=None, **kwargs) -> HomeWindow:
    """一个垫得到底下的小窝，按 ``cfg`` 摆好。"""
    kwargs.setdefault("sink", lambda _widget: True)
    nest = HomeWindow(**kwargs)
    qtbot.addWidget(nest)
    if cfg is not None:
        nest.apply(cfg)
    return nest


def click(qtbot, widget, x, y, button=Qt.LeftButton, shift=0) -> None:
    """在窗口坐标 (x, y) 上按一下、松开：按下到松开挪了 ``shift`` 像素。"""
    qtbot.mousePress(widget, button, pos=QPoint(x, y))
    qtbot.mouseRelease(widget, button, pos=QPoint(x + shift, y))


def move(widget, x, y) -> None:
    """鼠标指到窗口坐标 (x, y) 上。"""
    event = QMouseEvent(
        QEvent.MouseMove,
        QPointF(x, y),
        QPointF(widget.mapToGlobal(QPoint(x, y))),
        Qt.NoButton,
        Qt.NoButton,
        Qt.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def spy():
    """小窝菜单上点下去的事都记进返回的 ``calls``：[(做了什么, 参数), …]。"""
    calls = []
    actions = HomeActions(
        set_enabled=lambda on: calls.append(("enabled", on)),
        set_hidden=lambda on: calls.append(("hidden", on)),
        set_corner=lambda corner: calls.append(("corner", corner)),
        set_screen=lambda name: calls.append(("screen", name)),
    )
    return calls, actions


@pytest.fixture
def popups(monkeypatch):
    """菜单弹出来的时候不真等人点（真弹会把测试卡住）：记下弹的是哪一张、弹在哪儿。
    ``QMenu.exec`` 在类上换不掉，所以换的是小窝自己那一步 ``_popup``。"""
    shown = []
    monkeypatch.setattr(HomeWindow, "_popup", lambda self, menu, pos: shown.append((menu, pos)))
    return shown


@pytest.fixture
def make_pet(home, monkeypatch):
    """不出声的完整应用：界面说中文，屏幕亮着没锁，小窝垫得到底下。
    build(cfg=None, state=None, real_time=False) -> (应用, 时钟)。时间默认是固定的；
    ``real_time`` 走真的时钟（锁屏那一套靠定时器，冻住的时钟推不动它）。"""
    pets = []
    nest_ui._GUARD_ERRORS.clear()
    pet_window._GUARD_ERRORS.clear()

    def build(cfg=None, state=None, real_time=False):
        clk = Clock()
        raw = dict(cfg or {})
        raw.setdefault("ui", {})
        raw["ui"].setdefault("language", "zh")
        if state is not None:
            (home / paths.STATE_FILE).write_text(
                json.dumps(state, ensure_ascii=False), encoding="utf-8"
            )
        # 屏幕亮着、你一直在动键鼠：这两样问的是真系统，测试里不看这台机器当时的状态
        monkeypatch.setattr(pet_platform, "screen_locked", lambda: False)
        monkeypatch.setattr(pet_platform, "screen_off", lambda: False)
        monkeypatch.setattr(pet_platform, "idle_seconds", lambda: 0.0)
        pet = app.PetApp(home, config_from_dict(raw, env={}), silent=True)
        if not real_time:
            pet.sim._clock = clk
            pet.window._clock = clk
        monkeypatch.setattr(pet.pet_home, "_sink_fn", lambda _widget: True)
        pets.append(pet)
        return pet, clk

    yield build

    for pet in pets:
        pet.conversation.shutdown()
        pet.window.stop()
        for widget in (pet.window.choice, pet.window.npc, pet.window.decor, pet.window.fu):
            widget.hide()
            widget.deleteLater()
        pet.window.hide()
        pet.window.deleteLater()
        pet.pet_home.hide()
        pet.pet_home.deleteLater()
    assert nest_ui.guard_errors() == []
    assert pet_window.guard_errors() == []


def start(pet) -> None:
    """像 run() 那样把桌宠和小窝摆出来。"""
    pet.window.start()
    pet.pet_home.sync()


def pet_menu(pet) -> QMenu:
    built = pet.window.menu_builder()
    return built.build(pet.window, pet.sim.character, pet.sim.variant, pet.sim.muted)


def home_submenu(pet, title="小窝") -> QMenu:
    return submenu_named(pet_menu(pet), title)


def home_item(pet, title) -> object:
    return next(action for action in home_submenu(pet).actions() if action.text() == title)


def tick(pet, clk, seconds=0.5) -> None:
    """主循环走 ``seconds`` 秒。"""
    for _ in range(int(seconds / STEP)):
        clk.advance(STEP)
        pet.window.tick()


def saved_config(pet) -> dict:
    return json.loads((pet.home / paths.CONFIG_FILE).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 默认没有、摆在哪儿
def test_there_is_no_home_unless_you_ask_for_one(qtbot):
    nest = nest_of(qtbot)
    assert nest.config == HomeConfig() and not HomeConfig().enabled
    assert not nest.isVisible() and nest.footing() is None
    assert not nest.screen_rect().isValid()
    assert not nest._timer.isActive(), "没有小窝就不留定时器"
    nest.apply(HomeConfig(enabled=True, hidden=True))
    assert not nest.isVisible() and nest.footing() is None
    assert not nest._timer.isActive()


@pytest.mark.parametrize("corner", ["right", "left"])
def test_the_mat_lies_in_the_chosen_corner_of_the_screen(qtbot, corner):
    rect = primary_rect()
    nest = nest_of(qtbot, HomeConfig(enabled=True, corner=corner))
    assert nest.isVisible()
    edge = rect.right() + 1 if corner == "right" else rect.left()
    assert nest.x() == edge - (nest_ui.W if corner == "right" else 0)
    assert nest.y() + nest_ui.H == rect.bottom() + 1, "窗口的底边就是它的地面"
    assert rect.contains(nest.geometry()), "整块小窗都在屏幕里"
    # 垫子中心离屏幕角那一头的距离一样，只是换了一头
    inside = nest_ui.W - round(nest_ui.MAT[0]) if corner == "left" else round(nest_ui.MAT[0])
    assert nest.footing() == (nest.x() + inside, rect.bottom() + 1)
    assert nest.screen_rect() == rect
    # 食盆挨着屏幕角那一头：点得着的范围跟着一起翻过去
    feed, toy = nest._zones()["feed"], nest._zones()["toy"]
    assert (feed.center().x() > toy.center().x()) == (corner == "right")
    assert rect.contains(QRect(nest.pos() + feed.topLeft(), feed.size()))
    assert rect.contains(QRect(nest.pos() + toy.topLeft(), toy.size()))


def test_a_corner_it_does_not_know_is_the_bottom_right(qtbot):
    rect = primary_rect()
    nest = nest_of(qtbot, HomeConfig(enabled=True, corner="top"))
    assert nest.config.corner == "right"
    assert nest.x() == rect.right() + 1 - nest_ui.W


def test_the_home_window_has_no_frame_and_never_takes_the_focus(qtbot):
    nest = nest_of(qtbot)
    assert nest.windowFlags() & Qt.FramelessWindowHint
    assert nest.windowFlags() & Qt.WindowDoesNotAcceptFocus
    assert not nest.windowFlags() & Qt.WindowStaysOnTopHint, "它要垫在底下，不置顶"
    assert nest.focusPolicy() == Qt.NoFocus
    assert (nest.width(), nest.height()) == (nest_ui.W, nest_ui.H)
    assert nest.minimumSize() == nest.maximumSize() == QSize(nest_ui.W, nest_ui.H)
    assert nest.testAttribute(Qt.WA_TranslucentBackground)
    assert nest_ui.H <= 64, "做得很扁：透明的地方也会拦下点击，越薄越不挡事"


# ---------------------------------------------------------------- 藏起来、摆回来、等时机
def test_it_can_be_hidden_and_put_back(qtbot):
    rect = primary_rect()
    nest = nest_of(qtbot, HomeConfig(enabled=True))
    assert nest.isVisible() and nest._timer.isActive()
    nest.apply(replace(nest.config, hidden=True))
    assert not nest.isVisible() and nest.footing() is None
    assert not nest._timer.isActive(), "收起来了就不必再看位置"
    nest.apply(replace(nest.config, hidden=False))
    assert nest.isVisible() and nest.footing() == (mat_x_of(nest), rect.bottom() + 1)
    nest.apply(replace(nest.config, enabled=False))
    assert not nest.isVisible() and not nest._timer.isActive()


def test_it_waits_until_the_desk_is_clear(qtbot):
    desk = {"clear": False}
    nest = nest_of(qtbot, HomeConfig(enabled=True), is_clear=lambda: desk["clear"])
    assert not nest.isVisible() and nest.footing() is None
    assert nest._timer.isActive(), "养着呢，只是这会儿不摆：过一秒再看"
    desk["clear"] = True
    nest.sync()
    assert nest.isVisible() and nest.footing() is not None
    desk["clear"] = False
    nest.sync()
    assert not nest.isVisible() and nest.footing() is None


def test_a_desk_it_cannot_ask_about_counts_as_busy(qtbot):
    def ask():
        raise RuntimeError("问不出来")

    nest = nest_of(qtbot, HomeConfig(enabled=True), is_clear=ask)
    nest.sync()
    assert not nest.isVisible() and nest.footing() is None
    assert nest_ui.guard_errors() == []


def test_it_stays_unshown_where_it_cannot_be_put_under_other_windows(qtbot):
    def boom(_widget):
        raise RuntimeError("这块系统上垫不了")

    for sink in (lambda _widget: False, boom):
        nest = HomeWindow(sink=sink)
        qtbot.addWidget(nest)
        nest.apply(HomeConfig(enabled=True))
        nest.sync()
        assert not nest.isVisible() and nest.footing() is None
        assert nest._timer.isActive(), "还是养着：哪一刻垫得下去了再摆出来"
    assert nest_ui.guard_errors() == []


def test_it_is_sunk_below_before_it_ever_shows(qtbot):
    seen = []

    def sink(widget):
        seen.append(widget.isVisible())
        return True

    nest = nest_of(qtbot, HomeConfig(enabled=True), sink=sink)
    assert seen[0] is False, "先垫到底下再露面：别让它先闪现在你手头的窗口前面"
    assert seen[1:] == [True], "露面之后再压一次：有的系统要等窗口上了屏才认"
    assert nest.isVisible()


# ---------------------------------------------------------------- 多显示器
def test_the_named_screen_decides_which_corner_it_sits_in(qtbot):
    found = [FakeScreen("内置", primary_rect()), FakeScreen("外接", QRect(800, 100, 1280, 1000))]
    cfg = HomeConfig(enabled=True, screen="外接")
    nest = nest_of(qtbot, cfg, screens=lambda: list(found))
    assert nest.pos() == QPoint(800 + 1280 - nest_ui.W, 100 + 1000 - nest_ui.H)
    assert nest.screen_rect() == QRect(800, 100, 1280, 1000)
    assert nest.footing() == (800 + 1280 - nest_ui.W + round(nest_ui.MAT[0]), 100 + 1000)
    nest.apply(replace(cfg, corner="left"))
    assert nest.x() == 800 and nest.y() == 100 + 1000 - nest_ui.H


def test_an_unnamed_or_unknown_screen_means_the_primary_one(qtbot):
    rect = primary_rect()
    found = [FakeScreen("外接", QRect(800, 100, 1280, 1000))]
    for screen in ("", "没接的那块"):
        nest = nest_of(qtbot, HomeConfig(enabled=True, screen=screen), screens=lambda: list(found))
        assert nest.screen_rect() == rect
        assert nest.x() == rect.right() + 1 - nest_ui.W


def test_it_follows_the_screen_when_the_picture_changes_or_a_cable_is_pulled(qtbot):
    rect = primary_rect()
    extra = FakeScreen("外接", QRect(800, 100, 1280, 1000))
    found = [extra]
    nest = nest_of(qtbot, HomeConfig(enabled=True, screen="外接"), screens=lambda: list(found))

    extra.rect = QRect(800, 200, 1024, 768)  # 改了分辨率
    nest.sync()
    assert nest.pos() == QPoint(800 + 1024 - nest_ui.W, 200 + 768 - nest_ui.H)
    assert nest.screen_rect() == extra.rect

    extra.gone = True  # 拔线的那一瞬：名字还在名单里，东西已经问不出来了
    nest.sync()
    assert nest.isVisible() and nest.screen_rect() == rect
    assert nest.pos() == QPoint(rect.right() + 1 - nest_ui.W, rect.bottom() + 1 - nest_ui.H)

    found.clear()  # 系统也知道了
    nest._screens_changed()
    assert nest.screen_rect() == rect and rect.contains(nest.geometry())


# ---------------------------------------------------------------- 食盆和玩具
def test_the_bowl_offers_the_same_dinner_as_the_right_click_menu(qtbot, popups):
    fed = []
    nest = nest_of(
        qtbot,
        HomeConfig(enabled=True),
        feed_items=lambda: list(DINNER),
        feed=lambda *args: fed.append(args),
    )
    click(qtbot, nest, BOWL_X, 36)
    assert len(popups) == 1
    dinner, where = popups[0]
    assert texts(dinner) == ["一条鱼", "一碗汤圆"]
    assert where == nest.mapToGlobal(QPoint(BOWL_X, 36)), "单子就地点开，不跑到别处"
    dinner.actions()[1].trigger()
    assert fed == [("tangyuan", "🍡")]


def test_clicking_the_bowl_in_the_other_corner_hits_the_bowl(qtbot, popups):
    fed = []
    nest = nest_of(
        qtbot,
        HomeConfig(enabled=True, corner="left"),
        feed_items=lambda: list(DINNER),
        feed=lambda *args: fed.append(args),
    )
    click(qtbot, nest, nest_ui.W - BOWL_X, 36)
    assert len(popups) == 1 and texts(popups[0][0]) == ["一条鱼", "一碗汤圆"]
    click(qtbot, nest, BOWL_X, 36)  # 这一头上是摆件的地方
    assert len(popups) == 1
    click(qtbot, nest, nest_ui.W - BOWL_X, 36)
    popups[-1][0].actions()[0].trigger()
    assert fed == [("fish", "🐟")]


def test_nothing_to_eat_means_no_menu(qtbot, popups):
    nest = nest_of(qtbot, HomeConfig(enabled=True), feed_items=lambda: [], feed=None)
    click(qtbot, nest, BOWL_X, 36)
    assert popups == []
    bare = nest_of(qtbot, HomeConfig(enabled=True))
    click(qtbot, bare, BOWL_X, 36)
    assert popups == []


def test_the_toy_makes_it_play_a_little(qtbot, popups):
    played = []
    nest = nest_of(qtbot, HomeConfig(enabled=True), on_play=lambda: played.append(1))
    click(qtbot, nest, BALL_X, 36)
    assert played == [1]
    click(qtbot, nest, MAT_X, 30)  # 垫子中间：只是块垫子
    click(qtbot, nest, BALL_X, 36, shift=40)  # 是拖了一下，不是点
    click(qtbot, nest, MAT_X + 20, 3)  # 边上的透明处
    assert played == [1] and popups == []
    left = nest_of(qtbot, HomeConfig(enabled=True, corner="left"), on_play=lambda: played.append(1))
    click(qtbot, left, nest_ui.W - BALL_X, 36)
    assert played == [1, 1]


def test_only_the_bowl_and_the_toy_light_up_under_the_cursor(qtbot, qapp, popups):
    nest = nest_of(qtbot, HomeConfig(enabled=True))
    move(nest, BALL_X, 36)
    assert nest._hover == "toy" and nest.cursor().shape() == Qt.PointingHandCursor
    nest.grab()  # 提亮的样子画得出来
    move(nest, MAT_X, 30)
    assert nest._hover is None and nest.cursor().shape() == Qt.ArrowCursor
    move(nest, BOWL_X, 36)
    assert nest._hover == "feed"
    nest.grab()
    qtbot.mousePress(nest, Qt.LeftButton, pos=QPoint(BOWL_X, 36))
    move(nest, MAT_X, 30)
    assert nest._hover == "feed", "按着的时候不算指上来"
    qtbot.mouseRelease(nest, Qt.LeftButton, pos=QPoint(MAT_X + 40, 30))
    QApplication.sendEvent(nest, QEvent(QEvent.Leave))
    assert nest._hover is None
    assert popups == [] and nest_ui.guard_errors() == []


# ---------------------------------------------------------------- 摆件
def test_what_it_brought_back_lies_beside_the_mat(qtbot, qapp):
    nest = nest_of(qtbot, HomeConfig(enabled=True))
    assert nest.trinkets == ()
    nest.set_trinkets(["🐛", "🪁", "🐚", "🧣", "🔔"])
    assert nest.trinkets == ("🐚", "🧣", "🔔"), "只摆最近叼回来的三件"
    assert len(nest._icons) == 3
    assert nest.grab().size() == QSize(nest_ui.W, nest_ui.H)
    nest.set_trinkets(["", "  "])  # 空的不是东西
    assert nest.trinkets == () and nest._icons == ()
    nest.set_trinkets(["🐛"])
    nest.apply(replace(nest.config, corner="left"))
    nest.grab()


# ---------------------------------------------------------------- 菜单
def test_the_home_menu_lists_what_you_can_do_with_it(qapp):
    calls, actions = spy()
    screens = [SimpleNamespace(name="内置"), SimpleNamespace(name="DELL U2723QE")]
    menu = QMenu()
    fill_home_menu(
        menu,
        HomeConfig(enabled=True, hidden=True, corner="left", screen="DELL U2723QE"),
        actions,
        screens=lambda: screens,
    )
    assert texts(menu) == ["把小窝摆出来", "把小窝摆回来", "放在哪个角", "放在哪块屏幕"]
    show, put_back = menu.actions()[:2]
    assert show.isChecked() and show.isCheckable()
    show.trigger()
    assert calls == [("enabled", False)] and not show.isChecked()
    put_back.trigger()
    assert calls[-1] == ("hidden", False)

    corner = submenu_named(menu, "放在哪个角")
    assert texts(corner) == ["左下角", "右下角"]
    assert [action.isChecked() for action in corner.actions()] == [True, False]
    corner.actions()[1].trigger()
    assert calls[-1] == ("corner", "right")

    where = submenu_named(menu, "放在哪块屏幕")
    assert texts(where) == ["1. 内置", "2. DELL U2723QE"]
    assert [action.isChecked() for action in where.actions()] == [False, True]
    where.actions()[0].trigger()
    assert calls[-1] == ("screen", "内置"), "回调里只带屏幕的名字"


def test_the_home_menu_offers_hiding_only_when_there_is_a_home(qapp):
    calls, actions = spy()
    menu = QMenu()
    fill_home_menu(menu, HomeConfig(), actions, screens=lambda: [QApplication.primaryScreen()])
    assert texts(menu) == ["把小窝摆出来", "收起小窝", "放在哪个角"], "一块屏幕就不必问放哪块"
    assert not menu.actions()[0].isChecked()
    assert not menu.actions()[1].isEnabled(), "都没有小窝，谈不上收起来"
    menu.actions()[0].trigger()
    assert calls == [("enabled", True)]


def test_the_home_menu_speaks_english_too(qapp):
    i18n.set_language("en")
    _calls, actions = spy()
    menu = QMenu()
    fill_home_menu(menu, HomeConfig(hidden=True), actions)
    assert texts(menu) == ["Put out the home", "Put the home back", "Which corner"]
    assert texts(submenu_named(menu, "Which corner")) == ["Bottom left", "Bottom right"]


def test_the_home_has_its_own_menu_with_the_dinner_at_the_end(qapp):
    _calls, actions = spy()
    wired = HomeWindow(
        menu_actions=lambda: actions, feed_items=lambda: list(DINNER), feed=lambda *_args: None
    )
    menu = wired.build_menu()
    assert texts(menu) == ["把小窝摆出来", "收起小窝", "放在哪个角", "喂它吃点东西"]
    assert texts(submenu_named(menu, "喂它吃点东西")) == ["一条鱼", "一碗汤圆"]
    assert menu.actions()[-2].isSeparator()
    quiet = HomeWindow(
        menu_actions=lambda: actions, feed_items=lambda: [], feed=lambda *_args: None
    )
    bare = quiet.build_menu()
    assert texts(bare) == ["把小窝摆出来", "收起小窝", "放在哪个角"], "这会儿不能喂就不出这一项"
    assert not bare.actions()[-1].isSeparator(), "也不留一道空分隔线"
    assert HomeWindow().build_menu().actions() == []


def test_right_clicking_the_mat_opens_its_menu(qtbot, popups):
    calls, actions = spy()
    nest = nest_of(qtbot, HomeConfig(enabled=True), menu_actions=lambda: actions)
    click(qtbot, nest, MAT_X, 30, button=Qt.RightButton)
    assert len(popups) == 1
    assert texts(popups[0][0]) == ["把小窝摆出来", "收起小窝", "放在哪个角"]
    submenu_named(popups[0][0], "放在哪个角").actions()[0].trigger()
    assert calls == [("corner", "left")]


def test_the_accessibility_text_follows_the_language(qtbot):
    nest = nest_of(qtbot)
    assert nest.accessibleName() == "它的小窝：一块垫子、食盆和玩具，右键有菜单"
    i18n.set_language("en")
    nest.retranslate()
    assert nest.accessibleName() == (
        "Its little home: a mat, a food bowl and a toy. Right-click for the menu"
    )
    assert nest.accessibleDescription() == nest.accessibleName()


def test_no_home_window_asks_a_widget_for_its_screen(qtbot, qapp, monkeypatch, popups):
    """小窝走一遍：挪位置、搭菜单、点食盆、右键。全程没有哪个窗口自己调 widget.screen()。"""
    callers = []

    def tattletale(widget):
        callers.append(type(widget).__name__)
        return QApplication.primaryScreen()

    monkeypatch.setattr(QWidget, "screen", tattletale)
    extra = FakeScreen("外接", QRect(800, 100, 1280, 1000))
    found = [extra]
    _calls, actions = spy()
    nest = nest_of(
        qtbot,
        HomeConfig(enabled=True, screen="外接"),
        screens=lambda: list(found),
        menu_actions=lambda: actions,
        feed_items=lambda: list(DINNER),
        feed=lambda *_args: None,
    )
    found.clear()
    nest.sync()
    nest.build_menu().grab()
    click(qtbot, nest, BOWL_X, 36)
    click(qtbot, nest, MAT_X, 30, button=Qt.RightButton)
    assert nest.isVisible() and nest.screen_rect() == primary_rect()
    assert len(popups) == 2
    assert callers == [], f"这些窗口自己去问屏幕了：{sorted(set(callers))}"


def test_every_line_the_home_uses_exists_in_both_languages():
    code = (paths.resource("i18n").parent.parent / "ui" / "home.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'i18n\.tr\(\s*"([a-z][a-z_0-9]*)"', code))
    assert {"menu_home_show", "menu_home_hide", "menu_home_unhide", "a11y_home"} <= keys
    for lang in ("zh", "en"):
        table = json.loads((paths.resource("i18n") / f"{lang}.json").read_text(encoding="utf-8"))
        missing = sorted(key for key in keys if key not in table)
        assert missing == [], f"{lang} 里缺：{missing}"


# ---------------------------------------------------------------- 桌宠的右键菜单
def test_the_pet_menu_gets_a_home_submenu_and_nothing_else_moves(qapp):
    assert texts(builder().build(None, get("cat"), "f", False)) == PLAIN_MENU
    _calls, actions = spy()
    hook = lambda sub: fill_home_menu(sub, HomeConfig(), actions)  # noqa: E731
    menu = builder(home_menu=hook).build(None, get("cat"), "f", False)
    assert texts(menu) == PLAIN_MENU[:-1] + ["小窝", "退出"]
    assert texts(submenu_named(menu, "小窝")) == ["把小窝摆出来", "收起小窝", "放在哪个角"]
    everything = full([], foods=list(DINNER), extra={"home_menu": hook})
    assert texts(everything.build(None, get("cat"), "f", False))[-3:] == [
        "它的小口袋",
        "小窝",
        "退出",
    ]


def test_the_home_submenu_speaks_english_too(qapp):
    i18n.set_language("en")
    _calls, actions = spy()
    hooked = builder(home_menu=lambda sub: fill_home_menu(sub, HomeConfig(), actions))
    menu = hooked.build(None, get("cat"), "f", False)
    assert texts(menu)[-2:] == ["Little home", "Quit"]
    assert texts(submenu_named(menu, "Little home")) == [
        "Put out the home",
        "Hide the home",
        "Which corner",
    ]


# ---------------------------------------------------------------- 整个应用
def test_the_home_is_off_until_you_turn_it_on(make_pet):
    pet, clk = make_pet()
    assert pet.config.home == HomeConfig() and pet.pet_home.config == HomeConfig()
    start(pet)
    tick(pet, clk)
    assert not pet.pet_home.isVisible() and pet.pet_home.footing() is None
    assert pet.sim._home is None, "没有小窝，它不知道该回哪儿睡"
    assert not pet.pet_home._timer.isActive()


def test_turning_it_on_from_the_menu_puts_the_mat_in_the_corner(make_pet):
    pet, clk = make_pet()
    start(pet)
    rect = primary_rect()
    home_item(pet, "把小窝摆出来").trigger()
    assert pet.config.home.enabled and saved_config(pet)["home"] == {"enabled": True}
    assert pet.pet_home.isVisible() and pet.pet_home._timer.isActive()
    assert pet.pet_home.footing() == (
        rect.right() + 1 - nest_ui.W + round(nest_ui.MAT[0]),
        rect.bottom() + 1,
    )
    tick(pet, clk)
    assert pet.sim._home == pet.pet_home.footing(), "每一拍都知道垫子在哪"

    home_item(pet, "收起小窝").trigger()
    assert pet.config.home.hidden and saved_config(pet)["home"]["hidden"] is True
    assert not pet.pet_home.isVisible()
    tick(pet, clk)
    assert pet.sim._home is None, "藏起来了：这一趟不用回去了"
    home_item(pet, "把小窝摆回来").trigger()
    assert not pet.config.home.hidden and pet.pet_home.isVisible()

    submenu_named(home_submenu(pet), "放在哪个角").actions()[0].trigger()  # 左下角
    assert pet.config.home.corner == "left" and saved_config(pet)["home"]["corner"] == "left"
    assert pet.pet_home.x() == rect.left()

    home_item(pet, "把小窝摆出来").trigger()  # 再点一下：整个不要了
    assert not pet.config.home.enabled and not pet.pet_home.isVisible()
    assert not pet.pet_home._timer.isActive()
    tick(pet, clk)
    assert pet.sim._home is None


def test_the_home_follows_the_pet_into_the_tray(make_pet):
    pet, _clk = make_pet({"home": {"enabled": True}})
    start(pet)
    assert pet.pet_home.isVisible()
    pet.window.set_hidden(True)  # 托盘上的「藏起来」
    pet.pet_home.sync()
    assert not pet.pet_home.isVisible() and pet.pet_home.footing() is None
    assert pet.pet_home._timer.isActive(), "还养着：桌宠一露面它就回来"
    pet.window.set_hidden(False)
    pet.pet_home.sync()
    assert pet.pet_home.isVisible()


def test_starting_with_the_home_on_puts_it_out_at_once(make_pet):
    pet, _clk = make_pet({"home": {"enabled": True}})
    assert not pet.pet_home.isVisible(), "桌宠还没露面，小窝也不抢跑"
    assert pet.pet_home._timer.isActive()
    start(pet)
    assert pet.pet_home.isVisible()


def test_a_locked_screen_takes_the_home_away_until_you_are_back(make_pet, monkeypatch, qtbot):
    locked = [False]
    pet, _clk = make_pet({"home": {"enabled": True}}, real_time=True)
    monkeypatch.setattr(pet_platform, "screen_locked", lambda: locked[0])
    start(pet)
    pet.window._lock_timer.setInterval(40)  # 别真等三秒
    assert pet.pet_home.isVisible()

    locked[0] = True
    qtbot.waitUntil(lambda: pet.window._watch.locked, timeout=5000)
    pet.pet_home.sync()  # 小窝自己的定时器一秒内也会走到这里
    assert not pet.pet_home.isVisible() and pet.pet_home.footing() is None
    assert pet.pet_home._timer.isActive(), "还养着：你一回来它就回来"

    locked[0] = False
    qtbot.waitUntil(lambda: not pet.window._watch.locked, timeout=5000)
    pet.pet_home.sync()
    assert pet.pet_home.isVisible() and pet.pet_home.footing() is not None


def test_clicking_the_toy_makes_it_jump_only_when_it_is_on_that_screen(make_pet, monkeypatch):
    pet, _clk = make_pet({"home": {"enabled": True}})
    start(pet)
    pet._play_with_toy()
    assert pet.sim.jump_pending, "先蹲一下再起跳"

    other, _clk = make_pet({"home": {"enabled": True}})
    start(other)
    monkeypatch.setattr(other.pet_home, "_screen_rect", QRect(5000, 5000, 800, 800))
    other.pet_home._click(QPoint(BALL_X, 36), QPoint(5000, 5000))
    assert not other.sim.jump_pending, "它在别的屏上：点玩具不该把它拽过来"

    hidden, _clk = make_pet({"home": {"enabled": True}})
    start(hidden)
    hidden.window.set_hidden(True)
    hidden._play_with_toy()
    assert not hidden.sim.jump_pending, "藏在托盘里的时候不理"


def test_clicking_the_bowl_feeds_it_like_the_menu_does(make_pet, qtbot, monkeypatch, popups):
    pet, _clk = make_pet({"home": {"enabled": True}})
    start(pet)
    fed = []
    monkeypatch.setattr(pet.window, "feed", lambda food, emoji="": fed.append((food, emoji)))
    from_menu = texts(submenu_named(pet_menu(pet), "喂它吃点东西"))
    assert from_menu
    click(qtbot, pet.pet_home, BOWL_X, 36)
    assert len(popups) == 1 and texts(popups[0][0]) == from_menu, "和右键菜单是同一张单子"
    popups[0][0].actions()[0].trigger()
    first = pet.feed_items()[0]
    assert fed == [(first[0], first[2])]


def test_what_it_picked_up_is_put_beside_the_mat_and_leaves_when_you_erase_it(make_pet):
    pet, clk = make_pet({"home": {"enabled": True}})
    assert pet.pet_home.trinkets == ()
    first, second, third = collection.ITEMS[0], collection.ITEMS[1], collection.ITEMS[2]
    assert pet.sim.collection.add(first.id, clk())
    assert pet.sim.collection.add(second.id, clk() + 5)
    pet.bus.emit("pet.item_found", clk(), item=second.id, emoji=second.emoji, label="")
    assert pet.pet_home.trinkets == (first.emoji, second.emoji)
    assert pet.sim.collection.add(third.id, clk() + 10)
    pet.bus.emit("pet.item_found", clk())
    assert pet.pet_home.trinkets == (first.emoji, second.emoji, third.emoji)
    pet._on_data_deleted(["collection"])
    assert pet.pet_home.trinkets == (), "收藏册清掉了，摆的那几件也收走"

    stamp = "2001-01-01T12:00:00"  # 占位值：只要能按先后排出来
    state = {"collection": {"items": {first.id: stamp, third.id: stamp}}}
    again, _clk = make_pet({"home": {"enabled": True}}, state=state)
    assert again.pet_home.trinkets == (first.emoji, third.emoji), "一开应用就摆上"


def test_switching_the_language_renames_the_home(make_pet):
    pet, _clk = make_pet()
    assert pet.pet_home.accessibleName() == "它的小窝：一块垫子、食盆和玩具，右键有菜单"
    pet._patch_config("ui", "language", "en")
    assert pet.pet_home.accessibleName().startswith("Its little home")


def test_the_whole_thing_runs_with_the_home_on(make_pet, monkeypatch):
    pet, _clk = make_pet({"home": {"enabled": True}})
    center = QApplication.primaryScreen().geometry().center()
    monkeypatch.setattr(pet, "_cursor_pos", lambda: (center.x(), center.y()))
    assert pet.run(smoke_ms=2500) == 0
    assert pet.pet_home.config.enabled and not pet.pet_home.config.hidden, "冒烟不改你的设置"
