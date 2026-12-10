"""任务伴侣：看着你填的一个 Markdown 待办文件，只数复选框。

你划掉一件，它为你高兴一下（冒一串爱心）；清空了，它撒一把彩纸。问它
「还剩几件」，它答得上来。就这些：一行内容都不读进记忆（只数 ``- [ ]`` 和
``- [x]`` 的个数）、不往文件里写一个字、不帮你管任务、也不自己去找文件——
路径你亲手填，它才看。列表再长也只是逐行数一遍格子，内容扫完就扔。

文件这会儿看不了（挪走了、正在被别的程序重写）就安静等下一拍，报上去的
数字到作数期自己散；什么时候回来了，从那一拍重新记基线，不补庆祝。

两个数（还剩几件）在 ``poll``（它自己的线程）里算好攒着，``answer``
（界面线程）只报现成的——那边的规矩是必须立刻返回。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Tuple

from deskling.core import i18n
from deskling.plugins.base import (
    ACTIVE,
    PATH,
    PERM_FILES,
    PICK_FILE,
    SETUP,
    UNAVAILABLE,
    Integration,
    Setting,
)

ID = "tasks"

POLL_INTERVAL = 20.0  # 待办文件不是秒级的事，隔这么久看一眼
MAX_BYTES = 2 * 1024 * 1024  # 比这还大的多半是选错了文件：不读，免得卡住
FACT_TTL = 120.0  # 报上去的数字作数几拍：偶尔一拍慢了也不断档

# GitHub 风格的复选框行：- [ ] / - [x] / * [X] / + [ ]，前面随便缩进
_BOX = re.compile(r"^\s*[-*+]\s+\[([ xX])\]")


def count_boxes(text: str) -> Tuple[int, int]:
    """数一份 Markdown 里的复选框：返回 (已完成, 未完成)。内容一概不看。"""
    done = todo = 0
    for line in text.splitlines():
        m = _BOX.match(line)
        if m is None:
            continue
        if m.group(1) == " ":
            todo += 1
        else:
            done += 1
    return done, todo


class _FileStamp:
    """一个文件的样子：改动时间和大小。一样就不再读它。"""

    __slots__ = ("mtime", "size")

    def __init__(self, mtime: float, size: int) -> None:
        self.mtime = mtime
        self.size = size

    def same(self, other: Optional[_FileStamp]) -> bool:
        return other is not None and other.mtime == self.mtime and other.size == self.size


class TasksBuddy(Integration):
    id = ID
    permissions = (PERM_FILES,)
    watches: Tuple[str, ...] = ()
    poll_interval = POLL_INTERVAL
    settings = (Setting("file", kind=PATH, default="", pick=PICK_FILE),)

    def __init__(self, bridge=None, values=None) -> None:
        super().__init__(bridge, values)
        self._stamp: Optional[_FileStamp] = None  # 上一次读到的文件样子
        self._baseline: Optional[int] = None  # 上一次看到的未完成数（None 是还没见过）
        self._remaining = 0  # poll 攒下的数，answer 在界面线程里只读它

    # ------------------------------------------------------------ 它的日子
    def poll(self, now: float) -> None:
        path = self._file()
        if not path:
            self._reset()
            self.set_status(SETUP)
            return
        stamp = self._stamp_of(path)
        if stamp is None:
            # 文件这会儿不在（还没建、挪走了）：等它回来，回来那一拍重新记基线
            self._reset()
            self.set_status(SETUP, "plug_note_tasks_missing")
            return
        if stamp.same(self._stamp):
            self._renew()  # 没变就不读；报上去的数字续个作数期
            self.set_status(ACTIVE)
            return
        try:
            text = self._read(path, stamp.size)
        except OSError:
            self.set_status(UNAVAILABLE, "plug_note_tasks_unreadable")
            return
        self._stamp = stamp
        _, todo = count_boxes(text)
        if self._baseline is None:
            self._baseline = todo  # 第一拍只记基线，不庆祝
        elif todo == 0 and self._baseline > 0:
            self.moment("all_done")
            self._baseline = todo
        elif todo < self._baseline:
            self.moment("done", n=self._baseline - todo)
            self._baseline = todo
        else:
            self._baseline = todo  # 新添了几件、或者没动：不说话（不催）
        self._remaining = todo
        self.fact("remaining", todo, ttl=FACT_TTL)
        self.set_status(ACTIVE)

    def answer(self, question: str, now: float) -> Optional[str]:
        text = str(question or "")
        low = text.lower()
        asked = ("剩" in text or "待办" in text) or (
            "left" in low or "remaining" in low or "to do" in low or "todo" in low
        )
        if not asked:
            return None
        if self._remaining <= 0:
            return i18n.tr("plug_answer_tasks_clear")
        return i18n.tr("plug_answer_tasks_remaining", n=self._remaining)

    # ------------------------------------------------------------ 手上的活
    def _file(self) -> str:
        return str(self.values.get("file") or "").strip()

    @staticmethod
    def _stamp_of(path: str) -> Optional[_FileStamp]:
        try:
            info = Path(path).stat()
        except OSError:
            return None
        return _FileStamp(info.st_mtime, info.st_size)

    @staticmethod
    def _read(path: str, size: int) -> str:
        if size > MAX_BYTES:
            raise OSError(f"文件比 {MAX_BYTES} 还大，不像一份待办")
        return Path(path).read_text(encoding="utf-8", errors="replace")

    def _reset(self) -> None:
        """从头来：文件没了，见过的、报过的都散掉。"""
        self._stamp = None
        self._baseline = None
        self._remaining = 0
        self.clear_fact("remaining")

    def _renew(self) -> None:
        """文件没变的一拍：把还作数的数字再报一遍（续 TTL）。"""
        if self._baseline is not None:
            self.fact("remaining", self._remaining, ttl=FACT_TTL)


INTEGRATION = TasksBuddy
