"""第 2 章「来信」、春节篇、第 4 章「回声之后」和「见习小日常」的内容验收：几段、几句、
前一章留的钩子接不接得上、选了之后记不记得、纪念物、叙事红线，以及剧情校验器
（scripts/story_check.py）查得出常见的错误。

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


def _make(story, now: float, festivals=None, character=None):
    clk = Clock(now)
    stage = Stage()
    sim = PetSim(
        sink=stage,
        bus=EventBus(),
        rng=random.Random(7),
        clock=clk,
        story=story,
        festivals=festivals,
        character=character,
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
    assert [path.name for path in files] == [
        "ch1.json",
        "ch2.json",
        "ch3.json",
        "ch4.json",
        "ch4_daily.json",
        "ch5.json",
        "ch6.json",
        "spring.json",
    ]  # 按文件名排序读入：小日常和第 5、6 章的文件名让它们排在该排的位置上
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


# ---------------------------------------------------------------- 第 4 章「回声之后」

# 第 3 章三段各是哪天看的。最后一段看完，第 4 章隔一天的黄昏才开口
CH3_SEEN_ON = {
    beat: f"2027-03-{day:02d}T18:00:00"
    for beat, day in zip(("ch3_left", "ch3_name", "ch3_secret"), (5, 6, 7))
}
THE_DAY_AFTER = _moment(2027, 3, 8, 18)


def _after_ch3(flags=()):
    """第 3 章看完了的一只，钟停在第二天的黄昏。``flags`` 是你在前面怎么选的。"""
    player = StoryPlayer(
        [_story("ch3"), _story("ch4"), _story("spring")],
        progress={
            "seen": list(CH3_SEEN_ON),
            "seen_at": dict(CH3_SEEN_ON),
            "flags": dict.fromkeys(flags, 0.0),
        },
    )
    sim, clk, stage = _make(player, THE_DAY_AFTER)
    return sim, clk, stage, player


def test_ch4_picks_up_what_ch3_left_open_at_the_next_dusk():
    ch4 = _story("ch4")
    assert [beat.id for beat in ch4.beats] == ["ch4_truth", "ch4_stay"]
    assert ch4.beats[0].after_beat == ("ch3_secret",), "接着第 3 章最后一段讲，不是排到就讲"
    sim, clk, stage, player = _after_ch3()

    # 第 3 章看完的那天不再讲；第二天中午也不讲，等到黄昏
    assert sim.story_due("rest", _moment(2027, 3, 7, 20)) is None
    assert sim.story_due("rest", _moment(2027, 3, 8, 12)) is None
    assert player.waiting(), "说开之前，它还朝着那边听：第 3 章留的悬念还在"

    truth = sim.story_due("rest", clk())
    assert truth is not None and truth.id == "ch4_truth"
    assert sim.start_scene(truth, clk())
    _play(sim, clk, stage)
    lines = _pet_lines_of(stage)
    assert lines[0] == "想说的话，我想好了", "它说过「等我想好了，第一个告诉你」"
    for answer in (  # 有人喊的「阿回」是谁、那边要它做什么
        "阿回，是我的名字",
        "学满一百天，得回去交手记",
        "那边，是在喊我回去",
    ):
        assert answer in lines, answer
    _assert_short(truth, len(lines))
    assert not player.waiting(), "说开了，不再只是听着"

    # 第二天黄昏接着讲它怎么选；讲完了不再来
    assert sim.story_due("rest", _moment(2027, 3, 8, 20)) is None
    assert sim.story_due("rest", _moment(2027, 3, 9, 12)) is None
    stay = sim.story_due("rest", _next_day(sim, clk))
    assert stay is not None and stay.id == "ch4_stay"
    stage.reset()
    assert sim.start_scene(stay, clk())
    _play(sim, clk, stage, choose="stay")
    assert player.seen[-2:] == ["ch4_truth", "ch4_stay"]
    assert sim.story_due("rest", _moment(2027, 4, 1, 18)) is None


def test_ch4_truth_answers_the_way_you_left_ch3():
    secret = _story("ch3").beats[-1]
    ask = next(step for step in secret.steps if step.choices)
    answers = {  # 你在第 3 章最后怎么选的 → 它这时候先回你哪一句
        "ask": ("你问过的，这就说", "你等着的，我记着呢"),
        "wait": ("你等着的，我记着呢", "你问过的，这就说"),
    }
    assert {choice.id for choice in ask.choices} == set(answers)
    for choice in ask.choices:
        heard, not_heard = answers[choice.id]
        sim, clk, stage, _player = _after_ch3([choice.flag])
        assert sim.start_scene(sim.story_due("rest", clk()), clk())
        _play(sim, clk, stage)
        lines = _pet_lines_of(stage)
        assert heard in lines and not_heard not in lines, (choice.id, lines)
        _assert_short(secret, len(lines))

    # 当时没选：两句都不提，别的照说
    sim, clk, stage, _player = _after_ch3()
    assert sim.start_scene(sim.story_due("rest", clk()), clk())
    _play(sim, clk, stage)
    lines = _pet_lines_of(stage)
    assert "你问过的，这就说" not in lines and "你等着的，我记着呢" not in lines
    assert "阿回，是我的名字" in lines


NEW_YEAR = {  # 春节篇里你怎么选的 → 第 4 章见到你时的第一句
    "spring_stay": "过年你说留下，我留下了",
    "spring_visit": "过年回去，我又回来了",
    None: "喊了这么多天，我没应声",  # 没赶上春节篇，或者当时没选
}


def test_ch4_greets_you_differently_depending_on_how_you_spent_the_new_year():
    ch4, spring = _story("ch4"), _story("spring")
    stay = ch4.beats[1]
    offered = {choice.flag for step in spring.beats[0].steps for choice in step.choices}
    assert offered == {"spring_stay", "spring_visit"}, "第 4 章认的是春节篇真会记下的标记"
    for flag, greeting in NEW_YEAR.items():
        player = StoryPlayer([ch4, spring])
        if flag:
            player.note(flag, 0.0)
        sim, clk, stage = _make(player, _moment(2027, 3, 10))
        assert sim.start_scene(stay, clk())
        _play(sim, clk, stage, choose="stay")
        lines = _pet_lines_of(stage)
        assert lines[0] == greeting, (flag, lines)
        for other, text in NEW_YEAR.items():
            if other != flag:
                assert text not in lines, text
        # 汇合以后谁都一样：真相说开了，它选择留下
        assert lines[1:] == [
            "那边喊我，我没回去",
            "我还没学完",
            "其实，是想留在这里",
            "好，这话我记下了",
            "往后，换我替你搭把手",
            "好了，我就在老地方",
        ]
        _assert_short(stay, len(lines))


@pytest.mark.parametrize(
    "choice, flag, reply, other",
    [
        ("stay", "ch4_welcome", "好，这话我记下了", "ch4_one_of_us"),
        ("home", "ch4_one_of_us", "那我更不走了", "ch4_welcome"),
    ],
)
def test_whatever_you_say_when_it_stays_is_remembered_and_costs_nothing(choice, flag, reply, other):
    ch4 = _story("ch4")
    stay = ch4.beats[1]
    player = StoryPlayer([ch4])
    sim, clk, stage = _make(player, _moment(2027, 3, 10))
    bond_before = sim.bond.points
    assert sim.start_scene(stay, clk())
    _play(sim, clk, stage, choose=choice)

    assert player.choices_made["ch4_stay"] == choice
    assert flag in player.flags and other not in player.flags
    assert reply in _pet_lines_of(stage)
    assert sim.mood.current(clk()) != "sulking"
    assert sim.bond.points >= bond_before
    restored = StoryPlayer([ch4], progress=player.progress())
    assert restored.choices_made["ch4_stay"] == choice and flag in restored.flags
    # 你说的这句话不改变后面的剧情：这一章里没有一步看这两个标记
    gates = {name for step in stay.steps for name in step.if_flag + step.if_not_flag}
    assert not gates & {flag, other}


def test_saying_nothing_when_it_stays_is_fine_too():
    ch4 = _story("ch4")
    stay = ch4.beats[1]
    player = StoryPlayer([ch4])
    sim, clk, stage = _make(player, _moment(2027, 3, 10))
    assert sim.start_scene(stay, clk())
    _play(sim, clk, stage)  # 一直不选：等够了接着往下放
    lines = _pet_lines_of(stage)
    assert "好，这话我记下了" not in lines and "那我更不走了" not in lines
    assert lines[-2:] == ["往后，换我替你搭把手", "好了，我就在老地方"]
    assert "ch4_stay" in player.seen and not player.choices_made and not player.flags


def test_skipping_a_ch4_beat_leaves_a_recap_for_the_next_one():
    ch4 = _story("ch4")
    truth, stay = ch4.beats
    assert truth.recap == "阿回是我，满百天得回去"
    assert stay.recap == "我没回去，我想留在这里"
    player = StoryPlayer([ch4])
    assert player.recap_for(stay) == (), "好好看完的：不用补"
    player.note_skipped("ch4_truth")
    assert player.recap_for(stay) == (truth.recap,), "跳过了真相，它留下来了也说得通"


# ---------------------------------------------------------------- 「见习小日常」

DAILY = {
    "ch4_daily_note": ["冰冰问：陪伴先学什么", "我回了：先学会待着", "待着这件事，跟你学的"],
    "ch4_daily_self": ["学长问：手记写到哪儿了", "我写了：在学怎么待着", "这一课，是跟你学的"],
}
CH4_SEEN_ON = ("2027-03-06T18:00:00", "2027-03-07T18:00:00")  # 第 4 章两段是哪两天看的


def _after_ch4(character=None, festivals=None):
    """第 4 章讲完了的一只，钟停在第二天中午。"""
    player = StoryPlayer(
        [_story("ch4"), _story("ch4_daily")],
        progress={
            "seen": ["ch4_truth", "ch4_stay"],
            "seen_at": dict(zip(["ch4_truth", "ch4_stay"], CH4_SEEN_ON)),
        },
    )
    sim, clk, stage = _make(player, _moment(2027, 3, 8, 12), festivals, character=character)
    return sim, clk, stage, player


def test_daily_notes_are_two_or_three_lines_with_nothing_to_click():
    daily = _story("ch4_daily")
    assert [beat.id for beat in daily.beats] == list(DAILY)
    for beat in daily.beats:
        assert [step.say for step in beat.steps if step.say] == DAILY[beat.id]
        assert 2 <= len(DAILY[beat.id]) <= 3
        assert beat.after_beat == ("ch4_stay",) and beat.gap_days >= 1, "垫在第 4 章后面，隔一天"
        assert beat.avoid_festival and not beat.seasonal, "不是节日篇，但让节日的话先说"
        assert not (beat.hours or beat.min_level or beat.needs_flag), "平常日子就能放"
        assert not any(step.choices or step.give for step in beat.steps), "不问、不送东西"
        mine = beat.id == "ch4_daily_note"
        assert beat.for_character("cat") is mine  # 别的角色收到冰冰的条子
        assert beat.for_character("penguin") is not mine  # 冰冰自己收到的是另一段
        assert beat.for_character("fox") is mine  # 后来见习的小狐狸是企鹅的同学，也收条子


def test_daily_notes_wait_for_ch4_and_let_the_festivals_speak_first():
    engine = FestivalEngine(enabled=True)
    sim, clk, stage, _player = _after_ch4(festivals=engine)
    note = sim.story_due("rest", clk())
    assert note is not None and note.id == "ch4_daily_note", "第 4 章讲完隔一天就放，不看钟点"
    pi_day = _moment(2027, 3, 14, 12)
    assert any(ev.id == "pi_day" for ev in engine.active(pi_day)), "这一天确实有节日在档"
    assert sim.story_due("rest", pi_day) is None, "有节日在档：让节日的话先说"
    assert sim.story_due("rest", _moment(2027, 3, 15, 12)) is note, "节过了接着排，不会错过"
    assert sim.story_due("rest", _moment(2027, 3, 7, 12)) is None, "第 4 章才讲完的当天不放"
    assert sim.start_scene(note, clk())
    _play(sim, clk, stage)
    assert _pet_lines_of(stage) == DAILY["ch4_daily_note"]


@pytest.mark.parametrize(
    "character, mine, theirs",
    [
        ("cat", "ch4_daily_note", "ch4_daily_self"),
        ("duck", "ch4_daily_note", "ch4_daily_self"),
        ("penguin", "ch4_daily_self", "ch4_daily_note"),
    ],
)
def test_each_pet_only_hears_the_note_written_for_it(character, mine, theirs):
    sim, clk, stage, player = _after_ch4(character=character)
    due = sim.story_due("rest", clk())
    assert due is not None and due.id == mine
    assert sim.start_scene(due, clk())
    _play(sim, clk, stage)
    assert _pet_lines_of(stage) == DAILY[mine]
    assert player.replayable()[-1] is due, "回看故事里有它"
    # 另一段不是给这只写的：让路，不挡着，也不算看过
    assert sim.story_due("rest", _moment(2027, 4, 1, 12)) is None
    assert theirs not in player.seen
    # 换了一只，第二天另一段轮到它
    assert sim.set_character("penguin" if character != "penguin" else "duck", clk())
    other = sim.story_due("rest", _next_day(sim, clk))
    assert other is not None and other.id == theirs
    stage.reset()  # 变身时它说了句别的，从这里起只记这一段的
    assert sim.start_scene(other, clk())
    _play(sim, clk, stage)
    assert _pet_lines_of(stage) == DAILY[theirs]


# ---------------------------------------------------------------- 第 5 章「同行」

# 第 4 章、见习小日常是哪几天看的。第 5 章隔两天开口：中间垫着小日常的那一天
CH5_BASE_SEEN = {
    "ch4_truth": "2027-03-06T18:00:00",
    "ch4_stay": "2027-03-07T18:00:00",
    "ch4_daily_note": "2027-03-08T18:00:00",
}


def _after_the_daily(flags=()):
    """第 4 章连同小日常都看完了的一只，钟停在隔满两天的中午。``flags`` 是你答应它怎么守。"""
    player = StoryPlayer(
        [_story("ch4"), _story("ch4_daily"), _story("ch5")],
        progress={
            "seen": list(CH5_BASE_SEEN),
            "seen_at": dict(CH5_BASE_SEEN),
            "flags": dict.fromkeys(flags, 0.0),
        },
    )
    sim, clk, stage = _make(player, _moment(2027, 3, 10, 12))
    return sim, clk, stage, player


def test_ch5_picks_up_the_promise_two_days_later():
    ch5 = _story("ch5")
    assert [beat.id for beat in ch5.beats] == ["ch5_time", "ch5_watch"]
    assert ch5.beats[0].after_beat == ("ch4_stay",), "接着第 4 章最后那段讲"
    sim, clk, stage, player = _after_the_daily()

    # 隔两个日历日才开口（中间垫着小日常的那一天）
    assert sim.story_due("rest", _moment(2027, 3, 8, 20)) is None
    beat = sim.story_due("rest", _moment(2027, 3, 9, 12))
    assert beat is not None and beat.id == "ch5_time"
    assert sim.start_scene(beat, clk())
    _play(sim, clk, stage, choose="remind")
    lines = _pet_lines_of(stage)
    assert lines[0] == "上次说的搭把手", "接的是「往后，换我替你搭把手」那句"
    assert "时间，我来替你看着" in lines
    assert player.flags.get("ch5_remind"), "答应了到点吱一声"
    _assert_short(beat, len(lines))

    # 第二天守旗那段；讲完了章就完了
    stage.reset()
    watch = sim.story_due("rest", _next_day(sim, clk))
    assert watch is not None and watch.id == "ch5_watch"
    assert any(step.do == "guard" for step in watch.steps), "守旗的姿势要摆出来"
    assert sim.start_scene(watch, clk())
    _play(sim, clk, stage)
    lines = _pet_lines_of(stage)
    assert "到点吱一声，不催" in lines and "你歇下来，我再吱声" not in lines
    assert "数满一百天，就要交了" in lines, "章末的钩子指向一百天"
    assert "ch5_watch" in player.seen, "守旗那段看过了，专注时才真的守起来"
    assert sim.story_due("rest", _moment(2027, 4, 1, 12)) is None


def test_ch5_keeps_watch_the_way_you_asked():
    """两条答应的路都温柔：到点吱一声、悄悄守着，各说各的那句；
    一个都没答应（回看、或者没点选项）两句都不说，守旗照样算数。"""
    for flags, said, not_said in (
        (["ch5_remind"], "到点吱一声，不催", "你歇下来，我再吱声"),
        (["ch5_quiet"], "你歇下来，我再吱声", "到点吱一声，不催"),
        ([], "守着一面小旗子", None),
    ):
        player = StoryPlayer(
            [_story("ch4"), _story("ch4_daily"), _story("ch5")],
            progress={
                "seen": [*CH5_BASE_SEEN, "ch5_time"],
                "seen_at": dict(CH5_BASE_SEEN, ch5_time="2027-03-09T18:01:00"),
                "flags": dict.fromkeys(flags, 0.0),
            },
        )
        sim, clk, stage = _make(player, _moment(2027, 3, 10, 12))
        watch = sim.story_due("rest", clk())
        assert watch is not None and watch.id == "ch5_watch", flags
        assert sim.start_scene(watch, clk())
        _play(sim, clk, stage)
        lines = _pet_lines_of(stage)
        assert said in lines, (flags, lines)
        if not_said is None:
            assert "到点吱一声，不催" not in lines and "你歇下来，我再吱声" not in lines
        else:
            assert not_said not in lines, (flags, lines)
