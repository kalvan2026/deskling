"""测试的公共夹具。

每个测试都拿到一个隔离的应用主目录，任何情况下都不会碰真实的主目录
（~/Library/Application Support/deskling、%APPDATA%\\deskling、~/.config/deskling）。
"""

import importlib
import os
import random
import socket
import sys
import tempfile
import time
from pathlib import Path

import pytest

from deskling import platform

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))  # 不安装也能跑 pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# 兜底：万一某个测试忘了用 home 夹具，也只会落到临时目录
os.environ.setdefault("DESKLING_HOME", tempfile.mkdtemp(prefix="deskling-tests-"))

from deskling import platform as _pet_platform  # noqa: E402
from deskling.core import i18n  # noqa: E402
from deskling.core.config import config_from_dict  # noqa: E402

# 真的「减弱动态效果」探针：垫片要换掉包级这一个，个别测平台层回退的测试换回它
REAL_MOTION_PROBE = _pet_platform.reduce_motion_enabled


@pytest.fixture(autouse=True)
def zh_ui():
    """界面文案固定中文。断言都按中文写，别让上一个测试改过的语言漏过来。"""
    i18n.set_language("zh")
    yield
    i18n.set_language("zh")


@pytest.fixture(autouse=True)
def motion_free(monkeypatch):
    """「减弱动态效果」一律当作没开。这些测试看的是动画的种种样子，不看这台机器
    此刻的无障碍设置——有的 CI 机器系统设置里本来就关了动画（问出来是开着）。
    要测开着的样子，自己把 ``deskling.platform.reduce_motion_enabled`` 换成
    ``lambda: True`` 再 ``refresh_motion_pref``；测平台层本身的回退逻辑，
    换回 ``REAL_MOTION_PROBE``。"""
    monkeypatch.setattr(_pet_platform, "reduce_motion_enabled", lambda: False)


@pytest.fixture(autouse=True)
def a_fixed_dice():
    """每条测试都从同一副骰子开始。桌宠的主随机流默认用的是全局的 ``random``：
    不种下种子的话，同一条测试这一次它睡着了、下一次没有，时过时不过。"""
    state = random.getstate()
    random.seed(20270205)
    yield
    random.setstate(state)


# 受控时钟的默认起点：固定在某个周一的本地 21:46:40。写成「本地几点几分」，不写秒数：
# 1_000_000 秒是 UTC 的 13:46:40，换一个时区就是另一个钟点。在洛杉矶是清晨 5:46，
# 落进深夜作息「两点以后先睡」那一段，走路、打盹的测试看到的全是睡觉。
# 挑 21:46:40，是因为在 UTC+8 下它和从前那个 1_000_000 是同一时刻。
CLOCK_START = time.mktime((1970, 1, 12, 21, 46, 40, 0, 0, -1))


class Clock:
    """受控时钟。"""

    def __init__(self, start=CLOCK_START):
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
def no_pack_left_behind():
    """每条测试前后都不留任何包。随程序发布的内置包是搭起桌宠（``silent_app``、``--check``）
    时装上的，角色、叫声、围巾的戴法都登记在全局表里：不拍平的话，前一条测试搭过的桌宠
    会让后一条多出一只角色来。"""
    from deskling import packs

    packs.restore_all()
    yield
    packs.restore_all()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """测试一律不许联网。需要接口的地方都换成假的。"""

    def refuse(*args, **kwargs):
        raise RuntimeError("测试里不许联网（见 tests/conftest.py 的 no_network）")

    monkeypatch.setattr(socket.socket, "connect", refuse)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_hotkey_backend: 这条测试自己管快捷键的系统接口（测的就是平台后端这一层）",
    )


@pytest.fixture(autouse=True)
def no_real_hotkeys(request, monkeypatch):
    """任何测试都不真的去登记全局快捷键：那会占住这台机器上的组合键。
    三个平台后端一律回答「这个系统做不到」，和 Linux 上一样。
    标了 ``real_hotkey_backend`` 的测试除外（tests/test_hotkeys.py）：它们测的就是后端这一层，
    系统接口由它们自己换成假的。"""
    if request.node.get_closest_marker("real_hotkey_backend") is not None:
        return
    for name in ("macos", "windows", "linux"):
        module = importlib.import_module(f"deskling.platform.{name}")
        monkeypatch.setattr(
            module, "hotkey_register", lambda key, mods, handler, **kw: "unsupported"
        )
        monkeypatch.setattr(module, "hotkey_unregister", lambda key, mods, **kw: None)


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
def silent_app(home, monkeypatch):
    """不出声的完整应用。否则测试和 CI 里会真的喵出来。"""
    from deskling import app
    from deskling import platform as pet_platform
    from deskling.ui import pet_window

    monkeypatch.setattr("deskling.platform.play_file", lambda path, volume=1.0: True)
    # 屏幕一律当「亮着、没锁」：这台机器跑测试的时候锁没锁，不该影响结果
    monkeypatch.setattr(pet_platform, "screen_locked", lambda: False)
    monkeypatch.setattr(pet_platform, "screen_off", lambda: False)
    pet_window._GUARD_ERRORS.clear()

    def build(**kwargs):
        return app.PetApp(home, config_from_dict({}, env={}), silent=True, **kwargs)

    return build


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
