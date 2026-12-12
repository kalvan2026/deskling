"""剧情场景播放器 v0 + 第 1 章「安家」：触发条件、跳过不再放、回看、红线检查。"""

from __future__ import annotations

import random
import time

import pytest

from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.signals import OwnerContext
from deskling.behavior.sim import Bounds, PetSim
from deskling.behavior.story import (
    GUILT_WORDS,
    STEP_KINDS,
    StoryPlayer,
    load_stories,
    parse_story,
    stamp_of,
    validate_story,
)
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus


class _Clock:
    def __init__(self, t: float = 1_796_428_800.0) -> None:  # 固定起点
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> float:
        self.t += dt
        return self.t


class _Sink:
    def __init__(self) -> None:
        self.said = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def call(self) -> None:
        pass


def test_ch1_loads_and_respects_10_lines_and_14_char_limit():
    stories = load_stories(lang="zh")
    assert stories
    ch1 = next(s for s in stories if s.id == "ch1")
    assert len(ch1.beats) == 3
    total_lines = 0
    for beat in ch1.beats:
        for step in beat.steps:
            if step.say:
                total_lines += 1
                assert len(step.say) <= 14, step.say
    assert total_lines <= 10


def test_story_plays_skips_and_replays():
    stories = load_stories(lang="zh")
    player = StoryPlayer(stories)
    clk = _Clock()
    sink = _Sink()
    bus = EventBus()
    sim = PetSim(sink=sink, bus=bus, rng=random.Random(1), clock=clk, story=player)
    sim.adopted_at = "2026-12-04T10:00:00"
    bounds = Bounds(0, 800, 600)

    # 陪伴未满 1 小时：不触发
    assert sim.story_due("rest", clk()) is None

    # 陪伴满 1 小时：触发第 1 段
    sim.stats.record_accompany(3600.0, clk(), active=True)
    beat = sim.story_due("rest", clk())
    assert beat is not None and beat.id == "ch1_first_hour"
    assert sim.start_scene(beat, clk())
    assert sim.in_scene
    assert sink.said

    # 中途摸一下跳过：记为看过，不再触发
    sim.interrupt(clk.advance(0.5))
    assert not sim.in_scene
    assert "ch1_first_hour" in player.seen
    assert sim.story_due("rest", clk()) is not beat

    # 可以回看
    assert sim.replay_story("ch1_first_hour", clk())
    assert sim.in_scene
    for _ in range(200):
        clk.advance(0.1)
        sim.step(clk(), bounds)
        if not sim.in_scene:
            break
    assert not sim.in_scene


# ====================================================================
# 引擎细化：解析、校验、配角、选项、隔几天、节日门控
# 时间全部是 2027 年的固定时间戳；剧情都是临时拼的字典，不依赖章节文件。
# ====================================================================
SCREEN = Bounds(0, 1920, 1080)
DAY = 86400


def _at(year, month, day, hour=12, minute=0, second=0):
    """本地时间的某个时刻。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


NOON = _at(2027, 1, 13, 12)  # 周三正午
EVE = _at(2027, 2, 5)  # 除夕


def _line(text, **extra):
    """一句站着说的台词，可以带别的字段。"""
    step = {"do": "idle", "say": text}
    step.update(extra)
    return step


def _beat(bid, scene, **trigger):
    beat = {"id": bid, "title": bid, "scene": scene}
    if trigger:
        beat["trigger"] = trigger
    return beat


def _story(*beats, **extra):
    """一份最小的章节：id 是 t，片段随手拼。"""
    data = {"id": "t", "title": "测试", "beats": list(beats)}
    data.update(extra)
    return data


def _check(scene, **extra):
    """校验一份只有一个片段的章节。"""
    return validate_story(_story(_beat("b1", scene), **extra))


class _Stage(_Sink):
    """接住话、叫声和配角的表演，另外把事件总线上的事件按顺序记下来。"""

    def __init__(self) -> None:
        super().__init__()
        self.events = []
        self.acting = []  # 配角的表演：(npc_enter / npc_say / npc_exit, …)

    def call(self) -> None:
        pass

    def npc_enter(self, npc):
        self.acting.append(("npc_enter", npc))
        return 1700  # 配角的小窗开在右边

    def npc_say(self, npc, text):
        self.acting.append(("npc_say", npc, text))

    def npc_exit(self, npc):
        self.acting.append(("npc_exit", npc))

    def of(self, name):
        return [e for e in self.events if e.type == name]

    def data(self, name):
        return [e.data for e in self.of(name)]


def _pet(data, t=NOON, cfg=None, **kwargs):
    """一只带着一段剧情的小家伙，站在屏幕中间。返回 (sim, player, stage, clock)。"""
    player = StoryPlayer([parse_story(data, "zh")])
    clk = _Clock(t)
    stage = _Stage()
    bus = EventBus()
    bus.subscribe_all(stage.events.append)
    options = {
        "sink": stage,
        "bus": bus,
        "rng": random.Random(7),
        "clock": clk,
        "story": player,
        "config": config_from_dict(cfg or {}, env={}),
    }
    options.update(kwargs)
    sim = PetSim(**options)
    sim.PAUSE_CHANCE = 0.0
    sim.place_at(960, SCREEN.bottom + 1)
    return sim, player, stage, clk


def _play(sim, clk, seconds=120.0, step=0.1, until=None):
    """把正在放的这段剧情放完（最多 seconds 秒）。返回用了多少秒。"""
    start = clk()
    for _ in range(int(round(seconds / step))):
        clk.advance(step)
        sim.step(clk(), SCREEN)
        if not sim.in_scene or (until is not None and until()):
            break
    return clk() - start


# ---------------------------------------------------------------- 解析
class TestParsing:
    def test_every_kind_of_step_is_recognized(self):
        story = parse_story(_story(_beat("b", [{"do": kind} for kind in STEP_KINDS])))
        (beat,) = story.beats
        assert tuple(step.do for step in beat.steps) == STEP_KINDS, "每一种动作都要认得"

    def test_all_the_fields_are_read(self):
        data = {
            "id": "f",
            "title": {"zh": "早晨", "en": "Morning"},
            "items": {"paper_star": {"emoji": "⭐", "zh": "纸星星", "en": "Paper star"}},
            "beats": [
                {
                    "id": "b",
                    "title": {"zh": "一段", "en": "One"},
                    "trigger": {
                        "moments": ["rest"],
                        "after_minutes": 60,
                        "after_days": 1,
                        "gap_days": 1,
                        "needs_flag": "first_return",
                        "forbids_flag": "gone",
                        "festival": "spring_eve",
                    },
                    "scene": [
                        {"do": "walk_left", "distance": 60, "hold": 4.5},
                        {"do": "idle", "say": "今天想跟你说件事"},
                        {"do": "npc_enter", "npc": "snail"},
                        {"who": "snail", "say": "慢慢来，不急"},
                        {"do": "go_edge", "edge": "left"},
                        {
                            "do": "idle",
                            "say": "你选哪个？",
                            "choices": [
                                {
                                    "id": "tea",
                                    "label": "喝茶",
                                    "flag": "ch2_tea",
                                    "reply": "那我泡茶",
                                },
                                {"id": "walk", "label": "散步", "flag": "ch2_walk"},
                            ],
                        },
                        {"do": "idle", "say": "茶还是热的", "if_flag": "ch2_tea"},
                        {"do": "idle", "say": "风很舒服", "if_not_flag": ["ch2_tea", "ch2_rain"]},
                        {"do": "hearts", "give": "paper_star"},
                    ],
                }
            ],
        }
        story = parse_story(data, "zh")
        (beat,) = story.beats
        assert (story.id, story.title, beat.title) == ("f", "早晨", "一段")
        walk, plain, enter, snail, edge, ask, tea, wind, gift = beat.steps
        assert (walk.do, walk.distance, walk.hold) == ("walk_left", 60, 4.5)
        assert plain.say == "今天想跟你说件事"
        assert (enter.do, enter.npc) == ("npc_enter", "snail")
        assert (snail.who, snail.npc, snail.say) == ("snail", "snail", "慢慢来，不急")
        assert (edge.do, edge.edge) == ("go_edge", "left")
        assert [(c.id, c.label, c.flag, c.reply) for c in ask.choices] == [
            ("tea", "喝茶", "ch2_tea", "那我泡茶"),
            ("walk", "散步", "ch2_walk", ""),
        ]
        assert tea.if_flag == ("ch2_tea",) and wind.if_not_flag == ("ch2_tea", "ch2_rain")
        assert gift.give == "paper_star"
        assert (beat.moments, beat.after_minutes, beat.after_days, beat.gap_days) == (
            ("rest",),
            60.0,
            1,
            1,
        )
        assert (beat.needs_flag, beat.forbids_flag, beat.festival) == (
            "first_return",
            "gone",
            "spring_eve",
        )
        assert beat.seasonal
        item = story.items["paper_star"]
        assert (item.label("zh"), item.label("en"), item.pocket("zh")) == (
            "纸星星",
            "Paper star",
            ("⭐", "纸星星"),
        )
        english = parse_story(data, "en")
        assert (english.title, english.beats[0].title) == ("Morning", "One"), "要英文给英文"

    @pytest.mark.parametrize(
        "bad",
        [
            None,
            42,
            "一句话",
            [],
            {},
            {"title": "没有 id"},
            {"id": "  "},
            {"id": "e"},
            {"id": "e", "beats": []},
            {"id": "e", "beats": "不是数组"},
            {"id": "e", "beats": [1, None, {"title": "没有 id"}]},
        ],
    )
    def test_junk_gives_no_story_and_never_raises(self, bad):
        assert parse_story(bad) is None

    def test_broken_beats_and_steps_are_skipped_and_the_rest_survives(self):
        story = parse_story(
            {
                "id": "j",
                "beats": [
                    {
                        "id": "ok",
                        "scene": [
                            {"do": "fly"},
                            "不是一步",
                            None,
                            {"do": "idle", "say": "长" * 15},
                            {"say": "不写动作也算发呆"},
                        ],
                    },
                    7,
                    {"scene": [{"do": "idle"}]},  # 没有 id
                    {"id": "empty", "scene": "不是数组"},
                ],
            }
        )
        assert [beat.id for beat in story.beats] == ["ok", "empty"]
        first, second = story.beats
        assert [(step.do, step.say) for step in first.steps] == [
            ("idle", ""),
            ("idle", "不写动作也算发呆"),
        ], "写坏的那一步跳过，太长的那句不念，其余照留"
        assert second.steps == () and second.title == "empty", "片段没内容也留着，标题用 id"

    def test_odd_values_fall_back_to_sensible_defaults(self):
        story = parse_story(
            _story(
                _beat(
                    "b",
                    [
                        {"do": "go_edge", "edge": "up"},
                        {"do": "idle", "say": "谁在说", "who": "cat"},
                        {"who": "snail", "say": "配角的话"},
                        {
                            "do": "idle",
                            "choices": [
                                {"id": "a", "label": "甲"},
                                {"id": "b", "label": "乙"},
                                {"id": "c", "label": "丙"},
                                {"id": "", "label": "丁"},
                                3,
                            ],
                        },
                        {"do": "walk_right", "distance": "六十"},
                        {"do": "idle", "hold": 0},
                    ],
                    moments=["nap", "rest"],
                )
            )
        )
        (beat,) = story.beats
        edge, voice, snail, ask, walk, brief = beat.steps
        assert beat.moments == ("rest",), "不认识的时刻丢掉"
        assert edge.edge == "right", "不认识的边当作右边"
        assert voice.who == "pet", "不认识的说话人当作桌宠"
        assert (snail.who, snail.npc, snail.do) == ("snail", "snail", "idle"), (
            "配角说话，配角自动补上"
        )
        assert [c.id for c in ask.choices] == ["a", "b", "c"], "只留前三个，写坏的不要"
        assert walk.distance == 36, "写坏的距离用默认值"
        assert brief.hold == 1.0, "一步至少停一秒"


# ---------------------------------------------------------------- 校验
class TestValidation:
    def test_a_clean_story_passes_the_strict_check(self):
        data = _story(
            _beat(
                "b1",
                [
                    {"do": "walk_left", "distance": 60},
                    _line("今天想跟你说件事"),
                    {"do": "npc_enter", "npc": "snail"},
                    {"who": "snail", "say": "慢慢来，不急"},
                    {"do": "npc_exit", "npc": "snail"},
                    _line(
                        "你选哪个？",
                        choices=[
                            {"id": "tea", "label": "喝茶", "reply": "那我泡茶"},
                            {"id": "walk", "label": "散步"},
                        ],
                    ),
                    {"do": "hearts", "give": "paper_star"},
                ],
                moments=["rest"],
                after_minutes=60,
            ),
            items={"paper_star": {"emoji": "⭐", "zh": "纸星星", "en": "Paper star"}},
        )
        assert validate_story(data) == []
        assert validate_story(data, strict=True) == []

    @pytest.mark.parametrize(
        "scene, message",
        [
            ([_line("第一句"), {"do": "fly"}], "beats[0].scene[1].do: 不认识的动作 'fly'"),
            ([_line("第一句", who="cat")], "beats[0].scene[0].who: 不认识的说话人 'cat'"),
            ([{"do": "go_edge", "edge": "up"}], "beats[0].scene[0].edge: 只能是 left 或 right"),
            ([{"do": "npc_enter"}], "beats[0].scene[0].npc: 配角上场 / 退场要写 npc"),
            ([{"do": "npc_enter", "npc": "fox"}], "beats[0].scene[0].npc: 不认识的配角 'fox'"),
            (
                [
                    _line(
                        "选一个",
                        choices=[
                            {"id": "a", "label": "甲"},
                            {"id": "b", "label": "乙"},
                            {"id": "c", "label": "丙"},
                            {"id": "d", "label": "丁"},
                        ],
                    )
                ],
                "beats[0].scene[0].choices: 最多 3 个选项",
            ),
            ([_line("选一个", choices=[])], "beats[0].scene[0].choices: 必须是非空数组"),
            (
                [_line("选一个", choices=[{"label": "没有编号"}])],
                "beats[0].scene[0].choices[0]: 缺少 id",
            ),
            ([_line("选一个", choices=[{"id": "a"}])], "beats[0].scene[0].choices[0]: 缺少 label"),
            (
                [_line("选一个", choices=[{"id": "a", "label": "甲", "reply": "回" * 15}])],
                "beats[0].scene[0].choices[0].reply: 超过 14 字",
            ),
            ([_line("长" * 15)], "beats[0].scene[0].say: 中文超过 14 字（15 字）"),
            (
                [_line({"zh": "第一句", "en": "a" * 41})],
                "beats[0].scene[0].say: 英文超过 40 个字符",
            ),
            ([_line("第一句", if_flag=7)], "beats[0].scene[0].if_flag: 要写成字符串或字符串数组"),
            ([{"do": "idle"}] * 61, "beats[0].scene: 一步数太多（61，上限 60）"),
            (["不是一步"], "beats[0].scene[0]: 必须是对象"),
        ],
    )
    def test_mistakes_are_pointed_out_by_beat_and_step(self, scene, message):
        errors = validate_story(_story(_beat("b1", scene)))
        assert errors == [message], f"期望只报「{message}」，实际 {errors}"
        assert message in validate_story(_story(_beat("b1", scene)), strict=True)

    @pytest.mark.parametrize(
        "data, message",
        [
            (None, "顶层必须是 JSON 对象"),
            ({"beats": [_beat("b1", [_line("一")])]}, "缺少章节 id"),
            (_story(), "beats 必须是非空数组"),
            (_story({"title": "没有 id", "scene": [_line("一")]}), "beats[0]: 缺少 id"),
            (_story({"id": "b1"}), "beats[0].scene: 必须是非空数组"),
            (
                _story(_beat("b1", [_line("一")]), _beat("b1", [_line("二")])),
                "beats[1]: 重复的片段 id 'b1'",
            ),
            (
                _story(_beat("b1", [_line("一")], gap_days=-1)),
                "beats[0].trigger.gap_days: 必须是非负整数",
            ),
            (
                _story(_beat("b1", [_line("一")], moments=["nap"])),
                "beats[0].trigger.moments: 不认识的时刻 'nap'",
            ),
            (_story(_beat("b1", [_line("一")], weight=3)), "beats[0].trigger.weight: 不认识的字段"),
            (
                _story({"id": "b1", "scene": [_line("一")], "trigger": "不是对象"}),
                "beats[0].trigger: 必须是对象",
            ),
        ],
    )
    def test_structural_mistakes_are_named_too(self, data, message):
        assert validate_story(data) == [message]

    def test_a_line_of_exactly_fourteen_chars_is_fine_in_both_modes(self):
        fine = "这一句话正好十四个字不多不少"  # 14 个字
        assert len(fine) == 14
        data = _story(_beat("b1", [_line(fine), _line("长" * 15)]))
        expected = ["beats[0].scene[1].say: 中文超过 14 字（15 字）"]
        assert validate_story(data) == expected
        assert validate_story(data, strict=True) == expected

    def test_unknown_fields_are_only_reported_in_strict_mode(self):
        data = _story(_beat("b1", [_line("第一句", colour="red")]), author="某人")
        assert validate_story(data) == [], "普通模式不管多余的字段"
        assert sorted(validate_story(data, strict=True)) == sorted(
            [
                "顶层.author: 不认识的字段",
                "beats[0].scene[0].colour: 不认识的字段",
            ]
        )

    @pytest.mark.parametrize("word", GUILT_WORDS)
    def test_guilty_words_are_caught_in_strict_mode(self, word):
        data = _story(_beat("b1", [_line(f"{word}嘛")]))  # 拼一句短的，免得先撞上「超过 14 字」
        assert validate_story(data) == [], "普通模式不管用词"
        errors = validate_story(data, strict=True)
        assert f"beats[0].scene[0].say: 叙事红线，不要出现「{word}」" in errors, errors

    def test_guilty_words_in_choices_are_caught_too(self):
        data = _story(
            _beat(
                "b1", [_line("选一个", choices=[{"id": "a", "label": "对不起", "reply": "别走"}])]
            )
        )
        assert validate_story(data) == []
        assert sorted(validate_story(data, strict=True)) == [
            "beats[0].scene[0].choices[0].label: 叙事红线，不要出现「对不起」",
            "beats[0].scene[0].choices[0].reply: 叙事红线，不要出现「别走」",
        ]

    def test_a_talkative_beat_is_flagged_only_in_strict_mode(self):
        twelve = [_line(f"第{i}句") for i in range(12)]
        assert validate_story(_story(_beat("b1", twelve))) == []
        assert validate_story(_story(_beat("b1", twelve)), strict=True) == [], "十二句刚好"
        thirteen = twelve + [_line("第十三句")]
        assert validate_story(_story(_beat("b1", thirteen))) == []
        assert validate_story(_story(_beat("b1", thirteen)), strict=True) == [
            "beats[0]: 一段里说了 13 句，太长了（建议不超过 12 句）"
        ]
        # 带选项的一步算两句：问的那句，加上选了之后它回的那句
        ten_and_a_choice = [_line(f"第{i}句") for i in range(10)] + [
            _line("选一个", choices=[{"id": "a", "label": "甲"}])
        ]
        assert validate_story(_story(_beat("b1", ten_and_a_choice)), strict=True) == []
        eleven_and_a_choice = [_line(f"第{i}句") for i in range(11)] + [
            _line("选一个", choices=[{"id": "a", "label": "甲"}])
        ]
        assert validate_story(_story(_beat("b1", eleven_and_a_choice)), strict=True) == [
            "beats[0]: 一段里说了 13 句，太长了（建议不超过 12 句）"
        ]

    def test_a_keepsake_has_to_be_named(self):
        data = _story(_beat("b1", [{"do": "hearts", "give": "paper_star"}]))
        expected = ["t: 纪念物 'paper_star' 没有在 items 里起名字"]
        assert validate_story(data) == expected
        assert validate_story(data, strict=True) == expected, "两种模式都要报"
        data["items"] = {"paper_star": {"emoji": "⭐", "zh": "纸星星"}}
        assert validate_story(data, strict=True) == [], "起了名字就好"
        data["items"] = {"paper_star": {"emoji": "⭐"}}
        # 只写图标不写名字：图标不能顶替名字（不然口袋里显示的是 id）
        expected = ["items.paper_star: 缺少名字（zh 或 en）"]
        assert validate_story(data) == expected
        assert validate_story(data, strict=True) == expected
        data["items"] = {
            "paper_star": {"emoji": "⭐", "zh": 42, "en": None, "label": "顶替"},
            "other": {},
        }
        assert validate_story(data) == [
            "items.paper_star: 缺少名字（zh 或 en）",
            "items.other: 缺少名字（zh 或 en）",
        ], f"别的字段也顶替不了名字。实际 {validate_story(data)}"
        data["items"] = {"paper_star": {"zh": "   ", "en": "Paper star"}}
        assert validate_story(data) == [], "有一种语言的名字就够"


# ---------------------------------------------------------------- 配角、走到屏幕边
class TestOnStage:
    def test_the_snail_enters_speaks_and_leaves(self):
        sim, player, stage, clk = _pet(
            _story(
                _beat(
                    "snail_visit",
                    [
                        {"do": "npc_enter", "npc": "snail"},
                        {"who": "snail", "say": "慢慢来，不急"},
                        _line("谢谢你送来"),
                        {"do": "npc_exit", "npc": "snail"},
                    ],
                )
            )
        )
        sim.start_scene(player.find("snail_visit"), clk())
        assert stage.acting == [("npc_enter", "snail")], "配角一上场就通知画面"
        assert sim.dir == 1, "它转过身，朝着配角来的方向"
        _play(sim, clk)
        assert stage.acting == [
            ("npc_enter", "snail"),
            ("npc_say", "snail", "慢慢来，不急"),
            ("npc_exit", "snail"),
        ], "上场、说话、退场都交给画面层"
        assert stage.said == ["谢谢你送来"], "配角的话从配角的小窗里出，不进它的气泡"
        assert [(e.data["npc"], e.data["on"]) for e in stage.of("pet.npc")] == [
            ("snail", True),
            ("snail", False),
        ]

    def test_the_snail_is_brought_on_by_its_line_and_leaves_when_the_beat_ends(self):
        sim, player, stage, clk = _pet(
            _story(_beat("snail_chat", [{"who": "snail", "say": "有一封你的信"}, _line("我看看")]))
        )
        sim.start_scene(player.find("snail_chat"), clk())
        assert stage.acting == [
            ("npc_enter", "snail"),
            ("npc_say", "snail", "有一封你的信"),
        ], "没写上场：配角一开口就自己上场"
        _play(sim, clk)
        assert stage.acting[-1] == ("npc_exit", "snail"), "这段放完，配角自己退场"
        assert stage.of("pet.npc")[-1].data["on"] is False

    def test_go_edge_walks_to_the_edge_and_then_the_story_goes_on(self):
        sim, player, stage, clk = _pet(
            _story(_beat("edge", [{"do": "go_edge", "edge": "left"}, _line("到了")]))
        )
        sim.start_scene(player.find("edge"), clk())
        used = _play(sim, clk)
        assert used < 30, f"从屏幕中间走到左边用不了 30 秒：实际 {used:.1f} 秒"
        assert stage.said == ["到了"]
        assert sim.x <= SCREEN.left + 10, f"说下一句之前已经走到屏幕边：x={sim.x}"

    def test_go_edge_gives_up_after_thirty_seconds(self):
        sim, player, stage, clk = _pet(
            _story(_beat("edge", [{"do": "go_edge", "edge": "left"}, _line("到了")]))
        )
        sim.place_at(SCREEN.right - 20, SCREEN.bottom + 1)  # 从最右边走到最左边要 47 秒
        sim.start_scene(player.find("edge"), clk())
        used = _play(sim, clk, until=lambda: bool(stage.said))
        assert 29.5 <= used <= 30.5, f"走不到也不干等：30 秒就接着往下放。实际 {used:.1f} 秒"
        assert sim.x > SCREEN.left + 100, f"还没走到边（x={sim.x}）"
        assert stage.said == ["到了"]


# ---------------------------------------------------------------- 标记与纪念物
class TestFlagsAndKeepsakes:
    def _branch(self):
        return _story(
            _beat(
                "branch",
                [_line("茶还是热的", if_flag="ch_tea"), _line("风很舒服", if_not_flag="ch_tea")],
            )
        )

    def test_conditional_steps_follow_the_flags(self):
        sim, player, stage, clk = _pet(self._branch())
        sim.start_scene(player.find("branch"), clk())
        _play(sim, clk)
        assert stage.said == ["风很舒服"], "没选过喝茶：只说不喝茶的那句"

    def test_a_replay_follows_the_real_flags(self):
        sim, player, stage, clk = _pet(self._branch())
        sim.start_scene(player.find("branch"), clk())
        _play(sim, clk)
        player.note("ch_tea", clk())  # 后来你选了喝茶
        stage.said.clear()
        assert sim.replay_story("branch", clk())
        _play(sim, clk)
        assert stage.said == ["茶还是热的"], "回看按真实的标记走：这回是另一句"
        assert list(player.flags) == ["ch_tea"], "回看不动标记"

    def test_any_one_of_several_flags_is_enough(self):
        data = _story(
            _beat(
                "either",
                [_line("见过的", if_flag=["a", "b"]), _line("没见过的", if_not_flag=["a", "b"])],
            )
        )
        sim, player, stage, clk = _pet(data)
        player.note("b", NOON)
        sim.start_scene(player.find("either"), clk())
        _play(sim, clk)
        assert stage.said == ["见过的"], "if_flag 列了几个：有其中一个就做；if_not_flag 同理"

    def test_give_hands_out_a_keepsake_exactly_once(self):
        data = _story(
            _beat("gift", [{"do": "hearts", "give": "paper_star"}, _line("送你")]),
            _beat("again", [{"do": "hearts", "give": "paper_star"}]),
            items={"paper_star": {"emoji": "⭐", "zh": "纸星星", "en": "Paper star"}},
        )
        sim, player, stage, clk = _pet(data)
        sim.start_scene(player.find("gift"), clk())
        assert stage.data("pet.item_given") == [{"item": "paper_star"}], "发纪念物的时候发事件"
        _play(sim, clk)
        assert player.items == ["paper_star"] and player.progress()["items"] == ["paper_star"]
        assert player.keepsakes("zh") == [("⭐", "纸星星")], "口袋里显示得出来"
        stage.events.clear()
        assert sim.replay_story("gift", clk())
        _play(sim, clk)
        sim.start_scene(player.find("again"), clk())
        _play(sim, clk)
        assert stage.of("pet.item_given") == [], "已经有了：回看、再放一段都不发第二件"
        assert player.items == ["paper_star"]


# ---------------------------------------------------------------- 选项
def _asking():
    return _story(
        _beat(
            "ask",
            [
                _line(
                    "你选哪个？",
                    choices=[
                        {"id": "tea", "label": "喝茶", "flag": "ch_tea", "reply": "那我泡茶"},
                        {"id": "walk", "label": "散步", "flag": "ch_walk"},
                    ],
                ),
                _line("茶还是热的", if_flag="ch_tea"),
                _line("风很舒服", if_flag="ch_walk"),
            ],
        )
    )


class TestChoices:
    def test_the_choices_are_offered_with_a_timeout(self):
        sim, player, stage, clk = _pet(_asking())
        sim.start_scene(player.find("ask"), clk())
        assert stage.said == ["你选哪个？"]
        assert stage.data("pet.choices") == [
            {
                "beat": "ask",
                "options": [("tea", "喝茶"), ("walk", "散步")],
                "timeout": 45.0,
            }
        ]
        assert sim.choice_pending

    def test_an_unknown_choice_changes_nothing(self):
        sim, player, stage, clk = _pet(_asking())
        sim.start_scene(player.find("ask"), clk())
        assert sim.choose("nope", clk()) is False
        assert sim.choice_pending and player.choices_made == {}
        assert stage.of("pet.choice_made") == []

    @pytest.mark.parametrize(
        "choice, flag, reply, later",
        [("walk", "ch_walk", [], ["风很舒服"]), ("tea", "ch_tea", ["那我泡茶"], ["茶还是热的"])],
    )
    def test_choosing_is_remembered_and_that_branch_is_taken(self, choice, flag, reply, later):
        sim, player, stage, clk = _pet(_asking())
        sim.start_scene(player.find("ask"), clk())
        assert sim.choose(choice, clk()) is True
        assert not sim.choice_pending
        assert player.choices_made == {"ask": choice}, "记下你选了哪个"
        assert flag in player.flags, "选项的标记也记下"
        assert stage.data("pet.choice_made") == [{"beat": "ask", "choice": choice, "flag": flag}]
        _play(sim, clk)
        assert stage.said == ["你选哪个？"] + reply + later, (
            f"选「{choice}」：{'先回一句再' if reply else ''}走这一支。实际 {stage.said}"
        )
        assert player.progress()["choices"] == {"ask": choice}

    def test_skipping_the_choice_just_moves_on(self):
        sim, player, stage, clk = _pet(_asking())
        sim.start_scene(player.find("ask"), clk())
        assert sim.skip_choice(clk()) is True
        assert not sim.choice_pending
        _play(sim, clk)
        assert player.choices_made == {} and player.flags == {}, "没选：什么都不记"
        assert stage.said == ["你选哪个？"], "两支都不走"
        assert sim.skip_choice(clk()) is False, "没在等选择"

    def test_waiting_too_long_moves_on_without_a_choice(self):
        sim, player, stage, clk = _pet(_asking())
        sim.start_scene(player.find("ask"), clk())
        used = _play(sim, clk)
        assert 44.5 <= used <= 46.5, f"选项等你 45 秒，不选就接着往下放。实际 {used:.1f} 秒"
        assert not sim.in_scene and player.choices_made == {}
        assert stage.said == ["你选哪个？"]

    def test_a_replay_shows_no_choices_and_does_not_wait(self):
        sim, player, stage, clk = _pet(_asking())
        sim.start_scene(player.find("ask"), clk())
        sim.choose("tea", clk())
        _play(sim, clk)
        stage.events.clear()
        stage.said.clear()
        assert sim.replay_story("ask", clk())
        used = _play(sim, clk)
        assert stage.of("pet.choices") == [] and not sim.choice_pending, "回看不显示选项"
        assert used < 15, f"回看也不等你：实际 {used:.1f} 秒"
        assert sim.choose("walk", clk()) is False
        assert player.choices_made == {"ask": "tea"}, "回看不改你当初的选择"
        assert stage.said == ["你选哪个？", "茶还是热的"], "回看就是当初那一支"


# ---------------------------------------------------------------- 隔几天再讲下一段
def _trilogy():
    return _story(
        *[
            _beat(f"day{i}", [_line(f"第{number}天")], gap_days=1)
            for i, number in enumerate(("一", "二", "三"), 1)
        ]
    )


class TestGapDays:
    def test_one_beat_a_day(self):
        player = StoryPlayer([parse_story(_trilogy())])
        first, second, third = player.stories[0].beats
        assert player.due("rest", minutes=0, days=0, now=NOON) is first
        player.begin(first)
        assert player.next_step() is first.steps[0]
        assert player.next_step() is None, "一步的片段，放完"
        player.finish(NOON)
        assert player.progress()["seen_at"] == {"day1": "2027-01-13T12:00:00"}, "记下是什么时候看的"
        assert player.due("rest", minutes=0, days=0, now=NOON + 6 * 3600) is None, (
            "同一天：第二段不到"
        )
        assert player.due("rest", minutes=0, days=0, now=NOON + DAY) is second, "过了一天：第二段"
        assert player.due("rest", minutes=0, days=0, now=NOON + DAY + 3600) is second, (
            "隔一天按日历日算"
        )

    def test_on_the_pet_you_see_one_part_a_day(self):
        # 小徽章不在这一条管：两段之间它闲下来说的那句别混进断言
        sim, player, stage, clk = _pet(
            _trilogy(), cfg={"behavior": {"achievements_enabled": False}}
        )
        first, second, third = player.stories[0].beats
        assert sim.story_due("rest", clk()) is first, "第一天只看到第一段"
        sim.start_scene(first, clk())
        _play(sim, clk)
        assert stage.said == ["第一天"]
        stamp = player.progress().get("seen_at", {}).get("day1")
        assert stamp is not None and stamp.startswith("2027-01-13T12:00:"), (
            f"自己放完的也记下时刻（排「隔几天」要用）：实际 {player.progress()}"
        )
        clk.t = NOON + 6 * 3600
        clk.advance(0.1)
        sim.step(clk(), SCREEN)  # 先让它接上时间（不然下一拍会把隔了很久的剧情搁下）
        assert sim.story_due("rest", clk()) is None, "当天不再有下一段"
        clk.t = NOON + DAY
        clk.advance(0.1)
        sim.step(clk(), SCREEN)
        assert sim.story_due("rest", clk()) is second
        sim.start_scene(second, clk())
        _play(sim, clk)
        assert stage.said == ["第一天", "第二天"], "第二天补上第二段"
        clk.t = NOON + 2 * DAY
        clk.advance(0.1)
        sim.step(clk(), SCREEN)
        assert sim.story_due("rest", clk()) is third, "第三天轮到第三段"
        sim.start_scene(third, clk())
        _play(sim, clk)
        assert stage.said == ["第一天", "第二天", "第三天"]
        assert sim.story_due("rest", clk()) is None, "讲完了"
        assert player.progress()["seen_at"] == {
            "day1": "2027-01-13T12:00:03",
            "day2": "2027-01-14T12:00:03",
            "day3": "2027-01-15T12:00:03",
        }

    def test_when_you_saw_it_survives_the_save_file(self):
        saved = {"seen": ["day1"], "seen_at": {"day1": "2027-01-13T12:00:03"}}
        player = StoryPlayer([parse_story(_trilogy())], saved)
        assert player.due("rest", minutes=0, days=0, now=NOON + 6 * 3600) is None
        assert player.due("rest", minutes=0, days=0, now=NOON + DAY).id == "day2"

    def test_an_old_save_without_stamps_does_not_block(self):
        player = StoryPlayer([parse_story(_trilogy())], {"seen": ["day1"]})
        assert player.due("rest", minutes=0, days=0, now=NOON).id == "day2", "老存档没记时刻：不拦"


# ---------------------------------------------------------------- 什么时候放
class TestWhenToPlay:
    def _chapter(self):
        return _story(
            _beat("main1", [_line("主线一")]),
            _beat("eve", [_line("除夕这一段")], festival="spring_eve"),
            _beat("main2", [_line("主线二")]),
        )

    def test_a_festival_beat_waits_for_its_days_and_does_not_block_the_main_line(self):
        player = StoryPlayer([parse_story(self._chapter())])
        main1, eve, main2 = player.stories[0].beats
        assert player.due("rest", minutes=0, days=0) is main1
        player.seen.append("main1")
        assert player.due("rest", minutes=0, days=0) is main2, "不在档期：节日篇让路，主线接着讲"
        assert player.due("rest", minutes=0, days=0, active_festivals=("christmas",)) is main2
        assert player.due("rest", minutes=0, days=0, active_festivals=("spring_eve",)) is eve

    def test_on_the_pet_the_festival_calendar_decides(self):
        sim, player, stage, clk = _pet(self._chapter(), festivals=FestivalEngine())
        player.seen.append("main1")
        eve, main2 = player.find("eve"), player.find("main2")
        assert sim.story_due("rest", EVE) is eve, "除夕那天轮到节日篇"
        assert sim.story_due("rest", NOON) is main2, "不在档期：让路，主线接着讲"
        assert sim.story_due("rest", EVE + 16 * DAY) is main2, "出了档期也不再排"

    def test_a_beat_only_starts_in_its_moments(self):
        sim, player, stage, clk = _pet(_story(_beat("b1", [_line("一")], moments=["return"])))
        assert sim.story_due("rest", clk()) is None and sim.story_due("startup", clk()) is None
        assert sim.story_due("return", clk()) is player.find("b1")

    def test_flags_gate_beats(self):
        data = _story(
            _beat("meet", [_line("初见")]),
            _beat("after_return", [_line("你回来啦")], needs_flag="first_return"),
            _beat("other", [_line("另一条路")], forbids_flag="first_return"),
        )
        player = StoryPlayer([parse_story(data)])
        meet, after_return, other = player.stories[0].beats
        assert player.due("rest", minutes=0, days=0) is meet
        player.seen.append("meet")
        assert player.due("rest", minutes=0, days=0) is None, "还没回来过：主线没轮到就挡住后面"
        player.note("first_return", NOON)
        assert player.due("rest", minutes=0, days=0) is after_return
        player.seen.append("after_return")
        assert player.due("rest", minutes=0, days=0) is None, "走过的那条路（互斥）不再放"

    def test_no_story_while_focusing_or_in_quiet_hours(self):
        quiet = {"behavior": {"quiet_hours_start": "22:00", "quiet_hours_end": "07:00"}}
        sim, player, stage, clk = _pet(_story(_beat("b1", [_line("一句话")])), cfg=quiet)
        beat = player.find("b1")
        assert sim.story_due("rest", clk()) is beat
        sim.apply_context(OwnerContext("focusing", "afternoon", False, 0.0), clk())
        assert sim.story_due("rest", clk()) is None, "你连续工作的时候剧情不插进来"
        assert not sim.start_scene(beat, clk()), "专注里也不开始新剧情"
        sim.apply_context(OwnerContext("active", "afternoon", False, 0.0), clk())
        assert sim.story_due("rest", clk()) is beat
        assert sim.story_due("rest", _at(2027, 1, 13, 23)) is None, "免打扰时段不放"
        assert sim.story_due("rest", _at(2027, 1, 14, 6, 59, 59)) is None
        assert sim.story_due("rest", _at(2027, 1, 14, 7)) is beat


# ---------------------------------------------------------------- 跳过、回看
class TestSkipAndReplay:
    def test_one_beat_at_a_time_and_interrupting_counts_as_skipped(self):
        data = _story(_beat("b1", [_line("一")]), _beat("b2", [_line("二")]))
        sim, player, stage, clk = _pet(data)
        first, second = player.stories[0].beats
        assert player.due("rest", minutes=0, days=0) is first, "两段都够条件：先放第一段"
        sim.start_scene(first, clk())
        assert sim.story_due("rest", clk()) is None, "放着的时候不再排下一段"
        assert sim.interrupt(clk()) is True
        assert not sim.in_scene
        assert stage.data("pet.story_ended") == [{"beat": "b1", "replay": False, "skipped": True}]
        assert player.seen == ["b1"], "打断算跳过：记为看过"
        assert sim.story_due("rest", clk()) is second, "跳过的那一段不再放"
        assert sim.interrupt(clk()) is False, "没在放剧情"

    def test_seen_beats_can_be_replayed_without_touching_progress(self):
        data = _story(_beat("b1", [_line("一"), _line("二")]))
        sim, player, stage, clk = _pet(data)
        first = player.find("b1")
        sim.start_scene(first, clk())
        sim.interrupt(clk())
        assert player.replayable() == (first,), "看过的（包括跳过的）能回看"
        stage.said.clear()
        assert sim.replay_story("b1", clk())
        assert stage.data("pet.story_started")[-1] == {"beat": "b1", "replay": True}
        _play(sim, clk)
        assert stage.said == ["一", "二"], "回看把整段重放一遍"
        assert player.seen == ["b1"], "回看不动进度"
        assert not player.changed, "回看不用存盘"
        assert stage.of("pet.story_ended")[-1].data["replay"] is True
        assert not sim.replay_story("no_such_beat", clk())

    def test_a_beat_that_plays_to_the_end_is_not_reported_as_interrupted(self):
        sim, player, stage, clk = _pet(_story(_beat("b1", [_line("一"), _line("二")])))
        sim.start_scene(player.find("b1"), clk())
        _play(sim, clk)
        assert player.seen == ["b1"] and not sim.in_scene
        (ended,) = stage.of("pet.story_ended")
        assert ended.data["replay"] is False
        assert ended.data["skipped"] is False, "自己放完的这一段，不是被打断的"


# ---------------------------------------------------------------- 黄昏才讲、前情提要、悬念的小动作
AFTERNOON = _at(2027, 1, 20, 15)
DUSK = _at(2027, 1, 20, 18)
NIGHT = _at(2027, 1, 20, 23)


def _recap(beat, text):
    """给一个片段写上前情：这一段讲了什么的一句话。"""
    beat["recap"] = text
    return beat


def _dusk_chapter():
    """一段只在黄昏讲，一段要够熟才讲，章末留一个悬念。"""
    return _story(
        _recap(_beat("dusk", [_line("这时候的光最好")], hours="16:00-21:00"), "黄昏它总往左边看"),
        _recap(_beat("secret", [_line("我想起来了")], min_level=2), "它想起了那个名字"),
        signal={"after": "dusk", "until": "next", "hours": "17:00-20:00"},
    )


def _recap_chapter():
    """连着四天的小故事，第二段要隔一天。"""
    return _story(
        _recap(_beat("one", [_line("第一天")]), "第一天它往左边看"),
        _recap(_beat("two", [_line("第二天")], gap_days=1), "第二天它听见一个名字"),
        _beat("three", [_line("第三天")], gap_days=1),
        _recap(_beat("four", [_line("第四天")], gap_days=1), "第四天它没说出口"),
    )


class TestHoursLevelAndRecap:
    def test_a_beat_can_wait_for_dusk(self):
        player = StoryPlayer([parse_story(_dusk_chapter())])
        dusk = player.stories[0].beats[0]
        assert player.due("rest", minutes=0, days=0, now=AFTERNOON) is None, "下午三点不到黄昏"
        assert player.due("rest", minutes=0, days=0, now=DUSK) is dusk
        assert player.due("rest", minutes=0, days=0, now=NIGHT) is None, "夜里十一点也不讲"
        assert player.due("rest", minutes=0, days=0) is dusk, (
            "没给钟点（老的调用方式）：当作不限时间"
        )

    def test_a_beat_can_wait_until_you_are_close_enough(self):
        player = StoryPlayer([parse_story(_dusk_chapter())])
        dusk, secret = player.stories[0].beats
        player.seen.append("dusk")
        assert player.due("rest", minutes=0, days=0, now=DUSK) is None, "还没那么熟：先不讲"
        assert player.due("rest", minutes=0, days=0, now=DUSK, level=1) is None
        assert player.due("rest", minutes=0, days=0, now=DUSK, level=2) is secret

    def test_the_signal_only_lasts_while_the_mystery_is_open(self):
        player = StoryPlayer([parse_story(_dusk_chapter())])
        assert player.signal_due(DUSK) is False, "还没看过那一段：没有小动作"
        player.seen.append("dusk")
        assert player.signal_due(DUSK) is True, "看过那一段，又是傍晚：它会朝那边听一听"
        assert player.signal_due(_at(2027, 1, 20, 20, 30)) is False, "不在那段时间就不做"
        assert player.signal_due(AFTERNOON) is False
        player.seen.append("next_chapter_first_beat")
        assert player.signal_due(DUSK) is False, "下一章看过一段了：悬念兑现过，不再有"
        assert (
            StoryPlayer([parse_story(_story(_beat("b1", [_line("一")])))]).signal_due(DUSK) is False
        )

    def test_skipped_beats_are_remembered_and_survive_the_save_file(self):
        player = StoryPlayer([parse_story(_recap_chapter())])
        player.note_skipped("one")
        player.note_skipped("one")
        assert player.skipped == ["one"] and player.changed
        again = StoryPlayer([parse_story(_recap_chapter())], player.progress())
        assert again.skipped == ["one"]
        assert StoryPlayer([parse_story(_recap_chapter())], {"seen": ["one"]}).skipped == [], (
            "老存档没记哪些是跳过的：都不补"
        )
        assert player.note_skipped("") is None and player.skipped == ["one"]

    def test_the_recap_covers_only_what_you_missed_right_before(self):
        player = StoryPlayer([parse_story(_recap_chapter())])
        one, two, three, four = player.stories[0].beats
        assert player.recap_for(one) == (), "第一章开头没有前情"
        assert player.recap_for(two) == (), "前一段好好看完了：不用补"
        player.note_skipped("one")
        assert player.recap_for(two) == ("第一天它往左边看",)
        player.seen.extend(["one", "two"])
        player.note_skipped("three")
        assert player.recap_for(four) == (), (
            "第三段跳过了，可它没写前情；第一段隔得太远，不再翻旧账"
        )
        player.note_skipped("two")
        assert player.recap_for(four) == ("第一天它往左边看", "第二天它听见一个名字"), (
            "连着跳过的几段：写了前情的各补一句，按先后"
        )
        player.note_skipped("one")
        player.note_replayed("two")
        assert player.skipped == ["one", "three"] and player.changed
        assert player.recap_for(four) == (), "你回头把第二段看完了：不再补"
        assert player.recap_for(one) == ()

    @pytest.mark.parametrize(
        "data, message",
        [
            (
                _story(_beat("b1", [_line("一")], hours="下午")),
                'beats[0].trigger.hours: 写法不对（要写成 "16:00-21:00"）: 下午',
            ),
            (
                _story(_beat("b1", [_line("一")], min_level=-1)),
                "beats[0].trigger.min_level: 必须是非负整数",
            ),
            (
                _story(_beat("b1", [_line("一")], min_level="2")),
                "beats[0].trigger.min_level: 必须是非负整数",
            ),
            (
                _story(_beat("b1", [_line("一")], min_level=True)),
                "beats[0].trigger.min_level: 必须是非负整数",
            ),
            (
                _story(_recap(_beat("b1", [_line("一")]), "长" * 15)),
                "beats[0].recap: 中文超过 14 字（15 字）",
            ),
            (
                _story(_recap(_beat("b1", [_line("一")]), {"zh": "一", "en": "a" * 41})),
                "beats[0].recap: 英文超过 40 个字符",
            ),
            (_story(_beat("b1", [_line("一")]), signal=[]), "signal: 必须是对象"),
            (
                _story(_beat("b1", [_line("一")]), signal={"after": "b1", "until": "x"}),
                'signal.hours: 要写成 "17:00-20:00" 这样',
            ),
            (
                _story(_beat("b1", [_line("一")]), signal={"until": "x", "hours": "17:00-20:00"}),
                "signal.after: 要写看过哪一段之后才有",
            ),
            (
                _story(
                    _beat("b1", [_line("一")]),
                    signal={"after": "b1", "until": "x", "hours": "晚上"},
                ),
                'signal.hours: 写法不对（要写成 "17:00-20:00"）: 晚上',
            ),
        ],
    )
    def test_mistakes_in_the_new_fields_are_pointed_out(self, data, message):
        errors = validate_story(data)
        assert [e for e in errors if not e.endswith('写法不对（要写成 "17:00-20:00"）: ')] == [
            message
        ], errors
        assert message in validate_story(data, strict=True)

    def test_well_formed_new_fields_pass_the_strict_check(self):
        assert validate_story(_dusk_chapter(), strict=True) == []
        assert validate_story(_recap_chapter(), strict=True) == []

    def test_unknown_beat_fields_are_reported_in_strict_mode(self):
        beat = _beat("b1", [_line("一")], note="给人看的")
        beat["summary"] = "多余"
        # trigger 里的未知字段两种模式都报（和原来一样）；片段自己多出来的字段只有严格模式管
        assert validate_story(_story(beat)) == ["beats[0].trigger.note: 不认识的字段"]
        assert "beats[0].summary: 不认识的字段" in validate_story(_story(beat), strict=True)


# ---------------------------------------------------------------- 接在别的章后面、让节日先说、只给哪几只放
def _two_chapters(**next_trigger):
    """上一章两段；下一章开头接着上一章的最后一段讲（它的 trigger 可以用 ``next_trigger`` 改），
    后面还有一段。"""
    earlier = parse_story(_story(_beat("old1", [_line("从前")]), _beat("old2", [_line("后来")])))
    trigger = {"after_beat": "old2", **next_trigger}
    later = parse_story(
        {
            "id": "next",
            "title": "下一章",
            "beats": [
                _beat("next1", [_line("接上")], **trigger),
                _beat("next2", [_line("再往后")]),
            ],
        }
    )
    return earlier, later


def _watched(player, *beats, now=NOON):
    """把这几段记成 ``now`` 那天好好看完的。"""
    for beat in beats:
        player.seen.append(beat.id)
        player.seen_at[beat.id] = stamp_of(now)


class TestAfterBeat:
    def test_a_beat_waits_for_a_beat_in_another_chapter(self):
        earlier, later = _two_chapters()
        old1, old2, next1, next2 = earlier.beats[0], earlier.beats[1], *later.beats
        player = StoryPlayer([later, earlier])  # 文件名排在前面的章，也要等后面那一章

        def due():
            return player.due("rest", minutes=0, days=0, now=NOON)

        assert due() is old1, "下一章的开头在等：先把上一章讲完"
        _watched(player, old1)
        assert due() is old2
        _watched(player, old2)
        assert due() is next1, "上一章讲完了，它接着讲"
        _watched(player, next1)
        assert due() is next2

    def test_waiting_for_another_chapter_holds_up_the_rest_of_this_chapter(self):
        _earlier, later = _two_chapters()
        player = StoryPlayer([later])
        assert player.due("rest", minutes=0, days=0) is None, "要等的那一段没看过：这一章不开口"

    def test_it_waits_for_every_beat_listed(self):
        earlier, later = _two_chapters(after_beat=["old1", "old2"])
        next1, _next2 = later.beats
        player = StoryPlayer([later, earlier])
        _watched(player, earlier.beats[0])
        assert player.due("rest", minutes=0, days=0) is earlier.beats[1], "两段只看过一段：还等"
        _watched(player, earlier.beats[1])
        assert player.due("rest", minutes=0, days=0) is next1, "两段都看过才讲"

    def test_gap_days_counts_from_the_latest_of_those_beats(self):
        earlier, later = _two_chapters(after_beat=["old1", "old2"], gap_days=1)
        next1, next2 = later.beats
        player = StoryPlayer([later, earlier])
        _watched(player, earlier.beats[0], now=NOON - 5 * DAY)
        _watched(player, earlier.beats[1])  # 最后一段今天才看完
        assert player.due("rest", minutes=0, days=0, now=NOON) is None, "它说要想想：当天不讲"
        _watched(player, earlier.beats[1], now=NOON - DAY)
        assert player.due("rest", minutes=0, days=0, now=NOON) is next1, "离最晚那段隔够一天了"
        _watched(player, next1)
        assert player.due("rest", minutes=0, days=0, now=NOON) is next2, "本章的下一段照旧排队"

    def test_an_old_save_without_stamps_does_not_hold_it_up(self):
        earlier, later = _two_chapters(gap_days=1)
        player = StoryPlayer([later, earlier], {"seen": ["old1", "old2"]})
        assert player.due("rest", minutes=0, days=0) is later.beats[0], "老存档没记是哪天看的：不拦"

    def test_chapters_do_not_queue_up_behind_each_other(self):
        stuck = parse_story(_story(_beat("held", [_line("等一个标记")], needs_flag="never_set")))
        free = parse_story(
            {"id": "u", "title": "另一章", "beats": [_beat("free", [_line("不等谁")])]}
        )
        assert StoryPlayer([stuck, free]).due("rest", minutes=0, days=0) is free.beats[0], (
            "前一章卡住了，不挡别的章"
        )
        first = parse_story(_story(_beat("a", [_line("甲")]), _beat("a2", [_line("甲二")])))
        second = parse_story({"id": "u", "title": "另一章", "beats": [_beat("b", [_line("乙")])]})
        player = StoryPlayer([first, second])
        assert player.due("rest", minutes=0, days=0).id == "a", "两章都够条件：排在前面的章先放"
        _watched(player, first.beats[0])
        assert player.due("rest", minutes=0, days=0).id == "a2", "前一章还没讲完：还是它先"
        _watched(player, first.beats[1])
        assert player.due("rest", minutes=0, days=0).id == "b"


class TestWhoHearsItAndWhen:
    def _chapter(self):
        return _story(
            _beat("for_penguin", [_line("只有企鹅听得到")], characters=["penguin"]),
            _beat("not_for_penguin", [_line("别的都听得到")], except_characters="penguin"),
            _beat("for_everyone", [_line("谁都听得到")]),
            _beat("not_on_festivals", [_line("过节就不讲")], avoid_festival=True),
        )

    def test_a_beat_can_be_for_one_pet_only_and_the_others_are_not_held_up(self):
        story = parse_story(self._chapter())
        player = StoryPlayer([story])
        for_penguin, not_for_penguin, for_everyone, not_on_festivals = story.beats

        def due(character, **when):
            return player.due("rest", minutes=0, days=0, character=character, **when)

        assert due("duck") is not_for_penguin, "不是给它的：让路，不挡后面的"
        assert due("cat") is not_for_penguin
        assert due("penguin") is for_penguin
        assert due("") is for_penguin, "没说是谁（老的调用方式）：不按角色筛"
        _watched(player, for_penguin, not_for_penguin)
        assert due("penguin") is for_everyone and due("duck") is for_everyone
        _watched(player, for_everyone)
        assert due("duck") is not_on_festivals
        assert due("duck", active_festivals=("pi_day",)) is None, "有节日在档：让节日的话先说"
        assert due("duck", active_festivals=("pi_day", "spring_eve")) is None
        assert due("duck", active_festivals=()) is not_on_festivals, "节过了接着排"

    def test_on_the_pet_the_character_you_wear_decides(self):
        sim, player, stage, clk = _pet(self._chapter(), character="duck")
        assert sim.story_due("rest", clk()).id == "not_for_penguin"
        assert sim.set_character("penguin", clk())
        assert sim.story_due("rest", clk()).id == "for_penguin", "换成企鹅：写给它的那一段排最前"
        assert sim.start_scene(player.find("for_penguin"), clk())
        _play(sim, clk)
        assert stage.said[-1] == "只有企鹅听得到", "变身时那句寒暄之后，接着讲这一段"
        assert sim.story_due("rest", clk()).id == "for_everyone", "下一段不是给企鹅写的：让路"

    def test_a_missing_flag_holds_up_the_chapter_a_forbidden_one_steps_aside(self):
        story = parse_story(
            _story(
                _beat(
                    "ask",
                    [
                        _line(
                            "茶还是咖啡？",
                            choices=[
                                {"id": "tea", "label": "茶", "flag": "tea"},
                                {"id": "coffee", "label": "咖啡", "flag": "coffee"},
                            ],
                        )
                    ],
                ),
                _beat("tea_again", [_line("还是茶")], forbids_flag="coffee"),
                _beat("coffee_again", [_line("还是咖啡")], forbids_flag="tea"),
                _beat("after", [_line("喝完了")], needs_flag="tea"),
            )
        )
        ask, tea_again, coffee_again, after = story.beats

        def due():
            return player.due("rest", minutes=0, days=0)

        # 当时没选：两个标记都没有，互斥的两段先后都放
        player = StoryPlayer([story])
        assert due() is ask
        _watched(player, ask)
        assert due() is tea_again
        _watched(player, tea_again)
        assert due() is coffee_again
        _watched(player, coffee_again)
        assert due() is None, "needs_flag 的标记没有：等在原地，后面的跟着等"
        player.note("tea", NOON)
        assert due() is after

        # 选了咖啡：茶那一段让路
        player = StoryPlayer([story])
        _watched(player, ask)
        player.note("coffee", NOON)
        assert due() is coffee_again
        _watched(player, coffee_again)
        assert due() is None

    @pytest.mark.parametrize(
        "trigger, message",
        [
            ({"after_beat": 7}, "beats[0].trigger.after_beat: 要写成字符串或字符串数组"),
            ({"after_beat": ["  "]}, "beats[0].trigger.after_beat: 要写成字符串或字符串数组"),
            (
                {"characters": {"duck": True}},
                "beats[0].trigger.characters: 要写成字符串或字符串数组",
            ),
            (
                {"except_characters": 0},
                "beats[0].trigger.except_characters: 要写成字符串或字符串数组",
            ),
            ({"avoid_festival": "true"}, "beats[0].trigger.avoid_festival: 必须是 true 或 false"),
            ({"avoid_festival": 1}, "beats[0].trigger.avoid_festival: 必须是 true 或 false"),
            (
                {"festival": "spring_eve", "avoid_festival": True},
                "beats[0].trigger: 又写 festival 又写 avoid_festival，这样永远轮不到",
            ),
        ],
    )
    def test_mistakes_in_the_new_trigger_fields_are_pointed_out(self, trigger, message):
        assert validate_story(_story(_beat("b1", [_line("一")], **trigger))) == [message]

    def test_the_new_trigger_fields_are_read(self):
        story = parse_story(
            _story(
                _beat(
                    "b1",
                    [_line("一")],
                    after_beat=[" old1 ", "old1", "old2"],
                    avoid_festival=True,
                    characters="penguin",
                    except_characters=["cat", "duck"],
                ),
                _beat("b2", [_line("二")], after_beat=5, avoid_festival="yes", characters={"a": 1}),
            )
        )
        beat, broken = story.beats
        assert beat.after_beat == ("old1", "old2"), "去了空格、去重"
        assert beat.avoid_festival is True
        assert beat.characters == ("penguin",) and beat.except_characters == ("cat", "duck")
        assert (
            broken.after_beat == () and broken.avoid_festival is False and broken.characters == ()
        )
