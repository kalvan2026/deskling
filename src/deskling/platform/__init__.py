"""平台差异层。

每个平台模块（macos / windows / linux）都提供同一组函数：

    idle_seconds()              用户键鼠空闲了多少秒；拿不到就返回 0.0（视为主人在场）
    screen_locked()             屏幕是不是锁着；拿不到就返回 False（视为主人在场）
    screen_off()                显示器是不是息屏了；拿不到就返回 False（同上）
    pet_window_flags(Qt)        桌宠窗口的 Qt 窗口标志
    tune_window(widget)         窗口 show() 之后的平台调校，返回是否成功
    home_window_flags(Qt)       小窝窗口的 Qt 窗口标志（不置顶、不抢焦点）
    sink_window(widget)         把小窝窗口垫到别的窗口底下，返回调没调成
    play_file(path, volume)     异步播放一个 wav，返回是否成功
    play_file_looping(path, volume)
                                循环播放一个 wav（呼噜声），返回是否成功
    stop_audio()                停掉循环播放
    audio_loops_natively()      这个平台自己会不会循环（不会的话靠一段长录音撑着）
    ui_font_family()            界面用的中文字体名
    open_file(path)             用系统默认程序打开一个文件，返回是否成功
    autostart_supported()       这个系统能不能设置开机自启
    autostart_enabled()         现在是不是开机自启
    set_autostart(enabled)      打开或关掉开机自启；成功返回 None，失败返回一句说明
    reduce_motion_enabled()     系统开了「减弱动态效果」吗；拿不到就按没开处理
    preferred_language()        系统界面语言，如 "zh-Hans-CN"；拿不到返回空串
    hotkey_supported()          这个系统能不能登记全局快捷键
    hotkey_register(key, mods, handler)
                                登记一个组合键，被按下时调 handler()；成功返回 None，
                                失败返回原因码（见下）
    hotkey_unregister(key, mods)
                                注销；没登记过也静默
    now_playing()               正在放的歌：(在放吗, 歌名)；问不成返回 None
    fullscreen_app()            前台是不是一个全屏应用；是/否/问不出 → True/False/None
    clipboard_snapshot()        剪贴板里此刻有什么：(类型, 文字或记号)；问不出返回 None
    tts_speak(text, ...)        用系统自带的语音读一句话；读完才返回，读不成 False

volume 是 0 到 1 的音量（越界会被夹紧），各平台尽力而为：实现不了音量的播放器
照原声播放，不报错。1.0 时每个平台的命令行都和不带音量时一模一样。

全局快捷键只登记用户自己在设置里写的那几个组合键，不装全局键盘钩子，也不记录、
不打印任何按键。key 是统一键码：字母和数字用大写 ASCII 码（ord("A") 到 ord("Z")、
ord("0") 到 ord("9")），功能键是 300 加序号（F1 是 301，一直到 F12），空格是 32。
mods 是统一修饰键位掩码：Ctrl=1、Alt（macOS 的 Option）=2、Shift=4、Cmd / Win=8。
后端自己翻译成系统的虚拟键码和修饰键标志。不带 Ctrl / Alt / Cmd 的裸键各后端都不登记
（会把正常打字吞掉）。handler 是无参回调，**可能在任意线程被调**，上层负责转回主线程
（macOS 上按设计在主线程；Windows 上在一条后台接收线程上）。

hotkey_register 失败时返回的原因码只有三个："unsupported"（这个系统做不到，比如 Linux）、
"conflict"（组合键已经占了：自己重复登记的都会报；被别的程序占了的只有 Windows 报得出来，
macOS 查不出来，照样登记成功）、"error"。三个函数都不抛异常。

别处一律通过本包的门面函数调用，不要直接 import 具体平台模块，
应用代码里判断操作系统的地方只有 core/paths.py 的 system() 一处。
"""

from __future__ import annotations

import importlib
import logging
import os
from pathlib import Path
from typing import Optional, Tuple

from deskling.core import paths

log = logging.getLogger(__name__)

ENV_OVERRIDE = "DESKLING_PLATFORM"  # 测试用：强制指定平台模块名

_SYSTEM_TO_NAME = {"mac": "macos", "windows": "windows", "linux": "linux"}


def platform_name() -> str:
    env = os.environ.get(ENV_OVERRIDE)
    if env:
        return env
    return _SYSTEM_TO_NAME[paths.system()]


def current():
    """当前平台的后端模块。"""
    return importlib.import_module("deskling.platform." + platform_name())


def idle_seconds() -> float:
    """用户键鼠空闲秒数。拿不到时返回 0.0，含义是「主人在场」。"""
    try:
        value = float(current().idle_seconds())
    except Exception:  # noqa: BLE001 - 检测失败不该影响主循环
        log.debug("空闲检测失败", exc_info=True)
        return 0.0
    return value if value >= 0 else 0.0


def screen_locked() -> bool:
    """屏幕是不是锁着（用户锁屏离开了）。纯查询，可以放在主循环里隔几秒问一次。

    拿不到、不支持、出错一律 False，含义是「当作主人在场」。
    """
    try:
        return bool(current().screen_locked())
    except Exception:  # noqa: BLE001 - 检测失败不该影响主循环
        log.debug("锁屏检测失败", exc_info=True)
        return False


def screen_off() -> bool:
    """显示器是不是息屏了。纯查询，可以放在主循环里隔几秒问一次。

    拿不到、不支持、出错一律 False，含义是「当作主人在场」。
    """
    try:
        return bool(current().screen_off())
    except Exception:  # noqa: BLE001 - 检测失败不该影响主循环
        log.debug("息屏检测失败", exc_info=True)
        return False


def pet_window_flags():
    from PySide6.QtCore import Qt

    return current().pet_window_flags(Qt)


def tune_window(widget) -> bool:
    try:
        return bool(current().tune_window(widget))
    except Exception:  # noqa: BLE001
        log.exception("窗口调校失败")
        return False


def home_window_flags():
    """小窝窗口的 Qt 窗口标志：无边框、不置顶、不抢焦点。取不到就退回通用的一套。"""
    from PySide6.QtCore import Qt

    try:
        return current().home_window_flags(Qt)
    except Exception:  # noqa: BLE001 - 小窝只是个垫子，取不到标志也别拦着应用启动
        log.exception("取小窝窗口标志失败，退回通用的一套")
        return Qt.FramelessWindowHint | Qt.Window | Qt.WindowDoesNotAcceptFocus


def sink_window(widget) -> bool:
    """把窗口垫到别的窗口底下（小窝用），窗口的句柄建出来之后调用：露面之前一次，
    露面之后再压一次。返回调没调成；垫不到底下的调用方就该把它收起来——一块挡事的
    小垫子不如没有。不抛异常。"""
    try:
        return bool(current().sink_window(widget))
    except Exception:  # noqa: BLE001
        log.exception("窗口贴底失败")
        return False


def clamp_volume(volume: float = 1.0) -> float:
    """把音量收拾成 0 到 1 之间的数。不是数字、或是 NaN 就按 1.0（原声）。

    音量来自用户手改的配置文件，什么样都可能；门面、各平台后端和 SoundPlayer
    都用它，不会因为一个坏数字就没声或者炸掉。
    """
    try:
        value = float(volume)
    except (TypeError, ValueError):
        return 1.0
    if value != value:  # NaN
        return 1.0
    return min(1.0, max(0.0, value))


def play_file(path: Path, volume: float = 1.0) -> bool:
    """异步播放一个 wav 文件。volume 是 0 到 1 的音量，越界会被夹紧；
    平台实现不了音量时照原声播放。失败只记日志，不抛异常。"""
    try:
        return bool(current().play_file(Path(path), clamp_volume(volume)))
    except Exception:  # noqa: BLE001
        log.debug("播放失败: %s", path, exc_info=True)
        return False


def play_file_looping(path: Path, volume: float = 1.0) -> bool:
    """循环播放一个 wav，直到 stop_audio()。现在只给呼噜声用。失败只记日志。"""
    try:
        return bool(current().play_file_looping(Path(path), clamp_volume(volume)))
    except Exception:  # noqa: BLE001
        log.debug("循环播放失败: %s", path, exc_info=True)
        return False


def stop_audio() -> None:
    """停掉循环播放的声音。没有在放就是空操作。不抛异常。"""
    try:
        current().stop_audio()
    except Exception:  # noqa: BLE001
        log.debug("停止播放失败", exc_info=True)


def audio_loops_natively() -> bool:
    """平台能不能自己循环播放。不能的平台放的是一段很长的录音，由播放器续上。"""
    try:
        return bool(current().audio_loops_natively())
    except Exception:  # noqa: BLE001
        return False


def ui_font_family() -> str:
    """界面用的中文字体名。"""
    return str(current().ui_font_family())


def autostart_supported() -> bool:
    """这个系统上能不能设置开机自启。"""
    try:
        return bool(current().autostart_supported())
    except Exception:  # noqa: BLE001
        return False


def autostart_enabled() -> bool:
    try:
        return bool(current().autostart_enabled())
    except Exception:  # noqa: BLE001
        log.debug("读不到开机自启的状态", exc_info=True)
        return False


def set_autostart(enabled: bool) -> Optional[str]:
    """打开或关掉开机自启。成功返回 None，失败返回一句给用户看的话。不抛异常。"""
    try:
        return current().set_autostart(bool(enabled))
    except Exception as e:  # noqa: BLE001
        log.exception("设置开机自启失败")
        return f"设置开机自启时出错了：{e}"


def reduce_motion_enabled() -> bool:
    """系统是否开启了「减弱动态效果」（无障碍）。

    界面动效据此收敛建议：开启时只保留 150ms 内的淡入淡出，取消位移与缩放。
    检测失败一律按「没开」处理，宁可多动一点也不能白屏。
    """
    try:
        return bool(current().reduce_motion_enabled())
    except Exception:  # noqa: BLE001 - 检测失败不影响界面
        return False


def preferred_language() -> str:
    """系统界面语言（跟随系统语言用）。拿不到就返回空串，由调用方自己兜底。

    macOS 上读 AppleLanguages——Finder 启动的应用没有 LANG 环境变量，
    locale 模块猜不出来；这是「跟随系统」在 macOS 上唯一靠谱的来源。
    """
    try:
        return str(current().preferred_language() or "")
    except Exception:  # noqa: BLE001 - 检测失败不影响界面
        log.debug("系统语言检测失败", exc_info=True)
        return ""


def open_file(path) -> bool:
    """用系统默认程序打开一个文件。失败只记日志，不抛异常。"""
    try:
        return bool(current().open_file(Path(path)))
    except Exception:  # noqa: BLE001
        log.debug("打不开 %s", path, exc_info=True)
        return False


HOTKEY_REASONS = ("unsupported", "conflict", "error")  # hotkey_register 可能回答的原因码


def hotkey_supported() -> bool:
    """这个系统能不能登记全局快捷键。做不到、出错一律 False。"""
    try:
        return bool(current().hotkey_supported())
    except Exception:  # noqa: BLE001 - 快捷键只是锦上添花，问不出来当没有
        log.debug("快捷键支持检测失败", exc_info=True)
        return False


def hotkey_register(key, mods, handler) -> Optional[str]:
    """登记一个全局快捷键，被按下时调 handler()（可能在任意线程）。

    成功返回 None，失败返回原因码（HOTKEY_REASONS 里的一个）。后端答了别的，或者
    半路出错，都算 "error"。不抛异常。只登记调用方明确要求的这一个组合键。"""
    try:
        reason = current().hotkey_register(key, mods, handler)
    except Exception:  # noqa: BLE001 - 登记不上只是少一个快捷键
        log.debug("登记快捷键失败", exc_info=True)
        return "error"
    if reason is None:
        return None
    return reason if reason in HOTKEY_REASONS else "error"


def hotkey_unregister(key, mods) -> None:
    """注销一个全局快捷键。没登记过就是空操作。不抛异常。"""
    try:
        current().hotkey_unregister(key, mods)
    except Exception:  # noqa: BLE001
        log.debug("注销快捷键失败", exc_info=True)


def now_playing():
    """正在放的歌：``(在放吗, 歌名)``；问不成返回 ``None``。

    「问不成」包括：这个系统没有这条路、外面的命令不在、卡住了、问的时候报错。
    怎么问是各后端自己的事（macOS 问 Music 和 Spotify，Windows 问系统的媒体中心），
    这里只转发，不抛异常。问出来也不代表真在放： ``(False, "")`` 就是没在放。
    """
    try:
        return current().now_playing()
    except Exception:  # noqa: BLE001 - 问不成就是问不成，别惊动调用方
        log.debug("问「正在放什么」失败", exc_info=True)
        return None


def fullscreen_app() -> Optional[bool]:
    """前台是不是一个全屏应用（游戏、放映、全屏开会）：是 True、不是 False、
    问不出 None。纯查询，隔几秒问一次都行。

    问不出（这个系统没有这条路、授权没给、出错）一律 None，含义是「当没有
    全屏」——这只是会议免打扰的补充信号，不能因为它把桌宠冻住。
    """
    try:
        value = current().fullscreen_app()
    except Exception:  # noqa: BLE001 - 检测失败不该影响主循环
        log.debug("全屏检测失败", exc_info=True)
        return None
    return value if isinstance(value, bool) else None


def clipboard_snapshot() -> Optional[Tuple[str, str]]:
    """剪贴板里此刻有什么：``("text", 文字)`` / ``("image", 记号)`` / ``("none", "")``；
    问不出（这个系统没有路、命令不在、卡住、报错）返回 ``None``。
    只有剪贴板伙伴用它，开了才问，隔十几秒问一次。

    「问不出」是这条路不通，不是「剪贴板是空的」（那是 ``("none", "")``）。
    文字只在这一问的答案里过一道手——认一认有没有、当场认类型、压一枚指纹，
    由剪贴板伙伴做；怎么读是各后端自己的事，这里只转发，不抛异常。
    """
    try:
        answer = current().clipboard_snapshot()
    except Exception:  # noqa: BLE001 - 问不成就是问不成，别惊动调用方
        log.debug("看一眼剪贴板失败", exc_info=True)
        return None
    if not isinstance(answer, tuple) or len(answer) != 2:
        return None
    kind, value = answer
    if kind not in ("text", "image", "none") or not isinstance(value, str):
        return None
    return kind, value


def tts_speak(
    text: str,
    *,
    lang: str = "zh",
    rate: float = 1.0,
    pitch: float = 1.0,
    volume: float = 1.0,
    work_dir=None,
) -> bool:
    """用系统自带的语音把一句话读出来。读完才返回——调用方把它放在自己的线程里，
    界面线程不要碰。读不成（这个系统没有这条路、命令不在、卡住、报错）返回 False。

    只走系统自带的语音合成：声音在本地合成，一句话都不往外发。``rate`` 和
    ``pitch`` 是相对系统默认的倍率（1.0 就是不动，各平台尽力而为，做不到的平台
    照实忽略）；``volume`` 是 0 到 1。``work_dir`` 是程序自己的缓存目录：需要
    落地临时文件的平台（macOS）把合成的东西写在那儿，读完就删；用不上的平台忽略它。
    """
    try:
        return bool(
            current().tts_speak(
                text, lang=lang, rate=rate, pitch=pitch, volume=volume, work_dir=work_dir
            )
        )
    except Exception:  # noqa: BLE001 - 读不出就是读不出，别惊动调用方
        log.debug("读一句话失败", exc_info=True)
        return False
