"""剪贴板伙伴：你复制了个新东西，它好奇地看一眼——只看类型，不看内容。

隔一阵问一次系统「剪贴板这会儿是什么类型」：一段文字（像个链接、像段代码、
还是一般的话），或者一张图片。只记住「类型」和「换了没有」（上一份的样子压成
一枚指纹），内容本身在这一拍里用完即扔：不落盘、不外发、不做历史，关掉程序
连它看过什么都记不得。

像密码、密钥的样子（写着 token、api_key，一串私钥的开头）直接装作没看见：
连类型都不认，也不说话。好奇也有频率上限：至多每十分钟一句，同一类东西至少
隔半小时才会再好奇一次。说出口的都是通用的那几句——不引用、不复述你看的东西。

这个系统上看不了剪贴板（命令不在、卡住），它就老实说连不上，什么都不做；
能看了，先重新记一遍「这会儿的样子」，再开始好奇。
"""

from __future__ import annotations

import hashlib
import re
from typing import Optional, Tuple

from deskling.platform import clipboard_snapshot
from deskling.plugins.base import (
    ACTIVE,
    PERM_SYSTEM,
    UNAVAILABLE,
    Integration,
)

ID = "clipboard"

POLL_SEC = 15.0  # 剪贴板不是秒级的事，隔这么久看一眼类型
ANY_GAP_SEC = 600.0  # 好奇的话至多每十分钟一句
KIND_GAP_SEC = 1800.0  # 同一类东西，至少隔半小时才会再好奇一次
TEXT_MAX = 4000  # 再长也只看开头这么多：够认个类型就行


class ProbeError(Exception):
    """这会儿看不了剪贴板：这个系统没有路，或者问的时候报错了。"""


# 像密码、密钥的样子：宁可认错也不念出来。只用来判断「要不要装没看见」，
# 匹配到什么都当场扔掉，一个字不进记忆、不出这个线程
_SECRET_LIKE = (
    re.compile(r"(?i)\b(pass(word|wd)?|pwd|token|secret|api[_-]?key|access[_-]?key)\s*[:=]"),
    re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/=-]{16,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(sk-|ghp_|gho_|xox[baprs]-|AKIA)[a-z0-9_-]{12,}"),
)

# 一段文字像不像一个链接：整段就是一个网址，前后没有别的
_URL = re.compile(r"https?://\S+", re.IGNORECASE)

# 代码的样子：认几个常见的开头和符号。认错了也不要紧——顶多换个说法，不说内容
_CODE_HINTS = (
    "import ",
    "def ",
    "class ",
    "from ",
    "function ",
    "const ",
    "let ",
    "var ",
    "public ",
    "private ",
    "#include",
    "return ",
    "print(",
    "console.",
    "<?",
    "</",
    "=>",
    "==",
    "!=",
    "{",
    "}",
    ";",
    "()",
)


def secret_like(text: str) -> bool:
    """像密码、密钥的样子吗。宁可认错：命中的话这一拍整个装作没看见。"""
    return any(pattern.search(text) for pattern in _SECRET_LIKE)


def classify(text: str) -> str:
    """一段文字的样子：``link``（整段是个网址）/ ``code``（大半行数都长得像代码）/
    ``text``。只看结构和几个常见的开头，不读说了什么。"""
    body = text.strip()[:TEXT_MAX]
    if _URL.fullmatch(body):
        return "link"
    lines = [line for line in body.splitlines() if line.strip()]
    if lines:
        hits = sum(1 for line in lines if any(hint in line for hint in _CODE_HINTS))
        if hits * 2 >= len(lines):
            return "code"
    return "text"


class ClipboardBuddy(Integration):
    id = ID
    permissions = (PERM_SYSTEM,)
    watches: Tuple[str, ...] = ()
    poll_interval = POLL_SEC
    settings: Tuple = ()

    def __init__(self, bridge=None, values=None) -> None:
        super().__init__(bridge, values)
        self._fingerprint: Optional[bytes] = None  # 上一份文字的样子（一枚指纹，不是内容）
        self._image_mark = ""  # 上一张图片的记号（类名和字节数，够认换了没有）
        self._fresh = True  # 刚记完基线、或者看不了剪贴板刚回来：下一份只记，不说
        self._last_any = -1e12  # 上一句好奇的话是几时说的
        self._last_kind: dict = {}  # 每个类型上一回好奇是几时

    def start(self, now: float) -> None:
        self.poll(now)  # 第一拍现在就问：先记下这会儿的样子，不说话

    def poll(self, now: float) -> None:
        try:
            snap = self._probe()
        except ProbeError:
            self._fresh = True  # 看不了的这一阵过去后，先重新记基线，不补说话
            self.set_status(UNAVAILABLE, "plug_note_clipboard_unavailable")
            return
        self.set_status(ACTIVE)
        kind, value = snap
        if kind == "none":
            return  # 空剪贴板：没什么可好奇的
        if kind == "image":
            if value and value == self._image_mark:
                return  # 还是上一张
            self._image_mark = value
            if self._fresh:
                self._fresh = False  # 刚回来（或者刚打开）：这一张只记个基线
                return
            self._consider("image", now)
            return
        fingerprint = hashlib.sha256(value.encode("utf-8", "replace")).digest()[:16]
        if fingerprint == self._fingerprint:
            return  # 还是上一份，不重新好奇
        self._fingerprint = fingerprint
        if self._fresh:
            self._fresh = False  # 刚回来（或者刚打开）：这一份只记个基线
            return
        if secret_like(value):
            return  # 像密码的样子：装作没看见。指纹已经记了，不会反反复复地「没看见」
        self._consider(classify(value), now)

    # ------------------------------------------------------------ 手上的活
    def _probe(self) -> Tuple[str, str]:
        """问一次剪贴板。问不出（这条路不通）就抛 :class:`ProbeError`。"""
        snap = clipboard_snapshot()
        if snap is None:
            raise ProbeError("这个系统还没有看剪贴板的路")
        return snap

    def _consider(self, kind: str, now: float) -> None:
        """这一类东西值得好奇吗：至多十分钟一句，同一类至少隔半小时。值得就递进去。

        只递类型，不递内容——桌宠那边按类型说一句通用的话，你看的什么它不知道。
        """
        if now - self._last_any < ANY_GAP_SEC:
            return
        if now - self._last_kind.get(kind, -1e12) < KIND_GAP_SEC:
            return
        self._last_any = now
        self._last_kind[kind] = now
        self.moment("copied", what=kind)


INTEGRATION = ClipboardBuddy
