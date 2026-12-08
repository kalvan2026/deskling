#!/usr/bin/env python3
"""量一量「它对鼠标有反应」这一帧要多花多少：眼珠跟着看、耳朵动一下、点一下压扁再弹起。

    python scripts/measure_feedback.py                     三种角色、每种形态都量
    python scripts/measure_feedback.py --frames 1000       每种情况多画几帧（默认 400）
    python scripts/measure_feedback.py --character cat     只量一种角色
    QT_SCALE_FACTOR=2 python scripts/measure_feedback.py   按 2 倍屏量（Retina）

做法：窗口走 offscreen 平台，装配一只真实的 PetWindow（不出声、不联网、不碰主目录），
让它站在发呆里，把一帧完整地画到一张图上（QWidget.grab()）。每种情况先画几十帧热身
（第一次取帧要把这只的全部状态渲染出来，是一次性的），再画几百帧计时：

  平时      眼珠居中、耳朵不动、没被点
  眼珠看    鼠标停在它右边不远处，眼珠朝它偏一点（这个方向已经画过，直接从缓存里拿）
  动耳朵    鼠标在它身上停了一下之后的那六帧
  压扁      点了一下，一拍之后压得最狠的那一帧
  减弱动态  系统开了「减弱动态效果」，鼠标在旁边、耳朵刚要动、刚被点过

后四种减去「平时」，就是这一帧多花的。另外量三样不按帧算的：鼠标挪到一个没看过的
方向，要现画一帧；动耳朵那六帧是跟着角色一起渲染的；每一拍算一遍「画面上该有什么」
（眼神是其中一步）。

量之前先确认每种情况真的摆出来了（眼珠真偏了、耳朵真在动、真压扁了），减弱动态效果
下画面要和平时的同一张。哪一条不成立就不只是开销的问题了。

读数的时候记住：
- 画到一张图上，不经过系统的窗口合成，和画到屏幕上不会一模一样。看量级、比前后。
- 卡顿看的是最慢的那几帧，所以中位数旁边都带着最慢的 5%。
- 帧是按屏幕的倍率渲染的：Retina 屏用 QT_SCALE_FACTOR=2 再量一遍，像素是四倍。

退出码：0 正常；1 一行都没量出来（装配不起来，或者量到一半出错）；2 参数不对，
或者哪种情况没量成（没摆出来，或者减弱动态效果下画面变了）。
"""

import argparse
import dataclasses
import os
import statistics
import sys
import tempfile
import time
from functools import partial
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

# Windows 控制台默认 ANSI 代码页，打不出中文；stdout 是管道时也一样。切成 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

# 不真的画到屏幕上。要在 Qt 被导入之前设好。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling.core import paths  # noqa: E402

WARMUP_FRAMES = 30  # 每种情况开头的热身帧数：一次性的活儿都在这里干完
SLOW_SHARE = 0.05  # 「最慢的」报的是最慢的这么多
STEP_SEC = 0.07  # 主循环一拍（秒）：点了一下之后一拍压得最狠
REPEATS = 15  # 只发生一次的那几样，各重复几遍取中位数
BUILT_IN = ("cat", "duck", "penguin")
NO_NAPS = {"behavior": {"nap_chance": 0.0}, "sleep": {"idle_sleep_sec": 0}}  # 不打盹、不自己睡
# 每种情况 → 报告里的叫法（补齐到一样宽）
LABELS = {
    "plain": "平时　　",
    "look": "眼珠看　",
    "wiggle": "动耳朵　",
    "press": "压扁　　",
    "still": "减弱动态",
}


@dataclasses.dataclass
class Row:
    """一只桌宠的读数。时间都是毫秒；「中位数 / 最慢」是那一堆帧的正中间和最慢的 5% 的起点。"""

    who: str  # 形态的全名，比如「橘猫弟弟」
    every: Dict[str, Tuple[float, float]]  # 五种情况各画了几百帧
    glance: float  # 鼠标挪到没看过的方向，现画一帧
    ears: float  # 动耳朵那六帧（连同镜像）渲染多久
    whole: float  # 这只全部的画从头渲染一次
    tick: Tuple[float, float]  # 每一拍算一遍画面上该有什么
    size: Tuple[int, int]  # 窗口多大（逻辑像素）
    ratio: float  # 几倍屏
    tick_ms: int  # 主循环多少毫秒一拍
    problems: List[str]  # 哪种情况没摆出来；空列表 = 都量成了


def spread(samples: Sequence[float]) -> Tuple[float, float]:
    """一堆秒数 → (中位数, 最慢的 SLOW_SHARE 的起点)，换算成毫秒。一个都没有是 (0, 0)。

    最慢的那一档至少算一帧；不到一帧的（一百帧里只有四帧慢）就不算它，不往大了报。"""
    ordered = sorted(samples)
    if not ordered:
        return (0.0, 0.0)
    slowest = min(len(ordered), max(1, round(len(ordered) * SLOW_SHARE)))
    return ordered[len(ordered) // 2] * 1000.0, ordered[len(ordered) - slowest] * 1000.0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="量桌宠对鼠标有反应时每帧多花多少")
    parser.add_argument("--frames", type=int, default=400, help="每种情况画几帧（默认 400）")
    parser.add_argument("--character", choices=BUILT_IN, help="只量这一种角色")
    args = parser.parse_args(argv)
    if args.frames < 1:
        parser.error("--frames 要大于 0")
    return args


def who_to_measure(character: Optional[str]) -> List[Tuple[str, str]]:
    """要量的 (角色, 形态)：三种内置角色，每种的全部形态；给了 ``character`` 就只量它。"""
    from deskling.characters import find, registered

    wanted = [find(character)] if character else [ch for ch in registered() if ch.id in BUILT_IN]
    return [(ch.id, variant.id) for ch in wanted for variant in ch.variants]


def paint_seconds(
    window,
    frames: int,
    dress: Optional[Callable[[int], None]] = None,
    clock: Callable[[], float] = time.perf_counter,
) -> List[float]:
    """画 ``frames`` 帧，返回每一帧花了多少秒。``dress(i)`` 在每帧之前把窗口摆成要量的样子。
    先热身 WARMUP_FRAMES 帧，不算在内。"""
    for i in range(WARMUP_FRAMES):
        if dress is not None:
            dress(i)
        window.grab()
    out = []
    for i in range(frames):
        if dress is not None:
            dress(i)
        started = clock()
        window.grab()
        out.append(clock() - started)
    return out


def one_shot_ms(
    action: Callable[[], None],
    repeat: int = REPEATS,
    clock: Callable[[], float] = time.perf_counter,
) -> float:
    """``action`` 每遍做一件费时的事（缓存由它自己先清掉），重复几遍，返回中位数（毫秒）。"""
    spent = []
    for _ in range(max(1, repeat)):
        started = clock()
        action()
        spent.append(clock() - started)
    return statistics.median(spent) * 1000.0


# ---------------------------------------------------------------- 一只装配好的桌宠
class StandInCursor:
    """替身光标：想让鼠标在哪儿就在哪儿（不碰真的鼠标）。"""

    at = (0, 0)

    @classmethod
    def pos(cls):
        from PySide6.QtCore import QPoint

        return QPoint(*cls.at)


class SilentPlayer:
    """不出声的叫声播放器：窗口只会用到这两个。"""

    def play(self, character_id, *args, **kwargs):
        return True

    def purr(self, level, *args, **kwargs):
        pass


class Clock:
    """拨得动的时钟：量的时候它不走，每一帧画的都是同一个瞬间。"""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@dataclasses.dataclass
class Pet:
    """装配好的一只桌宠，和量的时候用得着的几样。"""

    window: object
    sim: object
    clock: Clock
    character: object
    variant: str
    real_cursor: object  # 窗口模块原来用的 QCursor：收尾的时候放回去


def build(character_id: str, variant_id: str) -> Pet:
    """装配一只站在发呆里的桌宠：不出声、不联网、不做发呆小动作、什么都不戴。
    窗口问「鼠标在哪」时拿到的是替身光标。用完要调 ``shut``。"""
    import random

    from PySide6.QtWidgets import QApplication

    from deskling.behavior.festivals import FestivalEngine
    from deskling.behavior.foods import FoodBook
    from deskling.behavior.sim import PetSim
    from deskling.characters import find
    from deskling.core.config import config_from_dict
    from deskling.core.events import EventBus
    from deskling.ui import pet_window
    from deskling.ui.choice_bubble import ChoiceBubble
    from deskling.ui.decor_window import DecorWindow
    from deskling.ui.npc_window import NpcWindow

    QApplication.instance() or QApplication(["measure_feedback"])
    still = lambda: False  # noqa: E731 - 不问系统的「减弱动态效果」：量哪种情况由脚本说了算
    clk = Clock(time.mktime((2027, 3, 3, 15, 0, 0, 0, 0, -1)))  # 一年里平平常常的一个下午
    bus = EventBus()
    sim = PetSim(
        character_id,
        variant_id,
        rng=random.Random(5),
        clock=clk,
        bus=bus,
        config=config_from_dict(NO_NAPS, env={}),
        foods=FoodBook.load(None),
        festivals=FestivalEngine(enabled=True),
    )
    window = pet_window.PetWindow(
        sim,
        SilentPlayer(),
        idle_fn=lambda: 0.0,  # 0 秒 = 主人一直在动键鼠
        clock=clk,
        bus=bus,
        npc=NpcWindow(reduced_motion=still, clock=clk),
        decor=DecorWindow(reduced_motion=still, clock=clk),
        fu=DecorWindow(reduced_motion=still, clock=clk),
        choice=ChoiceBubble(reduced_motion=still, clock=clk),
    )
    sim.attach_sink(window)
    real_cursor = pet_window.QCursor
    pet_window.QCursor = StandInCursor  # 靠的就是这个名字；它改了名，量出来就不对
    try:
        sim.set_state("idle", duration=3600.0)
        window.show()
        window._update_look(clk())
    except BaseException:
        pet_window.QCursor = real_cursor
        raise
    return Pet(window, sim, clk, find(character_id), variant_id, real_cursor)


def shut(pet: Pet) -> None:
    """收尾：停主循环、关窗口、把 QCursor 放回去。没写过盘，不用管存档。"""
    from PySide6.QtCore import QCoreApplication, QEvent

    from deskling.ui import pet_window

    pet.window.stop()
    pet.window.close()
    for widget in (pet.window.npc, pet.window.decor, pet.window.fu, pet.window.choice):
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    pet_window.QCursor = pet.real_cursor


# ---------------------------------------------------------------- 把窗口摆成各种样子
def plain(pet: Pet, i: int = 0) -> None:
    """平时：眼珠居中、耳朵不动、没被点、没开减弱动态效果。其它几种都从这里出发。"""
    win = pet.window
    win._reduced_motion = False
    win._gaze = (0, 0)
    win._wiggle = 0
    win._pose = None
    win._pressed_at = float("-inf")


def _cursor_beside(pet: Pet, dx: int = 150) -> None:
    """鼠标停在离它眼睛右边 dx 像素的地方，窗口照平时那样算一遍眼珠该往哪看。"""
    from PySide6.QtCore import QPoint

    from deskling.layout import PAD, SW

    win = pet.window
    at = win.mapToGlobal(QPoint(PAD + SW // 2 + 8 + dx, win._feet_y() - 46))
    StandInCursor.at = (at.x(), at.y())
    win._update_look(pet.clock())


def look(pet: Pet, i: int = 0) -> None:
    """眼珠看：鼠标在它右边不远处，眼珠朝右偏一点。"""
    plain(pet)
    _cursor_beside(pet)


def wiggle(pet: Pet, i: int = 0) -> None:
    """动耳朵：和鼠标在它身上停了一下之后一样，六帧轮流。平时是窗口一拍一拍数出来的
    （``_count_pose``），这里直接摆到第 i 帧。"""
    from deskling.ui.pet_window import WIGGLE_TICKS

    plain(pet)
    win = pet.window
    win._wiggle = WIGGLE_TICKS + 1
    win._pose = "ear_wiggle"
    win._pose_ticks = i % WIGGLE_TICKS


def press(pet: Pet, i: int = 0) -> None:
    """压扁：一拍之后，压得最狠的那一帧。"""
    plain(pet)
    pet.window._pressed_at = pet.clock() - STEP_SEC


def still(pet: Pet, i: int = 0) -> None:
    """减弱动态：系统开了「减弱动态效果」，鼠标在旁边、耳朵刚要动、刚被点了一下。
    三样走的都是平时的代码：开了这个开关，它们自己什么都不做。"""
    plain(pet)
    win = pet.window
    win._reduced_motion = True
    _cursor_beside(pet)
    win.wiggle_ears()
    win._pressed_at = pet.clock() - STEP_SEC


DRESS: Dict[str, Callable[[Pet, int], None]] = {
    "plain": plain,
    "look": look,
    "wiggle": wiggle,
    "press": press,
    "still": still,
}


def picture(pet: Pet):
    """此刻画出来的一帧。"""
    return pet.window.grab().toImage()


def check(pet: Pet, calm) -> List[str]:
    """先确认每种情况真的摆出来了。返回问题（空列表 = 没问题）。

    量的是「摆出来了要多花多少」，要是压根没摆出来，量到的就是平时。减弱动态效果那一种
    反过来：画面必须和平时的同一张（``calm``）。
    """
    win, now = pet.window, pet.clock()
    problems = []

    look(pet)
    if win._gaze == (0, 0):
        problems.append("眼珠没有朝鼠标看：鼠标的位置没传到窗口里")
    elif picture(pet) == calm:
        problems.append("眼珠看了，画面却没变")

    wiggle(pet, 1)  # 第 2 帧：首尾两帧本来就和平时的重合
    if win._visual_state(now) != "ear_wiggle":
        problems.append("耳朵没有动：这一只没有「动耳朵」这套帧")
    elif picture(pet) == calm:
        problems.append("耳朵在动，画面却没变")

    press(pet)
    if win._body_scale(now) == (1.0, 1.0):
        problems.append("点了一下没有压扁")
    elif picture(pet) == calm:
        problems.append("压扁了，画面却没变")

    still(pet)
    moving = (
        win._gaze != (0, 0),  # 眼珠还在跟着鼠标
        win._visual_state(now) != "idle",  # 耳朵还在动
        win._body_scale(now) != (1.0, 1.0),  # 还压着
    )
    if any(moving):
        problems.append("减弱动态效果下还有东西在动（眼珠、耳朵或者压扁）")
    elif picture(pet) != calm:
        problems.append("减弱动态效果下画面和平时的不一样")

    plain(pet)
    return problems


def measure_frames(pet: Pet, frames: int) -> Dict[str, Tuple[float, float]]:
    """五种情况各画 ``frames`` 帧。"""
    out = {}
    for name, dress in DRESS.items():
        out[name] = spread(paint_seconds(pet.window, frames, partial(dress, pet)))
    return out


def measure_once(pet: Pet, repeat: int = REPEATS) -> Tuple[float, float, float]:
    """三样不按帧算的（毫秒）：换个方向现画一帧、动耳朵那六帧、这只全部的画。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTransform

    from deskling.render.poses import POSES
    from deskling.render.sprites import SpriteBank, render_frame, sprites

    win, (ch, variant) = pet.window, (pet.character, pet.variant)
    bank = sprites(max(1.0, float(win.devicePixelRatioF())))

    def a_new_direction() -> None:
        plain(pet)
        win._gaze = (0, 1)  # 换一个方向：往下看
        bank.drop_cached()  # 当作这个方向从没看过
        win.grab()

    def the_wiggle() -> None:
        for pose in POSES["ear_wiggle"]:  # 图库里朝左的那些是朝右的镜像出来的
            pm = render_frame(ch, variant, pose, dpr=bank.dpr)
            pm.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation)

    def the_whole_pet() -> None:
        SpriteBank(dpr=bank.dpr).frames(ch.id, variant, "idle")  # 一只新图库：这一组从头渲染

    return (
        one_shot_ms(a_new_direction, repeat),
        one_shot_ms(the_wiggle, repeat),
        one_shot_ms(the_whole_pet, max(3, repeat // 3)),
    )


def measure_a_tick(pet: Pet, ticks: int = 400) -> Tuple[float, float]:
    """每一拍算一遍「画面上该有什么」：中位数和最慢的 5%（毫秒）。鼠标就停在它旁边。"""
    win, clk = pet.window, pet.clock
    look(pet)
    spent = []
    for _ in range(ticks):
        clk.now += STEP_SEC
        started = time.perf_counter()
        win._update_look(clk())
        spent.append(time.perf_counter() - started)
    return spread(spent)


def measure(character_id: str, variant_id: str, frames: int) -> Row:
    """装配、自检、量、收尾。"""
    pet = build(character_id, variant_id)
    try:
        plain(pet)
        problems = check(pet, picture(pet))
        every = measure_frames(pet, frames)
        glance, ears, whole = measure_once(pet)
        tick = measure_a_tick(pet)
        win = pet.window
        return Row(
            who=pet.character.role_name(variant_id),
            every=every,
            glance=glance,
            ears=ears,
            whole=whole,
            tick=tick,
            size=(win.width(), win.height()),
            ratio=max(1.0, float(win.devicePixelRatioF())),
            tick_ms=pet.sim.anim_ms,
            problems=problems,
        )
    finally:
        shut(pet)


def report(rows: Sequence[Row], frames: int) -> str:
    """几段纯文本，最后一句是最该记住的。"""
    first = rows[0]
    lines = [
        f"每帧画多久：毫秒，中位数 / 最慢的 {SLOW_SHARE:.0%}。每种情况画 {frames} 帧。"
        f"窗口 {first.size[0]}×{first.size[1]}，{first.ratio:g} 倍屏。"
    ]
    extras: List[Tuple[str, float]] = []  # 三种反应各自比平时多出来多少
    slows: List[Tuple[str, float]] = []  # 三种反应各自最慢的 5%
    for row in rows:
        lines.append(f"  {row.who}")
        base, base_slow = row.every["plain"]
        for name, label in LABELS.items():
            mid, slow = row.every[name]
            extra = "" if name == "plain" else f"    比平时 {mid - base:+.3f}"
            lines.append(f"    {label} {mid:.3f} / {slow:.3f}{extra}")
            if name not in ("plain", "still"):
                extras.append((f"{row.who}·{label.strip()}", mid - base))
                slows.append((f"{row.who}·{label.strip()}", slow))
        lines.append(
            f"    只此一次  换个方向现画一帧 {row.glance:.1f}；"
            f"动耳朵那六帧 {row.ears:.1f}（它全部的画 {row.whole:.0f}）"
        )
        lines.append(f"    每一拍　　算一遍画面上该有什么 {row.tick[0]:.3f} / {row.tick[1]:.3f}")
    tick_ms = max(row.tick_ms for row in rows)
    who, extra = max(extras, key=lambda item: item[1])
    slow_who, slow = max(slows, key=lambda item: item[1])
    lines.append(
        f"比平时多出来的，中位数最多的是「{who}」，每帧 {extra:+.3f} 毫秒；"
        f"三种反应里最慢的 5% 最高是 {slow:.2f} 毫秒（「{slow_who}」），"
        f"占主循环 {tick_ms} 毫秒一拍的 {slow / tick_ms:.2%}。"
    )
    bad = [f"{row.who}：{problem}" for row in rows for problem in row.problems]
    if bad:
        lines.extend("  <- " + problem for problem in bad)
    else:
        lines.append("减弱动态效果下眼珠不跟、耳朵不动、不压扁，画面和平时的同一张。")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None, frames: Optional[int] = None) -> int:
    """``frames`` 只是为了测试能快一点才露出来；平时就是命令行里给的那个。"""
    args = parse_args(argv)
    count = args.frames if frames is None else frames
    rows: List[Row] = []
    broke = False
    home = os.environ.get(paths.ENV_HOME)
    with tempfile.TemporaryDirectory(prefix="deskling-feedback-") as tmp:
        os.environ[paths.ENV_HOME] = tmp  # 任何想找主目录的代码都落到这里
        try:
            for character_id, variant_id in who_to_measure(args.character):
                rows.append(measure(character_id, variant_id, count))
        except Exception as e:  # noqa: BLE001 - 量到一半出错也要把原因报出来
            print(f"量到一半出错：{type(e).__name__}: {e}")
            broke = True
        finally:
            if home is None:
                os.environ.pop(paths.ENV_HOME, None)
            else:
                os.environ[paths.ENV_HOME] = home
    if not rows:
        return 1
    print(report(rows, count))
    return 2 if broke or any(row.problems for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
