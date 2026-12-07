"""Windows 后端：GetLastInputInfo 查键鼠空闲、winsound 放叫声、注册表里的 Run 项做开机自启。

这部分按官方接口实现，只在 CI 上验证过，还没有经过足够的真机检验。
"""

import ctypes
import logging
import os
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


def play_file(path: Path) -> bool:
    """winsound 异步播放 wav。新的一声会打断正在播的那声。"""
    try:
        import winsound

        winsound.PlaySound(
            str(path),
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
        )
        return True
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("winsound 播放失败: %s", e)
        return False


_looping = False  # winsound 的循环播放有没有开着


def play_file_looping(path: Path, volume: float = 1.0) -> bool:
    """winsound 的循环播放（SND_LOOP），一直放到 stop_audio()。
    winsound 没有音量参数，``volume`` 在这里不起作用。

    只在 CI 的 Windows runner 上验证过，还没有经过真机检验。"""
    global _looping
    try:
        import winsound

        winsound.PlaySound(
            str(path),
            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP | winsound.SND_NODEFAULT,
        )
        _looping = True
        return True
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("winsound 循环播放失败: %s", e)
        return False


def stop_audio() -> None:
    """停掉循环播放。没有在放就是空操作。"""
    global _looping
    if not _looping:
        return
    _looping = False
    try:
        import winsound

        winsound.PlaySound(None, winsound.SND_PURGE)
    except (ImportError, RuntimeError, OSError) as e:
        log.debug("winsound 停止失败: %s", e)


def audio_loops_natively() -> bool:
    return True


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
