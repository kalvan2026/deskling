"""目录解析：应用主目录、资源目录、旧版目录迁移。

应用主目录存放用户的东西：config.json（配置）、pet.json（存档）、
chat-history.json（和它聊过的话，只存本地）、lines/（台词）、
cache/（合成叫声等可再生的缓存）、logs/。

设置环境变量 ``DESKLING_HOME`` 可以把主目录指到别处（便携模式、测试、
开发时与正式版并存）。
"""

from __future__ import annotations

import os
import shutil
import sys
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
    """应用主目录。环境变量 ``DESKLING_HOME`` 优先。"""
    env = os.environ.get(ENV_HOME)
    if env:
        return Path(env).expanduser()
    return _config_root() / APP_ID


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
