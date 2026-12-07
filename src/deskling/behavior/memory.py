"""记忆系统 v1：记住你说过的事（名字、要做的事、偏好），全部只存在本地。

从对话里用轻量规则提取事实，失败不抛错、不影响正常对话。
每条记忆都能在设置里看到、删掉；删掉之后不再提起。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Tuple

MAX_MEMORIES = 50
KINDS = ("name", "todo", "preference", "fact")

# 轻量规则：从用户发给宠物的句子里提取常见事实
_NAME_PATTERNS = (
    re.compile(r"(?:我叫|叫我|我的名字是)\s*([^\s，。！？,.!?]{1,12})"),
    re.compile(r"(?:my name is|call me)\s+([A-Za-z][A-Za-z0-9_-]{0,15})", re.IGNORECASE),
)
_PREF_PATTERNS = (
    re.compile(r"我(?:很|最|比较)?喜欢([^，。！？,.!?]{1,18})"),
    re.compile(r"我(?:不爱|不喜欢|讨厌)([^，。！？,.!?]{1,18})"),
    re.compile(r"i (?:really )?like\s+([^,.!?]{1,24})", re.IGNORECASE),
)
_TODO_PATTERNS = (
    re.compile(r"(?:明天|今天|待会儿|等下|这周|下周)(?:要|得|打算)([^，。！？,.!?]{2,20})"),
    re.compile(r"提醒我([^，。！？,.!?]{2,20})"),
)


def _num(value: object) -> float:
    """存档里的时间戳：不是数字、不是有限数都当 0。"""
    try:
        num = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    return num if num == num and -1e12 < num < 1e12 else 0.0


@dataclass
class MemoryItem:
    id: str
    kind: str  # name | todo | preference | fact
    content: str
    created_at: float = 0.0
    last_mentioned: float = 0.0

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "kind": self.kind,
            "content": self.content,
            "created_at": round(self.created_at, 1),
            "last_mentioned": round(self.last_mentioned, 1),
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> Optional[MemoryItem]:
        if not isinstance(data, Mapping):
            return None
        mid = str(data.get("id") or "").strip()
        content = str(data.get("content") or "").strip()
        kind = str(data.get("kind") or "fact").strip()
        if not mid or not content:
            return None
        if kind not in KINDS:
            kind = "fact"
        return cls(
            id=mid,
            kind=kind,
            content=content,
            created_at=_num(data.get("created_at")),
            last_mentioned=_num(data.get("last_mentioned")),
        )


def _is_en(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def extract_facts(text: str) -> List[Tuple[str, str]]:
    """从一句用户输入里提取 (kind, content) 列表。永不抛异常。"""
    try:
        raw = str(text or "").strip()
        if not raw:
            return []
        found: List[Tuple[str, str]] = []
        for pat in _NAME_PATTERNS:
            m = pat.search(raw)
            if m:
                name = m.group(1).strip()
                if name:
                    found.append(("name", name))
                    break
        for pat in _PREF_PATTERNS:
            m = pat.search(raw)
            if m:
                pref = m.group(0).strip()
                if pref:
                    found.append(("preference", pref))
                    break
        for pat in _TODO_PATTERNS:
            m = pat.search(raw)
            if m:
                todo = m.group(0).strip()
                if todo:
                    found.append(("todo", todo))
                    break
        return found
    except Exception:
        return []


@dataclass
class MemoryStore:
    """本地记忆集合：增、删、查、生成 AI 提示词片段。"""

    items: List[MemoryItem] = field(default_factory=list)
    _seq: int = 0

    def add(self, kind: str, content: str, now: Optional[float] = None) -> Optional[MemoryItem]:
        content = str(content or "").strip()
        if not content:
            return None
        kind = kind if kind in KINDS else "fact"
        ts = time.time() if now is None else float(now)

        # 名字只留最新一条
        if kind == "name":
            self.items = [it for it in self.items if it.kind != "name"]
        else:
            for it in self.items:
                if it.kind == kind and it.content == content:
                    return it

        self._seq += 1
        item = MemoryItem(
            id=f"m_{int(ts)}_{self._seq}",
            kind=kind,
            content=content,
            created_at=ts,
        )
        self.items.append(item)
        if len(self.items) > MAX_MEMORIES:
            self.items = self.items[-MAX_MEMORIES:]
        return item

    def extract_and_add(self, user_text: str, now: Optional[float] = None) -> List[MemoryItem]:
        added: List[MemoryItem] = []
        for kind, content in extract_facts(user_text):
            item = self.add(kind, content, now=now)
            if item is not None:
                added.append(item)
        return added

    def remove(self, memory_id: str) -> bool:
        before = len(self.items)
        self.items = [it for it in self.items if it.id != memory_id]
        return len(self.items) < before

    def clear(self) -> None:
        self.items.clear()

    @property
    def owner_name(self) -> str:
        for it in self.items:
            if it.kind == "name":
                return it.content
        return ""

    def prompt_context(self, lang: str = "zh") -> str:
        """拼出注入 AI 系统提示词的记忆片段；没有记忆时返回空串。"""
        if not self.items:
            return ""
        is_en = str(lang or "").lower().startswith("en")
        parts: List[str] = []
        if self.owner_name:
            if is_en:
                parts.append(f"The user's name is {self.owner_name}.")
            else:
                parts.append(f"主人叫「{self.owner_name}」，可以自然地这样称呼。")
        others = [it.content for it in self.items if it.kind != "name"][-8:]
        if others:
            joined = "; ".join(others) if is_en else "；".join(others)
            if is_en:
                parts.append(f"Things you remember about them: {joined}.")
            else:
                parts.append(f"你记得主人说过：{joined}。")
        return " ".join(parts)

    def pick_recall_line(
        self, now: float, lang: str = "zh", *, min_age_sec: float = 2 * 86400.0
    ) -> Optional[str]:
        """过几天轻轻提一句之前记下的事（中文不超过 14 个字）；没有合适的返回 None。
        刚记下的至少隔两天（``min_age_sec``）才提；同一件事三天内不提第二遍。"""
        is_en = _is_en(lang)
        for it in self.items:
            if it.kind == "name":
                continue
            if now - it.created_at < min_age_sec:
                continue
            if it.last_mentioned and now - it.last_mentioned < 3 * 86400.0:
                continue
            it.last_mentioned = now
            snippet = it.content[:28] if is_en else it.content[:8]
            return f"You mentioned {snippet}" if is_en else f"记得你提过{snippet}"
        return None

    def to_dict(self) -> Dict[str, object]:
        return {"items": [it.to_dict() for it in self.items]}

    @classmethod
    def from_dict(cls, data: Optional[Mapping]) -> MemoryStore:
        store = cls()
        if not isinstance(data, Mapping):
            return store
        raw = data.get("items")
        if isinstance(raw, list):
            for entry in raw:
                item = MemoryItem.from_dict(entry)
                if item is not None:
                    store.items.append(item)
        store._seq = len(store.items)
        return store
