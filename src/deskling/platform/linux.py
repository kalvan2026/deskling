"""Linux 后端（实验性，社区维护）：X11 查键鼠空闲和息屏，pipewire / pulse / alsa 放叫声。

Wayland 下没有统一的键鼠空闲和息屏接口，idle_seconds() 会返回 0.0、screen_off()
返回 False，「主人离开自动睡」功能因此不生效，其它功能不受影响。
全局快捷键在 Linux 上不做（X11、Wayland 都不行），hotkey_supported() 返回 False。
"""

import ctypes
import logging
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from deskling import APP_NAME, BUNDLE_ID
from deskling.core import paths

log = logging.getLogger(__name__)

_x11 = None  # (XOpenDisplay 句柄, Xss 查询函数, 根窗口) 缓存；False 表示不可用


def _x11_session():
    """打开好的 X11 连接和 XScreenSaver 查询函数；不可用返回 False。"""
    global _x11
    if _x11 is None:
        _x11 = _load_xss()
    return _x11


def idle_seconds() -> float:
    """X11 下用 XScreenSaver 扩展查空闲秒数。不可用时返回 0.0。"""
    session = _x11_session()
    if not session:
        return 0.0
    display, query, root = session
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


def home_window_flags(Qt):
    # 和桌宠一样用 Tool 藏出任务栏；不置顶（它要垫在别的窗口底下），不接焦点
    return Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.Tool


def tune_window(widget) -> bool:
    return False


def sink_window(widget) -> bool:
    """把窗口垫到别的窗口底下：Qt 的 lower()。调用方在窗口露面之前先调一次，露面之后
    再压一次。窗口连句柄都还没有（拿不到 QWindow）返回 False。

    没有在真机验证：X11 下要看窗口管理器认不认，Wayland 下叠放次序由合成器说了算，
    应用自己多半改不动。调用方看到 False 就不该把窗口摆出来。"""
    try:
        handle = widget.windowHandle()
        if handle is None:
            return False
        handle.lower()
        return True
    except Exception:  # noqa: BLE001
        log.debug("窗口贴底失败", exc_info=True)
        return False


def _paplay_volume(volume: float) -> List[str]:
    # --volume=VOLUME：0（静音）到 65536（原声）。短选项 -v 是 --verbose，只能写长选项
    return ["--volume=" + str(int(round(volume * 65536)))]


def _canberra_volume(volume: float) -> List[str]:
    # -V 是分贝：0 原声，-6 大约一半响，不到 -60 的都按 -60 算（基本听不见）。
    # 小写的 -v 是版本号，别写错。
    decibels = max(-60.0, 20.0 * math.log10(volume)) if volume > 0.0 else -60.0
    return ["-V", f"{decibels:.1f}"]


def _ffplay_volume(volume: float) -> List[str]:
    # -volume：0 静音，100 不衰减不放大
    return ["-volume", str(int(round(volume * 100)))]


# (命令, wav 前面是否要 --, 音量参数怎么写) —— 按常见程度排序，用到哪个算哪个。
# 第三项是 None 表示这个播放器不认音量，只能照原声放。
_PLAYERS: List[Tuple[Tuple[str, ...], bool, Optional[Callable[[float], List[str]]]]] = [
    (("paplay",), True, _paplay_volume),
    (("aplay", "-q"), True, None),
    (("canberra-gtk-play", "-f"), False, _canberra_volume),
    (("ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"), True, _ffplay_volume),
]


def _command(entry, volume: float, path: Path) -> List[str]:
    """拼出播放器的完整命令行。音量参数紧跟在程序名后面，路径永远排在最后。
    音量是 1.0（原声）时不带任何音量参数，和不支持音量时的命令行一模一样。"""
    cmd, sep, volume_of = entry
    args = list(cmd[:1])
    if volume_of is not None and volume != 1.0:
        args += volume_of(volume)
    return args + list(cmd[1:]) + (["--"] if sep else []) + [str(path)]


def _spawn(args: List[str]) -> Optional[subprocess.Popen]:
    """起一个播放器进程。没装这个播放器或者起不来返回 None。"""
    if shutil.which(args[0]) is None:
        return None
    try:
        return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, ValueError) as e:
        log.debug("%s 启动失败: %s", args[0], e)
        return None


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


def play_file(path: Path, volume: float = 1.0) -> bool:
    """起第一个找得到的播放器。volume 是 0 到 1 的音量：只有部分播放器生效
    （paplay、canberra-gtk-play、ffplay），aplay 不认音量，照原声放。"""
    volume = min(1.0, max(0.0, float(volume)))
    return any(_spawn(_command(entry, volume, path)) is not None for entry in _PLAYERS)


_loop_proc = None  # 循环播放中的播放器进程（呼噜声）；None 表示没有


def play_file_looping(path: Path, volume: float = 1.0) -> bool:
    """循环播放。这些播放器都不会循环，所以放的是一段很长的录音（近一分钟），
    放完由 SoundPlayer 负责再起一次。volume 和 play_file 一样：只有部分播放器生效。"""
    global _loop_proc
    stop_audio()
    volume = min(1.0, max(0.0, float(volume)))
    for entry in _PLAYERS:
        proc = _spawn(_command(entry, volume, path))
        if proc is not None:
            _loop_proc = proc
            return True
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


# ---------------------------------------------------------------- 锁屏 / 息屏
DPMS_MODE_ON = 0  # X11 的 DPMSModeOn；1 standby、2 suspend、3 off 都算息屏

_dpms = None  # (DPMSQueryExtension, DPMSInfo) 两个函数的缓存；False 表示不可用


def _dpms_api():
    """Xext 里查 DPMS 的两个函数，装好原型。不可用返回 False。"""
    global _dpms
    if _dpms is None:
        try:
            xext = ctypes.cdll.LoadLibrary("libXext.so.6")
        except OSError as e:
            _dpms = False
            log.debug("Xext 库不可用，息屏检测不可用: %s", e)
        else:
            xext.DPMSQueryExtension.restype = ctypes.c_int  # Bool
            xext.DPMSQueryExtension.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_int),
            ]
            xext.DPMSInfo.restype = ctypes.c_int  # Status
            xext.DPMSInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint16),
                ctypes.POINTER(ctypes.c_int),
            ]
            _dpms = (xext.DPMSQueryExtension, xext.DPMSInfo)
    return _dpms


def _dpms_level() -> Optional[Tuple[int, int]]:
    """问 X 服务器：DPMS 开没开、现在是什么电平。没有 X11、没有 DPMS 扩展返回 None。"""
    session = _x11_session()
    api = _dpms_api()
    if not session or not api:
        return None
    display = session[0]
    query_extension, info = api
    major, minor = ctypes.c_int(), ctypes.c_int()
    if not query_extension(display, ctypes.byref(major), ctypes.byref(minor)):
        return None  # 这个 X 服务器没有 DPMS 扩展
    level, enabled = ctypes.c_uint16(), ctypes.c_int()
    if not info(display, ctypes.byref(level), ctypes.byref(enabled)):
        return None
    return enabled.value, level.value


def screen_locked() -> bool:
    """屏幕是不是锁着。Linux 上拿不到可靠的答案，一律返回 False。

    X11 没有「锁屏了」这个标准状态（每个桌面环境各有各的锁屏程序），Wayland 下
    更是每个合成器一套协议。现成的办法要么引第三方的 D-Bus 库，要么每次轮询都
    起一个子进程去问桌面环境，都太重；拿不到就当作没锁。
    """
    return False


def screen_off(query=None) -> bool:
    """显示器是不是息屏了（X11 的 DPMS 电平）。纯查询，不需要任何权限。

    Wayland、X11 服务器没有 DPMS 扩展、出错都返回 False，含义是「当作亮着」。
    锁屏软件自己画出来的黑屏不经过 DPMS，这里看不出来。
    没有在真机上验证过。

    query 可以替换（测试时用假的）：它去问 X 服务器，返回 (DPMS 开没开, 电平)
    或者 None。
    """
    try:
        result = (_dpms_level if query is None else query)()
        return result is not None and result[1] != DPMS_MODE_ON
    except Exception:  # noqa: BLE001 - 检测失败按亮着处理
        log.debug("息屏检测失败", exc_info=True)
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


# ---------------------------------------------------------------- 全局快捷键
def hotkey_supported() -> bool:
    """这个系统上能不能登记全局快捷键。Linux 上做不到，返回 False。

    X11 得自己抢键（XGrabKey）再跑一条事件循环，Wayland 下根本没有跨程序的全局快捷键
    接口（每个合成器一套协议），所以不做：hotkey_register 一律返回 "unsupported"，
    设置里的快捷键在这一栏照实说「这个系统用不了」，别的不受影响。
    """
    return False


def hotkey_register(key, mods, handler) -> Optional[str]:
    """登记一个全局快捷键。Linux 上不做，一律返回 "unsupported"（见 hotkey_supported）。"""
    return "unsupported"


def hotkey_unregister(key, mods) -> None:
    """注销一个全局快捷键。没登记过也静默；Linux 上什么都不做。"""
    return None


# ---------------------------------------------------------------- 音乐伴侣
def now_playing() -> Optional[Tuple[bool, str]]:
    """正在放的歌：Linux 上还没有这条路，一律返回 None（「问不成」）。"""
    return None


# ---------------------------------------------------------------- 剪贴板

_CLIP_TEXT_SEC = 2.0  # 读一次文本的耐心
_CLIP_TARGETS_SEC = 2.0  # 列一遍剪贴板里有哪些类的耐心


def clipboard_snapshot() -> Optional[Tuple[str, str]]:
    """剪贴板里此刻有什么：``("text", 文字)`` / ``("image", target 列表的记号)`` /
    ``("none", "")``；问不出（wl-paste 和 xclip 都不在）返回 ``None``。
    只在纸面上核过，没在真机上试过。

    Wayland 和 X11 各有一条路，哪条在用哪条答。文字只在这一问的答案里过一道手
    （认一认有没有、压一枚指纹是剪贴板伙伴的事），不落盘、不外发。桌面的剪贴板
    管理器千差万别，读不到就算了，不重试。图片的「记号」是图片类的 target 名，
    够认「换了没有」，不是内容。
    """
    ran = False  # 至少一条路在：问不出和「空剪贴板」是两回事
    for name, args in (
        ("wl-paste", ()),  # Wayland
        ("xclip", ("-selection", "clipboard", "-o")),  # X11
    ):
        exe = shutil.which(name)
        if exe is None:
            continue
        ran = True
        try:
            proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
                [exe, *args], capture_output=True, timeout=_CLIP_TEXT_SEC
            )
        except (subprocess.TimeoutExpired, OSError):
            continue
        if proc.returncode == 0:
            text = proc.stdout.decode("utf-8", errors="replace")
            if text.strip():
                return ("text", text)
    # 没有文字：看一眼是不是一张图片（列 target，有 image/* 就是）
    exe = shutil.which("xclip")
    if exe is not None:
        ran = True
        try:
            proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
                [exe, "-selection", "clipboard", "-o", "-t", "TARGETS"],
                capture_output=True,
                timeout=_CLIP_TARGETS_SEC,
            )
        except (subprocess.TimeoutExpired, OSError):
            proc = None
        if proc is not None and proc.returncode == 0:
            marks = sorted(
                line.strip()
                for line in proc.stdout.decode("utf-8", errors="replace").splitlines()
                if line.strip().startswith("image/")
            )
            if marks:
                return ("image", ",".join(marks))
    return ("none", "") if ran else None


# ---------------------------------------------------------------- 说话（系统语音）

_TTS_READ_SEC = 60.0  # 读一句短话的耐心


def tts_speak(
    text: str,
    *,
    lang: str = "zh",
    rate: float = 1.0,
    pitch: float = 1.0,
    volume: float = 1.0,
    work_dir=None,
) -> bool:
    """用系统自带的语音（speech-dispatcher）把一句话读出来，读完才返回
    （调用方放在自己的线程里）。读不成（没有 spd-say、卡住、报错）返回 False。
    只在纸面上核过，没在真机上试过。

    语速和音高按 speech-dispatcher 的 -100~100 给，音量没有对应的参数，
    跟随系统音量。声音只在本地合成，一句话都不往外发。``work_dir`` 用不上。
    """
    exe = shutil.which("spd-say")
    if exe is None:
        return False
    body = str(text).strip()[:200]
    if not body:
        return False
    locale = "zh" if str(lang or "").lower().startswith("zh") else "en"
    rate_n = max(-100, min(100, int(round((max(0.2, float(rate)) - 1.0) * 50))))
    pitch_n = max(-100, min(100, int(round((min(2.0, max(0.5, float(pitch))) - 1.0) * 50))))
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [exe, "-l", locale, "-w", "-r", str(rate_n), "-p", str(pitch_n), body],
            capture_output=True,
            timeout=_TTS_READ_SEC,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0


def fullscreen_app() -> Optional[bool]:
    """Linux 上没有一条不装扩展就靠得住的路（GNOME、KDE 各要各的接口）：
    照实说问不出，免打扰只按日历上的时段算。"""
    return None
