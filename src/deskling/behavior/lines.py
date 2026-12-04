"""台词：角色默认台词之上的自定义台词文件，支持热加载。

自定义台词放在应用主目录的 ``lines/`` 下，每行一句：

    lines/<角色id>.txt   只给这个角色用（优先）
    lines.txt            所有角色共用（旧版写法，仍然认）

哪个文件都没改的话，就用角色自带的默认台词。保存后约 20 秒内生效。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from deskling.characters.base import Character


def read_line_file(path: Path) -> List[str]:
    """读一个台词文件：每行一句，去掉首尾空白，跳过空行。读不到返回空列表。"""
    try:
        with open(str(path), encoding="utf-8") as f:
            return [line.strip() for line in f if line.strip()]
    except OSError:
        return []


class LineBook:
    """台词来源。缓存每个文件的修改时间，只在文件变了的时候重读。"""

    def __init__(self, directory: Path, shared_file: Optional[Path] = None) -> None:
        self.directory = Path(directory)
        self.shared_file = Path(shared_file) if shared_file else self.directory.parent / "lines.txt"
        self._cache: Dict[Path, Tuple[float, List[str]]] = {}

    def path_for(self, character_id: str) -> Path:
        return self.directory / (character_id + ".txt")

    def _read(self, path: Path) -> List[str]:
        try:
            mtime = os.path.getmtime(str(path))
        except OSError:
            mtime = 0.0
        hit = self._cache.get(path)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        lines = read_line_file(path) if mtime else []
        self._cache[path] = (mtime, lines)
        return lines

    def custom_lines(self, character_id: str) -> List[str]:
        """用户自定义的闲逛台词；没有自定义就返回空列表。"""
        lines = self._read(self.path_for(character_id))
        if lines:
            return lines
        return self._read(self.shared_file)

    def idle_lines(self, character: Character, lines: Optional[object] = None) -> List[str]:
        """闲逛时用的台词池：有自定义就用自定义，否则用角色当前语言的默认台词。

        ``lines`` 传角色当前语言的台词集（sim.voice）；省略时用角色自带的（中文）。
        """
        fallback = getattr(lines, "idle", None) or character.lines.idle
        return self.custom_lines(character.id) or list(fallback)

    def reload_if_changed(self) -> bool:
        """有台词文件在磁盘上变了吗？变了就刷新缓存并返回 True。"""
        changed = False
        for path in list(self._cache):
            try:
                mtime = os.path.getmtime(str(path))
            except OSError:
                mtime = 0.0
            if mtime != self._cache[path][0]:
                del self._cache[path]
                self._read(path)
                changed = True
        return changed
