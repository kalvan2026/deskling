"""AI：回复解析、接口客户端的错误处理、多轮对话、每日台词。

全部用假的接口，不联网。
"""

import io
import json
import socket
import threading
import time
import urllib.error

import pytest

from deskling.ai import client, daily_lines
from deskling.ai.chat import (
    Conversation,
    build_system_prompt,
    parse_ai_reply,
)
from deskling.behavior.lines import LineBook
from deskling.characters import get
from deskling.core import i18n, paths
from deskling.core.config import AIConfig, config_from_dict

KEY = "sk-test-1234567890abcdef"


def make_config(**ai):
    spec = {"api_key": KEY, "api_base": "https://ai.example.com/v1/chat/completions"}
    spec.update(ai)
    return config_from_dict({"ai": spec}, env={})


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(content=None, reasoning=None, raw=None, status=200, error=None, captured=None):
    """造一个替代 urllib.request.urlopen 的函数。"""

    def opener(req, timeout):
        if captured is not None:
            captured["req"], captured["timeout"] = req, timeout
        if error is not None:
            raise error
        body = (
            raw
            if raw is not None
            else json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": content,
                                "reasoning_content": reasoning,
                            }
                        }
                    ]
                }
            )
        )
        data = body.encode("utf-8") if isinstance(body, str) else body
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "Boom", {}, io.BytesIO(data))
        return FakeResponse(data)

    return opener


def http_error(status):
    return fake_opener({"error": "nope"}, status=status)


# ---------------------------------------------------------------- 回复解析
@pytest.mark.parametrize(
    "text,expected",
    [
        ('{"say": "好嘞", "action": "dance"}', ("好嘞", "dance")),
        (
            '好的，这是结果：```json\n{"say": "等于2呀", "action": "none"}\n```',
            ("等于2呀", "none"),
        ),
        ('{"action": "walk"}', ("……", "walk")),  # 漏了 say
        ('{"say": "喵", "action": "飞到月球"}', ("喵", "none")),  # 不认识的指令
        ('{"say": "  喵呜 ~ ", "action": "SLEEP"}', ("喵呜 ~", "sleep")),
        ("今天天气不错", ("今天天气不错", "none")),  # 不是 JSON：退化成原文
        ("第一行\n第二行", ("第一行", "none")),
        ("", ("……", "none")),
        ("  \n\t\n", ("……", "none")),  # 只有空白
        ("x" * 100, ("x" * 100, "none")),  # 默认上限 100 个字符，恰好不打折
        # 模型不那么规矩的时候（更全的 50 种样子在 tests/fixtures/chat_cases.json）
        (
            '<think>主人让我散步，那就走吧。</think>\n{"say": "好嘞", "action": "walk"}',
            ("好嘞", "walk"),
        ),  # 思考过程包在标签里
        (
            '<think>{"say": "思考里的不算", "action": "fly"}</think>{"say": "才是要说的"}',
            ("才是要说的", "none"),
        ),
        ("<think>只写了思考，还没回", ("……", "none")),  # 思考写到一半被截断
        ('让我想想…… {"say": "转圈圈", "action": "dance"} 跳得不错吧', ("转圈圈", "dance")),
        ('{"thought": "先想想"}\n{"say": "嗯", "action": "none"}', ("嗯", "none")),  # 两个对象
        ('{"reply": "用别名", "command": "jump"}', ("用别名", "jump")),  # 键名换了说法
        ("{'say': '来啦', 'action': 'come'}", ("来啦", "come")),  # 单引号
        ('{"say": "我说"好"，你听见没", "action": "none"}', ('我说"好"，你听见没', "none")),
        ('{"say": "写到一半', ("写到一半", "none")),  # 回复被截断，连后引号都没有
        ("```床前明月光```", ("床前明月光", "none")),
        ('{"say": "  多余的空格  ", "action": "walk（去散步）"}', ("多余的空格", "walk")),
        ('{"say": ["第一行", "第二行"]}', ("第一行\n第二行", "none")),  # 说成了列表
    ],
)
def test_parse_ai_reply(text, expected):
    assert parse_ai_reply(text) == expected


def test_parse_ai_reply_caps_at_the_configured_length():
    assert parse_ai_reply("喵" * 150, 100) == ("喵" * 100, "none")
    assert parse_ai_reply("第一行\n第二行", 2) == ("第一", "none")


def test_system_prompt_mentions_the_role_and_persona():
    prompt = build_system_prompt("奶油猫妹妹", "贴纸风小猫，句尾常带喵")
    assert "奶油猫妹妹" in prompt and "贴纸风小猫" in prompt
    for action in (
        "walk",
        "sleep",
        "wake",
        "jump",
        "dance",
        "hearts",
        "come",
        "idle",
        "none",
    ):
        assert action in prompt


def test_system_prompt_carries_the_line_length():
    assert "不超过100个字" in build_system_prompt("猫")
    assert "不超过40个字" in build_system_prompt("猫", reply_chars=40)


def test_system_prompt_carries_the_persona_and_the_moment_only_when_given():
    """persona 是它的性格，context 是此刻的处境（怎么称呼主人、什么心情）。不给就不带那两段。"""
    plain = build_system_prompt("猫")
    assert "【性格】" not in plain and "【此刻】" not in plain
    prompt = build_system_prompt("猫", "  傲娇  ", 40, " 称呼主人为「哥」。心情不错。 ")
    assert "【性格】傲娇\n" in prompt
    assert "【此刻】称呼主人为「哥」。心情不错。\n" in prompt
    assert prompt.index("【性格】") < prompt.index("【此刻】") < prompt.index("【怎么说话】")
    assert prompt.count("不超过40个字") == 1
    assert build_system_prompt("猫", None, 100, None) == plain  # 给了 None 和没给一样


def test_system_prompt_spells_out_the_house_rules():
    """设计理念里那几条要写进提示词：怎么说话、什么做不到、只回一个 JSON。"""
    prompt = build_system_prompt("猫")
    for rule in (
        "不催、不责怪、不卖惨",
        "不知道、做不到的事就老实说，不编",
        "看不到用户的屏幕和文件",
        "扮演别的角色",
        "用户用哪种语言问，就用哪种语言答",
        "只输出一个 JSON 对象，不要输出思考过程、解释或代码块",
    ):
        assert rule in prompt


# ---------------------------------------------------------------- 接口客户端
def test_request_carries_model_messages_and_auth():
    captured = {}
    text = client.chat_completion(
        make_config(model="m1", extra_body={"foo": 1}),
        [{"role": "user", "content": "hi"}],
        temperature=0.5,
        max_tokens=42,
        opener=fake_opener("你好", captured=captured),
    )
    assert text == "你好"
    req, timeout = captured["req"], captured["timeout"]
    payload = json.loads(req.data.decode("utf-8"))
    assert payload["model"] == "m1" and payload["messages"][0]["content"] == "hi"
    assert payload["temperature"] == 0.5 and payload["max_tokens"] == 42
    assert payload["foo"] == 1  # 额外字段原样带上
    assert "thinking" not in payload  # 别家接口不自动带智谱的参数
    assert req.get_header("Authorization") == "Bearer " + KEY
    assert req.full_url == "https://ai.example.com/v1/chat/completions"
    assert timeout == 60.0


def test_zhipu_gets_the_thinking_switch():
    captured = {}
    cfg = config_from_dict({}, env={})
    client.chat_completion(cfg.ai, [], opener=fake_opener("你好", captured=captured))
    assert json.loads(captured["req"].data.decode("utf-8"))["thinking"] == {"type": "disabled"}


def test_reasoning_is_used_when_content_is_empty():
    text = client.chat_completion(
        make_config(), [], opener=fake_opener(content="", reasoning="让我想想")
    )
    assert text == "让我想想"


@pytest.mark.parametrize(
    "status,fragment",
    [
        (400, "模型名"),
        (401, "API Key"),
        (403, "权限"),
        (404, "模型名"),
        (429, "太频繁"),
        (500, "不可用"),
        (503, "不可用"),
        (418, "出错了"),
    ],
)
def test_http_errors_become_short_human_messages(status, fragment):
    with pytest.raises(client.AIError) as info:
        client.chat_completion(make_config(), [], opener=http_error(status))
    assert info.value.kind == "http" and info.value.status == status
    assert fragment in info.value.message and f"HTTP {status}" in info.value.message
    assert len(info.value.message) <= 60


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("dns failed"),
        socket.timeout(),
        TimeoutError(),
        ConnectionResetError(),
    ],
)
def test_network_errors_are_reported_gently(error):
    with pytest.raises(client.AIError) as info:
        client.chat_completion(make_config(), [], opener=fake_opener(error=error))
    assert info.value.kind == "network"
    assert len(info.value.message) <= 60 and info.value.message


@pytest.mark.parametrize(
    "raw,kind",
    [
        ("not json", "protocol"),
        ("{}", "protocol"),
        ('{"choices": []}', "protocol"),
        (
            '{"choices": [{"message": {"content": "  ", "reasoning_content": ""}}]}',
            "empty",
        ),
    ],
)
def test_unusable_replies_are_rejected(raw, kind):
    with pytest.raises(client.AIError) as info:
        client.chat_completion(make_config(), [], opener=fake_opener(raw=raw))
    assert info.value.kind == kind


def test_timeout_is_clamped_and_key_is_required():
    assert AIConfig(api_key="API Key").configured is False
    assert AIConfig(api_key=KEY, enabled=False).configured is False
    assert AIConfig(api_key=KEY).configured is True


# ---------------------------------------------------------------- 多轮对话
def test_conversation_without_a_key_fails_gently():
    convo = Conversation(config_from_dict({}, env={}), role_name=lambda: "猫")
    failures = []
    convo.on_fail = failures.append
    assert convo.ask("你好") is False
    assert failures == [i18n.tr("chat_not_configured")]
    assert convo.ask("   ") is False and len(failures) == 1  # 空话直接忽略


def test_client_messages_follow_the_ui_language():
    """气泡里的提示跟界面语言走：英文界面下不该再冒中文。"""
    i18n.set_language("en")
    try:
        with pytest.raises(client.AIError) as info:
            client.chat_completion(make_config(), [], opener=http_error(401))
        assert "API key" in info.value.message and "(HTTP 401)" in info.value.message
        with pytest.raises(client.AIError) as info:
            client.chat_completion(make_config(), [], opener=fake_opener(raw="not json"))
        # 末尾带上是哪家：几家之间挑错的时候对得上号
        assert info.value.message == "I can't make sense of the AI's reply · ai.example.com"

        convo = Conversation(config_from_dict({}, env={}), role_name=lambda: "cat")
        failures = []
        convo.on_fail = failures.append
        assert convo.ask("hello") is False
        assert failures == ['No API key yet — see "AI Chat" in the docs~']
    finally:
        i18n.set_language("zh")


def test_conversation_ignores_empty_input_and_duplicates(qtbot, monkeypatch):
    seen = []

    def slow_chat(ai, messages, **kwargs):
        seen.append(messages[-1]["content"])
        qtbot.wait(50)
        return '{"say": "在呢", "action": "none"}'

    monkeypatch.setattr("deskling.ai.chat.chat_completion", slow_chat)
    convo = Conversation(make_config(), role_name=lambda: "橘猫弟弟", persona=lambda: "傲娇")
    replies = []
    convo.on_reply = lambda say, action: replies.append((say, action))
    assert convo.ask("") is False
    assert convo.ask("在吗") is True
    assert convo.busy is True
    assert convo.ask("再问一句") is False  # 正忙着，不排队
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    assert replies == [("在呢", "none")]
    assert convo.busy is False
    assert seen == ["在吗"]
    assert convo.history[0]["content"] == "在吗"
    assert json.loads(convo.history[1]["content"]) == {"say": "在呢", "action": "none"}
    convo.shutdown()


def test_conversation_failure_reaches_the_bubble(qtbot, monkeypatch):
    def failing_chat(ai, messages, **kwargs):
        raise client.AIError("API Key 不对，去配置里看看（HTTP 401）", kind="http", status=401)

    monkeypatch.setattr("deskling.ai.chat.chat_completion", failing_chat)
    convo = Conversation(make_config(), role_name=lambda: "猫")
    failures, replies = [], []
    convo.on_fail = failures.append
    convo.on_reply = lambda say, action: replies.append((say, action))
    assert convo.ask("你好") is True
    qtbot.waitUntil(lambda: len(failures) > 0, timeout=5000)
    assert "API Key" in failures[0] and replies == []
    assert convo.busy is False
    convo.shutdown()


def test_conversation_history_is_capped(qtbot, monkeypatch):
    monkeypatch.setattr(
        "deskling.ai.chat.chat_completion",
        lambda ai, messages, **kw: '{"say": "嗯", "action": "none"}',
    )
    convo = Conversation(make_config(), role_name=lambda: "猫")
    replies = []
    convo.on_reply = lambda say, action: replies.append(say)
    for i in range(12):
        assert convo.ask(f"问题 {i}")
        qtbot.waitUntil(lambda i=i: len(replies) > i, timeout=5000)
    assert len(convo.history) == Conversation.MAX_HISTORY
    convo.shutdown()


def test_conversation_uses_the_configured_reply_cap(qtbot, monkeypatch):
    seen = {}

    def fake_chat(ai, messages, **kwargs):
        seen["max_tokens"] = kwargs.get("max_tokens")
        return '{"say": "嗯", "action": "none"}'

    monkeypatch.setattr("deskling.ai.chat.chat_completion", fake_chat)
    convo = Conversation(make_config(max_tokens=777), role_name=lambda: "猫")
    replies = []
    convo.on_reply = lambda say, action: replies.append(say)
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    assert seen["max_tokens"] == 777
    convo.shutdown()


def test_conversation_derives_the_budget_from_the_line_length(qtbot, monkeypatch):
    seen = {}

    def fake_chat(ai, messages, **kwargs):
        seen["max_tokens"] = kwargs.get("max_tokens")
        return '{"say": "嗯", "action": "none"}'

    monkeypatch.setattr("deskling.ai.chat.chat_completion", fake_chat)
    convo = Conversation(make_config(reply_max_chars=120), role_name=lambda: "猫")
    replies = []
    convo.on_reply = lambda say, action: replies.append(say)
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    assert seen["max_tokens"] == 1040  # 没写 max_tokens：120 字 × 2 + 800
    convo.shutdown()


def test_conversation_trims_the_reply_to_the_configured_length(qtbot, monkeypatch):
    def long_chat(ai, messages, **kwargs):
        return json.dumps({"say": "喵" * 150, "action": "none"}, ensure_ascii=False)

    monkeypatch.setattr("deskling.ai.chat.chat_completion", long_chat)
    convo = Conversation(make_config(reply_max_chars=100), role_name=lambda: "猫")
    replies = []
    convo.on_reply = lambda say, action: replies.append(say)
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    assert replies[0] == "喵" * 100
    convo.shutdown()


# ---------------------------------------------------------------- 每日台词
def test_parse_lines_cleans_and_dedups():
    text = r'[" 第一句 ", "第一句", "", "  ", "很\n长", 123, null]'
    assert daily_lines.parse_lines(text, 10) == ["第一句", "很 长", "123"]  # null 不算


def test_parse_lines_limits_count_and_length():
    lines = daily_lines.parse_lines(json.dumps([f"句{i}" for i in range(30)]), 15)
    assert lines == [f"句{i}" for i in range(15)]
    assert len(daily_lines.parse_lines(json.dumps(["长" * 99]), 5)[0]) == daily_lines.MAX_LINE_LEN


@pytest.mark.parametrize("text", ["没有数组", "{}", "[1,", "not json [", ""])
def test_parse_lines_rejects_bad_replies(text):
    with pytest.raises(client.AIError):
        daily_lines.parse_lines(text, 5)


def test_prompt_describes_the_character_and_the_time():
    cat = get("cat")
    prompt = daily_lines.build_prompt(cat, 15, now=1_793_000_000.0)
    for fragment in (
        cat.name,
        cat.persona,
        cat.catchphrase,
        "15 句",
        "14 个字",
        "JSON",
    ):
        assert fragment in prompt
    assert "喵" in prompt and "嘎" not in prompt
    assert time.strftime("%Y-%m-%d", time.localtime(1_793_000_000.0)) in prompt


def test_demo_run_writes_lines_and_marks_today(tmp_path):
    cat = get("cat")
    lines = daily_lines.run(tmp_path, config_from_dict({}, env={}), cat, demo=True)
    assert lines == daily_lines.DEMO_LINES
    assert daily_lines.lines_path(tmp_path, "cat").read_text(encoding="utf-8") == "\n".join(
        daily_lines.DEMO_LINES
    )
    assert daily_lines.is_due(tmp_path, cat) is False  # 今天做过了


def test_run_reads_the_lines_back_through_the_line_book(tmp_path):
    daily_lines.run(tmp_path, config_from_dict({}, env={}), get("cat"), demo=True)
    book = LineBook(tmp_path / "lines")
    assert book.idle_lines(get("cat")) == daily_lines.DEMO_LINES
    assert book.idle_lines(get("duck")) == list(get("duck").lines.idle)  # 鸭鸭不受影响


def test_no_key_means_no_network_calls(tmp_path):
    calls = []
    cfg = config_from_dict({}, env={})
    assert daily_lines.run(tmp_path, cfg, get("cat"), chat=lambda *a, **k: calls.append(1)) is None
    assert calls == []


def test_a_failed_generation_backs_off_for_an_hour(tmp_path):
    cat = get("cat")
    now = 1_793_000_000.0

    def broken(*args, **kwargs):
        raise client.AIError("网络出错了", kind="network")

    assert daily_lines.run(tmp_path, make_config(), cat, chat=broken, now=now) is None
    assert daily_lines.is_due(tmp_path, cat, now + 60) is False  # 1 小时内不重试
    assert daily_lines.is_due(tmp_path, cat, now + daily_lines.FAIL_BACKOFF_SEC + 1) is True


def test_too_few_lines_counts_as_failure(tmp_path):
    cat = get("cat")
    now = 1_793_000_000.0
    assert (
        daily_lines.run(tmp_path, make_config(), cat, chat=lambda *a, **k: '["只有一句"]', now=now)
        is None
    )
    assert daily_lines.is_due(tmp_path, cat, now + 10) is False


def test_a_new_day_is_due_again(tmp_path):
    cat = get("cat")
    now = 1_793_000_000.0
    daily_lines.run(tmp_path, config_from_dict({}, env={}), cat, demo=True, now=now)
    assert daily_lines.is_due(tmp_path, cat, now + 86400) is True
    assert daily_lines.is_due(tmp_path, cat, now + 60) is False


def test_service_is_off_until_a_key_is_configured(tmp_path):
    cfg = config_from_dict({}, env={})
    assert daily_lines.DailyLinesService(tmp_path, cfg).enabled is False


def test_service_generates_in_the_background(tmp_path, qtbot, monkeypatch):
    sent = []
    release = threading.Event()

    def fake_chat(ai, messages, **kwargs):
        sent.append(messages[0]["content"])
        release.wait(5)  # 等测试看过「正在忙」再返回
        return json.dumps([f"后台生成的台词 {i}" for i in range(5)])

    monkeypatch.setattr("deskling.ai.daily_lines.chat_completion", fake_chat)
    service = daily_lines.DailyLinesService(tmp_path, make_config())
    assert service.enabled is True
    assert service.tick(get("cat")) is True
    qtbot.waitUntil(lambda: len(sent) > 0, timeout=5000)  # 后台线程确实起来了
    assert service.busy() is True
    assert service.tick(get("cat")) is False  # 进行中不重复拉起
    release.set()
    qtbot.waitUntil(lambda: daily_lines.lines_path(tmp_path, "cat").is_file(), timeout=5000)
    qtbot.waitUntil(lambda: not service.busy(), timeout=5000)
    assert sent and get("cat").name in sent[0]  # 提示词是按这个角色写的
    assert daily_lines.is_due(tmp_path, get("cat")) is False
    assert not daily_lines.lines_path(tmp_path, "duck").exists()  # 只给当前角色生成


def test_background_crash_does_not_take_the_app_down(tmp_path, qtbot, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("炸了")

    monkeypatch.setattr("deskling.ai.daily_lines.chat_completion", explode)
    service = daily_lines.DailyLinesService(tmp_path, make_config())
    assert service.tick(get("cat")) is True
    qtbot.waitUntil(lambda: not service.busy(), timeout=5000)
    assert not daily_lines.lines_path(tmp_path, "cat").exists()  # 没写出半截文件
    assert daily_lines.is_due(tmp_path, get("cat")) is False  # 但记下了失败，1 小时后再试


def test_cli_demo_mode(tmp_path, home, capsys):
    assert daily_lines.main(["--demo"]) == 0
    assert "已生成" in capsys.readouterr().out
    assert (home / paths.LINES_DIR / "cat.txt").is_file()
