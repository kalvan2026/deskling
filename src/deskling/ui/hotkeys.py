"""全局快捷键：把「Ctrl+Alt+D」这样的写法翻成键码和修饰键，交给平台层登记，按下时在主线程喊一声。

为什么要单独一层：平台层只认数字（键码、修饰键位掩码），而且只保证「被按下时在某个线程上
调你给的回调」。用户在设置里写的是文字，界面要的是「在主线程收到一个动作 id」，中间这两步
翻译都放在这里，设置窗口和应用只跟 HotkeyManager 打交道。

隐私：只登记用户自己在设置里写的那几个组合键。平台层不装全局键盘钩子，这边也只认那几个
组合键；按下之后只发出「哪个动作被触发了」，不知道、也不记别的按键。
"""

from __future__ import annotations

import logging
import re
import unicodedata
import weakref
from typing import Dict, Mapping, Optional, Tuple

from PySide6.QtCore import QObject, Signal, Slot

from deskling import platform

log = logging.getLogger(__name__)

# 统一修饰键位掩码，和 platform/__init__.py 文件头说的一致；平台层的几个后端各有一张翻译表
CTRL, ALT, SHIFT, CMD = 1, 2, 4, 8
SPACE = 32
F_FIRST = 300  # 功能键：F1 是 301，一直到 F12（312）

# 写法里认的修饰键名字（不分大小写）。Option 就是 macOS 上的 Alt；
# Cmd、Command、Super、Win、Windows、Meta 是同一个键位（macOS 上是 Cmd，Windows 上是 Win）
MODIFIER_NAMES = {
    "ctrl": CTRL,
    "control": CTRL,
    "alt": ALT,
    "option": ALT,
    "opt": ALT,
    "shift": SHIFT,
    "cmd": CMD,
    "command": CMD,
    "super": CMD,
    "win": CMD,
    "windows": CMD,
    "meta": CMD,
}

# apply() 报的原因。设置窗口拿它拼词条：hotkey_bad、hotkey_duplicate、hotkey_conflict……
BAD = "bad"  # 写法认不出，或者没带 Ctrl / Alt / Cmd
DUPLICATE = "duplicate"  # 两个动作写了同一个组合键
PLATFORM_REASONS = platform.HOTKEY_REASONS  # conflict / unsupported / error：平台层给的
REASONS = (BAD, DUPLICATE) + PLATFORM_REASONS


def _main_key(name: str) -> Optional[int]:
    """主键的名字 → 统一键码：单个字母或数字、F1 到 F12、Space。别的不认。"""
    name = name.upper()
    if len(name) == 1:
        if "A" <= name <= "Z" or "0" <= name <= "9":
            return ord(name)
        return None
    if name.lower() == "space":
        return SPACE
    match = re.fullmatch(r"f([1-9]|1[0-2])", name.lower())
    return F_FIRST + int(match.group(1)) if match else None


def parse_combo(text) -> Optional[Tuple[int, int]]:
    """把组合键的写法解析成（键码，修饰键位掩码）；认不出返回 None。

    认的写法：修饰键用 + 连起来，主键写在最后，大小写随意，比如 "Ctrl+Alt+D"、"ctrl+alt+d"、
    "Ctrl+Shift+F5"、"Cmd+Alt+D"、"Super+D"、"Option+Alt+D"（Option 就是 Alt，重复写同一个
    修饰键不要紧）。修饰键的名字见 MODIFIER_NAMES，主键只认字母、数字、F1 到 F12 和 Space。
    中文输入法下容易敲成全角的 ＋ Ｄ Ｆ５，这些也认。

    没带 Ctrl、Alt、Cmd 任何一个的一律不认（单键、或者只带 Shift）：这种全局快捷键会把
    正常打字吞掉。空串、None、不是字符串的也返回 None。
    """
    if not isinstance(text, str):
        return None
    parts = [part.strip() for part in unicodedata.normalize("NFKC", text).split("+")]
    if len(parts) < 2 or any(not part for part in parts):
        return None
    mods = 0
    for name in parts[:-1]:
        bit = MODIFIER_NAMES.get(name.lower())
        if bit is None:
            return None  # 修饰键的位置上写了别的东西，或者主键没写在最后
        mods |= bit
    key = _main_key(parts[-1])
    if key is None or not mods & (CTRL | ALT | CMD):
        return None
    return key, mods


class _Entry:
    """一次登记的凭据：哪个动作、交给平台层的回调。clear() 之后这份就作废了。"""

    __slots__ = ("action", "handler")

    def __init__(self, action: str) -> None:
        self.action = action
        self.handler = None


def _unregister_all(backend, registered) -> None:
    """把 registered 里的组合键一个个交给平台层注销，然后清空。

    平台层的门面不抛异常，这里再兜一层：注销不了也只是留一行日志，不能挡住后面的事。"""
    for key, mods in list(registered):
        try:
            backend.hotkey_unregister(key, mods)
        except Exception:  # noqa: BLE001
            log.debug("注销快捷键出错", exc_info=True)
    registered.clear()


def _is_empty(text) -> bool:
    """空字符串（或者 None、全是空格）表示这个动作不设快捷键。"""
    return text is None or (isinstance(text, str) and not text.strip())


class HotkeyManager(QObject):
    """把一组动作和它们的组合键交给平台层登记，按下时在主线程发 triggered（带动作 id）。

    用法::

        hotkeys = HotkeyManager()
        hotkeys.triggered.connect(on_hotkey)  # 在主线程被调，参数是动作 id
        failures = hotkeys.apply({"come": "Ctrl+Alt+D", "pat": "Ctrl+Alt+P", "chat": ""})
        # failures 是 {动作 id: 原因}，空字典表示全部登记上了

    平台层的回调可能在别的线程被调（Windows 下在一条接收线程上），这里用信号转回
    这个对象所在的线程（应用里就是主线程），接 triggered 的人不用管线程。
    要在主线程上用它。构造时不碰平台层：没 apply 过就什么也不会登记。
    被回收的时候会把还登记着的组合键注销掉。

    backend 可以换（测试时用假的）：要有 hotkey_register 和 hotkey_unregister 两个函数。
    """

    triggered = Signal(str)  # 动作 id
    _fired = Signal(str)  # 平台层的回调先走它：跨线程时 Qt 会排到本对象所在的线程再投递

    def __init__(self, parent=None, *, backend=None) -> None:
        super().__init__(parent)
        self._backend = platform if backend is None else backend
        self._registered: Dict[Tuple[int, int], _Entry] = {}
        self._fired.connect(self._on_fired)
        # 被回收的时候兜底：忘了 clear() 也不能留着一个吞按键的快捷键
        weakref.finalize(self, _unregister_all, self._backend, self._registered)

    @property
    def active(self) -> Dict[str, Tuple[int, int]]:
        """此刻登记着的：{动作 id: (键码, 修饰键位掩码)}。"""
        return {entry.action: combo for combo, entry in self._registered.items()}

    def apply(self, bindings: Mapping[str, str]) -> Dict[str, str]:
        """按 {动作 id: 组合键文本} 重新登记一遍：先 clear()，再逐个注册。

        返回 {动作 id: 原因}，空字典表示全部登记上了。原因是 REASONS 里的一个：
        "bad" 是写法认不出（或者没带 Ctrl / Alt / Cmd），"duplicate" 是两个动作写了
        同一个组合键（后一个报它），其余三个是平台层给的（见 platform.HOTKEY_REASONS）。
        空字符串（或者 None）表示这个动作不设快捷键，跳过。不抛异常。
        """
        self.clear()
        failures: Dict[str, str] = {}
        seen = set()
        for action, text in bindings.items():
            if _is_empty(text):
                continue
            combo = parse_combo(text)
            if combo is None:
                failures[action] = BAD
                continue
            if combo in seen:
                failures[action] = DUPLICATE
                continue
            seen.add(combo)
            reason = self._register(action, combo, text)
            if reason is not None:
                failures[action] = reason
        return failures

    def clear(self) -> None:
        """注销全部登记着的组合键。没登记过就是空操作。"""
        _unregister_all(self._backend, self._registered)

    def _register(self, action: str, combo: Tuple[int, int], text: str) -> Optional[str]:
        """交给平台层登记一个组合键。成功返回 None，失败返回原因码。"""
        key, mods = combo
        entry = _Entry(action)
        manager = weakref.ref(self)

        def fire() -> None:
            # 平台层一直拿着这个闭包，所以这里不能强引用管理器，不然它永远回收不掉。
            # 排在事件队列里的旧回调可能在 clear() 之后才到：凭据对上才算数
            me = manager()
            if me is not None and me._registered.get(combo) is entry:
                me._announce(action)

        entry.handler = fire  # 平台层只拿着这个闭包
        try:
            reason = self._backend.hotkey_register(key, mods, fire)
        except Exception:  # noqa: BLE001 - 平台层炸了也只是少一个快捷键
            log.debug("登记快捷键出错", exc_info=True)
            reason = "error"
        if reason is not None:
            reason = reason if reason in PLATFORM_REASONS else "error"
            log.info("快捷键 %s（%s）没设上：%s", text, action, reason)
            return reason
        self._registered[combo] = entry
        return None

    def _announce(self, action: str) -> None:
        """平台层的回调走到这里，可能不在主线程。Qt 那一半已经销毁了就算了。"""
        try:
            self._fired.emit(action)
        except RuntimeError:
            log.debug("快捷键触发了，但 HotkeyManager 已经销毁", exc_info=True)

    @Slot(str)
    def _on_fired(self, action: str) -> None:
        """到这里已经回到本对象所在的线程了。"""
        self.triggered.emit(action)
