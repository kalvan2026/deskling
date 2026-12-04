"""日志：写文件为主，开发时顺带输出到控制台。

打包后的程序没有控制台，出问题时全靠日志文件排查，所以 bug 报告模板里
会请用户附上 ``deskling --check`` 的输出和这个日志。
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path
from typing import Optional

from deskling import APP_ID
from deskling.core import paths

MAX_BYTES = 256 * 1024
BACKUP_COUNT = 2
FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _has_console() -> bool:
    """标准错误输出能不能写（Windows 的窗口程序里它是 None）。"""
    return sys.stderr is not None and hasattr(sys.stderr, "write")


def setup_logging(
    log_dir: Optional[Path] = None,
    *,
    debug: bool = False,
    console: Optional[bool] = None,
) -> Optional[Path]:
    """配置根 logger。返回日志文件路径（没有主目录时为 None，只输出到控制台）。"""
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    formatter = logging.Formatter(FORMAT)

    if console is None:
        # 开发时（从终端启动）才往控制台打；打包后的程序只写文件
        console = not paths.is_frozen()
    if console and _has_console():
        handler = logging.StreamHandler()
        handler.setLevel(logging.DEBUG if debug else logging.WARNING)
        handler.setFormatter(formatter)
        root.addHandler(handler)

    path = None
    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            path = Path(log_dir) / (APP_ID + ".log")
            handler = logging.handlers.RotatingFileHandler(
                str(path),
                maxBytes=MAX_BYTES,
                backupCount=BACKUP_COUNT,
                encoding="utf-8",
            )
            handler.setFormatter(formatter)
            root.addHandler(handler)
        except OSError:
            path = None
    return path


def install_excepthook() -> None:
    """没被接住的异常写进日志，而不是让程序悄悄死掉。"""
    logger = logging.getLogger("deskling")

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logger.critical("未捕获的异常", exc_info=(exc_type, exc, tb))

    sys.excepthook = hook
