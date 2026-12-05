"""SoundPlayer：按角色播放叫声，带节流，永不抛异常。

找一个角色的叫声，依次看：

1. 用户自己的录音  ``<主目录>/sounds/<角色id>.wav``
2. 资源包的录音    ``packs/<包id>/sounds/<角色id>.wav``（按包装载顺序）
3. 随程序发布的录音 ``resources/sounds/<角色id>.wav``。
   猫、鸭自带真实录音；其他角色这里默认没有
4. 合成叫声的缓存  ``<主目录>/cache/sounds/<角色id>-v<版本>.wav``
5. 现场用代码合成一份，写进缓存

都没有（角色既没录音也没合成配方）就静默。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from deskling import platform
from deskling.audio import synth

log = logging.getLogger(__name__)


class SoundPlayer:
    THROTTLE_SEC = 0.9  # 这么多秒内重复触发直接忽略，防止叠音轰炸

    def __init__(
        self,
        user_dir: Optional[Path] = None,
        resource_dir: Optional[Path] = None,
        cache_dir: Optional[Path] = None,
        clock: Callable[[], float] = time.monotonic,
        play: Optional[Callable[[Path], bool]] = None,
        pack_dirs: Sequence[Path] = (),
    ) -> None:
        self.user_dir = Path(user_dir) if user_dir else None
        self.resource_dir = Path(resource_dir) if resource_dir else None
        self.cache_dir = Path(cache_dir) if cache_dir else None
        # 资源包的录音目录。包开关变化时原地更新（app.apply_settings），不用重建播放器
        self.pack_dirs = tuple(Path(d) for d in pack_dirs)
        self._clock = clock
        self._play = play or platform.play_file  # 真正出声的那一步（测试和冒烟模式换成不出声的）
        self._next_ok = 0.0

    def source_for(self, character_id: str) -> Optional[Path]:
        """这个角色的叫声文件在哪；需要的话现场合成。找不到返回 None。"""
        name = character_id + ".wav"
        for base in (self.user_dir, *self.pack_dirs, self.resource_dir):
            if base is None:
                continue
            candidate = base / name
            if candidate.is_file():
                return candidate
        if self.cache_dir is None:
            return None
        cached = self.cache_dir / synth.cache_name(character_id)
        if cached.is_file():
            return cached
        try:
            if synth.synth_wav(cached, character_id):
                return cached
        except OSError as e:
            log.warning("合成叫声失败（%s）: %s", character_id, e)
        return None

    def play(self, character_id: str) -> bool:
        """播一声。返回是否真的发起了播放（被节流或没有叫声时返回 False）。"""
        now = self._clock()
        if now < self._next_ok:
            return False
        path = self.source_for(character_id)
        if path is None:
            log.debug("角色 %s 没有叫声可用", character_id)
            return False
        self._next_ok = now + self.THROTTLE_SEC
        try:
            return bool(self._play(path))
        except Exception:  # noqa: BLE001 - 播放失败不该影响主循环
            log.exception("播放叫声出错: %s", path)
            return False
