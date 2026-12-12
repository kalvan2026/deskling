"""网盘目录同步：两台电脑上，是同一只。

主目录里的存档（pet.json）可以镜像到用户指定的一个文件夹——放到 iCloud Drive、
Dropbox、坚果云的同步文件夹里，网盘客户端负责上传下载，这个程序自己不联网。
两台电脑各自照常读写自己的主目录，开机时和每次存档后跟同步文件夹对一遍：
哪边新用哪边，旧的那份在主目录里留一个备份，谁也不吃掉谁。

默认关闭。关着的时候它一个文件都不碰。

怎么对（``reconcile``）：同步文件夹里除了存档，还有一个小记号（``sync.json``），
写着上次同步完两边一致的存档时间（存档每次保存都盖 ``updated_at`` 的章，比文件的
修改时间可靠——网盘客户端不保证带回原来的时间戳）。对的时候拿它认「谁动过」：

- 只有同步文件夹里的存档比记号新：那台电脑玩过了，拉回来（换了新电脑、那边还没有
  记号，也是这条路）；
- 只有本地比记号新：本机玩过了，放过去；
- 两边都比记号新（真的冲突：两台电脑各自玩过、还没见过面）：较新的那份赢，
  输的存成主目录里的 ``pet.backup.json``；
- 和记号一样：什么都不做。

同步文件夹里没有存档就把本地放过去，本地没有存档就拉回来，两边都没有（头一回
领养）就等第一次保存时再放过去。
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Optional

from deskling.core import paths

log = logging.getLogger(__name__)

# 同步文件夹里单独放一个自己的子文件夹，不把文件摊在人家网盘的根上
FOLDER_NAME = "deskling"
STATE_COPY_NAME = "pet.json"  # 存档在同步文件夹里的名字（和主目录的一样）
MARK_NAME = "sync.json"  # 上次同步完两边一致的存档时间，两台电脑共认的记号
BACKUP_NAME = "pet.backup.json"  # 冲突时输掉的那份留在主目录里的名字

# reconcile 的几种结果（日志和测试用）
IMPORTED = "imported"  # 从同步文件夹拉回来了
EXPORTED = "exported"  # 本地这份放过去了
IMPORTED_CONFLICT = "imported-conflict"  # 真冲突：那边的新，本地的旧，旧的留了备份
EXPORTED_CONFLICT = "exported-conflict"  # 真冲突：本地的新，那边的旧，旧的留了备份
SAME = ""  # 两边一致，什么都不用做


def _updated_at(path: Path) -> str:
    """存档里自己写的「最后一次保存」的时间。读不出来（没有、坏的）就当最旧。"""
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return ""
    text = data.get("updated_at") if isinstance(data, dict) else None
    return str(text) if text else ""


class StateSync:
    """存档到网盘文件夹的镜像。规则在模块 docstring 里，这里只有文件操作。"""

    def __init__(self, home: Path) -> None:
        self._home = Path(home)
        self._enabled = False
        self._folder = ""

    def configure(self, enabled: bool, folder: str) -> None:
        """开关和文件夹。路径展开 ~；设置窗口每次改完都调这一下。"""
        self._enabled = bool(enabled)
        self._folder = os.path.expanduser(str(folder or "").strip())

    def active(self) -> bool:
        """开着、且选了文件夹，才真的同步。"""
        return self._enabled and bool(self._folder)

    def folder(self) -> Optional[Path]:
        """用户选的同步文件夹。不活跃时返回 None。"""
        if not self.active():
            return None
        return Path(self._folder)

    def target(self) -> Optional[Path]:
        """同步文件夹里放存档的那个文件。不活跃时返回 None。"""
        base = self.folder()
        if base is None:
            return None
        return base / FOLDER_NAME / STATE_COPY_NAME

    def reconcile(self) -> str:
        """开机时对一遍：按需要导入或导出，返回做了什么（日志用）。

        任何一步办不成（文件夹不存在、建不出来、写不进去）都只记日志，返回
        没做——网盘没挂载、U 盘拔了，都不该挡着桌宠照常启动。
        """
        target = self.target()
        if target is None:
            return SAME
        local = self._home / paths.STATE_FILE
        remote = target if target.is_file() else None
        here = _updated_at(local) if local.is_file() else ""
        there = _updated_at(remote) if remote is not None else ""
        if remote is None:
            if not local.is_file():
                return SAME  # 两边都还没有存档，等第一次保存时再放过去
            return self._publish(local, target) and EXPORTED or SAME
        known = self._known()
        local_changed = here != known
        remote_changed = there != known
        if not local.is_file():
            if self._copy(remote, local) and self._mark(there):
                return IMPORTED
            return SAME

        if not local_changed and not remote_changed:
            return SAME
        if local_changed and not remote_changed:
            return self._publish(local, target) and EXPORTED or SAME
        if remote_changed and not local_changed:
            if self._copy(remote, local) and self._mark(there):
                return IMPORTED
            return SAME
        # 真的冲突：两边各自玩过。新的赢，输的留底，再让两边一致
        if here >= there:
            self._copy(remote, self._home / BACKUP_NAME)  # 对面那份旧，留底
            if self._copy(local, target):
                self._mark(here)
                return EXPORTED_CONFLICT
            return SAME
        self._copy(local, self._home / BACKUP_NAME)  # 本地这份旧，留底
        if self._copy(remote, local):
            self._mark(there)
            return IMPORTED_CONFLICT
        return SAME

    def export(self) -> bool:
        """本地存档放进同步文件夹（每次存档成功之后调），并更新记号。"""
        target = self.target()
        if target is None:
            return False
        local = self._home / paths.STATE_FILE
        if not local.is_file():
            return False
        return bool(self._publish(local, target))

    # ------------------------------------------------------------ 里面用的几步
    def _publish(self, local: Path, target: Path) -> bool:
        """存档放进同步文件夹，成了再更新记号。记号写不上不挡存档本身。"""
        if not self._copy(local, target):
            return False
        if not self._mark(_updated_at(target)):
            log.warning("同步记号写不上，下次开机这次改动会按冲突处理")
        return True

    def _known(self) -> str:
        """记号里写着的时间。记号丢了（第一次开同步、被人删了）就当没有：
        两边都会被当成动过，按冲突取新，输的那份有备份，不会丢。"""
        mark = self._mark_path()
        try:
            with open(str(mark), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return ""
        text = data.get("updated_at") if isinstance(data, dict) else None
        return str(text) if text else ""

    def _mark(self, when: str) -> bool:
        """把这次同步完的时间写进记号。"""
        mark = self._mark_path()
        try:
            mark.parent.mkdir(parents=True, exist_ok=True)
            tmp = mark.with_suffix(".tmp")
            with open(str(tmp), "w", encoding="utf-8") as f:
                json.dump({"updated_at": when}, f, ensure_ascii=False)
            os.replace(str(tmp), str(mark))
            return True
        except OSError:
            return False

    def _mark_path(self) -> Path:
        return Path(self._folder) / FOLDER_NAME / MARK_NAME

    @staticmethod
    def _copy(src: Path, dst: Path) -> bool:
        """原子地覆盖：先写临时文件再替换，断电也不会留下半个存档。父文件夹顺手建。"""
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(".tmp")
            shutil.copyfile(str(src), str(tmp))
            os.replace(str(tmp), str(dst))
            return True
        except OSError:
            log.warning("同步拷贝失败: %s -> %s", src, dst)
            return False


__all__ = ["StateSync", "FOLDER_NAME", "STATE_COPY_NAME", "MARK_NAME", "BACKUP_NAME"]
