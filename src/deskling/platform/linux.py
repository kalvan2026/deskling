"""Linux 后端（实验性，社区维护）：X11 查键鼠空闲，pipewire / pulse / alsa 放叫声。

Wayland 下没有统一的键鼠空闲接口，idle_seconds() 会返回 0.0，
「主人离开自动睡」功能因此不生效，其它功能不受影响。
"""

import ctypes
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from deskling import APP_NAME, BUNDLE_ID
from deskling.core import paths

log = logging.getLogger(__name__)

_x11 = None  # (XOpenDisplay 句柄, Xss 查询函数) 缓存；False 表示不可用


def idle_seconds() -> float:
    """X11 下用 XScreenSaver 扩展查空闲秒数。不可用时返回 0.0。"""
    global _x11
    if _x11 is None:
        _x11 = _load_xss()
    if not _x11:
        return 0.0
    display, query, root = _x11
    info = _XScreenSaverInfo()
    try:
        if query(display, root, ctypes.byref(info)):
            return info.idle / 1000.0
    except Exception:  # noqa: BLE001
        log.debug("XScreenSaverQueryInfo 失败", exc_info=True)
    return 0.0


def preferred_language() -> str:
    """Linux 不做额外探测：系统语言本来就在 LANG 等环境变量里，i18n 已有覆盖。

    返回空串表示「平台层没有补充信息」。
    """
    return ""


class _XScreenSaverInfo(ctypes.Structure):
    _fields_ = [
        ("window", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("kind", ctypes.c_int),
        ("til_or_since", ctypes.c_ulong),
        ("idle", ctypes.c_ulong),
        ("eventMask", ctypes.c_ulong),
    ]


def _load_xss():
    try:
        x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        xss = ctypes.cdll.LoadLibrary("libXss.so.1")
    except OSError as e:
        log.debug("X11 / XScreenSaver 库不可用: %s", e)
        return False
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    xss.XScreenSaverQueryInfo.restype = ctypes.c_int
    xss.XScreenSaverQueryInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.POINTER(_XScreenSaverInfo),
    ]
    display = x11.XOpenDisplay(None)
    if not display:
        return False
    return display, xss.XScreenSaverQueryInfo, x11.XDefaultRootWindow(display)


def reduce_motion_enabled() -> bool:
    """Linux 没有跨桌面的减弱动态开关，一律按「没开」处理。"""
    return False


def pet_window_flags(Qt):
    return Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool


def tune_window(widget) -> bool:
    return False


# (命令, wav 之前是否要 --) —— 按常见程度排序，用到哪个算哪个
_PLAYERS: List[Tuple[Tuple[str, ...], bool]] = [
    (("paplay",), True),
    (("aplay", "-q"), True),
    (("canberra-gtk-play", "-f"), False),
    (("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"), True),
]


def ui_font_family() -> str:
    return "Noto Sans CJK SC"


def open_file(path: Path) -> bool:
    try:
        subprocess.Popen(
            ["xdg-open", str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (OSError, ValueError) as e:
        log.debug("xdg-open 启动失败: %s", e)
        return False


def play_file(path: Path) -> bool:
    for cmd, sep in _PLAYERS:
        if shutil.which(cmd[0]) is None:
            continue
        try:
            subprocess.Popen(
                list(cmd) + (["--"] if sep else []) + [str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except (OSError, ValueError) as e:
            log.debug("%s 启动失败: %s", cmd[0], e)
    return False


_loop_proc = None  # 循环播放中的播放器进程（呼噜声）；None 表示没有


def play_file_looping(path: Path, volume: float = 1.0) -> bool:
    """循环播放。这些播放器都不会循环，所以放的是一段很长的录音（近一分钟），
    放完由 SoundPlayer 负责再起一次。``volume`` 在这里不起作用。"""
    global _loop_proc
    stop_audio()
    for cmd, sep in _PLAYERS:
        if shutil.which(cmd[0]) is None:
            continue
        try:
            _loop_proc = subprocess.Popen(
                list(cmd) + (["--"] if sep else []) + [str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except (OSError, ValueError) as e:
            log.debug("%s 启动失败: %s", cmd[0], e)
    _loop_proc = None
    return False


def stop_audio() -> None:
    """停掉循环播放。没有在放就是空操作。"""
    global _loop_proc
    proc, _loop_proc = _loop_proc, None
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                proc.kill()
    except OSError:
        log.debug("停止播放器失败", exc_info=True)


def audio_loops_natively() -> bool:
    return False


# ---------------------------------------------------------------- 开机自启
def autostart_path(home: Optional[Path] = None, config_home: Optional[Path] = None) -> Path:
    """~/.config/autostart/<Bundle ID>.desktop"""
    if config_home is not None:
        base = Path(config_home)
    elif home is not None:
        base = Path(home) / ".config"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / f"{BUNDLE_ID}.desktop"


def autostart_supported() -> bool:
    return True


def autostart_enabled() -> bool:
    return autostart_path().is_file()


def set_autostart(
    enabled: bool, home: Optional[Path] = None, config_home: Optional[Path] = None
) -> Optional[str]:
    """打开或关掉开机自启（XDG autostart）。成功返回 None，失败返回一句话。"""
    path = autostart_path(home, config_home)
    if not enabled:
        try:
            path.unlink()
        except FileNotFoundError:
            return None
        except OSError as e:
            return f"没能关掉开机自启：{e}"
        return None
    command, env = paths.launch_command()
    if env:
        command = ["env"] + [f"{k}={v}" for k, v in env.items()] + command
    entry = "\n".join(
        [
            "[Desktop Entry]",
            "Type=Application",
            f"Name={APP_NAME}",
            "Exec=" + subprocess.list2cmdline(command).replace('"', r"\""),
            "X-GNOME-Autostart-enabled=true",
            "",
        ]
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry, encoding="utf-8")
    except OSError as e:
        return f"没能打开开机自启：{e}"
    return None
