"""平台层：后端选择、门面函数的容错、窗口标志、音量、锁屏和息屏查询。

在哪个系统上跑这套测试都行：别的平台的后端在这里不可用，但绝不能抛异常。
系统调用都留了注入口，测试里换成假的，不出声、不锁屏、不息屏。
"""

import ctypes
import importlib
import struct
import subprocess
import types

import pytest
from PySide6.QtGui import QFontDatabase

from deskling import platform
from deskling.core import paths

BACKENDS = ("macos", "windows", "linux")


@pytest.fixture(autouse=True)
def keep_the_cached_screen_api_intact(monkeypatch):
    """macos._screen 是模块级的缓存，查过一次锁屏之后就一直在。

    把它上面的每个函数指针都登记一遍：哪个测试手滑改了它，结束时自动改回去。
    不这么做的话，被改过的那一份会留给后面所有查锁屏的代码。"""
    from deskling.platform import macos

    api = macos._screen
    for name in vars(api) if api else ():
        monkeypatch.setattr(api, name, getattr(api, name))


def test_platform_name_follows_the_operating_system(monkeypatch):
    """应用代码里只有 core/paths.py 的 system() 判断一次操作系统，这里跟着它走。"""
    monkeypatch.delenv(platform.ENV_OVERRIDE, raising=False)
    for system, expected in (
        ("mac", "macos"),
        ("windows", "windows"),
        ("linux", "linux"),
    ):
        monkeypatch.setattr(paths, "system", lambda system=system: system)
        assert platform.platform_name() == expected


def test_environment_variable_picks_the_backend(monkeypatch):
    monkeypatch.setenv(platform.ENV_OVERRIDE, "windows")
    assert platform.current().__name__.endswith("platform.windows")
    monkeypatch.setenv(platform.ENV_OVERRIDE, "macos")
    assert platform.current().__name__.endswith("platform.macos")


BACKEND_API = (
    "idle_seconds",
    "screen_locked",
    "screen_off",
    "pet_window_flags",
    "tune_window",
    "home_window_flags",
    "sink_window",
    "play_file",
    "play_file_looping",
    "stop_audio",
    "audio_loops_natively",
    "ui_font_family",
    "open_file",
    "autostart_supported",
    "autostart_enabled",
    "set_autostart",
    "reduce_motion_enabled",
    "preferred_language",
    "hotkey_supported",
    "hotkey_register",
    "hotkey_unregister",
    "now_playing",
)


def test_current_backend_is_importable():
    assert platform.current() is not None
    for name in BACKEND_API:
        assert callable(getattr(platform.current(), name)), name


@pytest.mark.parametrize("name", BACKENDS)
def test_every_backend_declares_the_full_interface(name, qapp):
    backend = importlib.import_module("deskling.platform." + name)
    for member in BACKEND_API:
        assert callable(getattr(backend, member, None)), (name, member)
    family = backend.ui_font_family()
    families = QFontDatabase.families()
    if name == "macos" and families and "PingFang SC" not in families:
        # mac 的实现查完字体表才发现这台机器没有中文界面字体时，宁可空着交给 Qt 兜底；
        # 字体表整个拿不到（离屏的 Windows CI 是张空表）时它按原样报，不猜
        assert family == "", (name, family)
    else:
        assert family, (name, family)  # 各平台报自己的界面字体


@pytest.mark.parametrize("name", BACKENDS)
@pytest.mark.parametrize("member", ["play_file", "play_file_looping"])
def test_every_backend_takes_a_volume(name, member):
    """门面和三个后端的播放函数签名要一致：都收一个 0 到 1 的 volume。"""
    import inspect

    backend = importlib.import_module("deskling.platform." + name)
    parameter = inspect.signature(getattr(backend, member)).parameters["volume"]
    assert parameter.default == 1.0
    assert inspect.signature(getattr(platform, member)).parameters["volume"].default == 1.0


@pytest.mark.parametrize("name", BACKENDS)
def test_every_backend_survives_running_on_a_foreign_system(tmp_path, name):
    """比如在 Mac 上调用 Windows 后端：功能用不了，但不许抛异常。"""
    backend = importlib.import_module("deskling.platform." + name)
    idle = backend.idle_seconds()
    assert isinstance(idle, float) and idle >= 0.0
    assert backend.play_file(tmp_path / "nope.wav") in (True, False)
    assert backend.play_file_looping(tmp_path / "nope.wav", 0.5) in (True, False)
    backend.stop_audio()
    assert backend.tune_window(None) in (True, False)
    assert backend.sink_window(None) in (True, False)
    assert backend.open_file(tmp_path / "nope.txt") in (True, False)
    assert isinstance(backend.screen_locked(), bool)
    assert isinstance(backend.screen_off(), bool)
    # 「正在放什么」：别的系统上没有路，返回 None；跑得通的场合也是 (在放吗, 歌名)
    answer = backend.now_playing()
    assert answer is None or (len(answer) == 2 and isinstance(answer[0], bool))


def test_facade_idle_seconds_is_a_non_negative_number():
    assert isinstance(platform.idle_seconds(), float)
    assert platform.idle_seconds() >= 0.0


def test_facade_screen_queries_return_a_bool_and_never_raise():
    """真机上的答案取决于此刻有没有锁屏，所以只断言类型和「不抛异常」。"""
    assert isinstance(platform.screen_locked(), bool)
    assert isinstance(platform.screen_off(), bool)


@pytest.mark.parametrize("broken", [RuntimeError("boom"), None])
def test_facade_never_raises_even_if_the_backend_breaks(monkeypatch, broken):
    class Backend:
        def idle_seconds(self):
            if broken is None:
                return float("nan")  # 坏数据也要兜住
            raise broken

        def tune_window(self, widget):
            raise broken

        def sink_window(self, widget):
            raise broken

        def home_window_flags(self, qt):
            raise broken

        def play_file(self, path, volume):
            raise broken

        def play_file_looping(self, path, volume):
            raise broken

        def stop_audio(self):
            raise broken

        def screen_locked(self):
            raise broken

        def screen_off(self):
            raise broken

    monkeypatch.setattr(platform, "current", lambda: Backend())
    assert platform.idle_seconds() == 0.0
    assert platform.tune_window(None) is False
    assert platform.sink_window(None) is False  # 垫不到底下就别摆出来，所以答 False
    from PySide6.QtCore import Qt

    fallback = platform.home_window_flags()
    assert fallback & Qt.FramelessWindowHint and fallback & Qt.WindowDoesNotAcceptFocus
    assert not fallback & Qt.WindowStaysOnTopHint
    assert platform.play_file("x.wav") is False
    assert platform.play_file_looping("x.wav", 0.5) is False
    platform.stop_audio()  # 不抛异常就行
    assert platform.screen_locked() is False
    assert platform.screen_off() is False


def test_a_backend_without_screen_queries_still_answers_false(monkeypatch):
    class Old:
        pass

    monkeypatch.setattr(platform, "current", lambda: Old())
    assert platform.screen_locked() is False
    assert platform.screen_off() is False


def test_facade_turns_whatever_the_backend_says_into_a_bool(monkeypatch):
    class Loose:
        screen_locked = staticmethod(lambda: "")
        screen_off = staticmethod(lambda: 1)

    monkeypatch.setattr(platform, "current", lambda: Loose())
    assert platform.screen_locked() is False
    assert platform.screen_off() is True


def test_facade_clamps_the_volume_before_calling_the_backend(monkeypatch, tmp_path):
    seen = []

    class Backend:
        def play_file(self, path, volume):
            seen.append(("play", volume))
            return True

        def play_file_looping(self, path, volume):
            seen.append(("loop", volume))
            return True

    monkeypatch.setattr(platform, "current", lambda: Backend())
    wav = tmp_path / "a.wav"
    platform.play_file(wav, 7)
    platform.play_file(wav, -3)
    platform.play_file(wav)
    platform.play_file_looping(wav, 0.5)
    platform.play_file_looping(wav, "half")
    assert seen == [("play", 1.0), ("play", 0.0), ("play", 1.0), ("loop", 0.5), ("loop", 1.0)]


def test_play_file_with_a_missing_file_does_not_raise(tmp_path):
    assert platform.play_file(tmp_path / "nope.wav") in (True, False)
    assert platform.play_file(tmp_path / "nope.wav", 0.5) in (True, False)


def test_ui_font_family_comes_from_the_platform(monkeypatch):
    expected = {name: "font-" + name for name in BACKENDS}

    class Backend:
        ui_font_family = staticmethod(lambda: expected["macos"])

    monkeypatch.setattr(platform, "current", lambda: Backend())
    assert platform.ui_font_family() == "font-macos"


def test_open_file_never_raises(monkeypatch, tmp_path):
    class Backend:
        def open_file(self, path):
            raise OSError("没有默认程序")

    monkeypatch.setattr(platform, "current", lambda: Backend())
    assert platform.open_file(tmp_path / "x.txt") is False


def test_now_playing_facade_never_raises(monkeypatch):
    class Backend:
        @staticmethod
        def now_playing():
            raise RuntimeError("后面的命令炸了")

    monkeypatch.setattr(platform, "current", lambda: Backend())
    assert platform.now_playing() is None


@pytest.mark.parametrize("backend_name", ["macos", "windows"])
def test_now_playing_survives_a_hanging_command(monkeypatch, backend_name):
    """外面的命令卡住了：超时把它收掉，这一问当「问不成」，不炸也不挂。"""
    import subprocess

    backend = importlib.import_module("deskling.platform." + backend_name)

    def hang(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd[0], timeout=1)

    monkeypatch.setattr(backend.subprocess, "run", hang)
    monkeypatch.setattr(backend.shutil, "which", lambda name: "/usr/bin/fake")
    assert backend.now_playing() is None


def test_now_playing_has_no_road_on_linux():
    from deskling.platform import linux

    assert linux.now_playing() is None


def test_os_detection_lives_in_one_place():
    """应用代码里判断操作系统的地方只允许有一处。"""
    import pathlib
    import re

    root = pathlib.Path(paths.__file__).resolve().parent.parent
    offenders = []
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name == "paths.py" and path.parent.name == "core":
            continue
        if re.search(r"sys\.platform|os\.name\b", text):
            offenders.append(str(path.relative_to(root)))
    assert offenders == [], offenders


def test_pet_window_is_frameless_and_always_on_top(qapp):
    from PySide6.QtCore import Qt

    flags = platform.pet_window_flags()
    assert flags & Qt.FramelessWindowHint
    assert flags & Qt.WindowStaysOnTopHint


def test_only_windows_hides_the_pet_from_the_taskbar():
    from PySide6.QtCore import Qt

    windows = importlib.import_module("deskling.platform.windows")
    macos = importlib.import_module("deskling.platform.macos")
    assert (
        windows.pet_window_flags(Qt) == Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
    )
    # macOS 上不用 Tool：那种窗口在应用失去焦点时会自动藏起来
    assert (
        macos.pet_window_flags(Qt) == Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Window
    )


def test_the_home_window_stays_under_other_windows_and_takes_no_focus():
    """小窝是一块垫子：无边框、不置顶、不抢焦点；macOS 上一样不能用 Tool。"""
    from PySide6.QtCore import Qt

    windows = importlib.import_module("deskling.platform.windows")
    macos = importlib.import_module("deskling.platform.macos")
    linux = importlib.import_module("deskling.platform.linux")
    for name, backend in (("windows", windows), ("macos", macos), ("linux", linux)):
        flags = backend.home_window_flags(Qt)
        assert flags & Qt.FramelessWindowHint, name
        assert flags & Qt.WindowDoesNotAcceptFocus, name
        assert not flags & Qt.WindowStaysOnTopHint, name
        assert not flags & Qt.WindowTransparentForInput, name  # 食盆和玩具要点得到
    assert (
        windows.home_window_flags(Qt)
        == Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.Tool
    )
    assert linux.home_window_flags(Qt) == windows.home_window_flags(Qt)
    assert (
        macos.home_window_flags(Qt)
        == Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.Window
    )


def test_reduce_motion_facade_never_raises(monkeypatch):
    """平台检测炸了也按「没开」处理：界面动效照常，只是少了一份体贴。"""

    class Broken:
        pass

    # 全局垫片把包级探针换成了恒 False 的假货；这里换回真的 facade 再测它的回退
    from conftest import REAL_MOTION_PROBE

    monkeypatch.setattr(platform, "reduce_motion_enabled", REAL_MOTION_PROBE)
    monkeypatch.setattr(platform, "current", lambda: Broken())
    assert platform.reduce_motion_enabled() is False


def test_macos_reduce_motion_returns_a_bool():
    from deskling.platform import macos

    # 真机（macOS）上应当能查到 NSWorkspace；其它平台跑不到这里
    assert isinstance(macos.reduce_motion_enabled(), bool)


# ---------------------------------------------------------------- macOS：音量
def test_macos_volume_args_leave_the_default_command_alone():
    from deskling.platform import macos

    assert macos._volume_args(1.0) == []
    assert macos._volume_args(0.5) == ["-v", "0.50"]
    assert macos._volume_args(0.0) == ["-v", "0.00"]
    assert macos._volume_args(2.0) == []  # 越界夹紧回 1.0
    assert macos._volume_args(-1.0) == ["-v", "0.00"]


def test_macos_play_file_passes_the_volume_to_afplay(monkeypatch, tmp_path):
    from deskling.platform import macos

    commands = []
    fake_subprocess = types.SimpleNamespace(
        Popen=lambda args, **kwargs: commands.append(args),
        DEVNULL=subprocess.DEVNULL,
    )
    monkeypatch.setattr(macos, "subprocess", fake_subprocess)
    monkeypatch.setattr(macos, "_loop_proc", None)
    wav = str(tmp_path / "a.wav")
    assert macos.play_file(wav) is True
    assert macos.play_file(wav, 0.3) is True
    assert macos.play_file(wav, 3.0) is True
    assert macos.play_file_looping(wav, 0.3) is True
    assert commands == [
        [macos.AFPLAY, wav],  # 默认音量：和不带音量时一模一样
        [macos.AFPLAY, "-v", "0.30", wav],
        [macos.AFPLAY, wav],
        [macos.AFPLAY, "-v", "0.30", wav],
    ]


# ---------------------------------------------------------------- macOS：锁屏 / 息屏
class _FakeScreenApi:
    """假的 CoreGraphics / CoreFoundation：锁没锁、息没息屏都由测试说了算。"""

    SESSION, KEY = 0x1000, 0x2000

    def __init__(self, locked=False, session=SESSION, asleep=False, fail=False):
        self.locked, self.session, self.asleep, self.fail = locked, session, asleep, fail
        self.released = []
        self.keys_asked = []

    def session_dict(self):
        return self.session

    def string_create(self, allocator, key, encoding):
        self.keys_asked.append(key)
        return self.KEY

    def dict_contains(self, dictionary, key):
        if self.fail:
            raise RuntimeError("CoreGraphics 炸了")
        assert (dictionary, key) == (self.SESSION, self.KEY)
        return self.locked

    def release(self, ref):
        self.released.append(ref)

    def main_display(self):
        return 1

    def display_asleep(self, display):
        if self.fail:
            raise RuntimeError("CoreGraphics 炸了")
        return self.asleep


@pytest.mark.parametrize("locked", [False, True])
def test_macos_screen_locked_only_looks_for_the_lock_key(locked):
    from deskling.platform import macos

    api = _FakeScreenApi(locked=locked)
    assert macos.screen_locked(api=api) is locked
    assert api.keys_asked == [b"CGSSessionScreenIsLocked"]  # 只问这一项，不碰别的
    assert sorted(api.released) == sorted([api.SESSION, api.KEY])  # 字典和键都还回去了


def test_macos_screen_locked_without_a_graphics_session():
    from deskling.platform import macos

    api = _FakeScreenApi(locked=True, session=0)
    assert macos.screen_locked(api=api) is False
    assert api.keys_asked == [] and api.released == []


def test_macos_screen_queries_swallow_errors_and_a_missing_library():
    from deskling.platform import macos

    api = _FakeScreenApi(fail=True)
    assert macos.screen_locked(api=api) is False
    assert macos.screen_off(api=api) is False
    assert macos.screen_locked(api=False) is False  # 库没加载上
    assert macos.screen_off(api=False) is False


def test_macos_screen_off_follows_the_display():
    from deskling.platform import macos

    assert macos.screen_off(api=_FakeScreenApi(asleep=False)) is False
    assert macos.screen_off(api=_FakeScreenApi(asleep=True)) is True


def test_macos_screen_queries_work_on_this_machine_without_raising():
    """真的问一次 CoreGraphics（只是问，不锁屏、不息屏）。答案跟着机器此刻的状态走，
    所以这里只断言类型；亮屏未锁时该是 False，那要靠真机核对。"""
    from deskling.platform import macos

    assert isinstance(macos.screen_locked(), bool)
    assert isinstance(macos.screen_off(), bool)


@pytest.mark.skipif(paths.system() != "mac", reason="只有 macOS 有 CoreFoundation")
def test_macos_lock_key_is_the_one_coregraphics_uses():
    """用真的 CoreFoundation 造两个字典：带锁屏键的、不带的，交给同一段判断，
    要给出锁了 / 没锁。这样不用真的锁屏，也知道键名没写错、字典查得对。"""
    from deskling.platform import macos

    real = macos._screen_api()
    assert real  # 这台 Mac 上库总是加载得上
    cf = ctypes.cdll.LoadLibrary(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    cf.CFDictionaryCreate.restype = ctypes.c_void_p
    cf.CFDictionaryCreate.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_long,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    key_callbacks = ctypes.byref(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"))
    value_callbacks = ctypes.byref(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))
    keys = (ctypes.c_void_p * 1)(real.string_create(None, macos.LOCK_KEY, macos.UTF8))
    values = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue").value)
    try:
        for count, expected in ((1, True), (0, False)):
            # 带 Copy 的函数交出来的字典归调用方，screen_locked 查完会自己释放掉
            dictionary = cf.CFDictionaryCreate(
                None, keys, values, count, key_callbacks, value_callbacks
            )
            # 只有「拿会话字典」这一步是假的，查键、释放都是借来的真函数。
            # 不能往 real 上改：那是模块级的缓存，改了会留给后面所有查锁屏的代码，
            # 而这里的字典查完就被释放了，下一次真查询会摸到已经放掉的内存。
            api = types.SimpleNamespace(
                session_dict=lambda dictionary=dictionary: dictionary,
                string_create=real.string_create,
                dict_contains=real.dict_contains,
                release=real.release,
            )
            assert macos.screen_locked(api=api) is expected
    finally:
        real.release(keys[0])


@pytest.mark.skipif(paths.system() != "mac", reason="只有 macOS 有 CoreFoundation")
def test_macos_the_shared_screen_api_is_left_untouched():
    """上面那个测试借过真函数指针之后，缓存里那一份必须还是原样。"""
    from deskling.platform import macos

    api = macos._screen_api()
    assert api  # 这台 Mac 上库总是加载得上
    assert type(api.session_dict).__name__ == "_FuncPtr"


# ---------------------------------------------------------------- Windows：音量
class _FakeWinsound:
    SND_FILENAME, SND_ASYNC, SND_NODEFAULT, SND_LOOP, SND_PURGE = 1, 2, 4, 8, 16

    def __init__(self, log):
        self.log = log

    def PlaySound(self, name, flags):
        self.log.append(("sound", name, flags))


class _FakeWinmm:
    """假的 winmm：只认 waveOutSetVolume，记下设备标识符和打包好的音量。"""

    def __init__(self, log, result=0):
        self.result = result

        def waveOutSetVolume(device, value):
            log.append(("volume", device.value, value))
            if isinstance(self.result, Exception):
                raise self.result
            return self.result

        self.waveOutSetVolume = waveOutSetVolume


def test_windows_sets_the_volume_before_every_sound(tmp_path):
    windows = importlib.import_module("deskling.platform.windows")
    log = []
    snd, winmm = _FakeWinsound(log), _FakeWinmm(log)
    wav = str(tmp_path / "a.wav")
    one_shot = _FakeWinsound.SND_FILENAME | _FakeWinsound.SND_ASYNC | _FakeWinsound.SND_NODEFAULT
    assert windows.play_file(wav, 0.5, snd=snd, winmm=winmm) is True
    assert windows.play_file(wav, 1.0, snd=snd, winmm=winmm) is True
    level = 0x8000  # 0.5 × 0xFFFF，四舍五入
    assert log == [
        ("volume", 0xFFFFFFFF, level | (level << 16)),  # WAVE_MAPPER；左、右声道各一半
        ("sound", wav, one_shot),
        ("volume", 0xFFFFFFFF, 0xFFFFFFFF),  # 回到 1.0 也要重设：上次调低了，不设会一直低
        ("sound", wav, one_shot),
    ]


@pytest.mark.parametrize("result", [5, RuntimeError("winmm 炸了")])
def test_windows_plays_anyway_when_the_volume_cannot_be_set(tmp_path, result):
    windows = importlib.import_module("deskling.platform.windows")
    log = []
    wav = str(tmp_path / "a.wav")
    snd, winmm = _FakeWinsound(log), _FakeWinmm(log, result)
    assert windows.play_file(wav, 0.2, snd=snd, winmm=winmm) is True
    assert [entry[0] for entry in log] == ["volume", "sound"]


class _FakeUser32:
    """假的 user32：只认 SetWindowPos，记下调用的参数。"""

    def __init__(self, log, result=1):
        self.result = result

        def SetWindowPos(hwnd, after, x, y, w, h, flags):
            log.append((hwnd.value, after, x, y, w, h, flags))
            return result

        # 存成实例属性而不是方法：真代码会往这个函数指针上挂 restype / argtypes
        self.SetWindowPos = SetWindowPos


class _Widget:
    """假的小窝窗口：只有 winId。"""

    def __init__(self, ident=0x1234):
        self.ident = ident

    def winId(self):
        return self.ident


def test_windows_sinks_the_home_window_to_the_bottom_without_touching_it():
    windows = importlib.import_module("deskling.platform.windows")
    log = []
    assert windows.sink_window(_Widget(), user32=_FakeUser32(log)) is True
    assert log == [
        (
            0x1234,
            windows.HWND_BOTTOM,
            0,
            0,
            0,
            0,
            0x0001 | 0x0002 | 0x0010,
        )  # 不动、不改大小、不激活
    ]


def test_windows_reports_a_sink_the_system_did_not_take():
    windows = importlib.import_module("deskling.platform.windows")
    assert windows.sink_window(_Widget(), user32=_FakeUser32([], result=0)) is False


def test_sinking_needs_a_real_window_and_never_raises():
    """拿不到窗口句柄的调用一律答 False：垫不到底下的窗口不该摆出来。"""
    windows = importlib.import_module("deskling.platform.windows")
    linux = importlib.import_module("deskling.platform.linux")
    macos = importlib.import_module("deskling.platform.macos")

    class Broken:
        def winId(self):
            raise RuntimeError("已经销毁了")

    assert windows.sink_window(None) is False
    assert windows.sink_window(Broken()) is False
    assert linux.sink_window(None) is False
    assert linux.sink_window(_Widget()) is False  # 还没 show：没有窗口句柄
    assert macos.sink_window(None) is False  # 不是 cocoa 窗口（离屏插件）就什么都不做


def test_linux_lowers_the_home_window_through_qt():
    linux = importlib.import_module("deskling.platform.linux")

    class Handle:
        lowered = 0

        def lower(self):
            Handle.lowered += 1

    assert linux.sink_window(_Widget()) is False and Handle.lowered == 0
    widget = types.SimpleNamespace(windowHandle=lambda: Handle())
    assert linux.sink_window(widget) is True and Handle.lowered == 1


def test_windows_loop_takes_the_volume_once_and_can_be_stopped(tmp_path, monkeypatch):
    windows = importlib.import_module("deskling.platform.windows")
    monkeypatch.setattr(windows, "_looping", False)
    log = []
    snd, winmm = _FakeWinsound(log), _FakeWinmm(log)
    wav = str(tmp_path / "a.wav")
    assert windows.play_file_looping(wav, 0.25, snd=snd, winmm=winmm) is True
    level = 0x4000  # 0.25 × 0xFFFF
    looping = _FakeWinsound.SND_FILENAME | _FakeWinsound.SND_ASYNC | _FakeWinsound.SND_LOOP
    assert log == [
        ("volume", 0xFFFFFFFF, level | (level << 16)),
        ("sound", wav, looping | _FakeWinsound.SND_NODEFAULT),
    ]
    windows.stop_audio(snd=snd)
    assert log[-1] == ("sound", None, _FakeWinsound.SND_PURGE)
    windows.stop_audio(snd=snd)  # 没在放：空操作
    assert len(log) == 3


# ---------------------------------------------------------------- Windows：锁屏 / 息屏
def _session_info(flags, level=1):
    """照 WTSINFOEXW 的开头拼字节：Level、4 字节留白、SessionId、SessionState、SessionFlags。"""
    return struct.pack("<I4xIII", level, 1, 0, flags)


@pytest.mark.parametrize(
    "data,expected",
    [
        (_session_info(0), True),  # WTS_SESSIONSTATE_LOCK
        (_session_info(1), False),  # WTS_SESSIONSTATE_UNLOCK
        (_session_info(0xFFFFFFFF), False),  # WTS_SESSIONSTATE_UNKNOWN
        (_session_info(42), False),  # 不认识的值当没锁
        (_session_info(0, level=2), False),  # 别的版本的数据结构，看不懂
        (b"", False),
        (struct.pack("<I", 1), False),  # 太短
    ],
)
def test_windows_reads_the_lock_flag_out_of_the_session_info(data, expected):
    windows = importlib.import_module("deskling.platform.windows")
    assert windows._session_locked(data) is expected


def test_windows_session_flags_offset_matches_the_c_layout():
    """_SESSION_FLAGS_OFFSET 是照 wtsapi32.h 手写的。这里用 ctypes 把 WTSINFOEXW
    按同样的字段再定义一遍（用定宽类型，哪个系统上排出来都一样），确认没写错：
    LEVEL1 里有 8 字节对齐的 LARGE_INTEGER，所以 SessionFlags 在第 16 字节。"""
    windows = importlib.import_module("deskling.platform.windows")

    class Level1(ctypes.Structure):
        _fields_ = [
            ("SessionId", ctypes.c_uint32),
            ("SessionState", ctypes.c_int32),
            ("SessionFlags", ctypes.c_int32),
            ("WinStationName", ctypes.c_uint16 * 33),
            ("UserName", ctypes.c_uint16 * 21),
            ("DomainName", ctypes.c_uint16 * 18),
            ("LogonTime", ctypes.c_int64),
            ("ConnectTime", ctypes.c_int64),
            ("DisconnectTime", ctypes.c_int64),
            ("LastInputTime", ctypes.c_int64),
            ("CurrentTime", ctypes.c_int64),
            ("IncomingBytes", ctypes.c_uint32),
            ("OutgoingBytes", ctypes.c_uint32),
            ("IncomingFrames", ctypes.c_uint32),
            ("OutgoingFrames", ctypes.c_uint32),
            ("IncomingCompressedBytes", ctypes.c_uint32),
            ("OutgoingCompressedBytes", ctypes.c_uint32),
        ]

    class Data(ctypes.Union):
        _fields_ = [("Level1", Level1)]

    class Info(ctypes.Structure):
        _fields_ = [("Level", ctypes.c_uint32), ("Data", Data)]

    assert ctypes.sizeof(Level1) == 224 and ctypes.sizeof(Info) == 232
    info = Info()
    info.Level = 1
    info.Data.Level1.SessionId = 0x11111111
    info.Data.Level1.SessionState = 0x22222222
    info.Data.Level1.SessionFlags = 0x13572468  # 做个记号，看它落在第几字节
    raw = bytes(info)
    assert raw[4:8] == b"\x00\x00\x00\x00"  # Level 后面留白 4 字节
    assert struct.unpack_from("<I", raw, windows._SESSION_FLAGS_OFFSET)[0] == 0x13572468
    info.Data.Level1.SessionFlags = windows.WTS_SESSIONSTATE_LOCK
    assert windows._session_locked(bytes(info)) is True  # 和手拼的字节是同一回事
    assert windows._session_locked(bytes(info)) == windows._session_locked(_session_info(0))


class _FakeWts:
    """假的 wtsapi32：WTSQuerySessionInformationW 交出一段准备好的字节。"""

    def __init__(self, data, ok=True):
        self.data = ctypes.create_string_buffer(data, max(1, len(data)))
        self.size, self.ok, self.freed, self.args = len(data), ok, [], []

        def WTSQuerySessionInformationW(server, session, info_class, buffer, size):
            self.args.append((server, session, info_class))
            if not self.ok:
                return 0
            buffer[0] = ctypes.cast(self.data, ctypes.c_void_p).value
            size[0] = self.size
            return 1

        def WTSFreeMemory(pointer):
            self.freed.append(pointer.value)

        self.WTSQuerySessionInformationW = WTSQuerySessionInformationW
        self.WTSFreeMemory = WTSFreeMemory


def test_windows_screen_locked_asks_the_current_session_and_frees_the_buffer():
    windows = importlib.import_module("deskling.platform.windows")
    wts = _FakeWts(_session_info(0))
    assert windows.screen_locked(wtsapi32=wts) is True
    assert wts.args == [(None, 0xFFFFFFFF, 25)]  # 本机、当前会话、WTSSessionInfoEx
    assert wts.freed == [ctypes.addressof(wts.data)]


def test_windows_screen_locked_is_false_when_it_cannot_tell():
    windows = importlib.import_module("deskling.platform.windows")
    failed = _FakeWts(b"", ok=False)
    assert windows.screen_locked(wtsapi32=failed) is False
    assert failed.freed == []  # 没拿到缓冲区，也就没什么要释放

    truncated = _FakeWts(struct.pack("<I", 1))
    assert windows.screen_locked(wtsapi32=truncated) is False
    assert len(truncated.freed) == 1

    class Broken:
        def WTSQuerySessionInformationW(self, *args):
            raise OSError("拒绝访问")

    assert windows.screen_locked(wtsapi32=Broken()) is False


def test_windows_screen_off_is_always_false():
    windows = importlib.import_module("deskling.platform.windows")
    assert windows.screen_off() is False  # 没有便宜的轮询办法，照实说「当作亮着」


# ---------------------------------------------------------------- Linux
WAV = "/tmp/purr.wav"
FFPLAY = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]


class _FakeProc:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


class _FakeTools:
    """替掉 linux 模块里的 shutil 和 subprocess：which 说出哪些播放器装了，
    Popen 记下命令行，不起真的进程。"""

    DEVNULL = subprocess.DEVNULL
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, installed):
        self.installed = installed
        self.commands = []
        self.procs = []

    def which(self, name):
        return "/usr/bin/" + name if name in self.installed else None

    def Popen(self, args, **kwargs):
        self.commands.append(args)
        self.procs.append(_FakeProc())
        return self.procs[-1]


def _linux_with(monkeypatch, installed):
    linux = importlib.import_module("deskling.platform.linux")
    tools = _FakeTools(installed)
    monkeypatch.setattr(linux, "shutil", tools)
    monkeypatch.setattr(linux, "subprocess", tools)
    monkeypatch.setattr(linux, "_loop_proc", None)
    return linux, tools


@pytest.mark.parametrize(
    "installed,volume,expected",
    [
        (("paplay",), 1.0, ["paplay", "--", WAV]),  # 默认音量：和不带音量时一模一样
        (("paplay",), 0.5, ["paplay", "--volume=32768", "--", WAV]),
        (("paplay",), 0.0, ["paplay", "--volume=0", "--", WAV]),
        (("paplay",), 5.0, ["paplay", "--", WAV]),  # 越界夹紧回 1.0
        (("aplay",), 0.5, ["aplay", "-q", "--", WAV]),  # aplay 不认音量，照原声放
        (("canberra-gtk-play",), 1.0, ["canberra-gtk-play", "-f", WAV]),
        (("canberra-gtk-play",), 0.5, ["canberra-gtk-play", "-V", "-6.0", "-f", WAV]),
        (("canberra-gtk-play",), 0.0, ["canberra-gtk-play", "-V", "-60.0", "-f", WAV]),
        (("ffplay",), 0.5, FFPLAY[:1] + ["-volume", "50"] + FFPLAY[1:] + ["--", WAV]),
    ],
)
def test_linux_passes_the_volume_to_the_players_that_take_one(
    monkeypatch, installed, volume, expected
):
    linux, tools = _linux_with(monkeypatch, installed)
    assert linux.play_file(WAV, volume) is True
    assert tools.commands == [expected]


def test_linux_falls_through_to_the_next_player(monkeypatch):
    linux, tools = _linux_with(monkeypatch, ("aplay", "ffplay"))
    assert linux.play_file(WAV, 0.5) is True
    assert tools.commands == [["aplay", "-q", "--", WAV]]  # 轮到的是 aplay，它不认音量


def test_linux_plays_nothing_when_no_player_is_installed(monkeypatch):
    linux, tools = _linux_with(monkeypatch, ())
    assert linux.play_file(WAV) is False
    assert linux.play_file_looping(WAV, 0.5) is False
    assert tools.commands == []


def test_linux_loop_takes_the_volume_and_can_be_stopped(monkeypatch):
    linux, tools = _linux_with(monkeypatch, ("paplay",))
    assert linux.play_file_looping(WAV, 0.5) is True
    assert tools.commands == [["paplay", "--volume=32768", "--", WAV]]
    linux.stop_audio()
    assert linux._loop_proc is None
    assert tools.procs[0].terminated


@pytest.mark.parametrize(
    "answer,expected",
    [((1, 3), True), ((1, 1), True), ((1, 0), False), (None, False)],
)
def test_linux_screen_off_reads_the_dpms_level(monkeypatch, answer, expected):
    linux, _tools = _linux_with(monkeypatch, ())
    assert linux.screen_off(query=lambda: answer) is expected


def test_linux_screen_queries_are_false_when_they_cannot_tell(monkeypatch):
    linux, _tools = _linux_with(monkeypatch, ())

    def boom():
        raise OSError("X 服务器断了")

    assert linux.screen_off(query=boom) is False
    assert linux.screen_locked() is False  # Linux 上没有可靠的锁屏状态
