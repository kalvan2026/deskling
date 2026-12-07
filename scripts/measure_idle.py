#!/usr/bin/env python3
"""量一量桌宠闲着的时候多省 CPU：睡着、发呆各跑一段，报单核占用。

    python scripts/measure_idle.py                          发呆、睡觉各量 30 秒
    python scripts/measure_idle.py --mode sleep --seconds 60

做法：在临时主目录里（用完就删，不碰你真正的主目录）把 PetApp 装配起来，不出声、
不联网（关掉自动检查更新，再把 socket 的 connect 封掉），窗口走 offscreen 平台，
不真的画到屏幕上。每一段先热身几秒再量：拼精灵图、合成呼噜声、画第一帧都是
一次性的，不该算在闲着的头上。

  sleep  让它手动睡下（只能摸醒的长睡），主循环降到 150 毫秒一拍
  idle   不去打扰它，按平时的节奏发呆、溜达。为了量的确实是「醒着」，关掉了小憩、
         夜睡和「主人离开自动睡」，键鼠空闲也固定按 6 秒算（主人在旁边看着，没碰电脑）

CPU 占用 = 这段时间进程用掉的 CPU 时间 ÷ 墙钟时间 × 100%。100% 就是吃满一个核，
超过 100% 说明不止一个线程在干活。CPU 时间取的是整个进程（time.process_time），
后台线程也算在内。

读数的时候记住：
- offscreen 不经过系统的窗口合成，数字和屏幕上看到的不会一模一样。看量级、比前后。
- 这里量的是「有人在看」的样子，所以锁屏 / 息屏的监视器一律先摘掉（不摘的话，
  屏幕一锁主循环就停了，量出来是 0）。每段还会数主循环跑了多少拍，差得太远就
  在那一行后面说明，退出码是 2。

退出码：0 正常；1 装配不起来或者量到一半出错；2 参数不对（argparse 的惯例），或者
有一段没量成（它没按预想的状态待着、主循环没好好跑）。
"""

import argparse
import dataclasses
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

# Windows 控制台默认 ANSI 代码页，打不出中文；stdout 是管道时也一样。切成 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

# 不真的画到屏幕上。要在 Qt 被导入之前设好。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling import platform  # noqa: E402
from deskling.core import paths  # noqa: E402
from deskling.core.config import AppConfig  # noqa: E402

WARMUP_SEC = 3.0  # 每段开头的热身：一次性的活儿都在这里干完
SAMPLE_MS = 250  # 隔多久看一眼它处于什么状态
MODES = ("idle", "sleep")  # 先发呆后睡觉：睡着是手动的，醒了还得再叫
MODE_NAMES = {"idle": "发呆", "sleep": "睡觉"}
# 「主人在旁边，只是没碰电脑」：没到「你走开了」的 20 秒，更没到自动睡的 5 分钟
PRESENT_IDLE_SEC = 6.0

Sampler = Callable[[], None]
# 让事件循环跑这么久；给了 sampler 就在这期间反复调用它
Spin = Callable[[float, Optional[Sampler]], None]


@dataclasses.dataclass
class Segment:
    """一段测量：用掉的 CPU 时间、墙钟时间，还有这段时间它待在什么状态。"""

    mode: str
    cpu_sec: float
    wall_sec: float
    states: Tuple[str, ...]
    tick_ms: int  # 量完的时候主循环多少毫秒一拍
    ticks: int  # 这段时间主循环实际跑了多少拍
    warning: Optional[str] = None  # 这一段哪里不对劲；None 表示正常

    @property
    def percent(self) -> float:
        return cpu_percent(self.cpu_sec, self.wall_sec)


def cpu_percent(cpu_sec: float, wall_sec: float) -> float:
    """CPU 占用（单核百分比）。墙钟时间是 0 就当 0。"""
    return cpu_sec / wall_sec * 100.0 if wall_sec > 0 else 0.0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="量桌宠睡着、发呆时的 CPU 占用")
    parser.add_argument("--seconds", type=float, default=30.0, help="每一段量多少秒（默认 30）")
    parser.add_argument(
        "--mode", choices=("sleep", "idle", "both"), default="both", help="量哪几种（默认 both）"
    )
    args = parser.parse_args(argv)
    if not args.seconds > 0:
        parser.error("--seconds 要大于 0")
    return args


def modes_of(mode: str) -> Tuple[str, ...]:
    """--mode 展开成要量的段，按先后顺序。"""
    return MODES if mode == "both" else (mode,)


def measurement_config(config: Optional[AppConfig] = None) -> AppConfig:
    """量的时候用的配置：默认配置，再改四处。

    自动检查更新关掉，不联网。另外三处是为了让它醒着发呆：不小憩、不夜睡、
    也不因为主人没动键盘就睡下。
    """
    base = AppConfig() if config is None else config
    return dataclasses.replace(
        base,
        update=dataclasses.replace(base.update, auto_check=False),
        behavior=dataclasses.replace(base.behavior, nap_chance=0.0, bedtime_enabled=False),
        sleep=dataclasses.replace(base.sleep, idle_sleep_sec=0.0),
    )


def verdict(
    mode: str, states: Sequence[str], ticks: int = 1, expected_ticks: float = 0.0
) -> Optional[str]:
    """这一段算不算数：主循环有没有在跑，它有没有按预想的状态待着。

    没问题返回 None，否则返回一句说明。expected_ticks 是按间隔算出来应该跑的拍数。
    """
    if ticks * 2 < expected_ticks:
        return (
            f"主循环没好好跑（这段时间只跑了 {ticks} 拍，应该有 {expected_ticks:.0f} 拍上下），"
            "这一段不作数"
        )
    if not states:
        return "这段时间没看到它处于什么状态，这一段不作数"
    if mode == "sleep":
        awake = [state for state in states if state != "sleep"]
        if awake:
            return "它没一直睡着（" + "、".join(awake) + "），这一段不作数"
        return None
    if "sleep" in states:
        return "它中途睡着了，这一段不作数"
    return None


def detach_screen_watch(window) -> bool:
    """把锁屏 / 息屏的监视器摘掉。

    屏幕锁着或者黑着的时候主循环会停下来，可这里要量的是「有人在看」的样子。
    PetWindow 把监视器放在私有属性 _watch 里，设回 None 就是「没有监视器」。
    摘不了（属性改名了）返回 False。要在 window.start() 之前调，不然第一拍就先停了。
    """
    if not hasattr(window, "_watch"):
        return False
    window._watch = None  # 靠的就是这个私有属性；它改了名，上面就返回 False 了
    return True


def pretend_owner_is_present() -> None:
    """让桌宠以为主人在旁边看着：键鼠空闲固定报 PRESENT_IDLE_SEC 秒。

    不这么做的话，你人多半不在电脑前（这个脚本就是这时候跑的），它会按
    「主人离开了」处理：发呆量到一半你一回来它要跑去迎接，或者干脆自己睡下。
    PetApp 装配的时候拿的是门面函数，所以要在装配之前换。
    """
    platform.idle_seconds = lambda: PRESENT_IDLE_SEC


def forbid_network() -> None:
    """把 Python 这边的 connect 封掉：这个脚本不该联网，真有谁去连就当场报错。

    Qt 自己的网络走 C++，不经过这里；桌宠里走 Qt 联网的只有检查更新，已经关了。
    """

    def refuse(*_args, **_kwargs):
        raise OSError("measure_idle.py 不许联网")

    socket.socket.connect = refuse  # type: ignore[method-assign]
    socket.create_connection = refuse  # type: ignore[assignment]


def build_pet(home: Path):
    """在给定的主目录里装配一个不出声的桌宠。"""
    from deskling.app import PetApp

    return PetApp(Path(home), measurement_config(), silent=True)


def _spin(seconds: float, sample: Optional[Sampler] = None) -> None:
    """让 Qt 事件循环跑这么久。用的是局部的事件循环，不碰 QApplication.exec()。"""
    from PySide6.QtCore import QEventLoop, Qt, QTimer

    loop = QEventLoop()
    sampler: Optional[QTimer] = None
    if sample is not None:
        sampler = QTimer()
        sampler.timeout.connect(sample)
        sampler.start(SAMPLE_MS)
    # Qt 的定时器默认允许差 5%：三秒的段落差出 150 毫秒，墙钟时间就不整齐了
    stopper = QTimer()
    stopper.setSingleShot(True)
    stopper.setTimerType(Qt.PreciseTimer)
    stopper.timeout.connect(loop.quit)
    stopper.start(max(1, int(round(seconds * 1000))))
    loop.exec()
    stopper.stop()
    if sampler is not None:
        sampler.stop()


def measure(
    seconds: float,
    sample: Optional[Sampler] = None,
    spin: Spin = _spin,
    clock_cpu: Callable[[], float] = time.process_time,
    clock_wall: Callable[[], float] = time.monotonic,
) -> Tuple[float, float]:
    """空跑 seconds 秒，返回 (用掉的 CPU 秒数, 墙钟秒数)。"""
    cpu_start, wall_start = clock_cpu(), clock_wall()
    spin(seconds, sample)
    return clock_cpu() - cpu_start, clock_wall() - wall_start


def start(pet) -> None:
    """照 PetApp.run() 的样子把它开起来。

    只有两处不一样：不走进场（一进场、站定之后就要开讲开场剧情，量的可不是那个），
    也不建托盘（offscreen 下本来就没有）。
    """
    pet.window.start()
    pet.sim.call()  # 见面打个招呼
    # 和 run() 一样在后台预合成呼噜声，一次性的活儿留在热身里干完
    threading.Thread(target=pet.player.prepare_purr, daemon=True).start()


def shutdown(pet) -> None:
    """收尾：停主循环、关窗口、让后台线程退出。存档落在临时主目录里，不用管。"""
    pet.window.stop()
    pet.window.close()
    pet.conversation.shutdown()


def _enter(pet, mode: str) -> None:
    """让它进入这一段要量的样子。

    sleep 是手动长睡。idle 是它醒着时的平时节奏：本来就醒着就不去打扰它；
    睡着了（上一段量的是睡觉）就轻手轻脚叫醒，不叠一句台词。
    """
    if mode == "sleep":
        pet.sim.manual_sleep()
    elif pet.sim.state == "sleep":
        pet.sim.command("walk", announce=False)


def run_segment(
    pet,
    mode: str,
    seconds: float,
    warmup: float = WARMUP_SEC,
    spin: Spin = _spin,
    clock_cpu: Callable[[], float] = time.process_time,
    clock_wall: Callable[[], float] = time.monotonic,
) -> Segment:
    """让桌宠进入 mode 说的方式，热身一会儿，再量 seconds 秒。"""
    _enter(pet, mode)
    seen: List[str] = []
    tick_ms = [0]
    ticks = [0]

    def sample() -> None:
        if pet.sim.state not in seen:
            seen.append(pet.sim.state)
        tick_ms[0] = pet.window.anim_timer.interval()

    def count() -> None:
        ticks[0] += 1

    timer = pet.window.anim_timer
    timer.timeout.connect(count)
    try:
        if warmup > 0:
            spin(warmup, sample)
            seen.clear()  # 热身时是什么状态、跑了多少拍都不算数
            ticks[0] = 0
        cpu_sec, wall_sec = measure(seconds, sample, spin, clock_cpu, clock_wall)
    finally:
        timer.timeout.disconnect(count)
    states = tuple(seen)
    expected = wall_sec * 1000.0 / tick_ms[0] if tick_ms[0] > 0 else 0.0
    warning = verdict(mode, states, ticks[0], expected)
    return Segment(mode, cpu_sec, wall_sec, states, tick_ms[0], ticks[0], warning)


def detach_and_note(pet) -> Tuple[str, bool]:
    """摘掉锁屏 / 息屏的监视器，返回 (要在输出里说明的一句话, 摘没摘掉)。

    不管此刻屏幕是什么状态都摘：量的就是「有人在看」的样子，何况量到一半屏幕
    锁上的话主循环会停下来。屏幕此刻锁着或者息屏，就在那句话里带上一笔。
    """
    try:
        gone = platform.screen_locked() or platform.screen_off()
    except Exception:  # noqa: BLE001 - 门面本来就不会抛，这里只是兜底
        gone = False
    now = "此刻屏幕锁着或者息屏；" if gone else ""
    if detach_screen_watch(pet.window):
        return now + "锁屏监视器已摘掉，按「有人在看」的样子量", True
    return now + "锁屏监视器摘不掉：主循环在锁屏时会停，下面的数字不作数", False


def report(segments: Sequence[Segment], notes: Sequence[str], seconds: float, warmup: float) -> str:
    """几行纯文本。"""
    lines = [
        f"每段先热身 {warmup:g} 秒，再量 {seconds:g} 秒。"
        "CPU 占用 = 进程 CPU 时间 ÷ 墙钟时间 × 100%（单核百分比）。"
    ]
    for seg in segments:
        line = (
            f"  {MODE_NAMES[seg.mode]}  CPU {seg.cpu_sec:.2f} 秒 / 墙钟 {seg.wall_sec:.2f} 秒"
            f" = {seg.percent:.1f}%  主循环 {seg.tick_ms} 毫秒一拍，{seg.ticks} 拍"
            f"  状态 {'/'.join(seg.states)}"
        )
        if seg.warning is not None:
            line += f"  <- {seg.warning}"
        lines.append(line)
    lines.extend("  " + note for note in notes)
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None, warmup: float = WARMUP_SEC) -> int:
    """warmup 只是为了测试能快一点才露出来；平时就是 WARMUP_SEC。"""
    args = parse_args(argv)
    notes = [
        "窗口走 offscreen，不经过系统的窗口合成：数字和屏幕上看到的不会一模一样，看量级、比前后。",
        f"键鼠空闲固定按 {PRESENT_IDLE_SEC:g} 秒算（当作主人在旁边看着，没碰电脑）。",
    ]
    segments: List[Segment] = []
    measured = True
    with tempfile.TemporaryDirectory(prefix="deskling-measure-") as tmp:
        home = Path(tmp)
        os.environ[paths.ENV_HOME] = str(home)  # 任何想找主目录的代码都落到这里
        forbid_network()
        pretend_owner_is_present()
        try:
            pet = build_pet(home)
        except Exception as e:  # noqa: BLE001 - 装配不起来就把原因报出来
            print(f"装配不起来（PetApp 构造失败）：{type(e).__name__}: {e}")
            return 1
        try:
            note, measured = detach_and_note(pet)
            notes.append(note)
            start(pet)
            for mode in modes_of(args.mode):
                segments.append(run_segment(pet, mode, args.seconds, warmup))
        except Exception as e:  # noqa: BLE001 - 量到一半出错也要收尾
            print(f"量到一半出错：{type(e).__name__}: {e}")
            measured = False
        finally:
            shutdown(pet)
    print(report(segments, notes, args.seconds, warmup))
    return 0 if measured and all(seg.warning is None for seg in segments) else 2


if __name__ == "__main__":
    sys.exit(main())
