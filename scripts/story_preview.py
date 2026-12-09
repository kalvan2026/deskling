#!/usr/bin/env python3
"""把一段剧情离屏放一遍：按时间线打印「动作 + 台词 + 旁白 / 选项」，要的话每一帧存成 PNG。

一般不从命令行直接调它，走 ``python scripts/story_check.py preview 片段id``（那里有完整的
参数说明）。这里只管怎么放：

- 用的都是运行中的程序那套代码：剧情引擎（``behavior/story.py``）、桌宠的大脑
  （``behavior/sim.py``）、桌宠窗口和配角、选项的小窗（``ui/``）。
- 钟是假的：一拍 70 毫秒，一拍一拍往前拨，不跟墙钟走。所以同一段每次预览一模一样。
- 不读存档（剧情进度从零开始，只带上你用 ``--flags`` 给的标记）、不读主目录里的配置和
  台词、不联网、不出声、不弹窗口（离屏）。
- 「什么时候放」的规矩这里不管（``list`` 看那些）：你点了名，它就放。这一段的触发条件
  照样打印在开头，提醒你在真机上它还要等到什么时候。

时间线是这么记的：剧情引擎每被问一次「下一步」，就记下当时是第几秒、交出来的是哪一步。
同一拍里连着问了好几次的话，前面几次交出来的步骤是「条件不满足、被跳过」的，最后一次
才是放出来的那一步（或者表示「放完了」）。选项是假的你来点：冒出来之后过 ``--think`` 秒
点 ``--pick`` 说的那个；一直不点的话，选项的小窗到点自己收起来，和真机上一样。
"""

from __future__ import annotations

import atexit
import importlib.util
import logging
import math
import os
import random
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, List, Mapping, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # 离屏：不弹窗口

# 不碰真实的主目录。你自己指定了 DESKLING_HOME 就用你的；没有的话，这一趟用一个
# 一次性的临时目录（叫声缓存之类的东西可能会往里写），程序退出时删掉。
_PREVIEW_HOME = tempfile.mkdtemp(prefix="deskling-story-preview-")
atexit.register(shutil.rmtree, _PREVIEW_HOME, ignore_errors=True)
os.environ.setdefault("DESKLING_HOME", _PREVIEW_HOME)

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskling import characters  # noqa: E402
from deskling.audio import SoundPlayer  # noqa: E402
from deskling.behavior.festivals import FestivalEngine  # noqa: E402
from deskling.behavior.lines import LineBook  # noqa: E402
from deskling.behavior.sim import PetSim  # noqa: E402
from deskling.behavior.story import Beat, Story, StoryPlayer  # noqa: E402
from deskling.characters import DEFAULT_CHARACTER_ID  # noqa: E402
from deskling.core import i18n  # noqa: E402
from deskling.core.config import config_from_dict  # noqa: E402
from deskling.core.events import EventBus  # noqa: E402
from deskling.ui import choice_bubble, decor_window, npc_window, pet_window  # noqa: E402
from deskling.ui.choice_bubble import ChoiceBubble  # noqa: E402
from deskling.ui.decor_window import DecorWindow  # noqa: E402
from deskling.ui.fonts import ui_font  # noqa: E402
from deskling.ui.npc_window import LEAVE_SEC, NpcWindow  # noqa: E402
from deskling.ui.pet_window import PetWindow  # noqa: E402

PREVIEW_YEAR = 2026  # 假钟的年份。只为了让「星期几」定下来：有的台词和作息按星期走
DEFAULT_DAY = (7, 15)  # 不给 --date 就是这一天：一个不过节的平常日子
DEFAULT_AT = "18:00"
DEFAULT_SCALE = 2.0  # 帧放大这么多倍（和 story_check.py preview --scale 的默认值一致）
DEFAULT_WIDTH, DEFAULT_HEIGHT = 640, 360  # 虚拟屏幕（逻辑像素）
STEP_SEC = 0.07  # 一拍多长（和真的一样，见 layout.ANIM_MS）
LIMIT_SEC = 600.0  # 最多放这么久（模拟时间）：卡住了也不能没完没了
CAPTURE_SEC = 1.5  # 一步开始后这么多秒截一帧：气泡长出来了，姿势也摆上了
TILE_W = 480  # 对照图里一格多宽
CAPTION_H = 48  # 格子底下的说明留多高（两行）
COLUMNS = 3  # 对照图一行几格
DESK_TOP = (47, 53, 68)
DESK_BOTTOM = (30, 35, 47)

ACTION_NAMES = {
    "idle": "待着",
    "look_left": "往左看",
    "look_right": "往右看",
    "walk_left": "往左走",
    "walk_right": "往右走",
    "hop": "跳一下",
    "hearts": "比心",
    "go_edge": "走到屏幕边",
    "npc_enter": "配角上场",
    "npc_exit": "配角退场",
    "read": "看信",
    "nod": "点头",
    "hug": "抱一下",
    "yawn": "打哈欠",
    "sweep": "扫尘",
    "stretch": "伸懒腰",
    "listen": "侧耳听",
}
NPC_NAMES = {"snail": "蜗牛"}


def _story_check():
    """校验器（``scripts/story_check.py``）里和数据打交道的那几个函数：读章节文件、
    把触发条件念成人话。它不需要窗口，也不用在这里再抄一遍。"""
    name = "story_check"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "story_check.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- 参数
def parse_moment(at: str, date: str) -> float:
    """``--at``（HH:MM）和 ``--date``（月-日；不给就是一个平常的日子）换成假钟的起点。"""
    text = (at or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError(f"--at 要写成几点几分（HH:MM，比如 18:00），现在是「{at}」")
    hour, minute = int(m.group(1)), int(m.group(2))
    month, day = DEFAULT_DAY
    text = (date or "").strip()
    if text:
        d = re.fullmatch(r"(\d{1,2})-(\d{1,2})", text)
        if not d:
            raise ValueError(f"--date 要写成几月几日：月、一个减号、日（MM-DD），现在是「{date}」")
        month, day = int(d.group(1)), int(d.group(2))
    wanted = (PREVIEW_YEAR, month, day, hour, minute)
    try:
        stamp = time.mktime((PREVIEW_YEAR, month, day, hour, minute, 0, 0, 0, -1))
    except (OverflowError, ValueError):
        stamp = None
    # mktime 会把「2 月 30 日」悄悄挪成 3 月的另一天：对不上就是没有这一天
    if stamp is None or time.localtime(stamp)[:5] != wanted:
        raise ValueError(f"没有这一天：{month} 月 {day} 日")
    return stamp


_APP: Optional[QApplication] = None  # 自己建的 QApplication 留在这儿：窗口都收掉了它才该走


def ensure_app(scale: float) -> QApplication:
    """拿一个 QApplication（已经有的话就用它的）。放大倍数只在这个时候还管用：
    程序一起来就定了。"""
    global _APP
    app = QApplication.instance()
    if app is None:
        os.environ["QT_SCALE_FACTOR"] = f"{scale:g}"
        app = QApplication([])
        app.setFont(ui_font(13))  # 和程序里一样，不然在无头环境里字会很小
        _APP = app
    return app


# 离屏平台每开一次窗口都会念两句固定的抱怨。预览的输出是给人读的，把这两句收起来。
OFFSCREEN_NOTES = frozenset(
    ("This plugin does not support raise()", "This plugin does not support setting window opacity")
)


def hush_offscreen() -> Callable[[], None]:
    """把离屏平台那两句抱怨收起来，别的 Qt 消息照旧。返回「恢复原样」的函数。"""
    previous = qInstallMessageHandler(None)  # 先拿出现在装着的那个

    def handler(mode, context, message) -> None:
        if message.strip() in OFFSCREEN_NOTES:
            return
        if previous is not None:
            previous(mode, context, message)
        else:  # Qt 默认的做法：写到标准错误
            sys.stderr.write(message + "\n")

    qInstallMessageHandler(handler)
    return lambda: qInstallMessageHandler(previous)


# ---------------------------------------------------------------- 时间线
class Entry:
    """时间线上的一件事：一步（配一句台词）、一句前情、你点了选项之后它回的那句、或者结束。"""

    def __init__(self, kind: str, at: float, step: Any = None) -> None:
        self.kind = kind  # step / recap / reply / end
        self.at = at  # 第几秒
        self.step = step  # 引擎交出来的那一步（结束是 None）
        self.until: Optional[float] = None  # 这一步停到第几秒
        self.notes: List[str] = []  # 顺带发生的事：跳过了哪句、配角上下场、送了什么
        self.spoken: Optional[str] = None  # 真说出口的那句
        self.offered: List[Tuple[str, str]] = []  # 摆出来的选项 (id, 文案)
        self.picked: Optional[str] = None  # 你点了哪个
        self.flag = ""  # 点了它记下的标记
        self.reply: Optional[str] = None  # 点完它回的那句
        self.image: Optional[QImage] = None  # 对照图用的那一帧

    @property
    def seconds(self) -> Optional[float]:
        """这一步停了多久；还没停完是 None。"""
        return None if self.until is None else self.until - self.at

    def label(self, choice_id: str) -> str:
        for cid, text in self.offered:
            if cid == choice_id:
                return text
        return choice_id

    def head(self) -> str:
        """这一件事的头一句：动作 + 台词。"""
        if self.kind == "recap":
            return f"（前情）它：「{self.spoken or ''}」"
        if self.kind == "reply":
            return f"你点了「{self.label(self.picked or '')}」→ 它：「{self.reply or ''}」"
        step = self.step
        action = ACTION_NAMES.get(step.do, step.do)
        if not step.say:
            return action
        return f"{action}  {NPC_NAMES.get(step.who, '它')}：「{step.say}」"

    def said(self) -> bool:
        """这件事里有没有一句话真的说出来了。"""
        if self.kind == "recap":
            return bool(self.spoken)
        if self.kind == "reply":
            return bool(self.reply)
        if self.kind == "end":
            return False
        return self.spoken is not None or (self.step.who == "snail" and bool(self.step.say))

    def tail(self) -> List[str]:
        """头一句后面跟着说的：停多久、记了什么、顺带发生的事。"""
        out: List[str] = []
        if self.kind == "reply" and self.flag:
            out.append(f"记下标记 {self.flag}")
        elif self.kind == "step" and self.offered:
            out.append("选项：" + " / ".join(f"{cid}「{text}」" for cid, text in self.offered))
        out.extend(self.notes)
        seconds = self.seconds
        if seconds is not None and self.kind != "end":
            out.append(f"停 {seconds:.1f} 秒")
        return out


def skip_reason(step) -> str:
    """这一步为什么被跳过，念成一句话。"""
    if step.if_flag:
        need = "、".join(step.if_flag)
        return f"跳过「{step.say}」（要有标记 {need}）"
    banned = "、".join(step.if_not_flag)
    return f"跳过「{step.say}」（有标记 {banned} 就不放）"


class _Clock:
    """假钟：只在被往前拨的时候走。"""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Preview:
    """把一段剧情放一遍，记下时间线；要画面的话逐帧渲染。"""

    def __init__(
        self,
        stories: Sequence[Story],
        beat: Beat,
        *,
        lang: str = "zh",
        character: str = "",
        variant: str = "",
        flags: Sequence[str] = (),
        recap: bool = False,
        replay: bool = False,
        pick: Sequence[str] = (),
        think: float = 3.0,
        start: Optional[float] = None,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
    ) -> None:
        self.stories = tuple(stories)
        self.beat = beat
        self.lang = lang
        self.requested = character  # 你点名的那只
        # 没点名、或者不认识，就用程序默认的那只（sim 也是这么办的）
        self.character = character if character in characters.ids() else DEFAULT_CHARACTER_ID
        self.width, self.height = int(width), int(height)
        self.pick = tuple(str(p) for p in pick if p)
        self.think = float(think)
        self.replay = bool(replay)
        self.start = float(start if start is not None else parse_moment(DEFAULT_AT, ""))
        self.clk = _Clock(self.start)
        self.events: List[Any] = []  # 总线上发生过的事
        self.calls: List[Tuple[float, Any]] = []  # 引擎每次被问「下一步」：(钟, 交出来的步骤)
        self.entries: List[Entry] = []
        self.entry: Optional[Entry] = None
        self.offered = 0  # 走到第几组选项了
        self.done = False  # 这一段放完了
        self.ended: Optional[Mapping] = None  # pet.story_ended 带的数据
        self.finish_at: Optional[float] = None  # 放完之后再走几拍（把配角的退场走完）
        self.t = 0.0  # 时间线上的此刻（第几秒）
        self.beat_at = 0.0  # 它的下一拍落在第几秒
        self.dt = STEP_SEC
        self.frames = 0
        self.want_sheet = False

        # 剧情进度从零开始，只带上你给的标记
        self.player = StoryPlayer(self.stories)
        for flag in flags:
            self.player.note(str(flag), self.start)
        if recap:  # 本章前面的片段都当作你没看完就跳过去了
            for story in self.stories:
                ids = [other.id for other in story.beats]
                if beat.id in ids:
                    for earlier in story.beats[: ids.index(beat.id)]:
                        self.player.note_skipped(earlier.id)
        asked = self.player.next_step

        def traced():
            step = asked()
            self.calls.append((self.clk(), step))
            return step

        self.player.next_step = traced  # type: ignore[method-assign]

        # 和运行中的程序一样：大脑、总线、节日表。台词从空目录来（不读你的主目录）
        self.bus = EventBus()
        self.bus.subscribe_all(self.events.append)
        self.lines_dir = Path(tempfile.mkdtemp(prefix="deskling-story-lines-"))
        self.sim = PetSim(
            character,
            variant or None,
            config=config_from_dict({}, env={}),
            linebook=LineBook(self.lines_dir),
            bus=self.bus,
            rng=random.Random(7),  # 种子定下来：每次预览一模一样
            clock=self.clk,
            story=self.player,
            festivals=FestivalEngine(),  # 只读内置的节日表，不碰主目录
        )
        self.sim.PAUSE_CHANCE = 0.0  # 别让它自己停下来

        def still() -> bool:
            return False  # 不问这台机器的系统设置（有的 CI 机器关了动画）

        npc = NpcWindow(reduced_motion=still, clock=self.clk, carrying="letter")
        decor = DecorWindow(reduced_motion=still, clock=self.clk)
        fu = DecorWindow(reduced_motion=still, clock=self.clk)
        choice = ChoiceBubble(
            timeout_sec=self.sim.CHOICE_WAIT_SEC, reduced_motion=still, clock=self.clk
        )
        self.window = PetWindow(
            self.sim,
            SoundPlayer(play=lambda path, volume=1.0: True),  # 不出声
            idle_fn=lambda: 0.0,  # 你一直在电脑前
            clock=self.clk,
            bus=self.bus,
            npc=npc,
            decor=decor,
            fu=fu,
            choice=choice,
            reduced_motion=False,
        )
        # 虚拟屏幕：窗口按它决定活动范围和配角、选项的位置，渲染出来就是 width × height
        self.window.screen_rect = lambda: QRect(0, 0, self.width, self.height)
        self.sim.attach_sink(self.window)
        feet = (self.width * 3 // 5, self.height + 1)  # 站在偏右一点的屏幕底边
        self.sim.place_at(*feet)
        self.window.move(*self.window._window_pos_for_feet(*feet))
        self.guarded = (pet_window, npc_window, decor_window, choice_bubble)
        for module in self.guarded:
            module._GUARD_ERRORS.clear()  # noqa: SLF001 - 预览出错了要自己报，不能被悄悄吞掉

    def close(self) -> None:
        """收摊：窗口停掉、舞台收干净、临时目录删掉。放完了本来就会做，这里兜个底。"""
        if getattr(self, "window", None) is not None:
            self.window.stop()
        if getattr(self, "lines_dir", None) is not None:
            shutil.rmtree(self.lines_dir, ignore_errors=True)

    # ---- 跑
    def run(
        self, *, frames_dir: Optional[Path] = None, sheet: bool = False, fps: float = 8.0
    ) -> None:
        """放一遍。给了 ``frames_dir`` 就每一帧存成 PNG；``sheet`` 是给对照图留截图。"""
        self.want_sheet = sheet
        try:
            self.window.start()
            self.window.anim_timer.stop()  # 它的主循环停掉，改由这里一拍一拍地推
            if not self.sim.start_scene(self.beat, self.start, replay=self.replay):
                raise RuntimeError("这一段开不了场（它正被拎着，或者在专注里）")
            self.absorb(0, 0)
            if frames_dir is None:
                while self.keep_going():  # 对照图的截图在 tick 里自己截
                    self.tick()
            else:
                frame = 0
                while self.keep_going():
                    now = frame / fps
                    while self.beat_at <= now + 1e-9 and self.keep_going():
                        self.tick()
                    self.canvas().save(str(frames_dir / f"frame_{frame:04d}.png"))
                    frame += 1
                self.frames = frame
        finally:
            self.window.stop()
        errors = [err for module in self.guarded for err in module.guard_errors()]
        for module in self.guarded:
            module._GUARD_ERRORS.clear()  # noqa: SLF001
        if errors:
            raise RuntimeError(
                "窗口层出了错：" + "; ".join(f"{name}: {detail}" for name, detail in errors)
            )

    def keep_going(self) -> bool:
        if self.t >= LIMIT_SEC:
            return False
        if not self.done:
            return True
        return self.finish_at is not None and self.t < self.finish_at

    def tick(self) -> None:
        """推一拍：钟往前拨，窗口照常走一拍，配角、选项的小窗跟着走，再把这一拍记下来。"""
        self.clk.advance(self.dt)
        call_mark, event_mark = len(self.calls), len(self.events)
        self.window.tick()
        for widget in (self.window.npc, self.window.decor, self.window.fu):
            if widget.animating:  # 它们自己的定时器在这里不会跳：替它们走一拍
                widget.advance_for_test(0)
        if self.window.choice.showing:
            self.window.choice.advance_for_test(0)  # 只为让它自己发现「到点了」
        self.t = self.clk() - self.start
        self.absorb(call_mark, event_mark)
        entry = self.entry
        if (
            entry is not None
            and entry.kind == "step"
            and entry.offered
            and entry.picked is None
            and self.t - entry.at + 1e-9 >= self.think
        ):
            wanted = self.plan(entry)
            if wanted is not None and self.window.choice.showing:
                call_mark, event_mark = len(self.calls), len(self.events)
                index = self.window.choice.option_ids.index(wanted)
                self.window.choice.buttons[index].click()  # 你点了
                self.absorb(call_mark, event_mark)
        if self.want_sheet and self.entry is not None:
            self.capture(self.entry)
        self.dt = self.sim.anim_ms / 1000.0
        self.beat_at = round(self.beat_at + self.dt, 6)

    def plan(self, entry: Entry) -> Optional[str]:
        """这一组选项点哪个：``--pick`` 里第几组就写第几个，没写到的组点第一个；
        写了 ``none`` 就一直不点。写的 id 这一组里没有，退回第一个。"""
        if "none" in self.pick:
            return None
        ids = [cid for cid, _text in entry.offered]
        wanted = self.pick[self.offered] if self.offered < len(self.pick) else ""
        self.offered += 1
        if wanted and wanted not in ids:
            entry.notes.append(f"这一组里没有选项「{wanted}」，改点第一个")
            wanted = ""
        return wanted or (ids[0] if ids else None)

    def absorb(self, call_mark: int, event_mark: int) -> None:
        """把刚才那一拍里引擎交出来的步骤、总线上发生的事，记到时间线上。"""
        calls = self.calls[call_mark:]
        if self.done and not calls:
            return
        t = self.t
        if calls:
            self.close_entry(t)
            last = calls[-1][1]
            self.entry = Entry("step", t, last) if last is not None else Entry("end", t)
            self.entries.append(self.entry)
            self.entry.notes.extend(skip_reason(step) for _at, step in calls[:-1])
        entry = self.entry
        said: List[str] = []
        picked: Optional[Mapping] = None
        for event in self.events[event_mark:]:
            kind, data = event.type, event.data
            if kind == "pet.said":
                said.append(str(data.get("text") or ""))
            elif entry is None:
                continue
            elif kind == "pet.npc":
                who = NPC_NAMES.get(str(data.get("npc") or ""), str(data.get("npc")))
                entry.notes.append(f"{who}上场" if data.get("on") else f"{who}退场")
            elif kind == "pet.item_given":
                item = self.player.find_item(str(data.get("item") or ""))
                if item is not None:
                    label = f"{item.emoji} {item.label(self.lang)}".strip()
                    entry.notes.append(f"送你：{label}")
            elif kind == "pet.choices":
                entry.offered = [(str(i), str(text)) for i, text in data.get("options") or ()]
                # 选项写在脚边的小药丸里，放不下的字真机上会被省略。这里量的是真字体：
                # 说出来的就是真机上的样子（校验器只按字估）
                shown = [button.text() for button in self.window.choice.buttons]
                for (_cid, text), cut in zip(entry.offered, shown):
                    if cut and cut != text:
                        entry.notes.append(f"「{text}」放不进药丸，真机上显示成「{cut}」")
            elif kind == "pet.choice_made":
                picked = data
            elif kind == "pet.story_ended":
                self.ended = data
        if picked is not None and entry is not None and entry.kind == "step":
            entry.picked = str(picked.get("choice") or "")
            self.close_entry(t)
            reply = Entry("reply", t)
            reply.offered, reply.picked = list(entry.offered), entry.picked
            reply.flag = str(picked.get("flag") or "")
            reply.reply = said[-1] if said else ""
            entry = self.entry = reply
            self.entries.append(reply)
        elif said and entry is not None and entry.kind in ("recap", "step") and entry.spoken:
            if entry.kind == "recap":  # 上一句前情说完了，这是下一句
                self.close_entry(t)
                entry = self.entry = Entry("recap", t)
                self.entries.append(entry)
            entry.spoken = said[-1]
        elif said and entry is not None and entry.kind in ("recap", "step"):
            entry.spoken = said[-1]
        elif said and entry is None:
            entry = self.entry = Entry("recap", t)
            entry.spoken = said[-1]
            self.entries.append(entry)
        if calls and entry is not None and entry.kind == "step" and entry.spoken is None:
            step = entry.step
            if step.say and step.who != "snail":
                entry.notes.append("这句没说出口（它说话的规矩这时候没放行）")
        if self.ended is not None and not self.done:
            self.done = True
            leaving = self.window.npc.on_stage
            self.finish_at = t + (LEAVE_SEC + 0.4 if leaving else 0.3)
            last = self.entries[-1]
            if last.kind == "end":
                last.until = t
                if self.ended.get("skipped"):
                    last.notes.insert(0, "（这一段是被打断的，算跳过）")

    def close_entry(self, t: float) -> None:
        """手里这件事到此为止。"""
        entry = self.entry
        if entry is None or entry.until is not None:
            return
        entry.until = t
        if entry.offered and entry.picked is None:
            entry.notes.append(
                f"你没选：选项摆到点自己收起来了（{self.sim.CHOICE_WAIT_SEC:.0f} 秒），接着往下放"
            )
        self.capture(entry, force=True)

    def capture(self, entry: Entry, force: bool = False) -> None:
        """对照图要用的那一帧：这一步开始一会儿之后截（气泡长出来了、姿势摆上了）。"""
        if not self.want_sheet or entry.image is not None or entry.kind == "end":
            return
        delay = CAPTURE_SEC
        if entry.offered:  # 别等你点：点之前截
            delay = min(delay, max(0.5, self.think - 0.3))
        if force or self.t - entry.at + 1e-9 >= delay:
            entry.image = self.canvas().scaled(
                TILE_W,
                max(1, round(TILE_W * self.height / self.width)),
                Qt.IgnoreAspectRatio,
                Qt.SmoothTransformation,
            )
            entry.image.setDevicePixelRatio(1.0)  # 缩成了一格大的位图：按像素铺，别再放大

    # ---- 画面
    def canvas(self) -> QImage:
        """此刻的整块虚拟屏幕：画出来的桌面，加上配角、节日小物、桌宠、选项各自的小窗。"""
        dpr = self.window.devicePixelRatioF()  # 实际放大几倍（QT_SCALE_FACTOR 管着）
        image = QImage(
            int(round(self.width * dpr)),
            int(round(self.height * dpr)),
            QImage.Format_ARGB32_Premultiplied,
        )
        image.setDevicePixelRatio(dpr)
        image.fill(Qt.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.Antialiasing, True)
        grad = QLinearGradient(0, 0, 0, self.height)
        grad.setColorAt(0, QColor(*DESK_TOP))
        grad.setColorAt(1, QColor(*DESK_BOTTOM))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRect(QRectF(0, 0, self.width, self.height))
        p.setBrush(QColor(255, 255, 255, 20))  # 脚下一条淡淡的线：看得出它站在屏幕底边
        p.drawRect(QRectF(0, self.height - 3, self.width, 3))
        for widget in (self.window.decor, self.window.fu, self.window.npc, self.window):
            if widget.isVisible():
                p.drawPixmap(widget.pos(), widget.grab())
        choice = self.window.choice
        if choice.showing:
            p.drawPixmap(choice.pos(), choice.grab())
        p.end()
        return image

    def make_sheet(self, path: Path) -> int:
        """对照图：时间线上每件事一格，格子底下写「动作 + 台词」。返回一共几格。"""
        tiles = [entry for entry in self.entries if entry.image is not None]
        if not tiles:
            return 0
        tile_h = tiles[0].image.height()
        columns = min(COLUMNS, len(tiles))
        rows = math.ceil(len(tiles) / columns)
        sheet = QImage(columns * TILE_W, rows * (tile_h + CAPTION_H), QImage.Format_ARGB32)
        sheet.fill(QColor(24, 27, 36))
        p = QPainter(sheet)
        p.setFont(ui_font(12))
        metrics = QFontMetrics(p.font())
        for n, entry in enumerate(tiles):
            x, y = (n % columns) * TILE_W, (n // columns) * (tile_h + CAPTION_H)
            p.drawImage(QPoint(x, y), entry.image)
            captions = (
                (f"{entry.at:.1f} 秒  {entry.head()}", QColor(238, 241, 246)),
                ("；".join(entry.tail()), QColor(160, 168, 182)),
            )
            for row, (text, color) in enumerate(captions):
                p.setPen(color)
                p.drawText(
                    QRect(x + 8, y + tile_h + row * 22, TILE_W - 16, 22),
                    int(Qt.AlignLeft | Qt.AlignVCenter),
                    metrics.elidedText(text, Qt.ElideRight, TILE_W - 16),
                )
        p.end()
        path.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(str(path))
        return len(tiles)

    # ---- 念出来
    def timeline(self) -> List[str]:
        """终端里按时间线打印的那几行。"""
        out: List[str] = []
        for entry in self.entries:
            out.append(f"{entry.at:6.1f} 秒  {self.head_text(entry)}")
            out.extend(f"          {note}" for note in entry.tail())
        return out

    def head_text(self, entry: Entry) -> str:
        if entry.kind != "end":
            return entry.head()
        total = entry.until if entry.until is not None else self.t
        if self.ended is not None and self.ended.get("replay"):
            return f"结束：这是回看，不动进度。一共 {total:.1f} 秒"
        if self.ended is not None and self.ended.get("skipped"):
            return f"结束：这一段被打断了，算跳过。一共 {total:.1f} 秒"
        return f"结束：这一段算看过了。一共 {total:.1f} 秒"

    def counts(self) -> Tuple[int, int, int]:
        """(走到了第几步, 真放出来几句, 其中跳过了几步)。"""
        steps = [entry for entry in self.entries if entry.kind == "step"]
        skipped = sum(note.startswith("跳过「") for entry in steps for note in entry.notes)
        spoken = sum(entry.said() for entry in self.entries)
        return len(steps), spoken, skipped


# ---------------------------------------------------------------- 入口
def describe_pick(pick: Sequence[str], think: float) -> str:
    """你打算怎么点选项，念成一句话。"""
    wait = think >= PetSim.CHOICE_WAIT_SEC
    head = f"想 {think:g} 秒再点" if not wait else "想得太久，等于一直不点"
    if "none" in pick:
        return f"一直不点，等它自己收起来（{head}）"
    if pick:
        named = "、".join(pick)
        return f"按顺序点 {named}（没写到的组点第一个），{head}"
    return f"每一组都点第一个，{head}"


def header(preview: Preview) -> str:
    """开头那几行：放的是哪一段、它在真机上什么时候放、你给了它什么。"""
    check = _story_check()
    beat, sim, player = preview.beat, preview.sim, preview.player
    lang = "English" if preview.lang.startswith("en") else "中文"
    when = time.strftime("%H:%M", time.localtime(preview.start))
    out = [
        f"预览 {beat.id}「{beat.title}」  {sim.character_id}/{sim.variant}  {lang}  从 {when} 开讲"
    ]
    if preview.requested and preview.requested != preview.character:  # 点名了，但不认识
        out.append(
            f"（不认识角色「{preview.requested}」，换成了 {sim.character_id}。"
            f"有的是：{'、'.join(characters.ids())}）"
        )
    chapter = next((story for story in preview.stories if beat in story.beats), None)
    moments = "、".join(check.MOMENT_NAMES.get(m, m) for m in beat.moments)
    conditions = check.trigger_conditions(
        beat,
        preview.stories,
        check.festival_table(),
        first=chapter is not None and chapter.beats[0] is beat,
    )
    out.append(
        f"真机上什么时候放：{moments}"
        + (f"；{'；'.join(conditions)}" if conditions else "")
        + "。这里不管这些：你点了名，它就放（全部片段的条件看 story_check.py list）"
    )
    setup = ["已有的标记：" + ("、".join(sorted(player.flags)) or "没有")]
    if preview.replay:
        setup.append("当作回看：不显示选项，不动进度")
    else:
        setup.append("选项：" + describe_pick(preview.pick, preview.think))
    if player.skipped:
        setup.append(f"本章前面 {len(player.skipped)} 段当作你跳过了（开讲前补前情）")
    out.append("  ｜  ".join(setup))
    if not beat.for_character(sim.character_id):
        out.append("提醒：这一段不是写给这只桌宠的，真机上它看不到。你点了名，才放给你看。")
    return "\n".join(out)


def main(
    beat_id: str,
    files: Sequence[Path] = (),
    *,
    lang: str = "zh",
    character: str = "",
    variant: str = "",
    flags: Sequence[str] = (),
    recap: bool = False,
    replay: bool = False,
    pick: Sequence[str] = (),
    think: float = 3.0,
    at: str = DEFAULT_AT,
    date: str = "",
    frames_dir: Optional[Path] = None,
    sheet: Optional[Path] = None,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    scale: float = DEFAULT_SCALE,
    fps: float = 8.0,
    out: Callable[[str], None] = print,
) -> int:
    """把 ``beat_id`` 这一段放一遍。返回退出码：放完了 0，参数不对或者没有这一段 2，
    放的过程中出了错 1。``out`` 是往哪儿打印（默认终端）。"""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    check = _story_check()
    try:
        start = parse_moment(at, date)
        if not beat_id:
            raise ValueError("要点名一段：preview 片段id")
        if think < 0:
            raise ValueError("--think 不能是负数")
        if fps <= 0:
            raise ValueError("--fps 要大于 0")
        if scale <= 0:
            raise ValueError("--scale 要大于 0")
        if width < 320 or height < 200:
            raise ValueError("虚拟屏幕太小了（至少 320 × 200）")
    except ValueError as e:
        out(f"参数不对：{e}")
        return 2
    if not files:
        files = check.story_files(())
    stories, skipped = check.open_stories(list(files), lang)
    beat = next((b for story in stories for b in story.beats if b.id == beat_id), None)
    if beat is None:
        ids = ", ".join(b.id for story in stories for b in story.beats)
        out(f"没有「{beat_id}」这一段。有的是：{ids or '（一份都没读到）'}")
        if skipped:
            out(f"（这几份读不出片段：{'、'.join(skipped)}；先跑一遍校验）")
        return 2
    ensure_app(scale)
    previous = i18n.language()
    i18n.set_language(lang)
    preview = Preview(
        stories,
        beat,
        lang=lang,
        character=character,
        variant=variant,
        flags=flags,
        recap=recap,
        replay=replay,
        pick=pick,
        think=think,
        start=start,
        width=width,
        height=height,
    )
    try:
        restore = hush_offscreen()
        try:
            out(header(preview))
            out("")
            folder = frames_dir / beat_id if frames_dir is not None else None  # 一段一个目录
            if folder is not None:
                folder.mkdir(parents=True, exist_ok=True)
            failure = ""
            try:
                preview.run(frames_dir=folder, sheet=sheet is not None, fps=fps)
            except RuntimeError as e:  # 放到一半出的事：已经放出来的照旧打印
                failure = str(e)
            lines = preview.timeline()
            for line in lines:
                out(line)
            if not preview.done and not failure:
                out(f"放了 {LIMIT_SEC:.0f} 秒还没放完，先停在这里。")
            if sheet is not None:
                tiles = preview.make_sheet(sheet)
                out("")
                # 路径打成教材里能照着敲的样子：分隔符跟教程一致，不用系统的那个
                out(f"对照图：{Path(sheet).as_posix()}（{tiles} 格）")
            if folder is not None:
                (folder / "timeline.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
                out(f"每一帧：{folder.as_posix()}（{preview.frames} 帧）")
            steps, spoken, skipped_steps = preview.counts()
            out("")
            out(f"走到了第 {steps} 步、放出来 {spoken} 句（跳过 {skipped_steps} 步）。")
            if failure:
                out("")
                out(f"预览出错：{failure}")
                return 1
            return 0
        finally:
            restore()
    finally:
        preview.close()
        i18n.set_language(previous)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ""))
