"""剧情工具 scripts/story_check.py 的命令行：不带子命令就是校验（make lint 和 CI 里就是这么
调的）、三个子命令各自的说明和退出码、文件写在选项前后都认，只有把几份文件放在一起
才查得出来的问题（片段 id 撞了、after_beat 指错了、标记和角色 id 没人认），
还有选项的字放不放得下脚边的药丸（按字估的宽）。

这一份不需要窗口。放一遍看的预览器在 tests/test_story_preview.py，教程在
tests/test_story_tutorial.py。
"""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path

import pytest

from deskling import characters

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def _load(name: str):
    """把 ``scripts/`` 里的一个脚本当模块加载（它们不是包）。同一个进程里只加载一份。"""
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return module


story_check = _load("story_check")


def _beat(bid, text="今天也不错", **trigger):
    beat = {"id": bid, "scene": [{"do": "idle", "say": text}]}
    if trigger:
        beat["trigger"] = trigger
    return beat


def _chapter(cid, *beats):
    return {"id": cid, "title": cid, "beats": list(beats)}


def _write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _report(files) -> str:
    return "\n".join(story_check.check_stories(files, strict=True))


# ---------------------------------------------------------------- 入口


def test_no_arguments_means_check_and_the_builtin_stories_pass(monkeypatch, capsys):
    """make lint 和 CI 里就是不带任何参数地调它。"""
    monkeypatch.setattr(sys, "argv", ["story_check.py"])
    assert story_check.main() == 0
    out = capsys.readouterr().out
    assert "剧情检查通过：" in out and "（严格模式）" in out


def test_without_a_subcommand_it_checks_and_takes_check_options(tmp_path, capsys):
    soft = _write(tmp_path / "soft.json", _chapter("soft", _beat("soft_one", "对不起，是我不好")))
    assert story_check.main([str(soft)]) == 1, "让人愧疚的词：严格模式过不了"
    assert "叙事红线，不要出现「对不起」" in capsys.readouterr().out
    assert story_check.main(["--no-strict", str(soft)]) == 0
    assert "（不查叙事红线）" in capsys.readouterr().out
    assert story_check.main(["check", str(soft), "--no-strict"]) == 0
    capsys.readouterr()


@pytest.mark.parametrize(
    "argv",
    [["-h"], ["--help"], ["check", "-h"], ["list", "-h"], ["preview", "-h"]],
)
def test_help_exits_cleanly(argv, capsys):
    with pytest.raises(SystemExit) as left:
        story_check.main(argv)
    assert left.value.code == 0
    assert "story_check.py" in capsys.readouterr().out


def test_the_overall_help_names_the_three_commands_and_where_to_read_next(capsys):
    with pytest.raises(SystemExit):
        story_check.main(["-h"])
    out = capsys.readouterr().out
    assert story_check.SUBCOMMANDS == ("check", "list", "preview")
    for word in ("check", "list", "preview", "make lint", "MAKE_STORY.md", "EXTENSION.md"):
        assert word in out, word


@pytest.mark.parametrize("name", sorted(story_check.SUBCOMMANDS))
def test_every_option_of_every_command_is_explained(name):
    """``-h`` 里每个选项后面都跟着一句说明，一个都不许空着。"""
    command = story_check.build_parser().commands[name]
    shown = command.format_help()
    for action in command._actions:
        assert action.help, action.option_strings or action.dest
        for flag in action.option_strings:
            assert flag in shown, f"{name} 的说明里找不到 {flag}"


def test_a_directory_is_its_json_files_and_nothing_given_is_the_builtin_ones(tmp_path):
    for name in ("b.json", "a.json", "notes.txt"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    assert story_check.story_files([str(tmp_path)]) == [tmp_path / "a.json", tmp_path / "b.json"]
    one = tmp_path / "a.json"
    assert story_check.story_files([str(one)]) == [one]
    builtin = story_check.story_files()
    assert builtin and all(path.parent.name == "stories" for path in builtin)
    assert builtin == sorted(builtin)
    assert story_check.story_files([str(tmp_path / "nowhere")]) == [tmp_path / "nowhere"]


# ---------------------------------------------------------------- 文件写在选项前后都行


def test_files_can_be_written_before_or_after_the_options(tmp_path, capsys):
    a = _write(tmp_path / "a.json", _chapter("a", _beat("a_one")))
    b = _write(tmp_path / "b.json", _chapter("b", _beat("b_one")))

    assert story_check.main([str(a), "--no-strict", str(b)]) == 0
    assert "2 个文件，2 个片段" in capsys.readouterr().out
    assert story_check.main(["list", str(a), "--lang", "en", str(b)]) == 0
    out = capsys.readouterr().out
    assert "2 章，2 个片段。" in out and "a  a（1 段）" in out and "b  b（1 段）" in out
    assert story_check.main(["list", str(tmp_path)]) == 0, "给目录也一样"
    assert "2 章，2 个片段。" in capsys.readouterr().out

    # 预览的两个位置参数（片段 id、文件）中间夹着选项也认。这里只看它怎么断句
    args = (
        story_check.build_parser()
        .commands["preview"]
        .parse_intermixed_args(["x_one", "--flags", "p,q", "--recap", str(tmp_path)])
    )
    assert (args.beat, args.flags, args.recap, args.paths) == (
        "x_one",
        "p,q",
        True,
        [str(tmp_path)],
    )


def _examples(*texts):
    """说明里以 ``python scripts/story_check.py`` 开头的每一行 → 去掉程序名，后面隔开的那句
    说明也不要（``list --lines 路径.json   连每一步的动作和台词也列出来``）。"""
    out = []
    for text in texts:
        found = [
            re.split(r"\s{2,}", line.strip())[0]
            for line in text.splitlines()
            if line.strip().startswith("python scripts/story_check.py")
        ]
        assert len(found) >= 2, text
        out.extend(shlex.split(command)[2:] for command in found)
    return out


def test_the_examples_in_the_check_and_list_help_really_run(tmp_path, capsys):
    """说明里举的命令，原样敲都跑得通（``路径/章节.json``、``路径`` 换成一份真的）。"""
    chapter = _write(tmp_path / "章节.json", _chapter("ex", _beat("ex_one")))
    for example in _examples(story_check.CHECK_HELP, story_check.LIST_HELP):
        argv = [str(chapter) if "路径" in word else word for word in example]
        assert story_check.main([word for word in argv if word != "..."]) == 0, example
        capsys.readouterr()


# ---------------------------------------------------------------- 退出码


def test_exit_codes_of_check(tmp_path, capsys):
    good = _write(tmp_path / "good.json", _chapter("good", _beat("good_one")))
    assert story_check.main([str(good)]) == 0
    assert "剧情检查通过：1 个文件，1 个片段（严格模式）" in capsys.readouterr().out

    bad = _write(tmp_path / "bad.json", _chapter("bad", _beat("bad_one", needs_flag="nobody")))
    assert story_check.main([str(bad)]) == 1, "文件读得到、写得不对"
    out = capsys.readouterr().out
    assert out.startswith("剧情有 1 处问题：\n  - bad.json: beats[0] bad_one.trigger: ")

    missing = tmp_path / "missing.json"
    assert story_check.main([str(missing)]) == 2, "文件读不到是另一回事"
    assert f"{missing}: 文件不存在" in capsys.readouterr().out
    (tmp_path / "empty").mkdir()
    assert story_check.main([str(tmp_path / "empty")]) == 2, "一份文件都没有"
    assert "没有可检查的剧情文件" in capsys.readouterr().out
    # 读不出来的带着你给它的路径；括号里只说第几行第几列（Python 报的原话末尾还有个字符数，多余）
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert story_check.main([str(broken), str(bad)]) == 2
    out = capsys.readouterr().out
    assert (
        f"  - {broken}: 读不出来（Expecting property name enclosed in double quotes: "
        "line 1 column 2）" in out
    )
    assert "(char" not in out


def test_exit_codes_of_list(tmp_path, capsys):
    good = _write(tmp_path / "good.json", _chapter("good", _beat("good_one")))
    assert story_check.main(["list", str(good)]) == 0
    assert "good  good（1 段）" in capsys.readouterr().out

    missing = tmp_path / "missing.json"
    assert story_check.main(["list", str(missing)]) == 2, "一份都列不出来"
    out = capsys.readouterr().out
    assert out.startswith("没有可列的剧情文件：") and str(missing) in out
    assert story_check.main(["list", str(tmp_path / "nowhere")]) == 2
    assert "没给路径" not in capsys.readouterr().out

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    not_a_story = _write(tmp_path / "list.json", [1, 2, 3])
    assert story_check.main(["list", str(good), str(broken), str(not_a_story)]) == 1
    out = capsys.readouterr().out
    assert "good  good（1 段）" in out
    # 读不出来的带着你给它的路径，读得出但不是一章的只说文件名
    assert f"这几份读不出片段（先跑一遍校验）：{broken}、list.json" in out


def test_an_unreadable_file_is_still_named_by_its_path_on_windows_too():
    """Windows 的路径里带着冒号。读不了的文件名不能从报错的那句话里按冒号切开往回抠。"""
    missing = Path("C:/pets/chapter.json")
    stories, skipped = story_check.open_stories([missing])
    assert stories == [] and skipped == [str(missing)]


# ---------------------------------------------------------------- 放在一起才看得出来的问题


def test_the_same_beat_id_in_two_files_is_reported_against_both(tmp_path):
    """进度记的是片段 id：两章里各有一段同名，存档就分不清谁看过了。"""
    a = _write(tmp_path / "one" / "chapter.json", _chapter("a", _beat("same_id")))
    b = _write(tmp_path / "two" / "chapter.json", _chapter("b", _beat("same_id")))
    report = _report([a, b])
    assert "片段 id 和" in report and "里的重复了（所有章节里不能重复：进度记的是它）" in report
    # 两个目录里各有一个同名的文件：报的时候用整个路径，才分得清是哪一份
    assert str(a) in report and str(b) in report, report
    (report,) = report.splitlines()
    assert report.startswith(f"{b}: beats[0] same_id: 片段 id 和 {a} 里的重复了")

    b = _write(tmp_path / "two" / "chapter.json", _chapter("b", _beat("other_id")))
    assert story_check.check_stories([a, b], strict=True) == [], "不同名就没事"


def test_two_files_with_the_same_name_are_both_listed(tmp_path, capsys):
    a = _write(tmp_path / "one" / "chapter.json", _chapter("a", _beat("a_one")))
    b = _write(tmp_path / "two" / "chapter.json", _chapter("b", _beat("b_one")))
    stories, skipped = story_check.open_stories([a, b])
    assert [story.id for story in stories] == ["a", "b"] and skipped == []
    assert story_check.main(["list", str(a), str(b)]) == 0
    assert "2 章，2 个片段。" in capsys.readouterr().out


def test_after_beat_is_looked_up_in_every_file_brought_along(tmp_path):
    builtin = story_check.story_files()
    mine = _write(
        tmp_path / "mine.json",
        _chapter(
            "m",
            _beat("m_first", after_beat=["m_late", "no_such_beat"]),
            _beat("m_late"),
            _beat("m_after_ch4", after_beat="ch4_stay"),
        ),
    )
    assert story_check.check_stories([mine], strict=True) == [
        "mine.json: beats[0] m_first.trigger.after_beat: 'm_late' 排在本片段后面"
        "（或者就是它自己），永远轮不到",
        "mine.json: beats[0] m_first.trigger.after_beat: 没有哪一段叫 'no_such_beat'",
        "mine.json: beats[2] m_after_ch4.trigger.after_beat: 没有哪一段叫 'ch4_stay'",
    ]
    # 内置的章节一起带上：接在它后面写的那一段就认得了（前面两条还是错）
    assert story_check.check_stories(builtin + [mine], strict=True) == [
        "mine.json: beats[0] m_first.trigger.after_beat: 'm_late' 排在本片段后面"
        "（或者就是它自己），永远轮不到",
        "mine.json: beats[0] m_first.trigger.after_beat: 没有哪一段叫 'no_such_beat'",
    ]
    # 等本章前面的一段：本来就该对
    ordered = _write(
        tmp_path / "ordered.json",
        _chapter("o", _beat("o_one"), _beat("o_two", after_beat="o_one")),
    )
    assert story_check.check_stories([ordered], strict=True) == []


def test_a_flag_set_by_a_builtin_chapter_is_only_found_when_that_chapter_comes_along(
    tmp_path,
):
    mine = _write(tmp_path / "mine.json", _chapter("m", _beat("m_one", needs_flag="spring_visit")))
    assert story_check.check_stories([mine], strict=True) == [
        "mine.json: beats[0] m_one.trigger: 没有哪一步会记下标记 'spring_visit'"
    ]
    assert story_check.check_stories(story_check.story_files() + [mine], strict=True) == []
    # 引擎自己会记的里程碑，不用谁带来
    mine = _write(tmp_path / "mine.json", _chapter("m", _beat("m_one", needs_flag="first_return")))
    assert story_check.check_stories([mine], strict=True) == []


def test_a_mistyped_character_id_is_pointed_out_with_the_ones_there_are(tmp_path):
    """角色 id 写错了，这一段就没有哪只桌宠看得到。"""
    known = "、".join(characters.ids())
    mine = _write(
        tmp_path / "mine.json",
        _chapter(
            "m",
            _beat("m_one", characters=["duck", "duckk"]),
            _beat("m_two", except_characters="nope"),
            _beat("m_ok", characters="penguin", except_characters=["cat", "duck"]),
        ),
    )
    assert story_check.check_stories([mine], strict=True) == [
        f"mine.json: beats[0] m_one.trigger.characters: 不认识的角色 'duckk'（有的是：{known}）",
        f"mine.json: beats[1] m_two.trigger.except_characters: 不认识的角色 'nope'"
        f"（有的是：{known}）",
    ]


def test_beats_written_for_a_character_the_pet_is_not_still_validate(tmp_path):
    """校验管的是「写没写对」，不是「这只桌宠看不看得到」：写给企鹅的一段，别的角色装上也合法。"""
    mine = _write(tmp_path / "mine.json", _chapter("m", _beat("m_one", characters=["penguin"])))
    assert story_check.check_stories([mine], strict=True) == []


# ---------------------------------------------------------------- 选项的字放不放得下


TOO_LONG = "太长了，选项的药丸里放不下，真机上会被省略成「…」（汉字最多 6 个，英文十个字母上下）"


def _choice(cid, label, reply="好"):
    return {"id": cid, "label": label, "flag": f"m_{cid}", "reply": reply}


def test_a_choice_label_too_long_for_the_pill_is_pointed_out(tmp_path, capsys):
    """选项写在它脚边的小药丸里，放不下的字真机上会被省略成「…」。中文界面、英文界面各看
    各的那一句（要的语言没写就回退，和引擎同一个规矩）：同一句两种界面都在放的，只报一次。"""
    mine = _write(
        tmp_path / "mine.json",
        _chapter(
            "m",
            {
                "id": "m_one",
                "scene": [
                    {
                        "do": "idle",
                        "say": "留下来好吗",
                        "choices": [
                            _choice("stay", {"zh": "就留在这儿吧", "en": "Then stay"}, "好"),
                            _choice(
                                "home", {"zh": "这儿就是你家", "en": "You're one of us already"}
                            ),
                            _choice("long", "你早就是这儿的人了"),
                        ],
                    },
                    {
                        "do": "idle",
                        "say": "往里看，像什么",
                        "choices": [
                            _choice("sky", {"zh": "像一小块蓝蓝的天", "en": "A bit of sky"}),
                            _choice(
                                "sea", {"zh": "像一大片蓝蓝的海"}
                            ),  # 没写英文：两种界面都是这句
                        ],
                    },
                ],
            },
        ),
    )
    assert story_check.check_stories([mine], strict=True) == [
        f"mine.json: beats[0] m_one.scene[0].choices[1].label.en: 「You're one of us already」{TOO_LONG}",
        f"mine.json: beats[0] m_one.scene[0].choices[2].label: 「你早就是这儿的人了」{TOO_LONG}",
        f"mine.json: beats[0] m_one.scene[1].choices[0].label.zh: 「像一小块蓝蓝的天」{TOO_LONG}",
        f"mine.json: beats[0] m_one.scene[1].choices[1].label: 「像一大片蓝蓝的海」{TOO_LONG}",
    ], "中文那句、英文那句放得下的都不报"
    assert story_check.main([str(mine)]) == 1, "make lint 里跑的就是它"
    assert capsys.readouterr().out.count("太长了，选项的药丸里放不下") == 4
    assert story_check.check_stories([mine], strict=False) == [], "不查叙事红线的时候也不查它"
    assert story_check.main(["--no-strict", str(mine)]) == 0


def test_the_width_of_a_choice_label_is_guessed_in_hanzi_widths():
    """按字估宽：汉字、全角标点、emoji 正好一个字宽；拉丁字母按宽窄分几类，往宽里估。
    药丸里放得下六个汉字，放不下第七个。真字体量出来的对不对，tests/test_story_preview.py 里对。"""
    ems, room = story_check.pill_ems, story_check.PILL_ROOM
    assert room == pytest.approx(6.46, abs=0.01)
    assert ems("") == 0
    assert ems("就留在这儿吧") == 6.0
    assert ems("你早就是这儿的人了？") == 10.0 and ems("🔵") == 1.0
    assert ems("就留在这儿吧") <= room < ems("你早就是这儿的人了")
    assert ems("Then stay") <= room < ems("Then stay, right here")
    assert ems("A bit of sky") <= room < ems("A piece of sky"), "少一个字母，窄一截"
    assert ems("m") == ems("M") > ems("w") > ems("o") > ems("i"), "宽的字母占得多，窄的少"
    assert ems("S") > ems("s") and ems(" ab") > ems("ab") > ems("a"), "大写比小写宽，空格也算"


# ---------------------------------------------------------------- 列出来


LISTED = {
    "id": "m",
    "title": {"zh": "小石头", "en": "The Pebble"},
    "signal": {"after": "m_found", "until": "n_", "hours": "17:00-20:00"},
    "items": {"m_stone": {"emoji": "🪨", "zh": "小石头", "en": "Pebble"}},
    "beats": [
        {
            "id": "m_found",
            "title": "捡到的",
            "recap": "它捡到一颗小石头",
            # 本章第一段的 gap_days 不起作用：列出来的时候也不念它
            "trigger": {
                "moments": ["rest"],
                "gap_days": 2,
                "after_minutes": 30,
                "needs_flag": "spring_visit",
                "hours": "16:00-21:00",
                "avoid_festival": True,
                "characters": "penguin",
            },
            "scene": [
                {
                    "do": "hearts",
                    "give": "m_stone",
                    "say": "捡到的",
                    "choices": [
                        {"id": "keep", "label": "留着", "flag": "m_keep", "reply": "好，放口袋"},
                        {
                            "id": "leave",
                            "label": "放回去",
                            "flag": "m_leave",
                            "reply": "那就放回去",
                        },
                    ],
                },
                {"do": "idle", "if_flag": "m_keep", "say": "还在口袋里"},
                {"do": "hop"},
            ],
        },
        {
            "id": "m_later",
            "title": "后来",
            "trigger": {
                "after_beat": "ch4_stay",
                "gap_days": 1,
                "after_days": 3,
                "forbids_flag": "m_leave",
                "festival": "pi_day",
                "min_level": 2,
                "except_characters": ["cat"],
            },
            "scene": [
                {"do": "npc_enter", "npc": "snail"},
                {"who": "snail", "say": "顺路来看看"},
                {"do": "npc_exit", "npc": "snail"},
            ],
        },
        {
            "id": "m_last",
            "trigger": {"gap_days": 1},
            "scene": [{"do": "idle", "if_not_flag": ["m_keep", "m_leave"], "say": "一个都没留"}],
        },
    ],
}


def test_list_reads_out_when_each_beat_plays(tmp_path, capsys):
    """每一段的条件念成人话：陪着满多久、领养满几天、离上一段几天、看过哪一段、标记、节日、
    钟点、羁绊、给哪几只。章末悬念也念一句。"""
    path = _write(tmp_path / "mine.json", LISTED)
    assert story_check.main(["list", str(path), *map(str, story_check.story_files())]) == 0
    out = capsys.readouterr().out
    start = out.index("m  小石头（3 段）")
    assert out[:start].splitlines()[:4] == [
        "9 章，23 个片段。",
        "",
        "哪一段都一样：它睡着、被拎着、专注里、免打扰时段的时候不放；",
        "正放着一段的时候不开新的。下面只列每一段自己另外要满足的条件。",
    ]
    # 把记下标记的那一章（春节篇）带上了：它等的片段念得出标题
    assert out[start : out.index("\nch1  ", start)].splitlines() == [
        "m  小石头（3 段）",
        "  章末悬念：看过「捡到的」（m_found）之后、下一章（n_ 开头的片段）开讲之前，"
        "只在 17:00-20:00 它偶尔朝那边听一听（只是画面，不说话）",
        "  m_found  捡到的",
        "    时刻：你歇下来的时候",
        "    还要：陪着满 30 分钟；要有标记 spring_visit；"
        "有节日在档的那几天不排，让节日的话先说；只在 16:00-21:00；只给这几只放：penguin",
        "    内容：3 步，写了 2 句；按标记走的步骤 1 处",
        "    跳过它的话，下一段开讲前先补一句：「它捡到一颗小石头」",
        "    送你：m_stone（🪨 小石头）",
        "    选项：keep「留着」 → 记下标记 m_keep，它回「好，放口袋」",
        "    选项：leave「放回去」 → 记下标记 m_leave，它回「那就放回去」",
        "  m_later  后来",
        "    时刻：刚开机走进来、你刚回来、你歇下来的时候",
        "    还要：领养满 3 天；看过「我还没学完」（ch4_stay）之后，再隔 1 天；"
        "有标记 m_leave 就不放；只在「圆周率日」那几天（03-14 ~ 03-14）；"
        "羁绊到第 2 级才讲；这几只不放：cat",
        "    内容：3 步，写了 1 句",
        "  m_last  m_last",
        "    时刻：刚开机走进来、你刚回来、你歇下来的时候",
        "    还要：离上一段隔 1 天",
        "    内容：1 步，写了 1 句；按标记走的步骤 2 处",
    ]


def test_list_with_lines_shows_every_step_and_what_gates_it(tmp_path, capsys):
    path = _write(tmp_path / "mine.json", LISTED)
    assert story_check.main(["list", "--lines", str(path)]) == 0
    out = capsys.readouterr().out
    start = out.index("  m_found  捡到的")
    assert out[start:].splitlines() == [
        "  m_found  捡到的",
        "    时刻：你歇下来的时候",
        "    还要：陪着满 30 分钟；要有标记 spring_visit；"
        "有节日在档的那几天不排，让节日的话先说；只在 16:00-21:00；只给这几只放：penguin",
        "    内容：3 步，写了 2 句；按标记走的步骤 1 处",
        "    跳过它的话，下一段开讲前先补一句：「它捡到一颗小石头」",
        "    送你：m_stone（🪨 小石头）",
        "    选项：keep「留着」 → 记下标记 m_keep，它回「好，放口袋」",
        "    选项：leave「放回去」 → 记下标记 m_leave，它回「那就放回去」",
        "      0. hearts     它：「捡到的」",
        "      1. idle       它：「还在口袋里」    有 m_keep 才放",
        "      2. hop        （不说话）",
        "  m_later  后来",
        "    时刻：刚开机走进来、你刚回来、你歇下来的时候",
        # 只带了这一份文件，没有第 4 章：等的那一段念不出标题，只有 id
        "    还要：领养满 3 天；看过「ch4_stay」之后，再隔 1 天；"
        "有标记 m_leave 就不放；只在「圆周率日」那几天（03-14 ~ 03-14）；"
        "羁绊到第 2 级才讲；这几只不放：cat",
        "    内容：3 步，写了 1 句",
        "      0. npc_enter  （不说话）",
        "      1. idle       蜗牛：「顺路来看看」",
        "      2. npc_exit   （不说话）",
        "  m_last  m_last",
        "    时刻：刚开机走进来、你刚回来、你歇下来的时候",
        "    还要：离上一段隔 1 天",
        "    内容：1 步，写了 1 句；按标记走的步骤 2 处",
        "      0. idle       它：「一个都没留」    有 m_keep、m_leave 就跳过",
    ]


def test_list_can_say_it_in_english(tmp_path, capsys):
    path = _write(tmp_path / "mine.json", LISTED)
    assert story_check.main(["list", "--lang", "en", str(path)]) == 0
    out = capsys.readouterr().out
    assert "m  The Pebble（3 段）" in out
    assert "    送你：m_stone（🪨 Pebble）" in out
    assert "它：「捡到的」" not in out, "没写英文的那一句回退中文，不会漏掉"
    # --lang 写错了是命令行的事：argparse 报错退出
    with pytest.raises(SystemExit) as left:
        story_check.main(["list", "--lang", "ja", str(path)])
    assert left.value.code == 2
    capsys.readouterr()


def test_a_festival_missing_from_the_table_is_said_so_when_listed():
    """列的时候手里没有节日表（或者节日的 id 改了）：不装作认识它。"""
    story = story_check.parse_story(LISTED, "zh")
    conditions = story_check.trigger_conditions(story.beats[1], [story], festivals=())
    assert "只在节日 pi_day 那几天（节日表里没有这个节）" in conditions
    known = story_check.trigger_conditions(story.beats[1], [story], story_check.festival_table())
    assert "只在「圆周率日」那几天（03-14 ~ 03-14）" in known


def test_a_choice_that_sets_no_flag_is_said_so_when_listed():
    data = json.loads(json.dumps(LISTED))
    del data["beats"][0]["scene"][0]["choices"][0]["flag"]
    story = story_check.parse_story(data, "zh")
    text = story_check.format_listing([story])
    assert "    选项：keep「留着」（不记标记），它回「好，放口袋」" in text


def test_a_beat_waited_for_is_named_by_its_title():
    """``after_beat`` 写的是 id，念出来要带标题，不然得去翻别的文件才知道等的是哪一段。"""
    data = _chapter("m", _beat("m_one"), _beat("m_two", after_beat="m_one"))
    data["beats"][0]["title"] = "先讲这个"
    story = story_check.parse_story(data, "zh")
    text = story_check.format_listing([story])
    assert "    还要：看过「先讲这个」（m_one）之后" in text
    # 带来的文件里没有那一段（那一章没带上）：只有 id，也不编一个标题
    alone = story_check.parse_story(_chapter("n", _beat("n_one", after_beat="m_one")), "zh")
    assert "    还要：看过「m_one」之后" in story_check.format_listing([alone])
