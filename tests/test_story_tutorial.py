"""写剧情的教程（docs/MAKE_STORY.md）跟着代码走。

教程里贴出来的东西都得是真的：示例章能过校验、照着敲的每条命令都跑得通、
引的输出和报错的原话都是工具现在还会说的话。改了工具或者示例，教程要跟着改。

要放一遍看的几条用离屏的窗口（``qapp``），不弹出来；钟是假的、骰子是定死的。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import shlex
import shutil
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from deskling.behavior.story import GUILT_WORDS, MAX_LINE_EN_LEN, MAX_LINE_LEN

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
DOC = ROOT / "docs" / "MAKE_STORY.md"
CHAPTER = "ch9.json"  # 教程让读者新建的那一章
COMMAND = "python scripts/story_check.py"

# 催人的词。责怪和卖惨的词表在 behavior/story.py（GUILT_WORDS），这里补上「快点」这一类
URGING = ("快点", "赶紧", "赶快", "快去", "怎么才", "都几点", "还不快", "偷懒", "拖延", "催")
URGING_EN = ("hurry", "faster", "quickly", "lazy", "procrastinat")
TEXT_KEYS = {"title", "recap", "say", "reply", "label"}  # 写给人看的句子都在这些键下面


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
TEXT = DOC.read_text(encoding="utf-8")


def _blocks(lang: str) -> list:
    """教程里某种语言的代码块，按出现的先后。"""
    return re.findall(rf"^```{lang}\n(.*?)\n```$", TEXT, flags=re.S | re.M)


def _sample() -> dict:
    """教程第 2 步贴出来的示例章（第一个 JSON 代码块）。"""
    return json.loads(_blocks("json")[0])


def _extra_beats() -> list:
    """教程第 5 步贴出来的两段（两条路各走一整段的那两段）。"""
    return json.loads(_blocks("json")[1])


def _quoted(first_line: str) -> list:
    """教程里以这一行开头的那一段输出（一个 text 代码块），一行一项。"""
    found = [block.split("\n") for block in _blocks("text") if block.startswith(first_line)]
    assert len(found) == 1, first_line
    return found[0]


def _write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _lines_of(value):
    """这一章里写给人看的每一句话，中文的、英文的都算。"""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in TEXT_KEYS:
                yield from (item.values() if isinstance(item, dict) else [item])
            else:
                yield from _lines_of(item)
    elif isinstance(value, list):
        for item in value:
            yield from _lines_of(item)


def _commands() -> list:
    """教程里以 ``python scripts/story_check.py`` 开头的每一行 → 去掉程序名的参数。
    行尾隔着几格空的那句说明（「校验」「列出来：…」）不要。"""
    out = []
    for line in TEXT.splitlines():
        line = line.strip()
        if line.startswith(COMMAND):
            out.append(shlex.split(re.split(r"\s{2,}", line)[0])[2:])
    return out


def _play(beat: str, files, **options) -> list:
    """离屏放一遍，返回打印出来的每一行。"""
    lines: list = []
    code = story_check.load_preview().main(
        beat, files, out=lambda text: lines.extend(text.split("\n")), **options
    )
    assert code == 0, lines
    return lines


def _timeline(lines: list) -> list:
    """时间线那一段：「第几秒」开头的和缩进去的旁白。"""
    return [line for line in lines if line.startswith(" ")]


def _first_scene(data: dict) -> list:
    return data["beats"][0]["scene"]


@pytest.fixture
def stories(tmp_path, monkeypatch):
    """照教程第 2 步：内置的目录拷一份，示例章放进去；命令都在这个临时仓库里敲。"""
    folder = tmp_path / "src" / "deskling" / "resources" / "stories"
    shutil.copytree(story_check.DEFAULT_DIR, folder)
    _write(folder / CHAPTER, _sample())
    monkeypatch.setattr(story_check, "DEFAULT_DIR", folder)
    monkeypatch.chdir(tmp_path)
    return folder


# ---------------------------------------------------------------- 示例章


def test_the_sample_chapter_passes_the_check_with_the_builtin_ones(tmp_path):
    """教程说「先原样存好」：照做的那份 ch9.json 和内置的几章放在一起，一个问题都没有。
    内置章节里不能已经有这个文件名，不然照着做会把它盖掉。"""
    path = _write(tmp_path / CHAPTER, _sample())
    assert path.name not in {file.name for file in story_check.story_files()}
    assert story_check.check_stories(story_check.story_files() + [path], strict=True) == []


def test_the_things_the_tutorial_points_at_are_there():
    """「内置的是 ch1.json、ch2.json……接着主线写的就用下一个数字」：编号是连着的。
    教程点到名的片段、节日也都在。"""
    names = [file.name for file in story_check.story_files()]
    numbered = [re.fullmatch(r"ch(\d+)\.json", name) for name in names]
    numbers = sorted(int(m[1]) for m in numbered if m)
    assert numbers == list(range(1, len(numbers) + 1))
    stories, skipped = story_check.open_stories(story_check.story_files())
    assert skipped == []
    ids = [beat.id for story in stories for beat in story.beats]
    for beat_id in ("ch2_blank", "ch2_report", "ch4_stay"):
        assert beat_id in ids, beat_id
    assert "pi_day" in story_check.festival_ids()


def test_the_sample_obeys_the_rules_the_tutorial_teaches():
    """「它怎么说话」那张表：校验器只查得到四条，其余的这里替读者守着。"""
    assert "汉字最多 6 个" in TEXT, "选项的字要短，教程要说到"
    for beat in _sample()["beats"] + _extra_beats():
        for line in _lines_of(beat):
            assert isinstance(line, str) and line.strip(), "空着的一句"
            limit = MAX_LINE_EN_LEN if not re.search(r"[一-鿿]", line) else MAX_LINE_LEN
            assert len(line) <= limit, f"太长（{len(line)}）：{line}"
            low = line.lower()
            for word in GUILT_WORDS:
                assert word.lower() not in low, f"让人愧疚的词：{line}"
            for word in URGING + URGING_EN:
                assert word not in low, f"在催人：{line}"
            assert not re.search(r"月\s*\d+\s*[日号]", line), f"写了日期：{line}"
        for step in beat["scene"]:
            for choice in step.get("choices", ()):
                for label in choice["label"].values():
                    fits = story_check.pill_ems(label) <= story_check.PILL_ROOM
                    assert fits, f"选项的字放不进药丸：{label}"
        spoken = sum(1 for step in beat["scene"] if step.get("say") or step.get("choices"))
        assert spoken <= 12, "一段十来句就够"
    # 贴出来的前两段，中文、英文都写了
    for beat in _sample()["beats"]:
        for step in beat["scene"]:
            if "say" in step:
                assert set(step["say"]) == {"zh", "en"}, step
            for choice in step.get("choices", ()):
                assert set(choice["label"]) == set(choice["reply"]) == {"zh", "en"}


def test_the_two_extra_beats_pass_too_and_really_block_each_other(tmp_path):
    """教程第 5 步加进去的两段：每段的 forbids_flag 写的是另一条的标记，都没写 needs_flag。"""
    chapter, extra = _sample(), _extra_beats()
    chapter["beats"].extend(copy.deepcopy(extra))
    path = _write(tmp_path / CHAPTER, chapter)
    assert story_check.check_stories(story_check.story_files() + [path], strict=True) == []
    sea, sky = _first_scene(chapter)[3]["choices"]
    assert (sea["flag"], sky["flag"]) == ("ch9_sea", "ch9_sky")
    assert [beat["trigger"]["forbids_flag"] for beat in extra] == ["ch9_sky", "ch9_sea"]
    assert not [beat for beat in extra if "needs_flag" in beat["trigger"]], (
        "互斥的两段只写 forbids_flag"
    )


# ---------------------------------------------------------------- 引的输出


@pytest.mark.parametrize("first_line", ["ch2  来信（3 段）", "ch9  弹珠（2 段）"])
def test_the_listing_quoted_in_the_tutorial_is_what_the_tool_prints(stories, capsys, first_line):
    """教程里贴的 ``list`` 输出：逐行对得上。"""
    quoted = _quoted(first_line)
    assert story_check.main(["list"]) == 0
    lines = capsys.readouterr().out.splitlines()
    start = lines.index(first_line)
    assert lines[start : start + len(quoted)] == quoted


def test_the_preview_quoted_in_the_tutorial_is_what_the_tool_prints(stories, qapp, home, capsys):
    """教程里贴的那段预览时间线：逐行对得上（「看信」那一步停的 4.1 秒是 ``hold: 4.0``）。"""
    quoted = _quoted("   0.0 秒  待着  它：「弹珠里的海，还蓝着」")
    assert story_check.main(shlex.split("preview ch9_postcard --flags ch9_sea")) == 0
    assert _timeline(capsys.readouterr().out.splitlines()) == quoted


def test_every_command_in_the_tutorial_runs(stories, qapp, home, capsys):
    """教程里写的每一条命令，原样敲都跑得通（``我的章.json``、内置目录换成临时仓库里的）。"""
    commands = _commands()
    assert len(commands) == 7
    for argv in commands:
        real = [str(stories) if word == "src/deskling/resources/stories" else word for word in argv]
        real = [str(stories / CHAPTER) if word == "我的章.json" else word for word in real]
        assert story_check.main(real) == 0, argv
        capsys.readouterr()
    assert QImage("build/sheet.png").height() > 0, "第 1 步说要打开 build/sheet.png 看一眼"


def test_the_commands_in_the_extension_guide_run_too(tmp_path, stories, qapp, home, capsys):
    """扩展规范「校验、列出来、放一遍看」里列的五条命令也都能敲（``路径/章节.json`` 换成一份
    放在别处的、不接在别的章后面的练习章，``片段id`` 换成真的；``...``、``[路径 ...]`` 是
    「随便给几个」的意思，去掉）。"""
    guide = (DOC.parent / "EXTENSION.md").read_text(encoding="utf-8")
    block = guide.split("### 校验、列出来、放一遍看", 1)[1].split("```")[1]
    commands = [
        shlex.split(line.split("#")[0].strip())[2:]
        for line in block.splitlines()
        if line.strip().startswith(COMMAND)
    ]
    assert len(commands) == 5
    alone = {"id": "ex", "title": "试的", "beats": [{"id": "ex_one", "scene": [{"do": "idle"}]}]}
    sample = str(_write(tmp_path / "outside" / "章节.json", alone))
    for argv in commands:
        real = []
        for word in argv:
            if word == "路径/章节.json":
                real.append(sample)
            elif "路径" in word or word.startswith("..."):
                continue
            elif word == "片段id":
                real.append("ch9_postcard")
            else:
                real.append(word)
        assert story_check.main(real) == 0, argv
        capsys.readouterr()


def test_what_the_tutorial_says_you_will_see_is_what_you_see(stories, qapp, home, capsys):
    """第 1 步：「蜗牛邮递员送来第二封信，它念信、问你学得怎么样、送你一张邮票，
    再托蜗牛把回信捎回去」。"""
    assert story_check.main(shlex.split("preview ch2_report --sheet build/sheet.png")) == 0
    out = capsys.readouterr().out
    for word in (
        "配角上场  它：「慢慢，又有信？」",
        "看信  它：「「学得怎么样了？」」",
        "选项：",
        "送你：📮 桌外邮票",
        "配角退场  它：「回信麻烦你捎回去」",
    ):
        assert word in out, word
    assert re.search(r"^对照图：build/sheet\.png（\d+ 格）$", out, flags=re.M), out


def test_the_help_the_tutorial_points_to_is_there(capsys):
    mentioned = re.findall(r"`(?:python scripts/story_check\.py )?(\w+ -h)`", TEXT)
    assert sorted(mentioned) == ["check -h", "list -h", "preview -h"]
    for argv in mentioned:
        with pytest.raises(SystemExit) as left:
            story_check.main(argv.split())
        assert left.value.code == 0
        assert "story_check.py" in capsys.readouterr().out


def test_the_passing_message_and_make_lint_are_as_the_tutorial_says(stories, capsys):
    step = TEXT.split("## 第 6 步")[1].split("**列出来。**")[0]
    quoted = "剧情检查通过：… 个文件，… 个片段（严格模式）"
    assert quoted in step and "`make lint` 里跑的就是它" in step
    assert story_check.main([]) == 0
    assert _is_said(quoted, capsys.readouterr().out.splitlines())
    recipe = (ROOT / "Makefile").read_text(encoding="utf-8").split("\nlint:", 1)[1]
    assert "scripts/story_check.py" in recipe.split("\n\n", 1)[0]


def test_every_preview_option_is_taught_with_the_defaults_it_really_has():
    """教程的选项表一个都不许漏；写了缺省值的，和工具自己的缺省值一样。"""
    table = TEXT.split("加选项：")[1].split("对照图长这样")[0]
    parser = story_check.build_parser().commands["preview"]
    for action in parser._actions:
        if action.dest == "help":  # ``preview -h`` 教程另有一句
            continue
        for flag in action.option_strings:
            assert flag in table, f"教程的选项表里没有 {flag}"
    assert "--lines" in TEXT and "`--lang en`" in table
    args = parser.parse_intermixed_args(["ch9_found"])
    assert (args.think, args.fps, args.at, args.character) == (3.0, 8, "18:00", "")
    assert "默认 3" in table and "默认 8" in table and "不写是傍晚六点" in table


# ---------------------------------------------------------------- 教程里讲的规矩，预览里看得到


def test_the_first_beat_plays_as_written(stories, qapp, home):
    """教程第 3 步讲的那一段：往右走、往右看，冒爱心送弹珠，停下来问你，点完跳一下收尾。"""
    lines = _play("ch9_found", story_check.story_files())
    assert lines[0] == "预览 ch9_found「墙边有个亮亮的」  duck/m  中文  从 18:00 开讲"
    assert _timeline(lines) == [
        "   0.0 秒  往右走  它：「墙边有个亮亮的」",
        "          停 3.0 秒",
        "   3.0 秒  往右看  它：「是颗玻璃弹珠」",
        "          停 3.0 秒",
        "   6.0 秒  比心  它：「捡到的，归你」",
        "          送你：🔵 玻璃弹珠",
        "          停 3.0 秒",
        "   9.0 秒  待着  它：「往里看，像什么？」",
        "          选项：sea「像一片海」 / sky「像一小块天」",
        "          停 3.0 秒",
        "  12.0 秒  你点了「像一片海」→ 它：「那里面能游泳」",
        "          记下标记 ch9_sea",
        "          停 2.5 秒",
        "  14.6 秒  跳一下  它：「明天再给它找个伴」",
        "          停 3.0 秒",
        "  17.6 秒  结束：这一段算看过了。一共 17.6 秒",
    ]


def test_not_picking_means_no_flag_and_both_branches_are_skipped(stories, qapp, home):
    """「停在选项上等你 45 秒，不选就当没问过…示例里那两步都跳过，开场就是蜗牛上场」。"""
    files = story_check.story_files()
    lines = _play("ch9_found", files, pick=["none"])
    assert "          你没选：选项摆到点自己收起来了（45 秒），接着往下放" in lines
    assert not [line for line in lines if "记下标记" in line or "你点了「" in line]
    lines = _play("ch9_postcard", files)
    assert _timeline(lines)[0] == "   0.0 秒  配角上场", "开场就是蜗牛上场"
    assert "          跳过「弹珠里的海，还蓝着」（要有标记 ch9_sea）" in lines
    assert "          跳过「弹珠里的天，还蓝着」（要有标记 ch9_sky）" in lines


def test_the_opening_line_for_the_time_you_did_not_pick_works_as_told(tmp_path, qapp, home):
    """「想让这种情况也有一句开头，再加一步 if_not_flag」：照做，校验过，没选的那次它说这一句。"""
    chapter = _sample()
    chapter["beats"][1]["scene"].insert(
        0, {"do": "idle", "if_not_flag": ["ch9_sea", "ch9_sky"], "say": "口袋里多了个亮亮的"}
    )
    files = story_check.story_files() + [_write(tmp_path / CHAPTER, chapter)]
    assert story_check.check_stories(files, strict=True) == []
    lines = _play("ch9_postcard", files)
    assert _timeline(lines)[0] == "   0.0 秒  待着  它：「口袋里多了个亮亮的」"
    lines = _play("ch9_postcard", files, flags=["ch9_sky"])
    assert "          跳过「口袋里多了个亮亮的」（有标记 ch9_sea、ch9_sky 就不放）" in lines
    assert "它：「弹珠里的天，还蓝着」" in "\n".join(lines)
    assert "它：「口袋里多了个亮亮的」" not in lines


def test_replaying_shows_no_choices_and_follows_the_choice_you_made(stories, qapp, home):
    """「回看的时候不出选项，台词按你当初的选择走」。"""
    files = story_check.story_files()
    lines = _play("ch9_found", files, replay=True)
    assert "当作回看：不显示选项，不动进度" in lines[2]
    assert not [line for line in lines if "选项：" in line or "你点了「" in line]
    assert "它：「往里看，像什么？」" in "\n".join(lines)
    lines = _play("ch9_postcard", files, replay=True, flags=["ch9_sky"])
    assert "它：「弹珠里的天，还蓝着」" in "\n".join(lines)
    assert "跳过「弹珠里的海，还蓝着」" in "\n".join(lines)


def test_english_is_read_and_a_line_without_it_falls_back(tmp_path, qapp, home):
    """「--lang en 念英文台词」；「那一句没写 en，缺的语言回退中文」。"""
    chapter = _sample()
    chapter["beats"].extend(copy.deepcopy(_extra_beats()))
    files = story_check.story_files() + [_write(tmp_path / CHAPTER, chapter)]
    lines = _play("ch9_found", files, lang="en")
    assert lines[0] == "预览 ch9_found「Something Shiny」  duck/m  English  从 18:00 开讲"
    timeline = _timeline(lines)
    assert "它：「Something shiny over there」" in "\n".join(timeline)
    assert not [line for line in timeline if re.search(r"它：「[^」]*[一-鿿]", line)], (
        "英文界面下不漏中文"
    )
    lines = _play("ch9_sea_again", files, lang="en")
    assert "它：「闭上眼，满屋子是海」" in "\n".join(_timeline(lines)), "没写英文的回退中文"


def test_the_clock_and_the_pet_can_be_changed(stories, qapp, home):
    lines = _play(
        "ch9_found", story_check.story_files(), at="20:30", date="3-14", character="penguin"
    )
    assert lines[0] == "预览 ch9_found「墙边有个亮亮的」  penguin/m  中文  从 20:30 开讲"


def test_the_reminders_the_tutorial_promises_are_really_said(tmp_path, qapp, home):
    """排错表里说的两句提醒，预览器真的会说。"""
    chapter = _sample()
    chapter["beats"][1]["trigger"]["characters"] = ["penguin"]
    files = story_check.story_files() + [_write(tmp_path / CHAPTER, chapter)]
    lines = _play("ch9_postcard", files)
    assert "提醒：这一段不是写给这只桌宠的，真机上它看不到。你点了名，才放给你看。" in lines[:5]
    lines = _play("ch9_found", files, character="fox")
    # 正文里引的半句：对得上开头那一行里的几个字就行
    assert re.search(_pattern("不认识角色「…」，换成了 duck"), "\n".join(lines[:3]))
    for quoted in ("「这一段不是写给这只桌宠的」", "「不认识角色「…」，换成了 duck」"):
        assert quoted in TEXT, "教程里引的就是这两句"


# ---------------------------------------------------------------- 出问题了怎么办


def _no_chapter_id(data: dict) -> None:
    del data["id"]


def _a_line_too_long(data: dict) -> None:
    _first_scene(data)[2]["say"] = "捡到的，归你了，好好收着别弄丢了"


def _an_english_line_too_long(data: dict) -> None:
    _first_scene(data)[2]["say"] = {
        "zh": "捡到的，归你",
        "en": "Found it. It's yours, keep it safe and sound",
    }


def _a_guilty_word(data: dict) -> None:
    _first_scene(data)[2]["say"] = "对不起，是我不好"


def _hours_written_wrong(data: dict) -> None:
    data["beats"][0]["trigger"]["hours"] = "下午"


def _a_mistyped_field(data: dict) -> None:
    trigger = data["beats"][0]["trigger"]
    trigger["ours"] = trigger.pop("hours")


def _avoid_festival_in_quotes(data: dict) -> None:
    data["beats"][0]["trigger"]["avoid_festival"] = "yes"


def _festival_and_avoid_festival(data: dict) -> None:
    data["beats"][0]["trigger"]["festival"] = "pi_day"


def _a_mistyped_character(data: dict) -> None:
    data["beats"][0]["trigger"]["characters"] = ["duckk"]


def _a_flag_nobody_sets(data: dict) -> None:
    """那个选项没写 flag，后面又拿它当条件： trigger、步骤里的 if_flag 都会报，选项自己也报。"""
    del _first_scene(data)[3]["choices"][0]["flag"]
    data["beats"][1]["trigger"]["needs_flag"] = "ch9_sea"


def _a_mistyped_beat(data: dict) -> None:
    data["beats"][0]["trigger"]["after_beat"] = "ch4_saty"


def _waiting_for_a_later_beat(data: dict) -> None:
    data["beats"][0]["trigger"]["after_beat"] = "ch9_postcard"


def _a_beat_id_another_chapter_uses(data: dict) -> None:
    data["beats"][0]["id"] = "ch4_stay"


def _the_snail_speaks_after_leaving(data: dict) -> None:
    data["beats"][1]["scene"].append({"who": "snail", "say": "不客气"})


def _a_choice_without_a_flag(data: dict) -> None:
    del _first_scene(data)[3]["choices"][0]["flag"]


def _a_label_too_long_for_the_pill(data: dict) -> None:
    _first_scene(data)[3]["choices"][1]["label"] = "像一小块蓝蓝的天"


def _an_item_without_a_name(data: dict) -> None:
    del data["items"]


def _too_many_lines_in_one_beat(data: dict) -> None:
    _first_scene(data).extend(
        {"do": "idle", "say": line}
        for line in (
            "转一圈，光也跟着转",
            "放到桌上滚一滚",
            "听见叮的一声",
            "滚到键盘旁边停下",
            "挨着暖手的地方",
            "先在这儿待一会儿",
            "明天再来找你玩",
        )
    )


NO_FLAG_QUOTE = "…choices[0]: 没写 flag，选过之后它记不住"
UNREADABLE_QUOTE = "…: 读不出来（Expecting ',' delimiter: line 5 column 3）"

# 排错表第一栏引的校验器原话 → 把示例章改坏的办法 → 它会报几处。
# 引话开头的 … 是省略的位置（哪个文件、第几段、第几步）。
BROKEN = [
    pytest.param("缺少章节 id", _no_chapter_id, 1, id="缺少章节 id"),
    pytest.param("…scene[2].say: 中文超过 14 字（16 字）", _a_line_too_long, 1, id="中文太长"),
    pytest.param("…say: 英文超过 40 个字符", _an_english_line_too_long, 1, id="英文太长"),
    pytest.param("…say: 叙事红线，不要出现「对不起」", _a_guilty_word, 1, id="叙事红线"),
    pytest.param(
        '…trigger.hours: 写法不对（要写成 "16:00-21:00"）: …',
        _hours_written_wrong,
        1,
        id="钟点写法",
    ),
    pytest.param("…trigger.ours: 不认识的字段", _a_mistyped_field, 1, id="字段拼错"),
    pytest.param(
        "…trigger.avoid_festival: 必须是 true 或 false",
        _avoid_festival_in_quotes,
        1,
        id="avoid_festival 的值",
    ),
    pytest.param(
        "…trigger: 又写 festival 又写 avoid_festival，这样永远轮不到",
        _festival_and_avoid_festival,
        1,
        id="又 festival 又 avoid_festival",
    ),
    pytest.param(
        "…trigger.characters: 不认识的角色 'duckk'（有的是：…）",
        _a_mistyped_character,
        1,
        id="角色 id 拼错",
    ),
    pytest.param(
        "…trigger: 没有哪一步会记下标记 'ch9_sea'",
        _a_flag_nobody_sets,
        3,
        id="没人记下的标记",
    ),
    pytest.param(
        "…trigger.after_beat: 没有哪一段叫 'ch4_saty'",
        _a_mistyped_beat,
        1,
        id="after_beat 拼错",
    ),
    pytest.param(
        "…trigger.after_beat: '…' 排在本片段后面（或者就是它自己），永远轮不到",
        _waiting_for_a_later_beat,
        1,
        id="等后面的一段",
    ),
    pytest.param(
        "…: 片段 id 和 ch4.json 里的重复了（所有章节里不能重复：进度记的是它）",
        _a_beat_id_another_chapter_uses,
        1,
        id="片段 id 重复",
    ),
    pytest.param(
        "…scene[7]: 配角还没上场（或者已经退场）就在说话",
        _the_snail_speaks_after_leaving,
        1,
        id="配角不在场上",
    ),
    pytest.param(NO_FLAG_QUOTE, _a_choice_without_a_flag, 2, id="选项没写 flag"),
    pytest.param(
        "…choices[1].label: 「像一小块蓝蓝的天」太长了，选项的药丸里放不下，真机上会被省略成「…」",
        _a_label_too_long_for_the_pill,
        1,
        id="选项的字太长",
    ),
    pytest.param(
        "…: 纪念物 'ch9_marble' 没有在 items 里起名字",
        _an_item_without_a_name,
        1,
        id="纪念物没起名字",
    ),
    pytest.param(
        "beats[0]: 一段里说了 13 句，太长了（建议不超过 12 句）",
        _too_many_lines_in_one_beat,
        1,
        id="一段太长",
    ),
]
PREVIEW_MESSAGES = (
    "没有「ch9_fond」这一段。有的是：…",
    "参数不对：…",
    "…」放不进药丸，真机上显示成「…」",
)


def _pattern(quote: str) -> str:
    """教程里引的一句话 → 正则：``…`` 是省略的位置，别的一字不差。"""
    return ".*".join(re.escape(part) for part in quote.split("…"))


def _is_said(quote: str, lines) -> bool:
    """工具说的某一行和这句引话对得上。引话不是以 ``…`` 开头的，要从一行的开头对上。"""
    look = re.search if quote.startswith("…") else re.match
    return any(look(_pattern(quote), line) for line in lines)


def _report(mutation, tmp_path) -> list:
    """把示例章改坏，照教程说的和内置的几章一起校验；返回去掉文件名之后的问题。"""
    data = _sample()
    mutation(data)
    files = story_check.story_files() + [_write(tmp_path / CHAPTER, data)]
    return [
        line.removeprefix(f"{CHAPTER}: ") for line in story_check.check_stories(files, strict=True)
    ]


def test_a_broken_json_is_pointed_at_by_line_and_column(tmp_path, capsys):
    """教程引的那句报错是真的：照教程贴的那份文件，第 4 行末尾少个逗号，它说第 5 行第 3 列。"""
    lines = _blocks("json")[0].split("\n")
    assert lines[4].startswith('  "items"') and lines[3].endswith(","), "教程里贴的那份文件变了"
    lines[3] = lines[3][:-1]
    path = tmp_path / CHAPTER
    path.write_text("\n".join(lines), encoding="utf-8")
    assert story_check.main([str(path)]) == 2, "文件读不到是 2"
    assert UNREADABLE_QUOTE in TEXT
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "剧情有 1 处问题：" and _is_said(UNREADABLE_QUOTE, out[1:])


@pytest.mark.parametrize("quote, mutation, problems", BROKEN)
def test_every_check_message_quoted_in_the_troubleshooting_table_is_real(
    quote, mutation, problems, tmp_path, capsys
):
    """排错表里引的每一句校验器的原话：把示例章照它说的改坏，它真会这么说，退出码是 1。"""
    report = _report(mutation, tmp_path)
    assert _is_said(quote, report), report
    assert len(report) == problems, report
    if mutation is _a_flag_nobody_sets:
        assert _is_said(NO_FLAG_QUOTE, report), "同一次还报了选项没写 flag"
    argv = [str(tmp_path / CHAPTER), *map(str, story_check.story_files())]
    assert story_check.main(argv) == 1
    assert "剧情有" in capsys.readouterr().out


def test_the_preview_messages_quoted_in_the_table_are_real(qapp, home, tmp_path):
    """排错表里引的三句预览器的原话都是真的：点名一段不存在的、参数写错了，各说各的那句；
    选项的字太长，它量的是真字体，说的是真机上省略成什么样。"""
    files = story_check.story_files()
    lines: list = []
    assert story_check.load_preview().main("ch9_fond", files, out=lines.append) == 2
    assert _is_said(PREVIEW_MESSAGES[0], lines)
    lines = []
    assert story_check.load_preview().main("ch9_found", files, out=lines.append, think=-1) == 2
    assert lines == ["参数不对：--think 不能是负数"]
    assert _is_said(PREVIEW_MESSAGES[1], lines)
    # 选项的字长得离谱：哪种字体下都放不下。省掉几个字各平台不一样，只认「掐掉一截、补个省略号」
    data = _sample()
    long = "像一小块蓝蓝的天，上头还有一朵慢慢飘的白云"
    _first_scene(data)[3]["choices"][1]["label"] = long
    lines = _play("ch9_found", files + [_write(tmp_path / CHAPTER, data)], think=1.0)
    assert _is_said(PREVIEW_MESSAGES[2], lines), lines
    note = next(line for line in lines if "放不进药丸" in line)
    cut = re.search(r"显示成「(.*?)」", note).group(1)
    assert cut.endswith("…") and long.startswith(cut[:-1]), note


def test_the_troubleshooting_table_quotes_nothing_this_file_does_not_check():
    """排错表第一栏每一句引话都在上面试过；上面试过的也都在表里。"""
    table = TEXT.split("## 出问题了怎么办")[1].split("\n## ")[0]
    # 第一栏整个是一句引话的（第一栏以 `preview` 开头的那一行引的是半句，在别处试）
    quoted = re.findall(r"^\| `([^`|]+)` \|", table, flags=re.M)
    assert sorted(quoted) == sorted(
        [param.values[0] for param in BROKEN] + list(PREVIEW_MESSAGES) + [UNREADABLE_QUOTE]
    )


# ---------------------------------------------------------------- 链接和图


def test_every_link_in_the_tutorial_leads_somewhere_that_exists():
    links = re.findall(r"\]\(([^)]+)\)", TEXT)
    assert len(links) >= 8
    for link in links:
        file_part, _, anchor = link.partition("#")
        target = (DOC.parent / file_part).resolve()
        assert target.exists(), link
        if anchor:
            headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), flags=re.M)
            assert anchor in headings, f"{link}：没有这一节"


PICTURES = {
    "ch9_found": ("story-01-found.png", []),
    "ch9_postcard": ("story-02-postcard.png", ["--flags", "ch9_sea"]),
}


@pytest.mark.parametrize("beat", sorted(PICTURES))
def test_the_pictures_in_the_tutorial_are_what_the_tool_draws_now(
    beat, stories, qapp, home, capsys, tmp_path
):
    """两张对照图都是预览器自己出的：那一段今天放一遍还是六格，图的大小和现在出的一样。
    步数变了、格子的大小变了，教程的图要重出。"""
    name, options = PICTURES[beat]
    sheet = tmp_path / "sheet.png"
    assert story_check.main(["preview", beat, "--sheet", str(sheet), *options]) == 0
    out = capsys.readouterr().out
    # 打出来的路径一律正斜杠；Windows 的原生写法是反斜杠，期待的这边跟着转
    assert re.search(rf"^对照图：{re.escape(Path(sheet).as_posix())}（6 格）$", out, flags=re.M), (
        out
    )
    picture = QImage(str(DOC.parent / "assets" / "tutorial" / name))
    fresh = QImage(str(sheet))
    assert not picture.isNull() and picture.size() == fresh.size()
    assert f"](assets/tutorial/{name})" in TEXT
