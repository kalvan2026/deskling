"""SoundPlayer：按角色播放叫声，带节流，永不抛异常。

找一个角色的叫声，依次看：

1. 用户自己的录音  ``<主目录>/sounds/<角色id>.wav``
2. 资源包的录音    ``packs/<包id>/sounds/<角色id>.wav``（按包装载顺序）
3. 随程序发布的录音 ``resources/sounds/<角色id>.wav``。
   猫、鸭自带真实录音；其他角色这里默认没有
4. 合成叫声的缓存  ``<主目录>/cache/sounds/<角色id>-v<版本>.wav``
5. 现场用代码合成一份，写进缓存

都没有（角色既没录音也没合成配方）就静默。

呼噜声（按住摸头时）走另一条路：它要能一直循环、能立刻停，所以用的是
平台的「循环播放」而不是一次性的播放。呼噜声也走上面这套查找顺序，按音色 id 找：
想换成自己录的，往主目录 ``sounds/`` 里放 ``purr.wav``、``purr_mid.wav``、
``purr_loud.wav``（三个响度档各一个；只放第一个的话，中档和响档还是合成的）。

音量是 0 到 1（``volume``，设置时自动夹紧）。真正出声的那一步可以换成别的函数
（测试、冒烟模式），约定是 ``play(path, volume)``、``loop(path, volume)``、``stop()``。
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

from deskling import platform
from deskling.audio import synth

log = logging.getLogger(__name__)


class SoundPlayer:
    THROTTLE_SEC = 0.9  # 这么多秒内重复触发直接忽略，防止叠音轰炸
    # 呼噜声的档位：(享受程度下限, 音色 id)。越摸越响
    PURR_LEVELS = ((0.8, "purr_loud"), (0.5, "purr_mid"), (0.0, "purr"))
    PURR_RENEW_SEC = 56.0  # 循环的那一段有 57 秒多，快放完时再起一段

    def __init__(
        self,
        user_dir: Optional[Path] = None,
        resource_dir: Optional[Path] = None,
        cache_dir: Optional[Path] = None,
        clock: Callable[[], float] = time.monotonic,
        play: Optional[Callable[[Path, float], bool]] = None,
        pack_dirs: Sequence[Path] = (),
        loop: Optional[Callable[[Path, float], bool]] = None,
        stop: Optional[Callable[[], None]] = None,
        loops_natively: Optional[bool] = None,
        volume: float = 1.0,
    ) -> None:
        self.user_dir = Path(user_dir) if user_dir else None
        self.resource_dir = Path(resource_dir) if resource_dir else None
        self.cache_dir = Path(cache_dir) if cache_dir else None
        # 资源包的录音目录。包开关变化时原地更新（app.apply_settings），不用重建播放器
        self.pack_dirs = tuple(Path(d) for d in pack_dirs)
        self._clock = clock
        # 真正出声的那几步（测试和冒烟模式换成不出声的）
        self._play = play or platform.play_file
        self._loop = loop or platform.play_file_looping
        self._stop = stop or platform.stop_audio
        # 平台自己会不会循环（Windows 会）。不会的话放的是一段很长的录音，要记得续
        self._loops_natively = (
            platform.audio_loops_natively() if loops_natively is None else bool(loops_natively)
        )
        self._volume = platform.clamp_volume(volume)
        self._next_ok = 0.0
        self._purr_id: Optional[str] = None
        self._purr_started = 0.0
        self._purr_volume = 0.0  # 正在响的这一段呼噜声起的时候，音量是多少
        self._purr_lock = threading.Lock()

    @property
    def volume(self) -> float:
        """叫声的音量，0 到 1；0 就是静音。"""
        return self._volume

    @volume.setter
    def volume(self, value: float) -> None:
        self._volume = platform.clamp_volume(value)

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
        """播一声。返回是否真的发起了播放。

        被节流、这个角色没有叫声、音量是 0 都返回 False。音量是 0 的时候什么都不做：
        不去合成缓存，也不占节流窗口，所以把音量调回来的那一刻马上就能叫。
        """
        volume = self.volume
        if volume <= 0.0:
            return False
        now = self._clock()
        if now < self._next_ok:
            return False
        path = self.source_for(character_id)
        if path is None:
            log.debug("角色 %s 没有叫声可用", character_id)
            return False
        self._next_ok = now + self.THROTTLE_SEC
        return self._play_file(path, volume)

    def _play_file(self, path: Path, volume: float) -> bool:
        """带着音量交给平台去放。音量是 0 就不放，也不去碰平台的播放函数。"""
        if volume <= 0.0:
            return False
        try:
            return bool(self._play(path, volume))
        except Exception:  # noqa: BLE001 - 播放失败不该影响主循环
            log.exception("播放叫声出错: %s", path)
            return False

    # ------------------------------------------------------------ 呼噜声
    def prepare_purr(self) -> None:
        """先把呼噜声合成好放进缓存。放在后台线程里跑：第一次被长按摸头时
        才现合成的话，呼噜声要晚半秒才出来。"""
        if self.cache_dir is None:
            return
        with self._purr_lock:
            for voice_id in ("purr", "purr_mid", "purr_loud", synth.PURR_FADE_ID):
                try:
                    self.source_for(voice_id)
                except Exception:  # noqa: BLE001 - 准备失败不算事，用到时再说
                    log.debug("预合成呼噜声失败", exc_info=True)

    def purr(self, level: float) -> bool:
        """按住摸头时的呼噜声。level 是享受程度（0 ~ 1），越高越响；0 表示停。

        返回此刻呼噜声是不是在响。同一档不用重起；换档（越摸越响）才重起一次。
        交给平台的是 level 乘上音量，所以刚开始摸的那几下是最轻的。

        呼噜声响着的时候音量被改了，就按新音量重起一段。不等着「下一段再生效」
        是因为 Windows 上循环是系统自己转的，根本没有下一段，那条规则在它上面
        永远不会生效。音量是 0 等同于停。
        """
        volume = self.volume
        if level <= 0.0 or volume <= 0.0:
            self.stop_purr()
            return False
        want = next((vid for floor, vid in self.PURR_LEVELS if level >= floor), "purr")
        loudness = min(1.0, float(level)) * volume
        with self._purr_lock:
            now = self._clock()
            if self._purr_id == want and self._purr_volume == volume:
                if self._loops_natively or now - self._purr_started < self.PURR_RENEW_SEC:
                    return True
            elif self._purr_id is not None:
                self._safe_stop()
            path = self.source_for(want)
            if path is None:
                self._purr_id = None
                return False
            try:
                ok = bool(self._loop(path, loudness))
            except Exception:  # noqa: BLE001 - 播放失败不该影响主循环
                log.exception("播放呼噜声出错: %s", path)
                ok = False
            self._purr_id = want if ok else None
            self._purr_started = now
            self._purr_volume = volume
            return ok

    def stop_purr(self) -> None:
        """松手：停下循环，接一小段越来越轻的尾音——是慢慢停下来的，不是被掐断的。"""
        with self._purr_lock:
            sounding, self._purr_id = self._purr_id, None
            if sounding is None:
                return
            self._safe_stop()
            if self.cache_dir is not None and self._volume > 0.0:
                tail = self.source_for(synth.PURR_FADE_ID)
                if tail is not None:
                    self._next_ok = max(self._next_ok, self._clock() + 0.5)  # 给尾音让路
                    self._play_file(tail, self._volume)

    def _safe_stop(self) -> None:
        try:
            self._stop()
        except Exception:  # noqa: BLE001
            log.debug("停止循环播放失败", exc_info=True)
