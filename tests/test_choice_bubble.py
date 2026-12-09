"""选项气泡：几个药丸压在桌宠窗口下沿上，点了发 chosen、摆到点发 dismissed，点别处不收，
cancel 不发信号；不伸出屏幕；减弱动态时不淡入；出错不外抛。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QWidget

from deskling import platform
from deskling.ui import choice_bubble
from deskling.ui.choice_bubble import PILL_MAX_W, PILL_MIN_W, SCREEN_GAP, ChoiceBubble

SCREEN = QRect(0, 0, 1280, 800)
# 文案要短：选项药丸有宽度上限，界面字号是点数、在不同 DPI 的机器上像素宽度
# 不一样，四个字在有的机器上会顶到上限被省略号截掉（长文案的截断有专门的测试）
OPTIONS = [("write", "留着"), ("star", "折星")]


@pytest.fixture(autouse=True)
def no_guard_errors():
    choice_bubble._GUARD_ERRORS.clear()
    yield
    assert choice_bubble.guard_errors() == []


def make(qtbot, clock, reduced=False, **kwargs):
    w = ChoiceBubble(timeout_sec=5.0, reduced_motion=lambda: reduced, clock=clock, **kwargs)
    qtbot.addWidget(w)
    return w


def test_offer_shows_two_pills_centered_on_the_anchor(qtbot, clock):
    w = make(qtbot, clock)
    anchor = QPoint(400, 600)  # 桌宠窗口底边中点
    w.offer(anchor, OPTIONS, screen_rect=SCREEN)
    assert w.showing and w.isVisible()
    assert w.option_ids == ("write", "star")
    assert w.option_texts == ("留着", "折星")
    assert [b.text() for b in w.buttons] == ["留着", "折星"]
    # 横向居中在锚点上，高度中线压在桌宠窗口下沿
    assert abs(w.geometry().center().x() - anchor.x()) <= 1
    assert abs(w.geometry().center().y() - anchor.y()) <= 1
    assert w.height() < 50  # 很矮的一条，不挡住桌宠
    # 两个药丸一样宽
    first, second = w.buttons
    assert first.width() == second.width() >= PILL_MIN_W


def test_one_option_makes_one_pill_and_extras_are_dropped(qtbot, clock):
    w = make(qtbot, clock)
    w.offer(QPoint(400, 600), [("only", "好")], screen_rect=SCREEN)
    assert w.option_ids == ("only",)
    assert len(w.buttons) == 1
    assert w.buttons[0].width() == PILL_MIN_W

    # 灯谜是三选一：三个都留；再多的丢掉
    w.offer(
        QPoint(400, 600),
        [("0", "咖啡"), ("1", "熬夜"), ("2", "鼠标"), ("3", "多的")],
        screen_rect=SCREEN,
    )
    assert w.option_ids == ("0", "1", "2")
    assert [b.text() for b in w.buttons] == ["咖啡", "熬夜", "鼠标"]
    assert len({b.width() for b in w.buttons}) == 1, "三个药丸一样宽"
    assert abs(w.geometry().center().x() - 400) <= 1, "还是居中压在它脚下"
    assert w.geometry().right() <= SCREEN.right(), "不伸出屏幕"

    picked = []
    w.chosen.connect(picked.append)
    qtbot.mouseClick(w.buttons[2], Qt.LeftButton)
    assert picked == ["2"] and not w.showing, "点第三个，报的是第三个的 id"


def test_long_label_is_elided_and_pills_have_a_cap(qtbot, clock):
    w = make(qtbot, clock)
    long = "这是一个特别特别长的选项文案，会被省略号截掉的那种"
    w.offer(QPoint(400, 600), [("a", "好"), ("b", long)], screen_rect=SCREEN)
    first, second = w.buttons
    assert first.width() == second.width() == PILL_MAX_W
    assert second.text().endswith("…") and second.text() != long
    assert w.option_texts == ("好", long)  # 原文留着


def test_pills_stay_inside_the_screen(qtbot, clock):
    w = make(qtbot, clock)
    w.offer(QPoint(0, 0), OPTIONS, screen_rect=SCREEN)  # 桌宠贴着左上角
    assert w.geometry().left() >= SCREEN.left() + SCREEN_GAP
    assert w.geometry().top() >= SCREEN.top() + SCREEN_GAP
    w.offer(QPoint(1280, 800), OPTIONS, screen_rect=SCREEN)  # 贴着右下角
    assert w.geometry().right() <= SCREEN.right() - SCREEN_GAP
    assert w.geometry().bottom() <= SCREEN.bottom() - SCREEN_GAP


def test_clicking_a_pill_emits_chosen_and_closes(qtbot, clock):
    w = make(qtbot, clock)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    with qtbot.waitSignal(w.chosen, raising=True) as blocker:
        qtbot.mouseClick(w.buttons[1], Qt.LeftButton)
    assert blocker.args == ["star"]
    assert not w.showing and not w.isVisible()
    # 关了以后点按钮也不再发信号
    w.buttons[0].click()
    assert not w.showing


def test_first_pill_reports_its_own_id(qtbot, clock):
    w = make(qtbot, clock)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    with qtbot.waitSignal(w.chosen, raising=True) as blocker:
        qtbot.mouseClick(w.buttons[0], Qt.LeftButton)
    assert blocker.args == ["write"]


def test_timeout_emits_dismissed(qtbot, clock):
    w = make(qtbot, clock)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    assert 4.0 < w.remaining_sec() <= 5.0
    w.advance_for_test(3000)
    assert w.showing
    w.advance_for_test(2100)  # 一共 5.1 秒
    assert not w.showing and not w.isVisible()
    w.advance_for_test(1000)  # 不会重复发
    assert w.option_ids == ()


def test_cancel_closes_without_any_signal(qtbot, clock):
    w = make(qtbot, clock)
    chosen, dismissed = [], []
    w.chosen.connect(chosen.append)
    w.dismissed.connect(lambda: dismissed.append(1))
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    w.cancel()
    assert not w.showing and not w.isVisible()
    w.advance_for_test(10_000)
    w.buttons[0].click()
    assert chosen == [] and dismissed == []


def test_clicking_another_window_leaves_the_choices_alone(qtbot, clock):
    """你在别的窗口里点来点去（干活），不该等于「不选了」：药丸留着，想好了再点。"""
    w = make(qtbot, clock)
    other = QWidget(None, Qt.FramelessWindowHint | Qt.Window)
    other.resize(80, 60)
    other.show()
    qtbot.addWidget(other)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    dismissed = []
    w.dismissed.connect(lambda: dismissed.append(1))
    pressed = []
    other.mousePressEvent = lambda _e: pressed.append(1)
    qtbot.mouseClick(other, Qt.LeftButton)
    qtbot.mouseClick(other, Qt.LeftButton)
    assert pressed == [1, 1]  # 别的窗口照样收到这些点击
    assert w.showing and dismissed == []
    # 点在自己的窗口里（药丸以外的留白上）也不算什么
    qtbot.mouseClick(w, Qt.LeftButton, pos=QPoint(2, 2))
    assert w.showing
    chosen = []
    w.chosen.connect(chosen.append)
    qtbot.mouseClick(w.buttons[1], Qt.LeftButton)
    assert chosen == ["star"] and not w.showing


def test_offering_again_replaces_the_group_quietly(qtbot, clock):
    w = make(qtbot, clock)
    dismissed = []
    w.dismissed.connect(lambda: dismissed.append(1))
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    w.offer(QPoint(400, 600), [("x", "一"), ("y", "二")], screen_rect=SCREEN)
    assert w.option_ids == ("x", "y")
    assert w.showing
    assert dismissed == []
    w.offer(QPoint(400, 600), [], screen_rect=SCREEN)  # 空的：只剩收起
    assert not w.showing
    w.offer(QPoint(400, 600), [("a", "一")])  # 不给屏幕范围也行
    assert w.showing


def test_reduced_motion_skips_the_fade(qtbot, clock):
    w = make(qtbot, clock, reduced=True)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    assert w.windowOpacity() == 1.0
    assert not w._fade.isActive()

    v = make(qtbot, clock)
    v.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    assert v.windowOpacity() < 0.2  # 从几乎透明开始
    v.advance_for_test(200)
    assert v.windowOpacity() == 1.0
    assert not v._fade.isActive()


def test_window_is_frameless_and_on_top(qtbot, clock):
    w = make(qtbot, clock)
    assert w.windowFlags() & Qt.FramelessWindowHint
    assert w.windowFlags() & Qt.WindowStaysOnTopHint
    assert w.testAttribute(Qt.WA_TranslucentBackground)
    assert w.testAttribute(Qt.WA_ShowWithoutActivating)


def test_errors_inside_qt_callbacks_are_contained(qtbot, clock, monkeypatch):
    def boom(_widget):
        raise RuntimeError("调校失败")

    monkeypatch.setattr(platform, "tune_window", boom)
    w = make(qtbot, clock)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)  # 不抛
    errors = choice_bubble.guard_errors()
    assert errors and errors[0][0] == "offer"
    monkeypatch.undo()
    # 画的时候出错也一样接住
    monkeypatch.setattr(w, "_buttons", None)
    w.grab()
    assert [name for name, _ in choice_bubble.guard_errors()][-1] == "paintEvent"
    w.cancel()
    choice_bubble._GUARD_ERRORS.clear()


# 从窄到宽的字母，一句一句往后加一个：真宽度的小数部分什么都碰得到
LADDER = "iljfrtxyzceahvksunmwgo"


def test_a_label_that_fits_is_not_cut_by_rounding(qtbot, clock):
    """药丸按这一组里最宽的一句定宽度，再按这个宽度裁字。真宽度带着小数：四舍五入成整数，
    有时比真宽度还窄不到一个像素，而裁字一点不让——真宽度 72.16 的「I think so」就被裁成了
    「I think …」。放得下的字必须一个不少。只在字宽带小数的字体上量得出来，量不出来就跳过。"""
    w = make(qtbot, clock)
    w.offer(QPoint(400, 600), OPTIONS, screen_rect=SCREEN)
    metrics = QFontMetricsF(w.buttons[0].font())
    pad = 2 * choice_bubble.scaled(choice_bubble.PILL_PAD_X) + 2
    cap = choice_bubble.scaled(PILL_MAX_W) - pad
    floor = choice_bubble.scaled(PILL_MIN_W) - pad
    rounded_down = []
    for end in range(1, len(LADDER) + 1):
        label = LADDER[:end]
        width = metrics.horizontalAdvance(label)
        if floor < width <= cap and round(width) < width:
            rounded_down.append(label)
    if not rounded_down:
        pytest.skip("这台机器上的字宽都是整数像素，量不出这个毛病")
    for label in rounded_down:
        w.offer(QPoint(400, 600), [("a", label)], screen_rect=SCREEN)
        shown = w.buttons[0].text()
        assert shown == label, f"「{label}」放得下，却被省略成「{shown}」"
    assert w.showing
