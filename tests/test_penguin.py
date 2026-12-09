"""企鹅冰冰：登记、每个状态都画得出来、配饰不挡脸、两条围巾叠得齐、走路不滑步，
还有台词、叫声、托盘头像和右键菜单。

像素断言和 tests/test_render_poses.py 是一个路数：不存黄金快照，只在同一个进程里
渲染几遍互相比（戴配饰前后、加键和不加键、朝左和朝右），绝对阈值都留了余量。
"""

import array
import json
import random
import wave

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPixmap, QTransform
from PySide6.QtWidgets import QMenu

from deskling.audio import synth
from deskling.behavior.mood import MOODS
from deskling.behavior.personality import TRAITS
from deskling.behavior.story import GUILT_WORDS
from deskling.characters import get, penguin, registered
from deskling.characters.base import TIME_TAGS, load_lines, localized_lines
from deskling.core import i18n, paths
from deskling.layout import ANIM_MS, ART_DY, GROUND, WALK_AMP, WALK_FRAMES, walk_speed_for
from deskling.render import accessories as painting
from deskling.render import compose
from deskling.render.accessories import scarf_neck
from deskling.render.parts import BOW_BLUE, BOW_PINK
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE, render_frame
from deskling.ui import tray
from deskling.ui.menu import PetMenuBuilder

ACCESSORIES = ("santa_hat", "red_scarf")
MIRROR = QTransform().scale(-1, 1)
# 喙只可能出现在脚上面这一段（脚和喙是一个色系的，按颜色数的时候要分开）
BEAK_ROWS = int((80 + ART_DY) * SCALE)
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


EYE = rgba(penguin.PENGUIN_PAL_M["eye"])
BLUE = rgba(BOW_BLUE)  # 弟弟的小围巾
PINK = rgba(BOW_PINK)  # 妹妹的蝴蝶结
INSIDE = rgba(penguin.BEAK_INSIDE)  # 张嘴时露出的口腔
TONGUE = rgba(penguin.BEAK_TONGUE)
FOOT = rgba(penguin.PENGUIN_PAL_M["foot"])
FOOT_FAR = rgba(penguin.PENGUIN_PAL_M["foot_far"])


def frame(variant, state, index=0, accessory=None, **extra):
    """画一帧。``extra`` 是往姿态上添或者换的键（ear、munch 这些）。"""
    pose = dict(POSES[state][index])
    pose.update(extra)
    return render_frame(get("penguin"), variant, pose, accessory=accessory)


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


def beakish(value):
    """像喙的像素：喙是竖直渐变，按颜色范围认（橙到深橙，完全不透明）。"""
    return (
        (value >> 24) == 255
        and (value >> 16) >= 240
        and 125 <= ((value >> 8) & 255) <= 185
        and 55 <= (value & 255) <= 95
    )


def count_beak(flat, width):
    """喙的像素数：只数脚上面那一段。"""
    return sum(1 for v in flat[: BEAK_ROWS * width] if beakish(v))


def beak_pixels(image):
    flat, width = pixels(image)
    return count_beak(flat, width)


def rightmost(image, y0, y1):
    """第 y0 到 y1 行（不含 y1）里最靠右的不透明像素的 x；都透明就返回 -1。"""
    flat, width = pixels(image)
    for x in range(width - 1, -1, -1):
        if any((flat[y * width + x] >> 24) >= 8 for y in range(y0, y1)):
            return x
    return -1


def centroid(image, color):
    """某种颜色的像素重心的 (x, y)。"""
    flat, width = pixels(image)
    found = [i for i, value in enumerate(flat) if value == color]
    assert found, "这个颜色一个像素都没有"
    return sum(i % width for i in found) / len(found), sum(i // width for i in found) / len(found)


def sampled(state):
    """一个状态里值得细看的几帧：第一帧、最后一帧，加上头低得最深、前倾得最厉害的。"""
    frames = list(range(len(POSES[state])))
    picks = {frames[0], frames[-1]}
    for key in ("head_dy", "head_rot"):
        picks.add(max(frames, key=lambda i: abs(POSES[state][i].get(key, 0.0))))
    return sorted(picks)


class Recorder:
    """把画笔包一层：别的调用原样转给真画笔，只在调到某个方法时记下画笔当时的变换。"""

    def __init__(self, painter, method):
        self._painter, self._method, self.seen = painter, method, []

    def __getattr__(self, name):
        if name == self._method:

            def record(*args):
                self.seen.append(self._painter.transform())
                return getattr(self._painter, name)(*args)

            return record
        return getattr(self._painter, name)


def gap(a, b):
    return max(abs(a.x() - b.x()), abs(a.y() - b.y()))


# ---------------------------------------------------------------- 登记
def test_penguin_is_registered_with_a_brother_and_a_sister():
    ch = get("penguin")
    assert ch.name == "冰冰" and ch.display_name("en") == "Bingbing"
    assert ch.emoji == "🐧" and ch.catchphrase == "嘎唧"
    assert ch.variant_ids == ("m", "f")
    assert ch.variant("m").name == "企鹅弟弟" and ch.variant("f").name == "企鹅妹妹"
    assert ch.variant("m").display("en") == "Penguin boy"
    assert ch.variant("f").display("en") == "Penguin girl"
    # 两个形态是两套配色、两身打扮：弟弟戴小围巾，妹妹头上蝴蝶结 + 睫毛
    assert ch.variant("m").palette["body_top"] != ch.variant("f").palette["body_top"]
    assert penguin._DECOR == {"m": ("scarf",), "f": ("head_bow", "lashes")}
    assert ch.check() == []
    # 来历写在 persona 里：第一个从桌外出来见习的，要写见习手记
    assert "桌外" in ch.persona and "见习" in ch.persona and "手记" in ch.persona


def test_head_anchor_and_pivot_are_registered_and_line_up_with_the_tables():
    ch = get("penguin")
    assert ch.hat_anchor == (89.0, 14.0)
    assert ch.head_pivot == penguin.HEAD
    assert scarf_neck(*ch.hat_anchor) is not None  # 节日红围巾有它的配方
    assert ch.id in tray._HEAD_RECTS  # 托盘头像裁哪一块
    # 弟弟的小围巾跟头的公式和 compose 里红围巾的是同一个，常数也得是同一个
    assert penguin.SCARF_FOLLOW_FROM == compose.SCARF_FOLLOW_FROM
    assert penguin.SCARF_FOLLOW_FULL == compose.SCARF_FOLLOW_FULL
    assert penguin.SCARF_DROP_MAX == compose.SCARF_DROP_MAX


# ---------------------------------------------------------------- 画面
@pytest.mark.parametrize("vid", ["m", "f"])
def test_every_frame_renders_and_keeps_the_face_clear(qapp, vid):
    """每个状态的每一帧，戴不戴节日配饰、朝左朝右都画得出来：不空白、最外面两圈是透明的
    （没被画布裁掉），帽子、红围巾都不挡脸（眼睛、喙的像素一个不少）；弟弟的蓝围巾
    在红围巾底下一个像素都不露，妹妹本来就没有围巾。"""
    for state in STATES:
        picks = sampled(state)
        for index, pose in enumerate(POSES[state]):
            at = (vid, state, index)
            plain_image = frame(vid, state, index)
            plain, width = pixels(plain_image)
            opaque = len(plain) - plain.count(0)
            assert opaque > 3000 * SCALE * SCALE, at  # 实测最少 15696：不是空图
            assert plain.count(EYE) > 0, at  # 眼睛总在（闭眼也是这个颜色画的）
            if vid == "m" and not pose["lying"]:
                assert plain.count(BLUE) >= 100, at  # 小围巾在，实测最少 539
            close_up = not pose["lying"] and index in picks  # 抽这几帧连喙一起数
            if close_up:
                beak = count_beak(plain, width)
            worn = {}
            for accessory in ACCESSORIES:
                image = frame(vid, state, index, accessory)
                if pose["lying"]:
                    # 趴着睡觉不戴配饰：传了也和没传一样
                    assert pixels(image)[0] == plain, at
                    continue
                worn[accessory] = pixels(image)[0]
                assert worn[accessory] != plain, at + (accessory,)  # 确实戴上了
                assert worn[accessory].count(EYE) == plain.count(EYE), at + (accessory,)
                assert edge_alpha(worn[accessory], width) < 8, at + (accessory,)  # 帽子没被画布裁掉
                if close_up:
                    assert count_beak(worn[accessory], width) == beak, at + (accessory,)
            if vid == "m" and "red_scarf" in worn:
                blue = plain.count(BLUE)
                assert worn["santa_hat"].count(BLUE) == blue, at  # 帽子不碰围巾
                assert worn["red_scarf"].count(BLUE) == 0, at  # 红的盖住了蓝的
            elif "red_scarf" in worn:
                assert plain.count(BLUE) == 0 and plain.count(PINK) > 0, at  # 妹妹：蝴蝶结，没围巾
            mirrored, mwidth = pixels(plain_image.transformed(MIRROR, Qt.SmoothTransformation))
            assert edge_alpha(plain, width) < 8, at
            assert edge_alpha(mirrored, mwidth) < 8, at
    # 上面按颜色数的真是喙，不是别的（叼着东西、嚼着东西的帧喙被挡住，所以只拿站着发呆这帧看）
    assert beak_pixels(frame(vid, "idle", 0)) >= 15, vid  # 实测 36


def test_hat_and_festival_scarf_move_exactly_with_the_head(qapp, monkeypatch):
    """帽子是 render/compose.py 画的，头是角色自己画的，两边各算各的——所以每一帧都要对得上：
    把头顶那个点分别按「头」和「帽子」的变换走一遍，落在同一个地方。节日红围巾和弟弟的
    蓝围巾同理，两条才叠得齐（上一条管叠没叠住，这里管为什么叠得住）。"""
    anchor = QPointF(*get("penguin").hat_anchor)
    pivot = get("penguin").head_pivot
    on_head = QPointF(anchor.x() - pivot[0], anchor.y() - pivot[1])  # 头的坐标以头心为原点
    seen = {}
    real_eye, real_scarf, real_painter_of = penguin.eye, penguin._scarf, painting.painter_of

    def spy_eye(painter, *args, **kwargs):
        seen["head"] = painter.transform()
        return real_eye(painter, *args, **kwargs)

    def spy_scarf(painter, pal, o):
        recorder = Recorder(painter, "drawArc")  # 带子是用 drawArc 画的
        real_scarf(recorder, pal, o)
        seen["blue"] = recorder.seen[0]

    def spy_painter_of(item):
        """compose 向画法登记处要这件配饰的画法：包一层，记下它动笔那一刻画笔的变换。"""
        painter = real_painter_of(item)
        if painter is None:
            return painter
        name = item.id

        def draw(painter_held, ax, ay, params=None, _draw=painter.draw):
            seen[name] = painter_held.transform()
            return _draw(painter_held, ax, ay, params)

        return painter._replace(draw=draw)

    monkeypatch.setattr(penguin, "eye", spy_eye)
    monkeypatch.setattr(penguin, "_scarf", spy_scarf)
    monkeypatch.setattr(painting, "painter_of", spy_painter_of)
    for state in STATES:
        for index, pose in enumerate(POSES[state]):
            if pose["lying"]:
                continue  # 趴着不戴
            seen.clear()
            frame("f", state, index, "santa_hat")
            hat_gap = gap(seen["head"].map(on_head), seen["santa_hat"].map(anchor))
            assert hat_gap < 0.01, (state, index, hat_gap)  # 实测 0.0000
            seen.clear()
            frame("m", state, index, "red_scarf")
            scarf_gap = gap(seen["blue"].map(anchor), seen["red_scarf"].map(anchor))
            assert scarf_gap < 0.01, (state, index, scarf_gap)


def test_the_little_scarf_stays_put_for_small_nods_and_follows_deep_bows(qapp):
    """小围巾围的是头根：点头、看书这种小幅低头它留在脖子上（跟着点头反而晃眼）；
    叼东西头低下去二十多像素，它跟着下去，不然横在脸上。"""

    def scarf_centroid(state, index):
        return centroid(frame("m", state, index), BLUE)

    idle = scarf_centroid("idle", 0)
    deepest_nod = max(range(len(POSES["nod"])), key=lambda i: POSES["nod"][i]["head_dy"])
    for state, index in (("nod", deepest_nod), ("read", 0)):
        assert POSES[state][index]["head_dy"] <= compose.SCARF_FOLLOW_FROM
        moved = scarf_centroid(state, index)
        drift = max(abs(moved[0] - idle[0]), abs(moved[1] - idle[1]))
        assert drift <= 4.0, (state, index, drift)  # 实测 2 以内（设备像素）
    standing = [(s, i) for s in STATES for i in range(len(POSES[s])) if not POSES[s][i]["lying"]]
    bow = max(standing, key=lambda si: POSES[si[0]][si[1]].get("head_dy", 0.0))
    assert POSES[bow[0]][bow[1]]["head_dy"] >= compose.SCARF_FOLLOW_FULL
    moved = scarf_centroid(*bow)
    assert moved[1] - idle[1] >= 15 * SCALE, (bow, moved, idle)  # 实测 49：跟着头下去了


def test_waddle_stride_matches_the_walk_speed():
    """走路不滑步：踩地的那只脚相对身子往后蹭，半步蹭过 2×WALK_AMP，用的帧数折算出来正好是
    步行速度（layout.walk_speed_for：窗口每秒挪多少像素）。"""
    legs = [penguin._legs(pose) for pose in POSES["walk"]]
    far = [each[0] for each in legs]  # (hip_x, hip_y, far, foot_x, foot_y, splay)，远侧脚排在前面
    near = [each[1] for each in legs]
    assert all(each[2] for each in far) and not any(each[2] for each in near)
    half = WALK_FRAMES // 2
    for foot, first in ((far, half), (near, 0)):  # 远侧脚的支撑期从第 6 帧起，近侧脚从第 0 帧起
        stance = [foot[(first + k) % WALK_FRAMES] for k in range(half + 1)]
        swing = [foot[(first + half + 1 + k) % WALK_FRAMES] for k in range(half - 1)]
        assert all(each[4] == GROUND - 2 for each in stance), "踩地的脚不离地"
        assert all(each[4] < GROUND - 2 for each in swing), "迈步的脚抬起来"
        stride = stance[0][3] - stance[-1][3]  # 往后蹭过的距离
        assert abs(stride - 2 * WALK_AMP) < 1e-9
        assert abs(stride / (half * ANIM_MS / 1000.0) - walk_speed_for()) < 1e-9


def test_walk_frames_show_one_foot_planted_and_one_foot_lifted(qapp):
    """画面上也对得上：踩地的脚踩在地面上，迈步的脚明显离地；只有首尾两帧双脚都踩地。"""
    ground = (GROUND + ART_DY) * SCALE  # 地面线（设备像素）
    for index, pose in enumerate(POSES["walk"]):
        flat, width = pixels(frame("m", "walk", index))
        rows = len(flat) // width
        bottoms = []
        for color, leg in zip((FOOT_FAR, FOOT), penguin._legs(pose)):
            bottom = max(y for y in range(rows) if color in flat[y * width : (y + 1) * width])
            bottoms.append((leg[4] == GROUND - 2, bottom))  # (踩着地吗, 这只脚最低的像素行)
        planted = [bottom for down, bottom in bottoms if down]
        lifted = [bottom for down, bottom in bottoms if not down]
        assert planted and all(ground - 5 <= bottom <= ground for bottom in planted), (
            index,
            bottoms,
        )
        if lifted:  # 实测抬起的脚高出 6 到 15
            assert min(planted) - max(lifted) >= 5, (index, bottoms)
        else:
            assert index in (0, WALK_FRAMES // 2), index


def test_hug_and_sweep_reach_the_flippers_forward(qapp):
    """往前伸翅膀（拥抱、扫尘）时翅膀尖伸到身前：比站着时最靠右的像素还靠右。"""
    y0, y1 = int((76 + ART_DY) * SCALE), int((92 + ART_DY) * SCALE)  # 翅膀尖所在的那几行
    for vid in ("m", "f"):
        idle = rightmost(frame(vid, "idle", 0), y0, y1)
        for state in ("hug", "sweep"):
            for index, pose in enumerate(POSES[state]):
                assert pose.get("reach") == 1.0
                reached = rightmost(frame(vid, state, index), y0, y1) - idle
                assert reached >= 8 * SCALE, (vid, state, index, reached)  # 实测 25 以上


def test_ear_wiggle_shakes_the_tuft_or_the_bow_and_nothing_else(qapp):
    """企鹅没有耳朵。ear 来了：弟弟甩头顶的呆毛，妹妹甩蝴蝶结，脸不动。"""
    top = int((14 + ART_DY) * SCALE) - 2  # 头顶上面那一小块只有呆毛

    def tuft_mean_x(image):
        flat, width = pixels(image)
        xs = [i % width for i, v in enumerate(flat[: top * width]) if (v >> 24) >= 8]
        assert xs
        return sum(xs) / len(xs)

    plain = {"m": frame("m", "idle", 0), "f": frame("f", "idle", 0)}
    for vid in ("m", "f"):
        base = pixels(plain[vid])[0]
        assert pixels(frame(vid, "idle", 0, ear=0.0))[0] == base  # 0 就是不带
        for ear in (-1.0, 1.0):
            wiggled = pixels(frame(vid, "idle", 0, ear=ear))[0]
            assert wiggled != base
            assert wiggled.count(EYE) == base.count(EYE)
    assert beak_pixels(frame("f", "idle", 0, ear=1.0)) == beak_pixels(plain["f"])
    # 妹妹：蝴蝶结左右甩，始终看得见（实测质心差 6）
    left = centroid(frame("f", "idle", 0, ear=-1.0), PINK)
    right = centroid(frame("f", "idle", 0, ear=1.0), PINK)
    assert right[0] - left[0] >= 4.0
    # 弟弟：呆毛横着甩（实测 12）
    left = tuft_mean_x(frame("m", "idle", 0, ear=-1.0))
    right = tuft_mean_x(frame("m", "idle", 0, ear=1.0))
    assert abs(right - left) >= 4.0


def test_munching_opens_and_closes_the_beak(qapp):
    """munch 是下喙一合一合：不带或者 0 按嘴型画；嚼到一半看得见口腔，嚼得最起劲还看得见舌头。
    张嘴的优先级是 gape > munch > flat > 自己的嘴型。"""
    base = pixels(frame("m", "idle", 0))[0]
    assert pixels(frame("m", "idle", 0, munch=0.0))[0] == base
    assert base.count(INSIDE) == 0 and base.count(TONGUE) == 0
    half = pixels(frame("m", "idle", 0, munch=0.5))[0]
    assert half.count(INSIDE) > 0 and half.count(TONGUE) == 0  # 实测 28 / 0
    full = pixels(frame("m", "idle", 0, munch=1.0))[0]
    assert full.count(INSIDE) >= 50 and full.count(TONGUE) > 0  # 实测 100 / 52
    assert half.count(EYE) == full.count(EYE) == base.count(EYE)
    assert pixels(frame("m", "idle", 0, munch=0.5, mouth="flat"))[0] == half  # munch 压过 flat
    assert (
        pixels(frame("m", "shake", 0, munch=1.0))[0]
        == pixels(frame("m", "shake", 0, mouth="n", munch=1.0))[0]
    )
    widest = max(range(len(POSES["yawn"])), key=lambda i: POSES["yawn"][i].get("gape", 0.0))
    assert POSES["yawn"][widest]["gape"] == 1.0
    yawn = pixels(frame("m", "yawn", widest))[0]
    assert pixels(frame("m", "yawn", widest, munch=1.0))[0] == yawn  # gape 压过 munch
    assert yawn.count(INSIDE) >= 100 and yawn.count(TONGUE) > 0  # 打哈欠：口腔、舌头都看得见


def test_shaking_squashes_the_beak_into_a_thin_line(qapp):
    """摇头嫌弃（mouth=flat）：两片喙咬得紧紧的、往下撇，比平时的嘴薄。"""
    assert all(pose["mouth"] == "flat" for pose in POSES["shake"])
    for index in (0, 5, 9):
        squashed = frame("m", "shake", index)
        normal = frame("m", "shake", index, mouth="n")
        assert pixels(squashed)[0] != pixels(normal)[0]
        assert beak_pixels(squashed) < beak_pixels(normal)  # 实测 15 对 40 上下


def test_zero_valued_optional_keys_leave_the_basic_look_alone(qapp):
    """不带 ear / munch / gape / reach / gaze / head_dy / head_rot 就是基础造型：
    带上取值为 0 的，画出来得一模一样。"""
    zeros = {
        "ear": 0.0,
        "munch": 0.0,
        "gape": 0.0,
        "reach": 0.0,
        "head_dy": 0.0,
        "head_rot": 0.0,
        "gaze": (0.0, 0.0),
    }
    for state, index in (("idle", 0), ("walk", 3), ("blink", 0), ("sleep", 0)):
        base = pixels(frame("f", state, index))[0]
        for key, zero in zeros.items():
            assert pixels(frame("f", state, index, **{key: zero}))[0] == base, (state, index, key)


# ---------------------------------------------------------------- 台词
def lines_file(character_id):
    path = paths.resource("lines") / f"{character_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def every_line(pools):
    yield pools["greeting"]
    for event in EVENTS:
        yield from pools[event]
    for table in TABLES:
        for lines in pools[table].values():
            yield from lines


def test_lines_match_the_ducks_scheme_in_both_languages():
    """台词方案和鸭鸭的结构一样：每一栏都有、中英文都配了，分时段 / 心情 / 性格 / 投喂的键
    和代码里认的对得上，每一栏至少两句且不重复。"""
    data, duck = lines_file("penguin"), lines_file("duck")
    assert set(data) == set(duck)
    assert {"zh", "en"} <= set(data)
    for lang in ("zh", "en"):
        pools = data[lang]
        assert set(pools) == set(duck[lang]), lang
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


def test_chinese_lines_are_short_and_trimmed():
    for line in every_line(lines_file("penguin")["zh"]):
        assert line == line.strip(), line
        assert 0 < len(line) <= 14, line  # 最长 11


def test_no_line_nags_blames_or_whines():
    """不催、不责怪、不卖惨：中英文每一句都不许带这些词（剧情那份禁词表也管着台词）。"""
    checked = 0
    for lang in ("zh", "en"):
        for line in every_line(lines_file("penguin")[lang]):
            for word in GUILT_WORDS + NAG_WORDS:
                assert word not in line.lower(), f"「{line}」里有「{word}」"
            checked += 1
    assert checked >= 100


def test_the_registered_lines_come_from_the_scheme():
    ch = get("penguin")
    assert ch.lines == load_lines("penguin")
    assert localized_lines(ch, "en").greeting.startswith("Squink")
    assert localized_lines(ch, "fr") == ch.lines  # 没配的语言回退中文
    assert ch.catchphrase == "嘎唧" and ch.catchphrase in ch.lines.greeting
    zh = lines_file("penguin")["zh"]
    assert any("手记" in line for line in zh["idle"])  # 见习生的口吻：念叨手记和学长
    assert any("学长" in line for line in zh["wake"])


# ---------------------------------------------------------------- 叫声
def test_the_squink_is_synthesized_as_two_short_notes(tmp_path):
    """叫声是合成的，不带录音：「嘎」接一声「唧」，中间空一下，第二声轻一点，顶到头但不削顶。"""
    assert synth.has_recipe("penguin")
    assert not (paths.resource("sounds") / "penguin.wav").exists()
    path = tmp_path / "penguin.wav"
    assert synth.synth_wav(path, "penguin", random.Random(7))
    with wave.open(str(path), "rb") as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (synth.SR, 1, 2)
        samples = array.array("h", wav.readframes(wav.getnframes()))
    seconds = len(samples) / synth.SR
    assert 0.6 < seconds < 0.9  # 短促；实测 0.73
    peak = max(abs(v) for v in samples)
    assert synth.PEAK * 32767 * 0.99 <= peak <= synth.PEAK * 32767 + 1  # 归一化到 PEAK，没削顶
    first = max(abs(v) for v in samples[: int(0.36 * synth.SR)])
    second = max(abs(v) for v in samples[int(0.40 * synth.SR) :])
    assert first == peak and 0.84 <= second / peak <= 0.86  # 第二声是第一声的 0.85
    assert not any(samples[int(0.33 * synth.SR) : int(0.40 * synth.SR)])  # 两声之间是空的
    # 「嘎—唧」：后半声音高往上挑了五成以上、共振峰挪到 6 kHz 上下，带点金属感
    keys = synth.PENGUIN_SQUINK.keys
    assert keys[-1].t <= 0.35  # 一声半秒都不到
    assert keys[-2].f0 >= 1.5 * max(key.f0 for key in keys[:5])
    assert keys[-2].f3 >= 6000


# ---------------------------------------------------------------- 托盘和菜单
def test_tray_icon_is_the_penguins_face(qapp):
    """托盘头像裁的是脸那一块：眼睛、喙都在框里，喙尖没被裁掉；弟弟带着围巾，妹妹带着蝴蝶结。"""
    x, y, w, h = tray._HEAD_RECTS["penguin"]
    x0, y0, x1, y1 = x * SCALE, y * SCALE, (x + w) * SCALE, (y + h) * SCALE
    for vid, deco in (("m", BLUE), ("f", PINK)):
        flat, width = pixels(frame(vid, "idle", 0))
        box = [
            (col, row, v)
            for row in range(y0, y1)
            for col, v in enumerate(flat[row * width : (row + 1) * width])
            if x0 <= col < x1 and (v >> 24) >= 8
        ]
        colors = [v for _, _, v in box]
        assert colors.count(EYE) >= 50 and sum(1 for v in colors if beakish(v)) >= 15, vid
        assert colors.count(deco) >= 50, vid
        assert min(row for _, row, _ in box) >= y0 + 2, vid  # 上边留了空白
        assert max(col for col, _, _ in box) < x1 - 2, vid  # 喙尖离右边还有几个像素


def test_tray_icon_changes_with_variant_and_sleep(qapp):
    def icon(awake=True, vid="m"):
        return tray.make_icon(awake, "penguin", vid).pixmap(44).toImage()

    for vid in ("m", "f"):
        image = icon(vid=vid)
        opaque = sum(1 for v in pixels(image)[0] if v >> 24)
        total = image.width() * image.height()
        assert 0.25 * total < opaque < 0.95 * total, vid  # 不是空图，四周也留着透明
    assert icon(vid="m") != icon(vid="f")
    assert icon() != icon(awake=False)  # 睡着了闭眼
    assert icon() != tray.make_icon(True, "duck", "m").pixmap(44).toImage()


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


def test_context_menu_offers_the_penguin_and_both_variants(qapp):
    """右键菜单的「角色」里有一项「冰冰」，点了就把角色换成企鹅；换上以后「形态」里是
    弟弟、妹妹，勾着当前的那个。"""
    cat = get("cat")
    picked = []
    menu = menu_builder(set_character=picked.append).build(None, cat, "m", False)
    role_menu, variant_menu = submenus(menu)
    actions = {action.text(): action for action in role_menu.actions()}
    assert list(actions) == [ch.name for ch in registered()] and "冰冰" in actions
    bingbing = actions["冰冰"]
    assert not bingbing.isChecked() and not bingbing.icon().isNull()
    bingbing.trigger()
    assert picked == ["penguin"]
    # 还没换角色的时候，形态子菜单列的还是猫的
    names = [action.text() for action in variant_menu.actions()]
    assert names == [cat.variant(vid).name for vid in cat.variant_ids]

    menu = menu_builder().build(None, get("penguin"), "f", False)
    _, variant_menu = submenus(menu)
    names = [action.text() for action in variant_menu.actions()]
    assert names == ["企鹅弟弟", "企鹅妹妹"]
    checked = [action.text() for action in variant_menu.actions() if action.isChecked()]
    assert checked == ["企鹅妹妹"]


def test_menu_names_the_penguin_in_english_too(qapp):
    i18n.set_language("en")
    try:
        menu = menu_builder().build(None, get("penguin"), "f", False)
        role_menu, variant_menu = submenus(menu)
        assert "Bingbing" in [action.text() for action in role_menu.actions()]
        names = [action.text() for action in variant_menu.actions()]
        assert names == ["Penguin boy", "Penguin girl"]
    finally:
        i18n.set_language("zh")
