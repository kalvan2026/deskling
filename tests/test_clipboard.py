"""剪贴板伙伴：只认类型不看内容、密码类装没看见、好奇有频率上限。

内容在这一拍里用完即扔，只留一枚指纹认「换了没有」；说出口的话只有通用的那几句
（resources/lines/shared.json 的 ``clipboard`` 段）。默认关闭：配置里不开，
它一行代码都不跑。
"""

from __future__ import annotations

import time

import pytest

from deskling.behavior.lines import shared_lines
from deskling.behavior.sim import Bounds, PetSim
from deskling.plugins import clipboard as mod

SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1

NOON = time.mktime((2027, 4, 21, 12, 0, 0, 0, 0, -1))  # 周三正午：白天、免打扰关着

T0 = 1_000_000.0

URL = "https://example.com/a/long/page"
CODE = "def greet(name):\n    return f'hi, {name}'\n"
TEXT = "试一试剪贴板"
SECRET = "api_key: sk-abcdefghijklmnop123456"


class _Bridge:
    """只记 moment 的桥：剪贴板伙伴不递事实，只递「此刻发生了一件事」。"""

    def __init__(self) -> None:
        self.moments = []

    def fact(self, plugin_id, name, value, ttl) -> None:
        pass

    def clear_fact(self, plugin_id, name) -> None:
        pass

    def moment(self, plugin_id, kind, data) -> None:
        self.moments.append((kind, dict(data)))


def buddy(monkeypatch):
    """一只探针打桩的剪贴板伙伴。往 ``answers`` 里放答案喂它：

    ``("text", 文字)`` / ``("image", 记号)`` / ``("none", "")``；``None`` 是路不通。
    """
    bridge = _Bridge()
    buddy_obj = mod.ClipboardBuddy(bridge)
    answers = []

    def probe():
        if not answers:
            return ("none", "")
        answer = answers.pop(0)
        if answer is None:
            raise mod.ProbeError("路不通")
        return answer

    monkeypatch.setattr(buddy_obj, "_probe", probe)
    return buddy_obj, answers, bridge


# ---------------------------------------------------------------- 认类型
class TestClassify:
    def test_a_whole_link_is_a_link(self):
        assert mod.classify(URL) == "link"

    def test_mostly_code_lines_are_code(self):
        assert mod.classify(CODE) == "code"
        assert mod.classify("for i in range(10):\n    print(i)") == "code"

    def test_plain_words_are_text(self):
        assert mod.classify(TEXT) == "text"
        assert mod.classify("今天想吃什么\n明天再说吧") == "text"

    def test_a_stray_semicolon_does_not_make_code(self):
        """夹着一个分号的一般话，不当代码认。"""
        assert mod.classify("电话：010-1234；地址：某某路") == "text"


# ---------------------------------------------------------------- 密码类
class TestSecrets:
    @pytest.mark.parametrize(
        "sample",
        [
            "password: hunter2",
            "TOKEN=ghp_aaaaaaaaaaaaaaaa",
            "Authorization: Bearer " + "x" * 40,  # 假样例运行时拼起来，别让扫描器当真
            "-----BEGIN RSA " + "PRIVATE KEY-----",
            "api_key = sk-abcdefghijklmnop1234",
            "xoxb-123456789012-1234567890123",
        ],
    )
    def test_tokens_and_keys_go_unseen(self, sample):
        assert mod.secret_like(sample)

    @pytest.mark.parametrize(
        "sample",
        [
            "我把 password 这个词抄给你看",
            URL,
            CODE,
            "今天天气不错，出门走走",
        ],
    )
    def test_plain_things_are_not_secrets(self, sample):
        assert not mod.secret_like(sample)

    def test_a_secret_gets_no_moment(self, monkeypatch):
        """像密码的样子：这一拍整个装没看见，连类型都不认。"""
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", TEXT))
        b.poll(T0)  # 基线
        answers.append(("text", SECRET))
        b.poll(T0 + 15)
        assert bridge.moments == []

    def test_after_a_secret_normal_things_are_wondered_again(self, monkeypatch):
        """装没看见也记「看过了」：不会反反复复地撞上同一段密码。"""
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", TEXT))
        b.poll(T0)
        answers.append(("text", SECRET))
        b.poll(T0 + 15)
        answers.append(("text", "换了个新东西"))
        b.poll(T0 + 30)
        assert [m[0] for m in bridge.moments] == ["copied"]
        assert bridge.moments[0][1] == {"what": "text"}


# ---------------------------------------------------------------- 看的节奏
class TestPolling:
    def test_first_sight_is_only_a_baseline(self, monkeypatch):
        """打开后第一次见到的只记下样子，不说话。"""
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", URL))
        b.poll(T0)
        assert bridge.moments == []

    def test_the_same_thing_is_not_interesting_twice(self, monkeypatch):
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", URL))
        b.poll(T0)
        answers.append(("text", URL))
        b.poll(T0 + 15)
        answers.append(("text", URL))
        b.poll(T0 + 30)
        assert bridge.moments == []

    def test_a_new_thing_is_wondered_with_its_kind(self, monkeypatch):
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", TEXT))
        b.poll(T0)
        answers.append(("text", URL))
        b.poll(T0 + 15)
        assert bridge.moments == [("copied", {"what": "link"})]

    def test_the_frequency_cap(self, monkeypatch):
        """至多十分钟一句；同一类至少隔半小时；换了类就不受这一条管。"""
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", "第一份"))
        b.poll(T0)  # 基线
        answers.append(("text", "第二份，text"))
        t_said = T0 + 15  # 这一句说了出去
        b.poll(t_said)
        answers.append(("text", "第三份，还在十分钟里"))
        b.poll(t_said + 60)
        assert len(bridge.moments) == 1, "十分钟内不说话"
        answers.append(("text", "第四份，过了十分钟、没过半小时"))
        b.poll(t_said + mod.ANY_GAP_SEC + 1)
        assert len(bridge.moments) == 1, "同一类半小时内不说话"
        answers.append(("image", "png:100"))
        b.poll(t_said + mod.ANY_GAP_SEC + 2)
        assert [m[1] for m in bridge.moments] == [{"what": "text"}, {"what": "image"}]
        answers.append(("text", "第五份，text 隔够半小时了"))
        b.poll(t_said + mod.KIND_GAP_SEC + 1)
        assert len(bridge.moments) == 3

    def test_the_same_picture_is_not_interesting_twice(self, monkeypatch):
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("image", "PNGf:100"))
        b.poll(T0)  # 基线
        answers.append(("image", "PNGf:100"))
        b.poll(T0 + 15)
        answers.append(("image", "PNGf:200"))
        b.poll(T0 + mod.ANY_GAP_SEC + 1)
        assert [m[1] for m in bridge.moments] == [{"what": "image"}]

    def test_an_empty_clipboard_changes_nothing(self, monkeypatch):
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", TEXT))
        b.poll(T0)
        answers.append(("none", ""))
        b.poll(T0 + 15)
        answers.append(("text", URL))
        b.poll(T0 + 30)
        assert [m[1] for m in bridge.moments] == [{"what": "link"}]

    def test_unavailable_then_back_resets_the_baseline(self, monkeypatch):
        """看不了的这一阵过去后，先重新记基线，不补说话。"""
        b, answers, bridge = buddy(monkeypatch)
        answers.append(("text", TEXT))
        b.poll(T0)
        answers.append(None)
        b.poll(T0 + 15)
        assert b.status.level == mod.UNAVAILABLE
        answers.append(("text", URL))
        b.poll(T0 + 30)
        assert bridge.moments == []
        answers.append(("text", "新的东西"))
        b.poll(T0 + 45)
        assert len(bridge.moments) == 1


# ---------------------------------------------------------------- 说话
class TestSpeaking:
    def test_the_line_comes_from_the_kind(self, clock, recorder):
        """链接类的好奇话，说的是 clipboard.link 那几句。"""
        sim = PetSim(
            "cat",
            "f",
            clock=clock,
            sink=recorder,
            config=_quiet(),
        )
        sim.place_at(960, FLOOR)
        sim.set_state("idle", now=sim._now)
        sim.on_clipboard("link", NOON)
        pool = set(shared_lines("zh").clipboard.get("link", ()))
        assert recorder.said and recorder.said[-1] in pool, recorder.said

    def test_an_unknown_kind_falls_back_to_text(self, clock, recorder):
        sim = PetSim("cat", "f", clock=clock, sink=recorder, config=_quiet())
        sim.place_at(960, FLOOR)
        sim.set_state("idle", now=sim._now)
        sim.on_clipboard("mystery", NOON)
        pool = set(shared_lines("zh").clipboard.get("text", ()))
        assert recorder.said and recorder.said[-1] in pool, recorder.said

    def test_a_missing_pool_stays_silent(self, clock, recorder, monkeypatch):
        """台词库缺了这一段（资源包裁过）：不说话，也不炸。"""
        sim = PetSim("cat", "f", clock=clock, sink=recorder, config=_quiet())
        sim.place_at(960, FLOOR)
        sim.set_state("idle", now=sim._now)
        import deskling.behavior.sim as sim_mod

        original = sim_mod.shared_lines

        def empty(lang):
            book = original(lang)
            return book.__class__(
                timed=book.timed,
                mood=book.mood,
                bond=book.bond,
                bye=book.bye,
                care=book.care,
                personality=book.personality,
                feed=book.feed,
                found=book.found,
                riddle=book.riddle,
                stages=book.stages,
                report=book.report,
                music=book.music,
                weather=book.weather,
                calendar=book.calendar,
                tasks=book.tasks,
                clipboard={},
            )

        monkeypatch.setattr(sim_mod, "shared_lines", empty)
        sim.on_clipboard("text", NOON)
        assert recorder.said == []


def _quiet():
    """夜里不犯困、发呆不小憩的安静配置：只留剪贴板这一件事出声。"""
    from deskling.core.config import config_from_dict

    return config_from_dict({"behavior": {"bedtime_enabled": False, "nap_chance": 0.0}}, env={})


# ---------------------------------------------------------------- 接线与声明
def test_the_moment_is_wired_to_the_sim(silent_app, monkeypatch):
    """递进来的时刻只带类型：应用层把它转给 sim 按类型说话。"""
    app = silent_app()
    calls = []
    monkeypatch.setattr(app.sim, "on_clipboard", lambda kind="text", now=None: calls.append(kind))
    app.bus.emit("plugin.clipboard.copied", NOON, what="code")
    app.bus.emit("plugin.clipboard.copied", NOON)  # 没带类型也不炸
    assert calls == ["code", "text"]


def test_the_declaration_is_clean():
    """只要「问系统要信息」这一样权限；不问你任何东西；间隔是正数。"""
    from deskling.plugins.base import PERM_SYSTEM, problems_of

    assert problems_of(mod.ClipboardBuddy) == ()
    assert mod.ClipboardBuddy.permissions == (PERM_SYSTEM,)
    assert mod.ClipboardBuddy.settings == ()
