"""剧情和节日的东西怎么接到窗口上：配角从屏幕左边来、选项冒出药丸、纪念物飘一下、福字贴到屏幕角上；
锁屏的时候停下来，回来接着迎接；藏起来的时候把舞台收干净；右键菜单多出来的那几项。

sim 那一头的逻辑在 test_story.py / test_companion_sim.py / test_festival_scene.py，
这里只看「窗口照着 sim 说的做没做」。时钟、配角、选项、小物都是测试自己的，想拨到哪就拨到哪。
"""

from __future__ import annotations

import random
import time

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu

from deskling.behavior.sim import FOREVER, Bounds, PetSim
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import BUBBLE_AREA
from deskling.render.sprites import sprites
from deskling.ui import choice_bubble, decor_window, npc_window, pet_window
from deskling.ui.choice_bubble import SCREEN_GAP, ChoiceBubble
from deskling.ui.decor_window import FU_INSET, FU_PAD, LANTERN_INSET, LANTERN_PAD_TOP, DecorWindow
from deskling.ui.npc_window import NpcWindow
from deskling.ui.pet_window import KEEPSAKE_SEC, POSE_TICKS, PetWindow
from deskling.ui.screen_watch import ScreenWatch

STEP = 0.07  # 动画帧间隔（秒），和真的一样
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡


def _at(month, day, hour=14, year=2027) -> float:
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class SilentPlayer:
    """不出声的叫声播放器：只记下放过什么。"""

    def __init__(self) -> None:
        self.played = []
        self.purrs = []

    def play(self, character_id, *args, **kwargs):
        self.played.append(character_id)
        return True

    def purr(self, level, *args, **kwargs):
        self.purrs.append(level)


class Stage:
    """一只看得见的桌宠，和它的舞台。"""

    def __init__(self, qtbot, *, now, probe=None, idle=0.0, **hooks):
        self.clk = Clock(now)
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
            story=StoryPlayer(load_stories(lang="zh")),
        )
        still = lambda: False  # noqa: E731 - 不问系统的「减弱动态效果」
        npc = NpcWindow(reduced_motion=still, clock=self.clk, carrying="letter")
        decor = DecorWindow(reduced_motion=still, clock=self.clk)
        fu = DecorWindow(reduced_motion=still, clock=self.clk)
        choice = ChoiceBubble(reduced_motion=still, clock=self.clk)
        watch = ScreenWatch(probe, interval=0.5) if probe is not None else None
        self.win = PetWindow(
            self.sim,
            SilentPlayer(),
            idle_fn=lambda: idle,  # 0 秒 = 主人一直在动键鼠
            clock=self.clk,
            bus=self.bus,
            npc=npc,
            decor=decor,
            fu=fu,
            choice=choice,
            watch=watch,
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
        # 配角自己的定时器在测试里不会自己跳：时钟走一步，替它走一拍
        if self.win.npc.animating:
            self.win.npc.advance_for_test(0)

    def until(self, condition, limit: float = 60.0) -> None:
        """跑到 ``condition()`` 成立为止（最多 ``limit`` 秒，到了还不成立就算失败）。"""
        for _ in range(int(limit / STEP)):
            if condition():
                return
            self.tick()
        raise AssertionError(f"跑了 {limit:g} 秒还没等到")

    def said(self) -> list:
        return [data["text"] for kind, data in self.events if kind == "pet.said"]

    def of(self, event_type: str) -> list:
        return [data for kind, data in self.events if kind == event_type]


@pytest.fixture(autouse=True)
def no_guard_errors():
    """每个测试里都不该有被防护接住的异常。"""
    for module in (pet_window, npc_window, decor_window, choice_bubble):
        module._GUARD_ERRORS.clear()
    yield
    for module in (pet_window, npc_window, decor_window, choice_bubble):
        assert module.guard_errors() == []


def scene(stage, beat_id: str) -> None:
    beat = stage.sim.story.find(beat_id)
    assert beat is not None and stage.sim.start_scene(beat, stage.clk())


# ---------------------------------------------------------------- 配角上场
def test_the_snail_walks_in_from_the_left_and_the_pet_turns_to_face_it(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win, npc = stage.win, stage.win.npc
    ground = win.screen_rect().bottom() + 1
    stage.sim.place_at(win.screen_rect().center().x(), ground)  # 站在屏幕中间的地面上
    assert not npc.on_stage and not npc.isVisible()  # 平时屏幕上没有它
    stage.run(1.0)
    assert not npc.on_stage

    scene(stage, "ch2_blank")
    stage.until(lambda: npc.on_stage)
    assert stage.of("pet.npc") == [{"npc": "snail", "on": True}]
    assert stage.of("pet.story_started") == [{"beat": "ch2_blank", "replay": False}]
    rect = win.screen_rect()
    stage.until(lambda: npc.x() == rect.left())  # 从屏幕外爬到位（之后站着轻轻摆，定时器还转着）
    feet = npc.feet_pos()
    # 停在屏幕左沿往里一点，和桌宠站在同一条地面上
    assert rect.left() <= feet.x() <= rect.left() + 48
    assert feet.y() == win.sim.y
    assert feet.x() < win.sim.x  # 在桌宠左边
    assert npc.carrying == "letter"  # 嘴里叼着信
    assert stage.sim.dir == -1  # 桌宠转过身，朝着它

    stage.until(lambda: npc.bubble_text)
    assert npc.bubble_text == "我是慢慢，来送信"  # 蜗牛的话在蜗牛头顶上，不占桌宠的气泡
    assert "我是慢慢，来送信" not in stage.said()


def test_a_sink_that_knows_nothing_about_supporting_roles_still_plays_the_scene(qtbot):
    """老的表现层（只有 say / call）：剧情照样放得下去，不会卡在「配角上场」那一步。"""

    class OldSink:
        def __init__(self) -> None:
            self.lines = []

        def say(self, text: str) -> None:
            self.lines.append(text)

        def call(self) -> None:
            pass

    class ExplodingSink(OldSink):
        def npc_enter(self, npc: str):
            raise RuntimeError("配角窗口出了岔子")

        def npc_say(self, npc: str, text: str):
            raise RuntimeError("配角窗口出了岔子")

    for sink in (OldSink(), ExplodingSink()):
        clk = Clock(_at(3, 2))
        sim = PetSim(
            "cat",
            "f",
            sink=sink,
            rng=random.Random(5),
            clock=clk,
            story=StoryPlayer(load_stories(lang="zh")),
        )
        beat = sim.story.find("ch2_blank")
        assert sim.start_scene(beat, clk()) and sim.in_scene
        bounds = Bounds(0, 1919, 1079)
        for _ in range(2000):  # 一直不选：等到超时，接着往下放
            clk.advance(STEP)
            sim.step(clk(), bounds)
            if not sim.in_scene and sink.lines:
                break
        assert not sim.in_scene and len(sink.lines) >= 5
        assert "咦，是张白纸" in sink.lines and "那这张纸送你啦" in sink.lines
        assert "blank_paper" in sim.story.items


# ---------------------------------------------------------------- 选项
def test_choices_appear_under_the_pet_and_clicking_one_answers_in_the_story(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win, choice = stage.win, stage.win.choice
    scene(stage, "ch2_blank")
    assert not choice.showing

    stage.until(lambda: stage.sim.choice_pending)
    assert choice.showing
    assert choice.option_ids == ("write", "star")
    assert choice.option_texts == ("你留着写", "折成星星")
    offered = stage.of("pet.choices")
    assert [data["options"] for data in offered] == [[("write", "你留着写"), ("star", "折成星星")]]
    # 一排药丸压在桌宠脚边、左右居中，并且整个落在屏幕里
    anchor = QPoint(win.x() + win.width() // 2, win.y() + win.height() - 10)
    rect = win.screen_rect()
    assert rect.contains(choice.geometry())  # 整排在屏幕里
    # 压在桌宠窗口的下沿上：和它重叠，盖过脚边，不碰气泡区
    assert choice.geometry().intersects(win.geometry())
    assert choice.y() > win.y() + BUBBLE_AREA
    assert choice.y() + choice.height() >= anchor.y() - 2
    # 左右尽量居中；桌宠贴着屏幕左沿时往里让，不伸出去
    wanted = anchor.x() - choice.width() // 2
    assert choice.x() == min(max(wanted, rect.left() + SCREEN_GAP), rect.right() - choice.width())
    before = len(stage.said())
    stage.run(3.0)
    assert len(stage.said()) == before  # 等你选的时候它不催、不接着往下说

    choice.buttons[1].click()  # 点「折成星星」
    assert not choice.showing and not stage.sim.choice_pending
    assert win.bubble == "折星星我在行"  # 你选的，它答一句
    assert "ch2_star" in stage.sim.story.flags and "ch2_write" not in stage.sim.story.flags
    assert stage.of("pet.choice_made") == [
        {"beat": "ch2_blank", "choice": "star", "flag": "ch2_star"}
    ]
    stage.until(lambda: not stage.sim.in_scene)
    assert "那这张纸送你啦" in stage.said()  # 接着往下放


def test_letting_the_choices_time_out_moves_on_without_picking(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    choice = stage.win.choice
    scene(stage, "ch2_blank")
    stage.until(lambda: stage.sim.choice_pending)
    assert 40.0 < choice.remaining_sec() <= 45.0

    choice.advance_for_test(46_000)  # 你一直没点
    assert not choice.showing and not stage.sim.choice_pending
    assert not stage.sim.story.flags  # 没选就没选，不替你记
    stage.until(lambda: not stage.sim.in_scene)
    assert "那这张纸送你啦" in stage.said() and "blank_paper" in stage.sim.story.items


def test_when_the_scene_is_over_or_interrupted_the_stage_is_cleared(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    scene(stage, "ch2_blank")
    stage.until(lambda: stage.sim.choice_pending)
    assert win.choice.showing and win.npc.on_stage

    win.sim.interrupt(win._clock())  # 你点了右键菜单：这段到此为止
    assert not win.choice.showing  # 药丸当场收起来，不用等到下一拍
    assert win.sim.interrupt(win._clock()) is False  # 没在放剧情

    scene(stage, "ch2_report")
    stage.until(lambda: win.npc.on_stage)
    stage.until(lambda: not stage.sim.in_scene, limit=120.0)
    assert not win.npc.on_stage  # 慢慢送走了
    assert not win.choice.showing and not win.npc.animating


def test_while_the_pet_is_hidden_nothing_is_put_on_screen(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    win.hide()
    scene(stage, "ch2_blank")
    stage.until(lambda: stage.sim.choice_pending)  # 剧情在走，只是没人看
    assert not win.npc.on_stage and not win.choice.showing
    stage.until(lambda: not stage.sim.in_scene, limit=60.0)


# ---------------------------------------------------------------- 纪念物和福字
def test_a_keepsake_floats_up_for_a_few_seconds_and_then_is_gone(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    scene(stage, "ch2_blank")
    stage.until(lambda: stage.sim.choice_pending)
    win.choice.buttons[0].click()
    assert win._keepsake is None  # 还没送到

    stage.until(lambda: win._keepsake is not None)
    emoji, _since, until = win._keepsake
    assert emoji == "✉️"  # 空白信纸的小图标
    assert until - stage.clk() <= KEEPSAKE_SEC + STEP
    assert stage.of("pet.item_given") == [{"item": "blank_paper"}]
    assert win.bubble == "那这张纸送你啦"  # 同一句话：图标往上飘，它在说话
    stage.until(lambda: win.grab() is not None and win._keepsake is None, limit=KEEPSAKE_SEC + 2.0)


def test_the_fu_sticker_it_gives_you_is_stuck_to_the_top_left_corner(qtbot):
    """春节篇里它说「先贴张福字在这儿」：话音落下，左上角就多了一张福字，
    和右上角的灯笼一起挂着。这是你收到的纪念物带来的，不是节日表排的。"""

    def effects():
        had = (
            "fu_sticker" in stage.sim.story.items
        )  # app 就是这样算的：剧情送过福字，年味期里就一直贴着
        return ("lantern", "fu_sticker") if had else ("lantern",)

    stage = Stage(qtbot, now=_at(2, 3), effect_for=effects)  # 腊月里：灯笼已经挂上了
    win = stage.win
    stage.run(0.5)
    assert win.decor.kind == "lantern" and win.fu.kind is None
    assert win.decor.isVisible() and not win.fu.isVisible()

    scene(stage, "spring_letter")
    stage.until(lambda: stage.sim.choice_pending)
    win.choice.buttons[0].click()  # 留下一起过
    stage.until(lambda: "fu_sticker" in stage.sim.story.items)
    assert win.fu.kind == "fu_sticker" and win.fu.isVisible()  # 送到的这一拍就贴上，不用等半分钟
    assert win.decor.kind == "lantern" and win.decor.isVisible()  # 灯笼没被挤掉

    rect = win.screen_rect()
    assert win.fu.x() <= rect.left() + 40 and win.fu.y() <= rect.top() + 40  # 左上角
    assert win.decor.geometry().center().x() > rect.center().x()  # 灯笼在右边
    assert win.decor.geometry().center().x() >= rect.right() - 60

    win._effect_for = lambda: ()  # 年味散了（或者节日模式关了）：两样一起撤
    win.refresh_festivals()
    assert win.fu.kind is None and win.decor.kind is None
    assert not win.fu.isVisible() and not win.decor.isVisible()
    assert not win.fu.animating and not win.decor.animating  # 不留定时器


# ---------------------------------------------------------------- 节日小物
def test_each_decoration_takes_its_own_corner_and_leaves_when_the_season_ends(qtbot):
    shown = {"effects": ("lantern", "fu_sticker", "snow", "bogus")}
    stage = Stage(qtbot, now=_at(2, 5), effect_for=lambda: shown["effects"])
    win = stage.win
    stage.run(STEP)
    assert win.decor.kind == "lantern" and win.fu.kind == "fu_sticker"
    assert win._effects == ("lantern", "fu_sticker", "snow", "bogus")  # 飘雪归桌宠窗口自己画
    rect = win.screen_rect()
    lantern, fu = win.decor.geometry(), win.fu.geometry()
    assert rect.contains(fu)  # 不压菜单栏、不伸出屏幕
    sticker = fu.adjusted(FU_PAD, FU_PAD, -FU_PAD, -FU_PAD)  # 窗口里一圈是留白
    assert lantern.top() == rect.top() - LANTERN_PAD_TOP  # 吊绳的顶挂在可用区域的上沿
    assert lantern.left() >= 0 and lantern.bottom() <= rect.bottom()  # 光晕的窗口不往下掉
    assert lantern.center().x() > rect.center().x() > fu.center().x()
    assert rect.right() - LANTERN_INSET - 24 <= lantern.center().x() <= rect.right() - LANTERN_INSET
    assert (sticker.left(), sticker.top()) == (rect.left() + FU_INSET, rect.top() + FU_INSET)

    shown["effects"] = ("fu_sticker",)
    stage.run(STEP * 2)  # 半分钟内不重复问
    assert win.decor.kind == "lantern"
    stage.clk.advance(PetWindow.FESTIVAL_POLL_SEC + 1.0)
    stage.run(STEP * 2)  # 年味散了：下一拍就撤灯笼，福字留着
    assert win.decor.kind is None and win.fu.kind == "fu_sticker"
    assert not win.decor.isVisible() and not win.decor.animating

    shown["effects"] = ()
    win.refresh_festivals()
    assert win.decor.kind is None and win.fu.kind is None
    assert not win.decor.isVisible() and not win.fu.isVisible()


def test_focus_mode_still_the_lantern_and_stops_the_snail_from_swaying(qtbot):
    stage = Stage(qtbot, now=_at(2, 5), effect_for=lambda: ("lantern",))
    win = stage.win
    stage.run(STEP)
    assert win.decor.animating and win.npc._sway
    assert win.sim.set_focus_manual(True, stage.clk())
    stage.run(STEP * 2)
    assert win.decor._focus and win.fu._focus  # 还挂着，只是不摆、不闪
    assert not win.decor.animating
    assert not win.npc._sway
    win.sim.set_focus_manual(False, stage.clk())
    stage.run(STEP * 2)
    assert not win.decor._focus and win.decor.animating and win.npc._sway


def test_a_single_string_effect_and_nothing_at_all_both_work(qtbot):
    stage = Stage(qtbot, now=_at(12, 24), effect_for=lambda: "snow")
    assert stage.win._effects == ()  # 还没对过
    stage.run(STEP)
    assert stage.win._effects == ("snow",)
    assert stage.win.decor.kind is None and stage.win.fu.kind is None  # 飘雪不是摆在屏幕角上的
    plain = Stage(qtbot, now=_at(6, 1))
    plain.run(STEP)
    assert plain.win._effects == () and plain.win._extra_actions == ()


# ---------------------------------------------------------------- 年味期的小动作
class FixedActions:
    """发呆时永远在做 ``action``。"""

    def __init__(self, action) -> None:
        self.action = action
        self.current = action
        self.seen_extra = None
        self.seen_close = None

    def tick(self, state, now, extra=(), close=False):  # 和真的一样收下 close（熟络了才追蝴蝶）
        self.seen_extra = tuple(extra)
        self.seen_close = close
        return (self.action, self.action) if state == "idle" else (None, None)


def test_sweeping_reaches_the_scheduler_through_actions_for(qtbot):
    season = {"actions": ("sweep",)}
    actions = FixedActions("sweep")
    stage = Stage(qtbot, now=_at(2, 1), idle_actions=actions, actions_for=lambda: season["actions"])
    win = stage.win
    stage.until(lambda: actions.seen_extra is not None)
    assert actions.seen_extra == ("sweep",) and win._extra_actions == ("sweep",)
    assert actions.seen_close is False, "才刚认识：调度器收到的还是「先别追蝴蝶」"

    season["actions"] = ()  # 过了年味期
    win.refresh_festivals()
    stage.run(STEP * 2)
    assert actions.seen_extra == () and win._extra_actions == ()


def test_sweeping_is_drawn_with_the_broom_and_the_sweep_pose(qtbot):
    actions = FixedActions("stretch")
    stage = Stage(qtbot, now=_at(2, 1), idle_actions=actions)
    win = stage.win
    stage.run(STEP)
    assert win._visual_state(stage.clk()) == "stretch"
    actions.action = actions.current = "sweep"
    stage.run(STEP * 2)
    assert win._visual_state(stage.clk()) == "sweep"
    states = sprites(win._dpr()).states()
    assert {"sweep", "read", "nod", "hug", "yawn"} <= set(states)
    image = win.grab().toImage()
    actions.action = actions.current = "stretch"
    stage.run(STEP * 2)
    assert win.grab().toImage() != image  # 拿扫帚的样子和伸懒腰不一样


# ---------------------------------------------------------------- 摆姿势时的帧
def _frames(stage, pose, count, ticks):
    win = stage.win
    seen = []
    for _ in range(ticks):
        stage.tick()
        seen.append(win.pose_frame(stage.clk(), count))
    return seen


def test_a_nod_plays_all_twelve_frames_from_the_top(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    win.sim.state = "idle"
    win.sim.state_until = FOREVER
    assert win.pose_frame(stage.clk(), 6) is None  # 平时用 sim 的帧号

    win.sim._set_overlay("nod", stage.clk() + 1.0, stage.clk())
    assert _frames(stage, "nod", 12, 13) == list(range(12)) + [0]  # 一拍一帧，一秒里点完
    assert win._visual_state(stage.clk()) == "nod"
    first = win.grab().toImage()
    stage.tick()
    stage.tick()
    stage.tick()
    stage.tick()
    assert win.grab().toImage() != first  # 头真的在动


def test_reading_and_hugging_breathe_slowly_without_a_hiccup(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    win.sim.state = "idle"
    win.sim.state_until = FOREVER
    slow = POSE_TICKS["read"]
    win.sim._set_overlay("read", FOREVER, stage.clk())
    # 四帧的姿势：每帧停够节拍再换，不会像拿六帧一圈的帧号去数那样在同一帧上磕一下
    assert _frames(stage, "read", 4, 4 * slow + 1) == [(i // slow) % 4 for i in range(4 * slow + 1)]
    assert 4 <= slow <= 6

    win.sim._set_overlay("hug", FOREVER, stage.clk())
    assert _frames(stage, "hug", 6, 3) == [0, 0, 0]  # 拥抱更慢：从头一帧开始，慢慢摇
    assert POSE_TICKS["hug"] * 6 >= 28  # 一轮摇下来差不多就是拥抱的那两秒多

    win.sim._overlay = None
    stage.tick()
    assert win.pose_frame(stage.clk(), 4) is None  # 姿势摆完，交还给 sim 的帧号


def test_a_pose_the_character_has_no_frames_for_falls_back_to_the_normal_look(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    win.sim.state = "idle"
    win.sim.state_until = FOREVER
    win.sim._overlay = ("moonwalk", FOREVER)
    assert win._visual_state(stage.clk()) == "idle"
    assert win.pose_frame(stage.clk(), 4) is None
    assert win.grab() is not None


# ---------------------------------------------------------------- 锁屏
def test_locking_the_screen_stops_everything_and_unlocking_brings_the_greeting_back(qtbot):
    locked = [False]
    stage = Stage(qtbot, now=_at(3, 2, 10), probe=lambda: locked[0])
    win = stage.win
    win.anim_timer.start()  # 真跑起来的时候是 start() 开的；测试里自己开，不让定时器真的跳
    scene(stage, "ch2_blank")
    stage.until(lambda: stage.sim.choice_pending)
    assert win.choice.showing and win.npc.on_stage and win.anim_timer.isActive()

    locked[0] = True
    stage.until(lambda: win.sim.is_paused, limit=2.0)  # 最多半秒就发觉
    assert not win.anim_timer.isActive() and win._lock_timer.isActive()
    # 屏幕上什么都不留：配角、药丸、小物都收掉
    assert not win.npc.on_stage and not win.npc.isVisible()
    assert not win.choice.showing and win._keepsake is None
    assert not win.sim.in_scene and "ch2_blank" not in win.sim.story.seen  # 先搁下，不算看过
    assert [data["beat"] for data in stage.of("pet.story_cancelled")] == ["ch2_blank"]

    # 锁着的十分钟：它什么都不做（不说话、不挪窝、不发东西）
    where, said = win.sim.x, len(stage.said())
    stage.run(2.0)
    stage.clk.advance(600.0)
    stage.run(2.0)
    assert win.sim.x == where and len(stage.said()) == said
    assert win.sim.is_paused and win.sim.state == "idle"

    locked[0] = False
    stage.until(lambda: not win.sim.is_paused, limit=2.0)
    assert win.anim_timer.isActive() and not win._lock_timer.isActive()
    stage.until(lambda: stage.of("pet.owner_returned"), limit=5.0)  # 下一回探到你在，就迎接
    returned = stage.of("pet.owner_returned")
    assert len(returned) == 1
    assert 590.0 <= returned[0]["away_sec"] <= 640.0  # 刚才不在的十分钟算上了
    assert returned[0]["tier"] == "medium"  # 十分钟到一个小时：站起来迎一下
    stage.until(lambda: len(stage.said()) > said, limit=10.0)  # 迎接的那一句照常

    # 回来之后那段剧情重新放得起来
    scene(stage, "ch2_blank")
    assert win.sim.in_scene


def test_a_screen_that_never_locks_changes_nothing(qtbot):
    stage = Stage(qtbot, now=_at(3, 2), probe=lambda: False)
    stage.run(3.0)
    assert not stage.sim.is_paused
    assert stage.of("pet.owner_returned") == []
    assert stage.win.anim_timer.isActive() is False  # 没人 start() 过，测试里本来就是手敲的


# ---------------------------------------------------------------- 藏起来、退出
def test_hiding_the_pet_puts_the_whole_stage_away_and_showing_it_restarts_the_loop(qtbot):
    stage = Stage(qtbot, now=_at(2, 5), effect_for=lambda: ("lantern", "fu_sticker"))
    win = stage.win
    scene(stage, "ch2_blank")
    stage.until(lambda: stage.sim.choice_pending)
    assert win.decor.isVisible() and win.fu.isVisible()

    win.set_hidden(True)
    assert not win.isVisible()
    assert not win.anim_timer.isActive() and not win._lock_timer.isActive()
    assert not win.npc.on_stage and not win.npc.isVisible() and not win.npc.animating
    assert not win.choice.showing and not win.decor.isVisible() and not win.fu.isVisible()
    assert not win.decor.animating and not win.fu.animating
    assert not win.sim.in_scene and not win.sim.choice_pending

    win.set_hidden(False)
    assert win.isVisible() and win.anim_timer.isActive()
    stage.run(0.5)
    assert win.decor.isVisible() and win.fu.isVisible()  # 今天的小物重新摆上


def test_stop_puts_the_stage_away_and_ends_a_purr(qtbot):
    stage = Stage(qtbot, now=_at(2, 5), effect_for=lambda: ("lantern",))
    win = stage.win
    stage.run(STEP)
    win.anim_timer.start()
    assert win.sim.start_purr(66, 98, now=stage.clk())
    win._purring = True
    purrs = list(win.player.purrs)

    win.stop()
    assert not win.sim.is_purring and not win._purring
    assert win.player.purrs[len(purrs) :] and win.player.purrs[-1] == 0.0  # 呼噜声收掉
    assert not win.anim_timer.isActive() and not win._lock_timer.isActive()
    assert not win.decor.isVisible() and not win.npc.on_stage and not win.choice.showing


# ---------------------------------------------------------------- 右键菜单
def test_menu_hooks_reach_the_context_menu(qtbot):
    calls = []
    stage = None

    def hooks():  # app 拼的那一组：托盘和右键菜单共用
        return {
            "toggle_focus": lambda on: (
                calls.append(("focus", on)) or stage.sim.set_focus_manual(on)
            ),
            "is_focus": lambda: stage.sim.focus_mode,
            "feed_items": lambda: [("fish", "一条鱼")],
            "feed": lambda food: calls.append(("feed", food)),
        }

    stage = Stage(qtbot, now=_at(2, 5), menu_hooks=hooks)
    win = stage.win
    stage.run(1.0)
    menu = win.menu_builder().build(None, win.sim.character, win.sim.variant, False)
    qtbot.addWidget(menu)
    titles = [action.text() for action in menu.actions() if action.text()]
    assert "回看故事" not in titles  # 还一段都没看过
    focus = next(action for action in menu.actions() if action.text() == "专注模式")
    assert not focus.isChecked()
    focus.trigger()
    assert calls == [("focus", True)] and win.sim.focus_mode  # 托盘和右键菜单是同一组回调
    win.sim.set_focus_manual(False, stage.clk())

    dinner = next(sub for sub in menu.findChildren(QMenu) if sub.title() == "喂它吃点东西")
    dinner.actions()[0].trigger()
    assert calls[-1] == ("feed", "fish")


def test_the_replay_menu_lists_what_you_have_seen(qtbot):
    stage = Stage(qtbot, now=_at(3, 2))
    win = stage.win
    scene(stage, "ch2_blank")
    stage.until(lambda: not stage.sim.in_scene, limit=90.0)
    assert win.story_menu() == [("ch2_blank", "空白信纸")]
    menu = win.menu_builder().build(None, win.sim.character, win.sim.variant, False)
    qtbot.addWidget(menu)
    replay = next(sub for sub in menu.findChildren(QMenu) if sub.title() == "回看故事")
    assert [action.text() for action in replay.actions()] == ["空白信纸"]
    replay.actions()[0].trigger()
    assert win.sim.in_scene and win.sim.story.is_replay
    win.sim.interrupt(stage.clk())


def test_guard_errors_are_kept_where_the_smoke_test_can_see_them(qtbot, monkeypatch):
    stage = Stage(qtbot, now=_at(3, 2))
    pet_window._GUARD_ERRORS.clear()

    def boom(now):
        raise RuntimeError("画面这一拍炸了")

    monkeypatch.setattr(stage.win, "_update_look", boom)
    stage.tick()  # 不抛：主循环下一拍照常
    assert pet_window.guard_errors() == [("tick", "RuntimeError('画面这一拍炸了')")]
    monkeypatch.undo()
    stage.tick()
    assert len(pet_window.guard_errors()) == 1, "修好了就不再记"
    pet_window._GUARD_ERRORS.clear()
