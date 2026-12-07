"""macOS 后端：CoreGraphics 查键鼠空闲、锁屏和息屏、objc 调 NSWindow、afplay 放叫声。

这部分只在这台 Mac 上验证过。改动 window 相关代码后，务必在真机上确认：
切到别的桌面 Space、进全屏应用，桌宠仍然可见；窗口周围没有系统阴影框。
"""

import ctypes
import logging
import os
import plistlib
import subprocess
from pathlib import Path
from typing import Optional

from deskling import BUNDLE_ID
from deskling.core import paths

log = logging.getLogger(__name__)

AFPLAY = "/usr/bin/afplay"

# NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary
_COLLECTION_BEHAVIOR = 1 | (1 << 8)

_cg_lib = None  # CoreGraphics 句柄缓存；False 表示加载失败
_cf_lib = None  # CoreFoundation 句柄缓存；False 表示加载失败


def idle_seconds() -> float:
    """全局键鼠空闲秒数（CoreGraphics 一次 C 调用，无需任何权限）。

    加载失败返回 0.0，语义是「主人在场」：靠它触发的惊醒 / 自动睡功能静默失效。
    """
    global _cg_lib
    if _cg_lib is None:
        try:
            lib = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
            )
            lib.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
            lib.CGEventSourceSecondsSinceLastEventType.argtypes = [
                ctypes.c_uint32,
                ctypes.c_uint32,
            ]
            _cg_lib = lib
        except OSError:
            _cg_lib = False
            log.warning("CoreGraphics 加载失败，键鼠空闲检测不可用")
    if not _cg_lib:
        return 0.0
    # kCGEventSourceStateCombinedSessionState=0, kCGAnyInputEventType=~0(uint32)
    return _cg_lib.CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF)


def preferred_language() -> str:
    """系统界面语言（系统设置里的首选语言），如 "zh-Hans-CN"；读不到返回空串。

    Finder 启动的应用没有 LANG 环境变量，Python 的 locale 模块只能猜出 en_US，
    「跟随系统」必须问系统自己。macOS 的答案是 CFPreferences 里的 AppleLanguages，
    纯 C 调用、不需要任何权限。只在 macOS 上验证过。
    """
    global _cf_lib
    if _cf_lib is None:
        try:
            _cf_lib = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
            )
        except OSError:
            _cf_lib = False
            log.warning("CoreFoundation 加载失败，跟随系统语言不可用")
    if not _cf_lib:
        return ""
    try:
        lib = _cf_lib
        # kCFStringEncodingUTF8
        utf8 = ctypes.c_uint32(0x08000100)
        lib.CFStringCreateWithCString.restype = ctypes.c_void_p
        lib.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        lib.CFPreferencesCopyAppValue.restype = ctypes.c_void_p
        lib.CFPreferencesCopyAppValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        lib.CFGetTypeID.restype = ctypes.c_ulong
        lib.CFGetTypeID.argtypes = [ctypes.c_void_p]  # 不设 argtypes 指针会被截成 32 位，段错误
        lib.CFStringGetTypeID.restype = ctypes.c_ulong
        lib.CFArrayGetTypeID.restype = ctypes.c_ulong
        lib.CFStringGetLength.restype = ctypes.c_long
        lib.CFStringGetLength.argtypes = [ctypes.c_void_p]
        lib.CFStringGetCString.restype = ctypes.c_bool
        lib.CFStringGetCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_long,
            ctypes.c_uint32,
        ]
        lib.CFArrayGetCount.restype = ctypes.c_long
        lib.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        lib.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        lib.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        lib.CFRelease.restype = None
        lib.CFRelease.argtypes = [ctypes.c_void_p]

        def read_cfstring(ref) -> str:
            size = lib.CFStringGetLength(ref) + 1
            buf = ctypes.create_string_buffer(size)
            if not lib.CFStringGetCString(ref, buf, size, utf8):
                return ""
            return buf.value.decode("utf-8", "replace")

        # 全局常量 kCFPreferencesCurrentApplication 是一个 CFStringRef，
        # in_dll 拿到的是它的地址，值要再解一层引用
        scope = ctypes.c_void_p.in_dll(lib, "kCFPreferencesCurrentApplication").value
        key = lib.CFStringCreateWithCString(None, b"AppleLanguages", utf8)
        try:
            value = lib.CFPreferencesCopyAppValue(key, scope)
        finally:
            lib.CFRelease(key)
        if not value:
            return ""
        try:
            if lib.CFGetTypeID(value) == lib.CFStringGetTypeID():
                return read_cfstring(value)
            if lib.CFGetTypeID(value) == lib.CFArrayGetTypeID():
                if lib.CFArrayGetCount(value) < 1:
                    return ""
                first = lib.CFArrayGetValueAtIndex(value, 0)
                return read_cfstring(first) if first else ""
            return ""
        finally:
            lib.CFRelease(value)
    except Exception:  # noqa: BLE001 - 语言探测在任何环境下都不能把应用弄挂
        log.debug("AppleLanguages 读取失败", exc_info=True)
        return ""


_objc = None  # libobjc 句柄缓存；False 表示加载失败


def reduce_motion_enabled() -> bool:
    """系统是否开了「减弱动态效果」（系统设置 → 辅助功能 → 显示）。

    通过 objc 问 NSWorkspace，和 idle_seconds 一样是纯 C 调用、不需要任何权限。
    类不存在或调用失败都按「没开」处理。只在 macOS 上验证过。
    """
    global _objc
    if _objc is None:
        try:
            _objc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.dylib")
            _objc.objc_getClass.restype = ctypes.c_void_p
            _objc.sel_registerName.restype = ctypes.c_void_p
        except OSError:
            _objc = False
            log.warning("libobjc 加载失败，减弱动态检测不可用")
    if not _objc:
        return False
    try:
        # AppKit 里注册了 NSWorkspace；Qt 的进程里它通常已经装好，补一次装载也无妨
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        workspace_class = _objc.objc_getClass(b"NSWorkspace")
        if not workspace_class:
            return False
        _objc.objc_msgSend.restype = ctypes.c_void_p
        _objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        workspace = _objc.objc_msgSend(workspace_class, _objc.sel_registerName(b"sharedWorkspace"))
        if not workspace:
            return False
        _objc.objc_msgSend.restype = ctypes.c_bool
        return bool(
            _objc.objc_msgSend(
                workspace, _objc.sel_registerName(b"accessibilityDisplayShouldReduceMotion")
            )
        )
    except Exception:  # noqa: BLE001 - 检测失败按没开处理
        log.debug("减弱动态检测失败", exc_info=True)
        return False


def pet_window_flags(Qt):
    return Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Window


def tune_window(widget) -> bool:
    """NSWindow 调整（窗口 show() 之后调用）:
    1. CanJoinAllSpaces | FullScreenAuxiliary: 所有桌面 Space 常驻可见
    2. setHasShadow:NO: 关掉系统给半透明无边框窗口算出的矩形阴影框

    只在真正的 cocoa 窗口上做。测试用的 offscreen 插件给出的窗口句柄不是
    真实的 NSView，拿它去发 objc 消息会直接段错误。
    """
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa":
        return False
    try:
        libobjc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.dylib")
        # objc_msgSend 的参数槽数量必须与实际调用一致，否则 SEL 不会按
        # 调用约定落入 x1 寄存器，arm64 上会间歇性段错误（EXC_BAD_ACCESS）
        msg2 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
            ("objc_msgSend", libobjc)
        )
        msg3 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(
            ("objc_msgSend", libobjc)
        )
        sel = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(("sel_registerName", libobjc))
        view = ctypes.c_void_p(int(widget.winId()))
        win = msg2(view, sel(b"window"))
        if not win:
            log.warning("window setup: 拿不到 NSWindow")
            return False
        msg3(win, sel(b"setCollectionBehavior:"), _COLLECTION_BEHAVIOR)
        msg3(win, sel(b"setHasShadow:"), 0)
        return True
    except Exception:  # noqa: BLE001
        log.exception("NSWindow 调校失败")
        return False


def ui_font_family() -> str:
    return "PingFang SC"


def open_file(path: Path) -> bool:
    """`open` 用默认程序打开。"""
    try:
        subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, ValueError) as e:
        log.debug("open 启动失败: %s", e)
        return False


def _volume_args(volume: float) -> list:
    """afplay 的音量参数。音量是 1.0 时不加任何参数，命令行和没有音量这个功能时
    一模一样。"""
    volume = min(1.0, max(0.0, float(volume)))
    return [] if volume == 1.0 else ["-v", f"{volume:.2f}"]


def play_file(path: Path, volume: float = 1.0) -> bool:
    """afplay 异步播放。volume 是 0 到 1 的音量（afplay -v）。"""
    try:
        subprocess.Popen(
            [AFPLAY] + _volume_args(volume) + [str(path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (OSError, ValueError) as e:
        log.debug("afplay 启动失败: %s", e)
        return False


_loop_proc = None  # 循环播放中的 afplay 进程（呼噜声）；None 表示没有


def play_file_looping(path: Path, volume: float = 1.0) -> bool:
    """循环播放。afplay 自己不会循环，所以放的是一段很长的录音（近一分钟），
    放完由 SoundPlayer 负责再起一次。再调一次会先停掉上一段。

    volume 是 0 到 1 的音量。这一段放着的途中改不了，要变只能由 SoundPlayer 停掉重起。"""
    global _loop_proc
    stop_audio()
    args = [AFPLAY] + _volume_args(volume) + [str(path)]
    try:
        _loop_proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, ValueError) as e:
        _loop_proc = None
        log.debug("afplay 启动失败: %s", e)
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
        log.debug("停止 afplay 失败", exc_info=True)


def audio_loops_natively() -> bool:
    return False  # afplay 不会循环，靠一段长录音


# ---------------------------------------------------------------- 锁屏 / 息屏
LOCK_KEY = b"CGSSessionScreenIsLocked"  # 锁屏时才会出现在会话字典里的那一项
UTF8 = 0x08000100  # kCFStringEncodingUTF8


class _ScreenApi:
    """查锁屏、息屏要用的几个 C 函数，装好原型放在一起；测试时整个换成假的。

    指针一律声明成 c_void_p：不设 restype / argtypes 的话 64 位指针会被截成 32 位。
    """

    def __init__(self) -> None:
        cg = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        cf = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        self.session_dict = cg.CGSessionCopyCurrentDictionary
        self.session_dict.restype = ctypes.c_void_p
        self.session_dict.argtypes = []
        self.main_display = cg.CGMainDisplayID
        self.main_display.restype = ctypes.c_uint32
        self.main_display.argtypes = []
        self.display_asleep = cg.CGDisplayIsAsleep
        self.display_asleep.restype = ctypes.c_bool
        self.display_asleep.argtypes = [ctypes.c_uint32]
        self.string_create = cf.CFStringCreateWithCString
        self.string_create.restype = ctypes.c_void_p
        self.string_create.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        self.dict_contains = cf.CFDictionaryContainsKey
        self.dict_contains.restype = ctypes.c_bool
        self.dict_contains.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.release = cf.CFRelease
        self.release.restype = None
        self.release.argtypes = [ctypes.c_void_p]


_screen = None  # _ScreenApi 缓存；False 表示加载失败


def _screen_api():
    global _screen
    if _screen is None:
        try:
            _screen = _ScreenApi()
        except (OSError, AttributeError) as e:
            _screen = False
            log.warning("CoreGraphics / CoreFoundation 加载失败，锁屏和息屏检测不可用: %s", e)
    return _screen


def screen_locked(api=None) -> bool:
    """屏幕是不是锁着。纯查询，不需要任何权限，可以隔几秒问一次。

    问 CoreGraphics 的 CGSessionCopyCurrentDictionary：锁屏时这个字典里才会多出
    CGSSessionScreenIsLocked 这一项，这里只看这一项在不在。字典里的其他内容
    （用户名之类）一律不读、不记。没有图形会话（比如从 ssh 起的）、加载失败、
    出错都返回 False，含义是「当作没锁」。

    只在 macOS 上试过，而且只试到「锁屏」这一头：锁着的时候返回 True。
    「亮屏未锁时返回 False」这一头只有测试里的对照（不带这一项的字典），还没有
    在真机上复核。api 可以替换（测试时用假的）。
    """
    api = _screen_api() if api is None else api
    if not api:
        return False
    try:
        session = api.session_dict()
        if not session:
            return False  # 没有图形会话
        key = api.string_create(None, LOCK_KEY, UTF8)
        if not key:
            api.release(session)
            return False
        try:
            return bool(api.dict_contains(session, key))
        finally:
            api.release(key)
            api.release(session)
    except Exception:  # noqa: BLE001 - 检测失败按没锁处理
        log.debug("锁屏检测失败", exc_info=True)
        return False


def screen_off(api=None) -> bool:
    """主显示器是不是睡着了（CGDisplayIsAsleep）。纯查询，不需要任何权限。

    拿不到一律 False，含义是「当作亮着」。
    只在 macOS 上试过，而且只试到「息屏」这一头：显示器睡着时返回 True。
    「亮着时返回 False」这一头只有测试里的对照，还没有在真机上复核。
    api 可以替换（测试时用假的）。
    """
    api = _screen_api() if api is None else api
    if not api:
        return False
    try:
        return bool(api.display_asleep(api.main_display()))
    except Exception:  # noqa: BLE001 - 检测失败按亮着处理
        log.debug("息屏检测失败", exc_info=True)
        return False


# ---------------------------------------------------------------- 开机自启
def autostart_path(home: Optional[Path] = None) -> Path:
    """开机自启用的 LaunchAgent 文件：~/Library/LaunchAgents/<Bundle ID>.autostart.plist"""
    base = Path(home) if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.autostart.plist"


def autostart_supported() -> bool:
    return True


def autostart_enabled() -> bool:
    return autostart_path().is_file()


def set_autostart(enabled: bool, home: Optional[Path] = None) -> Optional[str]:
    """打开或关掉开机自启。成功返回 None，失败返回一句给用户看的话。

    系统第一次见到这个 LaunchAgent 时可能会提示新增了登录项 / 要求允许在后台运行，
    用户去「系统设置 → 通用 → 登录项」里点一下允许就行。
    """
    path = autostart_path(home)
    label = f"{BUNDLE_ID}.autostart"
    if not enabled:
        try:
            path.unlink()
        except FileNotFoundError:
            return None
        except OSError as e:
            return f"没能关掉开机自启：{e}"
        return None
    command, env = paths.launch_command()
    agent = {
        "Label": label,
        "ProgramArguments": command,
        "RunAtLoad": True,
        "ProcessType": "Interactive",
    }
    if env:
        agent["EnvironmentVariables"] = env
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(plistlib.dumps(agent, sort_keys=True))
        os.replace(str(tmp), str(path))
    except OSError as e:
        return f"没能打开开机自启：{e}"
    return None
