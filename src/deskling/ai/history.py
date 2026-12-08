"""对话记录：你说的和它答的，按角色存在一个本地文件里，重启之后还能接着聊。

文件是主目录下的 ``chat-history.json``（:data:`deskling.core.paths.CHAT_HISTORY_FILE`）::

    {"<角色 id>": [{"role": "user", "content": "…", "at": <epoch 秒>}, …]}

它答的那一条多带一个 ``action``（那一下做的是什么动作）；``at`` 是说这句话的时刻。

**这是隐私敏感的文件：里面是你亲手打的字。** 所以：

- **只存本地，不上传。** 发给模型服务商的只有载回内存的那几条（最近 3 天、最后几条，
  见 :class:`deskling.ai.chat.Conversation`），和当场对话时带的历史是同一回事。
- **可以在隐私中心一键清空**：那里删的就是这个文件本身。
- 因此坏掉的文件**不改名、不留备份**——任何一份副本（``.bak``）都会在「清空」之后还留在盘上。
  坏文件也**不覆盖**：读不出来就当它是空的，并且不再往里写，等主人在隐私中心删掉它。
  拿不准里面是什么的时候，不动它，和存档、隐私中心是同一个做法。
- 写盘是原子的（临时文件 + 换名），临时文件用完就不在了，上一次崩溃留下的会在启动时清掉；
  文件权限只给本人读。

任何失败（文件坏了、不是合法 JSON、权限不够）都不抛异常：只记日志，从空的开始。
对话不该因为一个存不进去的文件而中断。
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

log = logging.getLogger(__name__)

MAX_PER_CHARACTER = 100  # 每个角色最多留最近这么多条
MAX_CONTENT_CHARS = 500  # 单条最多存这么多字，和 Conversation.ask() 截主人输入的上限一致
RECENT_DAYS = 3.0  # 「最近」指这么多天以内；更早的留在文件里，但不带给模型
UNKNOWN_CHARACTER = "_default"  # 没说是哪个角色时记在这底下
ROLES = ("user", "assistant")
_DAY = 86400.0


class ChatHistory:
    """按角色存的对话记录。所有方法都不抛异常：失败只记日志，返回值说明成没成。

    ``clock`` 是取「现在」的函数（epoch 秒），默认系统时间；测试里换成受控的时钟。
    """

    def __init__(self, path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self._clock = clock
        # 落盘、清空、换角色不见得在同一个线程里被调用：读—改—写整段锁起来，别互相盖掉
        self._lock = threading.RLock()
        self._warned = False  # 坏文件只警告一次，免得每聊一句刷一行
        self._drop_stale_temp()

    def temp_path(self) -> Path:
        """写盘用的临时文件（和存档的 ``pet.tmp`` 同一个约定）。"""
        return self.path.with_suffix(".tmp")

    def now(self) -> float:
        """现在的时间（epoch 秒），和写进文件的时间戳是同一个时钟。"""
        return float(self._clock())

    # ---------------------------------------------------------------- 读
    def load(self, character: str, limit: int, *, within_days: float = RECENT_DAYS) -> List[dict]:
        """某个角色最近 ``within_days`` 天里的最后 ``limit`` 条，老的在前。

        返回的是能直接发给模型的消息：``[{"role": "user", "content": "…"}, …]``。
        它答的话包回 ``{"say": …, "action": …}``，和当场对话时带的历史长得一样；
        时间戳不跟着出去。
        文件不在、读不出来、这个角色还没聊过，都返回空列表。
        """
        cutoff = self.now() - max(float(within_days), 0.0) * _DAY
        with self._lock:
            entries = self._entries(character)
        recent = [e for e in entries if _timestamp(e) is not None and _timestamp(e) >= cutoff]
        if limit > 0:
            recent = recent[-limit:]
        return [_as_message(e) for e in recent]

    def count(self, character: str = "") -> int:
        """文件里存了多少条。``character`` 空着数全部角色的；给了角色只数它那一份。"""
        with self._lock:
            data = self._read()
        if data is None:
            return 0
        if not str(character or "").strip():
            return sum(len(v) for v in data.values() if isinstance(v, list))
        return len(_slot(data, _key(character)) or [])

    # ---------------------------------------------------------------- 写
    def append(
        self,
        character: str,
        role: str,
        content: str,
        at: Optional[float] = None,
        *,
        action: str = "",
    ) -> bool:
        """记一条。``at`` 是说这句话的时刻（epoch 秒），不给就是现在；``action`` 只在
        它答话时有意义（那一下做的是什么动作）。

        返回有没有真的写进文件。角色名空着记到 ``_default`` 底下；role 不是
        user / assistant、内容是空的，什么都不做。文件读不出来的时候也不写（见模块说明）。
        """
        if role not in ROLES:
            log.debug("对话记录不认这个 role: %r", role)
            return False
        text = str(content or "").strip()[:MAX_CONTENT_CHARS]
        if not text:
            return False
        entry: Dict[str, Any] = {"role": role, "content": text}
        if role == "assistant" and action:
            entry["action"] = str(action).strip().lower()[:32]
        entry["at"] = self._stamp(at)
        key = _key(character)
        with self._lock:
            data = self._read()
            if data is None:
                return False  # 读不出来就不往里写：拿不准里面是什么的时候，不覆盖它
            bucket = data.get(key)
            if bucket is None:
                bucket = data[key] = []
            if not isinstance(bucket, list):
                log.warning("对话记录里 %s 这一段不是列表，没有往里写", key)
                return False
            bucket.append(entry)
            del bucket[:-MAX_PER_CHARACTER]
            return self._write(data)

    def clear(self, character: Optional[str] = None) -> bool:
        """删记录。``character`` 是 None 删全部（整个文件删掉，连同临时文件）；给了角色
        只删它那一份，删完没有别的角色了，文件也一并删掉。

        这是主人明确要删的东西，所以文件读不出来也照删。失败只记日志，返回 False。
        """
        with self._lock:
            self._warned = False
            if character is None:
                temp_gone = self._remove(self.temp_path())
                return self._remove(self.path) and temp_gone
            data = self._read()
            if data is None:
                log.warning("对话记录读不出来，没有动它；想清空就在隐私中心里删掉它")
                return False
            key = _key(character)
            if key in data:
                del data[key]
                if not data:
                    return self._remove(self.path)
                if not self._write(data):
                    return False
            return True

    # ---------------------------------------------------------------- 内部
    def _stamp(self, at: Optional[float]) -> float:
        try:
            stamp = float(self.now() if at is None else at)
        except (TypeError, ValueError):
            stamp = self.now()
        return stamp if math.isfinite(stamp) else self.now()

    def _entries(self, character: str) -> List[dict]:
        """某个角色在文件里那些形状完好的条目（形状不对的留在文件里，但不用）。"""
        data = self._read()
        if data is None:
            return []
        return [e for e in (_slot(data, _key(character)) or []) if _well_formed(e)]

    def _read(self) -> Optional[dict]:
        """把文件读成字典。文件不在返回 {}；读不出来、不是合法 JSON、顶层不是对象返回 None
        （调用方就当它是空的，而且不往里写）。"""
        try:
            with open(str(self.path), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            self._warned = False
            return {}
        except (OSError, ValueError, RecursionError) as e:
            self._warn_broken(type(e).__name__)
            return None
        if not isinstance(data, dict):
            self._warn_broken("顶层不是对象")
            return None
        self._warned = False
        return data

    def _warn_broken(self, reason: str) -> None:
        if self._warned:
            return
        log.warning(
            "对话记录读不出来（%s），先当它是空的，没有覆盖它；想重新开始就在隐私中心里删掉它: %s",
            reason,
            self.path.name,
        )
        self._warned = True

    def _write(self, data: dict) -> bool:
        """原子写回：先写同目录的临时文件（只有本人能读），再换名。
        失败只记日志、返回 False，临时文件删掉。"""
        tmp = self.temp_path()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_TRUNC
                | getattr(os, "O_BINARY", 0)  # Windows：别把换行改写成别的
                | getattr(os, "O_NOFOLLOW", 0)  # 临时文件要是被人换成了链接，不跟着写过去
            )
            fd = os.open(str(tmp), flags, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
                f.write(b"\n")
            os.replace(str(tmp), str(self.path))
            return True
        except OSError as e:
            log.warning("对话记录写不进去（%s）: %s", type(e).__name__, self.path.name)
            self._remove(tmp)
            return False

    def _remove(self, path) -> bool:
        """删一个文件；本来就不在也算成功。"""
        try:
            os.unlink(str(path))
        except FileNotFoundError:
            return True
        except OSError as e:
            log.warning("对话记录删不掉（%s）: %s", type(e).__name__, getattr(path, "name", path))
            return False
        return True

    def _drop_stale_temp(self) -> None:
        """上一次运行写到一半崩了，会留下一个临时文件，里面也是主人的话：先清掉。
        只清这一个固定名字的临时文件，别的不碰。"""
        tmp = self.temp_path()
        if tmp != self.path:
            with contextlib.suppress(OSError):
                if tmp.is_file():
                    self._remove(tmp)


def _key(character) -> str:
    return str(character or "").strip() or UNKNOWN_CHARACTER


def _slot(data: dict, key: str) -> Optional[list]:
    value = data.get(key)
    return value if isinstance(value, list) else None


def _timestamp(entry: dict) -> Optional[float]:
    """条目的时间戳；没写或者不认识（比如写成了字符串）返回 None——这种条目不带给模型。"""
    at = entry.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        return None
    return float(at)


def _well_formed(entry) -> bool:
    return (
        isinstance(entry, dict)
        and entry.get("role") in ROLES
        and isinstance(entry.get("content"), str)
        and bool(entry["content"].strip())
    )


def _as_message(entry: dict) -> dict:
    """文件里的一条 → 发给模型的一条消息。它答的话包回 JSON，和当场对话时的历史一样。"""
    content = entry["content"].strip()
    if entry["role"] == "user":
        return {"role": "user", "content": content}
    action = entry.get("action")
    if not isinstance(action, str):
        # 没有 action 字段：内容也许本来就是包好的 {"say": …}（别的版本写的），原样用
        wrapped = _parse_object(content)
        if wrapped is not None:
            return {"role": "assistant", "content": content}
        action = "none"
    said = {"say": content, "action": action.strip().lower() or "none"}
    return {"role": "assistant", "content": json.dumps(said, ensure_ascii=False)}


def _parse_object(content: str) -> Optional[dict]:
    try:
        data = json.loads(content)
    except ValueError:
        return None
    return data if isinstance(data, dict) and "say" in data else None


__all__ = ["ChatHistory", "MAX_PER_CHARACTER", "MAX_CONTENT_CHARS", "RECENT_DAYS"]
