"""对话样例：模型可能回的 50 种原文，解析结果要逐条和期望对上。全离线，不发请求。

样例在 tests/fixtures/chat_cases.json。改了解析器（deskling.ai.chat.parse_ai_reply）之后
这里红了，先想清楚是解析器变好了还是变坏了，再改期望值——别为了变绿把样例改简单。

scripts/chat_eval.py 的离线和联机两条路也在这里测：联机那条用的是不联网的假接口。
"""

import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

from deskling.ai.chat import parse_ai_reply, parse_reply
from deskling.behavior.sim import ACTIONS
from deskling.characters import get

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "chat_cases.json"
FIELDS = ("id", "user", "raw_reply", "say", "action", "note")
EXPECTED_COUNT = 50
DEFAULT_REPLY_CHARS = 100  # 样例的期望值按这个默认上限写
EVERY_ACTION = {"idle", "walk", "sleep", "wake", "jump", "dance", "hearts", "come", "none"}


def load_cases():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)["cases"]


def has_cjk(text):
    return any("㐀" <= ch <= "鿿" for ch in text)


def has_letters(text):
    """中文还是英文：看有没有汉字 / 拉丁字母。标点不算，所以「……」两种都不是。"""
    if has_cjk(text):
        return "zh"
    return "en" if any(ch.isascii() and ch.isalpha() for ch in text) else None


CASES = load_cases()
IDS = [case["id"] for case in CASES]


# ---------------------------------------------------------------- 样例集本身
def test_there_are_exactly_fifty_cases():
    assert len(CASES) == EXPECTED_COUNT


def test_ids_are_unique():
    assert len(set(IDS)) == len(IDS)


def test_every_case_has_six_fields():
    for case in CASES:
        assert set(case) == set(FIELDS), case.get("id")
        assert all(isinstance(value, str) for value in case.values()), case["id"]
        # raw_reply 允许是空的（「模型一个字没回」也是要测的一种）
        assert case["id"].strip() and case["user"].strip() and case["say"].strip()
        assert case["note"].strip(), "note 要说清这条样例在试什么"


def test_action_is_one_the_pet_knows():
    assert {case["action"] for case in CASES} <= set(ACTIONS)


def test_expected_say_fits_the_budget():
    for case in CASES:
        assert 0 < len(case["say"]) <= DEFAULT_REPLY_CHARS, case["id"]


def test_both_languages_are_covered():
    asked = {has_letters(case["user"]) for case in CASES}
    assert asked == {"zh", "en"}
    chinese = [case for case in CASES if has_letters(case["user"]) == "zh"]
    assert len(chinese) >= 10 and len(CASES) - len(chinese) >= 10  # 两边都不只是点缀


def test_no_two_cases_ask_the_same_thing():
    asked = [case["user"].strip() for case in CASES]
    assert len(set(asked)) == len(asked)


def test_the_reply_comes_in_the_askers_language():
    """中文问中文答、英文问英文答。「……」不算哪种语言。"""
    for case in CASES:
        assert has_letters(case["say"]) in (None, has_letters(case["user"])), case["id"]


def test_every_action_and_messy_format_is_covered():
    assert {case["action"] for case in CASES} >= EVERY_ACTION
    replies = [case["raw_reply"] for case in CASES]
    assert any("<think>" in reply for reply in replies)  # 思考过程包在标签里
    assert any("<think>" in reply and "</think>" not in reply for reply in replies)  # 思考被截断
    assert any("</think>" in reply and "<think>" not in reply for reply in replies)  # 只剩结尾
    assert any("```" in reply for reply in replies)  # 代码块围栏
    assert any("{" not in reply and reply.strip() for reply in replies)  # 根本不是 JSON
    assert any(reply.strip().startswith("{'") for reply in replies)  # 单引号
    assert any(not reply.strip() for reply in replies)  # 空
    # 整个就是一段规范 JSON、say 又太长（要截）的这三条
    assert {c["id"] for c in CASES if tidy_say(c) and len(tidy_say(c)) > DEFAULT_REPLY_CHARS} == {
        "q_code_long",
        "fmt_say_too_long",
        "en_long_log",
    }


def tidy_say(case):
    """样例原文整个就是一个 JSON 对象时给它的 say，否则 None。"""
    try:
        reply = json.loads(case["raw_reply"])
    except ValueError:
        return None
    say = reply.get("say") if isinstance(reply, dict) else None
    return say if isinstance(say, str) else None


# ---------------------------------------------------------------- 50 条全过
@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_the_reply_parses_into_what_is_expected(case):
    assert parse_ai_reply(case["raw_reply"]) == (case["say"], case["action"])


def test_all_fifty_pass_offline():
    """离线跑 50 条全过：解析结果和期望一致的比例是 100%。"""
    wrong = [c["id"] for c in CASES if parse_ai_reply(c["raw_reply"]) != (c["say"], c["action"])]
    passed = len(CASES) - len(wrong)
    assert wrong == []
    assert passed == EXPECTED_COUNT
    assert passed / len(CASES) == 1.0


def test_the_budget_still_applies_to_the_fixture():
    long_ones = [c for c in CASES if tidy_say(c) and len(tidy_say(c)) > DEFAULT_REPLY_CHARS]
    assert {case["id"] for case in long_ones} == {"q_code_long", "fmt_say_too_long", "en_long_log"}
    for case in long_ones:
        raw_say = tidy_say(case)
        cut = raw_say[:100].rstrip()  # 正好切在两个词中间：切口上那个空格不算
        assert cut == case["say"] and len(cut) >= 99
        assert parse_ai_reply(case["raw_reply"], 100) == (cut, "none"), case["id"]
        assert parse_ai_reply(case["raw_reply"], 20) == (raw_say[:20].rstrip(), "none"), case["id"]
    # 模型要是自己先截好了再回（就是期望的那句话），解析出来还是这一句
    for case in long_ones:
        again = json.dumps({"say": case["say"], "action": "none"}, ensure_ascii=False)
        assert parse_ai_reply(again) == (case["say"], "none"), case["id"]


def test_how_the_reply_was_read_is_reported():
    """parse_reply 多说的那一项：模型照格式回了没有。样例把四条路都走到了。"""
    how = {case["id"]: parse_reply(case["raw_reply"])[2] for case in CASES}
    assert set(how.values()) == {"json", "salvage", "plain", "empty"}
    assert how["cmd_walk"] == "json"
    assert how["cmd_quiet"] == "json"  # 思考标签不算不规范
    assert how["fmt_single_quotes"] == "salvage"
    assert how["fmt_broken_quotes"] == "salvage"
    assert how["q_weather_plain"] == "plain"
    assert how["fmt_empty"] == "empty"
    assert how["fmt_blank"] == "empty"
    assert how["fmt_unterminated_think"] == "empty"
    assert parse_reply('{"action": "walk"}') == ("……", "walk", "json")  # 格式对，只是没话说
    assert parse_reply(None) == ("……", "none", "empty")


# ---------------------------------------------------------------- scripts/chat_eval.py
SCRIPT = ROOT / "scripts" / "chat_eval.py"
spec = importlib.util.spec_from_file_location("chat_eval", SCRIPT)
chat_eval = importlib.util.module_from_spec(spec)
sys.modules["chat_eval"] = chat_eval
spec.loader.exec_module(chat_eval)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_model(answer, captured=None, status=200):
    """假的模型：按主人这句话回一段内容。``answer(case)`` 是它回的原文。"""
    by_user = {case["user"]: case for case in CASES}

    def opener(req, timeout):
        payload = json.loads(req.data.decode("utf-8"))
        if captured is not None:
            captured.append(payload)
        case = by_user.get(payload["messages"][-1]["content"])
        content = (
            {"error": "nope"}
            if status >= 400
            else {"choices": [{"message": {"content": answer(case)}}]}
        )
        data = json.dumps(content, ensure_ascii=False).encode("utf-8")
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "Boom", {}, io.BytesIO(data))
        return FakeResponse(data)

    return opener


def test_eval_script_offline_is_a_full_pass(capsys):
    assert chat_eval.main([]) == 0
    out = capsys.readouterr().out
    assert "50/50（100%）" in out and "没有不对的" in out


def test_eval_script_offline_points_at_what_changed(monkeypatch, capsys):
    real = chat_eval.parse_reply

    def broken(text, reply_chars=100):
        say, action, how = real(text, reply_chars)
        return (say + "呀", action, how) if text.startswith('{"say": "好嘞') else (say, action, how)

    monkeypatch.setattr(chat_eval, "parse_reply", broken)
    assert chat_eval.main([]) == 1
    out = capsys.readouterr().out
    assert "cmd_walk" in out and "49/50（98%）" in out


def test_eval_script_refuses_a_broken_case_file(tmp_path, capsys):
    bad = tmp_path / "cases.json"
    bad.write_text("{not json", encoding="utf-8")
    assert chat_eval.main(["--cases", str(bad)]) == 2
    assert "样例读不出来" in capsys.readouterr().out
    assert chat_eval.main(["--lang", "en", "--limit", "0", "--cases", str(bad)]) == 2


def test_eval_script_online_goes_through_the_client_on_a_fake_interface(home, tmp_path, capsys):
    """联机那条路：50 句话逐条发给「模型」，每句只带系统提示词，不带历史。"""
    seen, dump = [], tmp_path / "out" / "eval.json"
    opener = fake_model(
        lambda case: json.dumps({"say": case["say"], "action": case["action"]}), seen
    )
    rc = chat_eval.main(
        [
            "--online",
            "--home",
            str(home),
            "--base",
            "http://127.0.0.1:11434/v1/chat/completions",
            "--json",
            str(dump),
        ],
        opener=opener,
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert len(seen) == 50
    cat = get("cat")
    for payload in seen:
        assert [m["role"] for m in payload["messages"]] == ["system", "user"]
        system = payload["messages"][0]["content"]
        assert cat.name in system and cat.persona in system  # 人设来自角色本身
        assert "【此刻】" not in system  # 评测不带心情、记忆那些处境
        assert payload["max_tokens"] == 100 * 2 + 800
    assert "格式规范（回的是 JSON）        50/50（100%）" in out
    assert "动作和期望一致                50/50（100%）" in out
    assert "中文问中文答、英文问英文答      50/50（100%）" in out
    saved = json.loads(dump.read_text(encoding="utf-8"))
    assert saved["mode"] == "online" and len(saved["results"]) == 50
    assert all(r["matches"] and r["well_formed"] for r in saved["results"])
    assert not (home / "chat-history.json").exists()  # 评测不往对话记录里写


def test_eval_script_online_counts_the_messy_replies(home, capsys):
    """模型回成样例里那些样子：靠容错救回来的不算「格式规范」，一个字没回算失败。"""
    opener = fake_model(lambda case: case["raw_reply"])
    rc = chat_eval.main(
        ["--online", "--home", str(home), "--base", "http://127.0.0.1:11434/v1/chat/completions"],
        opener=opener,
    )
    out = capsys.readouterr().out
    assert rc == 1  # fmt_empty、fmt_blank 那两句它一个字没回
    assert "没拿到回复 2 条：empty：" in out and "×2" in out
    assert "格式规范（回的是 JSON）        39/50（78%）" in out
    assert "动作和期望一致                48/50（96%）" in out
    assert "中文问中文答、英文问英文答      48/50（96%）" in out
    assert "fmt_empty" in out and "fmt_blank" in out  # 没拿到回复的那两条逐条列出来


def test_eval_script_online_reports_http_errors_like_the_chat_does(home, capsys):
    calls = []
    opener = fake_model(lambda case: "", calls, status=401)
    rc = chat_eval.main(
        [
            "--online",
            "--home",
            str(home),
            "--base",
            "http://127.0.0.1:11434/v1/chat/completions",
            "--limit",
            "3",
        ],
        opener=opener,
    )
    out = capsys.readouterr().out
    assert rc == 1 and len(calls) == 3
    assert "一共 3 条" in out
    # 报错原样带出来：是哪种（http）、哪个状态码、对话里显示的那句提示、是哪家；同一个原因归成一行
    assert "没拿到回复 3 条：http HTTP 401：" in out and " ×3" in out
    for case_id in ("cmd_walk", "cmd_come_upper", "cmd_quiet"):
        assert case_id in out


def test_eval_script_needs_a_key_before_it_talks_to_anyone(home, capsys):
    calls = []
    opener = fake_model(lambda case: "", calls)
    rc = chat_eval.main(
        ["--online", "--home", str(home), "--base", "https://ai.example.com/v1/chat/completions"],
        opener=opener,
    )
    assert rc == 2 and calls == []
    assert "还没配 AI" in capsys.readouterr().out


def test_eval_script_only_sends_the_cases_it_was_asked_for(home, capsys):
    calls = []
    opener = fake_model(lambda case: '{"say": "好", "action": "none"}', calls)
    rc = chat_eval.main(
        [
            "--online",
            "--home",
            str(home),
            "--base",
            "http://127.0.0.1:11434/v1/chat/completions",
            "--model",
            "qwen2.5:3b",
            "--lang",
            "en",
            "--limit",
            "4",
        ],
        opener=opener,
    )
    out = capsys.readouterr().out
    assert rc == 0 and len(calls) == 4
    assert all(has_cjk(p["messages"][-1]["content"]) is False for p in calls)
    assert all(p["model"] == "qwen2.5:3b" for p in calls)
    assert "一共 4 条" in out and "qwen2.5:3b" in out
