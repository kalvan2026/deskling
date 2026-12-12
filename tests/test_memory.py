"""记忆（behavior/memory.py 和 PetSim 里接它的那一段）。

记住你说过的事（名字、要做的事、偏好），只存本地；隔几天轻轻提一句；
每一件都能删掉，删了不再提。时间全部用固定时间戳，基准固定在某个周三的正午。
"""

from __future__ import annotations

import json
import random
import time

import pytest
from conftest import Clock, Recorder, drive

from deskling.behavior.memory import MAX_MEMORIES, MemoryStore, extract_facts
from deskling.behavior.sim import Bounds, PetSim
from deskling.core.config import config_from_dict
from deskling.state.store import PetState

SCREEN = Bounds(0, 1920, 1080)
FLOOR = SCREEN.bottom + 1
NO_RANDOM_CALLS = {"behavior": {"random_call_interval": 86400}}  # 和叫声无关的用例把它关远


def at(year, month, day, hour, minute=0, second=0):
    """本地时间的某个时刻。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


NOON = at(2027, 1, 13, 12)  # 周三正午
DAY = 86400


def make_sim(clock, cfg=None, seed=7, **kwargs):
    """一只站在屏幕中间发呆的小家伙。返回 (sim, 接住它说话的录音器)。"""
    recorder = Recorder()
    sim = PetSim(
        config=config_from_dict(cfg or {}, env={}),
        sink=recorder,
        rng=random.Random(seed),
        clock=clock,
        **kwargs,
    )
    sim.PAUSE_CHANCE = 0.0  # 不许随机停下：它自己冒出来的闲话不混进来
    sim.place_at(960, FLOOR)
    sim.set_state("idle", duration=600, now=clock())
    return sim, recorder


def recalls(recorder):
    """录音里「记得你提过…」的那几句。"""
    return [line for line in recorder.said if "记得你提过" in line]


# ---------------------------------------------------------------- 从一句话里提取
class TestExtractFacts:
    @pytest.mark.parametrize(
        "text,kind,content",
        [
            ("我叫小林", "name", "小林"),
            ("叫我阿明就好", "name", "阿明就好"),
            ("我的名字是陈小舟", "name", "陈小舟"),
            ("My name is Alice", "name", "Alice"),
            ("明天要交周报", "todo", "明天要交周报"),
            ("提醒我去取快递", "todo", "提醒我去取快递"),
            ("我很喜欢喝乌龙茶", "preference", "我很喜欢喝乌龙茶"),
            ("我不喜欢吃香菜", "preference", "我不喜欢吃香菜"),
        ],
    )
    def test_common_facts_are_recognized(self, text, kind, content):
        assert (kind, content) in extract_facts(text), f"「{text}」里应该认出 {kind}"

    def test_one_sentence_can_yield_several_facts(self):
        found = extract_facts("我叫小林，明天要交周报")
        assert [kind for kind, _ in found] == ["name", "todo"]

    @pytest.mark.parametrize("text", ["", "   ", "今天天气不错", None, 42, {"a": 1}])
    def test_nothing_to_remember_gives_an_empty_list(self, text):
        assert extract_facts(text) == []

    def test_extraction_never_raises(self):
        assert extract_facts(b"\xff\xfe") == []
        assert extract_facts(object()) == []


# ---------------------------------------------------------------- 存、删、查
class TestMemoryStore:
    def test_only_the_latest_name_is_kept(self):
        store = MemoryStore()
        assert [item.content for item in store.extract_and_add("我叫小林", NOON)] == ["小林"]
        assert store.owner_name == "小林"
        store.extract_and_add("我叫阿明", NOON + 1)
        assert store.owner_name == "阿明"
        assert [item.kind for item in store.items] == ["name"], "名字只留一条"

    def test_the_same_fact_is_not_stored_twice(self):
        store = MemoryStore()
        first = store.add("todo", "明天要交周报", NOON)
        assert store.add("todo", "明天要交周报", NOON + 1) is first
        assert len(store.items) == 1
        assert store.add("fact", "   ") is None, "空的不存"
        assert store.add("别的类别", "算作普通事实", NOON).kind == "fact"

    def test_it_keeps_at_most_fifty_memories(self):
        store = MemoryStore()
        for i in range(MAX_MEMORIES + 10):
            store.add("fact", f"第{i}件事", NOON + i)
        assert len(store.items) == MAX_MEMORIES
        assert store.items[-1].content == f"第{MAX_MEMORIES + 9}件事", "留的是最近的"

    def test_remove_and_clear(self):
        store = MemoryStore()
        item = store.add("todo", "明天要交周报", NOON)
        assert store.remove(item.id) is True
        assert store.items == [] and store.owner_name == ""
        assert store.remove(item.id) is False, "已经删了"
        store.add("name", "小林", NOON)
        store.add("todo", "明天要交周报", NOON)
        store.clear()
        assert store.items == []

    def test_ids_are_unique_even_at_the_same_second(self):
        store = MemoryStore()
        ids = {store.add("fact", f"第{i}件事", NOON).id for i in range(5)}
        assert len(ids) == 5

    def test_prompt_mentions_the_name_and_what_it_remembers(self):
        store = MemoryStore()
        assert store.prompt_context("zh") == "", "没有记忆就是空串"
        store.extract_and_add("我叫小林，明天要交周报", NOON)
        prompt = store.prompt_context("zh")
        assert "小林" in prompt and "明天要交周报" in prompt
        english = store.prompt_context("en")
        assert "Alice" not in english and "小林" in english and "明天要交周报" in english

    def test_english_prompt(self):
        store = MemoryStore()
        store.add("name", "Alice", NOON)
        store.add("todo", "call the bank", NOON)
        prompt = store.prompt_context("en")
        assert "Alice" in prompt and "call the bank" in prompt
        assert "主人" not in prompt

    def test_round_trip_through_the_saved_form(self):
        store = MemoryStore()
        store.extract_and_add("我叫小林，明天要交周报", NOON)
        saved = store.to_dict()
        assert json.loads(json.dumps(saved)) == saved, "存得下 JSON"
        restored = MemoryStore.from_dict(saved)
        assert restored.to_dict() == saved
        assert restored.owner_name == "小林" and restored.prompt_context() == store.prompt_context()
        new = restored.add("fact", "后来的一件事", NOON + 5)
        assert new.id not in {item.id for item in store.items}, "恢复之后编号接着往后发，不撞号"

    @pytest.mark.parametrize(
        "data",
        [
            None,
            "一堆字",
            42,
            {},
            {"items": "不是数组"},
            {"items": [1, None, "x", {"content": "没有编号"}, {"id": "  "}]},
        ],
    )
    def test_broken_saved_data_does_not_raise(self, data):
        store = MemoryStore.from_dict(data)
        assert store.items == []

    def test_odd_fields_in_saved_items_are_tolerated(self):
        store = MemoryStore.from_dict(
            {
                "items": [
                    {"id": "m1", "content": "一件事", "kind": "不认识的类别", "created_at": "坏了"}
                ]
            }
        )
        (item,) = store.items
        assert (item.kind, item.created_at, item.last_mentioned) == ("fact", 0.0, 0.0)


# ---------------------------------------------------------------- 过几天轻轻提一句
class TestRecall:
    def test_a_memory_waits_two_days_before_it_is_brought_up(self):
        """刚记下的先放一放，至少隔两天才轻轻提一句。"""
        store = MemoryStore()
        store.add("todo", "明天要交周报", NOON)
        for later in (NOON + 3600, NOON + DAY, NOON + 2 * DAY - 1):
            line = store.pick_recall_line(later)
            assert line is None, f"记下不到两天（此刻 {later - NOON:.0f} 秒）就被提起了：{line}"
        assert store.pick_recall_line(NOON + 2 * DAY) == "记得你提过明天要交周报"

    def test_the_same_memory_is_left_alone_for_three_days(self):
        store = MemoryStore()
        store.add("todo", "明天要交周报", NOON)
        first = NOON + 5 * DAY
        assert store.pick_recall_line(first) == "记得你提过明天要交周报"
        assert store.pick_recall_line(first + 1) is None, "刚提过：不重复"
        assert store.pick_recall_line(first + 3 * DAY - 1) is None, "三天内不提第二遍"
        assert store.pick_recall_line(first + 3 * DAY) == "记得你提过明天要交周报"

    def test_another_memory_can_be_brought_up_in_between(self):
        store = MemoryStore()
        store.add("todo", "明天要交周报", NOON)
        store.add("preference", "我很喜欢喝乌龙茶", NOON)
        first = store.pick_recall_line(NOON + 5 * DAY)
        second = store.pick_recall_line(NOON + 5 * DAY + 1)
        assert {first, second} == {"记得你提过明天要交周报", "记得你提过我很喜欢喝乌龙茶"}

    def test_the_name_is_never_brought_up_as_a_recall(self):
        store = MemoryStore()
        store.add("name", "小林", NOON)
        assert store.pick_recall_line(NOON + 30 * DAY) is None, "名字在提示词里，不用「提起」"

    def test_the_recall_line_fits_the_bubble(self):
        store = MemoryStore()
        store.add("fact", "下个月要去海边住几天顺便看日出", NOON)
        line = store.pick_recall_line(NOON + 2 * DAY)
        assert line == "记得你提过下个月要去海边住", "只提前八个字"
        assert len(line) == 13, "「记得你提过」加八个字，装得进气泡"
        english = MemoryStore()
        english.add("fact", "下个月要去海边住几天顺便看日出", NOON)
        assert english.pick_recall_line(NOON + 2 * DAY, "en") == (
            "You mentioned 下个月要去海边住几天顺便看日出"
        ), "英文宽松一些，但不带「记得你提过」"

    def test_age_threshold_can_be_changed(self):
        store = MemoryStore()
        store.add("fact", "一件刚发生的事", NOON)
        assert store.pick_recall_line(NOON + 60, min_age_sec=0) == "记得你提过一件刚发生的事"


# ---------------------------------------------------------------- 接到桌宠身上
class TestMemoryOnThePet:
    def test_it_learns_your_name(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock)
        assert sim.remember("我叫小林", clock()) == ["小林"]
        assert sim.owner_name == "小林"
        assert "小林" in sim.memory_prompt()
        assert sim.progress_dirty, "记住了东西该存盘"

    def test_forgetting_takes_it_out_of_the_prompt(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock)
        sim.remember("我叫小林，明天要交周报", clock())
        name = next(item for item in sim.memory.items if item.kind == "name")
        assert sim.forget(name.id) is True
        assert sim.owner_name == "" and "小林" not in sim.memory_prompt()
        assert "明天要交周报" in sim.memory_prompt(), "别的记忆还在"
        assert sim.forget(name.id) is False, "已经忘了"

    def test_forget_all_clears_everything(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock)
        sim.remember("我叫小林，明天要交周报", clock())
        sim.forget_all()
        assert sim.memory.items == [] and sim.memory_prompt() == ""
        assert sim.owner_name == ""

    def test_memory_survives_the_save_file_section(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock)
        sim.remember("我叫小林，明天要交周报", clock())
        state = PetState(memory=sim.memory.to_dict())
        saved = state.to_dict()
        assert "memory" in saved, "有记忆才写这一段"
        restored = PetState.from_dict(json.loads(json.dumps(saved)))
        again, _ = make_sim(Clock(NOON + DAY), memory=MemoryStore.from_dict(restored.memory))
        assert again.owner_name == "小林" and again.memory_prompt() == sim.memory_prompt()
        assert "memory" not in PetState().to_dict(), "没有记忆就不写这一段"
        assert PetState.from_dict({"memory": "坏了"}).memory == {}, "坏数据不抛异常"

    def test_broken_saved_memory_does_not_break_the_pet(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(
            clock, memory={"items": [1, None, {"id": "m1"}, {"content": "没有编号"}]}
        )
        assert sim.memory.items == [] and sim.memory_prompt() == ""
        assert sim.remember("我叫小林", clock()) == ["小林"], "之后照样能记"

    def test_a_failed_extraction_is_swallowed(self, monkeypatch):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock)
        original = MemoryStore.extract_and_add

        def flaky(self, text, now=None):
            if "炸" in text:
                raise RuntimeError("提取过程出了问题")
            return original(self, text, now)

        monkeypatch.setattr(MemoryStore, "extract_and_add", flaky)
        assert sim.remember("明天要炸掉的东西", clock()) == [], "提取失败安静地返回空"
        assert not sim.progress_dirty
        assert sim.remember("我叫小林", clock()) == ["小林"], "不影响后面的话"
        assert sim.owner_name == "小林"

    def test_memory_can_be_turned_off(self):
        saved = MemoryStore()
        saved.extract_and_add("我叫小林，明天要交周报", NOON - 11 * DAY)
        clock = Clock(NOON)
        cfg = {"behavior": {"memory_enabled": False, "achievements_enabled": False}}
        sim, recorder = make_sim(clock, cfg=cfg, memory=saved)
        assert sim.remember("我喜欢喝乌龙茶", clock()) == [], "关着就不提取"
        assert [item.kind for item in sim.memory.items] == ["name", "todo"], "已有的记忆原样留着"
        assert sim.owner_name == "" and sim.memory_prompt() == "", "提示词里不带记忆"
        clock.now = NOON + 5
        drive(sim, clock, SCREEN, 30, step=1.0)
        assert recorder.said == [], "也不提"

    def test_turning_memory_off_takes_it_out_of_the_prompt(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock)
        sim.remember("我叫小林", clock())
        sim.apply_config(config_from_dict({"behavior": {"memory_enabled": False}}, env={}))
        assert sim.memory_prompt() == "" and sim.owner_name == ""
        sim.apply_config(config_from_dict({}, env={}))
        assert "小林" in sim.memory_prompt(), "再打开，记忆还在"

    def test_an_old_memory_is_brought_up_once_and_then_left_alone(self):
        clock = Clock(NOON)
        sim, recorder = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.remember("明天要交周报", NOON)
        sim.remember("我很喜欢喝乌龙茶", NOON)
        for later in (NOON + 3600, NOON + DAY, NOON + 2 * DAY - 60):  # 不到两天：都不提
            clock.now = later
            drive(sim, clock, SCREEN, 40, step=1.0)  # 这 40 秒走完还差 20 秒才满两天
            assert recalls(recorder) == [], f"记下不到两天就被提起了：{recalls(recorder)}"
        clock.now = NOON + 11 * DAY  # 十一天后的正午
        drive(sim, clock, SCREEN, 30, step=1.0)
        assert len(recalls(recorder)) == 1, f"隔了这么多天该轻轻提一句：实际 {recalls(recorder)}"
        assert sim.progress_dirty, "提过之后要存盘"
        drive(sim, clock, SCREEN, 3 * 3600 - 120, step=1.0)
        assert len(recalls(recorder)) == 1, "三小时内不提第二件"
        drive(sim, clock, SCREEN, 180, step=1.0)
        assert len(recalls(recorder)) == 2, "隔了三小时可以提下一件"
        assert set(recalls(recorder)) == {"记得你提过明天要交周报", "记得你提过我很喜欢喝乌龙茶"}

    def test_memories_are_not_brought_up_when_you_are_away(self):
        clock = Clock(NOON + 11 * DAY)
        sim, recorder = make_sim(clock, cfg=NO_RANDOM_CALLS)
        sim.remember("明天要交周报", NOON)
        drive(sim, clock, SCREEN, 60, step=1.0, idle=900)  # 键鼠闲了很久：你不在电脑前
        assert [line for line in recorder.said if "记得你提过" in line] == [], "对着空椅子不说话"
