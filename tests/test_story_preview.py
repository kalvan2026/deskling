"""预览器（scripts/story_preview.py，走 ``story_check.py preview`` 调）：不开程序，把一段剧情
离屏放一遍，终端里按时间线打印「动作 + 台词 + 旁白 / 选项」，要的话画面存成 PNG。
这里看的是它记下来的时间线对不对、选项怎么点、前情和回看、换一只来演、参数不对时的退出码；
还有选项的字和脚边的药丸：放不下的它说出来，校验器抄的那份数和药丸的对得上。

钟是假的、骰子是定死的：同一段每次放得一模一样，所以下面的时间线可以逐行对。
窗口都在离屏平台上开，不弹出来。
"""

from __future__ import annotations

import importlib.util
import json
import re
import shlex
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QFontMetricsF, QImage

from deskling import characters
from deskling.behavior.story import load_stories
from deskling.ui import choice_bubble, fonts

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

# 一份小章节：第一段有走路、送纪念物、一组选项；第二段按标记分岔，配角说一句话
CHAPTER = {
    "id": "t",
    "title": {"zh": "试一试", "en": "A Try"},
    "items": {"t_bell": {"emoji": "🔔", "zh": "小铃铛", "en": "A little bell"}},
    "beats": [
        {
            "id": "t_ask",
            "title": {"zh": "戴不戴", "en": "To Wear or Not"},
            "recap": {"zh": "它捡到一只小铃铛", "en": "It found a little bell"},
            "trigger": {"after_beat": "ch4_stay", "gap_days": 1},
            "scene": [
                {
                    "do": "walk_left",
                    "say": {"zh": "捡到一只小铃铛", "en": "I found a little bell"},
                },
                {
                    "do": "hearts",
                    "give": "t_bell",
                    "say": {"zh": "戴上试试？", "en": "Wear it?"},
                    "choices": [
                        {"id": "wear", "label": "戴", "flag": "t_worn", "reply": "叮"},
                        {
                            "id": "pocket",
                            "label": "放口袋",
                            "flag": "t_pocketed",
                            "reply": "好，先收着",
                        },
                    ],
                },
                {"do": "hop", "say": {"zh": "走两步听听", "en": "A few steps to hear it"}},
            ],
        },
        {
            "id": "t_next",
            "title": "第二天",
            "trigger": {"gap_days": 1, "characters": ["penguin"]},
            "scene": [
                {"do": "idle", "if_flag": "t_worn", "say": "铃铛还在响"},
                {"do": "idle", "if_not_flag": "t_worn", "say": "口袋里安安静静"},
                {"do": "npc_enter", "npc": "snail"},
                {"who": "snail", "say": "叮当叮当"},
                {"do": "npc_exit", "npc": "snail", "say": "送你到门口"},
            ],
        },
    ],
}

WHEN = "真机上什么时候放：刚开机走进来、你刚回来、你歇下来的时候；看过「我还没学完」（ch4_stay）之后，再隔 1 天。这里不管这些：你点了名，它就放（全部片段的条件看 story_check.py list）"
SETUP = "已有的标记：没有  ｜  选项：每一组都点第一个，想 3 秒再点"
HEAD = ["预览 t_ask「戴不戴」  duck/m  中文  从 18:00 开讲", WHEN, SETUP, ""]
ASK = [
    "   0.0 秒  往左走  它：「捡到一只小铃铛」",
    "          停 3.0 秒",
    "   3.0 秒  比心  它：「戴上试试？」",
    "          选项：wear「戴」 / pocket「放口袋」",
    "          送你：🔔 小铃铛",
    "          停 3.0 秒",
    "   6.0 秒  你点了「戴」→ 它：「叮」",
    "          记下标记 t_worn",
    "          停 2.0 秒",
    "   8.0 秒  跳一下  它：「走两步听听」",
    "          停 3.0 秒",
    "  11.1 秒  结束：这一段算看过了。一共 11.1 秒",
]
TAIL = ["", "走到了第 3 步、放出来 4 句（跳过 0 步）。"]


@pytest.fixture
def preview(qapp, home):
    """预览器到这儿才加载（它带着 Qt）。窗口都在离屏平台上开。"""
    return story_check.load_preview()


@pytest.fixture
def chapter(tmp_path):
    """那份小章节写进临时目录，和内置的几章一起读（``after_beat`` 等的那一段要念得出标题）。"""
    path = tmp_path / "t.json"
    path.write_text(json.dumps(CHAPTER, ensure_ascii=False), encoding="utf-8")
    return story_check.story_files() + [path]


def _play(preview, chapter, beat, **options):
    """放一遍，返回 (退出码, 打印出来的每一行)。开头那几行是一次打出来的，拆开算；
    空行（它自己 ``out("")`` 打出来的）也留着，和终端里看到的一行对一行。"""
    lines: list = []
    code = preview.main(beat, chapter, out=lambda text: lines.extend(text.split("\n")), **options)
    return code, lines


def _yellow(path: Path) -> int:
    """这张图里黄色的像素数（鸭鸭身上的颜色）。隔四个点数一个，再乘回去。"""
    image = QImage(str(path))
    assert not image.isNull()
    yellow = 0
    for y in range(0, image.height(), 4):
        for x in range(0, image.width(), 4):
            color = image.pixelColor(x, y)
            yellow += color.red() > 200 and color.green() > 150 and color.blue() < 120
    return yellow * 16


# ---------------------------------------------------------------- 时间线


def test_it_plays_a_beat_offscreen_and_prints_what_happened_when(preview, chapter):
    """开头说放的是哪一段、真机上什么时候放；然后第几秒做了什么、说了什么、停多久；
    最后一步、一句的总数。同一段再放一遍，一字不差。"""
    assert _play(preview, chapter, "t_ask") == (0, HEAD + ASK + TAIL)
    assert _play(preview, chapter, "t_ask") == (0, HEAD + ASK + TAIL), "每次放得一模一样"


def test_every_step_names_its_action_and_says_who_is_speaking(preview, chapter):
    """画面上的动作念成人话，配角的句子注明是蜗牛说的，它上下场也各记一笔。"""
    code, lines = _play(preview, chapter, "t_next", character="penguin", flags=["t_worn"])
    assert code == 0
    assert lines == [
        "预览 t_next「第二天」  penguin/m  中文  从 18:00 开讲",
        WHEN.replace("看过「我还没学完」（ch4_stay）之后，再隔 1 天", "离上一段隔 1 天").replace(
            "。这里不管这些", "；只给这几只放：penguin。这里不管这些"
        ),
        "已有的标记：t_worn  ｜  选项：每一组都点第一个，想 3 秒再点",
        "",
        "   0.0 秒  待着  它：「铃铛还在响」",
        "          停 3.0 秒",
        "   3.0 秒  配角上场",
        "          跳过「口袋里安安静静」（有标记 t_worn 就不放）",
        "          蜗牛上场",
        "          停 3.0 秒",
        "   6.0 秒  待着  蜗牛：「叮当叮当」",
        "          停 3.0 秒",
        "   9.0 秒  配角退场  它：「送你到门口」",
        "          蜗牛退场",
        "          停 3.0 秒",
        "  12.0 秒  结束：这一段算看过了。一共 12.0 秒",
        "",
        "走到了第 4 步、放出来 3 句（跳过 1 步）。",
    ]


def test_the_flags_you_bring_decide_which_lines_are_skipped_and_it_says_so(preview, chapter):
    code, lines = _play(preview, chapter, "t_next", flags=["t_pocketed"])
    assert code == 0
    said = [line for line in lines if "秒  " in line]
    assert said == [
        "   0.0 秒  待着  它：「口袋里安安静静」",
        "   3.0 秒  配角上场",
        "   6.0 秒  待着  蜗牛：「叮当叮当」",
        "   9.0 秒  配角退场  它：「送你到门口」",
        "  12.0 秒  结束：这一段算看过了。一共 12.0 秒",
    ]
    assert "          跳过「铃铛还在响」（要有标记 t_worn）" in lines
    # 这一段是写给企鹅的：鸭鸭点了名也放给你看，开头提醒一句
    assert lines[3:5] == [
        "提醒：这一段不是写给这只桌宠的，真机上它看不到。你点了名，才放给你看。",
        "",
    ]


@pytest.mark.parametrize(
    "options, setup, picked, note",
    [
        ({}, "每一组都点第一个，想 3 秒再点", "你点了「戴」→ 它：「叮」", "记下标记 t_worn"),
        (
            {"pick": ["pocket"]},
            "按顺序点 pocket（没写到的组点第一个），想 3 秒再点",
            "你点了「放口袋」→ 它：「好，先收着」",
            "记下标记 t_pocketed",
        ),
        (
            {"pick": ["nope"]},
            "按顺序点 nope（没写到的组点第一个），想 3 秒再点",
            "你点了「戴」→ 它：「叮」",
            "记下标记 t_worn",
        ),
    ],
)
def test_you_can_say_which_option_to_pick(preview, chapter, options, setup, picked, note):
    code, lines = _play(preview, chapter, "t_ask", **options)
    assert code == 0
    assert lines[2] == f"已有的标记：没有  ｜  选项：{setup}"
    assert [line for line in lines if "你点了「" in line] == [f"   6.0 秒  {picked}"]
    assert f"          {note}" in lines
    extra = (
        ["          这一组里没有选项「nope」，改点第一个"]
        if options.get("pick") == ["nope"]
        else []
    )
    assert [line for line in lines if "改点第一个" in line] == extra


@pytest.mark.parametrize(
    "options, setup",
    [
        ({"pick": ["none"]}, "一直不点，等它自己收起来（想 3 秒再点）"),
        ({"think": 60}, "每一组都点第一个，想得太久，等于一直不点"),
    ],
)
def test_not_picking_lets_the_choices_fold_up_and_the_beat_goes_on(
    preview, chapter, options, setup
):
    """到点没选：不记任何标记，接着往下放，和真机上一样。"""
    code, lines = _play(preview, chapter, "t_ask", **options)
    assert code == 0
    assert lines[2] == f"已有的标记：没有  ｜  选项：{setup}"
    assert "          选项：wear「戴」 / pocket「放口袋」" in lines
    assert "          你没选：选项摆到点自己收起来了（45 秒），接着往下放" in lines
    waited = [line for line in lines if re.fullmatch(r"          停 4[5-9]\.\d 秒", line)]
    assert len(waited) == 1, lines
    assert not [line for line in lines if "你点了「" in line or "记下标记" in line]
    assert lines[-1] == "走到了第 3 步、放出来 3 句（跳过 0 步）。"


def test_the_recap_of_the_beats_you_skipped_is_said_first(preview, chapter):
    code, lines = _play(preview, chapter, "t_next", recap=True, character="penguin")
    assert code == 0
    assert lines[2] == "已有的标记：没有  ｜  选项：每一组都点第一个，想 3 秒再点" + (
        "  ｜  本章前面 1 段当作你跳过了（开讲前补前情）"
    )
    assert lines[4:10] == [
        "   0.0 秒  （前情）它：「它捡到一只小铃铛」",
        "          停 2.8 秒",
        "   2.8 秒  待着  它：「口袋里安安静静」",
        "          跳过「铃铛还在响」（要有标记 t_worn）",
        "          停 3.0 秒",
        "   5.8 秒  配角上场",
    ]
    assert lines[-1] == "走到了第 4 步、放出来 4 句（跳过 1 步）。", "前情那一句也算一句"


def test_replaying_shows_no_choices_and_leaves_progress_alone(preview, chapter):
    """当作从右键菜单里回看：不出选项，末尾说一声不动进度。"""
    code, lines = _play(preview, chapter, "t_ask", replay=True)
    assert code == 0
    assert lines[2] == "已有的标记：没有  ｜  当作回看：不显示选项，不动进度"
    assert lines[4:] == [
        "   0.0 秒  往左走  它：「捡到一只小铃铛」",
        "          停 3.0 秒",
        "   3.0 秒  比心  它：「戴上试试？」",
        "          送你：🔔 小铃铛",
        "          停 3.0 秒",
        "   6.0 秒  跳一下  它：「走两步听听」",
        "          停 3.0 秒",
        "   9.0 秒  结束：这是回看，不动进度。一共 9.0 秒",
        "",
        "走到了第 3 步、放出来 3 句（跳过 0 步）。",
    ]


def test_it_can_say_the_lines_in_english(preview, chapter):
    """念英文台词（按它自己的声线写的）；纪念物的名字、等的那一段的标题也换。"""
    code, lines = _play(preview, chapter, "t_ask", lang="en", variant="f")
    assert code == 0
    assert lines[:4] == [
        "预览 t_ask「To Wear or Not」  duck/f  English  从 18:00 开讲",
        WHEN.replace("「我还没学完」", "「Not done learning yet」"),
        SETUP,
        "",
    ]
    assert lines[4:8] == [
        "   0.0 秒  往左走  它：「I found a little bell」",
        "          停 4.9 秒",
        "   4.9 秒  比心  它：「Wear it?」",
        "          选项：wear「戴」 / pocket「放口袋」",
    ]
    assert "          送你：🔔 A little bell" in lines
    assert "   9.9 秒  跳一下  它：「A few steps to hear it」" in lines, "英文长，停得也久一点"
    assert "「捡到一只小铃铛」" not in "\n".join(lines), "英文界面下不漏中文"


def test_another_pet_can_play_the_part_and_a_mistyped_one_falls_back(preview, chapter):
    known = "、".join(characters.ids())
    code, lines = _play(preview, chapter, "t_ask", character="penguin")
    assert code == 0
    assert lines == [HEAD[0].replace("duck/m", "penguin/m"), *HEAD[1:], *ASK, *TAIL], (
        "换一只来演，台词和停顿都一样"
    )
    code, lines = _play(preview, chapter, "t_ask", character="fox")
    assert code == 0
    assert lines == [
        HEAD[0],
        f"（不认识角色「fox」，换成了 duck。有的是：{known}）",
        *HEAD[1:],
        *ASK,
        *TAIL,
    ]


# ---------------------------------------------------------------- 选项的字放不放得下


LONG_LABEL = "你早就是这儿的人了哪儿也不去了"


def test_the_checker_uses_the_pill_s_own_numbers():
    """校验器不开窗口，量不了字：药丸最宽多少、字两边留多少、字是几号，它抄了一份常数。
    那边一改，这边要跟着改。"""
    assert (
        story_check.PILL_MAX_W,
        story_check.PILL_PAD_X,
        story_check.PILL_FONT_PT,
    ) == (choice_bubble.PILL_MAX_W, choice_bubble.PILL_PAD_X, choice_bubble.FONT_SIZE)


def test_a_choice_label_that_does_not_fit_the_pill_is_said_with_what_the_pill_really_shows(
    preview, chapter, tmp_path
):
    """选项写在脚边的小药丸里，放不下的字真机上会被省略。预览器量的是真字体：时间线上说出
    省略成什么样；放得下的一句不多说。这么长的一句哪种字体下都放不下，校验器也报它。"""
    data = json.loads(json.dumps(CHAPTER))
    data["beats"][0]["scene"][1]["choices"][1] = {
        "id": "long",
        "label": LONG_LABEL,
        "flag": "t_long",
        "reply": "好",
    }
    path = tmp_path / "long.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    files = story_check.story_files() + [path]
    code, lines = _play(preview, files, "t_ask")
    assert code == 0
    assert f"          选项：wear「戴」 / long「{LONG_LABEL}」" in lines
    (note,) = [line for line in lines if "放不进药丸" in line]
    cut = re.search(r"真机上显示成「(.*?)」$", note).group(1)
    assert note.startswith(f"          「{LONG_LABEL}」放不进药丸，真机上显示成「")
    assert cut.endswith("…") and LONG_LABEL.startswith(cut[:-1]) and cut != LONG_LABEL
    assert story_check.check_stories(files, strict=True) == [
        f"long.json: beats[0] t_ask.scene[1].choices[1].label: 「{LONG_LABEL}」太长了，选项的药丸里"
        "放不下，真机上会被省略成「…」（汉字最多 6 个，英文十个字母上下）"
    ]
    plain, lines = _play(preview, chapter, "t_ask")
    assert plain == 0 and not [line for line in lines if "放不进药丸" in line], "放得下的不说"


def _builtin_choice_labels() -> list:
    """内置各章的选项文字：中文界面、英文界面各自看到的那些，去重。"""
    labels = []
    for lang in ("zh", "en"):
        for story in load_stories(lang=lang):
            for beat in story.beats:
                for step in beat.steps:
                    for choice in step.choices:
                        if choice.label not in labels:
                            labels.append(choice.label)
    return labels


@pytest.mark.skipif(sys.platform != "darwin", reason="字宽只在 macOS 的界面字体上量过")
@pytest.mark.parametrize("size", ["s", "m", "l"])
def test_every_choice_label_of_the_builtin_stories_fits_its_pill(qapp, qtbot, size):
    """内置各章的每一句选项，在真的药丸里都放得下，一个字不被省略；校验器按字估的宽度不比
    量出来的窄，所以它放过的这里一定放得下。三档字号下都是这样（药丸和字按同一个倍率缩）。
    别的平台的字体宽窄不一，不在这里下结论：拿不准用 preview 在那台机器上看。"""
    previous = fonts.set_text_size(size)
    try:
        bubble = choice_bubble.ChoiceBubble(timeout_sec=5.0, reduced_motion=lambda: True)
        qtbot.addWidget(bubble)
        labels = _builtin_choice_labels()
        chinese = [label for label in labels if re.search(r"[一-鿿]", label)]
        assert len(chinese) >= 10 and len(labels) - len(chinese) >= 10, "中文的、英文的都量到"
        for start in range(0, len(labels), choice_bubble.MAX_OPTIONS):
            part = labels[start : start + choice_bubble.MAX_OPTIONS]
            group = [(str(i), label) for i, label in enumerate(part)]
            bubble.offer(QPoint(640, 400), group)
            metrics = QFontMetricsF(bubble.buttons[0].font())
            em = metrics.horizontalAdvance("字")
            for (_cid, label), button in zip(group, bubble.buttons):
                assert button.text() == label, f"「{label}」在药丸里被省略成「{button.text()}」"
                measured = metrics.horizontalAdvance(label)
                assert story_check.pill_ems(label) * em >= measured, f"「{label}」估窄了"
    finally:
        fonts.set_text_size(previous)


# ---------------------------------------------------------------- 钟和画面


def test_the_clock_can_be_set(preview, chapter):
    year, (month, day) = preview.PREVIEW_YEAR, preview.DEFAULT_DAY
    plain = time.mktime((year, month, day, 18, 0, 0, 0, 0, -1))
    assert preview.parse_moment(preview.DEFAULT_AT, "") == plain, "不写就是傍晚六点、一个平常的日子"
    assert preview.parse_moment("09:05", "2-14") == time.mktime((year, 2, 14, 9, 5, 0, 0, 0, -1))
    with pytest.raises(ValueError, match=r"现在是「9:5」"):
        preview.parse_moment("9:5", "")
    code, lines = _play(preview, chapter, "t_ask", at="20:30", date="12-21")
    assert code == 0
    assert lines[0] == "预览 t_ask「戴不戴」  duck/m  中文  从 20:30 开讲"


@pytest.mark.parametrize(
    "options, message",
    [
        ({"at": "25:00"}, "--at 要写成几点几分（HH:MM，比如 18:00），现在是「25:00」"),
        ({"at": "晚上"}, "--at 要写成几点几分（HH:MM，比如 18:00），现在是「晚上」"),
        ({"date": "2月1日"}, "--date 要写成几月几日：月、一个减号、日（MM-DD），现在是「2月1日」"),
        ({"date": "02-30"}, "没有这一天：2 月 30 日"),
        ({"think": -1}, "--think 不能是负数"),
        ({"fps": 0}, "--fps 要大于 0"),
        ({"scale": 0}, "--scale 要大于 0"),
        ({"width": 100, "height": 100}, "虚拟屏幕太小了（至少 320 × 200）"),
    ],
)
def test_bad_arguments_are_refused_before_anything_is_played(preview, chapter, options, message):
    assert _play(preview, chapter, "t_ask", **options) == (2, [f"参数不对：{message}"])


def test_a_beat_that_is_not_there_is_said_with_the_ones_there_are(preview, chapter):
    mine = chapter[-1:]
    assert _play(preview, mine, "t_fond") == (2, ["没有「t_fond」这一段。有的是：t_ask, t_next"])
    assert _play(preview, mine, "") == (2, ["参数不对：要点名一段：preview 片段id"])
    code, lines = _play(preview, [], "ch4_stay")  # 不给文件就是内置的全部章节
    assert code == 0 and lines[0] == "预览 ch4_stay「我还没学完」  duck/m  中文  从 18:00 开讲"


def test_the_sheet_shows_a_frame_of_every_step_with_its_line_underneath(preview, chapter, tmp_path):
    """对照图：时间线上每件事一格（三步加点完选项那句回话），一行最多三格，底下写台词。"""
    sheet = tmp_path / "sheets" / "ask.png"
    code, lines = _play(preview, chapter, "t_ask", sheet=sheet)
    assert code == 0
    # 打出来的路径一律正斜杠（zip 里、日志里都好认）；Windows 的原生路径是反斜杠，
    # 期待的这边也转成同一种写法再比
    assert lines[-3] == f"对照图：{Path(sheet).as_posix()}（4 格）"
    image = QImage(str(sheet))
    tile_h = round(preview.TILE_W * preview.DEFAULT_HEIGHT / preview.DEFAULT_WIDTH)
    assert not image.isNull()
    assert (image.width(), image.height()) == (
        3 * preview.TILE_W,
        2 * (tile_h + preview.CAPTION_H),
    )
    assert _yellow(sheet) > 2000, "格子里没画出鸭鸭"
    caption = image.pixelColor(preview.TILE_W // 2, tile_h + preview.CAPTION_H - 1)
    assert (caption.red(), caption.green(), caption.blue()) == (24, 27, 36), "说明那一栏的底色"


def test_every_frame_can_be_saved_as_a_png_with_the_timeline_beside_it(preview, chapter, tmp_path):
    frames = tmp_path / "frames"
    code, lines = _play(preview, chapter, "t_ask", frames_dir=frames, fps=4, scale=1)
    assert code == 0
    folder = frames / "t_ask"  # 一段一个子目录
    saved = sorted(folder.glob("frame_*.png"))
    # 一共 11.1 秒（放完之后还多走几拍，把收尾走完），每秒 4 帧
    count = int(re.search(r"（(\d+) 帧）", lines[-3])[1])
    assert lines[-3] == f"每一帧：{folder.as_posix()}（{count} 帧）"
    assert len(saved) == count and count >= 44
    first, later = QImage(str(saved[0])), QImage(str(saved[4]))
    assert (first.width(), first.height()) == (640, 360) and not later.isNull()
    assert saved[0].read_bytes() != saved[4].read_bytes(), "画面没动"
    timeline = (folder / "timeline.txt").read_text(encoding="utf-8")
    assert timeline == "\n".join(ASK) + "\n", "时间线和终端里打印的一样"


# ---------------------------------------------------------------- 从命令行走


def test_the_preview_command_passes_its_options_through(preview, chapter, tmp_path, capsys):
    sheet = tmp_path / "build" / "sheet.png"
    assert story_check.main(["preview", "t_fond", str(chapter[-1])]) == 2
    assert "没有「t_fond」这一段。有的是：" in capsys.readouterr().out

    argv = ["preview", "t_next", str(chapter[-1]), "--flags", "t_worn", "--pick", "none"]
    assert story_check.main(argv) == 0, "片段 id、文件、选项，前后都行"
    out = capsys.readouterr().out
    assert "已有的标记：t_worn  ｜  选项：一直不点，等它自己收起来（想 3 秒再点）" in out
    assert "「铃铛还在响」" in out
    assert story_check.main(["preview", "t_ask", "--sheet", str(sheet), str(chapter[-1])]) == 0
    assert f"对照图：{Path(sheet).as_posix()}（4 格）" in capsys.readouterr().out
    assert QImage(str(sheet)).width() == 3 * preview.TILE_W
    assert story_check.main(["preview", "t_ask", "--think", "-1", str(chapter[-1])]) == 2
    assert "参数不对：--think 不能是负数" in capsys.readouterr().out


def test_the_examples_in_the_preview_help_really_run(preview, tmp_path, monkeypatch, capsys):
    """说明里举的每一条预览命令，原样敲都跑得通（``build/…`` 落在临时目录里）。"""
    monkeypatch.chdir(tmp_path)
    examples = [
        shlex.split(re.split(r"\s{2,}", line.strip())[0])[2:]
        for line in story_check.PREVIEW_HELP.splitlines()
        if line.strip().startswith("python scripts/story_check.py")
    ]
    assert len(examples) == 4
    for example in examples:
        assert story_check.main(example) == 0, example
        capsys.readouterr()
    assert QImage(str(tmp_path / "build" / "sheet.png")).height() > 0
    saved = sorted((tmp_path / "build" / "frames" / "ch1_first_hour").glob("frame_*.png"))
    assert len(saved) > 10, "例子里的 --frames 没存下帧"
