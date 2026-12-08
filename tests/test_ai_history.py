"""对话记录存盘（deskling.ai.history）和带存盘的多轮对话。全在临时目录里，不联网。"""

import json
import logging
import os
import stat
import threading
from collections import Counter
from pathlib import Path

import pytest
from conftest import CLOCK_START

from deskling.ai import client, history
from deskling.ai.chat import Conversation
from deskling.ai.history import ChatHistory
from deskling.core import paths, privacy
from deskling.core.config import config_from_dict

KEY = "sk-fake-key-for-test-0000"
DAY = 86400.0
START = CLOCK_START  # clock 夹具从这一刻开始走
SAY = '{"say": "在呢", "action": "none"}'


def make_store(tmp_path, clock, name="chat-history.json"):
    return ChatHistory(tmp_path / name, clock=clock)


def on_disk(store):
    return json.loads(Path(store.path).read_text(encoding="utf-8"))


def seeded(tmp_path, clock):
    """小猫聊了两轮、小鸭聊了一轮的记录。"""
    store = make_store(tmp_path, clock)
    store.append("cat", "user", "在吗", at=clock())
    store.append("cat", "assistant", "在呢~", action="hearts")
    store.append("cat", "user", "1+1", at=clock())
    store.append("cat", "assistant", "等于2~", action="none")
    store.append("duck", "user", "嘎", at=clock())
    store.append("duck", "assistant", "嘎嘎~")
    return store


CAT_TALK = [
    "在吗",
    '{"say": "在呢~", "action": "hearts"}',
    "1+1",
    '{"say": "等于2~", "action": "none"}',
]
DUCK_TALK = ["嘎", '{"say": "嘎嘎~", "action": "none"}']


def talk_of(messages):
    return [message["content"] for message in messages]


# ---------------------------------------------------------------- ChatHistory
def test_round_trip_matches_the_documented_shape(tmp_path, clock):
    store = make_store(tmp_path, clock)
    assert store.path.name == paths.CHAT_HISTORY_FILE == "chat-history.json"
    assert store.append("cat", "user", "在吗", at=START) is True
    assert store.append("cat", "assistant", "在呢~", action="Hearts") is True
    assert on_disk(store) == {
        "cat": [
            {"role": "user", "content": "在吗", "at": START},
            {"role": "assistant", "content": "在呢~", "action": "hearts", "at": START},
        ]
    }
    assert store.load("cat", 10) == [
        {"role": "user", "content": "在吗"},
        {"role": "assistant", "content": '{"say": "在呢~", "action": "hearts"}'},
    ]
    assert store.count("cat") == 2


def test_without_a_file_there_is_no_history(tmp_path, clock):
    store = ChatHistory(tmp_path / "deep" / "nested" / "chat-history.json", clock=clock)
    assert store.load("cat", 10) == [] and store.count() == 0
    assert store.append("cat", "user", "你好") is True  # 顺带把目录建出来
    assert store.path.is_file() and not store.temp_path().exists()
    assert store.load("cat", 10) == [{"role": "user", "content": "你好"}]
    assert store.load("duck", 10) == []  # 别的角色没聊过


def test_only_the_last_three_days_come_back(tmp_path, clock):
    store = make_store(tmp_path, clock)
    store.append("cat", "user", "三天前", at=START)
    store.append("cat", "assistant", "记得呀", at=START)
    store.append("cat", "user", "三天半前", at=START - DAY * 3.5)
    store.append("cat", "assistant", "太久了", at=START - DAY * 3.5)
    clock.advance(DAY * 3)  # 第三天整：最早那两条正好卡在窗口边上，算
    assert talk_of(store.load("cat", 10)) == ["三天前", '{"say": "记得呀", "action": "none"}']
    clock.advance(1)
    assert store.load("cat", 10) == []
    assert store.count("cat") == 4  # 更早的还在文件里，只是不带给模型
    assert len(store.load("cat", 10, within_days=7)) == 4  # 窗口开大就都回来了


def test_load_brings_back_the_last_few_oldest_first(tmp_path, clock):
    store = make_store(tmp_path, clock)
    for i in range(5):
        store.append("cat", "user", f"第 {i} 句")
    assert talk_of(store.load("cat", 2)) == ["第 3 句", "第 4 句"]
    assert talk_of(store.load("cat", 99)) == [f"第 {i} 句" for i in range(5)]
    assert len(store.load("cat", 0)) == 5  # 不限


def test_a_character_keeps_at_most_one_hundred_entries(tmp_path, clock):
    store = make_store(tmp_path, clock)
    for i in range(120):
        store.append("cat", "user", f"第 {i} 句")
    for i in range(3):
        store.append("duck", "user", f"嘎 {i}")
    assert history.MAX_PER_CHARACTER == 100
    assert (store.count("cat"), store.count("duck")) == (100, 3)
    assert talk_of(store.load("cat", 0))[0] == "第 20 句"  # 最老的 20 条让掉了


def test_one_entry_keeps_at_most_five_hundred_characters(tmp_path, clock):
    store = make_store(tmp_path, clock)
    assert store.append("cat", "user", "长" * 800) is True
    assert history.MAX_CONTENT_CHARS == 500
    kept = store.load("cat", 1)[0]["content"]
    assert kept == "长" * 500
    assert len(on_disk(store)["cat"][0]["content"]) == 500
    assert store.append("cat", "assistant", "答" * 800) is True
    assert len(json.loads(store.load("cat", 1)[0]["content"])["say"]) == 500


def test_characters_do_not_see_each_others_talk(tmp_path, clock):
    store = seeded(tmp_path, clock)
    assert talk_of(store.load("duck", 10)) == DUCK_TALK
    assert talk_of(store.load("cat", 10)) == CAT_TALK
    assert store.load("penguin", 10) == []
    assert (store.count("cat"), store.count("duck")) == (4, 2)
    assert store.count() == 6  # 空着数全部
    assert store.count("penguin") == 0


def test_talk_without_a_character_goes_to_its_own_slot(tmp_path, clock):
    store = make_store(tmp_path, clock)
    assert store.append("", "user", "你是谁") is True
    assert store.append(None, "assistant", "我是桌宠呀") is True
    assert store.append("cat", "user", "喵") is True
    assert set(on_disk(store)) == {history.UNKNOWN_CHARACTER, "cat"}
    assert talk_of(store.load("", 10)) == ["你是谁", '{"say": "我是桌宠呀", "action": "none"}']
    assert store.load(None, 10) == store.load(history.UNKNOWN_CHARACTER, 10)
    assert (store.count(""), store.count(history.UNKNOWN_CHARACTER)) == (3, 2)


@pytest.mark.parametrize(
    "role, content",
    [
        ("system", "x"),
        ("user", ""),
        ("user", "   "),
        ("user", None),
        ("", "x"),
        (None, "x"),
        ("USER", "x"),
    ],
)
def test_entries_without_a_role_or_without_words_are_ignored(tmp_path, clock, role, content):
    store = make_store(tmp_path, clock)
    assert store.append("cat", role, content) is False
    assert not store.path.exists() and store.count() == 0


def test_the_timestamp_comes_from_the_clock(tmp_path, clock):
    store = make_store(tmp_path, clock)
    clock.advance(5)
    store.append("cat", "user", "现在说的")
    store.append("cat", "user", "补记的", at=42.0)
    store.append("cat", "user", "时间写成字", at="刚才")
    store.append("cat", "user", "时间不是数", at=float("nan"))
    stamps = [entry["at"] for entry in on_disk(store)["cat"]]
    assert stamps == [START + 5, 42.0, START + 5, START + 5]  # 不认识的时间当作现在
    assert talk_of(store.load("cat", 10)) == [
        "现在说的",
        "时间写成字",
        "时间不是数",
    ]  # 补记的太老了


# ---------------------------------------------------------------- 写盘
def test_writing_is_atomic_and_leaves_no_temp_file_behind(tmp_path, clock, monkeypatch):
    store = make_store(tmp_path, clock)
    store.append("cat", "user", "第一句")
    replaced, real_replace = [], os.replace

    def spy(src, dst):
        replaced.append((os.path.basename(str(src)), os.path.basename(str(dst))))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    assert store.append("cat", "user", "第二句") is True
    assert replaced == [("chat-history.tmp", "chat-history.json")]
    assert not store.temp_path().exists()


def test_a_failed_swap_keeps_the_old_file_and_cleans_up(tmp_path, clock, monkeypatch):
    store = make_store(tmp_path, clock)
    store.append("cat", "user", "第一句")
    before = store.path.read_bytes()

    def refuse(*args):
        raise PermissionError("不让换名")

    monkeypatch.setattr(os, "replace", refuse)
    assert store.append("cat", "user", "第二句") is False
    assert store.path.read_bytes() == before  # 老的那份原封不动
    assert not store.temp_path().exists()  # 写了一半的临时文件删掉了
    assert talk_of(store.load("cat", 10)) == ["第一句"]


def test_an_unwritable_location_is_reported_not_raised(tmp_path, clock, monkeypatch):
    store = make_store(tmp_path, clock)
    real_open = os.open

    def refuse(*args, **kwargs):
        raise PermissionError("只读")

    monkeypatch.setattr(os, "open", refuse)
    try:
        assert store.append("cat", "user", "写不进去") is False
    finally:
        monkeypatch.setattr(os, "open", real_open)
    assert not store.path.exists() and store.count() == 0


@pytest.mark.skipif(os.name == "nt", reason="Windows 没有 Unix 权限位")
def test_the_file_is_readable_by_its_owner_only(tmp_path, clock):
    store = make_store(tmp_path, clock)
    store.append("cat", "user", "悄悄话")
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    store.append("cat", "user", "再一句")
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600  # 重写之后还是


def test_a_temp_file_left_by_a_crash_is_dropped_on_startup(tmp_path, clock):
    stale = tmp_path / "chat-history.tmp"
    stale.write_text('{"cat": [{"role": "user", "content": "半截"}]}', encoding="utf-8")
    keeper = tmp_path / "chat-history.json.bak"
    keeper.write_text("别动我", encoding="utf-8")
    real = tmp_path / "chat-history.json"
    real.write_text("{}", encoding="utf-8")
    make_store(tmp_path, clock)
    assert not stale.exists()  # 里面也是主人的话，不能留
    assert keeper.read_text(encoding="utf-8") == "别动我" and real.read_text() == "{}"


def test_talk_from_several_threads_is_all_kept(tmp_path, clock):
    store = make_store(tmp_path, clock)

    def talk(character):
        for i in range(25):
            assert store.append(character, "user", f"{character} 第 {i} 句")

    threads = [
        threading.Thread(target=talk, args=(who,)) for who in ("cat", "duck", "cat", "penguin")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert not any(thread.is_alive() for thread in threads)
    data = on_disk(store)
    assert {who: len(lines) for who, lines in data.items()} == {
        "cat": 50,
        "duck": 25,
        "penguin": 25,
    }
    # 两只线程都往小猫名下写：每句话都在，一次不少，也一次不多
    assert Counter(talk_of(store.load("cat", 0))) == Counter(
        {f"cat 第 {i} 句": 2 for i in range(25)}
    )
    assert talk_of(store.load("duck", 0)) == [f"duck 第 {i} 句" for i in range(25)]
    assert not store.temp_path().exists()


# ---------------------------------------------------------------- 坏文件
UNREADABLE = [
    "not json",
    "",
    "{",
    "[]",
    '"就是一段话"',
    "123",
    "[" * 3000 + "]" * 3000,  # 嵌套太深
]


def test_a_slot_that_is_not_a_list_is_left_alone(tmp_path, clock):
    path = tmp_path / "chat-history.json"
    path.write_text('{"cat": "不是列表", "duck": []}', encoding="utf-8")
    store = ChatHistory(path, clock=clock)
    assert store.load("cat", 10) == [] and store.count() == 0
    assert store.append("cat", "user", "新的一句") is False  # 这一段不往里写
    assert on_disk(store) == {"cat": "不是列表", "duck": []}
    assert store.append("duck", "user", "嘎") is True  # 别的那一份照常
    assert talk_of(store.load("duck", 10)) == ["嘎"]
    assert store.clear("cat") is True  # 主人要删这一份：照删
    assert set(on_disk(store)) == {"duck"}


@pytest.mark.parametrize("broken", UNREADABLE)
def test_an_unreadable_file_is_left_alone(tmp_path, clock, broken):
    path = tmp_path / "chat-history.json"
    path.write_text(broken, encoding="utf-8")
    store = ChatHistory(path, clock=clock)
    assert store.load("cat", 10) == [] and store.load("duck", 10) == []
    assert store.count() == 0
    assert store.append("cat", "user", "新的一句") is False  # 拿不准里面是什么，不往里写
    assert store.clear("cat") is False  # 只删一份也要先读懂它
    assert path.read_text(encoding="utf-8") == broken  # 一个字节都没动
    assert not store.temp_path().exists() and not path.with_suffix(".bak").exists()
    assert store.clear() is True and not path.exists()  # 主人要清空：照删


def test_a_broken_file_is_only_complained_about_once(tmp_path, clock, caplog):
    path = tmp_path / "chat-history.json"
    path.write_text("主人的悄悄话写坏了", encoding="utf-8")
    store = ChatHistory(path, clock=clock)
    with caplog.at_level(logging.WARNING, logger="deskling.ai.history"):
        store.load("cat", 10)
        store.load("duck", 10)
        store.count()
        store.append("cat", "user", "新的一句")
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "没有覆盖" in warnings[0].getMessage()
    assert "悄悄话" not in warnings[0].getMessage()  # 日志里不抄文件内容


def test_entries_that_lost_their_shape_are_skipped_but_kept(tmp_path, clock):
    path = tmp_path / "chat-history.json"
    path.write_text(
        json.dumps(
            {
                "cat": [
                    {"role": "user", "content": "还认得", "at": START},
                    {"role": "user", "at": START},  # 没有内容
                    {"role": "system", "content": "不是对话", "at": START},
                    {"role": "user", "content": "   ", "at": START},  # 空话
                    "就是一段字符串",
                    42,
                    {"role": "user", "content": "没写时间"},
                    {"role": "user", "content": "时间写成字", "at": "昨天"},
                    {"role": "user", "content": "已经是布尔了", "at": True},
                    {
                        "role": "assistant",
                        "content": '{"say": "包好的", "action": "walk"}',
                        "at": START,
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    store = ChatHistory(path, clock=clock)
    assert store.load("cat", 10) == [
        {"role": "user", "content": "还认得"},
        {"role": "assistant", "content": '{"say": "包好的", "action": "walk"}'},  # 包好的原样用
    ]
    assert store.count("cat") == 10  # 条数照数：隐私中心报出来的数字不受影响
    assert store.append("cat", "user", "新的一句") is True  # 文件本身读得懂，照常往里记
    assert talk_of(store.load("cat", 10)) == [
        "还认得",
        '{"say": "包好的", "action": "walk"}',
        "新的一句",
    ]


def test_a_path_that_is_a_folder_is_reported_not_raised(tmp_path, clock):
    folder = tmp_path / "chat-history.json"
    folder.mkdir()
    store = ChatHistory(folder, clock=clock)
    assert store.load("cat", 10) == [] and store.count() == 0
    assert store.append("cat", "user", "写不进去") is False
    assert store.clear() is False
    assert folder.is_dir()


# ---------------------------------------------------------------- 清空
def test_clearing_everything_removes_the_file(tmp_path, clock):
    store = seeded(tmp_path, clock)
    store.temp_path().write_text("残留", encoding="utf-8")
    assert store.clear() is True
    assert not store.path.exists() and not store.temp_path().exists()
    assert store.count() == 0 and store.load("cat", 10) == []
    assert store.append("cat", "user", "重新开始") is True  # 删完还能接着用
    assert talk_of(store.load("cat", 10)) == ["重新开始"]
    assert store.clear(None) is True and store.clear() is True  # 本来就没有也算成功


def test_clearing_one_character_keeps_the_others(tmp_path, clock):
    store = seeded(tmp_path, clock)
    assert store.clear("cat") is True
    assert store.load("cat", 10) == [] and store.count("duck") == 2 and store.path.exists()
    assert store.clear("没聊过的") is True  # 没有这一份：什么都不动
    assert store.count("duck") == 2
    assert store.clear("duck") is True
    assert not store.path.exists()  # 最后一份删掉，文件也不留


def test_a_file_that_cannot_be_deleted_is_reported(tmp_path, clock, monkeypatch):
    store = seeded(tmp_path, clock)

    def refuse(*args):
        raise PermissionError("被占用")

    monkeypatch.setattr(os, "unlink", refuse)
    assert store.clear() is False
    assert store.path.exists() and store.count() == 6


def test_the_privacy_center_sees_it_and_can_clear_it(home, clock):
    """模块说明里承诺的：隐私中心里数得出条数、一键清空删的就是这个文件。"""
    store = ChatHistory(home / paths.CHAT_HISTORY_FILE, clock=clock)
    for character, lines in (("cat", 4), ("duck", 2)):
        for i in range(lines):
            store.append(character, "user", f"{character} 第 {i} 句")
    items = {item.id: item for item in privacy.inventory(home)}
    assert items["chat"].count == 6 == store.count()
    assert items["chat"].deletable is True
    assert privacy.delete_data(home, ["chat"]) == ["chat"]
    assert not store.path.exists() and store.count() == 0 and store.load("cat", 10) == []


# ---------------------------------------------------------------- 带存盘的对话
def make_config(**ai):
    spec = {"api_key": KEY, "api_base": "https://ai.example.com/v1/chat/completions"}
    spec.update(ai)
    return config_from_dict({"ai": spec}, env={})


def answering(monkeypatch, text=SAY, seen=None):
    """把模型换成一句话就回的假的；``seen`` 收下每次发给它的全部消息。"""

    def fake_chat(ai, messages, **kwargs):
        if seen is not None:
            seen.append([dict(m) for m in messages])
        return text

    monkeypatch.setattr("deskling.ai.chat.chat_completion", fake_chat)


def slow_chat(monkeypatch, text=SAY):
    """回得慢的假模型：等 ``release`` 才回。返回 (已发出的信号, 放行开关)。"""
    started, release = threading.Event(), threading.Event()

    def fake_chat(ai, messages, **kwargs):
        started.set()
        release.wait(5)
        return text

    monkeypatch.setattr("deskling.ai.chat.chat_completion", fake_chat)
    return started, release


def listening(convo):
    """接住它的回答和失败。"""
    replies, failures = [], []
    convo.on_reply = lambda say, action: replies.append((say, action))
    convo.on_fail = failures.append
    return replies, failures


def test_without_a_store_nothing_touches_the_disk(home, qtbot, monkeypatch):
    answering(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", character="cat")
    replies, failures = listening(convo)
    assert convo.store is None
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    assert convo.ask("长" * 900)  # 不存盘就不截：和从前一样整句带给模型
    qtbot.waitUntil(lambda: len(replies) == 2, timeout=5000)
    assert len(convo.history[2]["content"]) == 900
    convo.clear_history()  # 没有存盘也不报错，只清内存
    assert convo.history == [] and failures == []
    convo.shutdown()
    assert not (home / paths.CHAT_HISTORY_FILE).exists()
    assert list(home.iterdir()) == []


def test_earlier_talk_comes_back_as_context(tmp_path, qtbot, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    seen = []
    answering(monkeypatch, seen=seen)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    assert talk_of(convo.history) == CAT_TALK
    replies, _ = listening(convo)
    assert convo.ask("今天几号")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    sent = seen[0]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user", "assistant", "user"]
    assert sent[1:-1] == [
        {"role": role, "content": content}
        for role, content in zip(("user", "assistant") * 2, CAT_TALK)
    ]
    assert sent[-1] == {"role": "user", "content": "今天几号"}
    assert talk_of(store.load("duck", 10)) == DUCK_TALK  # 小鸭聊的不带过来
    convo.shutdown()


def test_talk_older_than_three_days_is_not_dug_up(tmp_path, monkeypatch, clock):
    store = make_store(tmp_path, clock)
    store.append("cat", "user", "上周说的", at=clock() - 4 * DAY)
    store.append("cat", "assistant", "记得呀", at=clock() - 4 * DAY)
    answering(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    assert convo.history == []
    assert store.count("cat") == 2  # 文件里还在，只是不带


def test_only_the_last_few_are_loaded_back(tmp_path, monkeypatch, clock):
    store = make_store(tmp_path, clock)
    for i in range(10):
        store.append("cat", "user", f"第 {i} 问")
        store.append("cat", "assistant", f"第 {i} 答")
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    assert len(convo.history) == Conversation.RESTORE_TURNS == 12
    assert convo.history[0]["content"] == "第 4 问"  # 从一句完整的提问开始
    assert json.loads(convo.history[1]["content"]) == {"say": "第 4 答", "action": "none"}


def test_restored_talk_starts_and_ends_on_a_complete_round(tmp_path, monkeypatch, clock):
    store = make_store(tmp_path, clock)
    store.append("cat", "assistant", "没有提问的回答", at=clock())
    store.append("cat", "user", "第一问", at=clock())
    store.append("cat", "assistant", "第一答", at=clock())
    store.append("cat", "user", "没等到回答", at=clock())
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    assert talk_of(convo.history) == ["第一问", '{"say": "第一答", "action": "none"}']
    store.clear()
    store.append("cat", "assistant", "孤零零的一句", at=clock())
    convo.switch_character("duck")
    convo.switch_character("cat")
    assert convo.history == []


def test_every_round_lands_in_the_file_under_its_pet(tmp_path, qtbot, monkeypatch, clock):
    store = make_store(tmp_path, clock)
    answering(monkeypatch, text='{"say": "好嘞", "action": "walk"}')
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, _ = listening(convo)
    clock.advance(10)
    assert convo.ask("去散步")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    clock.advance(7)
    assert convo.ask("还去吗")
    qtbot.waitUntil(lambda: len(replies) > 1, timeout=5000)
    convo.shutdown()
    walked = '{"say": "好嘞", "action": "walk"}'
    assert on_disk(store) == {
        "cat": [
            {"role": "user", "content": "去散步", "at": START + 10},
            {"role": "assistant", "content": "好嘞", "action": "walk", "at": START + 10},
            {"role": "user", "content": "还去吗", "at": START + 17},
            {"role": "assistant", "content": "好嘞", "action": "walk", "at": START + 17},
        ]
    }
    assert talk_of(convo.history) == ["去散步", walked, "还去吗", walked]  # 内存里还是包好的样子


def test_a_round_that_failed_is_not_written(tmp_path, qtbot, monkeypatch, clock):
    store = make_store(tmp_path, clock)

    def failing(ai, messages, **kwargs):
        raise client.AIError("API Key 不对（HTTP 401）", kind="http", status=401)

    monkeypatch.setattr("deskling.ai.chat.chat_completion", failing)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, failures = listening(convo)
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(failures) > 0, timeout=5000)
    assert store.count() == 0 and not store.path.exists()  # 没答上的一轮不留半截
    assert talk_of(convo.history) == ["在吗"]  # 内存里照旧留着主人这句话
    convo.shutdown()


def test_a_very_long_message_is_cut_before_it_is_remembered(tmp_path, qtbot, monkeypatch, clock):
    store = make_store(tmp_path, clock)
    seen = []
    answering(monkeypatch, seen=seen)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, _ = listening(convo)
    assert convo.ask("长" * 800)
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    convo.shutdown()
    assert Conversation.MAX_INPUT_CHARS == history.MAX_CONTENT_CHARS == 500
    assert len(seen[0][-1]["content"]) == 500  # 模型看到的、文件里存的，都是截过的
    assert len(on_disk(store)["cat"][0]["content"]) == 500


def test_switching_pet_switches_the_talk(tmp_path, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    answering(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    cat_talk = talk_of(convo.history)
    calls, real_load = [], store.load
    monkeypatch.setattr(store, "load", lambda *a, **k: (calls.append(a), real_load(*a, **k))[1])
    convo.switch_character("duck")
    assert convo.character == "duck" and talk_of(convo.history) == DUCK_TALK
    convo.switch_character("penguin")
    assert convo.history == []
    convo.switch_character("cat")
    assert talk_of(convo.history) == cat_talk
    assert len(calls) == 3
    convo.switch_character("cat")
    assert len(calls) == 3  # 同一只：什么都不做
    convo.switch_character("")
    assert convo.history == []  # 没说是哪只：自己的那一格是空的
    assert len(calls) == 4


def test_a_round_in_flight_stays_with_the_pet_that_was_asked(tmp_path, qtbot, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    started, release = slow_chat(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, _ = listening(convo)
    assert convo.ask("猫说一句")
    qtbot.waitUntil(started.is_set, timeout=5000)
    convo.switch_character("duck")
    release.set()
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    convo.shutdown()
    assert talk_of(store.load("cat", 10)) == [*CAT_TALK, "猫说一句", SAY]
    assert talk_of(store.load("duck", 10)) == DUCK_TALK  # 没记到小鸭名下
    assert talk_of(convo.history) == DUCK_TALK  # 内存里也没串


def test_clearing_the_history_forgets_everything(tmp_path, qtbot, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    answering(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, _ = listening(convo)
    assert convo.ask("再来一句")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    assert store.count() == 8
    convo.clear_history()
    assert convo.history == [] and store.count() == 0 and not store.path.exists()
    assert convo.ask("重新开始")
    qtbot.waitUntil(lambda: len(replies) > 1, timeout=5000)
    convo.shutdown()
    assert talk_of(store.load("cat", 10)) == ["重新开始", SAY]


def test_clearing_only_this_pet_keeps_the_others(tmp_path, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    convo.clear_history(current_only=True)
    assert convo.history == []
    assert (store.count("cat"), store.count("duck")) == (0, 2)
    assert store.path.exists()


def test_a_round_in_flight_is_not_written_after_clearing(tmp_path, qtbot, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    started, release = slow_chat(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, _ = listening(convo)
    assert convo.ask("再说一句")
    qtbot.waitUntil(started.is_set, timeout=5000)
    convo.clear_history()
    release.set()
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)  # 回答照常给它看
    convo.shutdown()
    assert not store.path.exists() and store.count() == 0  # 但不写回去
    assert convo.history == []


def test_talk_cleared_elsewhere_is_not_carried_on(tmp_path, qtbot, monkeypatch, clock):
    """隐私中心清空之后程序还开着：内存里的旧对话不能再带给模型。"""
    store = seeded(tmp_path, clock)
    seen = []
    answering(monkeypatch, seen=seen)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    replies, _ = listening(convo)
    assert convo.ask("接着聊")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    store.path.unlink()  # 隐私中心删的就是这个文件
    assert convo.ask("还有刚才的事吗")
    qtbot.waitUntil(lambda: len(replies) > 1, timeout=5000)
    convo.shutdown()
    assert [m["role"] for m in seen[-1]] == ["system", "user"]
    assert talk_of(store.load("cat", 10)) == ["还有刚才的事吗", SAY]  # 新的一轮照常记


def test_a_broken_file_does_not_get_in_the_way_of_a_chat(tmp_path, qtbot, monkeypatch, clock):
    path = tmp_path / "chat-history.json"
    path.write_text("读不出来的旧记录", encoding="utf-8")
    store = ChatHistory(path, clock=clock)
    answering(monkeypatch)
    convo = Conversation(make_config(), role_name=lambda: "猫", store=store, character="cat")
    assert convo.history == []
    replies, failures = listening(convo)
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    convo.shutdown()
    assert path.read_text(encoding="utf-8") == "读不出来的旧记录"  # 没被覆盖
    assert talk_of(convo.history) == ["在吗", SAY]  # 内存里照常
    assert failures == []


class ExplodingStore:
    """每个方法都炸的「存盘」。"""

    path = "不是路径"

    def load(self, *args, **kwargs):
        raise RuntimeError("炸了")

    def append(self, *args, **kwargs):
        raise RuntimeError("炸了")

    def clear(self, *args, **kwargs):
        raise RuntimeError("炸了")

    def now(self):
        raise RuntimeError("炸了")


def test_a_store_that_breaks_does_not_take_the_chat_down(tmp_path, qtbot, monkeypatch):
    answering(monkeypatch)
    convo = Conversation(
        make_config(), role_name=lambda: "猫", store=ExplodingStore(), character="cat"
    )
    replies, failures = listening(convo)
    assert convo.ask("在吗")
    qtbot.waitUntil(lambda: len(replies) > 0, timeout=5000)
    convo.clear_history()  # 清不干净也只记日志
    convo.switch_character("duck")
    assert convo.ask("嘎")
    qtbot.waitUntil(lambda: len(replies) > 1, timeout=5000)
    convo.shutdown()
    assert failures == [] and len(replies) == 2
    assert not list(tmp_path.iterdir())


def test_store_and_pet_are_just_two_more_arguments(tmp_path, monkeypatch, clock):
    store = seeded(tmp_path, clock)
    answering(monkeypatch)
    convo = Conversation(make_config(), lambda: "猫", lambda: "傲娇", lambda: "此刻", store, "cat")
    assert convo.store is store and convo.character == "cat"
    assert convo.history
