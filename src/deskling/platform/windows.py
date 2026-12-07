"""Windows 后端：GetLastInputInfo 查键鼠空闲、winsound 放叫声、注册表里的 Run 项做开机自启。

这部分按官方接口实现，只在 CI 上验证过，还没有经过足够的真机检验。
"""

import ctypes
import logging
import os
import struct
import subprocess
from ctypes import wintypes
from pathlib import Path
from typing import Optional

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


def tune_window(widget) -> bool:
    """目前没有需要调校的地方。"""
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
