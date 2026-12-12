"""后加的五个画面层小动作：侧耳听 / 抖耳朵 / 叼东西 / 吃东西 / 摇头，和两个新的姿态键 ear / munch。

和 test_render_poses.py 一个思路：不存像素的黄金快照，只断言不依赖平台的东西——
姿态表的帧数和键，以及同一个进程里渲染两次比一比：

- ear / munch 取 0 和不带画得一模一样（老姿势一个键都不带，所以不受影响）；
- 带了 ear / munch 的帧，去掉这个键画出来确实不一样（键真的起了作用）；
- 侧耳听的第一帧只差在眼睛上，抖耳朵只有眼睛以上在动，叼东西的嘴够到了地上，
  吃东西先低头咬、再抬头嚼、末尾换成眯眼笑，摇头时嘴闭着、头有正有负；
- 围巾：头小幅地动时纹丝不动，头低到地上时跟着下去、不蒙住脸；帽子始终跟着头。

猫、鸭之外，登记进来的角色都要能画出每一帧（不抛异常、不是全透明、不贴画布边）；
再用模板捏一只三形态的团子（蝴蝶结 / 什么都不戴 / 项圈）——资源包角色用的就是这套画法。
"""

import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPixmap, QTransform
from test_render_poses import (
    BASE_KEYS,
    FACE_WINDOWS,
    HAT_RED,
    LATEST,
    NEW,
    OLD_POSE_FINGERPRINT,
    canvas_rect,
    centroid,
    count_in,
    newly_filled,
    pose_fingerprint,
    render,
    rgba,
    rows,
)

from deskling.characters import get, registered
from deskling.characters.base import Character, Lines, Variant
from deskling.layout import ANIM_MS
from deskling.render.accessories import scarf_neck
from deskling.render.poses import OLD_STATES, POSES, STATES
from deskling.render.sheet import OUTFIT_CHECKS, SCARF_CHECKS, sheet_cells
from deskling.render.sprites import SCALE, SpriteBank, render_frame

# 每个姿势几帧，各大概几秒（70 毫秒一帧）
FRAMES = {
    "listen": 23,
    "ear_wiggle": 6,
    "fetch": 34,
    "eat": 32,
    "shake": 16,
    "lie": 4,
    "guard": 4,
    "breathe": 16,
    "blow": 8,
}
SECONDS = {
    "listen": 1.6,
    "ear_wiggle": 0.45,
    "fetch": 2.4,
    "eat": 2.2,
    "shake": 1.1,
    "lie": 0.28,
    "guard": 0.28,
    "breathe": 16.0,
    "blow": 0.56,
}
# 躺着做的（侧身躺下歇着，劳动节）。「都是站着做的」那条通用约束对它不适用
LYING = ("lie",)
# 带道具的（守旗，专注时守着屏幕角上的小旗子）。「不拿道具」那条通用约束对它不适用
PROPS = ("guard",)

# 姿态里允许出现的键：基础键 + 可选键。可选键里 ear / munch 是这一批新加的
OPTIONAL_KEYS = frozenset(
    {"gaze", "head_dy", "head_rot", "gape", "reach", "prop", "prop_rot", "ear", "munch"}
)

# 更早那批小动作（看书 / 点头 / 拥抱 / 打哈欠 / 扫尘）的参数指纹：加这一批姿势之前的
# poses.py，算法和 OLD_POSE_FINGERPRINT 一样。这五个姿势的任何数值被动过这里都会红
EARLIER_POSE_FINGERPRINT = "2c7a32803e9a9ef8d838fa0cf250aa6da29f7b97e5a02cb912c35481602effb2"

# 这五个姿势是为猫和鸭设计的：(角色 id, 形态 id)
CAT_DUCK = [("cat", "m"), ("cat", "f"), ("duck", "m"), ("duck", "f")]
BLOB = [("blob", "m"), ("blob", "f"), ("blob", "c")]
MINE = CAT_DUCK + BLOB

# 身前贴着地面的那一小块 (x0, y0, x1, y1)，画面坐标。站着的时候这儿是空的
FLOOR_FRONT = (95, 90, 150, 100)

MIRROR = QTransform().scale(-1, 1)


def blob_character():
    """一只用模板捏的团子（资源包角色用的那套画法），三个形态：戴蝴蝶结和睫毛的、
    什么都不戴的、戴项圈的。不登记到注册表里。"""
    from deskling.render.template import hat_anchor, make_draw, normalize_template

    t, _ = normalize_template({"colors": {"body_top": [255, 240, 244]}})
    t.decors["m"] = ("bow", "lashes")
    t.decors["f"] = ()
    t.decors["c"] = ("collar",)
    return Character(
        id="blob",
        name="团子",
        emoji="o",
        variants=(
            Variant("m", "蝴蝶结团子", t.palette),
            Variant("f", "光团子", t.palette),
            Variant("c", "项圈团子", t.palette),
        ),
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


@pytest.fixture(scope="module")
def blob():
    return blob_character()


@pytest.fixture(scope="module")
def bank(qapp):
    """所有登记的角色加上团子，整套帧渲染好。"""
    return SpriteBank.build(registered() + (blob_character(),))


def _casts():
    return [(ch.id, vid) for ch in registered() for vid in ch.variant_ids] + BLOB


def _character(cid, blob):
    return blob if cid == "blob" else get(cid)


# ---------------------------------------------------------------- 读像素的小工具
def _pixels(pixmap):
    """位图 → (ARGB32 的 QImage, 它的字节串)。每个像素四个字节：B, G, R, A。"""
    img = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    return img, bytes(img.constBits())[: img.sizeInBytes()]


def _draw(ch, vid, pose, accessory=None):
    """按一份姿态参数渲染一帧，返回字节串（拿来逐像素比）。"""
    return _pixels(render_frame(ch, vid, pose, accessory=accessory))[1]


def _ink(data):
    """不透明度的平均值（0~255），每 7 个像素抽 1 个。全透明的帧是 0。"""
    alpha = data[3::28]
    return sum(alpha) / len(alpha)


def _assert_clear_edges(img, data, what):
    """最外面两圈设备像素必须是透明的：贴边就是被画布裁掉了。"""
    row, n = img.bytesPerLine(), len(data)
    last = 4 * (img.width() - 1)
    inner = data[2 * row : n - 2 * row]
    rim = (
        data[3 : 2 * row : 4]  # 上面两行
        + data[n - 2 * row + 3 : n : 4]  # 下面两行
        + inner[3 : len(inner) : row]  # 左边两列
        + inner[7 : len(inner) : row]
        + inner[last + 3 : len(inner) : row]  # 右边两列
        + inner[last - 1 : len(inner) : row]
    )
    assert max(rim) < 8, what


def _hidden(plain, over, color):
    """``plain`` 里是这个颜色、到 ``over`` 里被别的东西盖住了的像素有几个。"""
    return sum(
        1 for a, b in zip(plain, over) for va, vb in zip(a, b) if va == color and vb != color
    )


def _sign_changes(values):
    """一串数里符号变了几次（0 跳过不算）。"""
    signs = [1 if v > 0 else -1 for v in values if v]
    return sum(1 for a, b in zip(signs, signs[1:]) if a != b)


def _changed_rows(a, b):
    """两张位图里不一样的行号（设备像素）。"""
    return [y for y, (ra, rb) in enumerate(zip(a, b)) if ra != rb]


def _face_window(cid, margin=4):
    """角色的脸那一块（test_render_poses 的 FACE_WINDOWS 四面再放宽几个画面像素：
    瞪大的眼睛比平时大一圈），换成画布上的设备像素范围。"""
    x0, y0, x1, y1 = FACE_WINDOWS[cid]
    return canvas_rect((x0 - margin, y0 - margin, x1 + margin, y1 + margin))


def _runs(flags):
    """一串真假值里，连着的真值分成几段。"""
    return sum(1 for a, b in zip([False] + list(flags), list(flags)) if b and not a)


def _extremes(state):
    """一个姿势里值得盯着看的几帧：第一帧、最后一帧，头最低、头转得最狠（两个方向）、
    耳朵甩得最开（两个方向）的那几帧。"""
    frames = POSES[state]
    picks = {0, len(frames) - 1}
    for key in ("head_dy", "head_rot", "ear"):
        values = [f.get(key, 0.0) for f in frames]
        picks.add(max(range(len(frames)), key=values.__getitem__))
        picks.add(min(range(len(frames)), key=values.__getitem__))
    return sorted(picks)


# ---------------------------------------------------------------- 姿态表
@pytest.mark.parametrize("state", LATEST)
def test_each_pose_has_the_frames_and_the_length_it_was_designed_with(state):
    frames = POSES[state]
    assert len(frames) == FRAMES[state]
    frame_ms = 1000.0 if state == "breathe" else ANIM_MS  # 深呼吸一帧一秒，别的都是 70 毫秒一帧
    assert abs(len(frames) * frame_ms - SECONDS[state] * 1000.0) <= 250.0
    for i, f in enumerate(frames):
        assert BASE_KEYS <= set(f) <= BASE_KEYS | OPTIONAL_KEYS, (state, i, sorted(f))
        if state in LYING:
            assert f["lying"] and f["lstyle"] == "stand", (state, i)  # 躺着做的
        else:
            assert not f["lying"] and f["lstyle"] == "stand", (state, i)  # 都是站着做的
        assert not {"reach", "gape"} & set(f), (state, i)  # 不伸爪子、不打哈欠
        if state not in PROPS:
            assert "prop" not in f, (state, i)  # 不拿道具（守旗那面小旗除外）
        assert -1.0 <= f.get("ear", 0.0) <= 1.0, (state, i)
        if "munch" in f:
            assert 0.0 < f["munch"] <= 1.0, (state, i)


def test_the_poses_that_came_before_are_untouched():
    assert pose_fingerprint(OLD_STATES) == OLD_POSE_FINGERPRINT
    assert pose_fingerprint(NEW) == EARLIER_POSE_FINGERPRINT


# ---------------------------------------------------------------- 每一帧都画得出来
def test_every_character_can_draw_every_frame_both_ways(bank):
    """每个角色、每个形态：五个姿势都渲染出设计的帧数，朝左朝右各一份，朝左的是朝右的
    镜像；没有一帧是空的，也没有一帧贴到画布边上。"""
    casts = _casts()
    assert len(bank) == len(casts) * len(
        STATES
    )  # 每个角色形态的每个状态都渲染了，没有悄悄退回成别的
    for cid, vid in casts:
        for state in LATEST:
            normal = bank.frames(cid, vid, state)
            flipped = bank.frames(cid, vid, state, flipped=True)
            assert len(normal) == len(flipped) == FRAMES[state], (cid, vid, state)
            for i, (pm, fl) in enumerate(zip(normal, flipped)):
                what = (cid, vid, state, i)
                for side, frame in (("n", pm), ("f", fl)):
                    img, data = _pixels(frame)
                    assert _ink(data) >= 12.0, (what, side, _ink(data))
                    _assert_clear_edges(img, data, (what, side))
                assert (
                    _pixels(fl)[1] == _pixels(pm.transformed(MIRROR, Qt.SmoothTransformation))[1]
                ), what


@pytest.mark.parametrize("cid,vid", MINE)
def test_frames_with_a_hat_or_a_scarf_stay_inside_the_canvas(qapp, blob, cid, vid):
    """头最低、转得最狠、耳朵甩得最开的几帧，戴上圣诞帽 / 红围巾再看一遍。"""
    from deskling.render.accessories import scarf_neck

    ch = _character(cid, blob)
    scarves = ["red_scarf"] if ch.hat_anchor and scarf_neck(*ch.hat_anchor) else []
    for state in LATEST:
        for i in _extremes(state):
            for accessory in [None, "santa_hat"] + scarves:
                for flipped in (False, True):
                    pm = render_frame(ch, vid, POSES[state][i], accessory=accessory)
                    if flipped:
                        pm = pm.transformed(MIRROR, Qt.SmoothTransformation)
                    what = (cid, vid, state, i, accessory, flipped)
                    img, data = _pixels(pm)
                    assert _ink(data) >= 12.0, what
                    _assert_clear_edges(img, data, what)


# ---------------------------------------------------------------- 两个新键
BEFORE = [  # 加这五个姿势之前就有的姿势里挑几帧
    ("idle", 0),
    ("walk", 3),
    ("sleep", 0),
    ("held", 1),
    ("dance", 2),
    ("blink", 0),
    ("stretch", 3),
    ("read", 0),
    ("nod", 2),
    ("hug", 1),
    ("yawn", 3),
    ("sweep", 2),
]


@pytest.mark.parametrize("cid,vid", MINE)
def test_ear_and_munch_set_to_zero_draw_exactly_the_same(qapp, blob, cid, vid):
    """ear = 0、munch = 0 和不带这两个键一模一样：老姿势（不带键）所以不受影响，
    新姿势的首尾帧（不带键的）和带着键取 0 的也接得上。"""
    ch = _character(cid, blob)
    picks = BEFORE + [(s, i) for s in LATEST for i in _extremes(s)]
    for state, i in picks:
        for accessory in (None, "santa_hat", "red_scarf"):
            pose = POSES[state][i]
            bare = {k: v for k, v in pose.items() if k not in ("ear", "munch")}
            plain = _draw(ch, vid, bare, accessory)
            assert _draw(ch, vid, dict(bare, ear=0.0), accessory) == plain, (cid, vid, state, i)
            assert _draw(ch, vid, dict(bare, munch=0.0), accessory) == plain, (cid, vid, state, i)
            zero = _draw(ch, vid, dict(pose, ear=0.0, munch=0.0), accessory)
            assert zero == plain, (cid, vid, state, i, accessory)


@pytest.mark.parametrize("cid,vid", MINE)
def test_ear_and_munch_really_move_something(qapp, blob, cid, vid):
    """带了 ear 的帧去掉 ear 画出来不一样（耳朵真的在动）；带了 munch 的帧去掉 munch
    也不一样（嘴真的在动）。"""
    ch = _character(cid, blob)
    for key in ("ear", "munch"):
        used = [(s, i) for s in LATEST for i, f in enumerate(POSES[s]) if f.get(key)]
        assert len(used) >= 6, key
        for state, i in used:
            pose = dict(POSES[state][i])
            with_key = _draw(ch, vid, pose)
            del pose[key]
            assert _draw(ch, vid, pose) != with_key, (cid, vid, state, i, key)


# ---------------------------------------------------------------- 侧耳听
def test_listening_tilts_the_head_and_blinks_once():
    frames = POSES["listen"]
    eyes = [f["eye"] for f in frames]
    assert set(eyes) == {"wide", "closed"} and eyes[0] == eyes[-1] == "wide"
    shut = [i for i, e in enumerate(eyes) if e == "closed"]
    assert len(shut) == 2 and shut[1] == shut[0] + 1, shut  # 中途眨一次眼：连着两帧
    assert 2 < shut[0] < len(frames) - 3, shut
    tilts = [f["head_rot"] for f in frames]
    assert max(tilts) >= 10.0 and min(tilts) == 0.0
    assert all(0.0 <= f["head_rot"] <= max(tilts) for f in frames)  # 只往一侧歪
    assert all(f["head_dy"] <= 0.0 for f in frames)  # 略微抬起来，不往下点
    assert all(f["rot"] == 0.0 and abs(f["dy"]) <= 0.8 for f in frames)  # 身子几乎不动
    assert frames[0]["head_rot"] == frames[-1]["head_rot"] == 0.0


@pytest.mark.parametrize("cid,vid", CAT_DUCK)
def test_the_first_listening_frame_only_differs_in_the_eyes(qapp, cid, vid):
    """还没歪头的第一帧：和发呆的第一帧比，只有眼睛变了（瞪大了），差异全在脸的范围里。"""
    x0, y0, x1, y1 = _face_window(cid)
    idle = rows(render(cid, vid, "idle", 0))
    first = rows(render(cid, vid, "listen", 0))
    assert [r[x0:x1] for r in first[y0:y1]] != [r[x0:x1] for r in idle[y0:y1]]
    assert [r[:x0] + r[x1:] for r in first] == [r[:x0] + r[x1:] for r in idle]


# ---------------------------------------------------------------- 抖耳朵
def test_ear_wiggle_only_wiggles_the_ears():
    still = dict(POSES["blink"][0], eye="open")  # 和发呆第一帧一样的站姿
    ears = []
    for f in POSES["ear_wiggle"]:
        rest = {k: v for k, v in f.items() if k != "ear"}
        assert rest == still  # 眼睛、嘴、身子、腿都不动，只有 ear 在变
        ears.append(f["ear"])
    assert ears[0] == 0.0 and ears[-1] == 0.0
    assert max(ears) == 1.0 and min(ears) < 0.0
    assert _sign_changes([e for e in ears[1:-1] if e]) >= 2  # 来回抖


@pytest.mark.parametrize("cid,vid", CAT_DUCK)
def test_ear_wiggle_only_changes_what_is_above_the_eyes(qapp, cid, vid):
    """变化的像素全在眼睛上面：耳朵（呆毛）动，脸和身子一个像素都没变。眼睛在哪儿
    用「发呆和眨眼差在哪些行」量出来，不写死。"""
    base = rows(render(cid, vid, "ear_wiggle", 0))
    assert base == rows(render(cid, vid, "idle", 0))  # 头一帧就是发呆的样子
    eye_rows = _changed_rows(base, rows(render(cid, vid, "blink", 0)))
    for i in (1, 2, 3, 4):
        changed = _changed_rows(base, rows(render(cid, vid, "ear_wiggle", i)))
        assert changed and max(changed) + 2 * SCALE <= min(eye_rows), (cid, vid, i)


# ---------------------------------------------------------------- 叼东西
def test_fetching_dips_to_the_ground_nudges_twice_and_comes_back():
    frames = POSES["fetch"]
    drops = [f["head_dy"] for f in frames]
    assert drops[0] == 0.0 and drops[-3:] == [0.0, 0.0, 0.0]
    assert max(drops) >= 24.0 and 4 <= drops.index(max(drops)) <= len(drops) - 4  # 低头有个过程
    assert sum(1 for d in drops if d >= 24.0) >= 8  # 在地上待够一会儿
    assert all(f["head_rot"] >= 0.0 and f["gaze"] == (0.0, 1.0) for f in frames)  # 前倾、眼睛看地上
    munching = [i for i, f in enumerate(frames) if "munch" in f]
    assert len(munching) >= 6 and max(frames[i]["munch"] for i in munching) >= 0.8
    assert all(drops[i] >= 24.0 for i in munching)  # 嘴一张一合都是在地上拱
    assert _runs([f.get("munch", 0.0) > 0.0 for f in frames]) == 2  # 拱两下
    assert all("ear" not in f for f in frames)
    for i in (0, len(frames) - 1):  # 首尾是自然的站姿（取模循环、停在末帧都说得通）
        rest = {
            k: v
            for k, v in frames[i].items()
            if k != "gaze" and not (k in ("head_dy", "head_rot") and v == 0.0)
        }
        assert rest == POSES["idle"][0]


@pytest.mark.parametrize("cid,vid", CAT_DUCK)
@pytest.mark.parametrize("state,i", [("fetch", 6), ("fetch", 10), ("eat", 3)])
def test_the_mouth_reaches_the_ground(qapp, cid, vid, state, i):
    """低下去之后，身前贴着地面的那块地方多了发呆时没有的实心像素：嘴（喙）到地上去了。
    叼东西先低下去（嘴已经探到地面上头），往下拱那一下和吃东西咬的那一口碰到地上。"""
    floor = canvas_rect(FLOOR_FRONT)
    idle = rows(render(cid, vid, "idle", 0))
    filled = newly_filled(rows(render(cid, vid, state, i)), idle, floor)
    least = 1 if (state, i) == ("fetch", 6) else 200
    assert filled >= least, (cid, vid, state, i, filled)


# ---------------------------------------------------------------- 吃东西
def test_eating_bites_then_chews_then_smiles():
    frames = POSES["eat"]
    drops = [f["head_dy"] for f in frames]
    munch = [f.get("munch", 0.0) for f in frames]
    assert drops[0] == 0.0 and max(drops) >= 20.0 and drops.index(max(drops)) <= 5  # 先低头咬一口
    assert any(drops[i] >= 20.0 and munch[i] >= 0.8 for i in range(len(frames)))
    # 抬起头嚼：头只低一点点（和点头差不多），嘴一张一合三四下
    chewing = [i for i in range(len(frames)) if munch[i] >= 0.8 and 0.0 < drops[i] < 5.0]
    assert 3 <= len(chewing) <= 4, chewing
    assert all(munch[i - 1] < 0.3 for i in chewing)  # 每一下都是合上再张开
    # 嚼完了：眯起眼笑，头回到原样（头两三帧还在慢慢回正），一直保持到最后一帧
    happy = [i for i, f in enumerate(frames) if f["eye"] == "happy"]
    assert happy and happy == list(range(happy[0], len(frames)))
    assert len(happy) >= 6 and happy[0] > max(chewing)
    assert all(
        frames[i]["mouth"] == "smile" and frames[i]["head_dy"] <= 2.5 and "munch" not in frames[i]
        for i in happy
    )
    assert frames[-1]["head_dy"] == 0.0 and frames[-1]["head_rot"] == 0.0
    assert all(f["eye"] == "open" and f["mouth"] == "n" for f in frames[: happy[0]])
    assert all(f["gaze"] == (0.0, 1.0) for f in frames)  # 眼睛一直看着地上 / 嘴里的东西
    rots = [f["rot"] for f in frames]
    assert max(rots) >= 4.0 and rots[0] == 0.0 and rots[-1] == 0.0  # 咬的时候身子往前伏低


@pytest.mark.parametrize("cid,vid", CAT_DUCK)
def test_the_satisfied_face_after_eating_is_not_the_idle_face(qapp, cid, vid):
    """嚼完的那张脸（眯眼笑）和发呆不一样，没白做。"""
    last = render(cid, vid, "eat", len(POSES["eat"]) - 1)
    assert last.toImage() != render(cid, vid, "idle", 0).toImage()


# ---------------------------------------------------------------- 摇头
def test_shaking_is_a_playful_no():
    frames = POSES["shake"]
    assert all(f["eye"] == "open" and f["mouth"] == "flat" for f in frames)  # 嘴闭着，眼睛照常
    assert all("munch" not in f and "gaze" not in f and "head_dy" not in f for f in frames)
    tilts = [f["head_rot"] for f in frames]
    assert max(tilts) >= 8.0 and min(tilts) <= -8.0
    assert tilts[0] == 0.0 and tilts[-2:] == [0.0, 0.0]
    assert _sign_changes(tilts) >= 4  # 左右摆了两个来回
    assert all(f["ear"] * 10.0 == pytest.approx(f["head_rot"]) for f in frames)  # 耳朵被带着甩
    rots = [f["rot"] for f in frames]
    assert min(rots) < 0.0 < max(rots)  # 身子也跟着晃：侧着嘴的鸭、没有头的团子光靠转头看不出左右


@pytest.mark.parametrize("cid,vid", MINE)
def test_a_flat_mouth_is_not_the_characters_own_mouth(qapp, blob, cid, vid):
    """闭成一条线的嘴和自己原来的嘴型画出来不一样，看得出是「不要」。"""
    ch = _character(cid, blob)
    for i in (3, 5, 7):
        assert _draw(ch, vid, dict(POSES["shake"][i], mouth="n")) != _draw(
            ch, vid, POSES["shake"][i]
        )


# ---------------------------------------------------------------- 配饰跟着头动
@pytest.mark.parametrize("state,i", [("fetch", 6), ("eat", 3)])
def test_santa_hat_goes_all_the_way_down_with_the_head(qapp, state, i):
    for ch in registered():
        if ch.hat_anchor is None or ch.head_pivot is None:
            continue
        for vid in ch.variant_ids:
            idle = centroid(rows(render(ch.id, vid, "idle", 0, accessory="santa_hat")), HAT_RED)
            low = centroid(rows(render(ch.id, vid, state, i, accessory="santa_hat")), HAT_RED)
            assert low[1] - idle[1] >= 20.0 * SCALE, (ch.id, vid, state)


def test_the_scarf_only_follows_a_head_that_really_drops():
    """头低不过 SCARF_FOLLOW_FROM 的姿势（老姿势、更早那批小动作、侧耳听、摇头、抖耳朵）
    围巾一动不动——这些姿势的参数里头最多低这么多，compose 才敢按这个数定死区。"""
    from deskling.render.compose import SCARF_FOLLOW_FROM

    for state in OLD_STATES + NEW + ("listen", "shake", "ear_wiggle", "guard"):
        assert max(f.get("head_dy", 0.0) for f in POSES[state]) <= SCARF_FOLLOW_FROM, state
    for state in ("fetch", "eat"):
        assert max(f["head_dy"] for f in POSES[state]) >= 20.0, state


def test_the_scarf_follows_the_head_down_without_burying_the_face(qapp, monkeypatch):
    """头低到地上时围巾跟着下去（自己往下挪了二十来像素），眼睛没被盖住。要是围巾钉在原地
    （把 _with_scarf 换成什么都不做），带子就横在脸上。头只是转一转、抬一抬的姿势，
    围巾和不跟的时候一模一样。"""
    from deskling.render import compose

    follow = compose._with_scarf

    def stay(p, character, pose):
        return None

    def stuck_and_wearing(cid, vid, state, i):
        wearing = rows(render(cid, vid, state, i, accessory="red_scarf"))
        monkeypatch.setattr(compose, "_with_scarf", stay)
        stuck = rows(render(cid, vid, state, i, accessory="red_scarf"))
        monkeypatch.setattr(compose, "_with_scarf", follow)
        return stuck, wearing

    for ch in registered():
        if ch.hat_anchor is None or scarf_neck(*ch.hat_anchor) is None:
            continue
        for vid in ch.variant_ids:
            mine = (ch.id, vid) in CAT_DUCK
            dark = rgba(ch.variant(vid).palette["eye"])
            rest = centroid(rows(render(ch.id, vid, "idle", 0, accessory="red_scarf")), HAT_RED)
            for state, i in (("fetch", 6), ("fetch", 10), ("eat", 3)):
                what = (ch.id, vid, state)
                plain = rows(render(ch.id, vid, state, i))
                stuck, wearing = stuck_and_wearing(ch.id, vid, state, i)
                buried = _hidden(plain, wearing, dark)
                assert buried <= 40, (what, buried)
                moved = centroid(wearing, HAT_RED)
                assert moved[1] - rest[1] >= 12.0 * SCALE, (what, moved, rest)
                assert stuck != wearing, what
                if mine and (state, i) == ("fetch", 6):
                    buried = _hidden(plain, stuck, dark)
                    assert buried >= 40, (what, buried)  # 不跟头：带子横在脸上
            for state, i in (("listen", 5), ("shake", 3), ("nod", 2)):
                stuck, wearing = stuck_and_wearing(ch.id, vid, state, i)
                assert stuck == wearing, (ch.id, vid, state)


def _about(pivot, drop, tilt):
    """绕 ``pivot`` 转 ``tilt`` 度、下沉 ``drop`` 像素的变换（和 _with_head 做的一样）。"""
    t = QTransform()
    px, py = pivot
    t.translate(px, py + drop)
    t.rotate(tilt)
    t.translate(-px, -py)
    return t


def test_the_scarf_stops_following_before_it_reaches_the_floor(qapp):
    """头低过 SCARF_DROP_MAX 之后围巾不再往下跟（再低带子就压到地上、贴着画布底边被裁平），
    前倾照旧跟着头走。头没低过这个数时和头做同一个变换。"""
    from deskling.render.compose import SCARF_DROP_MAX, SCARF_FOLLOW_FULL, _with_scarf

    pm = QPixmap(16, 16)
    pm.fill()
    p = QPainter(pm)
    for ch in registered():
        if ch.head_pivot is None:
            continue
        for tilt in (0.0, 38.0):
            got = {}
            for drop in (SCARF_FOLLOW_FULL, SCARF_DROP_MAX, SCARF_DROP_MAX + 6.0):
                p.save()
                _with_scarf(p, ch, {"head_dy": drop, "head_rot": tilt})
                got[drop] = QTransform(p.transform())
                p.restore()
            what = (ch.id, tilt)
            assert got[SCARF_FOLLOW_FULL] == _about(ch.head_pivot, SCARF_FOLLOW_FULL, tilt), what
            assert got[SCARF_DROP_MAX] == _about(ch.head_pivot, SCARF_DROP_MAX, tilt), what
            assert got[SCARF_DROP_MAX + 6.0] == got[SCARF_DROP_MAX], what
    p.end()


# ---------------------------------------------------------------- 守旗
def test_guarding_plants_a_little_flag_in_front(qapp):
    """守旗：站着的姿势，身前地上插着一面小旗；眼睛望着屏幕那边，身子不转——
    旗子插在地上，不能跟着身子歪。发呆时没有旗。"""
    from deskling.render.compose import FLAG_CLOTH

    frames = POSES["guard"]
    assert all(
        f["prop"] == "flag" and f["lstyle"] == "stand" and f["rot"] == 0.0 for f in frames
    ), "守旗是站着的姿势，旗子插在地上"
    assert all(f["eye"] == "open" and f["gaze"] == (0.0, -0.5) for f in frames), "望着屏幕那边"
    cloth = rgba(FLAG_CLOTH)
    region = canvas_rect((95, 55, 155, 100))  # 旗子立着的那一带
    for cid in ("cat", "duck", "penguin"):
        assert count_in(rows(render(cid, "m", "idle", 0)), cloth, region) == 0, "发呆时没有旗"
        for i in range(len(frames)):
            assert count_in(rows(render(cid, "m", "guard", i)), cloth, region) >= 40, (cid, i)


# ---------------------------------------------------------------- 对照图
def test_the_contact_sheet_lists_the_new_poses(qapp):
    class FakeBank:
        def frames(self, cid, vid, state, flipped=False, accessory=None, accessories=None):
            return [QPixmap(4, 4)] * len(POSES[state])

        def gaze_frame(self, *args, **kwargs):
            return None

    labels = [label for label, _ in sheet_cells(FakeBank())]
    for ch in registered():
        for vid in ch.variant_ids:
            for state in LATEST:
                assert f"{ch.id}:{vid} {state} #0" in labels
    # 戴着围巾要看的新姿势关键帧：头低到地上、歪到最狠、嚼、甩到一边
    for state in ("listen", "fetch", "eat", "shake"):
        assert state in {s for s, _ in SCARF_CHECKS}, state
    for state, i in SCARF_CHECKS + OUTFIT_CHECKS:
        assert i < len(POSES[state]), (state, i)  # 下标越了界，对照图会一声不响地跳过这一格
        for ch in registered():
            if ch.hat_anchor and scarf_neck(*ch.hat_anchor) is not None:
                first = ch.variant_ids[0]
                assert f"{ch.id}:{first} {state} #{i} +red_scarf" in labels, (ch.id, state, i)


# ---------------------------------------------------------------- 开销
def test_print_what_a_frame_costs(qapp):
    """只打印、不断言：从精灵图缓存里取一帧（抖耳朵的第二帧）100 次，和现画 100 张
    没缓存过的眼神帧，各自平均几毫秒。平时跑测试看不到输出，要看数字：

        pytest -s tests/test_render_new_poses.py -k cost
    """
    bank = SpriteBank.build([get("cat")])
    bank.frames("cat", "m", "ear_wiggle")  # 先取一次，之后都是命中缓存
    started = time.perf_counter()
    for _ in range(100):
        bank.frames("cat", "m", "ear_wiggle")[1]
    hit = (time.perf_counter() - started) * 10.0
    started = time.perf_counter()
    frame = None
    for i in range(100):  # 每次眼神都不一样：缓存里没有，只能现画
        frame = bank.gaze_frame("cat", "m", "idle", 0, False, (0.001 * i + 0.0005, 0.25))
    miss = (time.perf_counter() - started) * 10.0
    assert frame is not None
    print(
        f"\n渲染开销（{SCALE} 倍图，猫）：命中缓存取一帧平均 {hit:.4f} 毫秒，"
        f"没缓存过的眼神帧现画平均 {miss:.3f} 毫秒"
    )
