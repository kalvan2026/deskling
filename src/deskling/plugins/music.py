"""音乐伴侣：你听歌，它知道，跟着晃。

只问系统一句「这会儿在放什么歌」，答案只在内存里放几秒钟，不存盘、不往外发。
怎么问是平台的事（``platform/`` 各后端的 ``now_playing``）：macOS 问 Music 和
Spotify（AppleScript），Windows 问系统的媒体中心；别的系统问不成，它就老实说
连不上。

一首歌在这一场运行里第一次听到，它说一句「没听过」；同一首换走又换回来，
不重新打招呼。不打听歌单、不记历史：说过的那些歌名，程序一关就忘了。

节拍是拿不到的（系统不给每分钟几拍），它跟着的是自己的节奏：发呆时偶尔跟着
点点头，走着走着跟着晃一小段——在 ``behavior/`` 那边。
"""

from __future__ import annotations

from typing import Tuple

from deskling.platform import current as platform_current
from deskling.plugins.base import (
    ACTIVE,
    PERM_SYSTEM,
    UNAVAILABLE,
    Integration,
)

ID = "music"

POLL_SEC = 5.0  # 隔这么久问一句「还在放吗」
FACT_TTL = 12.0  # 报上去的答案作数两拍多；它不出声了，桌宠就当你没在听了
TITLE_MAX = 80  # 歌名再长也就报这么多字


class QueryError(Exception):
    """问系统没问成：这个系统没有路，或者这会儿问不出来。"""


class Music(Integration):
    id = ID
    permissions = (PERM_SYSTEM,)
    watches: Tuple[str, ...] = ()
    poll_interval = POLL_SEC
    settings: Tuple = ()

    def __init__(self, bridge=None, values=None) -> None:
        super().__init__(bridge, values)
        self._seen: set = set()  # 这一场运行里报到过的歌：换走又换回来不打第二次招呼

    def start(self, now: float) -> None:
        self.poll(now)  # 第一拍现在就问：打开它的那一刻就知道你在没在听

    def poll(self, now: float) -> None:
        try:
            playing, title = self._ask(now)
        except Exception:  # noqa: BLE001 - 问不成就是连不上，别惊动宿主
            self.set_status(UNAVAILABLE)
            return
        self.set_status(ACTIVE)
        playing, title = bool(playing), str(title or "").strip()[:TITLE_MAX]
        self.fact("playing", playing, ttl=FACT_TTL)
        if playing:
            self.fact("track", title or "…", ttl=FACT_TTL)
            if title and title not in self._seen:
                self._seen.add(title)
                self.moment("now_playing", title=title)

    # ------------------------------------------------------------ 和系统谈话
    def _ask(self, now: float) -> Tuple[bool, str]:
        """这会儿在放什么。怎么问是平台的事；问不出来说连不上。"""
        answer = platform_current().now_playing()
        if answer is None:
            raise QueryError("这个系统还没有接「正在播放」的路")
        return answer


INTEGRATION = Music
