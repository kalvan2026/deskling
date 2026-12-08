"""睡着以后头顶的梦泡怎么接到窗口上：睡实多久才问、放多久、一觉不重复、两个梦之间隔着一段、
气泡优先、醒来就散；梦散了以后 Zzz 慢慢浮回来。读屏软件嘴里的名字和那句话也在这里。

挑哪个梦（``render/dream.py``）和动效曲线（``render/motion.py``）各有各的测试；
这里只看窗口什么时候问、问了几次、画没画、画在哪。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from test_stage_wiring import STEP, Stage, _at

from deskling.layout import BUBBLE_AREA, PAD, SW
from deskling.render.dream import DREAM_MARGIN, DREAM_W, PEN_PX, Dream, draw_dream, dream_rect
from deskling.render.motion import DREAM_FADE_MIN, DREAM_IN_SEC, DREAM_POP_SCALE
from deskling.ui import pet_window
from deskling.ui.pet_window import (
    DREAM_CENTER,
    DREAM_FADE_SEC,
    DREAM_GAP_SEC,
    DREAM_SEC,
    DREAM_WAIT_SEC,
    PetWindow,
)


class Dreamer:
    """外面替它挑梦的那一处的替身：记下每次问的时候已经梦过什么，按顺序给答案。"""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asks = []

    def __call__(self, used):
        self.asks.append(tuple(used))
        return self.answers.pop(0) if self.answers else None


def paint(win: PetWindow) -> QImage:
    """把窗口此刻的样子画到一张图上（和屏幕上看到的是同一套画法）。"""
    image = QImage(win.width(), win.height(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    try:
        win._paint(p)
    finally:
        p.end()
    return image


def asleep(qtbot, dreamer):
    """一只睡下去的桌宠，和它的舞台。"""
    stage = Stage(qtbot, now=_at(3, 1), dream_for=dreamer)
    stage.win.sim.manual_sleep(stage.clk())
    return stage


def first_dream(stage, dreamer):
    """跑到第一个梦冒出来为止，返回它是哪一刻冒出来的。"""
    stage.until(lambda: stage.win._dream is not None)
    assert dreamer.asks == [()]
    return stage.win._dream[1]


@pytest.fixture(autouse=True)
def no_guard_errors():
    pet_window._GUARD_ERRORS.clear()
    yield
    assert pet_window.guard_errors() == []


# ---------------------------------------------------------------- 什么时候问
def test_it_asks_only_once_the_pet_is_sound_asleep(qtbot):
    dreamer = Dreamer(Dream("pomodoro"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    stage.run(DREAM_WAIT_SEC - 1.0)
    assert dreamer.asks == [] and win._dream is None  # 刚睡下：先睡实
    stage.run(1.5)
    assert dreamer.asks == [()]  # 睡实了才问，问的是「这一觉梦过什么」
    dream, since, until = win._dream
    assert dream.kind == "pomodoro" and until - since == pytest.approx(DREAM_SEC)

    stage.run(DREAM_SEC + 0.5)
    assert win._dream is None  # 放完就散


def test_a_bubble_on_its_head_comes_first(qtbot):
    dreamer = Dreamer(Dream("chat"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    stage.run(DREAM_WAIT_SEC - 1.0)
    win.say("呼……")
    win.bubble_until = stage.clk() + 5.0
    stage.run(3.0)  # 早过了睡实的时间，可头顶那句话还在
    assert dreamer.asks == [] and win._dream is None
    stage.run(3.0)  # 话音落了
    assert dreamer.asks == [()] and win._dream is not None


def test_dreams_in_one_sleep_are_different_and_spaced_out(qtbot):
    dreamer = Dreamer(Dream("pomodoro"), Dream("chat"), Dream("pat"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    first_dream(stage, dreamer)
    assert win._dream_used == ("pomodoro",)
    stage.run(DREAM_SEC + 1.0)  # 第一个梦放完了
    ended = win._dream_ended
    assert win._dream is None
    stage.run(DREAM_GAP_SEC - 5.0)
    assert dreamer.asks == [()]  # 两个梦之间隔着一段，不是一茬接一茬
    stage.until(lambda: len(dreamer.asks) == 2, limit=10.0)
    assert dreamer.asks == [(), ("pomodoro",)]  # 问的时候带着这一觉已经梦过的
    assert DREAM_GAP_SEC - STEP <= win._dream[1] - ended < DREAM_GAP_SEC + STEP
    assert win._dream[0].kind == "chat" and win._dream_used == ("pomodoro", "chat")


def test_waking_up_ends_the_dream_and_the_next_sleep_starts_over(qtbot):
    dreamer = Dreamer(Dream("pomodoro"), Dream("chat"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    first_dream(stage, dreamer)
    assert win.sim.pat(66, 120, stage.clk()) and win.sim.state == "idle"  # 摸醒
    stage.run(STEP)
    assert win._dream is None and win._sleep_since is None
    stage.run(DREAM_GAP_SEC + 5.0)
    assert dreamer.asks == [()]  # 醒着的时候不问

    win.sim.manual_sleep(stage.clk())
    stage.until(lambda: win._dream is not None, limit=DREAM_WAIT_SEC + DREAM_GAP_SEC)
    assert dreamer.asks == [(), ()]  # 新的一觉：从零开始
    assert win._dream[0].kind == "chat" and win._dream_used == ("chat",)


def test_nothing_to_dream_is_asked_again_after_a_while(qtbot):
    dreamer = Dreamer(None, Dream("feed"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    stage.until(lambda: dreamer.asks, limit=DREAM_WAIT_SEC + 5.0)
    assert dreamer.asks == [()] and win._dream is None  # 今天没什么可梦的：只是睡着
    asked = stage.clk()
    stage.run(DREAM_GAP_SEC - 5.0)
    assert dreamer.asks == [()]  # 不用每一拍都问
    stage.until(lambda: len(dreamer.asks) == 2, limit=10.0)
    assert stage.clk() - asked >= DREAM_GAP_SEC - STEP  # 隔够一段才再问一次
    assert dreamer.asks == [(), ()] and win._dream is not None


def test_without_a_dream_picker_it_just_sleeps(qtbot):
    stage = Stage(qtbot, now=_at(3, 1))
    stage.win.sim.manual_sleep(stage.clk())
    stage.run(DREAM_WAIT_SEC + DREAM_GAP_SEC)
    assert stage.win._dream is None


def test_a_broken_dream_picker_is_asked_only_once(qtbot):
    calls = []

    def broken(used):
        calls.append(used)
        raise RuntimeError("挑不出来")

    stage = Stage(qtbot, now=_at(3, 1), dream_for=broken)
    win = stage.win
    win.sim.manual_sleep(stage.clk())
    stage.run(DREAM_WAIT_SEC + DREAM_GAP_SEC + 5.0)
    assert win._dream is None and win._dream_for is None and len(calls) == 1
    # 梦是锦上添花：问不出来，这一次运行里就只是睡着，别的照常


# ---------------------------------------------------------------- 画出来
def test_the_dream_sits_above_its_head_exactly_where_it_is_drawn_alone(qtbot):
    dreamer = Dreamer(Dream("fetch"))
    stage = asleep(qtbot, dreamer)
    win = stage.win
    first_dream(stage, dreamer)
    stage.run(DREAM_IN_SEC + 0.3)  # 正放着的中间那一段：不缩放、不透明，和单独画出来的一模一样

    shown = paint(win)
    cx, cy = DREAM_CENTER[0], DREAM_CENTER[1] + win._bubble_extra
    alone = QImage(win.width(), win.height(), QImage.Format.Format_ARGB32_Premultiplied)
    alone.fill(Qt.GlobalColor.transparent)
    p = QPainter(alone)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_dream(p, cx, cy, stage.clk(), Dream("fetch"))
    p.end()
    box = dream_rect(cx, cy, 1.0).toAlignedRect()
    # 泡在头顶正中、贴着气泡区的下沿，盖不到它的耳朵
    assert box.left() >= 0 and box.right() <= win.width()
    assert box.top() >= 0
    assert box.bottom() - DREAM_MARGIN - 0.7 <= BUBBLE_AREA + win._bubble_extra
    assert box.center().x() == pytest.approx(PAD + SW // 2, abs=1.0)
    assert shown.copy(box) == alone.copy(box)


def test_while_it_is_talking_nothing_else_sits_on_its_head(monkeypatch, qtbot):
    drawn = []
    monkeypatch.setattr(pet_window, "draw_dream", lambda *a, **k: drawn.append("dream"))
    monkeypatch.setattr(pet_window, "draw_floats", lambda *a, **k: drawn.append("zzz"))
    dreamer = Dreamer(Dream("chat"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    paint(win)
    assert drawn == ["zzz"]  # 还没做梦：照旧是 Zzz
    first_dream(stage, dreamer)
    paint(win)
    assert drawn == ["zzz", "dream"]  # 做梦的那几秒，Zzz 换成梦泡
    win.say("……")  # 睡着的时候说了句梦话
    paint(win)
    assert drawn == ["zzz", "dream"] and win._dream is not None  # 头顶让给气泡：梦泡和 Zzz 都不画
    stage.run(2.0)  # 话音落了
    paint(win)
    assert drawn == ["zzz", "dream", "dream"]  # 梦接着放，没有从头来过


def test_after_a_dream_the_zzz_come_back_gently(monkeypatch, qtbot):
    opacity = []
    real = pet_window.draw_floats

    def spy(p, *args, **kwargs):
        opacity.append(p.opacity())
        real(p, *args, **kwargs)

    monkeypatch.setattr(pet_window, "draw_floats", spy)
    dreamer = Dreamer(Dream("night"))
    stage = asleep(qtbot, dreamer)
    win = stage.win

    paint(win)
    assert opacity == [1.0]
    started = first_dream(stage, dreamer)
    paint(win)
    assert opacity == [1.0]  # 做梦的时候不画 Zzz
    stage.run(started + DREAM_SEC + 0.2 - stage.clk())  # 梦刚散掉
    assert win._dream is None
    paint(win)
    back = (stage.clk() - win._dream_ended) / DREAM_FADE_SEC
    assert 0.0 < back < 1.0 and opacity[1] == pytest.approx(back)
    stage.run(DREAM_FADE_SEC)
    paint(win)
    assert opacity[2] == 1.0


class DreamSpy:
    """记下每次画梦泡时画笔的不透明度、缩放、位置，和有没有按「减弱动态」画。"""

    def __init__(self, monkeypatch):
        self.seen = []
        real = pet_window.draw_dream

        def spy(p, x, y, now, dream, reduced_motion=False):
            self.seen.append((p.opacity(), p.transform().m11(), x, y, reduced_motion))
            real(p, x, y, now, dream, reduced_motion=reduced_motion)

        monkeypatch.setattr(pet_window, "draw_dream", spy)

    @property
    def last(self):
        return self.seen[-1]


def test_the_dream_grows_in_around_its_own_centre_and_shrinks_out_the_same_way(monkeypatch, qtbot):
    spy = DreamSpy(monkeypatch)
    dreamer = Dreamer(Dream("night"))
    stage = asleep(qtbot, dreamer)
    win = stage.win
    cx, cy = DREAM_CENTER

    first_dream(stage, dreamer)
    paint(win)  # 刚冒出来的那一下
    assert spy.last[:2] == pytest.approx((DREAM_FADE_MIN, DREAM_POP_SCALE))
    assert spy.last[2:] == (cx, cy, False)
    stage.run(DREAM_IN_SEC + 0.3)
    paint(win)
    assert spy.last == (1.0, 1.0, cx, cy, False)
    stage.run(DREAM_SEC - DREAM_IN_SEC - 0.8)  # 快散了
    paint(win)
    assert 0.0 < spy.last[0] < 1.0
    assert DREAM_POP_SCALE <= spy.last[1] < 1.0  # 缩回它冒出来时的大小
    assert spy.last[2:] == (cx, cy, False)


def test_reduced_motion_fades_the_dream_without_growing_it(monkeypatch, qtbot):
    monkeypatch.setattr(pet_window.platform, "reduce_motion_enabled", lambda: True)
    spy = DreamSpy(monkeypatch)
    dreamer = Dreamer(Dream("night"))
    stage = asleep(qtbot, dreamer)
    win = stage.win
    win.refresh_motion_pref()
    cx, cy = DREAM_CENTER

    first_dream(stage, dreamer)
    paint(win)  # 刚冒出来的那一下
    assert spy.last[:2] == pytest.approx((DREAM_FADE_MIN, 1.0))  # 只淡入，不长大
    assert spy.last[2:] == (cx, cy, True)
    stage.run(DREAM_IN_SEC + 0.3)
    paint(win)
    assert spy.last == (1.0, 1.0, cx, cy, True)
    stage.run(DREAM_SEC - DREAM_IN_SEC - 0.8)  # 快散了
    paint(win)
    assert 0.0 < spy.last[0] < 1.0 and spy.last[1] == 1.0  # 只淡出，不缩小
    assert spy.last[2:] == (cx, cy, True)


def test_a_large_text_size_pushes_the_dream_up_along_with_the_bubble_area(qtbot):
    from deskling.ui import fonts

    dreamer = Dreamer(Dream("pat"))
    stage = asleep(qtbot, dreamer)
    win = stage.win
    before = text_size_name(fonts.text_factor())
    try:
        fonts.set_text_size("l")
        win.apply_appearance()
        extra = win._bubble_extra
        assert extra > 0
        seen = []
        monkey = pytest.MonkeyPatch()
        monkey.setattr(pet_window, "draw_dream", lambda p, x, y, *a, **k: seen.append((x, y)))
        try:
            first_dream(stage, dreamer)
            paint(win)
        finally:
            monkey.undo()
        assert seen == [(DREAM_CENTER[0], DREAM_CENTER[1] + extra)]
    finally:
        fonts.set_text_size(before)
        win.apply_appearance()


def text_size_name(factor: float) -> str:
    """这一档字号叫什么（换回去用）。"""
    from deskling.ui import fonts

    for name, value in fonts.TEXT_SCALES.items():
        if value == factor:
            return name
    return fonts.DEFAULT_TEXT_SIZE


def test_the_dream_stays_inside_the_window(qtbot):
    """泡 76 宽，连描边和留边一共 81.4：窗口 186 宽，贴着屏幕左右边也整个在窗口里。"""
    dreamer = Dreamer(Dream("echo"))
    stage = asleep(qtbot, dreamer)
    win = stage.win
    first_dream(stage, dreamer)
    box = dream_rect(DREAM_CENTER[0], DREAM_CENTER[1] + win._bubble_extra, 1.0)
    assert box.width() == pytest.approx(DREAM_W + 2 * (DREAM_MARGIN + PEN_PX / 2))
    assert box.left() >= 0 and box.right() <= SW + 2 * PAD
    assert box.top() >= 0


# ---------------------------------------------------------------- 读屏软件
def test_screen_readers_get_its_name_and_whatever_it_is_saying(qtbot):
    stage = Stage(qtbot, now=_at(3, 1))
    win = stage.win
    assert win.accessibleName() == "奶油猫妹妹"
    assert win.accessibleDescription() == "奶油猫妹妹在屏幕边上，右键有菜单"

    win.sim.speak("今天也要慢慢来")
    stage.run(STEP)
    assert win.accessibleDescription() == "今天也要慢慢来"  # 读屏软件念的就是这句话

    stage.run(5.0)
    paint(win)
    assert win.accessibleDescription() == "奶油猫妹妹在屏幕边上，右键有菜单"  # 说完了

    win.sim.set_character("duck")
    stage.run(STEP)
    assert win.accessibleName() == "小黄鸭妹妹"
    win.sim.set_variant("m")
    stage.run(STEP)
    assert win.accessibleName() == "小黄鸭弟弟"
