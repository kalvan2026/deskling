"""叫声：真实录音优先，合成兜底，跨平台播放。语音合成（把气泡上的话读出来）也住这儿。"""

from deskling.audio.player import SoundPlayer  # noqa: F401
from deskling.audio.tts import VoiceOver  # noqa: F401

__all__ = ["SoundPlayer", "VoiceOver"]
