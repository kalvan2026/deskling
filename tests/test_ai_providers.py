"""每一家服务商预设走的都是同一个客户端。

对预设里的每一家至少看这几样：地址和模型来自预设、请求体带 model / messages、
该带 Authorization 的时候带、本地模型没填 Key 时不带、智谱带 thinking 而别家不带、
401 和「本地连不上」各是哪一句。全部用假的 opener 截住请求，不联网，也不读配置文件。

词条：新加的那几句（本地模型、测试连接、是哪家的名字）还在合并片段里，这里先拿替身顶上，
合并前后断言都成立；已有的词条用语言方案里的原文。
"""

import http.client
import io
import json
import logging
import socket
import urllib.error
from urllib.parse import urlsplit

import pytest

from deskling.ai import client, providers
from deskling.core import i18n
from deskling.core.config import DEFAULT_MODEL, AIConfig, config_from_dict

KEY = "sk-fake-key-for-test-0000"
PLACEHOLDER_KEYS = ("", "sk-xxxx", "在这里填你的 Key", None)

PRESETS = providers.PROVIDERS
PRESET_IDS = [p.id for p in PRESETS]
REMOTE = [p for p in PRESETS if not p.local]
LOCAL = [p for p in PRESETS if p.local]

# 合并片段 build/tmp/ai/i18n.json 里新词条的替身（ai_http_401 的原文也改了，一并顶上）
STAND_INS = {
    "zh": {
        "ai_http_401": "Key 不对，看看是不是这家的",
        "ai_http_402": "余额不足了",
        "ai_local_unreachable": "本地模型没连上",
        "ai_local_model_missing": "模型在本地服务上没找到",
        "ai_local_timeout": "本地模型等太久",
        "ai_local_401_key": "本地服务不认这个 Key",
        "ai_local_401_need": "本地服务要 Key",
        "ai_bad_url": "接口地址不像网址",
        "ai_provider_zhipu": "智谱",
        "ai_provider_deepseek": "DeepSeek",
        "ai_provider_moonshot": "月之暗面",
        "ai_provider_qwen": "通义千问",
        "ai_provider_openai": "OpenAI",
        "ai_provider_ollama": "Ollama",
        "ai_provider_lmstudio": "LM Studio",
        "ai_test_ok": "连上了：{model}，{ms} 毫秒",
        "ai_test_ok_at": "{model}（{where}）",
        "ai_test_no_model": "没填模型",
    },
    "en": {
        "ai_http_401": "Wrong API key for this provider",
        "ai_http_402": "Out of credit",
        "ai_local_unreachable": "No local model",
        "ai_local_model_missing": "Model not found on the local server",
        "ai_local_timeout": "Local model too slow",
        "ai_local_401_key": "Local server rejected this key",
        "ai_local_401_need": "Local server wants an API key",
        "ai_bad_url": "Endpoint doesn't look like a URL",
        "ai_provider_zhipu": "Zhipu",
        "ai_provider_deepseek": "DeepSeek",
        "ai_provider_moonshot": "Moonshot",
        "ai_provider_qwen": "Qwen",
        "ai_provider_openai": "OpenAI",
        "ai_provider_ollama": "Ollama",
        "ai_provider_lmstudio": "LM Studio",
        "ai_test_ok": "Connected: {model} in {ms} ms",
        "ai_test_ok_at": "{model} ({where})",
        "ai_test_no_model": "no model set",
    },
}


@pytest.fixture(autouse=True)
def stand_in_words(monkeypatch):
    i18n.tr("ai_http_error")  # 先把语言方案读进来
    for lang, catalog in STAND_INS.items():
        for key, text in catalog.items():
            monkeypatch.setitem(i18n._catalogs[lang], key, text)


def config_for(provider_id, **overrides):
    """选一家预设的配置；再给地址和模型就听你的。不读任何文件。"""
    spec = {"provider": provider_id, "api_key": KEY}
    spec.update(overrides)
    return config_from_dict({"ai": spec}, env={}).ai


def custom(base_url, **overrides):
    return config_for("custom", api_base=base_url, **overrides)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(content="你好", *, raw=None, status=200, error=None, body=None, captured=None):
    """替代 urllib.request.urlopen：截住请求，按给定的内容应答或者抛错。"""
    if body is None:
        body = (
            raw
            if raw is not None
            else json.dumps(
                {"choices": [{"message": {"content": content, "reasoning_content": None}}]}
            )
        )
    data = body.encode("utf-8") if isinstance(body, str) else body

    def opener(req, timeout):
        if captured is not None:
            captured["req"], captured["timeout"] = req, timeout
        if error is not None:
            raise error
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "Boom", {}, io.BytesIO(data))
        return FakeResponse(data)

    return opener


def http_error(status, body=None):
    return fake_opener(status=status, body=body)


def failure(ai, opener):
    """发一轮，把它抛出来的 AIError 交回去。"""
    with pytest.raises(client.AIError) as info:
        client.chat_completion(ai, [], opener=opener)
    return info.value


def payload_of(req):
    return json.loads(req.data.decode("utf-8"))


def http_msg(hint, code):
    """已有的那条词条：{hint}（HTTP {code}）。"""
    return i18n.tr("ai_http_error", hint=hint, code=code)


def name_of(preset):
    return STAND_INS["zh"]["ai_provider_" + preset.id]


# ---------------------------------------------------------------- 地址、模型、鉴权
@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_address_and_model_come_from_the_preset(preset):
    captured = {}
    text = client.chat_completion(
        config_for(preset.id),
        [{"role": "user", "content": "你好"}],
        opener=fake_opener(captured=captured),
    )
    assert text == "你好"
    req = captured["req"]
    payload = payload_of(req)
    assert req.full_url == preset.base_url
    assert payload["model"] == (
        preset.model or DEFAULT_MODEL
    )  # LM Studio 不带默认模型，用通用的那个
    assert payload["messages"] == [{"role": "user", "content": "你好"}]
    assert req.get_header("Content-type") == "application/json"
    assert captured["timeout"] == 60.0


@pytest.mark.parametrize("preset", REMOTE, ids=[p.id for p in REMOTE])
def test_remote_services_always_get_the_key(preset):
    captured = {}
    client.chat_completion(config_for(preset.id), [], opener=fake_opener(captured=captured))
    assert captured["req"].get_header("Authorization") == "Bearer " + KEY


@pytest.mark.parametrize("preset", LOCAL, ids=[p.id for p in LOCAL])
@pytest.mark.parametrize("empty_key", PLACEHOLDER_KEYS)
def test_local_models_do_not_get_an_empty_or_placeholder_key(preset, empty_key):
    captured = {}
    ai = config_for(preset.id, api_key=empty_key)
    assert ai.configured, "本地模型不用 Key 也算配好了"
    client.chat_completion(ai, [], opener=fake_opener(captured=captured))
    assert captured["req"].get_header("Authorization") is None


@pytest.mark.parametrize("preset", LOCAL, ids=[p.id for p in LOCAL])
def test_a_real_key_still_goes_to_a_local_model(preset):
    captured = {}
    client.chat_completion(config_for(preset.id), [], opener=fake_opener(captured=captured))
    assert captured["req"].get_header("Authorization") == "Bearer " + KEY


def test_a_remote_service_never_skips_the_key_even_if_it_is_a_placeholder():
    captured = {}
    ai = custom("https://api.example.com/v1/chat/completions", api_key="sk-xxxx")
    assert ai.configured is False
    client.chat_completion(
        ai, [], opener=fake_opener(captured=captured)
    )  # 客户端自己不拦，调用方看 configured
    assert captured["req"].get_header("Authorization") == "Bearer sk-xxxx"


# ---------------------------------------------------------------- 只对某家有意义的字段
@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_the_thinking_switch_only_goes_to_zhipu(preset):
    captured = {}
    client.chat_completion(config_for(preset.id), [], opener=fake_opener(captured=captured))
    payload = payload_of(captured["req"])
    if preset.id == "zhipu":
        assert payload["thinking"] == {"type": "disabled"}
    else:
        assert "thinking" not in payload


@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_other_extra_fields_are_sent_to_every_provider(preset):
    captured = {}
    ai = config_for(preset.id, extra_body={"top_k": 5})
    client.chat_completion(ai, [], opener=fake_opener(captured=captured))
    assert payload_of(captured["req"])["top_k"] == 5


def test_the_thinking_switch_is_dropped_when_the_address_points_somewhere_else():
    """环境变量把地址改到别家：配置里已经算好的 thinking 不能跟着发过去。"""
    ai = config_from_dict(
        {"ai": {"provider": "zhipu", "api_key": KEY}},
        env={"DESKLING_API_BASE": providers.provider_by_id("deepseek").base_url},
    ).ai
    assert ai.extra_body == {"thinking": {"type": "disabled"}}  # 配置是按改之前的地址算的
    captured = {}
    client.chat_completion(ai, [], opener=fake_opener(captured=captured))
    assert "thinking" not in payload_of(captured["req"])


def test_the_thinking_switch_stays_for_a_subdomain_of_the_same_vendor():
    ai = custom(
        "https://eu.bigmodel.cn/api/paas/v4/chat/completions",
        extra_body={"thinking": {"type": "disabled"}},
    )
    assert client.extra_body_for(ai) == {"thinking": {"type": "disabled"}}
    look_alike = custom(
        "https://bigmodel.cn.example.com/v1/chat/completions",
        extra_body={"thinking": {"type": "disabled"}, "top_p": 0.9},
    )
    assert client.extra_body_for(look_alike) == {"top_p": 0.9}


def test_extra_body_copies_rather_than_mutates_the_config():
    ai = custom(
        "http://127.0.0.1:11434/v1/chat/completions", extra_body={"thinking": {"type": "disabled"}}
    )
    client.extra_body_for(ai)
    assert ai.extra_body == {"thinking": {"type": "disabled"}}


# ---------------------------------------------------------------- 错误：末尾带上是哪家
@pytest.mark.parametrize("preset", REMOTE, ids=[p.id for p in REMOTE])
def test_a_wrong_key_names_the_service_that_rejected_it(preset):
    err = failure(config_for(preset.id), http_error(401))
    assert (err.kind, err.status) == ("http", 401)
    assert err.message == http_msg(STAND_INS["zh"]["ai_http_401"], 401) + " · " + name_of(preset)


@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_other_http_statuses_keep_their_words_and_name_the_service(preset):
    for status, hint in (
        (403, i18n.tr("ai_http_403")),
        (429, i18n.tr("ai_http_429")),
        (413, i18n.tr("ai_http_413")),
        (418, i18n.tr("ai_server_error")),
    ):
        err = failure(config_for(preset.id), http_error(status))
        assert err.message == http_msg(hint, status) + " · " + name_of(preset), status


@pytest.mark.parametrize("preset", REMOTE, ids=[p.id for p in REMOTE])
def test_out_of_credit_has_its_own_message(preset):
    err = failure(config_for(preset.id), http_error(402))
    assert err.status == 402
    assert err.message == http_msg(STAND_INS["zh"]["ai_http_402"], 402) + " · " + name_of(preset)


@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_connection_failures_name_the_service(preset):
    err = failure(config_for(preset.id), fake_opener(error=ConnectionRefusedError()))
    assert err.kind == "network"
    expected = (
        STAND_INS["zh"]["ai_local_unreachable"]
        if preset.local
        else i18n.tr("ai_network_error", reason="connection refused")
    )
    assert err.message == expected + " · " + name_of(preset)


@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_timeouts_are_reported_gently_for_every_service(preset):
    for error in (
        socket.timeout(),
        TimeoutError(),
        urllib.error.URLError(socket.timeout("timed out")),
    ):
        err = failure(config_for(preset.id), fake_opener(error=error))
        expected = STAND_INS["zh"]["ai_local_timeout"] if preset.local else i18n.tr("ai_timeout")
        assert (err.kind, err.message) == ("network", expected + " · " + name_of(preset))


@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_an_unreadable_or_empty_reply_also_names_the_service(preset):
    for raw, kind in (
        ("not json", "protocol"),
        ('{"choices": [{"message": {"content": ""}}]}', "empty"),
    ):
        err = failure(config_for(preset.id), fake_opener(raw=raw))
        hint = i18n.tr("ai_bad_reply" if kind == "protocol" else "ai_empty_reply")
        assert (err.kind, err.message) == (kind, hint + " · " + name_of(preset)), kind


@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 408, 413, 429, 418, 500, 502, 503])
def test_every_http_error_fits_the_bubble(preset, status):
    err = failure(config_for(preset.id), http_error(status))
    assert 0 < len(err.message) <= client.MAX_MESSAGE_CHARS
    assert f"HTTP {status}" in err.message


def test_messages_stay_short_in_english_too():
    i18n.set_language("en")
    try:
        for ai in (config_for(preset.id) for preset in PRESETS):
            for opener in (
                http_error(400),
                http_error(401),
                http_error(402),
                http_error(403),
                http_error(404),
                http_error(429),
                http_error(500),
                http_error(418),
                fake_opener(error=ConnectionRefusedError()),
                fake_opener(error=socket.timeout()),
                fake_opener(raw="not json"),
                fake_opener(raw='{"choices": [{"message": {"content": ""}}]}'),
            ):
                err = failure(ai, opener)
                assert 0 < len(err.message) <= client.MAX_MESSAGE_CHARS, err.message
        assert failure(config_for("deepseek"), http_error(401)).message == (
            "Wrong API key for this provider (HTTP 401) · DeepSeek"
        )
        assert failure(
            config_for("ollama"), fake_opener(error=ConnectionRefusedError())
        ).message == ("No local model · Ollama")
    finally:
        i18n.set_language("zh")


def test_a_long_host_is_cut_to_a_short_label():
    ai = custom(
        "https://some-very-long-internal-proxy-hostname.example.internal/v1/chat/completions"
    )
    err = failure(ai, http_error(429))
    assert err.message == http_msg(i18n.tr("ai_http_429"), 429) + " · some-very-long-internal…"


def test_when_it_will_not_fit_the_host_is_trimmed_and_the_hint_is_left_alone():
    i18n.set_language("en")
    try:
        ai = custom(
            "https://some-very-long-internal-proxy-hostname.example.internal/v1/chat/completions"
        )
        err = failure(ai, fake_opener(error=socket.timeout()))
        assert err.message == "No reply for too long — the network is shaky · some-very-lo…"
        # 连六个字符都挤不下的时候，宁可不说是哪家，也不动提示本身
        assert client._compose("x" * 58, "api.example.com") == "x" * 58
    finally:
        i18n.set_language("zh")


def test_http_error_still_works_without_a_config():
    err = client.http_error(500)
    assert (err.kind, err.status) == ("http", 500)
    assert err.message == http_msg(i18n.tr("ai_server_busy"), 500)


# ---------------------------------------------------------------- 本地模型的专属说法
@pytest.mark.parametrize("preset", LOCAL, ids=[p.id for p in LOCAL])
def test_a_missing_model_on_a_local_server_gets_its_own_message(preset):
    err = failure(config_for(preset.id), http_error(404))
    assert err.status == 404
    assert err.message == http_msg(
        STAND_INS["zh"]["ai_local_model_missing"], 404
    ) + " · " + name_of(preset)
    # 网上的服务回 404 还是老说法：分不清是地址还是模型名
    assert failure(config_for("deepseek"), http_error(404)).message == (
        http_msg(i18n.tr("ai_http_404"), 404) + " · DeepSeek"
    )


@pytest.mark.parametrize("preset", LOCAL, ids=[p.id for p in LOCAL])
def test_a_401_from_a_local_server_depends_on_whether_a_key_was_sent(preset):
    with_key = failure(config_for(preset.id), http_error(401))
    without_key = failure(config_for(preset.id, api_key=""), http_error(401))
    assert with_key.message == http_msg(STAND_INS["zh"]["ai_local_401_key"], 401) + " · " + name_of(
        preset
    )
    assert without_key.message == http_msg(
        STAND_INS["zh"]["ai_local_401_need"], 401
    ) + " · " + name_of(preset)
    # 403 没带 Key 也是同一个意思
    forbidden = failure(config_for(preset.id, api_key=""), http_error(403))
    assert forbidden.message == http_msg(
        STAND_INS["zh"]["ai_local_401_need"], 403
    ) + " · " + name_of(preset)


def test_a_port_running_something_else_counts_as_not_reachable():
    err = failure(config_for("ollama"), fake_opener(error=http.client.BadStatusLine("SSH-2.0")))
    assert (err.kind, err.message) == ("network", "本地模型没连上 · Ollama")
    remote = failure(
        config_for("ollama", api_base="https://api.example.com/v1"),
        fake_opener(error=http.client.BadStatusLine("SSH-2.0")),
    )
    assert (
        remote.message == i18n.tr("ai_network_error", reason="bad response") + " · api.example.com"
    )


def test_network_errors_say_what_happened_without_technical_noise():
    cases = {
        socket.gaierror(8, "nodename nor servname provided, or not known"): "DNS",
        ConnectionResetError(): "connection reset",
        urllib.error.URLError("dns failed"): "dns failed",
        urllib.error.URLError(
            ConnectionRefusedError(61, "Connection refused")
        ): "connection refused",
    }
    for error, reason in cases.items():
        err = failure(config_for("deepseek"), fake_opener(error=error))
        assert err.message == i18n.tr("ai_network_error", reason=reason) + " · DeepSeek", error


def test_an_address_that_is_not_a_url_gets_its_own_message():
    for base in (
        "不是网址",
        "http://[::1:11434/v1/chat/completions",
    ):
        assert failure(custom(base), fake_opener()).message == STAND_INS["zh"]["ai_bad_url"], base
    assert failure(AIConfig(api_base=""), fake_opener()).message == STAND_INS["zh"]["ai_bad_url"]


# ---------------------------------------------------------------- 自定义地址：用主机名
def test_a_custom_address_is_named_by_its_host():
    assert (
        client.where_label(custom("https://proxy.example.com/v1/chat/completions"))
        == "proxy.example.com"
    )
    assert client.where_label(custom("https://proxy.example.com:8443/v1/chat/completions")) == (
        "proxy.example.com:8443"
    )
    assert (
        client.where_label(custom("http://127.0.0.1:8080/v1/chat/completions")) == "127.0.0.1:8080"
    )
    assert client.where_label(custom("http://[::1]:11434/v1/chat/completions")) == "[::1]:11434"


def test_the_host_label_never_shows_the_password_or_the_query():
    ai = custom(
        "https://fake-user:fake-password@proxy.example.com/v1/chat/completions?token=fake-token"
    )
    assert client.where_label(ai) == "proxy.example.com"
    err = failure(ai, http_error(401))
    assert "fake-password" not in err.message and "fake-token" not in err.message
    assert err.message.endswith(" · proxy.example.com")


def test_logs_never_contain_the_key_or_the_password(caplog):
    caplog.set_level(logging.WARNING, logger="deskling.ai.client")
    ai = custom(
        "https://fake-user:fake-password@proxy.example.com/v1/chat/completions?token=fake-token"
    )
    body = json.dumps({"error": {"message": "Incorrect API key provided: " + KEY}})
    failure(ai, http_error(401, body))
    failure(ai, fake_opener(error=ConnectionRefusedError()))
    written = "\n".join(record.getMessage() for record in caplog.records)
    assert "HTTP 401" in written and KEY in body  # 报错正文里确实带着 Key……
    assert KEY not in written  # ……日志里没有
    assert "fake-password" not in written and "fake-token" not in written
    assert "proxy.example.com/v1/chat/completions" in written  # 地址本身还认得出来


# ---------------------------------------------------------------- 测试连接
@pytest.mark.parametrize("preset", PRESETS, ids=PRESET_IDS)
def test_connection_sends_a_tiny_ping_and_says_what_it_talked_to(preset):
    captured = {}
    ai = config_for(preset.id)
    result = client.test_connection(ai, opener=fake_opener(captured=captured))
    payload = payload_of(captured["req"])
    assert payload["messages"] == [{"role": "user", "content": client.PING_MESSAGE}]
    assert payload["model"] == ai.model
    assert payload["max_tokens"] == client.PING_MAX_TOKENS and payload["temperature"] == 0
    assert captured["req"].get_header("Authorization") == "Bearer " + KEY
    assert result.startswith("连上了：" + ai.model + "（" + name_of(preset) + "），")
    assert result.endswith("毫秒")


def test_connection_does_not_show_what_the_model_said():
    result = client.test_connection(config_for("deepseek"), opener=fake_opener(content="悄悄话"))
    assert "悄悄话" not in result


def test_connection_fails_with_the_same_words_as_the_chat():
    with pytest.raises(client.AIError) as info:
        client.test_connection(config_for("deepseek"), opener=http_error(401))
    assert info.value.message == failure(config_for("deepseek"), http_error(401)).message


def test_connection_counts_an_empty_or_unreadable_reply_as_reachable():
    for raw in ('{"choices": [{"message": {"content": ""}}]}', "not json"):
        result = client.test_connection(config_for("ollama"), opener=fake_opener(raw=raw))
        assert result.startswith("连上了："), raw


def test_connection_works_for_a_local_model_with_no_key_and_ignores_the_switch():
    captured = {}
    ai = config_for("ollama", api_key="", enabled=False)
    assert ai.configured is False
    result = client.test_connection(ai, opener=fake_opener(captured=captured))
    assert captured["req"].get_header("Authorization") is None
    assert result.startswith("连上了：qwen2.5:3b（Ollama），")


def test_connection_names_the_host_when_no_model_is_set():
    ai = AIConfig(model="", api_base="http://127.0.0.1:8080/v1/chat/completions")
    result = client.test_connection(ai, opener=fake_opener())
    assert result.startswith("连上了：没填模型（127.0.0.1:8080），") and result.endswith("毫秒")


def test_connection_of_a_custom_remote_address_names_the_host():
    ai = custom("https://proxy.example.com/v1/chat/completions")
    assert client.test_connection(ai, opener=fake_opener()).startswith(
        "连上了：glm-4-flash（proxy.example.com），"
    )


def test_connection_can_take_the_whole_config():
    config = config_from_dict({"ai": {"provider": "deepseek", "api_key": KEY}}, env={})
    assert client.test_connection(config, opener=fake_opener()).startswith("连上了：")


def test_connection_result_reads_well_in_english():
    i18n.set_language("en")
    try:
        result = client.test_connection(config_for("deepseek"), opener=fake_opener())
        assert result.startswith("Connected: deepseek-chat (DeepSeek) in ") and result.endswith(
            " ms"
        )
    finally:
        i18n.set_language("zh")


def test_the_whole_provider_table_is_covered():
    """预设表里加一家，上面的用例自动跟上；显示名那一条词条也得跟着加。"""
    for preset in PRESETS:
        assert "ai_provider_" + preset.id in STAND_INS["zh"]
        assert "ai_provider_" + preset.id in STAND_INS["en"]
    assert set(PRESET_IDS) == {
        "zhipu",
        "deepseek",
        "moonshot",
        "qwen",
        "openai",
        "ollama",
        "lmstudio",
    }


def test_preset_urls_are_https_unless_they_are_local():
    for preset in PRESETS:
        parts = urlsplit(preset.base_url)
        assert parts.scheme == ("http" if preset.local else "https"), preset.id
