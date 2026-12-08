"""它对你更灵敏了一点。这些都是画面上的事：

- 鼠标在它身上停一下，它动一动耳朵；一次悬停只动一次，它忙着就不动
- 发呆的时候眼珠朝鼠标的方向看；系统开了「减弱动态效果」，眼睛、耳朵和压扁全都没有
- 点一下，它轻轻压扁再弹回来
- 叼着东西、吃一口、摇头这些姿势放一遍就完，不绕回；侧耳听灯谜时歪进去、停住、快结束再回正
- AI 的回答一个字一个字往外冒，气泡的形状从头到尾不变
- 界面字号三档、高对比：气泡始终排在头顶那一块里，脚底站在原地
- 喂它的时候吃的先飞过去，到了才张嘴；叼回来东西的小图标往上飘；灯谜的药丸收得干净

行为本身在 test_fetch.py / test_feeding.py / test_riddle.py，这里只看「窗口照着做没做」。
时钟、光标、飞的吃的都是测试自己的，想拨到哪就拨到哪。
"""

from __future__ import annotations

import random
import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter
from PySide6.QtWidgets import QLabel

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.foods import FoodBook
from deskling.behavior.sim import FOREVER, PetSim
from deskling.behavior.stats import DayStat, day_key
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA, FEET_LIFT, PAD, SW, WINDOW_H
from deskling.render.motion import LAND_SQUASH
from deskling.render.speech import (
    BUBBLE_STYLE,
    BUBBLE_TAIL_H,
    BUBBLE_TOP_GAP,
    draw_bubble,
    fit_bubble_text,
    measure_bubble,
    text_max_width,
)
from deskling.render.sprites import sprites
from deskling.ui import fonts, food_fly, pet_window
from deskling.ui.choice_bubble import ChoiceBubble
from deskling.ui.decor_window import DecorWindow
from deskling.ui.npc_window import NpcWindow
from deskling.ui.pet_window import (
    FOOD_FALLBACK,
    KEEPSAKE_SEC,
    ONESHOT_POSES,
    TYPE_MAX_SEC,
    WIGGLE_GAP_SEC,
    WIGGLE_TICKS,
    PetWindow,
)

STEP = 0.07  # 动画帧间隔（秒），和真的一样
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡
WINDOW_W = 186  # 桌宠窗口的宽
LONG_LINE = "今天的风有点大，我把尾巴压住了，你要不要也歇一会儿再看"  # 排得满三行
LANTERN = (2027, 2, 20)  # 元宵


def _at(year, month, day, hour=15) -> float:
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class SilentPlayer:
    def play(self, character_id, *args, **kwargs):
        return True

    def purr(self, level, *args, **kwargs):
        pass


class FakeCursor:
    """替身光标：想让鼠标在哪儿就在哪儿（不碰真的鼠标）。"""

    at = QPoint(0, 0)

    @staticmethod
    def pos() -> QPoint:
        return FakeCursor.at


class Click:
    """一次鼠标事件里窗口用得到的那几样。"""

    def __init__(self, x: float, y: float) -> None:
        self._pos = QPointF(x, y)

    def button(self):
        return Qt.MouseButton.LeftButton

    def position(self) -> QPointF:
        return self._pos


class NoEars:
    """一个没有「动耳朵」这套帧的角色。"""

    def states(self):
        return ("idle", "walk")


class Stage:
    """一只看得见的桌宠（带着食物表和节日表），和它的舞台。"""

    def __init__(self, qtbot, *, when=None, **hooks) -> None:
        self.clk = Clock(_at(2027, 3, 3) if when is None else when)
        self.bus = EventBus()
        self.events = []
        self.bus.subscribe_all(lambda event: self.events.append((event.type, event.data)))
        self.sim = PetSim(
            "cat",
            "f",
            rng=random.Random(5),
            clock=self.clk,
            bus=self.bus,
            config=config_from_dict(NO_NAPS, env={}),
            foods=FoodBook.load(None),
            festivals=FestivalEngine(enabled=True),
        )
        still = lambda: False  # noqa: E731 - 不问系统的「减弱动态效果」
        npc = NpcWindow(reduced_motion=still, clock=self.clk, carrying="letter")
        decor = DecorWindow(reduced_motion=still, clock=self.clk)
        fu = DecorWindow(reduced_motion=still, clock=self.clk)
        choice = ChoiceBubble(reduced_motion=still, clock=self.clk)
        self.win = PetWindow(
            self.sim,
            SilentPlayer(),
            idle_fn=lambda: 0.0,  # 0 秒 = 主人一直在动键鼠
            clock=self.clk,
            bus=self.bus,
            npc=npc,
            decor=decor,
            fu=fu,
            choice=choice,
            reduced_motion=False,  # 别问这台机器的系统设置（有的 CI 机器关了动画）
            **hooks,
        )
        self.sim.attach_sink(self.win)
        for widget in (self.win, npc, decor, fu, choice):
            qtbot.addWidget(widget)
        self.win.show()

    def run(self, seconds: float) -> int:
        """主循环照常跑 ``seconds`` 秒。"""
        ticks = int(round(seconds / STEP))
        for _ in range(ticks):
            self.tick()
        return ticks

    def tick(self) -> None:
        self.clk.advance(STEP)
        self.win.tick()

    def until(self, condition, limit: float = 60.0) -> None:
        """跑到 ``condition()`` 成立为止（最多 ``limit`` 秒，到了还不成立就算失败）。"""
        for _ in range(int(limit / STEP)):
            if condition():
                return
            self.tick()
        raise AssertionError(f"跑了 {limit:g} 秒还没等到")

    def of(self, event_type: str) -> list:
        return [data for kind, data in self.events if kind == event_type]


@pytest.fixture(autouse=True)
def a_clean_look():
    """每个测试从默认字号、不高对比开始，结束时也归位；被防护接住的异常算失败。"""
    pet_window._GUARD_ERRORS.clear()
    fonts.set_text_size("m")
    yield
    fonts.set_text_size("m")
    food_fly.cancel_all()
    assert pet_window.guard_errors() == []


def still(stage) -> None:
    """让它安安稳稳站在发呆里：不自己走开、不打盹。"""
    sim = stage.win.sim
    sim.state, sim.state_until = "idle", FOREVER


def frames(stage, count: int, ticks: int) -> list:
    """走 ``ticks`` 拍，记下每一拍该画姿势的第几帧（None = 不摆姿势）。"""
    win = stage.win
    seen = []
    for _ in range(ticks):
        stage.tick()
        seen.append(win.pose_frame(stage.clk(), count))
    return seen


def use_cursor(monkeypatch, win, local_x: int, local_y: int) -> None:
    """鼠标停在桌宠窗口里的某个位置（换成替身光标，不碰真的鼠标）。"""
    FakeCursor.at = win.mapToGlobal(QPoint(local_x, local_y))
    monkeypatch.setattr(pet_window, "QCursor", FakeCursor)


def enter(win) -> None:
    win.enterEvent(QEvent(QEvent.Type.Enter))


def bites(sim) -> int:
    return sim.stats.days.get(day_key(sim._now), DayStat()).feeds


def bubble_image(text: str, *, full: str = "", style=BUBBLE_STYLE) -> QImage:
    """只把气泡画在一张透明的图上。"""
    image = QImage(WINDOW_W, BUBBLE_AREA + 24, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_bubble(p, text, WINDOW_W // 2, WINDOW_W, fonts.ui_font(12), full=full, style=style)
    p.end()
    return image


def opaque_box(image: QImage):
    """图里不透明像素的范围 (左, 上, 右, 下)；整张都透明返回 None。"""
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    w, stride = image.width(), image.bytesPerLine()
    raw = bytes(image.constBits())
    box = None
    for y in range(image.height()):
        xs = [x for x, a in enumerate(raw[y * stride + 3 : y * stride + w * 4 : 4]) if a]
        if not xs:
            continue
        if box is None:
            box = [xs[0], y, xs[-1], y]
        else:
            box[0], box[2], box[3] = min(box[0], xs[0]), max(box[2], xs[-1]), y
    return tuple(box) if box is not None else None


def ink_in_halves(image: QImage, box) -> tuple:
    """一块范围里，上半和下半各有多少「字」的像素（正文色比描边更深，据此只数字）。"""
    left, top, right, bottom = box
    mid = (top + bottom) // 2
    halves = [0, 0]
    for y in range(top + 4, bottom - 4):  # 不算描边那几圈
        for x in range(left + 4, right - 4):
            c = QColor(image.pixel(x, y))
            if c.alpha() > 200 and c.red() < 80:
                halves[1 if y >= mid else 0] += 1
    return (halves[0], halves[1])


def pixel(image: QImage, x: int, y: int) -> QColor:
    return QColor(image.pixel(x, y))


# ---------------------------------------------------------------- 鼠标停一下：动耳朵
def test_hovering_over_the_pet_wiggles_its_ears_once_per_hover(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    use_cursor(monkeypatch, win, 93, 160)
    still(stage)
    assert win.wiggle_ears() is True
    seen = frames(stage, WIGGLE_TICKS, WIGGLE_TICKS + 3)
    assert seen == [0, 1, 2, 3, 4, 5, None, None, None], "六帧放一遍，放完就回到平时"

    assert win.wiggle_ears() is False, "耳朵还在动：不叠加"
    enter(win)
    win._on_hover()
    assert win._wiggle == 0, "同一次悬停里不再动第二回"
    stage.run(WIGGLE_GAP_SEC - 1.0)
    assert win.wiggle_ears() is False, "隔得太近：先不动"
    stage.run(2.0)
    assert win.wiggle_ears() is True, "隔了一会儿再停过来，才又动"


def test_wiggling_really_moves_the_ears(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    use_cursor(monkeypatch, win, 93, 160)
    still(stage)
    stage.run(STEP)
    before = win.grab().toImage()
    assert win.wiggle_ears()
    shots = []
    for _ in range(WIGGLE_TICKS):
        stage.tick()
        assert win._visual_state(stage.clk()) == "ear_wiggle"
        shots.append(win.grab().toImage())
    distinct = []
    for shot in shots[1:5]:
        assert all(shot != other for other in [*distinct, before]), "中间四帧各不相同，也都不是原样"
        distinct.append(shot)
    assert shots[5] == shots[0] == before, "首尾两帧和静止画面重合：动完停回原样"
    stage.run(STEP)
    assert win._visual_state(stage.clk()) in ("idle", "blink")


def test_the_hover_timer_starts_on_enter_and_is_called_off_on_leave(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    use_cursor(monkeypatch, win, 93, 160)
    still(stage)
    enter(win)
    assert win._hover_timer.isActive()
    assert win._wiggle == 0, "刚碰到还不动：停一下才算"
    qtbot.waitUntil(lambda: win._wiggle > 0, timeout=3000)  # 定时器真的会响
    stage.run(WIGGLE_TICKS * STEP + 0.1)
    assert win._wiggle == 0

    enter(win)
    win.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not win._hover_timer.isActive(), "鼠标走了：不等着动耳朵了"
    qtbot.wait(400)
    assert win._wiggle == 0


def test_passing_through_without_stopping_does_nothing(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    enter(win)
    win.leaveEvent(QEvent(QEvent.Type.Leave))
    stage.run(1.0)
    assert win._wiggle == 0 and win._visual_state(stage.clk()) != "ear_wiggle"


def test_only_a_cursor_that_is_really_on_the_pet_counts(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    use_cursor(monkeypatch, win, 93, -300)  # 早就挪到别处去了
    win._on_hover()
    assert win._wiggle == 0


@pytest.mark.parametrize(
    "busy",
    ["walking", "sleeping", "held", "posing", "quiet", "purring", "reduced_motion", "no_frames"],
)
def test_it_does_not_wiggle_while_it_is_busy(qtbot, monkeypatch, busy):
    stage = Stage(qtbot)
    win = stage.win
    sim = stage.win.sim
    still(stage)
    if busy == "walking":
        sim.set_state("walk")
    elif busy == "sleeping":
        sim.set_state("sleep", kind="manual")
    elif busy == "held":
        sim.pick_up()
    elif busy == "posing":
        sim._set_overlay("read", FOREVER, stage.clk())
    elif busy == "quiet":
        sim.set_focus_manual(True, stage.clk())
    elif busy == "purring":
        assert sim.start_purr(93, 150, now=stage.clk())
    elif busy == "reduced_motion":
        win._reduced_motion = True  # 系统开了「减弱动态效果」
    else:  # 只在这一下换成「没有耳朵可动」的帧表：之后画面还要用真的
        with monkeypatch.context() as patch:
            patch.setattr(pet_window, "sprites", lambda _dpr: NoEars())
            assert win.wiggle_ears() is False
        assert busy == "no_frames"
        assert win.wiggle_ears() is True, "换回真的帧表就能动了"
        win._wiggle = 0
        return
    assert win.wiggle_ears() is False, busy
    assert win._wiggle == 0


def test_a_wiggle_that_gets_interrupted_does_not_resume_later(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    assert win.wiggle_ears()
    stage.run(2 * STEP)
    win.sim.set_state("walk")  # 它走开了
    stage.run(STEP)
    assert win._wiggle == 0
    still(stage)
    stage.run(WIGGLE_TICKS * STEP + 0.1)
    assert win._visual_state(stage.clk()) != "ear_wiggle", "回来了也不接着动剩下的那几帧"


# ---------------------------------------------------------------- 点一下：压扁再弹回
def test_a_click_squashes_it_a_little_and_it_springs_back(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    release = Click(93, 160)
    assert win._body_scale(stage.clk()) == (1.0, 1.0)
    win.mouseReleaseEvent(release)
    assert win._body_scale(stage.clk()) == (1.0, 1.0), "手刚抬起来：还没变形"
    stage.run(STEP)
    sx, sy = win._body_scale(stage.clk())
    assert sx > 1.0 and sy < 1.0, "压扁了：变宽、变矮"
    assert sx - 1.0 <= LAND_SQUASH / 2 + 1e-6 and 1.0 - sy <= LAND_SQUASH / 2 + 1e-6, (
        "幅度是落地的一半"
    )
    squashed = win.grab().toImage()
    stage.run(3 * STEP)
    assert win._body_scale(stage.clk()) != (sx, sy) and win.grab().toImage() != squashed, (
        "正在弹回来"
    )
    stage.run(0.4)
    assert win._body_scale(stage.clk()) == (1.0, 1.0), "弹回原样"

    win._reduced_motion = True
    win.mouseReleaseEvent(release)
    stage.run(STEP)
    assert win._body_scale(stage.clk()) == (1.0, 1.0), "减弱动态效果：不压"


def test_letting_go_of_a_drag_does_not_count_as_a_click(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win._pressed = win._dragging = True
    win.mouseReleaseEvent(Click(93, 160))
    assert win.sim.state != "held" and win._pressed_at == float("-inf")


# ---------------------------------------------------------------- 发呆时眼珠跟着鼠标看
def cursor_beside_its_eyes(monkeypatch, win, dx: int, dy: int = 0) -> None:
    """鼠标停在离它眼睛 (dx, dy) 的地方。眼睛在窗口里的位置和窗口自己算的一样。"""
    use_cursor(monkeypatch, win, PAD + SW // 2 + 8 + dx, win._feet_y() - 46 + dy)


def test_while_it_daydreams_its_eyes_follow_the_cursor(qtbot, monkeypatch):
    """发呆的时候鼠标在旁边，它瞟过去一眼：这一帧眼珠朝那边偏一点。鼠标贴到身上、
    它走开了、正摆着姿势，就都不看。"""
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    plain = win.grab().toImage()

    cursor_beside_its_eyes(monkeypatch, win, 150)
    win._update_look(stage.clk())
    assert win._gaze == (1, 0), "鼠标在右边：朝右看"
    assert win.grab().toImage() != plain, "画面上看得出来"

    cursor_beside_its_eyes(monkeypatch, win, -150, -150)
    win._update_look(stage.clk())
    assert win._gaze == (-1, -1), "鼠标在左上：朝左上看"

    cursor_beside_its_eyes(monkeypatch, win, 4)  # 贴到它身上了
    win._update_look(stage.clk())
    assert win._gaze == (0, 0) and win.grab().toImage() == plain, "鼠标贴到身上：不看"

    cursor_beside_its_eyes(monkeypatch, win, 150)
    win.sim.set_state("walk")
    win._update_look(stage.clk())
    assert win._gaze == (0, 0), "走开了不看"

    still(stage)
    win.sim._set_overlay("read", FOREVER, stage.clk())  # 又站住看起了书
    win._update_look(stage.clk())
    assert win._gaze == (0, 0), "摆着姿势的时候不看"


def test_with_reduced_motion_on_it_does_not_look_either(qtbot, monkeypatch):
    """系统开了「减弱动态效果」：耳朵不动、点一下不压（上面测过），眼珠也不跟着鼠标挪，
    画面和平时的同一张。系统一关，接着看。"""
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    plain = win.grab().toImage()
    cursor_beside_its_eyes(monkeypatch, win, 150)
    win._update_look(stage.clk())
    assert win._gaze == (1, 0), "平时：眼珠跟着鼠标"
    assert win.grab().toImage() != plain

    monkeypatch.setattr(pet_window.platform, "reduce_motion_enabled", lambda: True)
    win.refresh_motion_pref()
    win._update_look(stage.clk())
    assert win._gaze == (0, 0), "减弱动态效果：不跟着看"
    assert win.wiggle_ears() is False and win._visual_state(stage.clk()) == "idle", "耳朵也不动"
    assert win.grab().toImage() == plain, "画面和平时的同一张"

    monkeypatch.setattr(pet_window.platform, "reduce_motion_enabled", lambda: False)
    win.refresh_motion_pref()
    win._update_look(stage.clk())
    assert win._gaze == (1, 0), "系统一关，接着看"


# ---------------------------------------------------------------- 姿势的帧
@pytest.mark.parametrize("pose", ["ear_wiggle", "fetch", "eat", "shake"])
def test_one_shot_poses_play_once_from_the_top_and_hold_the_last_frame(qtbot, pose):
    assert pose in ONESHOT_POSES
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    count = len(sprites(win._dpr()).frames("cat", "f", pose, False))
    assert count > 1
    win.sim._set_overlay(pose, stage.clk() + 3.6, stage.clk())
    seen = frames(stage, count, int(3.6 / STEP) + 3)
    assert seen[:count] == list(range(count)), "从第一帧放起，一拍一帧"
    assert all(f == count - 1 for f in seen[count:] if f is not None), "放完停在最后一帧，不绕回"
    assert seen[-1] is None, "姿势过了就交还给 sim 的帧号"


def test_fetching_shows_a_different_picture_than_eating(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.sim._set_overlay("fetch", stage.clk() + 3.6, stage.clk())
    stage.run(6 * STEP)
    fetching = win.grab().toImage()
    assert win._visual_state(stage.clk()) == "fetch"
    win.sim._set_overlay("eat", stage.clk() + 2.4, stage.clk())
    stage.run(6 * STEP)
    assert win._visual_state(stage.clk()) == "eat"
    assert win.grab().toImage() != fetching


def test_a_pose_the_character_has_no_frames_for_is_simply_not_drawn(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.sim._set_overlay("no_such_pose", stage.clk() + 3.0, stage.clk())
    stage.run(3 * STEP)
    assert win.pose_frame(stage.clk(), 6) is None
    assert win._visual_state(stage.clk()) in ("idle", "blink")


def test_the_picture_layer_can_ask_how_long_the_pose_lasts(qtbot):
    stage = Stage(qtbot)
    sim = stage.win.sim
    still(stage)
    assert sim.overlay_until is None
    began = stage.clk()
    sim._set_overlay("nod", began + 2.0, began)
    assert sim.overlay == "nod" and sim.overlay_until == began + 2.0
    stage.run(2.2)
    assert sim.overlay is None and sim.overlay_until is None


def test_listening_tilts_in_holds_blinks_and_sits_back_up_at_the_end(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    began = stage.clk()
    still(stage)
    win.sim._overlay = ("listen", began + 45.0)
    assert win.sim.overlay_until == began + 45.0 and win.sim.overlay == "listen"
    seen = frames(stage, 23, 12)
    assert seen[:6] == [0, 1, 2, 3, 4, 5], "先歪进去"
    assert seen[6:8] == [10, 11], "歪到位眨一下眼"
    assert seen[8:] == [14] * 4, "然后停住不动"
    assert win._visual_state(stage.clk()) == "listen"

    stage.run(3.5)
    assert win.pose_frame(stage.clk(), 23) == 14, "等着的时候一直歪着，不催"
    assert frames(stage, 23, 4) == [14, 10, 11, 14], "停着的时候隔几秒眨一次眼，不像卡住了"

    stage.until(lambda: stage.clk() >= began + 45.0 - 7 * STEP, limit=45.0)  # 离收场还差七拍
    assert win.pose_frame(stage.clk(), 23) == 14, "还早：接着歪着"
    tail = []
    while True:  # 快到点了：自己把头回正
        stage.tick()
        frame = win.pose_frame(stage.clk(), 23)
        if frame is None:
            break
        tail.append(frame)
    assert tail == [17, 18, 19, 20, 21, 22], "最后一头一尾，六拍把头回正"
    assert stage.clk() >= began + 45.0 and win.sim.overlay is None
    assert win._visual_state(stage.clk()) != "listen"


def test_answering_brings_the_head_back_up_as_the_line_ends(qtbot):
    stage = Stage(qtbot, when=_at(*LANTERN))
    win = stage.win
    stage.run(STEP)
    assert win.sim.start_riddle(stage.clk())
    assert win.choice.showing and len(win.choice.option_ids) == 3
    assert frames(stage, 23, 8) == [0, 1, 2, 3, 4, 5, 10, 11], "出谜的时候头歪过去"
    win.choice.buttons[1].click()  # 猜「熬夜」：对了
    assert not win.choice.showing
    assert win._keepsake is not None and win._keepsake[0] == "🏮", "赢来的小灯笼往上飘"
    assert win.sim.overlay == "listen" and win.sim.overlay_until > stage.clk(), (
        "这句话还没说完：头还歪着"
    )
    said_until = win.sim.overlay_until
    seen = []
    while True:  # 话还在说：头一直歪着，说完了自己回正
        stage.tick()
        frame = win.pose_frame(stage.clk(), 23)
        if frame is None:
            break
        seen.append(frame)
    assert seen[0] == 14 and set(seen) <= {14, 17, 18, 19, 20, 21, 22}, "那句话说完之前一直歪着"
    back = seen.index(17)
    assert seen[back:] in ([17, 18, 19, 20, 21, 22], [17, 18, 19, 20, 21, 22, 22]), (
        "话说完的前后把头回正"
    )
    assert stage.clk() >= said_until and not win.sim.in_riddle and win.sim.overlay is None
    assert not win.sim.in_riddle and win._visual_state(stage.clk()) != "listen"
    assert stage.of("pet.riddle_ended") == [{"festival": "lantern_festival", "answered": True}]


# ---------------------------------------------------------------- AI 的回答：打字机
def test_an_ai_reply_is_typed_out_one_character_at_a_time(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    text = "我去窗边看看"
    began = stage.clk()
    win.type_say(text)
    assert win.bubble == text and win.typing(), "气泡里存的是全文（复制、读屏拿到的都是全文）"
    assert win._bubble_text(stage.clk()) == "我"
    stage.run(2 * STEP)
    assert win._bubble_text(stage.clk()) == text[:4]
    assert win.bubble_showing(), "还在写：气泡不会先收走"
    stage.run(1.0)
    assert win._bubble_text(stage.clk()) == text and not win.typing()
    hold = max(1.6, 0.16 * len(text) + 1.2)
    assert win.bubble_until == pytest.approx(began + 0.04 * len(text) + hold), (
        "写完之后照常再停一会儿"
    )


def test_typing_speed_depends_on_the_language_and_never_makes_you_wait(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.type_say("Sure, one moment please")
    assert win._typing[2] == pytest.approx(0.018), "英文一个字母 18 毫秒"
    assert win._typing[2] * len("Sure, one moment please") < 0.5
    win.type_say("好" * 100)
    assert win._typing[2] * 100 <= TYPE_MAX_SEC + 1e-9, "再长的回答也在 2.4 秒内写完"
    win.type_say("好" * 30)
    assert win._typing[2] == pytest.approx(0.04), "中文一个字 40 毫秒"


def test_typing_stops_when_something_else_is_said_or_motion_is_reduced(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.type_say("我去窗边看看")
    win.say("嗯")  # 别的话接上了
    assert not win.typing() and win._bubble_text(stage.clk()) == "嗯"
    win._reduced_motion = True
    win.type_say("好的我这就去")
    assert not win.typing() and win._bubble_text(stage.clk()) == "好的我这就去"
    win.type_say("")
    assert not win.typing()


def test_while_typing_the_bubble_keeps_the_shape_it_will_have_when_done():
    text = LONG_LINE
    boxes = [opaque_box(bubble_image(text[:n], full=text)) for n in (1, len(text) // 2, len(text))]
    assert boxes[0] == boxes[1] == boxes[2], "气泡按全文一次画好：不跟着每个字抖"
    whole = bubble_image(text, full=text)
    assert whole == bubble_image(text), "写完的那一帧和平时的画法逐像素一样"
    half = bubble_image(text[: len(text) // 2], full=text)
    assert half != whole and opaque_box(half) == boxes[0]


def differing(a: QImage, b: QImage) -> set:
    """两张图不一样的地方 (x, y)。"""
    a, b = (
        a.convertToFormat(QImage.Format.Format_ARGB32),
        b.convertToFormat(QImage.Format.Format_ARGB32),
    )
    ra, rb, stride = bytes(a.constBits()), bytes(b.constBits()), a.bytesPerLine()
    return {
        (x, y)
        for y in range(a.height())
        for x in range(a.width())
        if ra[y * stride + x * 4 : y * stride + x * 4 + 4]
        != rb[y * stride + x * 4 : y * stride + x * 4 + 4]
    }


def test_in_the_window_the_words_appear_where_they_end_up(qtbot):
    """AI 的回答往外冒的时候，已经写出来的字站在最后的位置上：和写完时是同一批像素。"""
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.type_say(LONG_LINE)
    stage.run(0.5)  # 气泡长好了，字还在往外冒
    assert win.typing() and 1 < len(win._bubble_text(stage.clk())) < len(LONG_LINE)
    blank = bubble_image("", full=LONG_LINE)
    area = (WINDOW_W, BUBBLE_AREA)
    writing = win.grab().toImage().copy(0, 0, *area)
    shown = differing(writing, blank)
    stage.run(2.0)
    assert win._bubble_text(stage.clk()) == LONG_LINE and win.bubble_showing(), "写完了"
    written = win.grab().toImage().copy(0, 0, *area)
    assert not win.typing()
    whole = differing(written, blank)
    assert shown and shown < whole, "写到一半：露了一部分，还没露完"
    for x, y in sorted(shown):
        assert pixel(writing, x, y) == pixel(written, x, y), f"{(x, y)} 已经写出来的字挪了"


def test_an_ai_reply_reaches_the_window_as_a_typed_bubble(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)

    class Panel:
        ended = cleared = 0

        def end_send(self):
            self.ended += 1

        def clear(self):
            self.cleared += 1

    panel, typed, commands = Panel(), [], []
    win.chat = panel
    use_cursor(monkeypatch, win, -200, 0)  # 鼠标在别处：只为了「鼠标在哪」是个固定的数
    monkeypatch.setattr(win, "type_say", lambda text: typed.append(text))
    monkeypatch.setattr(
        win.sim, "command", lambda action, **kw: commands.append((action, kw)) or True
    )
    win._on_reply("我这就过去", "come")
    assert typed == ["我这就过去"], "AI 的回答走打字机，不走普通的说话"
    assert win._last_reply == "我这就过去" and (panel.ended, panel.cleared) == (1, 1)
    assert commands == [("come", {"cursor_x": FakeCursor.at.x(), "announce": False})]


# ---------------------------------------------------------------- 字号和高对比
@pytest.mark.parametrize("size", ["s", "m", "l"])
def test_the_bubble_fits_above_the_head_at_every_text_size(size):
    fonts.set_text_size(size)
    extra = fonts.bubble_extra_px()
    assert (extra > 0) == (size == "l")
    fm = QFontMetrics(fonts.ui_font(12))
    long_en = "A very long English line that has to wrap a lot. " * 4
    for text in (LONG_LINE, "短句", "x" * 200, long_en):
        shown = fit_bubble_text(fm, text, text_max_width(WINDOW_W))
        bx, by, bw, bh = measure_bubble(fm, shown, WINDOW_W // 2, WINDOW_W, extra)
        assert by >= BUBBLE_TOP_GAP and bx >= 0 and bx + bw <= WINDOW_W
        assert by + bh + BUBBLE_TAIL_H <= BUBBLE_AREA + extra, (
            f"{size} 档：气泡连同小尾巴排在头顶那一块里"
        )
    for text in ("x" * 200, long_en):
        assert fit_bubble_text(fm, text, text_max_width(WINDOW_W)).endswith("…"), "太长的照旧省略"


def test_a_bigger_text_size_makes_the_window_taller_and_the_feet_stay_put(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    stage.run(STEP)
    feet, size, top = (win.sim.x, win.sim.y), win.size(), win.y()
    assert win.height() == WINDOW_H and win._bubble_extra == 0
    assert win.y() + win._feet_y() + FEET_LIFT == feet[1], "脚底在屏幕上的那个点"

    fonts.set_text_size("l")
    win.apply_appearance()
    extra = fonts.bubble_extra_px()
    assert win.height() == WINDOW_H + extra and win.width() == size.width()
    assert win.y() == top - extra and (win.sim.x, win.sim.y) == feet, "窗口往上长，脚底没动"
    assert win.y() + win._feet_y() + FEET_LIFT == feet[1]
    assert win._bubble_font.pointSize() == 14

    pats = []
    monkeypatch.setattr(win.sim, "pat", lambda x, y, now=None: pats.append((x, y)) or True)
    win.mouseReleaseEvent(Click(93, 160))
    assert pats == [(93, 160 - extra)], "点击的位置换算到它身上的那套坐标：对的"
    win.say(LONG_LINE)
    image = win.grab().toImage()
    assert (image.width(), image.height()) == (size.width(), WINDOW_H + extra)

    fonts.set_text_size("m")
    win.apply_appearance()
    assert win.height() == WINDOW_H and win.y() == top and (win.sim.x, win.sim.y) == feet


def test_text_scales_come_in_three_steps_and_the_middle_is_the_old_look():
    assert fonts.text_factor() == 1.0
    assert fonts.ui_font(12).pointSize() == 12 and fonts.scaled(300) == 300
    assert fonts.bubble_extra_px() == 0
    fonts.set_text_size("l")
    assert fonts.ui_font(12).pointSize() == 14 and fonts.scaled(13) == 15
    assert "font-size: 14px" in fonts.scale_css("a { font-size: 12px; color: red }")
    fonts.set_text_size("s")
    assert fonts.ui_font(12).pointSize() == 11 and fonts.scaled(38) == 34
    assert fonts.bubble_extra_px() == 0, "缩小字号：窗口不跟着变矮"
    assert "font-size: 11px" in fonts.scale_css("a { font-size: 12px; color: red }")
    fonts.set_text_size("bogus")
    assert fonts.text_factor() == 1.0, "不认识的档位回到默认"
    assert fonts.scale_css("a { color: red }") == "a { color: red }"


def test_style_sheets_set_through_the_helper_follow_the_text_size(qtbot):
    styled, plain = QLabel("x"), QLabel("y")
    for label in (styled, plain):
        qtbot.addWidget(label)
    plain.setFont(fonts.ui_font(13))
    fonts.set_text_size("l")
    fonts.set_scaled_style(styled, "color: red; font-size: 12px;")
    assert "font-size: 14px" in styled.styleSheet()
    before = fonts.set_text_size("s")
    fonts.refresh_text(styled, before)
    assert "font-size: 11px" in styled.styleSheet()
    assert "color: red" in styled.styleSheet(), "别的字一个不动"
    fonts.refresh_text(plain, 1.0)  # 它的字体是在默认档下设的
    assert plain.font().pointSize() == 12, "设过字体的控件跟着换档（13 × 0.9）"
    fonts.set_text_size("l")
    fonts.refresh_text(plain, 0.9)  # 它的字体上一回是在「小」档下刷的
    assert plain.font().pointSize() == 15


def test_high_contrast_makes_the_bubble_opaque_with_a_heavier_outline():
    loud = fonts.bubble_style(high_contrast=True)
    assert loud.bg[3] == 255 and BUBBLE_STYLE.bg[3] < 255
    assert loud.border_width > BUBBLE_STYLE.border_width
    assert sum(loud.text[:3]) < sum(BUBBLE_STYLE.text[:3])
    assert sum(loud.border[:3]) < sum(BUBBLE_STYLE.border[:3])

    def over_a_loud_wallpaper(style) -> QImage:
        image = QImage(WINDOW_W, BUBBLE_AREA + 24, QImage.Format.Format_ARGB32)
        p = QPainter(image)
        for y in range(0, image.height(), 8):
            for x in range(0, image.width(), 8):
                paint = Qt.GlobalColor.red if (x // 8 + y // 8) % 2 else Qt.GlobalColor.green
                p.fillRect(x, y, 8, 8, paint)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        draw_bubble(p, "嗯", WINDOW_W // 2, WINDOW_W, fonts.ui_font(12), style=style)
        p.end()
        return image

    soft, hard = over_a_loud_wallpaper(BUBBLE_STYLE), over_a_loud_wallpaper(loud)
    bx, by, bw, bh = measure_bubble(QFontMetrics(fonts.ui_font(12)), "嗯", WINDOW_W // 2, WINDOW_W)
    spot = (bx + 5, by + bh // 2)  # 气泡里靠左边的空白处（没有字）
    assert pixel(hard, *spot) == QColor(255, 254, 252), "高对比：后面的壁纸一点透不过来"
    assert pixel(soft, *spot) != QColor(255, 253, 248), "平时是略透的暖白"
    assert hard != soft


def test_the_window_can_switch_to_high_contrast_and_back(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.say(LONG_LINE)
    win._bubble_since -= 10.0
    soft = win.grab().toImage()
    win.apply_appearance(high_contrast=True)
    assert win._high_contrast and win.grab().toImage() != soft
    win.apply_appearance(high_contrast=False)
    assert win.grab().toImage() == soft


def test_the_choice_pills_follow_the_text_size_without_resetting_the_clock(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    win.choice.offer(QPoint(600, 500), [("0", "咖啡"), ("1", "熬夜"), ("2", "鼠标")])
    before = (win.choice.height(), win.choice._until)
    fonts.set_text_size("l")
    win.apply_appearance()
    assert win.choice.height() > before[0]
    assert win.choice.showing and win.choice.option_ids == ("0", "1", "2")
    assert win.choice._until == before[1], "换了字号，该等到什么时候还等到什么时候"
    fonts.set_text_size("m")
    win.apply_appearance()
    assert win.choice.height() == before[0]
    win.choice.cancel()


# ---------------------------------------------------------------- 喂它：吃的先飞过去
def test_feeding_sends_the_bite_flying_and_it_eats_only_when_it_arrives(qtbot, monkeypatch):
    flights = []
    stage = Stage(qtbot, food_fly=lambda *args: flights.append(args))
    win = stage.win
    still(stage)
    win.sim.flip = False  # 朝右
    use_cursor(monkeypatch, win, 700, 600)  # 你在菜单上点的那个位置
    assert win.feed("dried_fish", "🐟") is True
    assert len(flights) == 1
    emoji, start, target, land = flights[0]
    assert emoji == "🐟" and start == FakeCursor.at
    local = win.mapFromGlobal(target())
    assert local.x() == 93 + 30 and local.y() == win._feet_y() - FEET_LIFT - 52, "飞向它嘴边"
    assert win.sim.overlay is None and bites(win.sim) == 0, "还没到：先不吃"

    land()
    assert win.sim.overlay == "eat" and bites(win.sim) == 1, "到了才张嘴"


def test_without_an_emoji_the_bite_still_flies_and_it_aims_where_it_faces(qtbot, monkeypatch):
    flights = []
    stage = Stage(qtbot, food_fly=lambda *args: flights.append(args))
    win = stage.win
    still(stage)
    assert win.feed("freeze_dried")
    assert flights[0][0] == FOOD_FALLBACK
    win.sim.flip = True  # 朝左
    assert win.feed("freeze_dried", "🐟")
    assert win.mapFromGlobal(flights[1][2]()).x() == 93 - 30


@pytest.mark.parametrize(
    "how,accepted,pose",
    [("reduced_motion", True, "eat"), ("asleep", False, None), ("full_for_the_day", True, "shake")],
)
def test_when_it_cannot_eat_right_away_the_bite_is_handed_over_straight_away(
    qtbot, monkeypatch, how, accepted, pose
):
    flights = []
    stage = Stage(qtbot, food_fly=lambda *args: flights.append(args))
    win = stage.win
    sim = stage.win.sim
    still(stage)
    if how == "reduced_motion":
        win._reduced_motion = True
    elif how == "asleep":
        sim.set_state("sleep", kind="manual")
    else:
        sim._fed_count, sim._fed_day = sim.FEED_MAX_A_DAY, day_key(sim._now)
    assert win.feed("dried_fish", "🐟") is accepted
    assert flights == [], "吃不下（或者不该动）：不飞，直接递过去让它摇头告诉你"
    assert sim.overlay == pose
    assert bites(sim) == (1 if how == "reduced_motion" else 0)


def test_feeding_a_hidden_pet_does_nothing(qtbot):
    flights = []
    stage = Stage(qtbot, food_fly=lambda *args: flights.append(args))
    win = stage.win
    win.hide()
    assert win.feed("dried_fish", "🐟") is False
    assert flights == [] and bites(win.sim) == 0


def test_with_the_real_flight_the_bite_lands_by_itself(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    use_cursor(monkeypatch, win, 400, 600)
    assert win.feed("dried_fish", "🐟")
    assert food_fly.flying() == 1 and bites(win.sim) == 0
    qtbot.waitUntil(lambda: bites(win.sim) == 1, timeout=4000)
    assert food_fly.flying() == 0 and win.sim.overlay == "eat"


def test_a_story_that_starts_while_the_bite_is_in_the_air_gives_way_and_is_told_later(
    qtbot, monkeypatch
):
    flights = []
    stage = Stage(qtbot, food_fly=lambda *args: flights.append(args))
    win = stage.win
    sim = win.sim
    sim.story = StoryPlayer(load_stories(lang="zh"))
    still(stage)
    use_cursor(monkeypatch, win, 400, 600)
    assert win.feed("dried_fish", "🐟") and len(flights) == 1

    beat = sim.story.find("ch2_blank")
    assert sim.start_scene(beat, stage.clk()) and sim.in_scene  # 飞着的那一会儿，正巧到点开讲了
    assert sim.feed("dried_fish", stage.clk()) is False, "平时故事放着的时候它不接吃的"

    flights[0][3]()  # 到嘴边了
    assert not sim.in_scene and sim.overlay == "eat" and bites(sim) == 1, "故事让一让，这口没白飞"
    assert beat.id not in sim.story.seen and beat.id not in sim.story.skipped, (
        "这段没看全：先搁下，不算跳过"
    )


def test_hiding_the_pet_cancels_what_is_still_flying(qtbot, monkeypatch):
    stage = Stage(qtbot)
    win = stage.win
    still(stage)
    use_cursor(monkeypatch, win, 400, 600)
    win.feed("dried_fish", "🐟")
    assert food_fly.flying() == 1
    win.set_hidden(True)
    assert food_fly.flying() == 0
    qtbot.wait(200)
    assert bites(win.sim) == 0, "藏起来了：那一口没有落到别处"


# ---------------------------------------------------------------- 叼回来的东西、灯谜的药丸
def test_something_it_brought_back_floats_up_as_a_little_icon(qtbot):
    stage = Stage(qtbot)
    win = stage.win
    win.hide()
    stage.bus.emit("pet.item_found", stage.clk(), item="bug", emoji="🐞", label="小虫子")
    assert win._keepsake is None, "桌宠藏着的时候屏幕上什么都不摆"
    win.show()
    still(stage)
    stage.bus.emit("pet.item_found", stage.clk(), item="bug", emoji="🐞", label="小虫子")
    emoji, since, until = win._keepsake
    assert emoji == "🐞" and until - since == KEEPSAKE_SEC
    with_icon, plain = win.grab().toImage(), None
    stage.run(KEEPSAKE_SEC + 0.3)
    win.grab()  # 画一笔，过了时的图标这才收走
    assert win._keepsake is None
    plain = win.grab().toImage()
    assert plain != with_icon, "图标在的时候屏幕上确实多了点什么"

    stage.bus.emit("pet.item_found", stage.clk(), item="bug", emoji="", label="小虫子")
    assert win._keepsake is None, "没给图标就不飘"


def lantern_stage(qtbot) -> Stage:
    stage = Stage(qtbot, when=_at(*LANTERN))
    stage.run(STEP)
    assert stage.win.sim.start_riddle(stage.clk())
    return stage


def test_a_riddle_shows_three_pills_inside_the_screen(qtbot):
    stage = lantern_stage(qtbot)
    win = stage.win
    assert win.choice.showing and win.choice.option_ids == ("0", "1", "2")
    assert win.screen_rect().contains(win.choice.geometry()), "三个药丸都在屏幕里"
    assert win._visual_state(stage.clk()) == "listen"


def test_when_a_riddle_is_interrupted_the_pills_are_put_away_at_once(qtbot):
    stage = lantern_stage(qtbot)
    win = stage.win
    assert win.sim.interrupt(stage.clk())  # 你点了右键菜单
    assert not win.choice.showing, "灯谜收场：药丸当场收起来"
    assert not win.sim.in_riddle and win.sim.overlay is None


def test_when_nobody_answers_the_pills_time_out_quietly(qtbot):
    stage = lantern_stage(qtbot)
    win = stage.win
    win.choice.advance_for_test(46_000)  # 你一直没点
    assert not win.choice.showing and not win.sim.in_riddle and win.sim.overlay is None


def test_a_wrong_guess_costs_nothing_and_tells_you_the_answer(qtbot):
    stage = lantern_stage(qtbot)
    win = stage.win
    win.choice.buttons[0].click()  # 猜「咖啡」：错了
    assert not win.choice.showing and win._keepsake is None, "猜错不扣，也没有东西飘"
    assert "熬夜" in win.bubble, "把答案告诉你"


def test_opaque_box_finds_what_is_drawn():
    image = QImage(20, 20, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    assert opaque_box(image) is None
    p = QPainter(image)
    p.fillRect(3, 4, 5, 6, Qt.GlobalColor.red)
    p.end()
    assert opaque_box(image) == (3, 4, 7, 9)
    assert opaque_box(bubble_image("嗯")) is not None
