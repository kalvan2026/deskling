"""小狐狸茸茸：第四只角色，完全是从资源包里装出来的——角色源码一行没动。

守的是「角色包真的能用」这件事：登记、每个状态都画得出来、节日帽子和红围巾不挡脸也不戴歪、
台词、叫声、托盘头像、右键菜单、给 AI 的人设，还有把包复制一份改个名字就是另一只。

像素断言和 tests/test_render_poses.py 是一个路数：不存黄金快照，只断言「在画布里」
「没被挡住」这种换台机器也不会变的事。
"""

import array
import json
import random
import shutil
import wave
from pathlib import Path

import pytest
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QMenu

from deskling import app, packs
from deskling.ai import daily_lines
from deskling.audio import synth
from deskling.behavior.mood import MOODS
from deskling.behavior.personality import TRAITS
from deskling.behavior.story import GUILT_WORDS
from deskling.characters import accessories as registry
from deskling.characters import base, find, get, registered
from deskling.characters.base import TIME_TAGS, localized_lines
from deskling.core import i18n, paths
from deskling.core.config import config_from_dict
from deskling.layout import ART_DX, ART_DY, SH, SW
from deskling.render import accessories as painting
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE, render_frame
from deskling.ui import tray
from deskling.ui.menu import PetMenuBuilder

FOX_PACK = paths.resource("packs") / "fox"
EVENTS = ("idle", "land", "sleep", "wake", "owner_back", "come", "morph", "morph_variant", "bye")
# 台词方案里的四张小表和代码里认的键
TABLES = {
    "timed": TIME_TAGS,
    "mood": MOODS,
    "personality": TRAITS,
    "feed": ("love", "ok", "no", "full", "tsundere", "direct"),  # 后两栏：「还行」的看脾气
}
# 不催人的话里不该有的词（卖惨、让人愧疚的那一份在 behavior/story.py 的 GUILT_WORDS）
NAG_WORDS = ("快点", "赶紧", "怎么还", "都快", "lazy", "hurry", "you should", "why haven't")


def rgba(rgb):
    """(r, g, b) 在位图里是一个 0xFFRRGGBB 的整数。"""
    return 0xFF000000 | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]


FOX_FILE = json.loads((FOX_PACK / "characters" / "fox.json").read_text(encoding="utf-8"))
FOX_COLORS = FOX_FILE["template"]["colors"]
EYE = rgba(FOX_COLORS["eye"])  # 眼睛（鼻头、嘴也是这个颜色画的）
TAIL_TIP = rgba(FOX_COLORS["tail_tip"])
RED = painting.HAT_RED.rgb()  # 红围巾的带子
TRIM = painting.HAT_TRIM.rgb()  # 圣诞帽的帽檐
ACCESSORIES = ("santa_hat", "red_scarf", "bow_tie")
# 正当中这么宽的一竖条里是鼻头和嘴；眼睛在它两边（两只眼睛隔 22 像素，各宽不到 10）
CENTRE_HALF = 5 * SCALE


def fox_file(*parts):
    return json.loads((FOX_PACK.joinpath(*parts)).read_text(encoding="utf-8"))


def ear_in(vid):
    """这个形态耳朵窝的颜色（妹妹换过配色）。"""
    return rgba(get("fox").variant(vid).palette["ear_in"])


def channels(value):
    return (value >> 16) & 255, (value >> 8) & 255, value & 255


@pytest.fixture(autouse=True)
def the_shipped_packs_are_loaded():
    """每条用例开始前把随程序发布的包装上（小狐狸在里面）；用例完由 conftest 卸干净。"""
    assert packs.load_builtin() == ()


def frame(variant, state, index=0, accessory=None, **extra):
    """画一帧。``extra`` 是往姿态上添或者换的键（ear 这些）。"""
    pose = dict(POSES[state][index])
    pose.update(extra)
    return render_frame(get("fox"), variant, pose, accessory=accessory)


def pixels(image):
    """位图（QPixmap 或 QImage）每个设备像素的值，按行摊平的一维列表；外加每行的像素数。"""
    image = image.toImage() if isinstance(image, QPixmap) else image
    image = image.convertToFormat(QImage.Format_ARGB32)
    return memoryview(bytes(image.constBits())).cast("I").tolist(), image.bytesPerLine() // 4


def edge_alpha(flat, width):
    """最外面两圈像素里最大的不透明度。画面没顶到画布边的话是 0。"""
    ring = flat[: 2 * width] + flat[-2 * width :]
    ring += flat[0::width] + flat[width - 1 :: width] + flat[1::width] + flat[width - 2 :: width]
    return max(v >> 24 for v in ring)


def mean(values):
    values = list(values)
    assert values
    return sum(values) / len(values)


# ---------------------------------------------------------------- 装包
def test_the_fox_is_shipped_as_a_pack_not_as_code(home):
    """角色源码里没有狐狸：不装包就没有这只角色；装上随程序发布的包就有了。
    包里只有数据（JSON），和一个用户自己做的包是同一种东西。"""
    packs.restore_all()
    assert find("fox") is None and "fox" not in base.ids()
    assert FOX_PACK.is_dir()
    assert not list(FOX_PACK.rglob("*.py")), "角色包里不该有代码"
    assert not (Path(base.__file__).parent / "fox.py").exists()
    assert sorted(p.name for p in FOX_PACK.iterdir()) == ["characters", "pack.json", "voices"]
    assert sorted(p.name for p in (FOX_PACK / "characters").iterdir()) == ["fox.json"]

    assert packs.load_builtin(home) == ()
    assert find("fox") is not None
    # 清单里一个包都没开，内置的照样在；它也不算进「用户启用的包」里
    assert packs.apply(home, []) == ()
    assert get("fox").id == "fox"
    assert packs.loaded() == ()
    # 内置包按 id 字典序：狐狸在前，儿童节的幼年版居中，共创大赛的纪念包在后
    assert [info.id for info in packs.builtin()] == ["fox", "kids", "laurel"]

    manifest = fox_file("pack.json")
    assert (manifest["id"], manifest["name"], manifest["license"]) == ("fox", "小狐狸", "MIT")
    assert manifest["names"]["en"] == "Fox" and manifest["emoji"] == "🦊"
    assert manifest["schema_version"] == packs.SUPPORTED_SCHEMA


def test_the_fox_is_registered_with_a_brother_and_a_sister():
    ch = get("fox")
    assert ch.name == "茸茸" and ch.display_name("en") == "Rongrong"
    assert ch.emoji == "🦊" and ch.catchphrase == "嗷呜"
    assert ch.variant_ids == ("m", "f")
    assert ch.variant("m").name == "狐狸弟弟" and ch.variant("f").name == "狐狸妹妹"
    assert ch.variant("m").display("en") == "Fox boy"
    assert ch.variant("f").display("en") == "Fox girl"
    # 两个形态是两套配色、两身打扮：弟弟戴项圈，妹妹头顶蝴蝶结 + 睫毛（和猫猫一家一样的排法）
    assert ch.variant("m").palette["body_top"] != ch.variant("f").palette["body_top"]
    assert ch.variant("m").palette["ear_in"] != ch.variant("f").palette["ear_in"]
    assert ch.check() == []
    assert [c.id for c in registered()] == [
        "cat",
        "duck",
        "penguin",
        "fox",
        "kid_cat",
        "kid_duck",
        "kid_fox",
        "kid_penguin",
    ]
    # 来历写在 persona 里：第二个从桌外出来见习的，要写见习手记
    assert "桌外" in ch.persona and "见习" in ch.persona and "手记" in ch.persona
    assert "第二个" in ch.persona and "冰冰" in ch.persona
    # 名字和口头禅是它自己的，不和前三只撞。幼年版不算：它们的名字、口头禅
    # 本来就该跟着原型（小茸茸还是嗷呜），另有 tests/test_kids.py 守着
    for other in registered():
        if other.id != "fox" and not other.kid_of:
            assert other.name != ch.name and other.catchphrase != ch.catchphrase
            assert ch.catchphrase not in other.lines.greeting


def test_the_head_anchor_is_between_the_ears():
    """帽子、灯笼都戴在这个点上：团子没有分开的头，有耳朵的就落在两只耳朵的正中间。"""
    ch = get("fox")
    assert ch.hat_anchor == (62.0 + 34.0 * 0.1, 71.0 - 26.0)
    assert ch.head_pivot is None


# ---------------------------------------------------------------- 画面
# ---------------------------------------------------------------- 画面
@pytest.mark.parametrize("vid", ["m", "f"])
def test_every_frame_renders_and_keeps_the_face_clear(qapp, vid):
    """每个状态的每一帧，戴不戴节日帽子、红围巾、小领结都画得出来：不空白，最外面两圈是透明的
    （耳朵尖、尾巴没被画布裁掉），配饰不挡眼睛（眼睛的像素一个不少）；脸没有往下沉的帧里
    鼻头和嘴也照旧看得见。脸沉下去的帧（看书、点头、叼东西）嘴会缩到围巾、领结的后面，
    眼睛不会——脸最多沉到围巾带子的上沿上面。"""
    for state in STATES:
        for index, pose in enumerate(POSES[state]):
            at = (vid, state, index)
            plain, width = pixels(frame(vid, state, index))
            opaque = len(plain) - plain.count(0)
            assert opaque > 3000 * SCALE * SCALE, at  # 实测最少一万五上下：不是空图
            assert plain.count(EYE) > 0, at  # 眼睛总在（闭眼也是这个颜色画的）
            assert plain.count(ear_in(vid)) >= 20 * SCALE, at  # 耳朵在，露着耳窝
            assert plain.count(TAIL_TIP) >= 60 * SCALE, at  # 尾巴在，露着浅色的尾巴尖
            assert edge_alpha(plain, width) < 8, at
            if pose["lying"]:
                continue  # 趴着不戴配饰
            eyes = eye_pixels(plain, width)
            assert len(eyes) >= 60, at  # 量到的是眼睛（闭眼时两条弧也有八十来个像素）
            for accessory in ACCESSORIES:
                worn_at = at + (accessory,)
                worn = pixels(frame(vid, state, index, accessory))[0]
                assert worn != plain, worn_at  # 确实戴上了
                for i in eyes:
                    assert worn[i] == EYE, worn_at  # 眼睛一个像素不少
                assert edge_alpha(worn, width) < 8, worn_at  # 帽子没被画布裁掉
                if not pose.get("head_dy"):
                    assert worn.count(EYE) == plain.count(EYE), worn_at  # 鼻头、嘴也露着


def eye_pixels(flat, width):
    """眼睛的像素（连睫毛）：眼睛颜色的像素里，正当中那一竖条（``CENTRE_HALF``）以外的、
    从上往下第一簇。鼻头和嘴是同一种颜色画的：鼻头在正当中，嘴的两脚伸得靠外一点，
    但离眼睛底下还隔着七八个像素。"""
    marked = [i for i, v in enumerate(flat) if v == EYE]
    columns = [i % width for i in marked]
    middle = (min(columns) + max(columns)) / 2.0
    outer = [i for i in marked if abs(i % width - middle) >= CENTRE_HALF]
    rows = {i // width for i in outer}
    bottom = min(rows)
    while bottom + 1 in rows:
        bottom += 1
    return [i for i in outer if i // width <= bottom]


def ear_tip(flat, width, side):
    """一只耳朵尖：耳朵中线外侧那一半（离脸的中心至少 12 像素，头顶的蝴蝶结够不着）最上面
    有笔迹的那三个像素高的一带，返回那一带里笔迹像素重心的列（设备像素）和那些像素的下标。
    ``side`` 是 -1（左耳）或 1（右耳）。"""
    rows = len(flat) // width
    anchor = int((get("fox").hat_anchor[0] + ART_DX) * SCALE)
    columns = range(anchor - 12 * SCALE) if side < 0 else range(anchor + 12 * SCALE, width)

    def inked(row):
        return [row * width + c for c in columns if (flat[row * width + c] >> 24) >= 8]

    first = next(row for row in range(rows) if inked(row))
    band = [i for row in range(first, first + 3 * SCALE) for i in inked(row)]
    assert len(band) >= 2 * SCALE, "耳朵尖那一带该有笔迹"
    return mean(i % width for i in band), band


def test_hat_and_straw_hat_sit_between_the_ears_and_leave_the_tips_showing(qapp):
    """帽子戴在两只耳朵的正中间：帽檐的中心对准两只耳朵尖的中点，不偏左也不偏右；
    耳朵尖在帽子外面照旧露着（帽子不盖耳朵）。"""
    ax, ay = get("fox").hat_anchor
    plain, width = pixels(frame("m", "idle", 0))
    left, _ = ear_tip(plain, width, -1)
    right, _ = ear_tip(plain, width, 1)
    assert abs((left + right) / 2.0 - (ax + ART_DX) * SCALE) <= 1.5 * SCALE  # 耳朵自己是对称的

    hatted = pixels(frame("m", "idle", 0, "santa_hat"))[0]
    # 帽檐从落点往左 17、往右 16；绒球（也是这个颜色）挂在更右边的帽尖上，不算帽檐
    brim = [
        i % width
        for i, v in enumerate(hatted)
        if v == TRIM and i % width < (ax + 17.0 + ART_DX) * SCALE
    ]
    assert len(brim) > 100 * SCALE
    assert abs(mean(brim) - (left + right) / 2.0) <= 2.0 * SCALE
    # 帽檐横在耳朵根那一带（帽檐的上沿在落点上面 2 像素），正对着脸
    middle = int((ay + 2.0 + ART_DY) * SCALE) * width + int((ax + ART_DX) * SCALE)
    assert hatted[middle] == TRIM

    for vid in ("m", "f"):
        bare, width = pixels(frame(vid, "idle", 0))
        tips = ear_tip(bare, width, -1)[1] + ear_tip(bare, width, 1)[1]
        tips = [i for i in tips if (bare[i] >> 24) >= 200]  # 耳朵尖实心的那几个像素
        assert len(tips) >= 60
        for hat in ("santa_hat", "straw_hat"):
            worn = pixels(frame(vid, "idle", 0, hat))[0]
            assert worn != bare
            for i in tips:
                # 圣诞帽往右后方垂下来的那一截，描边的抗锯齿边擦过右耳尖的侧面，颜色差在 16 以内
                assert worn[i] >> 24 >= 200, (vid, hat, i)
                diffs = [abs(a - b) for a, b in zip(channels(bare[i]), channels(worn[i]))]
                assert max(diffs) <= 16, (vid, hat, i)


def test_scarf_and_bow_tie_sit_under_the_mouth_and_do_not_cover_the_face(qapp):
    """红围巾的带子围着身子的下半截、整条都在眼睛底下，中心对着身子中线；小领结的结落在
    脸的正中下方、眼睛底下。都是按这一身形算出来、装包的时候登记的，不是渲染时按轮廓估的——
    估的那一套碰到有耳朵尾巴的轮廓，带子会横到脸上去。"""
    ax, _ = get("fox").hat_anchor
    for vid in ("m", "f"):
        plain, width = pixels(frame(vid, "idle", 0))
        eyes = eye_pixels(plain, width)
        eye_mid, eye_bottom = mean(i % width for i in eyes), max(i // width for i in eyes)
        assert abs(eye_mid - (ax + ART_DX) * SCALE) <= 1.5 * SCALE, vid  # 脸在两只耳朵的正中间

        red = [i for i, v in enumerate(pixels(frame(vid, "idle", 0, "red_scarf"))[0]) if v == RED]
        assert len(red) > 200 * SCALE * SCALE
        assert min(i // width for i in red) > eye_bottom + 2 * SCALE, vid  # 整条都在眼睛底下
        band = [
            i for i in red if i // width < mean(i // width for i in red)
        ]  # 带子那一圈（不带垂下来的那截）
        centre = (min(i % width for i in band) + max(i % width for i in band)) / 2.0
        assert abs(centre - (62.0 + ART_DX) * SCALE) <= 2.0 * SCALE, vid  # 围着身子中线

        tied = pixels(frame(vid, "idle", 0, "bow_tie"))[0]
        moved = [i for i, (a, b) in enumerate(zip(plain, tied)) if a != b]
        assert len(moved) > 60 * SCALE * SCALE, vid
        assert min(i // width for i in moved) > eye_bottom, vid  # 结在眼睛底下，不挡脸
        assert abs(mean(i % width for i in moved) - eye_mid) <= 3.0 * SCALE, vid  # 对着脸的正中


def tail_tip(state, index):
    """尾巴尖的重心 (x, y)（设备像素）：尾巴尖颜色的像素里，身子左边缘以外的那些——
    肚子也是这个颜色，得排掉。"""
    flat, width = pixels(frame("m", state, index))
    left_of_body = int((62.0 - 34.0 + ART_DX) * SCALE)
    pts = [
        (i % width, i // width)
        for i, v in enumerate(flat)
        if v == TAIL_TIP and i % width < left_of_body
    ]
    assert len(pts) >= 200 * SCALE, "尾巴尖该有一大块露在身子外面"
    return mean(p[0] for p in pts), mean(p[1] for p in pts)


def test_ears_and_tail_really_move_in_their_own_states(qapp):
    """抖耳朵、摇尾巴不是摆设：ear 键让两只耳朵尖各自往外（或往里）倒、脸不动；
    dance 的帧里尾巴尖在摇。"""
    plain, width = pixels(frame("f", "idle", 0))
    for ear in (-1.0, 1.0):
        wiggled = pixels(frame("f", "idle", 0, ear=ear))[0]
        assert wiggled != plain
        assert wiggled.count(EYE) == plain.count(EYE)
    left, _ = ear_tip(plain, width, -1)
    right, _ = ear_tip(plain, width, 1)
    out = pixels(frame("f", "idle", 0, ear=1.0))[0]
    # 往外倒：左耳尖往左、右耳尖往右（实测各挪三四个设备像素）
    assert ear_tip(out, width, -1)[0] <= left - 1.5 * SCALE
    assert ear_tip(out, width, 1)[0] >= right + 1.5 * SCALE
    inn = pixels(frame("f", "idle", 0, ear=-1.0))[0]
    assert ear_tip(inn, width, -1)[0] >= left + 1.5 * SCALE
    assert ear_tip(inn, width, 1)[0] <= right - 1.5 * SCALE

    assert POSES["dance"][0]["tail"] * POSES["dance"][4]["tail"] < 0
    waggle = abs(tail_tip("dance", 0)[0] - tail_tip("dance", 4)[0]) + abs(
        tail_tip("dance", 0)[1] - tail_tip("dance", 4)[1]
    )
    assert waggle >= 6 * SCALE  # 实测三十来个设备像素：尾巴尖真的甩开了


# ---------------------------------------------------------------- 装包时顺手量的
def test_the_loader_measured_the_neck_and_the_tray_crop_for_the_fox(home):
    """红围巾的带子、小领结的结落在哪儿是按小狐狸的身形算的，装包的时候登记到那两件配饰上；
    托盘头像裁哪一块也是。卸了包这些登记一并撤掉。"""
    fox = get("fox")
    assert registry.find("red_scarf").fits["fox"].params[0] == 62.0
    assert registry.find("bow_tie").fits["fox"].anchor[0] == fox.hat_anchor[0]
    x, y, w, h = packs.head_rect_for("fox")
    assert x >= 0 and y >= 0 and x + w <= SW and y + h <= SH and w == h  # 方的，在画布里
    assert (x, y, w, h) == (51, 41, 65, 65)

    packs.restore_all()
    assert find("fox") is None
    assert "fox" not in registry.find("red_scarf").fits
    assert "fox" not in registry.find("bow_tie").fits
    assert packs.head_rect_for("fox") is None
    assert packs.builtin() == ()
    assert packs.load_builtin(home) == () and find("fox") is not None  # 再装回来还是它


# ---------------------------------------------------------------- 台词
def every_line(pools):
    yield pools["greeting"]
    for event in EVENTS:
        yield from pools[event]
    for table in TABLES:
        for lines in pools[table].values():
            yield from lines


def test_lines_match_the_built_in_scheme_in_both_languages():
    """台词方案和内置角色（企鹅）的结构一样：每一栏都有、中英文都配了，分时段 / 心情 / 性格 /
    投喂的键和代码里认的对得上，每一栏至少两句且不重复。"""
    penguin = json.loads((paths.resource("lines") / "penguin.json").read_text(encoding="utf-8"))
    data = FOX_FILE["lines"]
    assert set(data) >= {"zh", "en"}
    for lang in ("zh", "en"):
        pools = data[lang]
        assert set(pools) == set(penguin[lang]), lang
        assert isinstance(pools["greeting"], str) and pools["greeting"].strip(), lang
        for event in EVENTS:
            assert pools[event], (lang, event)
            assert all(isinstance(line, str) and line.strip() for line in pools[event]), (
                lang,
                event,
            )
        for table, keys in TABLES.items():
            assert set(pools[table]) == set(keys), (lang, table)
            for key, lines in pools[table].items():
                assert len(lines) >= 2 and len(set(lines)) == len(lines), (lang, table, key)
        assert len(pools["idle"]) >= 20, lang


def test_chinese_lines_are_short_and_trimmed():
    for line in every_line(FOX_FILE["lines"]["zh"]):
        assert line == line.strip(), line
        assert 0 < len(line) <= 14, line


def test_english_lines_are_short_and_trimmed():
    for line in every_line(FOX_FILE["lines"]["en"]):
        assert line == line.strip(), line
        assert 0 < len(line) <= 40, line


def test_no_line_nags_blames_or_whines():
    """不催、不责怪、不卖惨：中英文每一句都不许带这些词（剧情那份禁词表也管着台词）。"""
    checked = 0
    for lang in ("zh", "en"):
        for line in every_line(FOX_FILE["lines"][lang]):
            for word in GUILT_WORDS + NAG_WORDS:
                assert word not in line.lower(), f"「{line}」里有「{word}」"
            checked += 1
    assert checked >= 150


def test_the_registered_lines_come_from_the_pack_in_both_languages():
    ch = get("fox")
    zh, en = FOX_FILE["lines"]["zh"], FOX_FILE["lines"]["en"]
    assert ch.lines.idle == tuple(zh["idle"])
    assert ch.lines.timed["monday"] == tuple(zh["timed"]["monday"])
    assert localized_lines(ch, "en").greeting == en["greeting"]
    assert localized_lines(ch, "fr") == ch.lines  # 没配的语言回退中文
    assert base.load_lines("fox", "en").idle == tuple(en["idle"])
    assert ch.catchphrase in ch.lines.greeting
    # 见习生的口吻：念叨手记、学长，还有它的大尾巴
    assert any("手记" in line for line in zh["idle"])
    assert any("学长" in line for line in zh["idle"])
    assert sum("尾巴" in line for line in every_line(zh)) >= 10


# ---------------------------------------------------------------- 叫声
def test_the_awoo_is_synthesized_not_recorded(tmp_path):
    """叫声是合成的，不带录音：一声短促的「嗷」接一串低低的「呜」，顶到头但不削顶。"""
    assert synth.has_recipe("fox")
    assert not (FOX_PACK / "sounds").exists()
    assert not (paths.resource("sounds") / "fox.wav").exists()
    path = tmp_path / "fox.wav"
    assert synth.synth_wav(path, "fox", random.Random(7))
    with wave.open(str(path), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (synth.SR, 1, 2)
        samples = array.array("h", wav.readframes(wav.getnframes()))
    seconds = len(samples) / synth.SR
    assert 0.5 < seconds < 0.9  # 实测 0.72 上下
    peak = max(abs(v) for v in samples)
    assert synth.PEAK * 32767 * 0.99 <= peak <= synth.PEAK * 32767 + 1  # 归一化到 PEAK，没削顶
    recipe = json.loads((FOX_PACK / "voices" / "fox.json").read_text(encoding="utf-8"))
    keys = recipe["keys"]
    assert keys[-1][0] <= 0.35  # 关键帧半秒都不到
    assert keys[2][1] >= 1.8 * keys[-2][1]  # 「嗷」高、「呜」低
    assert [s[0] for s in recipe["syllables"]] == [0.0, 0.36]  # 两声
    first = max(abs(v) for v in samples[: int(0.33 * synth.SR)])
    second = max(abs(v) for v in samples[int(0.36 * synth.SR) :])
    assert first == peak and 0.8 <= second / peak <= 0.9  # 第二声轻一些（实测 0.85）


# ---------------------------------------------------------------- 托盘和菜单
def test_tray_icon_is_the_foxs_face_with_both_ears(qapp):
    """托盘头像裁的是脸那一块，连两只耳朵一起：眼睛在框里，耳朵尖也在框里。"""
    x, y, w, h = packs.head_rect_for("fox")
    flat, width = pixels(frame("m", "idle", 0))
    left = ear_tip(flat, width, -1)[0]
    right = ear_tip(flat, width, 1)[0]
    assert x * SCALE <= left and right < (x + w) * SCALE
    box = [
        v
        for row in range(y * SCALE, (y + h) * SCALE)
        for v in flat[row * width + x * SCALE : row * width + (x + w) * SCALE]
    ]
    assert box.count(EYE) >= 50 and box.count(ear_in("m")) >= 30
    # 框的最上面留了一点点空，往下几行就是耳朵尖：耳朵整个在框里
    first = next(
        row
        for row in range(h * SCALE)
        if any((v >> 24) >= 8 for v in box[row * w * SCALE : (row + 1) * w * SCALE])
    )
    assert first <= 6 * SCALE


def test_tray_icon_changes_with_variant_and_sleep(qapp):
    def icon(awake=True, vid="m"):
        return tray.make_icon(awake, "fox", vid).pixmap(44).toImage()

    for vid in ("m", "f"):
        opaque = sum(1 for v in pixels(icon(vid=vid))[0] if v >> 24)
        total = icon().width() * icon().height()
        assert 0.25 * total < opaque < 0.95 * total, vid  # 不是空图，四周也留着透明
    assert icon(vid="m") != icon(vid="f")
    assert icon() != icon(awake=False)  # 睡着了闭眼
    assert icon() != tray.make_icon(True, "penguin", "m").pixmap(44).toImage()


def noop(*args, **kwargs):
    return None


def menu_builder(**extra):
    callbacks = dict(
        set_character=noop,
        set_variant=noop,
        toggle_chat=noop,
        chat_enabled=False,
        set_muted=noop,
        speak_random=noop,
        sleep=noop,
        walk=noop,
        dance=noop,
        quit_app=noop,
    )
    callbacks.update(extra)
    return PetMenuBuilder(**callbacks)


def submenus(menu):
    # 不用 menu.actions()[0].menu()：那个临时的包装对象被回收后，子菜单的包装也会跟着作废
    return menu.findChildren(QMenu)


def test_context_menu_offers_the_fox_and_both_variants(qapp):
    """右键菜单的「角色」里第四项是「茸茸」，点了就把角色换成小狐狸；换上以后「形态」里是
    弟弟、妹妹，勾着当前的那个。"""
    cat = get("cat")
    picked = []
    menu = menu_builder(set_character=picked.append).build(None, cat, "m", False)
    role_menu, variant_menu = submenus(menu)
    actions = {action.text(): action for action in role_menu.actions()}
    assert list(actions) == ["猫猫", "鸭鸭", "冰冰", "茸茸"]
    rongrong = actions["茸茸"]
    assert not rongrong.isChecked() and not rongrong.icon().isNull()
    rongrong.trigger()
    assert picked == ["fox"]

    menu = menu_builder().build(None, get("fox"), "f", False)
    _, variant_menu = submenus(menu)
    names = [action.text() for action in variant_menu.actions()]
    assert names == ["狐狸弟弟", "狐狸妹妹"]
    checked = [action.text() for action in variant_menu.actions() if action.isChecked()]
    assert checked == ["狐狸妹妹"]


def test_menu_names_the_fox_in_english_too(qapp):
    i18n.set_language("en")
    try:
        menu = menu_builder().build(None, get("fox"), "m", False)
        role_menu, variant_menu = submenus(menu)
        assert "Rongrong" in [action.text() for action in role_menu.actions()]
        names = [action.text() for action in variant_menu.actions()]
        assert names == ["Fox boy", "Fox girl"]
    finally:
        i18n.set_language("zh")


# ---------------------------------------------------------------- 入口
def test_check_report_names_the_fox(home):
    text = app.describe(home, config_from_dict({}, env={}))
    line = next(row for row in text.splitlines() if row.startswith("角色:"))
    assert line == (
        "角色: cat(m/f)，duck(m/f)，penguin(m/f)，fox(m/f)，"
        "kid_cat(m/f)，kid_duck(m/f)，kid_fox(m/f)，kid_penguin(m/f)"
    )
    assert (
        "资源包: 没有（有的话放进主目录的 packs 文件夹，再到设置里启用）" in text
    )  # 内置的不算用户启用的包


def test_the_pet_starts_as_the_fox_and_the_tray_follows(silent_app, monkeypatch):
    """整个桌宠以小狐狸的身份搭起来：行为、窗口、托盘都认这只角色。"""
    from PySide6.QtWidgets import QSystemTrayIcon

    monkeypatch.setattr(QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    pet = silent_app(character="fox")
    pet.window.stop()
    assert (pet.sim.character_id, pet.sim.variant) == ("fox", "f")  # 新角色默认是妹妹
    assert pet.tray is not None and pet.tray._character == "fox"
    pet.sim.set_variant("m", now=1.0)
    assert pet.tray._variant == "m"
    pet.sim.set_character("cat", now=1.0)
    assert pet.tray._character == "cat"


def test_the_ai_prompt_carries_the_foxs_own_persona():
    ch = get("fox")
    prompt = daily_lines.build_prompt(ch, 10)
    for fragment in (ch.name, ch.persona, ch.catchphrase, "见习"):
        assert fragment in prompt
    assert "嗷呜" in prompt and "嘎唧" not in prompt  # 不是企鹅的那一份


def test_the_daily_lines_tool_can_generate_for_the_fox(home, capsys):
    assert daily_lines.main(["--demo", "--character", "fox"]) == 0
    assert daily_lines.lines_path(home, "fox").read_text(encoding="utf-8") == "\n".join(
        daily_lines.DEMO_LINES
    )
    # 没有这个角色就说清楚，不悄悄换成别的角色
    assert daily_lines.main(["--demo", "--character", "no-such-pet"]) == 1
    assert "no-such-pet" in capsys.readouterr().out


# ---------------------------------------------------------------- 撞车
def test_a_user_pack_cannot_take_the_shipped_pack_id(home):
    """用户包和内置包一个 id：装了也只会撞车，跳过并说清楚往哪儿改；小狐狸照旧在。"""
    root = home / "packs" / "fox"
    shutil.copytree(FOX_PACK, root)
    issues = packs.apply(home, ["fox"])
    assert issues == (
        "资源包 fox 和随程序发布的内置包撞了 id，已跳过（改一下 pack.json 里的 id 和文件夹名）",
    )
    assert packs.last_issues() == {"fox": issues}
    assert get("fox").name == "茸茸" and packs.loaded() == ()


def test_a_user_pack_cannot_take_the_fox_character_id(home):
    """角色 id 就是角色文件名：用户包里再来一只叫 fox 的，装不上，红字里说换一个文件名。"""
    root = home / "packs" / "zoo"
    (root / "characters").mkdir(parents=True)
    (root / "pack.json").write_text(
        json.dumps({"schema_version": 1, "id": "zoo", "name": "动物园"}), encoding="utf-8"
    )
    other = dict(FOX_FILE, name="another fox")
    (root / "characters" / "fox.json").write_text(json.dumps(other, ensure_ascii=False), "utf-8")
    issues = packs.apply(home, ["zoo"])
    assert len(issues) == 1
    assert "zoo: fox.json 的角色没装上: 角色 id 'fox' 已经有了，换一个文件名" in issues[0]
    assert get("fox").name == "茸茸"


def test_copying_the_pack_under_a_new_id_makes_another_character(home, qapp):
    """教程的最后一步：把小狐狸的包复制一份、改个 id 和名字、文件名也改掉，放进主目录的
    packs/ 再启用——就是另一只有耳朵尾巴的角色，和小狐狸互不相干。"""
    root = home / "packs" / "kit"
    shutil.copytree(FOX_PACK, root)
    manifest = dict(fox_file("pack.json"), id="kit", name="小狐狸二号")
    (root / "pack.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    data = dict(FOX_FILE, name="小十一")
    (root / "characters" / "kit.json").write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    (root / "characters" / "fox.json").unlink()
    voice = json.loads((FOX_PACK / "voices" / "fox.json").read_text(encoding="utf-8"))
    (root / "voices" / "kit.json").write_text(json.dumps(voice), encoding="utf-8")
    (root / "voices" / "fox.json").unlink()

    assert packs.apply(home, ["kit"]) == ()
    kit = get("kit")
    assert (kit.name, kit.variant_ids) == ("小十一", ("m", "f"))
    assert [info.id for info in packs.loaded()] == ["kit"]
    assert get("fox").name == "茸茸"
    flat, width = pixels(render_frame(kit, "m", dict(POSES["idle"][0])))
    assert flat.count(ear_in("m")) >= 20 * SCALE and flat.count(TAIL_TIP) >= 60 * SCALE
    assert synth.has_recipe("kit")


def test_a_user_pack_can_reword_the_fox_and_change_its_voice(home):
    """内置的角色和别的角色一样能被用户自己的包改：台词包只换写了的那一栏，别的栏照旧；
    voices/<角色id>.json 换掉叫声配方（缓存的文件名跟着配方变，不会放旧的那一段）。
    用户包关掉，两样都换回来。"""
    root = home / "packs" / "tweak"
    (root / "lines").mkdir(parents=True)
    (root / "voices").mkdir()
    (root / "pack.json").write_text(
        json.dumps({"schema_version": 1, "id": "tweak", "name": "改台词", "lines_overlay": True}),
        encoding="utf-8",
    )
    (root / "lines" / "fox.json").write_text(
        json.dumps({"zh": {"idle": ["嗷呜，这句是换过的"]}}, ensure_ascii=False), encoding="utf-8"
    )
    assert packs.apply(home, ["tweak"]) == ()
    said = base.load_lines("fox", "zh")
    assert said.idle == ("嗷呜，这句是换过的",)
    assert said.land == tuple(FOX_FILE["lines"]["zh"]["land"])  # 没写的栏照旧
    assert base.load_lines("fox", "en").idle == tuple(FOX_FILE["lines"]["en"]["idle"])

    shipped = synth.cache_name("fox")
    recipe = fox_file("voices", "fox.json")
    recipe["keys"] = [[0.0, 333, 1.0, 1200, 2400, 3400]]
    (root / "voices" / "fox.json").write_text(json.dumps(recipe), encoding="utf-8")
    assert packs.apply(home, ["tweak"]) == ()
    assert synth.cache_name("fox") != shipped

    packs.restore_all()
    assert packs.load_builtin() == ()
    assert synth.cache_name("fox") == shipped
    assert base.load_lines("fox", "zh").idle == tuple(FOX_FILE["lines"]["zh"]["idle"])
