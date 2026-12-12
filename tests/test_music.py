"""音乐伴侣：你听歌，它跟着晃。

和系统「正在播放」谈话的活儿在 platform/ 各后端的 ``now_playing``（macOS 问 Music
和 Spotify、Windows 问系统的媒体中心），集成线程隔几秒问一句；这里主要测解析和
「什么时候说话」的判断——「问系统」的那一步替掉（机器上没装播放器、也没法让谁
真的放一首歌）。真的能跑通的地方（CI 的机器上有 osascript / powershell）各有一条
冒烟：跑得通、没有播放器时答案就是「没在放」。
"""

import random
import shutil
import sys

import pytest

from deskling.behavior.signals import WorldSignals
from deskling.behavior.sim import PetSim
from deskling.plugins.base import PERM_SYSTEM, UNAVAILABLE
from deskling.plugins.music import Music


class FakeBridge:
    def __init__(self) -> None:
        self.facts = {}
        self.moments = []

    def fact(self, plugin_id, name, value, ttl=None):
        self.facts[name] = value

    def moment(self, plugin_id, kind, data=None):
        self.moments.append((kind, dict(data or {})))


def _music(query):
    """造一条集成，把「问系统」的那一步替掉。query(now) 返回 (playing, title)。"""
    bridge = FakeBridge()
    integration = Music(bridge=bridge, values={})
    integration._ask = query
    return integration, bridge


# ---------------------------------------------------------------- 声明
def test_the_declaration_is_modest():
    from deskling.plugins.base import problems_of

    assert problems_of(Music) == ()
    assert Music.permissions == (PERM_SYSTEM,)
    assert Music.settings == ()
    assert Music.watches == ()


# ---------------------------------------------------------------- 解析（platform 那边）
def test_applescript_output_is_parsed():
    from deskling.platform.macos import parse_applescript

    text = "playing\t夜曲\n"
    assert parse_applescript(text) == (True, "夜曲")
    assert parse_applescript("") == (False, "")
    assert parse_applescript("没有在放") == (False, "")


def test_applescript_output_with_missing_fields_is_parsed():
    from deskling.platform.macos import parse_applescript

    # 只有播放没有歌名（有的播放器给不出）：歌名空着也算在放
    assert parse_applescript("playing\t\n") == (True, "")


def test_smtc_output_is_parsed():
    from deskling.platform.windows import parse_smtc

    assert parse_smtc('{ "playing": true, "title": "Lemon" }') == (True, "Lemon")
    assert parse_smtc('{ "playing": false }') == (False, "")
    assert parse_smtc("完全不认识的输出") == (False, "")


# ---------------------------------------------------------------- 什么时候说话
def test_first_hearing_of_a_song_says_once():
    it, bridge = _music(lambda now: (True, "夜曲"))
    it.start(1000.0)
    it.poll(1000.0)
    assert bridge.facts["playing"] is True
    assert bridge.facts["track"] == "夜曲"
    assert bridge.moments == [("now_playing", {"title": "夜曲"})]
    # 同一首再照几拍：不再说话，数字照报
    it.poll(1005.0)
    it.poll(1010.0)
    assert len(bridge.moments) == 1
    assert bridge.facts["playing"] is True


def test_a_new_song_gets_another_word():
    songs = iter([(True, "夜曲"), (True, "晴天")])
    it, bridge = _music(lambda now: next(songs))
    it.start(1000.0)
    it.poll(1000.0)
    it.poll(1010.0)
    assert [m[1]["title"] for m in bridge.moments] == ["夜曲", "晴天"]


def test_silence_is_reported_and_nothing_is_said():
    it, bridge = _music(lambda now: (False, ""))
    it.start(1000.0)
    it.poll(1000.0)
    assert bridge.facts["playing"] is False
    assert bridge.moments == []


def test_a_failed_query_says_unreachable():
    def boom(now):
        raise RuntimeError("osascript 挂了")

    it, bridge = _music(boom)
    it.start(1000.0)
    assert it.status.level == UNAVAILABLE
    it.poll(1000.0)
    assert it.status.level == UNAVAILABLE
    assert bridge.moments == []
    assert bridge.facts == {}


def test_the_song_coming_back_does_not_greet_it_again():
    answers = iter([(True, "夜曲"), (False, ""), (True, "夜曲")])
    it, bridge = _music(lambda now: next(answers))
    it.start(1000.0)
    it.poll(1000.0)
    it.poll(1005.0)
    it.poll(1010.0)
    # 换了又换回来：还是刚才那首，不重新打招呼
    assert len(bridge.moments) == 1


# ---------------------------------------------------------------- sim 侧
def test_the_pet_nods_along_while_music_plays():
    from deskling.behavior.idle_actions import (
        ACTION_DELAY_SEC,
        ACTION_SEC,
        IdleActionScheduler,
    )

    def seen_actions(extra, rounds=300):
        """一段一段发呆，看这些发呆里都出现过什么小动作。"""
        sched = IdleActionScheduler(rng=random.Random(11))
        seen = set()
        now = 0.0
        for _ in range(rounds):
            sched.tick("walk", now)  # 不是发呆：作废，下一段发呆重新掷骰
            now += 0.1
            sched.tick("idle", now, extra=extra)  # 这拍掷骰子决定做不做
            now += ACTION_DELAY_SEC + 0.1
            picked, _ = sched.tick("idle", now, extra=extra)  # 到点了：动作开始
            seen.add(picked)
            now += ACTION_SEC + 2.0  # 动作放完，歇一歇再来下一段
        return seen

    # 放音乐时点头进了发呆的动作池：三百回发呆里总能碰到一回
    assert "nod" in seen_actions(("nod",))
    # 没放音乐：池子里没有它，什么时候都抽不到
    assert "nod" not in seen_actions(())


# ---------------------------------------------------------------- sim 那边的回应
def test_music_playing_reaches_the_idle_actions():
    world = WorldSignals()
    assert world.music_actions() == ()  # 没在放：它发呆就是发呆
    world.set("music.playing", True, source="music", now=1000.0, ttl=12.0)
    assert world.music_actions(now=1001.0) == ("nod",)  # 在放：发呆时愿意点点头
    assert world.music_actions(now=1013.0) == ()  # 答案过期了：又什么都不做了


def test_a_new_track_gets_a_word_when_there_is_room():
    from conftest import Clock, Recorder

    from deskling.behavior.lines import shared_lines

    clock = Clock()
    sink = Recorder()
    sim = PetSim("cat", "f", True, clock=clock, sink=sink, rng=random.Random(3))
    sim.set_state("idle", duration=3600, now=clock())
    sim.on_new_track()
    assert len(sink.said) == 1
    assert sink.said[0] in shared_lines("zh").music  # 说的是「没听过」的那几句


def test_a_new_track_is_not_spoken_when_it_is_busy():
    from conftest import Clock, Recorder

    clock = Clock()
    sink = Recorder()
    sim = PetSim("cat", "f", True, clock=clock, sink=sink, rng=random.Random(3))
    sim.set_state("sleep", kind="manual", now=clock(), announce=False)  # 睡觉本身不播台词
    sim.on_new_track()
    assert sink.said == []  # 睡着了：不出声


def test_the_walk_pauses_into_a_groove_when_music_is_on():
    from conftest import Clock

    from deskling.behavior.sim import Bounds

    SCREEN = Bounds(0, 1920, 1080)
    world = WorldSignals()
    world.set("music.playing", True, source="music", now=1000.0)
    clock = Clock()
    sim = PetSim("cat", "f", True, clock=clock, rng=random.Random(5), world=world)
    sim.PAUSE_CHANCE = 1.0  # 走着走着就停
    sim._nap_chance = 0.0  # 不打盹
    sim.GROOVE_CHANCE = 1.0  # 停下来就跟着晃
    sim.place_at(960, SCREEN.bottom + 1)
    sim.set_state("walk", now=clock())
    sim.step(clock() + 0.1, SCREEN)
    assert sim.state == "dance"  # 你在放音乐：停下脚步，跟着晃一小段

    clock = Clock()
    sim = PetSim("cat", "f", True, clock=clock, rng=random.Random(5))
    sim.PAUSE_CHANCE = 1.0
    sim._nap_chance = 0.0
    sim.GROOVE_CHANCE = 1.0
    sim.place_at(960, SCREEN.bottom + 1)
    sim.set_state("walk", now=clock())
    sim.step(clock() + 0.1, SCREEN)
    assert sim.state == "idle"  # 没在放：停下就是普通发呆


# ---------------------------------------------------------------- 冒烟：真命令
def test_macos_query_runs_and_says_no_player_is_playing():
    if sys.platform != "darwin" or shutil.which("osascript") is None:
        pytest.skip("只在装了 osascript 的 macOS 上冒烟")
    from deskling.platform.macos import now_playing

    answer = now_playing()
    assert answer is not None and answer[0] is False and isinstance(answer[1], str), (
        "测试机上没人放歌"
    )


def test_windows_query_runs_and_says_no_player_is_playing():
    """这条路在真 Windows 上能不能问到媒体中心，真机验证另记（docs/VERIFY.md）。

    CI 的 runner 是没有媒体栈的服务会话，SMTC 常常问不成——设计上问不成返回
    None，集成那边老实报「连不上」。这里只守两件事：不抛异常，答案要么是
    「问不成」（None）、要么是「没在放」((False, 串))。
    """
    if sys.platform != "win32" or shutil.which("powershell") is None:
        pytest.skip("只在装了 powershell 的 Windows 上冒烟")
    from deskling.platform.windows import now_playing

    answer = now_playing()
    assert answer is None or (answer[0] is False and isinstance(answer[1], str))


# ---------------------------------------------------------------- 问不成的时候
def test_an_unreachable_platform_says_unreachable(monkeypatch):
    # 平台说「这条路走不通」（None）：集成老实报「连不上」，一个字不说
    class NoRoad:
        @staticmethod
        def now_playing():
            return None

    monkeypatch.setattr("deskling.plugins.music.platform_current", lambda: NoRoad())
    it, bridge = _music(None)
    it.start(1000.0)
    it.poll(1000.0)
    assert it.status.level == UNAVAILABLE
    assert bridge.moments == []
