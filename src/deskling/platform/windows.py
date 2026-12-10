"""Windows 后端：GetLastInputInfo 查键鼠空闲、winsound 放叫声、注册表里的 Run 项做开机自启、
RegisterHotKey 登记全局快捷键。

这部分按官方接口实现，只在 CI 上验证过，还没有经过足够的真机检验。
"""

import atexit
import ctypes
import functools
import json
import logging
import os
import shutil
import struct
import subprocess
import threading
from collections import deque
from ctypes import wintypes
from pathlib import Path
from typing import Callable, NamedTuple, Optional, Tuple

from deskling.core import paths

log = logging.getLogger(__name__)


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    """用户键鼠空闲秒数（GetLastInputInfo，不需要任何权限）。

    拿不到时返回 0.0，语义是「主人在场」。
    """
    try:
        user32 = ctypes.windll.user32
        user32.GetTickCount.restype = wintypes.DWORD
        info = _LASTINPUTINFO(cbSize=ctypes.sizeof(_LASTINPUTINFO))
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        # 两个都是毫秒计数，约 49.7 天回绕一次；按无符号数相减再取低 32 位
        return ((user32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0
    except Exception:  # noqa: BLE001
        log.debug("GetLastInputInfo 失败", exc_info=True)
        return 0.0


def reduce_motion_enabled() -> bool:
    """系统是否关掉了客户区动画（性能选项里的「在最大化和最小化时显示窗口动画」等）。

    用 SystemParametersInfo 的 SPI_GETCLIENTAREAANIMATION。只在 Windows 上有效，
    本机是 macOS，这块照文档实现、未在真机验证。
    """
    try:
        import ctypes

        SPI_GETCLIENTAREAANIMATION = 0x1042
        animation_on = ctypes.c_bool(True)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(animation_on), 0
        )
        if not ok:
            return False
        return not animation_on.value
    except Exception:  # noqa: BLE001 - 检测失败按没开处理
        return False


def preferred_language() -> str:
    """系统界面语言（GetUserDefaultUILanguage）。中文给 "zh"，其他给 "en"，读不到返回空串。

    只在 CI 的 Windows runner 上验证过，还没有经过真机检验。
    """
    try:
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0xFF
    except Exception:  # noqa: BLE001
        return ""
    return "zh" if langid == 0x04 else "en"  # 0x04 是中文的主语言 ID


def pet_window_flags(Qt):
    # Tool: 不在任务栏和 Alt+Tab 里出现（退出和设置走右键菜单 / 托盘）
    return Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool


def home_window_flags(Qt):
    # 和桌宠一样用 Tool 藏出任务栏和 Alt+Tab；不置顶（它要垫在别的窗口底下），
    # 不接焦点（点它的食盆，你手头的窗口不该失焦）
    return Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus | Qt.Tool


def tune_window(widget) -> bool:
    """目前没有需要调校的地方。"""
    return False


HWND_BOTTOM = 0  # Z 序的最底下
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010


def sink_window(widget, user32=None) -> bool:
    """把窗口垫到 Z 序的最底下：SetWindowPos(HWND_BOTTOM)，不动位置和大小，也不激活它。
    调用方在窗口露面之前先调一次，露面之后再压一次。

    返回系统收没收这一下。按官方接口实现，没有在真机验证：Tool 窗口可能被系统
    排在它认的主窗口之上，调用方看到 False 就不该把窗口摆出来。
    user32 可以替换（测试时用假的）。"""
    try:
        if user32 is None:
            user32 = ctypes.windll.user32
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(int(widget.winId())),
                HWND_BOTTOM,
                0,
                0,
                0,
                0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE,
            )
        )
    except Exception:  # noqa: BLE001
        log.debug("SetWindowPos 失败", exc_info=True)
        return False


def ui_font_family() -> str:
    return "Microsoft YaHei UI"


def open_file(path: Path) -> bool:
    """os.startfile，等同于在资源管理器里双击。"""
    try:
        os.startfile(str(path))  # noqa: S606  (只有 Windows 有这个函数)
        return True
    except (OSError, AttributeError) as e:
        log.debug("startfile 失败: %s", e)
        return False


WAVE_MAPPER = 0xFFFFFFFF  # 默认波形设备的设备标识符，就是 (UINT)-1
MMSYSERR_NOERROR = 0


def _winmm():
    """真的 winmm。只有 Windows 才有，所以用到的时候才导入。"""
    return ctypes.windll.winmm


def _set_wave_volume(winmm, volume: float) -> bool:
    """按官方文档用 winmm.waveOutSetVolume 给默认波形设备设音量（0 到 1）。

    音量是一个 32 位数：低 16 位左声道、高 16 位右声道，0xFFFF 是满音量。
    传的是设备标识符而不是某个打开的句柄，这样它对这台设备的所有实例都管用，
    PlaySound 自己打开的那一份也算在内。返回有没有设上。

    只按文档实现，没有在真机验证。设备不支持音量控制、调用失败都返回 False，
    调用方照原声播放。
    """
    try:
        level = int(round(min(1.0, max(0.0, float(volume))) * 0xFFFF))
        winmm.waveOutSetVolume.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        winmm.waveOutSetVolume.restype = wintypes.UINT
        # WAVE_MAPPER 是个 32 位的无符号数，转成指针时高位补 0
        return winmm.waveOutSetVolume(ctypes.c_void_p(WAVE_MAPPER), level | (level << 16)) == 0
    except Exception:  # noqa: BLE001 - 设不上音量不算事，照原声播放
        log.debug("waveOutSetVolume 失败", exc_info=True)
        return False


def play_file(path: Path, volume: float = 1.0, snd=None, winmm=None) -> bool:
    """winsound 异步播放 wav。新的一声会打断正在播的那声。

    winsound 没有音量，所以每次播放前先用 winmm.waveOutSetVolume 给默认波形设备
    设一次音量：这个音量在本进程里一直留着，上一次调低了、这次不重设的话会一直低。
    设不上就照原声播放。这一段按官方文档实现，没有在真机验证。

    snd 和 winmm 可以替换（测试时用假的 winsound 和 winmm）。
    """
    try:
        if snd is None:
            import winsound

            snd = winsound
        _set_wave_volume(_winmm() if winmm is None else winmm, volume)
        snd.PlaySound(str(path), snd.SND_FILENAME | snd.SND_ASYNC | snd.SND_NODEFAULT)
        return True
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("winsound 播放失败: %s", e)
        return False


_looping = False  # winsound 的循环播放有没有开着


def play_file_looping(path: Path, volume: float = 1.0, snd=None, winmm=None) -> bool:
    """winsound 的循环播放（SND_LOOP），一直放到 stop_audio()。

    winsound 没有音量，循环又没法中途改，所以只在开始之前设一次音量；
    要变只能由 SoundPlayer 停掉重起。设不上就照原声播放。
    循环播放本身只在 CI 的 Windows runner 上跑过；设音量这一步按官方文档实现，
    没有在任何 Windows 上验证过。"""
    global _looping
    try:
        if snd is None:
            import winsound

            snd = winsound
        _set_wave_volume(_winmm() if winmm is None else winmm, volume)
        snd.PlaySound(
            str(path),
            snd.SND_FILENAME | snd.SND_ASYNC | snd.SND_LOOP | snd.SND_NODEFAULT,
        )
        _looping = True
        return True
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("winsound 循环播放失败: %s", e)
        return False


def stop_audio(snd=None) -> None:
    """停掉循环播放。没有在放就是空操作。snd 可以替换（测试时用假的 winsound）。"""
    global _looping
    if not _looping:
        return
    _looping = False
    try:
        if snd is None:
            import winsound

            snd = winsound
        snd.PlaySound(None, snd.SND_PURGE)
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("winsound 停止失败: %s", e)


def audio_loops_natively() -> bool:
    return True


# ---------------------------------------------------------------- 锁屏 / 息屏
WTS_CURRENT_SESSION = 0xFFFFFFFF  # (DWORD)-1：当前会话
WTSSessionInfoEx = 25  # WTS_INFO_CLASS 里带 SessionFlags 的那一项
WTS_SESSIONSTATE_LOCK = 0  # SessionFlags：0 已锁，1 未锁，其余都算不知道

# WTSQuerySessionInformationW(WTSSessionInfoEx) 返回的 WTSINFOEXW 的开头，照 wtsapi32.h：
#   0~3    Level（1 表示后面跟的是 WTSINFOEX_LEVEL1_W）
#   4~7    对齐留白（LEVEL1 里有 8 字节对齐的 LARGE_INTEGER，所以它从第 8 字节开始）
#   8~11   SessionId
#   12~15  SessionState
#   16~19  SessionFlags
# 再往后是窗口站名、用户名、域名：都躺在同一块数据里，这里一个都不读。
_SESSION_FLAGS_OFFSET = 16


def _wtsapi32():
    """真的终端服务 API。只有 Windows 才有，所以用到的时候才导入。"""
    return ctypes.windll.wtsapi32


def _session_info_ex(wts) -> bytes:
    """当前会话的 WTSSessionInfoEx 原始字节。拿不到返回空字节串。"""
    wts.WTSQuerySessionInformationW.restype = wintypes.BOOL
    wts.WTSQuerySessionInformationW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.DWORD),
    ]
    wts.WTSFreeMemory.restype = None
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    # 用 pointer 而不是 byref：假的 wtsapi32 要能从这两个指针里把结果写回来
    buffer = ctypes.pointer(ctypes.c_void_p())
    size = ctypes.pointer(wintypes.DWORD())
    ok = wts.WTSQuerySessionInformationW(
        None,  # WTS_CURRENT_SERVER_HANDLE：问本机
        WTS_CURRENT_SESSION,
        WTSSessionInfoEx,
        buffer,
        size,
    )
    if not ok or not buffer.contents.value:
        return b""
    try:
        return ctypes.string_at(buffer.contents, size.contents.value)
    finally:
        wts.WTSFreeMemory(buffer.contents)


def _session_locked(data: bytes) -> bool:
    """从 WTSSessionInfoEx 的字节里看会话锁没锁。数据太短、版本不认识都当没锁。

    官方文档说 Windows 7 上「已锁」「未锁」两个值是反的；这个程序支持的系统
    不包括 Windows 7，所以不管它。
    """
    if len(data) < _SESSION_FLAGS_OFFSET + 4:
        return False
    level = struct.unpack_from("<I", data, 0)[0]
    if level != 1:
        return False
    return struct.unpack_from("<I", data, _SESSION_FLAGS_OFFSET)[0] == WTS_SESSIONSTATE_LOCK


def screen_locked(wtsapi32=None) -> bool:
    """屏幕是不是锁着。纯查询，不需要任何权限，可以隔几秒问一次。

    按官方文档用 WTSQuerySessionInformationW(WTSSessionInfoEx) 读当前会话的
    SessionFlags。拿不到、出错、数据看不懂都返回 False，含义是「当作没锁」。
    返回的数据里有用户名和域名，这里只读 SessionFlags，别的不碰。

    按文档实现，没有在真机验证。wtsapi32 可以替换（测试时用假的）。
    """
    try:
        wts = _wtsapi32() if wtsapi32 is None else wtsapi32
        return _session_locked(_session_info_ex(wts))
    except Exception:  # noqa: BLE001 - 检测失败按没锁处理
        log.debug("查询会话锁定状态失败", exc_info=True)
        return False


def screen_off() -> bool:
    """显示器是不是息屏了。Windows 上没有便宜的轮询办法（要注册电源通知，
    或者去调没有文档的接口），所以一律返回 False，含义是「当作亮着」。"""
    return False


# ---------------------------------------------------------------- 开机自启
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Deskling"


def autostart_supported() -> bool:
    return True


def _winreg():
    """真的注册表模块。只有 Windows 才有，所以用到的时候才导入。"""
    import winreg

    return winreg


def autostart_enabled(root=None, key_path: str = RUN_KEY, reg=None) -> bool:
    """当前的启动项在不在。reg 和 root 可以替换（测试时用假的注册表）。"""
    reg = _winreg() if reg is None else reg
    try:
        with reg.OpenKey(
            root if root is not None else reg.HKEY_CURRENT_USER, key_path, 0, reg.KEY_READ
        ) as key:
            reg.QueryValueEx(key, VALUE_NAME)
    except OSError:
        return False
    return True


def set_autostart(enabled: bool, root=None, key_path: str = RUN_KEY, reg=None) -> Optional[str]:
    """打开或关掉开机自启（当前用户的 Run 项）。成功返回 None，失败返回一句话。

    打包版写可执行文件的路径；从源码运行时要求已经 pip install 过这个包，
    并且用 pythonw.exe 启动，免得开机时闪一个黑窗口。
    用户随时可以在任务管理器的「启动应用」里再关掉它。
    """
    reg = _winreg() if reg is None else reg
    hive = root if root is not None else reg.HKEY_CURRENT_USER
    if enabled:
        command, _env = paths.launch_command()
        if not paths.is_frozen():
            command[0] = _pythonw(command[0])
        try:
            with reg.OpenKey(hive, key_path, 0, reg.KEY_SET_VALUE) as key:
                reg.SetValueEx(key, VALUE_NAME, 0, reg.REG_SZ, subprocess.list2cmdline(command))
        except OSError as e:
            return f"没能打开开机自启：{e}"
        return None
    try:
        with reg.OpenKey(hive, key_path, 0, reg.KEY_SET_VALUE) as key:
            reg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"没能关掉开机自启：{e}"
    return None


def _pythonw(python: str) -> str:
    """同一个目录下的 pythonw.exe；没有就还是用原来的解释器。"""
    candidate = Path(python).with_name("pythonw.exe")
    return str(candidate) if candidate.is_file() else python


# ---------------------------------------------------------------- 全局快捷键
# 隐私：只登记用户自己在设置里写的那几个组合键，不装全局键盘钩子。系统只往接收线程的
# 消息队列里投 WM_HOTKEY，上面带着登记时给的编号；别的程序的按键、别的按键到不了这里，
# 也不记录、不打印任何按键。
#
# RegisterHotKey 不带窗口时，WM_HOTKEY 投进「调用它的那条线程」的消息队列，所以登记、
# 注销和收消息都搬到一条后台线程上做（_Receiver），别的线程把事情交给它办。

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_NOREMOVE = 0x0000
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008
MOD_NOREPEAT = 0x4000  # 按住不放只触发一次（Windows 7 起支持），和 macOS 上的一样
LAST_FREE_ID = 0xBFFF  # 不带窗口的快捷键，编号只能用在 1 到 0xBFFF 之间
_WAKE_MESSAGE = 0x8000 + 1  # WM_APP + 1：叫醒消息循环去办新交来的事
_HOTKEY_TIMEOUT = 5.0  # 等接收线程答话最多几秒：它卡住了也不能把调用它的主线程一起拖住
_REQUIRED_MODIFIERS = 1 | 2 | 8  # 统一修饰键位里的 Ctrl、Alt、Cmd（Windows 上是 Win 键）

# 统一修饰键位（Ctrl=1、Alt=2、Shift=4、Cmd=8）→ RegisterHotKey 的标志
_WIN_MODIFIERS = (
    (8, MOD_WIN),  # Cmd 位在 Windows 上是 Win 键
    (4, MOD_SHIFT),
    (2, MOD_ALT),
    (1, MOD_CONTROL),
)


def _win_key_code(key: int) -> Optional[int]:
    """统一键码 → Windows 虚拟键码。字母数字的虚拟键码就是大写 ASCII 码，F1 是 0x70。
    不认识的键返回 None。"""
    if ord("A") <= key <= ord("Z") or ord("0") <= key <= ord("9"):
        return key
    if 301 <= key <= 312:
        return 0x70 + key - 301
    if key == 32:
        return 0x20  # VK_SPACE
    return None


def _win_modifiers(mods: int) -> int:
    """统一修饰键位掩码 → RegisterHotKey 的修饰键标志。不认识的位丢掉。"""
    return sum(flag for bit, flag in _WIN_MODIFIERS if mods & bit)


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class _MSG(ctypes.Structure):
    """WinUser.h 的 MSG，字段用定宽类型写：哪个系统上排出来都一样，测试才测得了。"""

    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint32),
        ("wParam", ctypes.c_size_t),
        ("lParam", ctypes.c_ssize_t),
        ("time", ctypes.c_uint32),
        ("pt", _POINT),
    ]


class _HotKeyApi:
    """真的 user32 / kernel32，装好原型放在一起；测试时整个换成假的。

    只有 Windows 上才构造得出来（ctypes.WinDLL 别处没有）。use_last_error=True 让
    ctypes 在每次调用之后把线程的错误码收起来，last_error() 读到的才不会是别的调用留下的。
    """

    def __init__(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32")
        msg = ctypes.POINTER(_MSG)
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.PeekMessageW.argtypes = [
            msg,
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = wintypes.BOOL  # 出错时返回 -1，不能只当 0 / 1 看
        user32.GetMessageW.argtypes = [msg, wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.PostThreadMessageW.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = [
            wintypes.DWORD,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetCurrentThreadId.argtypes = []
        self.register = user32.RegisterHotKey
        self.unregister = user32.UnregisterHotKey
        self.peek_message = user32.PeekMessageW
        self.get_message = user32.GetMessageW
        self.post_thread_message = user32.PostThreadMessageW
        self.current_thread_id = kernel32.GetCurrentThreadId
        self.last_error = ctypes.get_last_error


class _Registration(NamedTuple):
    key: int
    mods: int
    handler: Callable[[], None]


class _Request:
    """交给接收线程办的一件事。work 收这个请求本身；result 是（办成了吗，结果）。"""

    __slots__ = ("work", "done", "result", "abandoned")

    def __init__(self, work: Callable[["_Request"], object]) -> None:
        self.work = work
        self.done = threading.Event()
        self.result = (False, None)
        self.abandoned = False  # 调用方等不及先走了：结果作废，登记上的那一份要撤掉


class _Receiver:
    """在一条后台线程上登记快捷键，并在那条线程上跑 GetMessageW 循环收 WM_HOTKEY。

    没消息的时候 GetMessageW 睡着，不占 CPU；有新的事情交过来时用 PostThreadMessageW
    投一条消息把它叫醒。收到 WM_HOTKEY 就在接收线程上直接调 handler，由上层转回主线程。
    stop() 请它退出，退出前它会把自己登记着的快捷键全部注销。
    按文档实现，没有在真机验证（逻辑有测试，用的是假的 user32）。
    """

    def __init__(self, api) -> None:
        self.api = api
        self.thread_id = 0  # 接收线程的系统线程号，起步之后才有
        self.dead = threading.Event()  # 接收线程已经退出
        self._ids = {}  # 编号 → _Registration。只在接收线程上改
        self._combos = {}  # (key, mods) → 编号
        self._next_id = 1
        self._pending = deque()  # 等着办的请求
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="deskling-hotkeys", daemon=True)

    def start(self) -> bool:
        """起线程，等它把消息队列建好。没等到返回 False。"""
        self._thread.start()
        self._ready.wait(_HOTKEY_TIMEOUT)
        return bool(self.thread_id)

    def stop(self) -> None:
        """请它退出，并等一会儿（最多 _HOTKEY_TIMEOUT 秒）。"""
        self._ready.wait(_HOTKEY_TIMEOUT)
        if self.thread_id and not self.dead.is_set():
            try:
                self.api.post_thread_message(self.thread_id, WM_QUIT, 0, 0)
            except Exception:  # noqa: BLE001 - 请不动它也只能由它去（守护线程，进程退出时跟着走）
                log.debug("没能通知快捷键接收线程退出", exc_info=True)
        if self._thread.ident is not None:
            self._thread.join(_HOTKEY_TIMEOUT)

    def register(self, key, mods, handler) -> tuple:
        """在接收线程上登记一个组合键。返回（办成了吗，原因码或 None）。"""
        work = functools.partial(self._register_one, key=key, mods=mods, handler=handler)
        return self.submit(work)

    def unregister(self, key, mods) -> None:
        """在接收线程上注销一个组合键。"""
        # 键和修饰键走仅关键字参数：work 是按 work(req) 调的，位置参数会整体错一位
        self.submit(functools.partial(self._unregister_one, key=key, mods=mods))

    def submit(self, work) -> tuple:
        """把一件事交过去，等它办完。没等到答话返回（False, None）。"""
        req = _Request(work)
        if threading.get_ident() == self._thread.ident:
            # 接收线程自己交来的（回调里又去登记或注销快捷键）：直接办，等自己回话就死锁了
            try:
                return True, req.work(req)
            except Exception:  # noqa: BLE001
                log.debug("接收线程办事出错", exc_info=True)
                return False, None
        with self._lock:
            if self.dead.is_set():
                return False, None  # 线程已经退了，不会有人办；别让调用方白等
            self._pending.append(req)
        # 叫醒消息循环去办。投不进去的话下面等不到答话，按没办成算
        self.api.post_thread_message(self.thread_id, _WAKE_MESSAGE, 0, 0)
        if not req.done.wait(_HOTKEY_TIMEOUT):
            req.abandoned = True
            return False, None
        return req.result

    def _register_one(self, req, *, key, mods, handler) -> Optional[str]:
        if req.abandoned:
            return "error"  # 调用方已经不等了
        if not mods & _REQUIRED_MODIFIERS:
            return "error"  # 裸键、只带 Shift 的不登记：会把正常打字吞掉，调用方传错了
        if (key, mods) in self._combos:
            return "conflict"  # 自己登记过的也算占用
        ident = self._take_id()
        if not self.api.register(
            None, ident, _win_modifiers(mods) | MOD_NOREPEAT, _win_key_code(key)
        ):
            code = self.api.last_error()
            if code == ERROR_HOTKEY_ALREADY_REGISTERED:
                return "conflict"
            log.debug("RegisterHotKey 失败，错误码 %s", code)
            return "error"
        if req.abandoned:
            self.api.unregister(None, ident)  # 不留一个没人认领的快捷键
            return "error"
        self._ids[ident] = _Registration(key, mods, handler)
        self._combos[(key, mods)] = ident
        return None

    def _unregister_one(self, req, *, key, mods) -> None:
        ident = self._combos.pop((key, mods), None)
        if ident is None:
            return  # 没登记过
        self._ids.pop(ident, None)
        if not self.api.unregister(None, ident):
            log.debug("UnregisterHotKey 失败，错误码 %s", self.api.last_error())

    def _take_id(self) -> int:
        ident = self._next_id
        self._next_id = ident + 1 if ident < LAST_FREE_ID else 1
        return ident

    def _fire(self, ident) -> None:
        """一条 WM_HOTKEY 来了：wParam 是登记时给的编号。只认这个编号，别的不看。"""
        registration = self._ids.get(ident)
        if registration is None:
            return  # 不是我们登记的，或者注销和真正按下之间差了一拍
        try:
            registration.handler()
        except Exception:  # noqa: BLE001 - 回调出错不能把消息循环弄挂
            log.debug("快捷键回调出错", exc_info=True)

    def _drain(self) -> None:
        """把等着办的请求一件件办掉。"""
        while True:
            with self._lock:
                if not self._pending:
                    return
                req = self._pending.popleft()
            try:
                req.result = (True, req.work(req))
            except Exception:  # noqa: BLE001 - 一件事办砸了不能把线程带走
                log.debug("接收线程办事出错", exc_info=True)
                req.result = (False, None)
            req.done.set()

    def _fail_pending(self) -> None:
        """线程要退出了：还排着的事全部按没办成回话，别让调用方干等。"""
        with self._lock:
            pending, self._pending = list(self._pending), deque()
        for req in pending:
            req.result = (False, None)
            req.done.set()

    def _release_all(self) -> None:
        for ident in list(self._ids):
            self.api.unregister(None, ident)
        self._ids.clear()
        self._combos.clear()

    def _run(self) -> None:
        api = self.api
        msg = _MSG()
        try:
            out = ctypes.pointer(msg)
            # 先 Peek 一下是为了建出这条线程的消息队列：没有队列的话别人没法给它投消息
            api.peek_message(out, None, 0, 0, PM_NOREMOVE)
            self.thread_id = api.current_thread_id()
            self._ready.set()
            while True:
                status = api.get_message(out, None, 0, 0)  # 没消息时睡着
                if status <= 0:
                    break  # 0 是收到了 WM_QUIT，-1 是出错
                if msg.message == WM_HOTKEY:
                    self._fire(msg.wParam)
                elif msg.message == _WAKE_MESSAGE:
                    self._drain()
                # 别的线程消息（系统零星发来的）不看内容，丢掉就是
        except Exception:  # noqa: BLE001
            log.debug("快捷键接收线程出错", exc_info=True)
        finally:
            self._ready.set()  # 别让还在等它起步的人干等
            try:
                self._release_all()
            except Exception:  # noqa: BLE001
                log.debug("注销快捷键失败", exc_info=True)
            self.dead.set()
            self._fail_pending()


_api = None  # _HotKeyApi 缓存；False 表示加载不了（不是 Windows）
_receiver = None  # 后台接收线程；None 表示还没起过，或者已经停了
_receiver_lock = threading.Lock()


def _hotkey_api():
    """真的 user32 / kernel32。只有 Windows 才有，所以用到的时候才导入；加载不了返回 False。"""
    global _api
    if _api is None:
        try:
            _api = _HotKeyApi()
        except (AttributeError, OSError, ValueError) as e:
            _api = False
            log.debug("user32 加载失败，全局快捷键不可用: %s", e)
    return _api


def hotkey_supported() -> bool:
    """这个系统上能不能登记全局快捷键：user32 加载得上就能。出错按不能算。"""
    try:
        return bool(_hotkey_api())
    except Exception:  # noqa: BLE001
        log.debug("user32 加载失败", exc_info=True)
        return False


def _ensure_receiver(api) -> Optional[_Receiver]:
    """拿到（必要时起一条）接收线程。起不来返回 None。"""
    global _receiver
    with _receiver_lock:
        receiver = _receiver
        if receiver is not None and receiver.api is api and not receiver.dead.is_set():
            return receiver
        if receiver is not None:
            receiver.stop()  # 换了一套 api，或者旧线程已经死了
        receiver = _Receiver(api)
        _receiver = receiver
        if not receiver.start():
            _receiver = None
            return None
        return receiver


def hotkey_register(key, mods, handler) -> Optional[str]:
    """登记一个全局快捷键（RegisterHotKey，不带窗口）。成功返回 None，失败返回原因码。

    key 是统一键码（字母数字的大写 ASCII 码、功能键 300+n、空格 32），mods 是统一修饰键
    位掩码（Ctrl=1、Alt=2、Shift=4、Cmd=8，Cmd 位在 Windows 上是 Win 键）。登记交给后台的
    接收线程去做，最多等它 _HOTKEY_TIMEOUT 秒。组合键被按下时调 handler()——是在接收线程
    上调的，不是主线程，上层要自己转回去。

    失败的原因码："unsupported" 是这个系统上做不到（不是 Windows），"conflict" 是组合键
    已经被别的程序（或者自己上次登记的）占了，其余都是 "error"，包括接收线程没应答、
    没带 Ctrl / Alt / Win 的裸键。不抛异常。

    只登记调用方明确要求的组合键，不装全局键盘钩子，回调里只读得到组合键的编号。
    进程退出前接收线程会把它登记着的全部注销。
    按住不放只触发一次（MOD_NOREPEAT）。
    按文档实现，没有在真机验证（逻辑有测试，用的是假的 user32）。
    """
    try:
        api = _hotkey_api()
        if not api:
            return "unsupported"
        if _win_key_code(key) is None:
            return "error"  # 不认识的键：调用方传错了
        if not mods & _REQUIRED_MODIFIERS:
            return "error"  # 裸键、只带 Shift 的不登记：会把正常打字吞掉，调用方传错了
        receiver = _ensure_receiver(api)
        if receiver is None:
            return "error"
        ok, reason = receiver.register(key, mods, handler)
        return reason if ok else "error"
    except Exception:  # noqa: BLE001
        log.debug("登记快捷键失败", exc_info=True)
        return "error"


def hotkey_unregister(key, mods) -> None:
    """注销一个组合键。没登记过就什么都不做，不抛异常。"""
    try:
        receiver = _receiver
        if receiver is None or receiver.dead.is_set() or _win_key_code(key) is None:
            return
        receiver.unregister(key, mods)
    except Exception:  # noqa: BLE001
        log.debug("注销快捷键失败", exc_info=True)


def _hotkey_shutdown() -> None:
    """让接收线程干净退出：注销它登记的全部快捷键，结束消息循环。进程退出前自动跑一遍。"""
    global _receiver
    with _receiver_lock:
        receiver, _receiver = _receiver, None
    if receiver is not None:
        receiver.stop()


atexit.register(_hotkey_shutdown)


# ---------------------------------------------------------------- 音乐伴侣
# 问系统的媒体中心（SMTC）：所有走系统播放指示的播放器都在这儿。PowerShell 的
# WinRT 投影要一段样板把异步等到手，输出一行 JSON；头一回起 WinRT 慢一点。
_SMTC_PS = (
    "$ErrorActionPreference = 'Stop'\n"
    "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
    "$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | "
    "Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and "
    "$_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]\n"
    "function Await($op, $t) { $m = $asTask.MakeGenericMethod($t); "
    "$task = $m.Invoke($null, @($op)); $task.Wait(); $task.Result }\n"
    "$kind = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,"
    "Windows.Media.Control,ContentType=WindowsRuntime]\n"
    "$mgr = Await ($kind::RequestAsync()) $kind\n"
    "$best = $null\n"
    "foreach ($s in $mgr.GetSessions()) { if ($null -eq $best -or $s.Name) { $best = $s } }\n"
    "if ($null -eq $best) { '{ \"playing\": false }'; exit }\n"
    "if (\"$($best.GetPlaybackInfo().PlaybackStatus)\" -ne 'Playing') "
    "{ '{ \"playing\": false }'; exit }\n"
    "$props = Await ($best.TryGetMediaPropertiesAsync()) "
    "[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties]\n"
    "@{ playing = $true; title = $props.Title } | ConvertTo-Json -Compress\n"
)

_SMTC_READ_SEC = 6.0  # 这一问的耐心（头一回起 WinRT 慢一点）


def parse_smtc(text: str) -> Tuple[bool, str]:
    """读 PowerShell 的答案：一行 JSON。看不懂的都当「没在放」。"""
    text = str(text).strip()
    if not text:
        return False, ""
    try:
        data = json.loads(text)
    except ValueError:
        return False, ""
    if not isinstance(data, dict):
        return False, ""
    if data.get("playing") is True:
        return True, str(data.get("title") or "").strip()
    return False, ""


def now_playing() -> Optional[Tuple[bool, str]]:
    """正在放的歌：(在放吗, 歌名)；问不成（没有 PowerShell、卡住、报错）返回 None。"""
    exe = shutil.which("powershell")
    if exe is None:
        return None
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [exe, "-NoProfile", "-NonInteractive", "-Command", _SMTC_PS],
            capture_output=True,
            text=True,
            timeout=_SMTC_READ_SEC,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    return parse_smtc(proc.stdout)


# ---------------------------------------------------------------- 剪贴板

_CLIP_READ_SEC = 10.0  # PowerShell 起来慢，多等一会儿
# 一问两答：有文字报文字，没文字看是不是图片。标记行在最前面，内容跟在后面
_CLIP_PS = (
    "$ErrorActionPreference = 'SilentlyContinue'\n"
    "$t = Get-Clipboard -Raw\n"
    "if ($t) { 'TEXT:'; $t }\n"
    "else {\n"
    "  $i = Get-Clipboard -Format Image\n"
    "  if ($i) { 'IMAGE:'; \"$($i.Width)x$($i.Height)\" } else { 'NONE:' }\n"
    "}\n"
)


def clipboard_snapshot() -> Optional[Tuple[str, str]]:
    """剪贴板里此刻有什么：``("text", 文字)`` / ``("image", 宽高的记号)`` /
    ``("none", "")``；问不出（没有 PowerShell、卡住、报错）返回 ``None``。
    只在纸面上核过，没在真机上试过。

    文字只在这一问的答案里过一道手（认一认有没有、压一枚指纹是剪贴板伙伴的事），
    不落盘、不外发。答案经过 PowerShell 的本机编码，个别字符可能走样——反正
    只认类型，走样的部分不妨事。图片的「记号」是宽和高，够认「换了没有」。
    """
    exe = shutil.which("powershell")
    if exe is None:
        return None
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [exe, "-NoProfile", "-NonInteractive", "-STA", "-Command", _CLIP_PS],
            capture_output=True,
            text=True,
            timeout=_CLIP_READ_SEC,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    out = proc.stdout.strip()
    if out.startswith("TEXT:"):
        body = out[len("TEXT:") :].strip("\r\n")
        return ("text", body) if body.strip() else ("none", "")
    if out.startswith("IMAGE:"):
        return ("image", out[len("IMAGE:") :].strip())
    return ("none", "")


# ---------------------------------------------------------------- 说话（系统语音）

_TTS_READ_SEC = 60.0  # PowerShell 起来慢，合成一句话也给它宽裕
# 挑中文字音：装了这几个里的哪一个就用哪一个（Win10/11 的桌面语音、新的核心语音），
# 都没有就找语言代码开头（zh*）的任何一个，还没有就系统默认
_TTS_PS = (
    "$ErrorActionPreference = 'Stop'\n"
    "Add-Type -AssemblyName System.Speech\n"
    "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
    "$zh = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh*' } "
    "| Select-Object -First 1\n"
    "if ($zh) { $s.SelectVoice($zh.VoiceInfo.Name) }\n"
    "$s.Volume = $args[0]\n"
    "$s.Rate = $args[1]\n"
    "if ($args[2]) { $s.SpeakSsml($args[2]) } else { $s.Speak($args[3]) }\n"
)


def tts_speak(
    text: str,
    *,
    lang: str = "zh",
    rate: float = 1.0,
    pitch: float = 1.0,
    volume: float = 1.0,
    work_dir=None,
) -> bool:
    """用系统自带的语音把一句话读出来，读完才返回（调用方放在自己的线程里）。
    读不成（没有 PowerShell、卡住、报错）返回 False。只在纸面上核过，没在真机上试过。

    走的是系统自带的 System.Speech：音量、语速直接设，音高用一小段 SSML
    （``prosody pitch``，老接口只有 SSML 带得上音高）。声音只在本地合成，
    一句话都不往外发。``work_dir`` 在 Windows 上用不上（不落盘，直接读）。
    """
    exe = shutil.which("powershell")
    if exe is None:
        return False
    body = str(text).strip()[:200]
    if not body:
        return False
    rate_n = max(-10, min(10, int(round((max(0.2, float(rate)) - 1.0) * 10))))
    volume_n = int(round(min(1.0, max(0.0, float(volume))) * 100))
    shift = round((min(2.0, max(0.5, float(pitch))) - 1.0) * 100)
    ssml = ""
    if shift:
        xml_body = body.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        ssml = (
            '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" '
            f'xml:lang="zh-CN"><prosody pitch="{shift:+d}%">{xml_body}</prosody></speak>'
        )
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [
                exe,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _TTS_PS,
                str(volume_n),
                str(rate_n),
                ssml,
                body,
            ],
            capture_output=True,
            timeout=_TTS_READ_SEC,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0


# ---------------------------------------------------------------- 全屏应用

# SHQueryUserNotificationState 里「别打扰用户」的那几个状态：全屏应用在跑、
# 独占的 D3D 全屏（游戏）、放映模式
_QUNS_BUSY = 1
_QUNS_D3D_FULL_SCREEN = 3
_QUNS_PRESENTATION = 4


def _shell32():
    """真的 shell API。只有 Windows 才有，所以用到的时候才导入。"""
    return ctypes.windll.shell32


def fullscreen_app() -> Optional[bool]:
    """全屏应用或者放映模式在不在前台。问不出（没有 shell32、调用失败）返回 None。

    系统自己的「专心助手」用的就是这一个接口：全屏的游戏和放映中的幻灯片
    都算。窗口是不是真的全屏它说了算，不用自己去量。
    """
    try:
        shell = _shell32()
        state = ctypes.c_int(0)
        if shell.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
            return None
    except (OSError, AttributeError):
        return None
    return state.value in (_QUNS_BUSY, _QUNS_D3D_FULL_SCREEN, _QUNS_PRESENTATION)
