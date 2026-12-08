"""配角窗口：从左边滑进来、停到该停的地方、头顶冒气泡、退场；减弱动态时直接到位；
藏着的时候不留定时器；出错不外抛。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QRect, Qt

from deskling.ui import npc_window
from deskling.ui.npc_window import NpcWindow

SCREEN = QRect(0, 0, 1280, 800)
GROUND = 600


@pytest.fixture(autouse=True)
def no_guard_errors():
    """每个测试里都不该有被防护接住的异常（专门测防护的那个除外，它自己清空）。"""
    npc_window._GUARD_ERRORS.clear()
    yield
    assert npc_window.guard_errors() == []


def make(qtbot, reduced=False, **kwargs):
    w = NpcWindow(reduced_motion=lambda: reduced, **kwargs)
    qtbot.addWidget(w)
    return w


def arrive(w):
    w.advance_for_test(1700)  # 滑入要 1.6 秒


def test_enter_slides_in_from_off_screen_and_stops_at_the_left_edge(qtbot):
    w = make(qtbot)
    arrived = []
    w.entered.connect(lambda: arrived.append(True))
    assert not w.on_stage and not w.isVisible() and not w.animating

    w.enter(SCREEN, GROUND)
    assert w.on_stage and w.isVisible()
    assert not arrived  # 还在滑
    start_x = w.x()
    assert start_x < SCREEN.left()  # 从屏幕左缘外开始
    assert w.feet_pos().y() == GROUND  # 高度从一开始就是对的

    w.advance_for_test(800)  # 滑到一半：在起点和终点之间
    assert not arrived
    assert start_x < w.x() < SCREEN.left()

    arrive(w)
    assert arrived == [True]  # 只发一次
    assert w.on_stage
    assert w.x() == SCREEN.left()
    feet = w.feet_pos()
    assert feet.y() == GROUND
    # 蜗牛的左边离屏幕左沿 8 像素左右：脚底中点 = 窗口左边 + 40
    assert SCREEN.left() + 36 <= feet.x() <= SCREEN.left() + 44
    assert w.geometry().right() < SCREEN.right()  # 没有气泡时窗口很窄


def test_sliding_in_takes_about_1_6_seconds(qtbot):
    w = make(qtbot)
    arrived = []
    w.entered.connect(lambda: arrived.append(True))
    w.enter(SCREEN, GROUND)
    w.advance_for_test(1000)
    assert not arrived and w.x() < SCREEN.left()
    w.advance_for_test(500)  # 1.5 秒：还差最后几个像素
    assert not arrived
    w.advance_for_test(200)  # 一共 1.7 秒
    assert arrived == [True]
    assert w.x() == SCREEN.left()


def test_say_shows_a_bubble_above_the_head_that_goes_away_by_itself(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    arrive(w)
    w.say("信来啦。")
    assert w.bubble_showing
    assert w.bubble_text == "信来啦。"
    assert w.isVisible()
    # 气泡完整落在屏幕里：窗口在屏幕内，气泡的尾巴指着帽子顶
    assert SCREEN.contains(w.geometry())
    assert w._bubble[1] >= 6  # 气泡左边不贴着屏幕边
    assert w._bubble[1] + w._bubble[3] <= w.width()
    assert w.x() == SCREEN.left()  # 说了话窗口也不往左挪

    # 时长 max(1.6, 0.16 × 4 + 1.2) = 1.84 秒，再加 0.14 秒淡出
    w.advance_for_test(1000)
    assert w.bubble_showing
    w.advance_for_test(700)  # 1.7 秒
    assert w.bubble_showing
    w.advance_for_test(500)  # 2.2 秒
    assert not w.bubble_showing and w.bubble_text == ""
    assert w.on_stage  # 说完还站在台上


def test_long_line_is_cut_to_three_lines_and_stays_on_screen(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    arrive(w)
    # 句子要长到在任何常见字体的度量下都远远超过三行：不同平台的字体宽窄不一，
    # 卡在阈值边缘的句子有的放得下、有的放不下，省略号就不一定出现了
    long = (
        "这是一句很长很长的话，反反复复说了好多好多遍，用来看看气泡会不会换成三行以内，"
        "并且完整地落在屏幕里面，不会有一半跑到屏幕外面去。再多写几句，让它无论在哪种"
        "字体度量下都远远超过三行能放下的字数，谁也别想刚好卡在门槛上。"
    )
    w.say(long)
    text = w.bubble_text
    assert text.endswith("…") and len(text) < len(long)
    _, _, _, bw, bh, _ = w._bubble
    assert bw <= 6 + 230 + 22 + 1  # 不比一行 230 宽的字加内边距更宽
    assert bh <= 12 + 3 * 20  # 三行以内
    assert SCREEN.contains(w.geometry())

    # 换一句话：新气泡替换旧的，时长从头算
    w.say("好。")
    assert w.bubble_text == "好。"
    assert w.width() < bw + 6 + 22  # 窗口跟着气泡变窄


def test_bubble_stays_inside_a_narrow_screen(qtbot):
    w = make(qtbot)
    narrow = QRect(200, 100, 260, 500)
    w.enter(narrow, 500)
    arrive(w)
    w.say("屏幕很窄的时候气泡也不能伸出去，要 wrap 成好几行才放得下。")
    assert w.bubble_showing
    assert narrow.contains(w.geometry())
    assert w.x() == narrow.left()


def test_say_while_still_sliding_is_spoken_on_arrival(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    w.say("到了。")
    assert w.bubble_text == ""  # 还没到位，先不说
    arrive(w)
    assert w.bubble_text == "到了。"


def test_leave_slides_out_and_hides_then_no_timer_runs(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    arrive(w)
    w.say("走了。")
    w.leave()
    assert not w.on_stage
    assert w.bubble_text == ""
    assert w.isVisible()  # 还在滑出去
    w.advance_for_test(500)
    assert w.isVisible() and w.x() < SCREEN.left()
    w.advance_for_test(600)  # 一共 1.1 秒，比 1.0 秒的退场长
    assert not w.isVisible()
    assert not w.on_stage
    assert not w.animating  # 藏起来以后不留定时器空转
    w.advance_for_test(5000)
    assert not w.animating


def test_hide_now_hides_immediately(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    w.say("话说到一半")
    w.hide_now()
    assert not w.isVisible() and not w.on_stage and not w.animating
    assert w.bubble_text == ""
    # 再次上场是全新的一遍：不带着上次的台词，照样发 entered
    arrived = []
    w.entered.connect(lambda: arrived.append(True))
    w.enter(SCREEN, GROUND)
    arrive(w)
    assert arrived == [True]
    assert w.bubble_text == ""


def test_reduced_motion_skips_the_slide_and_the_fade(qtbot):
    w = make(qtbot, reduced=True)
    arrived = []
    w.entered.connect(lambda: arrived.append(True))
    w.enter(SCREEN, GROUND)
    assert arrived == [True]  # 立刻到位，不再等 1.6 秒
    assert w.x() == SCREEN.left() and w.feet_pos().y() == GROUND
    assert not w.animating  # 也不做呼吸
    w.say("不淡入。")
    assert w.bubble_showing
    w.advance_for_test(1000)
    assert w.bubble_showing
    w.advance_for_test(1000)  # 1.84 秒后（没有淡出的那 0.14 秒）
    assert not w.bubble_showing
    assert not w.animating  # 气泡收了以后连那个单发的定时器也不留
    w.leave()
    assert not w.isVisible()  # 不滑，直接藏


def test_sway_keeps_it_alive_until_focus_mode_turns_it_off(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    assert w.animating  # 滑动中
    arrive(w)
    assert w.animating  # 站着也在慢慢呼吸
    w.set_sway(False)  # 专注模式：不摆，定时器也停
    assert not w.animating
    w.set_sway(True)
    assert w.animating
    w.set_sway(False)
    w.say("专注时说话。")
    w.advance_for_test(3000)
    assert not w.bubble_showing and not w.animating


def test_entering_again_while_on_stage_only_realigns(qtbot):
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    arrive(w)
    count = []
    w.entered.connect(lambda: count.append(1))
    w.enter(SCREEN, 520)  # 屏幕可用区域变了
    assert w.feet_pos().y() == 520
    assert w.x() == SCREEN.left()
    assert count == []  # 不重新滑一遍、不再发 entered


def test_bad_arguments_do_nothing(qtbot):
    w = make(qtbot)
    w.enter(None, 10)
    w.enter(QRect(), 10)
    assert not w.on_stage
    w.say("没人听。")  # 没上场：忽略
    assert w.bubble_text == ""
    w.enter(SCREEN, GROUND)
    w.say(None)
    w.say("   ")
    arrive(w)
    assert w.bubble_text == ""
    w.leave()
    w.leave()  # 重复调用没事


def test_carrying_letter_can_be_switched(qtbot):
    w = make(qtbot, carrying="letter")
    assert w.carrying == "letter"
    w.carrying = "banana"
    assert w.carrying is None
    w.carrying = "letter"
    assert w.carrying == "letter"


def test_window_is_frameless_on_top_and_click_through(qtbot):
    w = make(qtbot)
    flags = w.windowFlags()
    assert flags & Qt.FramelessWindowHint
    assert flags & Qt.WindowStaysOnTopHint
    assert flags & Qt.WindowTransparentForInput
    assert w.testAttribute(Qt.WA_TranslucentBackground)
    assert w.testAttribute(Qt.WA_ShowWithoutActivating)


def test_paint_errors_are_contained(qtbot, monkeypatch):
    def boom(_p, _cx, _gy, _phase, carrying=None):
        raise RuntimeError("画不出来")

    monkeypatch.setattr(npc_window, "draw_snail", boom)
    w = make(qtbot)
    w.enter(SCREEN, GROUND)
    arrive(w)
    w.grab()  # 不抛
    errors = npc_window.guard_errors()
    assert errors and errors[0][0] == "paintEvent"
    assert "画不出来" in errors[0][1]
    npc_window._GUARD_ERRORS.clear()

    def boom_enter(_self):
        raise RuntimeError("进不来")

    monkeypatch.setattr(NpcWindow, "_relayout", boom_enter)
    w.enter(SCREEN, GROUND)  # 公开方法也不抛
    assert npc_window.guard_errors()[0][0] == "enter"
    # 先把补丁撤掉、再停掉定时器，否则后面还会再画、再记
    monkeypatch.undo()
    w.hide_now()
    npc_window._GUARD_ERRORS.clear()
