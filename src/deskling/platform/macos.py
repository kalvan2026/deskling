"""macOS 后端：CoreGraphics 查键鼠空闲、锁屏和息屏、objc 调 NSWindow、afplay 放叫声、
Carbon 登记全局快捷键。

这部分只在这台 Mac 上验证过。改动 window 相关代码后，务必在真机上确认：
切到别的桌面 Space、进全屏应用，桌宠仍然可见；窗口周围没有系统阴影框。
"""

import atexit
import contextlib
import ctypes
import logging
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, NamedTuple, Optional, Tuple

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
    正常是微秒级的纯查询；要是拖到了秒级，多半是这台机器的系统服务没响应
    （比如无头 CI 上 NSWorkspace 连不上窗口服务器），大声记一笔才好找。
    """
    started = time.monotonic()
    try:
        return _reduce_motion_probe()
    finally:
        took = time.monotonic() - started
        if took > 2.0:
            log.warning("减弱动态检测耗时 %.1f 秒，系统服务可能没响应", took)
            print(f"[slow-probe] reduce_motion_enabled {took:.1f}s", flush=True)


def _reduce_motion_probe() -> bool:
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


# 小窝窗口的层级：桌面图标（kCGDesktopIconWindowLevel = INT32_MIN + 40）上面一格，
# 也就是所有普通窗口（level 0）的底下。
_DESKTOP_ICON_LEVEL = -(1 << 31) + 40
_HOME_LEVEL = _DESKTOP_ICON_LEVEL + 1
# NSWindowCollectionBehavior：CanJoinAllSpaces | Stationary | IgnoresCycle 是桌面图标那一套
# （每个桌面空间都在原处，不跟着挪，不进 Cmd+` 的窗口切换）；FullScreenAuxiliary 和桌宠一样，
# 原生全屏的桌面空间里它也在，照样垫在全屏内容的底下。
_HOME_COLLECTION_BEHAVIOR = 1 | (1 << 4) | (1 << 6) | (1 << 8)


def home_window_flags(Qt):
    """小窝的窗口：不用 Tool（应用失活时那种窗口会跟着藏起来，小窝得一直在），
    也不置顶——它要垫在别的窗口底下。不接焦点：点它的食盆，你手头的窗口不该失焦。"""
    return Qt.FramelessWindowHint | Qt.Window | Qt.WindowDoesNotAcceptFocus


def sink_window(widget) -> bool:
    """把窗口垫到别的窗口底下（小窝用）：层级设到桌面图标上面一格，关掉系统阴影。
    调完把层级读回来核对，对上了才算成功。

    调用方在窗口露面之前先调一次（句柄已经建出来了），露面之后再压一次。
    和 tune_window 一样只在真正的 cocoa 窗口上做（离屏插件的句柄不是真的 NSView）。"""
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa":
        return False
    try:
        libobjc = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.dylib")
        # 参数槽要和实际调用一一对应（同 tune_window）；setLevel: 的参数是有符号的整数
        msg2 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
            ("objc_msgSend", libobjc)
        )
        msg_level = ctypes.CFUNCTYPE(
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long
        )(("objc_msgSend", libobjc))
        get_level = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(
            ("objc_msgSend", libobjc)
        )
        sel = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_char_p)(("sel_registerName", libobjc))
        view = ctypes.c_void_p(int(widget.winId()))
        win = msg2(view, sel(b"window"))
        if not win:
            log.warning("home window: 拿不到 NSWindow")
            return False
        msg_level(win, sel(b"setLevel:"), _HOME_LEVEL)
        msg_level(win, sel(b"setCollectionBehavior:"), _HOME_COLLECTION_BEHAVIOR)
        msg_level(win, sel(b"setHasShadow:"), 0)
        msg2(win, sel(b"orderBack:"), None)  # 按新的层级重新排一次
        level = get_level(win, sel(b"level"))
        if level != _HOME_LEVEL:
            log.warning("home window: 层级没设上（现在是 %s）", level)
            return False
        return True
    except Exception:  # noqa: BLE001
        log.exception("小窝窗口贴底失败")
        return False


_UI_FONT_FAMILY: Optional[str] = None  # 进程内只查一次系统字体表


def ui_font_family() -> str:
    """界面用的中文字体名。

    写死一个族名的前提是系统里真有它：显式要一个不存在的族名，Qt 每次量宽、
    画字都要替每个字去找替身，字体齐全的机器上无感，字体被精简的环境
    （无头 CI）上会慢得离谱。所以进程里查一次系统字体表，没有 PingFang SC
    就退回 Qt 默认字体（空串），画中文时由 Qt 自己挑能用的。字体表拿不到
    （还没有 GUI 应用）时维持原样，不猜。
    """
    global _UI_FONT_FAMILY
    if _UI_FONT_FAMILY is None:
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtGui import QFontDatabase

        if QCoreApplication.instance() is None:
            return "PingFang SC"  # 还没有应用实例，问不了字体表，先按原样给
        try:
            fams = QFontDatabase.families()
        except Exception:  # noqa: BLE001 - 问不出就别乱换，按原样给
            fams = []
        if fams and "PingFang SC" not in fams:
            log.warning("系统里没有 PingFang SC（字体族共 %d 个），界面字体退回 Qt 默认", len(fams))
            _UI_FONT_FAMILY = ""
        else:
            _UI_FONT_FAMILY = "PingFang SC"
    return _UI_FONT_FAMILY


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


# ---------------------------------------------------------------- 全局快捷键
# 隐私：只登记用户自己在设置里写的那几个组合键，不装全局键盘钩子。系统只通知
# 「登记过的组合键里的哪一个被按下了」，回调里只读得到一个编号；别的按键到不了这里，
# 也不记录、不打印任何按键。

CARBON = "/System/Library/Frameworks/Carbon.framework/Carbon"
HITOOLBOX = "/System/Library/Frameworks/Carbon.framework/Frameworks/HIToolbox.framework/HIToolbox"
EVENT_HOT_KEY_EXISTS = -9878  # eventHotKeyExistsErr：本进程已经登记过这个组合键
K_EVENT_HOT_KEY_PRESSED = 5  # kEventHotKeyPressed
K_EVENT_CLASS_KEYBOARD = 0x6B657962  # 'keybd'
K_EVENT_PARAM_DIRECT_OBJECT = 0x2D2D2D2D  # '----'
TYPE_EVENT_HOT_KEY_ID = 0x686B6964  # 'hkid'
HOT_KEY_SIGNATURE = 0x646B6C31  # 'dkl1'：EventHotKeyID.signature，自己定的记号，系统不校验

# 统一修饰键位（Ctrl=1、Alt=2、Shift=4、Cmd=8）→ Carbon 的修饰键标志（Events.h）
_CARBON_MODIFIERS = (
    (8, 0x100),  # cmdKey
    (4, 0x200),  # shiftKey
    (2, 0x800),  # optionKey：macOS 上 Alt 就是 Option
    (1, 0x1000),  # controlKey
)
_REQUIRED_MODIFIERS = 1 | 2 | 8  # 统一修饰键位里的 Ctrl、Alt、Cmd：一个都不带的裸键不登记

# 统一键码（大写 ASCII）→ macOS 虚拟键码（Events.h 的 kVK_ANSI_*）。虚拟键码编的是按键的
# 物理位置，和键帽上的字母不是一一递增的（B 在 0x0B，不是 0x0A），所以整张表照头文件抄。
_ANSI_KEY_CODES = {
    "A": 0x00,
    "S": 0x01,
    "D": 0x02,
    "F": 0x03,
    "H": 0x04,
    "G": 0x05,
    "Z": 0x06,
    "X": 0x07,
    "C": 0x08,
    "V": 0x09,
    "B": 0x0B,
    "Q": 0x0C,
    "W": 0x0D,
    "E": 0x0E,
    "R": 0x0F,
    "Y": 0x10,
    "T": 0x11,
    "1": 0x12,
    "2": 0x13,
    "3": 0x14,
    "4": 0x15,
    "6": 0x16,
    "5": 0x17,
    "9": 0x19,
    "7": 0x1A,
    "8": 0x1C,
    "0": 0x1D,
    "O": 0x1F,
    "U": 0x20,
    "I": 0x22,
    "P": 0x23,
    "L": 0x25,
    "J": 0x26,
    "K": 0x28,
    "N": 0x2D,
    "M": 0x2E,
}
_FUNCTION_KEY_CODES = (  # F1 到 F12 的虚拟键码（kVK_F1 … kVK_F12），同样不是递增的
    0x7A,
    0x78,
    0x63,
    0x76,
    0x60,
    0x61,
    0x62,
    0x64,
    0x65,
    0x6D,
    0x67,
    0x6F,
)
SPACE_KEY_CODE = 0x31  # kVK_Space


def _mac_key_code(key: int) -> Optional[int]:
    """统一键码 → macOS 虚拟键码。不认识的键返回 None。"""
    if ord("A") <= key <= ord("Z") or ord("0") <= key <= ord("9"):
        return _ANSI_KEY_CODES.get(chr(key))  # 表里漏了也按不认识算，不能让它抛出来
    if 301 <= key <= 312:
        return _FUNCTION_KEY_CODES[key - 301]
    if key == 32:
        return SPACE_KEY_CODE
    return None


def _mac_modifiers(mods: int) -> int:
    """统一修饰键位掩码 → Carbon 的修饰键标志。不认识的位丢掉。"""
    return sum(flag for bit, flag in _CARBON_MODIFIERS if mods & bit)


class _EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_EventHandler = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class _HotKeyApi:
    """Carbon 里登记快捷键要用的几个 C 函数，装好原型放在一起；测试时整个换成假的。

    指针一律声明成 c_void_p：不设 restype / argtypes 的话 64 位指针会被截成 32 位。
    """

    def __init__(self) -> None:
        lib = ctypes.cdll.LoadLibrary(CARBON)
        if not hasattr(lib, "RegisterEventHotKey"):
            # 个别系统上 Carbon 这把伞不转出 HIToolbox 的符号，那就直接找 HIToolbox
            lib = ctypes.cdll.LoadLibrary(HITOOLBOX)
        lib.RegisterEventHotKey.restype = ctypes.c_int32  # OSStatus
        lib.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32,  # inHotKeyCode：虚拟键码
            ctypes.c_uint32,  # inHotKeyModifiers
            _EventHotKeyID,
            ctypes.c_void_p,  # inTarget
            ctypes.c_uint32,  # inOptions
            ctypes.POINTER(ctypes.c_void_p),  # outRef：EventHotKeyRef *
        ]
        lib.UnregisterEventHotKey.restype = ctypes.c_int32
        lib.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        lib.GetApplicationEventTarget.restype = ctypes.c_void_p
        lib.GetApplicationEventTarget.argtypes = []
        lib.InstallEventHandler.restype = ctypes.c_int32
        lib.InstallEventHandler.argtypes = [
            ctypes.c_void_p,  # inTarget
            _EventHandler,  # inHandler
            ctypes.c_uint32,  # inNumTypes
            ctypes.POINTER(_EventTypeSpec),
            ctypes.c_void_p,  # inUserData
            ctypes.POINTER(ctypes.c_void_p),  # outRef
        ]
        lib.GetEventParameter.restype = ctypes.c_int32
        lib.GetEventParameter.argtypes = [
            ctypes.c_void_p,  # inEvent
            ctypes.c_uint32,  # inName
            ctypes.c_uint32,  # inDesiredType
            ctypes.c_void_p,  # outActualType
            ctypes.c_uint32,  # inBufferSize
            ctypes.POINTER(ctypes.c_uint32),  # outActualSize
            ctypes.c_void_p,  # outData
        ]
        self.register = lib.RegisterEventHotKey
        self.unregister = lib.UnregisterEventHotKey
        self.app_target = lib.GetApplicationEventTarget
        self.install_handler = lib.InstallEventHandler
        self.event_hot_key_id = lib.GetEventParameter


class _Registration(NamedTuple):
    key: int
    mods: int
    ref: object  # EventHotKeyRef（c_void_p），注销时要用
    handler: Callable[[], None]
    api: object  # 登记时用的那一套函数：注销得用同一套


_carbon = None  # _HotKeyApi 缓存；False 表示加载失败
_handler_ref = None  # 装在应用上的事件处理器：None 还没装，False 装不上，否则是它的引用
_handler = None  # 回调对象本身，必须一直拿着：被回收之后系统会调到一块已经放掉的内存
_hotkeys = {}  # 编号 → _Registration
_hotkey_ids = {}  # (key, mods) → 编号
_next_hotkey_id = 1


def _hotkey_api():
    global _carbon
    if _carbon is None:
        try:
            _carbon = _HotKeyApi()
        except (OSError, AttributeError) as e:
            _carbon = False
            log.warning("Carbon 加载失败，全局快捷键不可用: %s", e)
    return _carbon


def hotkey_supported() -> bool:
    """这个系统上能不能登记全局快捷键：Carbon 加载得上就能。出错按不能算。"""
    try:
        return bool(_hotkey_api())
    except Exception:  # noqa: BLE001
        log.debug("Carbon 加载失败", exc_info=True)
        return False


def _fire(api, event) -> None:
    """一条 kEventHotKeyPressed 来了：从事件里取出编号，调它登记的回调。

    只读编号这一个参数。不认识的编号（注销和真正按下之间可能差了一拍）什么都不做。"""
    hot_key_id = _EventHotKeyID()
    status = api.event_hot_key_id(
        event,
        K_EVENT_PARAM_DIRECT_OBJECT,
        TYPE_EVENT_HOT_KEY_ID,
        None,
        ctypes.sizeof(_EventHotKeyID),
        None,
        ctypes.pointer(hot_key_id),
    )
    if status != 0:
        return
    registration = _hotkeys.get(hot_key_id.id)
    if registration is None:
        return
    try:
        registration.handler()
    except Exception:  # noqa: BLE001 - 回调出错不能把系统的事件派发弄挂
        log.debug("快捷键回调出错", exc_info=True)


def _install_handler(api) -> bool:
    """在应用的事件目标上装一个只认 kEventHotKeyPressed 的处理器，装一次就够。"""
    global _handler_ref, _handler
    if _handler_ref is False:
        return False
    if _handler_ref:
        return True

    def dispatch(_call_ref, event, _user_data):
        try:
            _fire(api, event)
        except Exception:  # noqa: BLE001
            log.debug("处理快捷键事件出错", exc_info=True)
        return 0  # noErr

    callback = _EventHandler(dispatch)
    spec = _EventTypeSpec(K_EVENT_CLASS_KEYBOARD, K_EVENT_HOT_KEY_PRESSED)
    ref = ctypes.c_void_p()
    status = api.install_handler(
        api.app_target(), callback, 1, ctypes.pointer(spec), None, ctypes.pointer(ref)
    )
    if status != 0 or not ref.value:
        _handler_ref = False
        log.warning("装不上快捷键事件处理器（%s），全局快捷键不可用", status)
        return False
    _handler = callback
    _handler_ref = ref
    return True


def hotkey_register(key, mods, handler, api=None) -> Optional[str]:
    """登记一个全局快捷键（Carbon 的 RegisterEventHotKey）。成功返回 None，失败返回原因码。

    key 是统一键码（字母数字的大写 ASCII 码、功能键 300+n、空格 32），mods 是统一修饰键
    位掩码（Ctrl=1、Alt=Option=2、Shift=4、Cmd=8），这里翻译成 macOS 的虚拟键码和修饰键
    标志。组合键被按下时调 handler()。按 Carbon 的设计，事件在主线程的 run loop 里派发，
    所以 handler 应当是在主线程被调（这一点没有在真机上验证）；上层照样按「可能在任意线程」处理。

    失败的原因码："unsupported" 是 Carbon 加载不上，"conflict" 是本进程已经登记过这个组合键
    （第一次登记成功的那份原样留着，注销的时候注销的才是它；绕过这张表直接问 Carbon，同进程
    重复登记报的也是 eventHotKeyExistsErr），其余都是 "error"，包括不认识的键和没带
    Ctrl / Alt / Cmd 的裸键。不抛异常。

    「被别的程序占了」在 macOS 上查不出来：本机（macOS 26）实测，别的进程正登记着同一个组合键
    时这里照样登记成功，两个进程都登记得上，之后按键归谁由系统决定；系统自己的组合键
    （Cmd+Space、Cmd+Q 这些）也一样登记得上。所以上层在 macOS 上几乎收不到 conflict，
    想提醒用户别撞车只能靠上层自己。

    只登记调用方明确要求的组合键，不装全局键盘钩子，回调里只读得到组合键的编号。
    进程退出前会把还登记着的全部注销。

    验证程度：只在 macOS 26（arm64）上试过——登记、本进程重复登记报 conflict、注销后能再登记、
    退出时全部注销，以及自己造一条 kEventHotKeyPressed 事件送给应用的事件目标时回调被调。
    真的按下按键没有试（没有辅助功能权限，也没有合成按键）。api 可以替换（测试时用假的）。
    """
    global _next_hotkey_id
    api = _hotkey_api() if api is None else api
    if not api:
        return "unsupported"
    try:
        code = _mac_key_code(key)
        if code is None:
            return "error"  # 不认识的键：调用方传错了
        if not mods & _REQUIRED_MODIFIERS:
            return "error"  # 裸键、只带 Shift 的不登记：会把正常打字吞掉，调用方传错了
        if not _install_handler(api):
            return "error"
        if (key, mods) in _hotkey_ids:
            return "conflict"
        ident, _next_hotkey_id = _next_hotkey_id, _next_hotkey_id + 1
        ref = ctypes.c_void_p()
        status = api.register(
            code,
            _mac_modifiers(mods),
            _EventHotKeyID(HOT_KEY_SIGNATURE, ident),
            api.app_target(),
            0,
            ctypes.pointer(ref),
        )
        if status != 0 or not ref.value:
            if status == EVENT_HOT_KEY_EXISTS:
                return "conflict"
            log.debug("RegisterEventHotKey 失败: %s", status)
            return "error"
        _hotkeys[ident] = _Registration(key, mods, ref, handler, api)
        _hotkey_ids[(key, mods)] = ident
        return None
    except Exception:  # noqa: BLE001
        log.debug("登记快捷键失败", exc_info=True)
        return "error"


def hotkey_unregister(key, mods, api=None) -> None:
    """注销一个组合键。没登记过就什么都不做，不抛异常。

    默认用登记时的那一套函数去注销；api 可以替换（测试时用假的）。"""
    ident = _hotkey_ids.pop((key, mods), None)
    if ident is None:
        return
    registration = _hotkeys.pop(ident)
    if api is None:
        api = registration.api
    try:
        status = api.unregister(registration.ref)
        if status != 0:
            log.debug("UnregisterEventHotKey 失败: %s", status)
    except Exception:  # noqa: BLE001
        log.debug("注销快捷键失败", exc_info=True)


def _release_all_hotkeys() -> None:
    """注销本进程还登记着的全部快捷键。进程退出前自动跑一遍，测试里也用它收拾现场。"""
    for combo in list(_hotkey_ids):
        hotkey_unregister(*combo)


atexit.register(_release_all_hotkeys)


# ---------------------------------------------------------------- 音乐伴侣
# 一个应用一段脚本：先问「跑没跑」（裸 tell 会把没在跑的应用拉起来），开着的那一个
# 才编译这段去问。try 兜住拒绝授权之类；问不出歌名只有播放也照样算在放。
_OSA_ONE_APP = (
    'set out to ""\n'
    "try\n"
    '    tell application "{app}"\n'
    "        if player state is playing then\n"
    '            set out to out & "playing" & tab & (name of current track) & linefeed\n'
    "        end if\n"
    "    end tell\n"
    "end try\n"
    "out\n"
)

_OSAPPS = ("Music", "Spotify")
_OSA_RUNNING_SEC = 5.0  # 「跑没跑」这一问的耐心
_OSA_READ_SEC = 6.0  # 问歌名这一问的耐心（头一回放歌的机器慢一点）


def _osa(exe: str, script: str, timeout: float) -> Optional[str]:
    """跑一小段 AppleScript；卡住、起不来、退出码不是 0 都返回 None，不抛异常。"""
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [exe, "-e", script], capture_output=True, text=True, timeout=timeout
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def parse_applescript(text: str) -> Tuple[bool, str]:
    """读 AppleScript 的答案：一行一个「playing\\t歌名」，谁先在放算谁的。"""
    for line in str(text).splitlines():
        parts = line.split("\t")
        if parts and parts[0].strip() == "playing":
            title = parts[1].strip() if len(parts) > 1 else ""
            return True, title
    return False, ""


def now_playing() -> Optional[Tuple[bool, str]]:
    """正在放的歌：(在放吗, 歌名)；问不成（没有 osascript、卡住、报错）返回 None。

    先问每个播放器「跑没跑」——这一句不拉起应用、不要求它装没装；开着的那一个才
    编译一段脚本去问歌名。第一次问一台正在放歌的机器，系统会问你要不要允许
    「控制 Music/Spotify」——拒绝了这一问就问不成，返回 None。
    """
    exe = shutil.which("osascript")
    if exe is None:
        return None
    out = ""
    for app in _OSAPPS:
        running = _osa(exe, f'application "{app}" is running', _OSA_RUNNING_SEC)
        if running is None:
            return None  # 「跑没跑」都问不成：这一刻整条路都不作数
        if running.strip() != "true":
            continue
        answer = _osa(exe, _OSA_ONE_APP.format(app=app), _OSA_READ_SEC)
        if answer is None:
            return None
        out += answer
    return parse_applescript(out)


# ---------------------------------------------------------------- 剪贴板

_CLIP_TEXT_SEC = 2.0  # pbpaste 很快，等它两秒足够
_CLIP_INFO_SEC = 3.0  # 问「剪贴板里有什么类」的耐心
_CLIP_IMAGE_MARKS = ("PNGf", "JPEG", "TIFF")  # 剪贴板信息里图片类的几种写法


def clipboard_snapshot() -> Optional[Tuple[str, str]]:
    """剪贴板里此刻有什么：``("text", 文字)`` / ``("image", 图片的记号)`` /
    ``("none", "")``；问不出（没有 pbpaste、卡住、报错）返回 ``None``。
    只在这台 Mac 上验证过。

    文字只在这一问的答案里过一道手（认一认有没有、压一枚指纹是剪贴板伙伴的事），
    不落盘、不外发。图片的「记号」是图片类名和字节数——够认「换了没有」，不是内容。
    """
    exe = shutil.which("pbpaste")
    if exe is None:
        return None
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [exe], capture_output=True, timeout=_CLIP_TEXT_SEC
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode != 0:
        return None
    text = proc.stdout.decode("utf-8", errors="replace")
    if text.strip():
        return ("text", text)
    # 没有文字：看一眼是不是一张图片（截图、从浏览器抄来的画片儿）
    osa = shutil.which("osascript")
    if osa is None:
        return ("none", "")
    info = _osa(osa, "clipboard info", _CLIP_INFO_SEC)
    if info is None:
        return ("none", "")
    for mark in _CLIP_IMAGE_MARKS:
        if mark in info:
            size = re.search(re.escape(mark) + r"[»\w ]*,\s*(\d+)", info)
            return ("image", f"{mark}:{size.group(1)}" if size else mark)
    return ("none", "")


# ---------------------------------------------------------------- 说话（系统语音）

_TTS_TIMEOUT_SEC = 30.0  # 合成加播放一共的耐心
_TTS_LIST_SEC = 5.0  # 列一遍系统里装了哪些声音的耐心
_TTS_BASE_RATE = 175  # 系统默认语速（词/分钟）的约数，角色倍率乘在它上面
# 每种语言先找这几个声音（按中英文各备三个），都没装就找语言代码开头的任何一个，
# 还没有就空着（不指定声音，系统用它的默认）
_TTS_VOICE_BY_LANG = {
    "zh": ("Tingting", "Meijia", "Sinji"),
    "en": ("Samantha", "Karen", "Moira"),
}

_tts_voices_cached: dict = {}  # {语言前缀: 声音名或 ""}；装新声音要重启程序才认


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
    读不成（没有 say、卡住、报错）返回 False。只在这台 Mac 上验证过。

    合成和播放是两步：``say`` 合成进 ``work_dir`` 里的一个临时文件（命令行的 say
    给不了音量，这一步带不上音高，``pitch`` 在 macOS 上使不上），``afplay`` 按音量
    放出来，放完把临时文件删掉。``rate`` 是相对系统默认语速的倍率，``volume`` 是
    0 到 1。声音只在本地合成，一句话都不往外发。
    """
    exe = shutil.which("say")
    if exe is None:
        return False
    body = str(text).strip()[:200]
    if not body:
        return False
    voice = _tts_voice(lang)
    out = (Path(work_dir) if work_dir else Path(tempfile.gettempdir())) / "deskling-tts-now.aiff"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    cmd = [exe]
    if voice:
        cmd += ["-v", voice]
    cmd += [
        "-r",
        str(max(40, int(round(_TTS_BASE_RATE * max(0.2, float(rate)))))),
        "-o",
        str(out),
        body,
    ]
    try:
        proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
            cmd, capture_output=True, timeout=_TTS_TIMEOUT_SEC
        )
        if proc.returncode != 0:
            return False
        loudness = min(1.0, max(0.0, float(volume)))
        play = subprocess.run(  # noqa: S603 - 命令清单是写死的
            [AFPLAY, "-v", f"{loudness:.2f}", str(out)],
            capture_output=True,
            timeout=_TTS_TIMEOUT_SEC,
        )
        return play.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False
    finally:
        with contextlib.suppress(OSError):
            out.unlink(missing_ok=True)


def _tts_voice(lang: str) -> str:
    """挑一个装好了的声音。列表只查一次（装新声音要重启程序才认）。"""
    prefix = "zh" if str(lang or "").lower().startswith("zh") else "en"
    if prefix in _tts_voices_cached:
        return _tts_voices_cached[prefix]
    exe = shutil.which("say")
    voice = ""
    rows = []
    if exe is not None:
        try:
            proc = subprocess.run(  # noqa: S603 - 命令清单是写死的
                [exe, "-v", "?"], capture_output=True, text=True, timeout=_TTS_LIST_SEC
            )
            if proc.returncode == 0:
                rows = [line.split() for line in proc.stdout.splitlines()]
        except (subprocess.TimeoutExpired, OSError):
            rows = []
    names = {parts[0] for parts in rows if len(parts) >= 2}
    for wanted in _TTS_VOICE_BY_LANG.get(prefix, ()):
        if wanted in names:
            voice = wanted
            break
    if not voice:
        for parts in rows:  # 候选都没装：语言代码开头（zh_CN、en_US 这类）的都行
            if len(parts) >= 2 and parts[1].lower().startswith(prefix):
                voice = parts[0]
                break
    _tts_voices_cached[prefix] = voice
    return voice


# ---------------------------------------------------------------- 全屏应用

_OSA_FULLSCREEN_SEC = 3.0  # 问全屏这一问的耐心

_OSA_FULLSCREEN = (
    'tell application "System Events" to get value of attribute "AXFullScreen" '
    "of window 1 of (first application process whose frontmost is true)"
)


def parse_fullscreen_answer(text) -> Optional[bool]:
    """osascript 的答案（true / false / 别的）读成 是 / 否 / 问不出。"""
    stripped = str(text).strip().lower()
    if stripped == "true":
        return True
    if stripped == "false":
        return False
    return None


def fullscreen_app() -> Optional[bool]:
    """前台应用的窗口是不是全屏（游戏、放映、全屏开会）。问不出返回 None。

    这一问走「辅助功能」的授权：系统弹窗时允许了才问得到；拒绝了、窗口没有
    那个属性、没装 osascript，都是问不出——免打扰就只按日历上的时段算。
    """
    exe = shutil.which("osascript")
    if exe is None:
        return None
    out = _osa(exe, _OSA_FULLSCREEN, _OSA_FULLSCREEN_SEC)
    if out is None:
        return None
    return parse_fullscreen_answer(out)
