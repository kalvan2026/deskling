"""检查更新的 UI 层：后台线程和打开 Release 页。

真正的检查逻辑在 core.update（纯标准库、不碰 Qt）；这里只负责让它
不卡住界面，以及用系统浏览器打开 Release 页。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from deskling.core.update import UpdateError, check_for_update


def open_release_page(url: Optional[str]) -> None:
    """用系统默认浏览器打开 Release 页。url 为空就什么都不做。"""
    if not url:
        return
    QDesktopServices.openUrl(QUrl(url))


class UpdateWorker(QThread):
    """后台跑一次检查更新。done 带成功标志：成功是 UpdateInfo，失败是给用户看的话。"""

    done = Signal(object, bool)

    def run(self) -> None:
        try:
            self.done.emit(check_for_update(), True)
        except UpdateError as e:
            self.done.emit(e.message, False)
        except Exception as e:  # noqa: BLE001 - 任何失败都变成一句看得懂的提示
            self.done.emit(str(e)[:60], False)
