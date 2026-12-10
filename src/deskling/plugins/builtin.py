"""随程序带来的集成。一个集成一个文件（``plugins/<名字>.py``），在 :data:`BUILTIN` 里列一行。

这里只写名字，不写 import：宿主要用的时候才一个一个地拿。哪一个坏了（模块一导入就
出错、声明写错了）只跳过它自己，记一行日志，别的照跑，桌宠照常起来。

名字只从 :data:`BUILTIN` 这张写死的表里来——不从主目录里找，不从配置里读。
所以这里永远不会去加载外面的可执行代码；资源包照旧只能是纯数据（docs/EXTENSION.md）。

写一个集成：在 ``plugins/`` 下建一个文件，写一个 :class:`deskling.plugins.base.Integration`
的子类，最后一行 ``INTEGRATION = 你的类``，再到这里把文件名列上。它要碰用户的什么，
写在类的 ``permissions`` 里，每一项都有一句给人看的说明。
"""

from __future__ import annotations

import importlib
import logging
from typing import Any, Tuple, Type

from deskling.plugins.base import Integration, problems_of

log = logging.getLogger(__name__)

# 内置集成的名单（文件名，不带 .py）。
BUILTIN: Tuple[str, ...] = ("git_buddy", "music", "weather", "calendar", "tasks", "clipboard")


def builtin() -> Tuple[Type[Integration], ...]:
    """把 :data:`BUILTIN` 里的一个个拿来。拿不上的跳过，别让一个坏的拖住别的。"""
    found = []
    for name in BUILTIN:
        try:
            module = importlib.import_module(f"{__package__}.{name}")
            cls: Any = getattr(module, "INTEGRATION", None)
            problems = problems_of(cls)
            if problems:
                raise ValueError("；".join(problems))
        except Exception:  # noqa: BLE001 - 一个集成装不上，只记一笔，别的照常
            log.exception("内置集成 %s 装不上，跳过", name)
            continue
        found.append(cls)
    return tuple(found)


__all__ = ["BUILTIN", "builtin"]
