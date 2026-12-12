"""新姿势（看书 / 点头 / 拥抱 / 打哈欠 / 扫尘）、手持道具和红围巾。

再往后加的五个（侧耳听 / 抖耳朵 / 叼东西 / 吃东西 / 摇头）和两个新的姿态键
（ear / munch）在 tests/test_render_new_poses.py，这里只守着它们排在 STATES 末尾。

这里不存像素的黄金快照：换一台机器、换一个 Qt 版本，抗锯齿的边缘就会差几个
像素，硬比整张图在哪儿都会红。所以断言分两类，都不依赖平台：

- 姿态表本身：帧数、键、道具键，以及老姿势参数的指纹（谁动了老姿势，这里会红）；
- 同一个进程里渲染两次比一比：老姿势加上取值为 0 的新键必须画得一模一样、
  不认识的道具名什么都不画、围巾不挡脸、帽子跟着头点下去。

改动前后整帧像素的对比交给文件末尾的脚本（``__main__``）：

    # 把改动前的 src 解到别的地方（git worktree / git archive 都行），先存一份
    PYTHONPATH=<改动前的 src> .venv/bin/python tests/test_render_poses.py dump before.json
    .venv/bin/python tests/test_render_poses.py compare before.json

每一帧算一个 SHA-256。compare 报出 missing / changed（必须都是 0）和 added
（这次新加的帧）。这个文件顶层只导入改动前就有的名字，脚本才跑得起来。
"""

import hashlib
import json
import os
import struct
import sys

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform

from deskling.characters import get, registered
from deskling.layout import ART_DX, ART_DY, SH, SW
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE, render_frame

NEW = ("read", "nod", "hug", "yawn", "sweep")
# 接在 NEW 后面的一批。断言在 tests/test_render_new_poses.py
LATEST = ("listen", "ear_wiggle", "fetch", "eat", "shake", "lie", "guard", "breathe", "blow")

# 姿态表里的基础键。新加的可选键（gaze / head_dy / head_rot / gape / reach /
# prop / prop_rot）老姿势一个都不带。
BASE_KEYS = frozenset({"rot", "dy", "br", "tail", "ph", "lstyle", "eye", "mouth", "lying", "flap"})

# 老姿势参数的指纹：加新姿势之前的 poses.py，11 个状态 61 帧（算法见 pose_fingerprint）。
# 谁改了老姿势里的任何一个数值这里都会红——是有意要改的话，重新算一遍再更新这里。
OLD_POSE_FINGERPRINT = "29c0932830b28bda5afd3fda96d01b98e04f3cb249b0c062d93059a62976dcc8"

# 眼睛、鼻子、嘴和腮红所在的画面坐标范围 (x0, y0, x1, y1)。围巾不许挡到这里面。
# 围巾带的两头塞在下巴两侧、腮红底下，所以范围的下边贴着嘴下面
FACE_WINDOWS = {
    "cat": (74, 36, 107, 66),
    "duck": (79, 6, 134, 47),
    # 企鹅：喙、眼睛和腮红。下边贴着腮红下缘——再往下就是围巾带右端的圆头（喙的正下方），
    # 垂下的一截在腮红左下方，都不进这个框
    "penguin": (84, 22, 130, 44),
}


def pose_fingerprint(states):
    """几个状态的帧参数原样序列化后的 SHA-256。不依赖 Qt，不依赖平台。"""
    data = {
        state: [sorted((k, repr(v)) for k, v in frame.items()) for frame in POSES[state]]
        for state in states
    }
    blob = json.dumps(data, ensure_ascii=True, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


# ---------------------------------------------------------------- 读像素的小工具
def rows(pixmap):
    """一张位图每一行的像素值（0xAARRGGBB），按设备像素。"""
    img = pixmap.toImage() if isinstance(pixmap, QPixmap) else pixmap
    img = img.convertToFormat(QImage.Format_ARGB32)
    data = bytes(img.constBits())
    w, bpr = img.width(), img.bytesPerLine()
    return [struct.unpack(f"<{w}I", data[y * bpr : y * bpr + w * 4]) for y in range(img.height())]


def rgba(rgb):
    """(r, g, b) → 不透明像素的 0xAARRGGBB。"""
    return 0xFF000000 | (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]


def canvas_rect(rect):
    """画面坐标 (x0, y0, x1, y1) → 画布上的设备像素范围。"""
    return tuple(
        int(round(v * SCALE))
        for v in (rect[0] + ART_DX, rect[1] + ART_DY, rect[2] + ART_DX, rect[3] + ART_DY)
    )


def count_in(table, value, rect=None):
    """某个范围里（默认整张图）正好是这个颜色的像素有几个。"""
    x0, y0, x1, y1 = rect or (0, 0, SW * SCALE, SH * SCALE)
    return sum(1 for y in range(y0, min(y1, len(table))) for v in table[y][x0:x1] if v == value)


def centroid(table, value):
    """某个颜色的像素重心 (x, y)（设备像素）。一个都没有返回 None。"""
    sx = sy = n = 0
    for y, row in enumerate(table):
        for x, v in enumerate(row):
            if v == value:
                sx += x
                sy += y
                n += 1
    return (sx / n, sy / n) if n else None


def rightmost_opaque(table, y0, y1, alpha=8):
    """某几行里不透明像素最靠右的 x（设备像素）。"""
    best = -1
    for y in range(y0, y1):
        row = table[y]
        for x in range(len(row) - 1, best, -1):
            if row[x] >> 24 >= alpha:
                best = x
                break
    return best


def opaque_pixels(img):
    return sum(1 for row in rows(img) for v in row if v >> 24 >= 8)


def render(cid, vid, state, index=0, accessory=None, flipped=False, **extra):
    """按姿态表渲染一帧，``extra`` 是临时加进姿态里的键。"""
    pose = dict(POSES[state][index])
    pose.update(extra)
    pm = render_frame(get(cid), vid, pose, accessory=accessory)
    if flipped:
        pm = pm.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation)
    return pm


def template_character():
    """一只用模板捏的团子（资源包角色用的那套画法），不登记到注册表里。"""
    from deskling.characters.base import Character, Lines, Variant
    from deskling.render.template import hat_anchor, make_draw, normalize_template

    t, _ = normalize_template({"colors": {"body_top": [255, 240, 244]}, "eyes": {"dx": 9}})
    t.pals["m"] = dict(t.palette)
    t.decors["m"] = ("collar",)
    return Character(
        id="blob",
        name="团子",
        emoji="o",
        variants=(Variant("m", "白团子", t.palette),),
        draw=make_draw(t),
        lines=Lines(
            idle=("啾",),
            land=("啾",),
            sleep=("Z",),
            wake=("啾",),
            owner_back=("啾",),
            greeting="啾",
        ),
        hat_anchor=hat_anchor(t),
    )


def _painted(draw):
    """在一张透明画布上画一次，返回 (画没画, 画布)。"""
    img = QImage(240, 160, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    ok = draw(p)
    p.end()
    return ok, img


# ---------------------------------------------------------------- 姿态表
def test_new_states_are_appended_after_the_old_ones():
    from deskling.render.poses import NEW_STATES, OLD_STATES

    assert NEW_STATES == NEW + LATEST
    assert STATES[: len(OLD_STATES)] == OLD_STATES
    assert STATES[len(OLD_STATES) :] == NEW + LATEST
    assert len(set(STATES)) == len(STATES)


def test_old_poses_are_untouched():
    from deskling.render.poses import OLD_STATES

    assert len(OLD_STATES) == 11
    assert pose_fingerprint(OLD_STATES) == OLD_POSE_FINGERPRINT


def test_old_poses_do_not_carry_optional_keys():
    from deskling.render.poses import OLD_STATES

    for state in OLD_STATES:
        for frame in POSES[state]:
            assert set(frame) == BASE_KEYS, (state, frame)


@pytest.mark.parametrize("state", NEW)
def test_new_poses_have_enough_frames_with_every_base_key(state):
    assert len(POSES[state]) >= 4
    for frame in POSES[state]:
        assert set(frame) >= BASE_KEYS, (state, frame)
        assert not frame["lying"]


def test_each_new_pose_says_what_it_does():
    read, nod, hug, yawn, sweep = (POSES[s] for s in NEW)
    # 看书：坐下来，睁着眼往下看，书摆在脚边；身子不整体旋转——书在地上，不能跟着歪
    for f in read:
        assert f["lstyle"] == "sit" and f["prop"] == "book" and f["eye"] == "open"
        assert f["gaze"] == (0.0, 1.0) and f["head_dy"] > 0 and f["head_rot"] > 0
        assert f["rot"] == 0.0
    # 点头：眯眼笑，头往下点两下，每一下都是下去快、回来慢
    assert all(f["eye"] == "happy" and f["mouth"] == "smile" for f in nod)
    drops = [f["head_dy"] for f in nod]
    assert drops[0] == 0.0 and max(drops) >= 3.0
    assert drops[: len(drops) // 2] == drops[len(drops) // 2 :]  # 两下一样
    assert drops.index(max(drops)) == 2
    # 拥抱：两只前爪张开伸出去，眼睛笑；身子一直往前倾着，前后摇
    assert all(f["reach"] == 1.0 and f["eye"] == "happy" for f in hug)
    rots = [f["rot"] for f in hug]
    assert min(rots) > 0.0 and max(rots) - min(rots) >= 3.0
    # 打哈欠：闭眼，头往后仰，嘴从合上张到最大再合上——一次完整的起伏
    assert all(f["eye"] == "closed" and f["head_rot"] <= 0.0 for f in yawn)
    gapes = [f["gape"] for f in yawn]
    assert gapes[0] == 0.0 and max(gapes) == 1.0 and gapes[-1] < 0.2
    # 扫尘：握着扫帚，先收回去再推出来，一下一下来回扫
    assert all(f["prop"] == "broom" and f["reach"] == 1.0 for f in sweep)
    swings = [f["prop_rot"] for f in sweep]
    assert min(swings) < 0.0 < max(swings)


# ---------------------------------------------------------------- 手持道具
def test_old_poses_never_draw_a_prop(qapp, monkeypatch):
    from deskling.render import compose
    from deskling.render.poses import OLD_STATES

    calls = []
    real = compose.draw_prop
    monkeypatch.setattr(compose, "draw_prop", lambda *a: calls.append(a[1]) or real(*a))
    for state in OLD_STATES:
        for cid in ("cat", "duck", "penguin"):
            for vid in ("m", "f"):
                render(cid, vid, state)
    assert calls == []


def test_prop_poses_draw_their_prop_once_per_frame(qapp, monkeypatch):
    from deskling.render import compose

    calls = []
    real = compose.draw_prop
    monkeypatch.setattr(compose, "draw_prop", lambda *a: calls.append(a[1]) or real(*a))
    for state in ("read", "sweep"):
        for i in range(len(POSES[state])):
            render("cat", "m", state, i)
    assert calls == ["book"] * len(POSES["read"]) + ["broom"] * len(POSES["sweep"])


def test_an_unknown_prop_draws_nothing(qapp):
    for cid, vid in (("cat", "m"), ("duck", "f"), ("penguin", "m")):
        plain = render(cid, vid, "idle", 0)
        assert render(cid, vid, "idle", 0, prop="lightsaber").toImage() == plain.toImage()
        assert render(cid, vid, "idle", 0, prop="").toImage() == plain.toImage()


def test_draw_prop_rejects_unknown_names(qapp):
    from deskling.render.compose import PROP_OUTLINE, draw_prop

    ok, img = _painted(lambda p: draw_prop(p, "sword", {}, {}))
    assert ok is False and opaque_pixels(img) == 0
    # 配色里没有 out 的角色：描边退回配饰那个暖褐，道具照样画得出来
    ok, img = _painted(lambda p: draw_prop(p, "book", {}, {}) and draw_prop(p, "broom", {}, {}))
    assert ok and count_in(rows(img), rgba(PROP_OUTLINE)) >= 20


def test_props_are_outlined_in_the_characters_own_color(qapp):
    floor = canvas_rect((88, 84, 132, 108))  # 书所在的那块地
    for cid in ("cat", "duck", "penguin"):
        for v in get(cid).variants:
            assert count_in(rows(render(cid, v.id, "read", 0)), rgba(v.palette["out"]), floor) >= 20


@pytest.mark.parametrize(
    "cid,vid,state,i",
    [
        ("cat", "m", "walk", 3),
        ("cat", "f", "dance", 2),
        ("duck", "f", "sleep", 0),
        ("duck", "m", "held", 1),
        ("cat", "m", "blink", 0),
        ("duck", "m", "idle", 2),
        ("cat", "f", "stretch", 3),
        ("duck", "f", "chase", 1),
        ("cat", "m", "groom", 4),
        ("duck", "m", "fall", 0),
        ("cat", "f", "purr", 5),
    ],
)
def test_optional_keys_set_to_zero_leave_old_poses_untouched(qapp, cid, vid, state, i):
    zero = {
        "gaze": (0.0, 0.0),
        "head_dy": 0.0,
        "head_rot": 0.0,
        "gape": 0.0,
        "reach": 0.0,
        "prop_rot": 0.0,
    }
    for accessory in (None, "santa_hat"):
        plain = render(cid, vid, state, i, accessory=accessory)
        assert render(cid, vid, state, i, accessory=accessory, **zero).toImage() == plain.toImage()


def test_reach_only_applies_while_standing(qapp):
    for state, i in (("walk", 3), ("dance", 2), ("held", 1), ("fall", 0)):
        for cid in ("cat", "duck", "penguin"):
            plain = render(cid, "m", state, i)
            assert render(cid, "m", state, i, reach=1.0).toImage() == plain.toImage()


def test_template_characters_keep_up_with_the_new_poses(qapp):
    """资源包角色用的是 render/template.py 那套画法，也得跟得上。"""
    blob = template_character()
    zero = {"head_dy": 0.0, "head_rot": 0.0, "gape": 0.0, "reach": 0.0}
    for state, i in (("idle", 0), ("walk", 3), ("sleep", 0), ("dance", 2), ("blink", 0)):
        for accessory in (None, "santa_hat"):
            plain = render_frame(blob, "m", POSES[state][i], accessory=accessory)
            same = render_frame(blob, "m", dict(POSES[state][i], **zero), accessory=accessory)
            assert same.toImage() == plain.toImage(), (state, i, accessory)
    idle = render_frame(blob, "m", POSES["idle"][0])
    for state in NEW:
        assert render_frame(blob, "m", POSES[state][0]).toImage() != idle.toImage(), state
    # 团子没有腿可收：坐着和站着一个样（看书时低头的部分照旧）
    sitting = render_frame(blob, "m", POSES["read"][0])
    standing = render_frame(blob, "m", dict(POSES["read"][0], lstyle="stand"))
    assert sitting.toImage() == standing.toImage()
    # 团子没登记脖子在哪儿：围巾照量出来的轮廓兜底戴上（见 render/compose.py 的 _shape），
    # 和不戴不一样，也没贴到画布边上去
    scarf = render_frame(blob, "m", POSES["idle"][0], accessory="red_scarf")
    assert scarf.toImage() != idle.toImage()
    _assert_clear_edges(rows(scarf), "blob +red_scarf")


# ---------------------------------------------------------------- 画出来是什么样
def _assert_clear_edges(table, what):
    """最外面两圈设备像素必须是透明的：贴边就是被画布裁掉了。"""
    parts = [table[0], table[1], table[-2], table[-1]]
    for row in table:
        parts.append(row[:2])
        parts.append(row[-2:])
    assert all(v >> 24 < 8 for part in parts for v in part), what


def test_new_pose_frames_stay_inside_the_canvas(qapp):
    for ch in registered():
        for vid in ch.variant_ids:
            for state in NEW:
                for i in range(len(POSES[state])):
                    for flipped in (False, True):
                        what = (ch.id, vid, state, i, flipped)
                        _assert_clear_edges(
                            rows(render(ch.id, vid, state, i, flipped=flipped)), what
                        )
            if ch.hat_anchor is None:
                continue
            # 头低到最低、仰到最后、扫得最远的几帧，戴上帽子 / 围巾再看一遍
            for state, i in (("nod", 2), ("read", 0), ("yawn", 3), ("sweep", 2)):
                for accessory in ("santa_hat", "red_scarf"):
                    for flipped in (False, True):
                        what = (ch.id, vid, state, i, accessory, flipped)
                        pm = render(ch.id, vid, state, i, accessory=accessory, flipped=flipped)
                        _assert_clear_edges(rows(pm), what)


@pytest.mark.parametrize(
    "cid,vid",
    [
        ("cat", "m"),
        ("cat", "f"),
        ("duck", "m"),
        ("duck", "f"),
        ("penguin", "m"),
        ("penguin", "f"),
    ],
)
def test_hug_reaches_the_front_paws_forward(qapp, cid, vid):
    x0, y0, x1, y1 = canvas_rect((0, 76, 160, 92))  # 前爪这一带
    idle = rightmost_opaque(rows(render(cid, vid, "idle", 0)), y0, y1)
    for i in range(len(POSES["hug"])):
        hug = rightmost_opaque(rows(render(cid, vid, "hug", i)), y0, y1)
        assert hug - idle >= 8 * SCALE, (cid, vid, i)


def test_yawn_opens_the_mouth(qapp):
    # 猫：张开的嘴里填的是眼睛那个颜色，那一小块地方一下子多了很多
    mouth = canvas_rect((82, 57, 98, 68))
    dark = rgba(get("cat").variant("m").palette["eye"])
    closed = count_in(rows(render("cat", "m", "idle", 0)), dark, mouth)
    opened = count_in(rows(render("cat", "m", "yawn", 2)), dark, mouth)
    assert opened >= max(60, closed * 3)
    # 鸭：下嘴转下去，中间露出深红的口腔——合着嘴的帧里一个这种颜色都没有
    inside = rgba((168, 82, 74))
    assert count_in(rows(render("duck", "m", "idle", 0)), inside) == 0
    assert count_in(rows(render("duck", "m", "yawn", 2)), inside) >= 20


def test_read_has_an_open_book_on_the_ground(qapp):
    floor = canvas_rect((88, 84, 132, 108))
    page = rgba((255, 253, 248))
    for cid in ("cat", "duck", "penguin"):
        assert count_in(rows(render(cid, "m", "idle", 0)), page, floor) == 0
        for i in range(len(POSES["read"])):
            assert count_in(rows(render(cid, "m", "read", i)), page, floor) >= 100, (cid, i)


# 身子后半截底下那块地 (x0, y0, x1, y1)，画面坐标。站着的时候这儿多半是空的；
# 坐下来以后屁股落到了这里。只算实心像素：阴影是半透明的，不算
RUMP_REGION = (22, 86, 60, 100)


def newly_filled(a, b, rect, alpha=200):
    """a 里是实心、b 里同一个位置是空着的像素有几个（设备像素）。"""
    x0, y0, x1, y1 = rect
    return sum(
        1
        for y in range(y0, y1)
        for va, vb in zip(a[y][x0:x1], b[y][x0:x1])
        if va >> 24 >= alpha > vb >> 24
    )


@pytest.mark.parametrize(
    "cid,vid",
    [
        ("cat", "m"),
        ("cat", "f"),
        ("duck", "m"),
        ("duck", "f"),
        ("penguin", "m"),
        ("penguin", "f"),
    ],
)
def test_reading_is_done_sitting(qapp, cid, vid):
    """看书是坐着的：和同一帧改成站着（腿型 stand）比，后半截身子落到了地上。"""
    rump = canvas_rect(RUMP_REGION)
    for i in range(len(POSES["read"])):
        sitting = rows(render(cid, vid, "read", i))
        standing = rows(render(cid, vid, "read", i, lstyle="stand"))
        # 实测猫 490 上下、鸭 250 上下、企鹅 350 到 480；身子没动的话是 0
        filled = newly_filled(sitting, standing, rump)
        assert filled >= 50 * SCALE * SCALE, (cid, vid, i, filled)


def test_only_the_new_poses_sit(qapp):
    from deskling.render.poses import OLD_STATES

    assert all(f["lstyle"] != "sit" for state in OLD_STATES for f in POSES[state])
    assert all(f["lstyle"] == "sit" for f in POSES["read"])
    assert all(f["lstyle"] != "sit" for state in NEW[1:] for f in POSES[state])


def test_sweep_swings_the_broom_back_and_forth(qapp):
    straw = rgba((206, 116, 84))
    pulled = centroid(rows(render("cat", "m", "sweep", 0)), straw)
    pushed = centroid(rows(render("cat", "m", "sweep", 2)), straw)
    assert pulled is not None and pushed is not None
    assert pushed[0] - pulled[0] >= 3.0 * SCALE  # 苗子从收回去扫到身前


# ---------------------------------------------------------------- 配饰跟着头动
HAT_RED = rgba((228, 86, 86))


@pytest.mark.parametrize("cid", ["cat", "duck", "penguin"])
def test_santa_hat_follows_the_head(qapp, cid):
    idle = centroid(rows(render(cid, "m", "idle", 0, accessory="santa_hat")), HAT_RED)
    nod = centroid(rows(render(cid, "m", "nod", 2, accessory="santa_hat")), HAT_RED)
    yawn = centroid(rows(render(cid, "m", "yawn", 3, accessory="santa_hat")), HAT_RED)
    assert idle is not None
    assert nod[1] - idle[1] >= 2.0 * SCALE  # 点头：帽子跟着往下走
    assert yawn[0] - idle[0] <= -3.0 * SCALE  # 仰头：帽子跟着往后仰


def test_without_a_head_pivot_the_hat_only_moves_up_and_down(qapp):
    """没登记头心的角色（团子没有分开的头）：帽子只跟着脸上下挪，不转。"""
    from deskling.characters.base import Character, Lines, Variant, register, unregister

    def draw(p, o, variant):
        p.setPen(Qt.NoPen)
        p.setBrush(Qt.white)
        p.drawEllipse(QPointF(62, 70), 20, 20)

    ch = Character(
        id="blob_hat",
        name="团子",
        emoji="o",
        variants=(Variant("m", "白团子", {"eye": (58, 50, 70)}),),
        draw=draw,
        lines=Lines(
            idle=("啾",),
            land=("啾",),
            sleep=("Z",),
            wake=("啾",),
            owner_back=("啾",),
            greeting="啾",
        ),
        hat_anchor=(62.0, 50.0),
    )
    register(ch)
    try:
        idle = centroid(
            rows(render_frame(ch, "m", POSES["idle"][0], accessory="santa_hat")), HAT_RED
        )
        nod = centroid(rows(render_frame(ch, "m", POSES["nod"][2], accessory="santa_hat")), HAT_RED)
        yawn = centroid(
            rows(render_frame(ch, "m", POSES["yawn"][3], accessory="santa_hat")), HAT_RED
        )
    finally:
        unregister("blob_hat")
    assert 2.0 * SCALE <= nod[1] - idle[1] <= 4.5 * SCALE  # 整身的 0.6 + 脸下沉的 3.4
    assert abs(yawn[0] - idle[0]) <= 0.5 * SCALE  # 不转


# ---------------------------------------------------------------- 红围巾
def test_scarf_is_drawn_only_where_a_neck_is_registered(qapp):
    from deskling.render.accessories import draw_accessory

    for anchor in ((88.0, 15.0), (90.0, 9.0), (89.0, 14.0)):  # 猫、鸭、企鹅登记的头顶
        ok, img = _painted(lambda p, a=anchor: draw_accessory(p, "red_scarf", a[0], a[1]))
        assert ok and opaque_pixels(img) > 100, anchor
    ok, img = _painted(lambda p: draw_accessory(p, "red_scarf", 70.0, 20.0))
    assert ok is False and opaque_pixels(img) == 0
    ok, img = _painted(lambda p: draw_accessory(p, "party_hat", 88.0, 15.0))
    assert ok is False and opaque_pixels(img) == 0


def test_scarf_does_not_cover_the_face(qapp):
    for ch in registered():
        if ch.id not in FACE_WINDOWS:
            continue
        for vid in ch.variant_ids:
            plain = rows(render(ch.id, vid, "idle", 0))
            scarf = rows(render(ch.id, vid, "idle", 0, accessory="red_scarf"))
            assert scarf != plain, (ch.id, vid)  # 确实戴上了
            x0, y0, x1, y1 = canvas_rect(FACE_WINDOWS[ch.id])
            face_plain = [row[x0:x1] for row in plain[y0:y1]]
            face_scarf = [row[x0:x1] for row in scarf[y0:y1]]
            assert face_scarf == face_plain, (ch.id, vid)


def test_sheet_lists_the_new_poses_and_the_scarf(qapp):
    from deskling.render.sheet import PREVIEW_OUTFIT, sheet_cells
    from deskling.render.sprites import SpriteBank

    class FakeBank:
        def __init__(self):
            self.gaze_outfits = []  # 画眼神帧的时候身上穿着什么

        def frames(self, cid, vid, state, flipped=False, accessory=None, accessories=None):
            return [QPixmap(4, 4)] * 20  # 够长：要看的那几帧排在十几帧以后

        def gaze_frame(self, *args, **kwargs):
            self.gaze_outfits.append(kwargs.get("accessories"))
            return QPixmap(4, 4)

    fake = FakeBank()
    labels = [label for label, _ in sheet_cells(fake)]
    for cid in ("cat", "duck", "penguin"):
        for vid in ("m", "f"):
            for state in NEW:
                assert f"{cid}:{vid} {state} #0" in labels
            assert f"{cid}:{vid} idle +red_scarf #0" in labels
            assert f"{cid}:{vid} idle +red_scarf #1" in labels
            assert f"{cid}:{vid} idle +red_scarf #2" not in labels
            assert f"{cid}:{vid} idle +santa_hat +red_scarf" in labels, "一起戴的每个形态都看"
        for state, i in (("yawn", 3), ("nod", 2), ("read", 0), ("hug", 1), ("sweep", 2)):
            assert f"{cid}:m {state} #{i} +red_scarf" in labels
            assert f"{cid}:f {state} #{i} +red_scarf" not in labels
        for state, i in (("fetch", 12), ("listen", 5), ("yawn", 3)):
            assert f"{cid}:m {state} #{i} +hat +scarf" in labels, (
                "头低到地上、歪到一边、仰起来：帽子跟到底，围巾只跟一部分，得看一眼挤没挤到一起"
            )
            assert f"{cid}:f {state} #{i} +hat +scarf" not in labels
        assert f"{cid}:m gaze +hat +scarf" in labels, "看向鼠标的时候两件都还在"
    worn = [outfit for outfit in fake.gaze_outfits if outfit]  # 不戴配饰的那一批不算
    assert worn == [PREVIEW_OUTFIT] * 3, "眼神帧是戴着帽子和围巾画的"
    # 真渲染：精灵图缓存认得这条围巾，戴上的帧和不戴的不一样
    bank = SpriteBank.build([get("cat")], dpr=1.0)
    plain = bank.frames("cat", "m", "idle")[0].toImage()
    assert bank.frames("cat", "m", "idle", accessory="red_scarf")[0].toImage() != plain


# ---------------------------------------------------------------- 改动前后的整帧对比
def _bits(pixmap):
    img = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    return bytes(img.constBits())[: img.sizeInBytes()]


def frame_hashes():
    """每一帧的 SHA-256：朝左朝右、三种倍率、戴不戴圣诞帽、眼神帧。

    内置角色之外再临时登记一只模板团子，模板那套画法（资源包角色用的）也比到。
    """
    from deskling.characters.base import register, unregister
    from deskling.render.gaze import GAZE_DIRECTIONS, gaze_vector
    from deskling.render.sprites import SpriteBank

    register(template_character())
    try:
        out = {}
        for dpr in (1.0, 1.5, 2.0):
            bank = SpriteBank.build(dpr=dpr)
            for ch in registered():
                for v in ch.variants:
                    for state in STATES:
                        for flipped in (False, True):
                            side = "f" if flipped else "n"
                            for kind, acc in (("", None), ("hat_", "santa_hat")):
                                if acc and ch.hat_anchor is None:
                                    continue
                                frames = bank.frames(ch.id, v.id, state, flipped, acc)
                                for i, pm in enumerate(frames):
                                    key = f"{ch.id}|{v.id}|{state}|{kind}{side}|{i}|{dpr}"
                                    out[key] = hashlib.sha256(_bits(pm)).hexdigest()
                            for cell in GAZE_DIRECTIONS:
                                gaze = gaze_vector(cell, flipped=flipped)
                                pm = bank.gaze_frame(ch.id, v.id, "idle", 0, flipped, gaze)
                                if pm is not None:
                                    key = f"{ch.id}|{v.id}|gaze|{cell}|{flipped}|{dpr}"
                                    out[key] = hashlib.sha256(_bits(pm)).hexdigest()
    finally:
        unregister("blob")
    return out


def _main(argv):
    """``dump <文件>`` / ``compare <文件>``，见文件开头的说明。"""
    from PySide6.QtCore import qVersion
    from PySide6.QtWidgets import QApplication

    if len(argv) != 2 or argv[0] not in ("dump", "compare"):
        print(__doc__)
        return 2
    app = QApplication.instance() or QApplication([])
    frames = frame_hashes()
    if argv[0] == "dump":
        with open(argv[1], "w", encoding="utf-8") as f:
            json.dump(
                {"qt": qVersion(), "states": list(STATES), "frames": frames},
                f,
                indent=0,
                sort_keys=True,
            )
        print("dumped", len(frames), "frames ->", argv[1])
        return 0
    with open(argv[1], encoding="utf-8") as f:
        before = json.load(f)["frames"]
    missing = [k for k in before if k not in frames]
    changed = [k for k in before if k in frames and frames[k] != before[k]]
    added = [k for k in frames if k not in before]
    print("before:", len(before), "now:", len(frames))
    print("missing:", len(missing), "changed:", len(changed), "added:", len(added))
    for k in (missing + changed)[:40]:
        print("  !!", k)
    _ = app
    return 1 if (missing or changed) else 0


if __name__ == "__main__":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.exit(_main(sys.argv[1:]))
