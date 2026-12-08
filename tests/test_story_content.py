"""第 2 章「来信」、第 3 章「回声」和春节篇的内容验收：几段、几句、选了之后记不记得、
纪念物、叙事红线，以及剧情校验器（scripts/story_check.py）查得出常见的错误。

内容写在 resources/stories/*.json 里；这里既按文件查，也真的放一遍看它说了什么。
"""

from __future__ import annotations

import importlib.util
import json
import random
import time
from pathlib import Path

import pytest

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import GUILT_WORDS, StoryPlayer, load_stories, parse_story
from deskling.core import paths
from deskling.core.events import EventBus

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "story_check.py"
STORY_DIR = paths.resource("stories")
MAX_LINES_PER_BEAT = 8  # 一段剧情最多说这么多句（连配角的和选了之后那句都算）
spec = importlib.util.spec_from_file_location("story_check", SCRIPT)
story_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(story_check)


def _moment(year, month, day, hour=14, minute=0) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


class Stage:
    """接住 sim 交出来的表演：它说的话、配角说的话、配角的上场退场。"""

    def __init__(self) -> None:
        self.pet_lines: list = []
        self.snail_lines: list = []
        self.stage: list = []  # 按顺序记下 (谁, 说了什么 / 上场 / 退场)
        self.on_stage = False

    def reset(self) -> None:
        """上一段的记录清掉，接着放下一段。"""
        self.pet_lines.clear()
        self.snail_lines.clear()
        self.stage.clear()
        self.on_stage = False

    def say(self, text: str) -> None:
        self.pet_lines.append(text)
        self.stage.append(("pet", text))

    def call(self) -> None:
        pass

    def npc_enter(self, npc: str) -> int:
        self.on_stage = True
        self.stage.append((npc, "上场"))
        return 40  # 站在屏幕左边

    def npc_say(self, npc: str, text: str) -> None:
        self.snail_lines.append(text)
        self.stage.append((npc, text))

    def npc_exit(self, npc: str) -> None:
        self.on_stage = False
        self.stage.append((npc, "退场"))


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _raw(name: str):
    with open(STORY_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def _story(story_id: str):
    return next(s for s in load_stories(lang="zh") if s.id == story_id)


def _make(story, now: float, festivals=None):
    clk = Clock(now)
    stage = Stage()
    sim = PetSim(
        sink=stage,
        bus=EventBus(),
        rng=random.Random(7),
        clock=clk,
        story=story,
        festivals=festivals,
    )
    sim.adopted_at = "2020-01-01T09:00:00"  # 领养很久了：只看别的条件
    return sim, clk, stage


def _play(sim, clk, stage, choose=None):
    """把正在放的这一段放完。停在选项上的时候按 ``choose`` 替玩家点一个（不传就跳过不选）。"""
    bounds = Bounds(0, 800, 600)
    picks = 0
    for _ in range(4000):
        if not sim.in_scene:
            break
        if sim.choice_pending and choose is not None and picks == 0:
            assert sim.choose(choose, clk()), choose
            picks += 1
        clk.advance(0.1)
        sim.step(clk(), bounds, lambda: 5.0)
    assert not sim.in_scene, "这一段放了 400 秒还没完"
    assert not sim.choice_pending
    assert not stage.on_stage, "配角退到台上没走"
    return picks


def _pet_lines_of(stage: Stage):
    return [text for who, text in stage.stage if who == "pet"]


def _next_day(sim, clk, days: float = 1.0) -> float:
    """第二天再用：电脑合上一夜、主循环停了。不能直接把钟拨快——那一拍会被当成
    「隔了很久才来一拍」，正在放的剧情就先搁下了。"""
    sim.pause()
    clk.advance(days * 86400.0)
    sim.resume(clk())
    return clk()


def _spoken_lines(beat) -> int:
    """静态数一段里有几句要说：带台词的步骤各一句，选项之后的那句回应也算。"""
    return sum((1 if step.say else 0) + (1 if step.choices else 0) for step in beat.steps)


def _assert_short(beat, spoken: int) -> None:
    """一段不超过八句：连配角说的、选了之后那句回应都算。"""
    assert spoken <= MAX_LINES_PER_BEAT, (beat.id, spoken)


# ---------------------------------------------------------------- 校验器和红线


def test_every_builtin_story_passes_strict_validation():
    files = sorted(STORY_DIR.glob("*.json"))
    assert [path.name for path in files] == ["ch1.json", "ch2.json", "ch3.json", "spring.json"]
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        assert story_check.validate_story(data, strict=True) == [], path.name
    assert story_check.check_stories(files, strict=True) == []
    assert story_check.main([]) == 0


def test_stories_also_read_well_in_english():
    for story in load_stories(lang="en"):
        for beat in story.beats:
            for step in beat.steps:
                if step.say:
                    assert not _has_cjk(step.say), step.say  # 英文界面上不能漏一句中文
                    assert len(step.say) <= 40, step.say
                for choice in step.choices:
                    assert choice.label and choice.reply, (beat.id, choice.id)


def test_no_line_ever_tries_to_make_anyone_feel_guilty():
    """直接扫原始文件：中文英文、台词、选项、回应，一个都不许有愧疚、卖惨的词。"""
    checked = 0
    for path in sorted(STORY_DIR.glob("*.json")):
        stack = [json.loads(path.read_text(encoding="utf-8"))]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, str):
                checked += 1
                low = node.lower()
                for word in GUILT_WORDS:
                    assert word not in low, f"{path.name} 里出现了「{word}」：{node}"
    assert checked > 100


def _write(tmp_path, data) -> Path:
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_checker_points_out_common_mistakes(tmp_path, capsys):
    bad = {
        "_说明": "测试用",
        "id": "bad",
        "title": {"zh": "写坏的", "en": "Broken"},
        "beats": [
            {
                "id": "bad_one",
                "trigger": {
                    "moments": ["rest"],
                    "needs_flag": "nobody_sets_this",
                    "festival": "nope",
                },
                "scene": [
                    {"who": "snail", "say": {"zh": "我还没上场呢", "en": "Too early"}},
                    {
                        "do": "idle",
                        "say": {"zh": "这一句实在是太长了早就超过十四个字了", "en": "Too long"},
                        "choices": [{"id": "a", "label": {"zh": "别丢下我", "en": "x"}}],
                        "oops": 1,
                    },
                ],
            }
        ],
    }
    path = _write(tmp_path, bad)
    report = "\n".join(story_check.check_stories([path], strict=True))
    for fragment in (
        "没有哪一步会记下标记 'nobody_sets_this'",
        "节日表里没有 'nope'",
        "配角还没上场",
        "中文超过 14 字",
        "没写 flag",
        "叙事红线",
        "oops: 不认识的字段",
    ):
        assert fragment in report, fragment
    # 不查叙事红线的时候：愧疚的词、多余的字段、不认识的配角不管；
    # 句子太长、引用错了、选项记不住、配角不在场上，照样要报
    loose = "\n".join(story_check.check_stories([path], strict=False))
    for still_reported in (
        "nobody_sets_this",
        "'nope'",
        "配角还没上场",
        "中文超过 14 字",
        "没写 flag",
    ):
        assert still_reported in loose, still_reported
    for only_strict in ("叙事红线", "oops", "不认识的配角", "说 2 句"):
        assert only_strict not in loose, only_strict

    assert story_check.main([str(path)]) == 1
    assert story_check.main([str(tmp_path / "missing.json")]) == 2
    story_check.main([str(path)])
    assert "剧情有" in capsys.readouterr().out


def test_checker_accepts_a_clean_file(tmp_path):
    good = {
        "id": "good",
        "title": {"zh": "没问题", "en": "Fine"},
        "beats": [
            {
                "id": "good_one",
                "trigger": {"moments": ["rest", "startup", "return"]},
                "scene": [{"do": "idle", "say": {"zh": "今天也不错", "en": "Good day today"}}],
            }
        ],
    }
    assert story_check.check_stories([_write(tmp_path, good)], strict=True) == []


def test_checker_reports_unreadable_files(tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    report = story_check.check_stories([broken], strict=True)
    assert len(report) == 1 and "读不出来" in report[0]


# ---------------------------------------------------------------- 第 2 章「来信」


def test_ch2_has_three_beats_arriving_on_three_different_days():
    ch2 = _story("ch2")
    assert [beat.id for beat in ch2.beats] == ["ch2_blank", "ch2_report", "ch2_edge"]
    assert ch2.beats[0].after_days >= 2
    assert ch2.beats[1].gap_days >= 1 and ch2.beats[2].gap_days >= 1
    for beat in ch2.beats:
        assert set(beat.moments) == {"rest", "startup", "return"}


def test_each_ch2_beat_says_at_most_eight_lines():
    ch2 = _story("ch2")
    for beat, choice in zip(ch2.beats, ("write", "great", None)):
        _assert_short(beat, _spoken_lines(beat))
        # 真的放一遍：说出口的句数（含配角）和文件里写的一样多，没有多冒出来一句
        sim, clk, stage = _make(StoryPlayer([ch2]), _moment(2027, 3, 3))
        assert sim.start_scene(beat, clk())
        _play(sim, clk, stage, choose=choice)
        spoken = len(stage.pet_lines) + len(stage.snail_lines)
        assert spoken == _spoken_lines(beat), (beat.id, spoken)


def test_ch2_waits_a_day_between_letters_and_never_repeats():
    ch2 = _story("ch2")
    player = StoryPlayer([ch2])
    sim, clk, stage = _make(player, _moment(2027, 3, 2))
    sim.adopted_at = "2027-02-28T09:00:00"

    assert sim.story_due("rest", _moment(2027, 3, 1)) is None  # 才领养两天：还早

    first = sim.story_due("rest", clk())  # 3 月 2 日：第一封信
    assert first is not None and first.id == "ch2_blank"
    assert sim.start_scene(first, clk())
    _play(sim, clk, stage, choose="write")
    assert "ch2_blank" in player.seen
    assert player.seen_at["ch2_blank"].startswith("2027-03-02")  # 记得是哪天收到的

    # 同一天不会有第二封；第二天来第二封；第三天来第三封。三封信分三天到
    assert sim.story_due("rest", _moment(2027, 3, 2, 23, 30)) is None
    second = sim.story_due("rest", _next_day(sim, clk))
    assert second is not None and second.id == "ch2_report"
    assert sim.start_scene(second, clk())
    _play(sim, clk, stage, choose="great")
    assert sim.story_due("rest", _moment(2027, 3, 3, 20, 0)) is None
    third = sim.story_due("rest", _next_day(sim, clk))
    assert third is not None and third.id == "ch2_edge"
    assert sim.start_scene(third, clk())
    _play(sim, clk, stage)
    assert player.seen_at["ch2_edge"].startswith("2027-03-04")
    assert sim.story_due("rest", _moment(2027, 4, 4)) is None  # 三封都收过了，不再来


@pytest.mark.parametrize(
    "beat_id, choice, flag, item, other",
    [
        ("ch2_blank", "write", "ch2_write", "blank_paper", "star"),
        ("ch2_blank", "star", "ch2_star", "blank_paper", "write"),
        ("ch2_report", "great", "ch2_great", "letter_stamp", "more"),
        ("ch2_report", "more", "ch2_more", "letter_stamp", "great"),
    ],
)
def test_both_choices_are_remembered_and_neither_is_punished(beat_id, choice, flag, item, other):
    ch2 = _story("ch2")
    beat = next(b for b in ch2.beats if b.id == beat_id)
    player = StoryPlayer([ch2])
    sim, clk, stage = _make(player, _moment(2027, 3, 3))
    bond_before = sim.bond.points
    assert sim.start_scene(beat, clk())
    _play(sim, clk, stage, choose=choice)

    assert player.choices_made[beat_id] == choice  # 记得你选了什么
    assert flag in player.flags and other not in player.flags  # 也记得由此定下的那件事
    assert item in player.items  # 不管怎么选，纪念物都给你
    assert sim.mood.current(clk()) != "sulking"  # 选哪个都不会委屈
    assert sim.bond.points >= bond_before  # 也不会扣羁绊

    # 存一次盘再读回来：还是记得
    restored = StoryPlayer([ch2], progress=player.progress())
    assert restored.choices_made[beat_id] == choice
    assert flag in restored.flags and restored.items == [item]


def test_skipping_a_choice_is_fine_too():
    ch2 = _story("ch2")
    player = StoryPlayer([ch2])
    sim, clk, stage = _make(player, _moment(2027, 3, 3))
    beat = ch2.beats[0]
    assert sim.start_scene(beat, clk())
    _play(sim, clk, stage)  # 一直不选：等够了就接着往下放，照样把纸给你
    assert beat.id in player.seen
    assert "blank_paper" in player.items
    assert not player.choices_made and not player.flags


def test_ch2_gives_exactly_two_keepsakes_for_the_pocket():
    ch2 = _story("ch2")
    assert set(ch2.items) == {"blank_paper", "letter_stamp"}
    player = StoryPlayer([ch2])
    sim, clk, stage = _make(player, _moment(2027, 3, 3))
    for beat, choice in zip(ch2.beats, ("write", "great", None)):
        assert sim.start_scene(beat, clk())
        _play(sim, clk, stage, choose=choice)
        _next_day(sim, clk)
    assert player.items == ["blank_paper", "letter_stamp"]
    pocket = player.keepsakes("zh")
    assert [name for _emoji, name in pocket] == ["空白信纸", "桌外邮票"]
    assert all(emoji for emoji, _name in player.keepsakes("en"))
    # 第三封信里没有新的纪念物：钩子留到下一章
    assert not any(step.give for step in ch2.beats[2].steps)


def test_ch2_ends_on_a_hook_without_revealing_the_answer():
    ch2 = _story("ch2")
    sim, clk, stage = _make(StoryPlayer([ch2]), _moment(2027, 3, 3))
    last = ch2.beats[2]
    assert sim.start_scene(last, clk())
    _play(sim, clk, stage)
    lines = _pet_lines_of(stage)
    assert "好像有人在喊谁的名字" in lines  # 钩子：屏幕那边有人在喊
    assert lines[-1] == "好了，今天班照常上"  # 日子照过，不吊着人
    # 真相留到下一章：一个字都不提
    everything = " ".join(step.say for beat in ch2.beats for step in beat.steps if step.say)
    for word in ("回声", "是谁", "原来", "真相"):
        assert word not in everything, word


def test_the_snail_never_speaks_off_stage_and_always_leaves():
    ch2 = _story("ch2")
    for beat, choice in zip(ch2.beats, ("write", "great", None)):
        sim, clk, stage = _make(StoryPlayer([ch2]), _moment(2027, 3, 3))
        assert sim.start_scene(beat, clk())
        _play(sim, clk, stage, choose=choice)
        kinds = [who for who, _what in stage.stage]
        assert "snail" in kinds
        first = kinds.index("snail")
        assert stage.stage[first][1] == "上场"  # 先上场
        exit_at = [i for i, (who, what) in enumerate(stage.stage) if what == "退场"]
        assert len(exit_at) == 1  # 退场一次，之后再没有它的话
        assert all(i <= exit_at[0] for i, (who, _what) in enumerate(stage.stage) if who == "snail")
        assert not stage.on_stage


def test_item_given_is_announced_once_per_keepsake():
    ch2 = _story("ch2")
    player = StoryPlayer([ch2])
    sim, clk, stage = _make(player, _moment(2027, 3, 3))
    given = []
    sim._bus.subscribe("pet.item_given", lambda e: given.append(e.data.get("item")))
    for beat, choice in zip(ch2.beats, ("write", "great", None)):
        assert sim.start_scene(beat, clk())
        _play(sim, clk, stage, choose=choice)
        _next_day(sim, clk)
    assert given == ["blank_paper", "letter_stamp"]
    # 回看不会再发一遍
    stage.reset()
    assert sim.replay_story("ch2_blank", clk())
    _play(sim, clk, stage)
    assert given == ["blank_paper", "letter_stamp"]
    assert player.items == ["blank_paper", "letter_stamp"]  # 口袋里还是那两件


# ---------------------------------------------------------------- 春节篇


def _spring(now: float, enabled: bool = True):
    story = _story("spring")
    festivals = FestivalEngine(enabled=enabled)
    player = StoryPlayer([story])
    sim, clk, stage = _make(player, now, festivals)
    return sim, clk, stage, player


def test_spring_letter_asks_once_and_each_answer_gets_its_own_follow_up():
    story = _story("spring")
    beat = story.beats[0]
    ask = next(step for step in beat.steps if step.choices)
    assert {choice.id for choice in ask.choices} == {"stay", "visit"}
    follow_ups = {}
    for choice, flag in (("stay", "spring_stay"), ("visit", "spring_visit")):
        sim, clk, stage, player = _spring(_moment(2027, 1, 23))
        due = sim.story_due("rest", clk())
        assert due is not None and due.id == "spring_letter"
        assert sim.start_scene(due, clk())
        _play(sim, clk, stage, choose=choice)
        assert player.choices_made["spring_letter"] == choice
        assert flag in player.flags
        assert "fu_sticker" in player.items  # 福字贴到屏幕角上了，两条线都有
        follow_ups[choice] = _pet_lines_of(stage)
        assert sim.mood.current(clk()) != "sulking"
        # 问一次就够；连配角的话算上也不长
        assert len([1 for _who, what in stage.stage if what not in ("上场", "退场")]) <= (
            MAX_LINES_PER_BEAT
        )
    assert "那我给那边写春联" in follow_ups["stay"]  # 留下：给家里写春联
    assert "看一眼，我就回来" not in follow_ups["stay"]
    assert "看一眼，我就回来" in follow_ups["visit"]  # 回去：看一眼就回
    assert "那我给那边写春联" not in follow_ups["visit"]
    for lines in follow_ups.values():
        replies = [text for text in lines if text in ("好，今年就在这儿", "嗯，我去去就回")]
        assert len(replies) == 1  # 你选的那一句它说出口了，另一句没有


def test_spring_follows_the_branch_on_new_years_eve_and_afterwards():
    # 留下：除夕说「一起守岁」，初几没有「我回来啦」
    sim, clk, stage, player = _spring(_moment(2027, 1, 23))
    assert sim.start_scene(sim.story_due("rest", clk()), clk())
    _play(sim, clk, stage, choose="stay")
    _next_day(sim, clk, days=13)
    assert time.localtime(clk()).tm_mon == 2 and time.localtime(clk()).tm_mday == 5
    eve = sim.story_due("rest", clk())
    assert eve is not None and eve.id == "spring_eve"
    stage.reset()  # 从这里起只记除夕这一段说的
    assert sim.start_scene(eve, clk())
    _play(sim, clk, stage)
    eve_lines = _pet_lines_of(stage)
    assert eve_lines[0] == "说好了，今晚一起守岁"
    assert "我去那边拜个年" not in eve_lines
    _next_day(sim, clk, days=2)
    assert sim.story_due("rest", clk()) is None
    assert "outside_candy" not in player.items

    # 回去：除夕说「去去就回」，初几带着糖回来
    sim, clk, stage, player = _spring(_moment(2027, 1, 23))
    assert sim.start_scene(sim.story_due("rest", clk()), clk())
    _play(sim, clk, stage, choose="visit")
    _next_day(sim, clk, days=13)
    stage.reset()
    assert sim.start_scene(sim.story_due("rest", clk()), clk())
    _play(sim, clk, stage)
    eve_lines = _pet_lines_of(stage)
    assert eve_lines[0] == "我去那边拜个年，很快回"
    assert "一起守岁" not in eve_lines
    _next_day(sim, clk, days=2)
    back = sim.story_due("rest", clk())
    assert back is not None and back.id == "spring_back"
    stage.reset()
    assert sim.start_scene(back, clk())
    _play(sim, clk, stage)
    assert _pet_lines_of(stage)[0] == "我回来啦"
    assert "outside_candy" in player.items
    _next_day(sim, clk)
    assert sim.story_due("rest", clk()) is None  # 回来这一次就讲完了


def test_spring_eve_makes_sense_to_someone_who_missed_the_first_part():
    sim, clk, stage, player = _spring(_moment(2027, 2, 5))
    eve = sim.story_due("rest", clk())
    assert eve is not None and eve.id == "spring_eve"  # 没看过上篇也照样放
    assert sim.start_scene(eve, clk())
    _play(sim, clk, stage)
    lines = _pet_lines_of(stage)
    assert lines[0] == "今晚是除夕，我陪你守岁"
    assert not player.choices_made  # 没有问过你，也就不会提到「说好了」
    assert all("那边" not in text for text in lines)
    _assert_short(eve, len(stage.pet_lines) + len(stage.snail_lines))


def test_spring_stories_only_play_during_their_own_dates():
    sim, clk, stage, _player = _spring(_moment(2027, 1, 15))
    assert sim.story_due("rest", clk()) is None  # 年味还没到
    assert sim.story_due("rest", _moment(2027, 1, 22)) is not None
    sim.festivals.set_enabled(False)
    assert sim.story_due("rest", _moment(2027, 1, 23)) is None  # 关掉节日模式：节日篇也不放


def test_spring_keepsakes_are_named_in_both_languages():
    spring = _story("spring")
    assert set(spring.items) == {"fu_sticker", "outside_candy"}
    for item_id in ("fu_sticker", "outside_candy"):
        zh = parse_story(_raw("spring.json"), "zh").items[item_id].pocket("zh")
        en = parse_story(_raw("spring.json"), "en").items[item_id].pocket("en")
        assert zh[0] and zh[1] and en[1] and en[1] != zh[1]
