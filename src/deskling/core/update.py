"""检查更新：向 GitHub Releases 问一句最新版本号。

联网是隐私红线上的动作，所以这个模块只在两种情况下被调用：用户手动点了
「检查更新」，或者在设置里打开了「自动检查更新」。请求里只有目标地址和
User-Agent，不带任何本机信息。

自动检查一天最多问一次，靠的是主目录 ``cache/update-check.json`` 里的一个时间戳
（上一次是什么时候问的）。设置里对用户承诺的就是这一句，所以这里按它来：
一天里重启多少次都只问第一次，问失败了也算问过。
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from deskling import USER_AGENT, VERSION
from deskling.core import i18n

log = logging.getLogger(__name__)

RELEASES_URL = "https://api.github.com/repos/kalvan2026/deskling/releases/latest"
TIMEOUT_SEC = 8.0
AUTO_CHECK_INTERVAL_SEC = (
    24 * 3600.0
)  # 两次自动检查至少隔这么久：界面上的承诺是「每天最多联网一次」
AUTO_CHECK_FIRST_SEC = 120.0  # 启动（或打开开关）之后等这么久再问：给网络一点连上的时间
AUTO_CHECK_FILE = "update-check.json"  # 在主目录的 cache/ 下，里面只有一个时间戳


class UpdateError(Exception):
    """检查失败。message 是给用户看的一句话（随界面语言）。"""


@dataclass(frozen=True)
class UpdateInfo:
    current: str
    latest: str
    has_update: bool
    url: str  # Release 页面，用浏览器打开


def base_version(version: str) -> str:
    """去掉 tag 前缀和预发布后缀：v0.2.0.dev0 / 0.2.0.dev0 -> 0.2.0。"""
    match = re.match(r"[vV]?(\d+(?:\.\d+){0,3})", version.strip())
    return match.group(1) if match else "0"


def version_key(version: str) -> tuple:
    """可以比较的版本元组：0.10.0 > 0.9.0，位数不齐补零。"""
    parts = [int(p) for p in base_version(version).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def parse_release(data: dict, current: str = VERSION) -> UpdateInfo:
    """从 releases/latest 的 JSON 里取最新版本和页面地址。"""
    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        raise UpdateError(i18n.tr("update_bad_reply"))
    latest = tag[1:] if tag.startswith("v") else tag
    return UpdateInfo(
        current=current,
        latest=latest,
        has_update=version_key(latest) > version_key(current),
        url=str(data.get("html_url") or RELEASES_URL),
    )


def check_for_update(
    current: str = VERSION,
    *,
    opener: Callable = urllib.request.urlopen,
    url: str = RELEASES_URL,
    timeout: float = TIMEOUT_SEC,
) -> UpdateInfo:
    """发一次请求，成功返回 UpdateInfo，失败抛 UpdateError。"""
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        log.info("检查更新 HTTP %d", e.code)
        reason = i18n.tr("update_no_release") if e.code == 404 else str(e.code)
        raise UpdateError(i18n.tr("update_http_error", reason=reason)) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, "reason", None) or e
        log.info("检查更新网络不通: %r", e)
        raise UpdateError(i18n.tr("update_network_error", reason=str(reason)[:60])) from None
    try:
        return parse_release(json.loads(raw.decode("utf-8")), current)
    except ValueError:
        log.info("检查更新的响应不是合法 JSON: %r", raw[:200])
        raise UpdateError(i18n.tr("update_bad_reply")) from None


# ---------------------------------------------------------------- 自动检查的节拍
def auto_check_due(last_attempt: float, now: float) -> bool:
    """现在能不能自动检查：从没问过，或者离上一次问够 ``AUTO_CHECK_INTERVAL_SEC`` 了。

    ``last_attempt`` 是上一次向 GitHub 发问的时刻，成没成功都算。它比 ``now`` 还晚
    （时针往回拨了）的时候不算到点。
    """
    return last_attempt <= 0 or now - last_attempt >= AUTO_CHECK_INTERVAL_SEC


def auto_check_delay(last_attempt: float, now: float) -> float:
    """离可以自动检查的那一刻还要等多久（秒）。

    最短 ``AUTO_CHECK_FIRST_SEC``；最长 ``AUTO_CHECK_INTERVAL_SEC``——后者防的是时针
    往回拨：记下来的时刻跑到了未来，不设上限的话要等上很久很久。
    """
    if auto_check_due(last_attempt, now):
        return AUTO_CHECK_FIRST_SEC
    return min(
        AUTO_CHECK_INTERVAL_SEC,
        max(AUTO_CHECK_FIRST_SEC, last_attempt + AUTO_CHECK_INTERVAL_SEC - now),
    )


def read_last_attempt(path: str | Path) -> float:
    """上一次自动检查是什么时候。文件不在、读不了、内容不对，都当从没查过（返回 0）。"""
    try:
        when = float(json.loads(Path(path).read_text(encoding="utf-8"))["checked_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0
    return when if when > 0 else 0.0


def write_last_attempt(path: str | Path, when: float) -> bool:
    """记下这一次自动检查的时刻，返回写没写进去。

    写不进去不算错（主目录只读、磁盘满了）：后果只是下次启动会再问一遍。
    先写到临时文件再改名，不留下一个写了一半的文件。
    """
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"checked_at": when}), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        log.info("记不下这次自动检查的时刻", exc_info=True)
        return False
    return True
