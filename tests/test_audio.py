"""叫声：合成、查找顺序、节流、永不抛异常。"""

import random
import wave

import pytest

from deskling import platform
from deskling.audio import SoundPlayer, synth


def wav_info(path):
    with wave.open(str(path), "rb") as w:
        return w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()


@pytest.mark.parametrize("character,duration", [("cat", 0.98), ("duck", 1.11), ("penguin", 0.73)])
def test_synth_writes_a_valid_wav(tmp_path, character, duration):
    path = tmp_path / "sounds" / (character + ".wav")
    assert synth.synth_wav(path, character, random.Random(1)) is True
    channels, width, rate, frames = wav_info(path)
    assert (channels, width, rate) == (1, 2, synth.SR)
    assert abs(frames / synth.SR - duration) < 0.05  # 时长对得上配方


def test_synth_is_deterministic_for_a_seed(tmp_path):
    a, b = tmp_path / "a.wav", tmp_path / "b.wav"
    synth.synth_wav(a, "duck", random.Random(3))
    synth.synth_wav(b, "duck", random.Random(3))
    assert a.read_bytes() == b.read_bytes()


def test_characters_without_a_recipe_are_not_synthesized(tmp_path):
    assert synth.synth_wav(tmp_path / "x.wav", "no-such-pet") is False
    assert not (tmp_path / "x.wav").exists()


def test_a_new_recipe_can_be_registered(tmp_path):
    def beep(out, rng):
        out.extend([100, -100, 0] * 100)

    synth.register_recipe("unit_test_beep", beep)
    assert synth.synth_wav(tmp_path / "beep.wav", "unit_test_beep")
    assert wav_info(tmp_path / "beep.wav")[3] == 300


def test_cache_name_carries_the_version():
    assert synth.cache_name("cat") == f"cat-v{synth.SYNTH_VERSION}.wav"


def test_lookup_order_is_user_then_bundled_then_synth(tmp_path):
    user, bundled, cache = tmp_path / "user", tmp_path / "bundled", tmp_path / "cache"
    for folder in (user, bundled):
        folder.mkdir()
    player = SoundPlayer(user, bundled, cache)

    # 只有自带录音
    (bundled / "cat.wav").write_bytes(b"bundled")
    assert player.source_for("cat") == bundled / "cat.wav"
    # 用户自己放了一份，优先用用户的
    (user / "cat.wav").write_bytes(b"user")
    assert player.source_for("cat") == user / "cat.wav"
    # 没有录音的角色，现合成一份进缓存
    synth.register_recipe("unit_test_quack", lambda out, rng: out.extend([1, 2, 3]))
    generated = player.source_for("unit_test_quack")
    assert generated == cache / synth.cache_name("unit_test_quack")
    assert generated.is_file()
    assert player.source_for("unit_test_quack") == generated  # 第二次直接用缓存


def test_nothing_to_play_returns_none(tmp_path):
    assert SoundPlayer(None, None, None).source_for("no-such-pet") is None


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_play_is_throttled_to_avoid_overlap(tmp_path, monkeypatch):
    played = []
    monkeypatch.setattr(platform, "play_file", lambda path, volume=1.0: played.append(path) or True)
    clock = Clock()
    player = SoundPlayer(None, tmp_path / "res", None, clock=clock)
    (tmp_path / "res").mkdir()
    for name in ("cat", "duck"):
        (tmp_path / "res" / (name + ".wav")).write_bytes(b"x")

    assert player.play("cat") is True
    assert player.play("duck") is False  # 0.9 秒内的第二声被丢掉
    clock.now = SoundPlayer.THROTTLE_SEC
    assert player.play("duck") is True
    assert [p.name for p in played] == ["cat.wav", "duck.wav"]


def test_a_broken_backend_never_raises(tmp_path, monkeypatch):
    def explode(path, volume):
        raise RuntimeError("声卡炸了")

    monkeypatch.setattr(platform, "play_file", explode)
    (tmp_path / "res").mkdir()
    (tmp_path / "res" / "cat.wav").write_bytes(b"x")
    assert SoundPlayer(None, tmp_path / "res", None).play("cat") is False


def test_real_backend_does_not_raise_for_a_missing_file(tmp_path):
    assert platform.play_file(tmp_path / "nope.wav") in (True, False)
    assert platform.play_file(tmp_path / "nope.wav", 0.5) in (True, False)


# ---------------------------------------------------------------- 音量
@pytest.mark.parametrize(
    "value,expected",
    [
        (1.0, 1.0),
        (0.0, 0.0),
        (0.37, 0.37),
        (2.5, 1.0),  # 越界夹紧
        (-1.0, 0.0),
        ("0.5", 0.5),  # 配置文件里手写成字符串也认
        ("loud", 1.0),  # 不是数字就按原声
        (None, 1.0),
        (float("nan"), 1.0),
    ],
)
def test_volume_is_clamped(value, expected):
    assert platform.clamp_volume(value) == expected
    player = SoundPlayer(volume=value)
    assert player.volume == expected
    player.volume = value  # 中途改也一样夹
    assert player.volume == expected


def test_play_passes_the_volume_to_the_platform(tmp_path, monkeypatch):
    played = []
    monkeypatch.setattr(platform, "play_file", lambda path, volume: played.append(volume) or True)
    (tmp_path / "res").mkdir()
    (tmp_path / "res" / "cat.wav").write_bytes(b"x")
    clock = Clock()
    player = SoundPlayer(None, tmp_path / "res", None, clock=clock, volume=0.4)
    assert player.play("cat") is True
    clock.now = SoundPlayer.THROTTLE_SEC
    player.volume = 0.25
    assert player.play("cat") is True
    clock.now = 2 * SoundPlayer.THROTTLE_SEC
    player.volume = 3.0  # 越界的音量交给平台之前就夹好了
    assert player.play("cat") is True
    assert played == [pytest.approx(0.4), pytest.approx(0.25), 1.0]


def test_muted_player_plays_nothing_and_keeps_the_throttle_free(tmp_path, monkeypatch):
    played = []
    monkeypatch.setattr(platform, "play_file", lambda path, volume: played.append(volume) or True)
    (tmp_path / "res").mkdir()
    (tmp_path / "res" / "cat.wav").write_bytes(b"x")
    clock = Clock()
    player = SoundPlayer(None, tmp_path / "res", None, clock=clock, volume=0.0)

    assert player.play("cat") is False
    assert played == []
    player.volume = 1.0
    assert player.play("cat") is True  # 刚才那声没占节流窗口，调回来马上就能叫
    assert played == [1.0]


def test_muted_player_does_not_synthesize_a_cache(tmp_path):
    cache = tmp_path / "cache"
    player = SoundPlayer(None, None, cache, volume=0.0)
    assert player.play("cat") is False
    assert not cache.exists()  # 静音的时候连缓存都不用生成
