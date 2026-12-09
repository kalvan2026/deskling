"""集成：随程序带来的小模块，把外面的事（你在听什么、外面的天气、日历上的会）递给桌宠。

- 怎么写一个集成、宿主守着哪几条：``base.py`` 的说明和 docs/EXTENSION.md 的「集成」一节
- 宿主（谁开着、谁出了事、递来的东西怎么送到桌宠跟前）：``host.py``
- 内置名单：``builtin.py``

**只有内置的**：这里不加载任何外部可执行代码。
"""

from deskling.plugins.base import (
    ACTIVE,
    CHOICE,
    DENIED,
    FAILED,
    FORBIDDEN,
    KINDS,
    LEVELS,
    LINES,
    OFF,
    PATH,
    PERM_FILES,
    PERM_LOCATION,
    PERM_NETWORK,
    PERM_SYSTEM,
    PERMISSIONS,
    PICK_FILE,
    PICK_FOLDER,
    QUIET,
    SETTLED,
    SETUP,
    STARTING,
    TEXT,
    UNAVAILABLE,
    Integration,
    Permission,
    Setting,
    Status,
)
from deskling.plugins.host import Answer, PluginHost

__all__ = [
    "ACTIVE",
    "Answer",
    "CHOICE",
    "DENIED",
    "FAILED",
    "FORBIDDEN",
    "Integration",
    "KINDS",
    "LEVELS",
    "LINES",
    "OFF",
    "PATH",
    "PERM_FILES",
    "PERM_LOCATION",
    "PERM_NETWORK",
    "PERM_SYSTEM",
    "PERMISSIONS",
    "PICK_FILE",
    "PICK_FOLDER",
    "Permission",
    "PluginHost",
    "QUIET",
    "SETTLED",
    "SETUP",
    "STARTING",
    "Setting",
    "Status",
    "TEXT",
    "UNAVAILABLE",
]
