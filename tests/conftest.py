"""测试的公共夹具。

每个测试都拿到一个隔离的应用主目录，任何情况下都不会碰真实的主目录
（~/Library/Application Support/deskling、%APPDATA%\\deskling、~/.config/deskling）。
"""

import os
import socket
import sys
import tempfile
from pathlib import Path

import pytest

from deskling import platform

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))  # 不安装也能跑 pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 兜底：万一某个测试忘了用 home 夹具，也只会落到临时目录
os.environ.setdefault("DESKLING_HOME", tempfile.mkdtemp(prefix="deskling-tests-"))

from deskling.core import i18n  # noqa: E402
from deskling.core.config import config_from_dict  # noqa: E402


@pytest.fixture(autouse=True)
def zh_ui():
    """界面文案固定中文。断言都按中文写，别让上一个测试改过的语言漏过来。"""
    i18n.set_language("zh")
    yield
    i18n.set_language("zh")


class Clock:
    """受控时钟。"""

    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Recorder:
    """接住 sim 的说话和叫声。"""

    def __init__(self):
        self.said = []
        self.calls = 0

    def say(self, text):
        self.said.append(text)

    def call(self):
        self.calls += 1


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """测试一律不许联网。需要接口的地方都换成假的。"""

    def refuse(*args, **kwargs):
        raise RuntimeError("测试里不许联网（见 tests/conftest.py 的 no_network）")

    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def home(tmp_path, monkeypatch):
    """隔离的应用主目录。"""
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("DESKLING_HOME", str(h))
    for key in (
        "DESKLING_API_KEY",
        "DESKLING_API_BASE",
        "DESKLING_MODEL",
        "DESKLING_PLATFORM",
    ):
        monkeypatch.delenv(key, raising=False)
    return h


@pytest.fixture
def clean_env(monkeypatch):
    """清掉会影响配置的环境变量。"""
    for key in ("DESKLING_API_KEY", "DESKLING_API_BASE", "DESKLING_MODEL"):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def config():
    """一份全默认的配置（不读任何文件）。"""
    return config_from_dict({}, env={})


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def recorder():
    return Recorder()


@pytest.fixture
def autostart(monkeypatch):
    """开机自启的替身。测试里一律不碰系统。"""
    state = {"enabled": False, "calls": [], "error": None, "supported": True}
    monkeypatch.setattr(platform, "autostart_supported", lambda: state["supported"])
    monkeypatch.setattr(platform, "autostart_enabled", lambda: state["enabled"])

    def set_it(enabled):
        state["calls"].append(enabled)
        if state["error"]:
            return state["error"]
        state["enabled"] = enabled
        return None

    monkeypatch.setattr(platform, "set_autostart", set_it)
    return state


class FakeWinreg:
    """接口形状和真的 winreg 一样的假注册表：函数都在模块级，第一个参数是键句柄。

    这样在 macOS 和 Linux 上也能测 Windows 的开机自启逻辑，而且不碰任何真的注册表。
    """

    HKEY_CURRENT_USER = "HKCU"
    HKEY_LOCAL_MACHINE = "HKLM"
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self):
        self.store = {}

    class _Key:
        def __init__(self, store, path):
            self.store, self.path = store, path

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def OpenKey(self, root, path, reserved=0, access=0):
        key = (root, path)
        self.store.setdefault(key, {})
        return self._Key(self.store, key)

    def SetValueEx(self, key, name, reserved, typ, data):
        key.store.setdefault(key.path, {})[name] = data

    def DeleteValue(self, key, name):
        values = key.store.get(key.path, {})
        if name not in values:
            raise FileNotFoundError(name)
        del values[name]

    def QueryValueEx(self, key, name):
        values = key.store.get(key.path, {})
        if name not in values:
            raise FileNotFoundError(name)
        return values[name], self.REG_SZ

    def values(self):
        return list(self.store.values())[0] if self.store else {}


@pytest.fixture
def fake_winreg():
    return FakeWinreg()


def drive(sim, clock, bounds, seconds, idle=0.0, step=0.07):
    """按动画帧间隔推进 sim 若干秒。返回推进的拍数。"""
    ticks = int(round(seconds / step))
    for _ in range(ticks):
        clock.advance(step)
        sim.step(clock(), bounds, idle)
    return ticks
