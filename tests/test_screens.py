"""问屏幕只走 ``deskling.ui.screens``，窗口自己不去调 ``widget.screen()``。

PySide6 6.10 里 ``QWidget.screen()`` 会顺手把屏幕的包装对象登记成这个窗口的「孩子」。
小窗（收藏册、心意卡、衣柜……）都带引用环，要等循环回收才清掉这层登记；
屏幕的包装对象比小窗先诞生的时候（比如先被桌宠窗口收养过、或者被上一个还没回收的
小窗收养过），回收的先后顺序就对不上，屏幕对象会被当成小窗自己的内存一起释放，
之后随便建个窗口都会段错误。按位置查屏幕（``QApplication.screens()``、``screenAt``）
没有这层登记。
"""

import sys
from types import SimpleNamespace

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from deskling.ui import pet_window
from deskling.ui.screens import screen_of


def _other_holders(screen) -> int:
    """除了这条测试手里那一份，还有几份引用攥着屏幕的包装对象。

    「谁收养了它」在 PySide 里记成一次强引用，``gc.get_referrers`` 看不见它，引用计数里却有。
    这个数只拿来前后比：调用时临时多出来的那几份（实参、形参）每次都一样。
    """
    return sys.getrefcount(screen)


def _cursor_on_the_primary_screen(pet, monkeypatch) -> None:
    """让「鼠标在哪」固定答主屏幕正中：offscreen 平台只有这一块屏幕。"""
    center = QApplication.primaryScreen().geometry().center()
    monkeypatch.setattr(pet, "_cursor_pos", lambda: (center.x(), center.y()))


# ---------------------------------------------------------------- 整个应用
def test_no_window_asks_a_widget_for_its_screen(silent_app, qapp, home, monkeypatch):
    """冒烟流程加快捷键「叫它过来」，全程没有哪个窗口自己调 ``widget.screen()``。"""
    callers = []

    def tattletale(widget):
        callers.append(type(widget).__name__)
        return QApplication.primaryScreen()

    monkeypatch.setattr(QWidget, "screen", tattletale)
    pet = silent_app()
    _cursor_on_the_primary_screen(pet, monkeypatch)
    try:
        assert pet.run(smoke_ms=2500) == 0
        pet.come_to_cursor()
    finally:
        pet_window._GUARD_ERRORS.clear()
    assert callers == [], (
        f"这些窗口自己去问屏幕了：{sorted(set(callers))}。"
        "要用屏幕就 deskling.ui.screens.screen_of(窗口)，原因见这个文件开头。"
    )


def test_side_windows_do_not_adopt_the_screen(silent_app, qapp, home, monkeypatch):
    """每个小窗开一遍再关掉，屏幕的包装对象没有被任何窗口挂到名下。"""
    screen = QApplication.primaryScreen()
    before = _other_holders(screen)  # 一个应用窗口都还没建的时候
    pet = silent_app()
    _cursor_on_the_primary_screen(pet, monkeypatch)
    windows = (
        ("收藏册", pet.show_collection, lambda: pet._collection),
        ("衣柜", pet.show_wardrobe, lambda: pet._wardrobe),
        ("心意卡", pet.show_note_card, lambda: pet._note_card),
        ("隐私中心", pet.open_privacy, lambda: pet._privacy),
        ("陪伴卡", pet.show_companion_card, lambda: pet._card_dialog),
        ("设置", pet.open_settings, lambda: pet.settings),
    )
    for name, open_it, current in windows:
        open_it()
        window = current()
        window.show()  # 有的入口只建不显示：都让它真的出来一次
        holders = _other_holders(screen)
        window.grab()  # 画一遍：有的窗口是画的时候才问屏幕
        holders = max(holders, _other_holders(screen))
        window.close()
        assert holders == before, f"「{name}」把屏幕的包装对象挂到了自己名下"
    pet.come_to_cursor()
    assert _other_holders(screen) == before, (
        "快捷键「叫它过来」让桌宠窗口把屏幕的包装对象挂到了自己名下"
    )


# ---------------------------------------------------------------- 到这块屏幕来
def test_a_screen_is_named_after_what_the_system_calls_it(qapp):
    r"""菜单里一块屏幕叫什么：有名字就用名字，前面带序号；没名字、名字是设备路径
    （Windows 上是 \\.\DISPLAY1 这样的）、或者长得离谱，就是「屏幕 N」。"""
    from deskling.ui.screens import screen_label

    assert screen_label(SimpleNamespace(name="DELL U2723QE"), 2) == "2. DELL U2723QE"
    assert screen_label(SimpleNamespace(name=" 内置视网膜显示器 "), 1) == "1. 内置视网膜显示器"
    assert screen_label(SimpleNamespace(name=""), 2) == "屏幕 2"
    assert screen_label(SimpleNamespace(name=r"\\.\DISPLAY1"), 1) == "屏幕 1"
    assert screen_label(SimpleNamespace(name="很" * 41), 3) == "屏幕 3"
    assert screen_label(None, 3) == "屏幕 3"


def _plugged_out(*_args):
    r"""屏幕被拔掉之后，它留下的包装对象再被问就抛这个：PySide 说 C++ 那一半已经没了。"""
    raise RuntimeError("Internal C++ object (PySide6.QtGui.QScreen) already deleted.")


def test_naming_a_screen_puts_it_in_that_screen_s_bottom_corner(silent_app, qapp, monkeypatch):
    """右键菜单里点名一块屏：它落在那块屏的右下角。没点名（只有一块屏、或者按了
    「叫它过来」）就是鼠标所在的那一块、鼠标的正下方。点名的那块屏刚好被拔了，
    退回去，到鼠标所在的那一块。"""
    pet = silent_app()
    rect = QApplication.primaryScreen().availableGeometry()
    try:
        pet.window.go_to_screen(QApplication.primaryScreen())
        assert (pet.sim.x, pet.sim.y) == (rect.right() - 40, rect.bottom() + 1)

        center = rect.center()
        monkeypatch.setattr(
            pet_window, "QCursor", SimpleNamespace(pos=lambda: QPoint(center.x(), center.y()))
        )
        pet.window.come_to_cursor_screen()
        assert (pet.sim.x, pet.sim.y) == (center.x(), rect.bottom() + 1)

        pet.window.go_to_screen(QApplication.primaryScreen())  # 先让它离开鼠标的正下方
        assert (pet.sim.x, pet.sim.y) == (rect.right() - 40, rect.bottom() + 1)
        pet.window.go_to_screen(SimpleNamespace(availableGeometry=_plugged_out))
        assert (pet.sim.x, pet.sim.y) == (center.x(), rect.bottom() + 1)
    finally:
        pet_window._GUARD_ERRORS.clear()


# ---------------------------------------------------------------- screen_of
def test_screen_of_is_the_screen_the_window_is_on(qtbot):
    """和 Qt 自己的答案一致：窗口在屏幕里、跨在屏幕边上、整个在屏幕外、还没显示过，
    以及一个子控件。"""
    cases = {
        "屏幕里": (QPoint(100, 100), (200, 200)),
        "跨在右下角": (QPoint(700, 700), (200, 200)),
        "整个在屏幕外": (QPoint(9000, 9000), (120, 80)),
        "比屏幕还大": (QPoint(-1000, -1000), (3000, 3000)),
    }
    for label, (top_left, size) in cases.items():
        window = QDialog()
        window.move(top_left)
        window.resize(*size)
        assert screen_of(window) is QApplication.primaryScreen(), f"{label}，还没显示"
        window.show()
        qtbot.waitExposed(window)
        assert screen_of(window) is window.screen(), f"{label}，显示之后"
        child = QWidget(window)
        child.show()
        assert screen_of(child) is screen_of(window), f"{label}，子控件"
        window.close()

    assert screen_of(None) is QApplication.primaryScreen(), "没有窗口就是主屏幕"
