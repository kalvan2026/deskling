"""平台层：后端选择、门面函数的容错、窗口标志。

在哪个系统上跑这套测试都行：别的平台的后端在这里不可用，但绝不能抛异常。
"""

import importlib

import pytest

from deskling import platform
from deskling.core import paths

BACKENDS = ("macos", "windows", "linux")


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
    "pet_window_flags",
    "tune_window",
    "play_file",
    "ui_font_family",
    "open_file",
    "autostart_supported",
    "autostart_enabled",
    "set_autostart",
    "preferred_language",
)


def test_current_backend_is_importable():
    assert platform.current() is not None
    for name in BACKEND_API:
        assert callable(getattr(platform.current(), name)), name


@pytest.mark.parametrize("name", BACKENDS)
def test_every_backend_declares_the_full_interface(name):
    backend = importlib.import_module("deskling.platform." + name)
    for member in BACKEND_API:
        assert callable(getattr(backend, member, None)), (name, member)
    assert backend.ui_font_family()  # 每个平台都有自己的界面字体


@pytest.mark.parametrize("name", BACKENDS)
def test_every_backend_survives_running_on_a_foreign_system(tmp_path, name):
    """比如在 Mac 上调用 Windows 后端：功能用不了，但不许抛异常。"""
    backend = importlib.import_module("deskling.platform." + name)
    idle = backend.idle_seconds()
    assert isinstance(idle, float) and idle >= 0.0
    assert backend.play_file(tmp_path / "nope.wav") in (True, False)
    assert backend.tune_window(None) in (True, False)
    assert backend.open_file(tmp_path / "nope.txt") in (True, False)


def test_facade_idle_seconds_is_a_non_negative_number():
    assert isinstance(platform.idle_seconds(), float)
    assert platform.idle_seconds() >= 0.0


@pytest.mark.parametrize("broken", [RuntimeError("boom"), None])
def test_facade_never_raises_even_if_the_backend_breaks(monkeypatch, broken):
    class Backend:
        def idle_seconds(self):
            if broken is None:
                return float("nan")  # 坏数据也要兜住
            raise broken

        def tune_window(self, widget):
            raise broken

        def play_file(self, path):
            raise broken

    monkeypatch.setattr(platform, "current", lambda: Backend())
    assert platform.idle_seconds() == 0.0
    assert platform.tune_window(None) is False
    assert platform.play_file("x.wav") is False


def test_play_file_with_a_missing_file_does_not_raise(tmp_path):
    assert platform.play_file(tmp_path / "nope.wav") in (True, False)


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


def test_reduce_motion_facade_never_raises(monkeypatch):
    """平台检测炸了也按「没开」处理：界面动效照常，只是少了一份体贴。"""

    class Broken:
        pass

    monkeypatch.setattr(platform, "current", lambda: Broken())
    assert platform.reduce_motion_enabled() is False


def test_macos_reduce_motion_returns_a_bool():
    from deskling.platform import macos

    # 真机（macOS）上应当能查到 NSWorkspace；其它平台跑不到这里
    assert isinstance(macos.reduce_motion_enabled(), bool)
