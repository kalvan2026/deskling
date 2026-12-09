"""示例角色包：干干净净地装得上、画得出来，台词守规矩；教程和索引跟着它走。"""

import json
import re
import shutil
import wave
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from deskling import packs
from deskling.audio import synth
from deskling.behavior.story import GUILT_WORDS, MAX_LINE_LEN
from deskling.characters import accessories as registry
from deskling.characters import base
from deskling.render import template as render_template
from deskling.render.poses import POSES
from deskling.render.sprites import render_frame

ROOT = Path(__file__).resolve().parents[1]
PACK_ID = "pebble"
ACCESSORY_ID = "pebble_sprout"
PACK_DIR = ROOT / "examples" / "packs" / PACK_ID
INDEX = ROOT / "docs" / "PACKS.md"
TUTORIAL = ROOT / "docs" / "MAKE_CHARACTER.md"

# 这两个官方包和示例包是同时做的，谁先进仓库不一定：测试跑到的时候它还不存在，就跳过那一行
PARALLEL_PACKS = ("exam_prep", "parenting")

# 催人的词。责怪和卖惨的词表在 behavior/story.py（GUILT_WORDS），这里补上「快点」「赶紧」这一类
URGING = {
    "zh": ("快点", "赶紧", "赶快", "快去", "怎么才", "都几点", "还不快", "偷懒", "拖延", "催"),
    "en": ("hurry", "faster", "quickly", "lazy", "procrastinat"),
}
REQUIRED_POOLS = ("idle", "land", "sleep", "wake", "owner_back")
DRAWN_STATES = ("idle", "walk", "sleep", "held", "dance", "read")


@pytest.fixture(autouse=True)
def no_pack_left_behind():
    """用例跑完把包装上的东西全卸掉：角色、台词源、配饰、叫声配方都回到内置的那一套。"""
    yield
    packs.restore_all()


def _install(home: Path) -> None:
    """把示例包原样拷进一个临时主目录（绝不碰真实的主目录）。"""
    shutil.copytree(PACK_DIR, home / "packs" / PACK_ID)


def _every_line(section):
    """台词段里的每一句：单句的事件栏、列表的事件栏、分组的每一栏都走到。"""
    for value in section.values():
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            for text in value:
                yield text
        elif isinstance(value, dict):
            for texts in value.values():
                for text in texts:
                    yield text


def _inked_pixels(frame) -> int:
    """这一帧里不透明的像素数。画出来了就不该是 0。"""
    alpha = frame.toImage().convertToFormat(QImage.Format.Format_Alpha8)
    return sum(1 for byte in bytes(alpha.constBits()) if byte)


def _pixels_of_colour(frame, rgb) -> int:
    """这一帧里正好是这种颜色的像素数（边缘上被抗锯齿调和过的不算）。"""
    image = frame.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    return (
        memoryview(bytes(image.constBits()))
        .cast("I")
        .tolist()
        .count(0xFF000000 | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2])
    )


def _index_rows():
    """索引表里的每一行：(名称, 行里的链接)。表头和分隔线不算。"""
    rows = []
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 5 or cells[0] in ("", "名称") or set(cells[0]) <= set("-: "):
            continue
        rows.append(pytest.param(cells[0], re.findall(r"\]\(([^)]+)\)", line), id=cells[0]))
    return rows


def _tutorial_blocks():
    """教程里贴出来的 JSON 代码块：(代码块上面一行写的路径, 代码块内容)。

    教程的规矩是一个代码块就是一份完整的东西，代码块紧挨着的上一行写着它是哪个文件
    （反引号里的路径）。
    """
    blocks = []
    lines = TUTORIAL.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if not line.startswith("```json"):
            continue
        above = next(
            line for line in reversed(lines[:index]) if line.strip()
        )  # 代码块上面最近的非空行
        paths = re.findall(r"`([^`\s]+\.json)`", above)
        assert paths, f"教程第 {index} 行的 JSON 代码块上面一行没写清是哪个文件"
        end = next(i for i in range(index + 1, len(lines)) if lines[i].startswith("```"))
        blocks.append((paths[-1], "\n".join(lines[index + 1 : end])))
    return blocks


def _tutorial_files():
    """教程里贴出来的、照着教程一份份新建的包文件：{相对主目录的路径: 文件内容}。

    路径从 `packs/` 起的是读者要敲进主目录的；从仓库根起的是贴出来对照的现成文件里的片段。
    """
    return {path: text for path, text in _tutorial_blocks() if path.startswith("packs/")}


def _tutorial_excerpts():
    """教程里贴出来对照的片段：{仓库里的文件: 片段的内容}。"""
    return {
        path: json.loads(text) for path, text in _tutorial_blocks() if not path.startswith("packs/")
    }


# 造型表里的键：`body.rx`、`eyes.dy`、`ears.h` 这样的写法，对应 template.py 里的 body_rx、eye_dy、ear_h
SHAPE_KEY = re.compile(r"`(body|eyes|blush|ears|tail|snout)\.(show|[a-z]+)`")
SECTION_PREFIX = {
    "body": "body_",
    "eyes": "eye_",
    "blush": "blush_",
    "ears": "ear_",
    "tail": "tail_",
    "snout": "snout_",
}


def _tutorial_ranges():
    """教程两张造型表里每个参数写的范围和默认值：{模板参数: (范围, 默认值)}，都是原文。"""
    found = {}
    for line in TUTORIAL.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        keys = SHAPE_KEY.findall(cells[0])
        if not keys:
            continue
        spans, defaults = cells[1].split(" / "), cells[2].split(" / ")
        for (section, name), span, default in zip(keys, spans, defaults):
            if name != "show":  # 开关不是数字，另说
                found[SECTION_PREFIX[section] + name] = (span, default)
    return found


def _number(text):
    """造型表里的一个数（负号写的是「−」）。"""
    return float(text.replace("−", "-"))


# ---------------------------------------------------------------- 包装上去
def test_pack_loads_with_an_empty_issue_list(tmp_path):
    home = tmp_path / "home"
    _install(home)
    assert packs.apply(home, [PACK_ID]) == ()
    loaded = packs.loaded()
    assert [pack.id for pack in loaded] == [PACK_ID]
    assert loaded[0].display("zh") and loaded[0].display("en") == "Pebble"


def test_manifest_declares_author_and_license():
    """索引和征集页认这两栏：版权是作者的，许可写在 pack.json 里。"""
    manifest = json.loads((PACK_DIR / "pack.json").read_text(encoding="utf-8"))
    assert manifest["id"] == PACK_DIR.name == PACK_ID
    assert manifest["schema_version"] == 1
    assert manifest["author"].strip()
    assert manifest["license"].strip()


# ---------------------------------------------------------------- 角色画得出来
def test_character_is_listed_and_every_variant_draws(tmp_path, qapp):
    home = tmp_path / "home"
    _install(home)
    assert packs.apply(home, [PACK_ID]) == ()
    character = base.find(PACK_ID)
    assert character is not None and base.get(PACK_ID) is character
    assert PACK_ID in base.ids()
    assert character.check() == []
    assert packs.head_rect_for(PACK_ID) is not None  # 托盘头像的裁剪框按体型自动算
    assert len(character.variants) >= 2  # 至少两个形态
    for variant in character.variants:
        for state in DRAWN_STATES:
            frame = render_frame(character, variant.id, POSES[state][0], dpr=2)
            assert not frame.isNull()
            assert _inked_pixels(frame) > 0, f"{variant.id} 的 {state} 是一张空图"


def test_the_shape_written_in_the_file_is_the_one_drawn():
    """造型里写的身形、眼睛、腮红要真的生效：写错键名时加载器不吭声，只会悄悄用默认值。"""
    spec = json.loads((PACK_DIR / "characters" / f"{PACK_ID}.json").read_text(encoding="utf-8"))
    template, notes = render_template.normalize_template(spec["template"])
    assert not notes, notes  # 示例里不该有加载器要提醒的地方
    for name in ("rx", "ry", "cy"):
        assert template.params[f"body_{name}"] == spec["template"]["body"][name]
    for name in ("dx", "dy", "rx", "ry"):
        assert template.params[f"eye_{name}"] == spec["template"]["eyes"][name]
    for name in ("dx", "dy"):
        assert template.params[f"blush_{name}"] == spec["template"]["blush"][name]
    assert int(template.params["show_blush"]) == int(bool(spec["template"]["blush"]["show"]))
    assert int(template.params["show_belly"]) == int(bool(spec["template"]["belly"]))
    assert int(template.params["show_feet"]) == int(bool(spec["template"]["feet"]))


# ---------------------------------------------------------------- 配饰
def test_pack_accessory_enters_the_wardrobe_and_draws(tmp_path, qapp):
    home = tmp_path / "home"
    _install(home)
    assert packs.apply(home, [PACK_ID]) == ()
    item = registry.find(ACCESSORY_ID)
    assert item is not None and item in registry.wardrobe()
    assert (item.zh, item.en, item.slot) == ("一株小草", "Little sprout", "head")
    assert item.unlock.always  # 不设门槛：教程的读者一打开衣柜就看得到
    character = base.find(PACK_ID)
    bare = render_frame(character, "m", POSES["idle"][0], dpr=2)
    worn = render_frame(character, "m", POSES["idle"][0], dpr=2, accessory=ACCESSORY_ID)
    assert _inked_pixels(worn) > _inked_pixels(bare), "戴上小草以后画面没变"
    packs.restore_all()
    assert registry.find(ACCESSORY_ID) is None  # 关掉开关，衣柜里也就没有了


# ---------------------------------------------------------------- 台词
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_lines_exist_and_never_push(tmp_path, lang):
    home = tmp_path / "home"
    _install(home)
    assert packs.apply(home, [PACK_ID]) == ()
    lines = base.load_lines(PACK_ID, lang)
    assert lines.greeting
    for pool in REQUIRED_POOLS:
        assert getattr(lines, pool), f"{lang} 的 {pool} 一句都没有"

    spec = json.loads((PACK_DIR / "characters" / f"{PACK_ID}.json").read_text(encoding="utf-8"))
    said = list(_every_line(spec["lines"][lang]))
    assert len(said) >= 20
    for text in said:
        assert len(text) <= MAX_LINE_LEN, f"{lang} 这句太长（{len(text)}）: {text}"
        low = text.lower()
        for word in GUILT_WORDS:
            assert word not in low, f"{lang} 这句责怪或卖惨: {text}"
        for word in URGING[lang]:
            assert word not in low, f"{lang} 这句在催人: {text}"


# ---------------------------------------------------------------- 叫声
def test_voice_is_a_sound_not_silence(tmp_path):
    home = tmp_path / "home"
    _install(home)
    assert packs.apply(home, [PACK_ID]) == ()
    assert synth.has_recipe(PACK_ID)
    out = tmp_path / "knock.wav"
    assert synth.synth_wav(str(out), PACK_ID)
    with wave.open(str(out), "rb") as wav:
        frames = wav.readframes(wav.getnframes())
        assert wav.getnframes() > wav.getframerate() // 10  # 至少响 0.1 秒
    peak = max(
        abs(int.from_bytes(frames[i : i + 2], "little", signed=True))
        for i in range(0, len(frames), 2)
    )
    assert peak > 3000, "峰值不到满幅的一成，等于没声"


# ---------------------------------------------------------------- 文档跟着包走
def test_tutorial_carries_the_pack_files_word_for_word():
    """教程里贴的是整份文件，一份不少、一字不差。改了包，教程要一起改。"""
    files = _tutorial_files()
    packed = {
        f"packs/{PACK_ID}/{path.relative_to(PACK_DIR).as_posix()}": path.read_text(
            encoding="utf-8"
        ).rstrip("\n")
        for path in PACK_DIR.rglob("*.json")
    }
    assert files == packed


def test_following_the_tutorial_rebuilds_the_pack(tmp_path, qapp):
    """只看教程：把它贴出来的文件一份份敲进一个空的主目录，角色就在列表里、画得出来。"""
    home = tmp_path / "home"
    files = _tutorial_files()
    assert f"packs/{PACK_ID}/pack.json" in files and len(files) >= 3
    for rel, text in files.items():
        target = home / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    assert packs.apply(home, [PACK_ID]) == ()
    character = base.find(PACK_ID)
    assert character is not None and PACK_ID in base.ids()
    for variant in character.variants:
        frame = render_frame(character, variant.id, POSES["idle"][0], dpr=2)
        assert _inked_pixels(frame) > 0
    assert base.load_lines(PACK_ID, "zh").idle
    assert synth.has_recipe(PACK_ID)
    assert registry.find(ACCESSORY_ID) in registry.wardrobe()


def test_adding_the_three_parts_turns_the_tutorial_character_into_another_animal(tmp_path, qapp):
    """教程说的「做完小石头，再加上三段」：把贴出来的耳朵、尾巴、口鼻并进小石头的 template，
    关掉开关再打开，它就长出了这三样。耳窝用的是默认配色里的粉色，小石头自己没写这个颜色，
    数得出这个颜色就是长出了耳朵。"""
    home = tmp_path / "home"
    for rel, text in _tutorial_files().items():
        target = home / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    assert packs.apply(home, [PACK_ID]) == ()
    bare = render_frame(base.find(PACK_ID), "m", POSES["idle"][0], dpr=2)
    ((path, parts),) = _tutorial_excerpts().items()
    spec_path = home / "packs" / PACK_ID / "characters" / f"{PACK_ID}.json"
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    spec["template"].update(parts)
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    packs.restore_all()  # 包只在打开开关那一下读：关掉再打开
    assert packs.apply(home, [PACK_ID]) == ()
    grown = render_frame(base.find(PACK_ID), "m", POSES["idle"][0], dpr=2)
    assert _inked_pixels(grown) > _inked_pixels(bare) + 400
    pink = render_template.DEFAULT_PALETTE["ear_in"]
    assert _pixels_of_colour(grown, pink) >= 12 * 4, "没长出耳朵：一只耳窝都数不出来"
    assert _pixels_of_colour(bare, pink) == 0


def test_the_parts_shown_in_the_tutorial_are_the_shipped_fox():
    """教程里贴的耳朵、尾巴、口鼻三段，就是随程序发布的小狐狸写的那三段：照着敲，是同一副样子。"""
    ((path, parts),) = _tutorial_excerpts().items()
    shipped = json.loads((ROOT / path).read_text(encoding="utf-8"))
    assert parts == {name: shipped["template"][name] for name in ("ears", "tail", "snout")}


def test_the_shape_tables_agree_with_what_the_program_accepts():
    """造型表写的范围和默认值就是程序认的那些，参数一个不少：表和程序对不上，照着教程填的数
    会被悄悄夹走，或者长得和教程说的不一样。"""
    written = _tutorial_ranges()
    assert set(written) == set(render_template.PARAM_RANGES)
    for name, (span, default) in written.items():
        low, high = (_number(part) for part in span.split("–"))
        assert (_number(default), low, high) == render_template.PARAM_RANGES[name], name


def test_index_has_the_right_columns_and_says_how_installing_works():
    lines = INDEX.read_text(encoding="utf-8").splitlines()
    head = next(line for line in lines if line.startswith("| 名称"))
    assert [cell.strip() for cell in head.strip().strip("|").split("|")] == [
        "名称",
        "作者",
        "许可",
        "类型",
        "链接",
    ]
    text = "\n".join(lines)
    assert f"../examples/packs/{PACK_ID}" in text  # 示例包自己在表里
    assert "不提供自动安装" in text and "不会自己下载任何包" in text


@pytest.mark.parametrize("name, links", _index_rows())
def test_every_in_repo_link_in_the_index_exists(name, links):
    """索引里登记的仓库内路径都得在：点开不能是 404。"""
    assert links, f"索引里「{name}」这一行没有链接"
    for link in links:
        if "://" in link or link.startswith("#"):
            continue
        target = INDEX.parent / link.split("#", 1)[0]
        if target.exists():
            continue
        if any(f"/packs/{pack_id}" in link for pack_id in PARALLEL_PACKS):
            pytest.skip(f"官方包 {name} 还没进仓库，索引里那一行等它进来再查")
        raise AssertionError(f"索引里「{name}」指向的 {link} 不存在")
