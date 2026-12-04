"""检查更新：向 GitHub Releases 问一句最新版本号。

联网是隐私红线上的动作，所以这个模块只在两种情况下被调用：用户手动点了
「检查更新」，或者在设置里打开了「自动检查更新」。请求里只有目标地址和
User-Agent，不带任何本机信息。
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from deskling import USER_AGENT, VERSION
from deskling.core import i18n

log = logging.getLogger(__name__)

RELEASES_URL = "https://api.github.com/repos/kalvan2026/deskling/releases/latest"
TIMEOUT_SEC = 8.0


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
