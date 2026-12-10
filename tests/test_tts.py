"""把它的话读出来（audio/tts.py 的 VoiceOver）：默认关、关着零输出、只在气泡出现时读。

每个角色自己的音高和语速（VOICE_SPECS）；它不叠着说；静音和音量是 0 都不读。
声音只在本地合成（platform 各后端的 tts_speak，这里全打桩）。
"""

from __future__ import annotations

import threading
import time

from deskling.audio.tts import VOICE_SPECS, VoiceOver, VoiceSpec, spec_for

T0 = 1000.0


class _FakeSpeak:
    """真的出声那一步的替身：记参数，用一扇门控制什么时候读完。"""

    def __init__(self) -> None:
        self.calls = []
        self.gate = threading.Event()
        self.gate.set()  # 默认读完就回

    def __call__(self, text, **kw):
        self.calls.append((text, kw))
        self.gate.wait(2.0)  # 门关着就「正在读」
        return True

    def finish_all(self):
        self.gate.set()


def wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


# ---------------------------------------------------------------- 每个角色的声音
class TestSpecs:
    def test_every_built_in_character_has_a_voice(self):
        """三只内置角色都有，音高语速都在合理范围里。"""
        assert set(VOICE_SPECS) == {"cat", "duck", "penguin"}
        for spec in VOICE_SPECS.values():
            assert 0.5 <= spec.pitch <= 2.0
            assert 0.5 <= spec.rate <= 2.0

    def test_voices_are_not_all_the_same(self):
        """「每个角色不同」：三只至少有一项不一样。"""
        specs = list(VOICE_SPECS.values())
        assert len({(s.pitch, s.rate) for s in specs}) == len(specs)

    def test_unknown_character_gets_the_default(self):
        assert spec_for("bunny-from-a-pack") == VoiceSpec()
        assert spec_for("") == VoiceSpec()


# ---------------------------------------------------------------- 读与不读
class TestVoiceOver:
    def test_disabled_means_zero_output(self):
        """关着（默认）：一行代码都不跑，一个线程都不起。"""
        fake = _FakeSpeak()
        voice = VoiceOver(speak=fake)
        assert voice.enabled is False
        assert voice.say("话", "cat", "zh", 0.6) is False
        assert fake.calls == []
        assert not voice.busy()

    def test_reads_when_enabled(self):
        fake = _FakeSpeak()
        voice = VoiceOver(speak=fake)
        voice.enabled = True
        assert voice.say("今天也要好好待着呀", "cat", "zh", 0.6) is True
        assert wait_until(lambda: len(fake.calls) == 1)
        text, kw = fake.calls[0]
        spec = spec_for("cat")
        assert kw["rate"] == spec.rate and kw["pitch"] == spec.pitch
        assert kw["volume"] == 0.6 and kw["lang"] == "zh"
        fake.finish_all()
        assert wait_until(lambda: not voice.busy())

    def test_empty_line_and_zero_volume_do_not_read(self):
        fake = _FakeSpeak()
        voice = VoiceOver(speak=fake)
        voice.enabled = True
        assert voice.say("", "cat", "zh", 0.6) is False
        assert voice.say("   ", "cat", "zh", 0.6) is False
        assert voice.say("话", "cat", "zh", 0.0) is False
        assert fake.calls == []

    def test_it_does_not_overlap_itself(self):
        """上一句没读完，下一句就不读：气泡上的字反正看得到。"""
        fake = _FakeSpeak()
        fake.gate.clear()  # 第一句一直「读着」
        voice = VoiceOver(speak=fake)
        voice.enabled = True
        assert voice.say("第一句", "cat", "zh", 0.6) is True
        assert wait_until(lambda: len(fake.calls) == 1)
        assert voice.busy()
        assert voice.say("第二句", "cat", "zh", 0.6) is False
        assert len(fake.calls) == 1
        fake.finish_all()
        assert wait_until(lambda: not voice.busy())
        assert voice.say("第三句", "cat", "zh", 0.6) is True  # 读完又能说了
        fake.finish_all()

    def test_a_stuck_reader_does_not_mute_it_forever(self):
        """线程卡死了也别永久哑掉：过了兜底的时间，新的一句照样进来。"""
        fake = _FakeSpeak()
        fake.gate.clear()
        voice = VoiceOver(speak=fake, clock=lambda: T0)
        voice.enabled = True
        assert voice.say("卡住的一句", "cat", "zh", 0.6) is True
        assert voice.busy()
        assert voice.say("同一时刻的下一句", "cat", "zh", 0.6) is False
        # 时钟快进过兜底（30 秒）：不等着卡死的线程
        voice._clock = lambda: T0 + 60.0
        assert voice.say("过了一会儿的一句", "cat", "zh", 0.6) is True
        fake.finish_all()


# ---------------------------------------------------------------- 应用层的接线
class TestWiring:
    def test_off_by_default(self, silent_app, monkeypatch):
        """配置默认不开：气泡出现了也不读。"""
        app = silent_app()
        calls = []
        monkeypatch.setattr(app.voice, "say", lambda *a, **k: calls.append(a) or True)
        assert app.config.sound.voice is False
        app.bus.emit("pet.said", 1.0, text="一句话")
        assert calls == []

    def test_reads_only_when_on_and_not_muted(self, silent_app, monkeypatch):
        from deskling.core.config import config_from_dict

        app = silent_app()
        calls = []
        monkeypatch.setattr(app.voice, "say", lambda *a, **k: calls.append(a) or True)
        app.config = config_from_dict({"sound": {"voice": True}}, env={})
        app.bus.emit("pet.said", 1.0, text="一句话")
        assert len(calls) == 1
        assert calls[0][0] == "一句话"
        app.sim.set_muted(True)
        app.bus.emit("pet.said", 1.0, text="第二句")
        assert len(calls) == 1, "静音不读"
        app.sim.set_muted(False)
        app.player.volume = 0.0
        app.bus.emit("pet.said", 1.0, text="第三句")
        assert calls[-1][3] == 0.0, "音量跟着全局走（是 0 时 VoiceOver 自己不出声）"

    def test_settings_have_the_switch_and_preview(self, qtbot, tmp_path):
        from deskling.core.config import config_from_dict
        from deskling.ui.settings import SettingsDialog

        dialog = SettingsDialog(
            config_from_dict({"sound": {"voice": True}}, env={}),
            home=tmp_path,
            muted=False,
            on_save=lambda _cfg: None,
            preview_voice=lambda: None,
        )
        qtbot.addWidget(dialog)
        assert dialog.voice_say.isChecked() is True
        assert dialog.voice_preview.text()
        dialog.voice_say.setChecked(False)
        assert not dialog.voice_preview.isEnabled()  # 关着的时候试听也不可点
        assert dialog.values().sound.voice is False
        dialog.voice_say.setChecked(True)
        assert dialog.values().sound.voice is True
        assert dialog.voice_preview.isEnabled()
