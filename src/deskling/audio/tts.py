"""VoiceOver：气泡出现时把那句话读出来（可选，默认关）。

只走系统自带的语音合成（platform 各后端的 ``tts_speak``）：声音在本地合成，
一句话都不往外发。每个角色有自己的音高和语速（``VOICE_SPECS``），声音听起来
不一样，说的是同一套台词。_macOS 的音高使不上（它的 say 命令行没有音高参数），
差异主要在语速上；Windows 和 Linux 带得上。

它不叠着说：上一句还没读完，下一句就先不读（气泡上的字反正看得到）。
静音、免打扰时段、音量是 0 的检查在调用方（app 层）——这里只管「读」本身。

关闭的时候零输出：一行代码都不跑，没有线程，没有进程。
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional

from deskling import platform

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class VoiceSpec:
    """一个角色说话的样子：音高和语速都是相对系统默认的倍率（1.0 不动）。"""

    pitch: float = 1.0
    rate: float = 1.0


# 每个角色自己的音高和语速：猫猫稍高稍快一点，鸭鸭嗓门大（更高更快），
# 企鹅慢条斯理（更低更慢）。没写进来的角色（比如资源包里的）用默认的
VOICE_SPECS: Dict[str, VoiceSpec] = {
    "cat": VoiceSpec(pitch=1.15, rate=1.05),
    "duck": VoiceSpec(pitch=1.35, rate=1.15),
    "penguin": VoiceSpec(pitch=0.85, rate=0.9),
}


def spec_for(character_id: str) -> VoiceSpec:
    """一个角色说话的样子。没配的就是默认。"""
    return VOICE_SPECS.get(str(character_id or ""), VoiceSpec())


class VoiceOver:
    """把 sim 说的话读出来。开关由 app 层拨（``enabled``），这里只管读。"""

    def __init__(
        self,
        speak: Optional[Callable[..., bool]] = None,
        clock: Callable[[], float] = time.monotonic,
        work_dir: Optional[Path] = None,
    ) -> None:
        self._speak = speak  # 真正出声的那一步（platform.tts_speak；测试换假的）
        self._clock = clock
        self._work_dir = work_dir  # 程序自己的缓存目录：要落地临时文件的平台写在这儿
        self.enabled = False  # 默认关着：关着的时候什么线程都不起
        self._thread: Optional[threading.Thread] = None
        self._until = 0.0  # 这一句预计读到几时（线程活着但卡死了也别永久哑掉）
        self._lock = threading.Lock()

    def say(self, text: str, character_id: str, lang: str, volume: float) -> bool:
        """读一句。返回有没有真的开始读。

        关着、音量是 0、空句子、上一句还没读完，都不读。读放在一条后台线程里：
        界面线程立刻回来，不等它。
        """
        if not self.enabled:
            return False
        body = str(text or "").strip()
        if not body or float(volume) <= 0.0:
            return False
        with self._lock:
            busy = self._thread is not None and self._thread.is_alive()
            if busy and self._clock() < self._until:
                return False  # 上一句还在读：不叠着说
            thread = threading.Thread(
                target=self._read, args=(body, character_id, lang, volume), daemon=True
            )
            self._thread = thread
            self._until = self._clock() + 30.0  # 一句短话最多读半分钟（兜底，不是预计）
        thread.start()
        return True

    def busy(self) -> bool:
        """此刻是不是在读（或者刚排上还没读完）。测试用。"""
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------ 手上的活
    def _read(self, text: str, character_id: str, lang: str, volume: float) -> None:
        """后台线程：真的出声。出错只记一行，别的什么都不影响。"""
        spec = spec_for(character_id)
        try:
            ok = bool(
                (self._speak or platform.tts_speak)(
                    text,
                    lang=lang,
                    rate=spec.rate,
                    pitch=spec.pitch,
                    volume=max(0.0, min(1.0, float(volume))),
                    work_dir=self._work_dir,
                )
            )
        except Exception:  # noqa: BLE001 - 读不出就算了
            log.debug("读一句话出错", exc_info=True)
            ok = False
        with self._lock:
            self._until = 0.0
        if not ok:
            log.debug("这句话没有读出来")


__all__ = ["VoiceOver", "VoiceSpec", "VOICE_SPECS", "spec_for"]
