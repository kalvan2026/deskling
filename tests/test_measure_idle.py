"""scripts/measure_idle.py 的纯逻辑：占用怎么算、参数怎么读、量的时候用哪份配置、报告怎么写。

脚本不在 src 布局里，按路径加载。最后一条是真的把 PetApp 装配起来各量半秒，
确认脚本跟得上 app.py 的装配接口。
"""

import contextlib
import importlib.util
import os
import socket
import sys
import types
from pathlib import Path

import pytest

from deskling import platform
from deskling.core.config import AppConfig

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "measure_idle.py"
spec = importlib.util.spec_from_file_location("measure_idle", SCRIPT)
measure_idle = importlib.util.module_from_spec(spec)
sys.modules["measure_idle"] = measure_idle
spec.loader.exec_module(measure_idle)


class Ticks:
    """受控的时钟：每问一次报一个数，问完了反复报最后一个。"""

    def __init__(self, *readings):
        self.readings = list(readings)
        self.asked = 0

    def __call__(self):
        value = self.readings[min(self.asked, len(self.readings) - 1)]
        self.asked += 1
        return value


def test_cpu_percent_is_a_single_core_percentage():
    assert measure_idle.cpu_percent(2.0, 20.0) == pytest.approx(10.0)
    assert measure_idle.cpu_percent(0.5, 0.25) == pytest.approx(200.0)  # 不止一个线程在干活
    assert measure_idle.cpu_percent(1.0, 0.0) == 0.0


def test_both_measures_idle_first_then_sleep():
    assert measure_idle.modes_of("both") == ("idle", "sleep")
    assert measure_idle.modes_of("sleep") == ("sleep",)
    assert measure_idle.modes_of("idle") == ("idle",)


def test_args_default_to_both_for_thirty_seconds():
    args = measure_idle.parse_args([])
    assert (args.mode, args.seconds) == ("both", 30.0)
    args = measure_idle.parse_args(["--mode", "sleep", "--seconds", "5"])
    assert (args.mode, args.seconds) == ("sleep", 5.0)


@pytest.mark.parametrize(
    "argv", [["--seconds", "0"], ["--seconds", "-3"], ["--seconds", "nan"], ["--mode", "nap"]]
)
def test_bad_args_are_rejected(argv, capsys):
    with pytest.raises(SystemExit) as excinfo:
        measure_idle.parse_args(argv)
    assert excinfo.value.code == 2


def test_measurement_config_keeps_it_awake_and_offline():
    original = AppConfig()
    config = measure_idle.measurement_config(original)
    assert config.update.auto_check is False  # 不联网
    assert config.behavior.nap_chance == 0.0  # 发呆结束也不睡
    assert config.behavior.bedtime_enabled is False  # 深夜也不睡
    assert config.sleep.idle_sleep_sec == 0.0  # 主人没动键盘也不睡
    # 传进去的那份没被动过，别的设置照旧
    assert original.behavior.nap_chance == AppConfig().behavior.nap_chance
    assert original.sleep.idle_sleep_sec == AppConfig().sleep.idle_sleep_sec
    assert original.update.auto_check == AppConfig().update.auto_check
    assert config.sound.volume == original.sound.volume
    assert config.ai == original.ai
    assert measure_idle.measurement_config() == config


def test_measure_reports_the_difference_between_two_readings():
    spins = []

    def spin(seconds, sample):
        spins.append(seconds)

    cpu_sec, wall_sec = measure_idle.measure(
        20.0,
        None,
        spin=spin,
        clock_cpu=Ticks(5.0, 6.25),
        clock_wall=Ticks(100.0, 120.0),
    )
    assert spins == [20.0]
    assert (cpu_sec, wall_sec) == (1.25, 20.0)


class FakeSignal:
    """够用的假信号：记下接上来的槽，测完要能摘掉。"""

    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, times=1):
        for slot in list(self.slots):
            for _ in range(times):
                slot()


class FakePet:
    """只有脚本会用到的三样：让它睡下 / 去散步、此刻的状态、主循环。"""

    def __init__(self):
        self.calls = []
        self.tick_ms = 70
        self.signal = FakeSignal()
        self.sim = types.SimpleNamespace(
            state="idle",
            manual_sleep=self.manual_sleep,
            command=self.command,
        )
        self.window = types.SimpleNamespace(
            anim_timer=types.SimpleNamespace(interval=lambda: self.tick_ms, timeout=self.signal)
        )

    def manual_sleep(self):
        self.calls.append("manual_sleep")

    def command(self, action, announce=True):
        self.calls.append(("command", action, announce))


def test_sleep_segment_warms_up_before_counting():
    pet = FakePet()
    # 热身那一下它还在发呆，量的那一段才睡着
    script = iter(["idle", "sleep"])

    def spin(seconds, sample):
        pet.calls.append(("spin", seconds))
        pet.sim.state = next(script)
        pet.tick_ms = 150
        sample()
        pet.signal.emit(int(seconds * 1000 // pet.tick_ms))  # 这段时间跑了这么多拍

    segment = measure_idle.run_segment(
        pet,
        "sleep",
        10.0,
        warmup=2.0,
        spin=spin,
        clock_cpu=Ticks(1.0, 2.0),
        clock_wall=Ticks(50.0, 60.0),
    )
    assert pet.calls == ["manual_sleep", ("spin", 2.0), ("spin", 10.0)]
    assert segment.states == ("sleep",)  # 热身时的 idle 不算
    assert segment.tick_ms == 150
    assert segment.ticks == 66
    assert segment.percent == pytest.approx(10.0)
    assert segment.warning is None
    assert pet.signal.slots == []  # 数拍数的槽测完就摘掉


def test_an_awake_pet_is_left_alone_and_a_sleeping_one_is_woken_quietly():
    def pet_that_reports(state):
        pet = FakePet()
        pet.sim.state = state
        return pet

    def spin(seconds, sample):
        pet.sim.state = "idle"
        sample()
        pet.signal.emit(71)

    pet = pet_that_reports("idle")
    segment = measure_idle.run_segment(
        pet, "idle", 5.0, warmup=0.0, spin=spin, clock_wall=Ticks(0.0, 5.0)
    )
    assert pet.calls == []  # 醒着就不去打扰它
    assert segment.states == ("idle",)
    assert segment.mode == "idle"

    pet = pet_that_reports("sleep")
    segment = measure_idle.run_segment(
        pet, "idle", 5.0, warmup=0.0, spin=spin, clock_wall=Ticks(0.0, 5.0)
    )
    assert pet.calls == [("command", "walk", False)]  # 叫醒，不叠一句台词


def test_a_stalled_main_loop_is_caught_even_if_the_state_looks_right():
    """屏幕锁了、主循环停了的时候它看起来还是在发呆：只跑了 0 拍，不能当成很省。"""
    pet = FakePet()

    def spin(seconds, sample):
        pet.sim.state = "walk"
        sample()

    # 墙钟也用假的：spin 快到真时钟量不出差（Windows 的 monotonic 有 15 毫秒上下的刻度），
    # 差值是 0 的话 expected 算出来是 0，检测就哑了
    segment = measure_idle.run_segment(
        pet, "idle", 10.0, warmup=0.0, spin=spin, clock_wall=Ticks(0.0, 10.0)
    )
    assert segment.states == ("walk",)
    assert segment.ticks == 0
    assert segment.warning.startswith("主循环没好好跑")


@pytest.mark.parametrize(
    ("mode", "states", "warning"),
    [
        ("idle", ("walk", "idle"), None),
        ("idle", ("walk", "sleep"), "它中途睡着了"),
        ("sleep", ("sleep",), None),
        ("sleep", ("sleep", "wake"), "它没一直睡着（wake）"),
        ("sleep", (), "这段时间没看到它处于什么状态"),
        ("idle", (), "这段时间没看到它处于什么状态"),
    ],
)
def test_verdict(mode, states, warning):
    result = measure_idle.verdict(mode, states, ticks=286, expected_ticks=285.7)
    if warning is None:
        assert result is None
    else:
        assert result.startswith(warning)


def test_verdict_wants_at_least_half_of_the_expected_ticks():
    assert measure_idle.verdict("idle", ("walk",), ticks=143, expected_ticks=285.7) is None
    slow = measure_idle.verdict("idle", ("walk",), ticks=142, expected_ticks=285.7)
    assert "只跑了 142 拍" in slow and "286 拍上下" in slow
    # 墙钟时间是 0（没量）不算「没在跑」
    assert measure_idle.verdict("sleep", ("sleep",), ticks=0, expected_ticks=0.0) is None


def test_detach_screen_watch():
    window = types.SimpleNamespace(_watch=object())
    assert measure_idle.detach_screen_watch(window) is True
    assert window._watch is None
    # 属性改名了：摘不掉，如实说
    assert measure_idle.detach_screen_watch(types.SimpleNamespace()) is False


def test_report_lists_every_segment_and_the_notes():
    idle = measure_idle.Segment("idle", 0.5, 10.0, ("walk", "idle"), 70, 143)
    sleep = measure_idle.Segment("sleep", 0.2, 10.0, ("sleep",), 150, 66, "它没一直睡着（idle）")
    text = measure_idle.report([idle, sleep], ["一句说明"], 10.0, 2.0)
    lines = text.splitlines()
    assert "热身 2 秒，再量 10 秒" in lines[0]
    assert "单核百分比" in lines[0]
    assert "发呆  CPU 0.50 秒 / 墙钟 10.00 秒 = 5.0%" in lines[1]
    assert "主循环 70 毫秒一拍，143 拍" in lines[1]
    assert "状态 walk/idle" in lines[1]
    assert "<-" not in lines[1]
    assert "睡觉  CPU 0.20 秒 / 墙钟 10.00 秒 = 2.0%" in lines[2]
    assert "主循环 150 毫秒一拍，66 拍" in lines[2]
    assert lines[2].endswith("<- 它没一直睡着（idle）")
    assert lines[3] == "  一句说明"


@pytest.mark.parametrize(
    ("locked", "off", "mentions"),
    [
        (False, False, False),  # 跑测试的机器可能正锁着屏，门面函数换成假的
        (True, False, True),
        (False, True, True),
    ],
)
def test_the_screen_watch_is_always_detached_and_the_screen_state_is_mentioned(
    monkeypatch, locked, off, mentions
):
    monkeypatch.setattr(platform, "screen_locked", lambda: locked)
    monkeypatch.setattr(platform, "screen_off", lambda: off)
    watch = types.SimpleNamespace(locked=False)
    pet = types.SimpleNamespace(window=types.SimpleNamespace(_watch=watch))
    note, ok = measure_idle.detach_and_note(pet)
    assert ok is True
    assert pet.window._watch is None
    assert ("此刻屏幕锁着或者息屏" in note) is mentions
    assert "按「有人在看」的样子量" in note


def test_a_watch_that_cannot_be_detached_is_reported(monkeypatch):
    monkeypatch.setattr(platform, "screen_locked", lambda: False)
    monkeypatch.setattr(platform, "screen_off", lambda: False)
    pet = types.SimpleNamespace(window=types.SimpleNamespace())  # 没有 _watch 这个属性
    note, ok = measure_idle.detach_and_note(pet)
    assert ok is False
    assert "摘不掉" in note and "不作数" in note


@contextlib.contextmanager
def undo_what_the_script_changes(monkeypatch):
    """脚本会直接改门面上的 idle_seconds 和 socket 的 connect（它本来是跑完就退出的
    一次性程序）。这里先登记，出来的时候都还原，不留给别的测试。"""
    monkeypatch.delattr(platform, "idle_seconds")  # monkeypatch.undo() 会放回原来的函数
    saved = socket.socket.connect, socket.create_connection
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection = saved


@pytest.fixture
def what_the_script_changes(monkeypatch):
    with undo_what_the_script_changes(monkeypatch):
        yield


def test_the_cleanup_puts_the_real_functions_back(monkeypatch):
    real = platform.idle_seconds
    with undo_what_the_script_changes(monkeypatch):
        measure_idle.pretend_owner_is_present()
        measure_idle.forbid_network()
        assert platform.idle_seconds is not real
        assert socket.create_connection.__name__ == "refuse"
    monkeypatch.undo()
    assert platform.idle_seconds is real
    assert socket.create_connection.__name__ != "refuse"


def test_main_measures_both_modes_and_exits_zero(
    home, monkeypatch, capsys, what_the_script_changes
):
    """整个脚本从头到尾走一遍：临时主目录、不联网、不出声、输出、退出码。"""
    monkeypatch.setattr(platform, "screen_locked", lambda: False)
    monkeypatch.setattr(platform, "screen_off", lambda: False)
    assert measure_idle.main(["--seconds", "0.5"], warmup=0.1) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0].startswith("每段先热身 0.1 秒，再量 0.5 秒。")
    assert "发呆  CPU" in lines[1] and "<-" not in lines[1]
    assert "睡觉  CPU" in lines[2] and "<-" not in lines[2]
    assert "状态 sleep" in lines[2]
    assert lines[-1].endswith("按「有人在看」的样子量")
    assert os.environ["DESKLING_HOME"] != str(home)  # 用的是自己开的临时主目录


def test_main_says_why_when_the_app_cannot_be_assembled(
    monkeypatch, capsys, what_the_script_changes
):
    def boom(home):
        raise RuntimeError("装配接口变了")

    monkeypatch.setattr(measure_idle, "build_pet", boom)
    assert measure_idle.main([]) == 1
    assert "装配不起来（PetApp 构造失败）：RuntimeError: 装配接口变了" in capsys.readouterr().out


def test_owner_is_declared_present_and_the_network_is_refused(what_the_script_changes):
    measure_idle.pretend_owner_is_present()
    assert platform.idle_seconds() == measure_idle.PRESENT_IDLE_SEC
    measure_idle.forbid_network()
    with pytest.raises(OSError, match="不许联网"):
        socket.create_connection(("127.0.0.1", 9))
    sock = socket.socket()
    with pytest.raises(OSError, match="不许联网"):
        sock.connect(("127.0.0.1", 9))
    sock.close()


def test_the_real_app_gets_measured(home, monkeypatch, what_the_script_changes):
    """真的装配一只桌宠，发呆、睡觉各量一秒：脚本跟得上 app.py 的装配接口。"""
    # 跑测试的机器可能正锁着屏：监视器照脚本的做法摘掉，锁屏状态本身不影响
    monkeypatch.setattr(platform, "screen_locked", lambda: False)
    monkeypatch.setattr(platform, "screen_off", lambda: False)
    measure_idle.pretend_owner_is_present()
    pet = measure_idle.build_pet(home)
    assert pet.config.update.auto_check is False
    assert pet.player.volume == pet.config.sound.volume
    note, detached = measure_idle.detach_and_note(pet)
    assert detached is True
    assert pet.window._watch is None
    measure_idle.start(pet)
    try:
        idle = measure_idle.run_segment(pet, "idle", 1.0, warmup=0.3)
        sleep = measure_idle.run_segment(pet, "sleep", 1.0, warmup=0.3)
    finally:
        measure_idle.shutdown(pet)
    assert idle.warning is None, idle
    assert "sleep" not in idle.states
    assert idle.tick_ms == pet.sim.ANIM_MS
    assert idle.ticks >= 8  # 70 毫秒一拍，一秒 14 拍上下
    assert sleep.warning is None, sleep
    assert sleep.states == ("sleep",)
    assert sleep.tick_ms == pet.sim.SLEEP_MS
    assert sleep.ticks >= 4  # 150 毫秒一拍，一秒 6 到 7 拍
    assert idle.cpu_sec < 1.0  # offscreen 下闲着闲着，一个核都用不满
    assert not pet.window.anim_timer.isActive()
    assert "按「有人在看」的样子量" in note
