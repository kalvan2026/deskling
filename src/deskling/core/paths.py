"""目录解析：应用主目录、便携模式、资源目录、旧版目录迁移。

应用主目录存放用户的东西：config.json（配置）、pet.json（存档）、
chat-history.json（和它聊过的话，只存本地）、lines/（台词）、
cache/（合成叫声等可再生的缓存）、logs/。

主目录在哪儿，按这个顺序定：

1. 环境变量 ``DESKLING_HOME``（命令行 ``--home`` 也是设它）：测试、开发时与正式版并存。
2. 便携模式：打包后的可执行文件旁边有一个 ``PORTABLE.txt``，主目录就是可执行文件
   所在目录下的 ``data/``。整个文件夹拷到 U 盘或网盘里，配置和存档就跟着走。
3. 系统默认位置（见 ``_config_root``）。

便携模式的文件夹建不出来、写不进去时，自动退回系统默认位置，程序照常能启动。
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

from deskling import APP_ID

ENV_HOME = "DESKLING_HOME"

CONFIG_FILE = "config.json"
STATE_FILE = "pet.json"
CHAT_HISTORY_FILE = "chat-history.json"  # 对话记录：你说的和它答的，只存本地
LINES_DIR = "lines"
CACHE_DIR = "cache"
LOGS_DIR = "logs"
LOCK_FILE = "deskling.lock"

# 便携版的标记文件和它下面的数据目录。打包脚本（scripts/build.py）写进便携包的就是
# 这两个名字：从这里取，别再各写一份。
PORTABLE_FILE = "PORTABLE.txt"
PORTABLE_DIR = "data"


def is_frozen() -> bool:
    """是否运行在 PyInstaller 打包后的可执行文件里。"""
    return bool(getattr(sys, "frozen", False))


def system() -> str:
    """``mac`` / ``windows`` / ``linux``。全包只在这里判断操作系统是哪种。"""
    if sys.platform == "darwin":
        return "mac"
    if os.name == "nt":
        return "windows"
    return "linux"


def _config_root() -> Path:
    kind = system()
    if kind == "mac":
        return Path.home() / "Library" / "Application Support"
    if kind == "windows":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return Path(xdg) if xdg else Path.home() / ".config"


def app_home() -> Path:
    """应用主目录。``DESKLING_HOME`` 优先，其次是便携模式，最后是系统默认位置。"""
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).expanduser()
    portable = portable_home()
    if portable is not None:
        return portable
    return _config_root() / APP_ID


def portable_marker() -> Optional[Path]:
    """便携版的标记文件（和可执行文件并排）。不是打包版、或者旁边没有这个文件，返回 None。

    只有打包后的程序才认它：源码运行时 ``sys.executable`` 是 Python 解释器，
    解释器旁边放了什么都和这里没关系。
    """
    if not is_frozen():
        return None
    marker = Path(sys.executable).parent / PORTABLE_FILE
    return marker if marker.is_file() else None


def writable(folder: Path) -> bool:
    """这个目录建得出来、放得进一个文件才算能写。

    不看权限位：Windows 上 ``os.access`` 只认只读属性，ACL 根本看不出来，
    真写一个再删掉最稳。
    """
    try:
        folder.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".write-test-", dir=str(folder))
    except OSError:
        return False
    os.close(fd)
    with contextlib.suppress(OSError):
        os.unlink(probe)
    return True


def portable_home() -> Optional[Path]:
    """便携模式的主目录：可执行文件所在目录下的 ``data/``。

    不在便携模式返回 None。标记文件在、但 ``data/`` 建不出来或者写不进去
    （比如放在只读的光盘镜像、权限不够的共享目录里），也返回 None，
    由 app_home() 退回系统默认位置——程序照常能启动，不至于起不来。
    """
    marker = portable_marker()
    if marker is None:
        return None
    home = marker.parent / PORTABLE_DIR
    return home if writable(home) else None


def legacy_home() -> Optional[Path]:
    """0.1 之前版本用的目录（``~/.config/deskling``）。

    macOS 上它已被 app_home() 取代；Linux 上两者本来就是同一个位置。
    Windows 上从来没有过这个目录，返回 None。
    """
    if system() == "windows":
        return None
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / APP_ID


def same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


# 只有这些用户手写过的文件值得迁移；缓存可以再生，不带。
MIGRATABLE_FILES = (CONFIG_FILE, STATE_FILE)


def migrate_legacy_files(home: Path) -> list:
    """把旧目录里的配置和存档拷到 home。只拷不删，home 里已有的不覆盖。

    返回实际拷贝了的文件名。
    """
    old = legacy_home()
    if old is None or same_path(old, home):
        return []
    moved = []
    for name in MIGRATABLE_FILES:
        src, dst = old / name, home / name
        if src.is_file() and not dst.exists():
            try:
                shutil.copy2(str(src), str(dst))
                moved.append(name)
            except OSError:
                pass
    return moved


def resource_dir() -> Path:
    """随程序发布的只读资源（叫声录音等）。

    开发时是源码树里的 ``resources/``，打包后在 ``sys._MEIPASS/resources``。
    """
    if is_frozen():
        base = Path(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)))
    else:
        base = Path(__file__).resolve().parent.parent
    return base / "resources"


def resource(*parts: str) -> Path:
    return resource_dir().joinpath(*parts)


def launch_command():
    """启动「常驻的这只桌宠」要用的命令行和它需要的环境变量。开机自启靠它。

    打包版：就是可执行文件本身。
    源码运行：当前的解释器加 ``-m deskling``，并用 PYTHONPATH 指到源码的 src/。
    """
    if is_frozen():
        return [sys.executable], {}
    package_src = Path(__file__).resolve().parents[2]  # core/paths.py 往上三层是 src/
    return [sys.executable, "-m", "deskling"], {"PYTHONPATH": str(package_src)}
