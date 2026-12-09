"""造型模板的新部件：尖耳朵、大尾巴、口鼻（资源包里的 ``template`` 写了才画）。

守四件事：

- 写法：默认没有，写了才画；键名写错、数越界时红字里说什么；
- 不贴边：耳朵尖、尾巴在姿态表最闹的那几帧也不戳出画布。尾巴留的余量是照姿态表算的，
  姿态表里的数一变大，这里先红；
- 口鼻不盖住身子的描边；
- 帽子和托盘头像跟着耳朵走；
- 脸往下沉（叼东西、吃东西）时眼睛不钻到红围巾的带子底下。

像素断言和 tests/test_render_poses.py 一个路数：不存黄金快照，只断言「在画布里」这种
换台机器也不会变的事——最外面两圈像素是透明的，就说明没被画布裁掉。
"""

import json
import re
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from deskling import packs
from deskling.characters import accessories as registry
from deskling.characters import base
from deskling.characters.base import Character, Lines, Variant
from deskling.layout import ART_DX, ART_DY, SH, SW
from deskling.render import accessories as painting
from deskling.render import template
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE, render_frame

ROOT = Path(__file__).resolve().parents[1]
TUTORIAL = ROOT / "docs" / "MAKE_CHARACTER.md"

CLEAR = 8  # 最外面两圈的不透明度到了这个数就算画了东西（同 tests/test_render_poses.py）
INKED = bytes(8 * [0] + 248 * [1])  # 不透明度查表：到了 CLEAR 记 1

BIG_EARS = {"h": 26, "w": 13, "tilt": 50, "dx": 0.9}
FAT_TAIL = {"len": 60, "w": 18, "lift": 45, "curl": 1}
FOX = {
    "ears": {"dx": 0.6, "h": 16, "w": 7.5, "tilt": 20, "shift": 0.1},
    "tail": {"len": 36, "w": 12, "lift": 15, "curl": 0.6, "tip": 0.25},
    "snout": {"w": 9, "h": 6.6},
}
EVERYTHING = dict(FOX, ears=BIG_EARS, tail=FAT_TAIL, snout={"w": 16, "h": 9})
BODIES = {
    "default": {"rx": 36, "ry": 27, "cy": 70},
    "fox": {"rx": 34, "ry": 26, "cy": 71},
    "pebble": {"rx": 45, "ry": 24, "cy": 76},
    "small": {"rx": 18, "ry": 14, "cy": 86},
    "wide_low": {"rx": 48, "ry": 26, "cy": 74},
}
TAILS = {
    "长": {"len": 60},
    "长而上翘": {"len": 60, "lift": 85, "curl": 0},
    "又长又粗": {"len": 60, "w": 18, "lift": 85, "curl": 1},
    "又长又粗还平": {"len": 60, "w": 18, "lift": 0, "curl": 0},
    "又长又粗还卷": {"len": 60, "w": 18, "lift": 45, "curl": 1},
    "又长又细": {"len": 60, "w": 3, "lift": 10, "curl": 0},
}
EARS = {
    "大": BIG_EARS,
    "又高又窄": {"h": 26, "w": 3, "tilt": -10},
    "合拢": {"h": 26, "w": 13, "tilt": 0, "dx": 0.2},
}
LINES = {
    "greeting": "啾",
    "idle": ["啾"],
    "land": ["啾"],
    "sleep": ["Zzz…"],
    "wake": ["啾"],
    "owner_back": ["啾"],
}
TRIM = 0xFF000000 | painting.HAT_TRIM.rgb()  # 圣诞帽那圈白帽檐


# ---------------------------------------------------------------- 小工具
def _character(t: template.Template, character_id: str = "parts") -> Character:
    return Character(
        id=character_id,
        name="团子",
        emoji="o",
        variants=(Variant("m", "团子", dict(t.palette)),),
        draw=template.make_draw(t),
        lines=Lines(greeting="啾"),
        hat_anchor=template.hat_anchor(t),
    )


def _made(spec, character_id: str = "parts") -> Character:
    """按 template 捏一只团子（不登记到注册表）：身子、部件都听 ``spec`` 的。"""
    t, notes = template.normalize_template(spec)
    assert not notes, notes
    return _character(t, character_id)


def _frame(character, pose, accessories=None, dpr=SCALE):
    return render_frame(character, "m", dict(pose), dpr=dpr, accessories=accessories)


def _alpha(frame):
    """一帧每个设备像素的不透明度，按行摊平的一串字节；外加每行几个像素。"""
    img = frame.toImage().convertToFormat(QImage.Format_ARGB32)
    w, bpr = img.width(), img.bytesPerLine()
    data = bytes(img.constBits())
    rows = [data[y * bpr + 3 : y * bpr + w * 4 : 4] for y in range(img.height())]
    return b"".join(rows), w


def _inked(alpha) -> int:
    """画了东西的像素数。"""
    return alpha.translate(INKED).count(1)


def _edge_alpha(alpha, width) -> int:
    """最外面两圈像素里最大的不透明度。没被画布裁掉的话小于 CLEAR。"""
    ring = 2  # 最外面两圈设备像素，和 test_render_poses 的贴边判定是同一个标准
    across = max(alpha[: ring * width] + alpha[-ring * width :])
    down = max(max(alpha[offset::width]) for offset in (0, 1, width - 2, width - 1))
    return max(across, down)


def _values(frame):
    """一帧每个设备像素的颜色值（0xAARRGGBB），按行摊平的列表；外加每行几个像素。"""
    img = frame.toImage().convertToFormat(QImage.Format_ARGB32)
    return memoryview(bytes(img.constBits())).cast("I").tolist(), img.width()


def _install(home, spec) -> Character:
    """把 ``spec`` 当成一只角色，走正路装进一个临时主目录的包里。"""
    root = home / "packs" / "parts"
    (root / "characters").mkdir(parents=True)
    manifest = {"schema_version": 1, "id": "parts", "name": "部件"}
    (root / "pack.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    character = {"name": "部件", "template": spec, "lines": {"zh": LINES}}
    path = root / "characters" / "parts.json"
    path.write_text(json.dumps(character, ensure_ascii=False), encoding="utf-8")
    assert packs.apply(home, ["parts"]) == ()
    return base.get("parts")


# ---------------------------------------------------------------- 写法
def test_the_new_parts_are_off_until_the_file_asks_for_them():
    bare, notes = template.normalize_template({})
    assert not notes
    for part in template.OPTIONAL_PARTS:
        assert bare.params[f"show_{part}"] == 0.0

    asked, notes = template.normalize_template(dict.fromkeys(template.OPTIONAL_PARTS, True))
    assert not notes
    for part in template.OPTIONAL_PARTS:
        assert asked.params[f"show_{part}"] == 1.0
        for name, (default, _lo, _hi) in template.PARAM_RANGES.items():
            if name.startswith(part + "_"):
                assert asked.params[name] == default, name

    # 组里写了数就要；明写了 show 就听 show 的；空组、写坏的组都当没写，不报错
    on, notes = template.normalize_template({"tail": {"len": 40}})
    assert on.params["show_tail"] == 1.0 and not notes
    off, notes = template.normalize_template({"tail": {"show": False, "len": 40}})
    assert off.params["show_tail"] == 0.0 and not notes
    for broken in ({"tail": {}}, {"tail": "big"}, {"tail": [1, 2]}):
        t, notes = template.normalize_template(broken)
        assert t.params["show_tail"] == 0.0 and not notes, broken
    only_ears, _ = template.normalize_template({"ears": {"h": 20}})
    assert [only_ears.params[f"show_{part}"] for part in template.OPTIONAL_PARTS] == [1.0, 0.0, 0.0]


def test_mistakes_are_spelled_out_and_clamped():
    """包作者看不到代码，只能看红字：键名写错、数越界、不是数字，各说各的。"""
    t, notes = template.normalize_template({"tail": {"len": 40, "w": 99, "thik": 5}})
    assert notes == (
        "template.tail 里不认识的键已忽略: thik",
        "template.tail.w = 99 超出范围，已夹到 18（3 ~ 18）",
    )
    assert (t.params["tail_len"], t.params["tail_w"]) == (40.0, 18.0)

    t, notes = template.normalize_template({"ears": {"h": "tall"}})
    assert notes == ("template.ears.h 不是数字，已用默认值 16",)
    assert t.params["ear_h"] == 16.0

    _, notes = template.normalize_template({"whiskers": True, "colors": {"ear_inside": [1, 2, 3]}})
    assert notes == (
        "template 里不认识的键已忽略: whiskers",
        "colors 里不认识的键已忽略: ear_inside",
    )


def test_keys_may_be_written_with_or_without_the_group_name():
    short, notes = template.normalize_template({"tail": {"len": 40}, "ears": {"h": 20}})
    assert not notes
    prefixed, notes = template.normalize_template({"tail": {"tail_len": 40}, "ears": {"ear_h": 20}})
    assert not notes
    assert short.params == prefixed.params


def test_colours_of_the_new_parts():
    t, notes = template.normalize_template(
        {"colors": {"ear_in": [1, 2, 3], "tail_tip": [4, 5, 6], "nose": [7, 8, 9]}}
    )
    assert not notes
    assert (t.palette["ear_in"], t.palette["tail_tip"], t.palette["nose"]) == (
        (1, 2, 3),
        (4, 5, 6),
        (7, 8, 9),
    )
    assert {"ear_in", "tail_tip", "nose"} <= set(template.PALETTE_KEYS)
    assert set(template.PALETTE_KEYS) == set(template.DEFAULT_PALETTE)


def test_pose_table_stays_inside_the_margins_the_tail_is_sized_for():
    """尾巴留多大余量是照姿态表算的（render/template.py 顶上那几个常量）：身子最多转多少、
    往下沉多少、拉长多少，尾巴最多摇多少。姿态表里的数过了线，长尾巴在跳舞那一帧就可能
    戳出画面——要改姿态表，先把余量改大。"""
    frames = [frame for state in STATES for frame in POSES[state]]
    assert max(abs(frame.get("rot", 0.0)) for frame in frames) <= template.BODY_TURN_MARGIN_DEG
    biggest = max(abs(frame.get("tail", 0.0)) for frame in frames)
    assert biggest * template.TAIL_WAG_DEG <= template.TAIL_WAG_MARGIN_DEG
    assert max(frame.get("dy", 0.0) for frame in frames) <= template.BODY_SINK
    assert max(frame.get("br", 1.0) for frame in frames) <= template.BODY_BREATH
    assert min(frame.get("br", 1.0) for frame in frames) >= 1.0 / template.BODY_BREATH


# ---------------------------------------------------------------- 戴在哪儿
def test_hat_and_face_sit_between_the_ears(qapp):
    """有耳朵的脸落在两只耳朵的正中间，帽子也戴在那儿；没有耳朵的还是偏右一点，像朝右看。"""
    right, _ = template.normalize_template({"ears": {"shift": 0.3}})
    left, _ = template.normalize_template({"ears": {"shift": -0.3}})
    bare, _ = template.normalize_template({})
    assert template.hat_anchor(right) == pytest.approx((62.0 + 36.0 * 0.3, 43.0))
    assert template.hat_anchor(bare) == pytest.approx((62.0 + 36.0 * template.FACE_SHIFT, 43.0))

    def brim_centre(t):
        """帽檐（圣诞帽那圈白边）的中心离画面左边多远。"""
        flat, width = _values(_frame(_character(t), POSES["idle"][0], ["santa_hat"]))
        found = [i % width for i, value in enumerate(flat) if value == TRIM]
        assert len(found) > 200, len(found)
        return sum(found) / len(found) / SCALE

    assert brim_centre(right) - brim_centre(left) == pytest.approx(36.0 * 0.6, abs=1.0)
    assert brim_centre(right) - brim_centre(bare) == pytest.approx(
        36.0 * (0.3 - template.FACE_SHIFT), abs=1.0
    )


def test_snout_never_paints_over_the_body_outline(qapp):
    """身子窄、口鼻写得大的时候口鼻会伸到身子轮廓外面：得按身子的轮廓裁住，连描边的
    里那一半也不能盖——盖了轮廓线就细了一圈。"""
    narrow = {"body": {"rx": 18, "ry": 27, "cy": 70}}
    before, _ = _values(_frame(_made(narrow), POSES["idle"][0], dpr=4))
    after, width = _values(
        _frame(_made(dict(narrow, snout={"w": 16, "h": 9})), POSES["idle"][0], dpr=4)
    )
    changed = [i for i, (old, new) in enumerate(zip(before, after)) if old != new]
    assert len(changed) > 600, len(changed)  # 口鼻真画上了
    # 口鼻只许改身子描边里头的像素。抗锯齿：裁剪线上的像素中心可以落在裁剪线外不到一个像素
    inset = template.BODY_PEN / 2.0 + 0.5  # 裁剪线离身子轮廓多远
    for i in changed:
        px, py = (i % width + 0.5) / 4.0 - ART_DX, (i // width + 0.5) / 4.0 - ART_DY
        inside = ((px - 62.0) / (18.0 - inset + 1.0)) ** 2 + (
            (py - 70.0) / (27.0 - inset + 1.0)
        ) ** 2
        assert inside <= 1.0, (i % width, i // width)


CROPS = [
    ({}, True),
    (dict(FOX), True),
    ({"body": BODIES["pebble"]}, True),
    ({"body": BODIES["wide_low"], "ears": dict(BIG_EARS, dx=0.5, w=9)}, True),
    ({"body": BODIES["small"], "ears": dict(BIG_EARS, tilt=0)}, True),
    # 耳朵张得比画面还宽：裁框只能是矮的，但还在画布里
    ({"body": BODIES["wide_low"], "ears": BIG_EARS}, False),
]


@pytest.mark.parametrize(
    "spec, square",
    CROPS,
    ids=["团子", "小狐狸", "宽身子", "又宽又矮戴大耳朵", "小身子戴大耳朵", "耳朵比画面还宽"],
)
def test_tray_crop_stays_inside_the_canvas_and_starts_above_the_head(qapp, spec, square):
    """托盘头像的裁剪框：能方就方（图标是方的，裁框不方头像会缩得更小）、在画布里，
    耳朵尖和头顶都在框里，框里又不只是一点头。"""
    x, y, w, h = template.head_rect(template.normalize_template(spec)[0])
    assert (w == h) is square
    assert w >= 48 and h >= 48
    assert x >= 0 and x + w <= SW and y >= 0 and y + h <= SH
    alpha, width = _alpha(_frame(_made(spec), POSES["idle"][0]))
    inked = alpha.translate(INKED)
    left, right = x * SCALE, (x + w) * SCALE
    top, bottom = y * SCALE, (y + h) * SCALE

    def painted(row):
        return 1 in inked[row * width + left : row * width + right]

    assert not any(painted(row) for row in range(top))  # 框的上面已经没有画面
    rows = [row for row in range(top, bottom) if painted(row)]
    assert rows and rows[-1] - rows[0] >= h * SCALE // 2  # 框里不只是一点头


def test_loader_measures_the_scarf_and_bow_tie_for_a_template_character(home):
    """红围巾的带子、小领结的结落在哪儿是按这一身形算的，装包的时候由加载器登记；
    不登记的话渲染时按轮廓估，有耳朵尾巴的轮廓会估到脸上去。"""
    _install(home, FOX)
    t, _ = template.normalize_template(FOX)
    assert registry.find("red_scarf").fits["parts"].params == template.scarf_spec(t)
    bow = template.bow_spot(t)
    assert registry.find("bow_tie").fits["parts"].anchor == bow[:2]
    packs.restore_all()
    assert "parts" not in registry.find("red_scarf").fits
    assert "parts" not in registry.find("bow_tie").fits


def test_the_scarf_rule_of_thumb_in_the_tutorial_holds():
    """教程教了一条经验法则：``body.ry`` 减去 ``eyes.dy`` 不小于 28，嘴底下就挂得下红围巾的带子
    （挂得下的，围巾带子、领结落在嘴底下；挂不下的照旧估）。法则本身、举的三个例子
    （默认身形、小狐狸挂得下，小石头挂不下）都得和程序算的对得上。"""
    text = TUTORIAL.read_text(encoding="utf-8")
    rule = re.search(r"`body\.ry` 减去 `eyes\.dy` 不小于 (\d+)", text)
    assert rule, "教程里没写这条经验法则"
    enough = int(rule.group(1))
    for height in range(10, 41):  # 身子半高的整个取值范围
        for eye_dy in range(-8, 9):  # 眼睛高低的整个取值范围
            t, notes = template.normalize_template({"body": {"ry": height}, "eyes": {"dy": eye_dy}})
            assert not notes
            assert (template.neck_band(t) is not None) == (height - eye_dy >= enough), (
                height,
                eye_dy,
            )

    def shipped(pack, character_id):
        path = ROOT / pack / "characters" / f"{character_id}.json"
        return json.loads(path.read_text(encoding="utf-8"))["template"]

    examples = [
        {},
        shipped("src/deskling/resources/packs/fox", "fox"),
        shipped("examples/packs/pebble", "pebble"),
    ]
    written = re.findall(r"(\d+) 减 (−?\d+)", text)
    assert len(written) == 3, written
    for spec, (height, eye_dy) in zip(examples, written):
        t, _ = template.normalize_template(spec)
        assert (int(height), int(eye_dy.replace("−", "-"))) == (
            int(t.params["body_ry"]),
            int(t.params["eye_dy"]),
        ), spec
    assert [
        template.neck_band(template.normalize_template(spec)[0]) is not None for spec in examples
    ] == [
        True,
        True,
        False,
    ]
    both_fox_and_blob = re.search(r"都是 (\d+)", text)
    assert both_fox_and_blob and both_fox_and_blob.group(1) == str(27 - (-2))


EYE_INK = 0xFF000000 | (58 << 16) | (50 << 8) | 70  # 模板默认配色里眼睛的颜色
DEEPEST = [  # 叼东西、吃东西时脸沉得最深的那一帧
    (state, max(range(len(POSES[state])), key=lambda i: POSES[state][i].get("head_dy", 0.0)))
    for state in ("fetch", "eat")
]
# 脸底下放得下围巾带子的身形。放不下的（矮身子、脸靠下）带子是画的时候按轮廓估的，
# 不归这儿管
SCARVED = {
    name: body
    for name, body in BODIES.items()
    if template.scarf_spec(template.normalize_template({"body": body})[0]) is not None
}


def _eye_pixels(flat, width, t):
    """两只眼睛各自靠外的那一半（眼睛颜色的像素）。鼻头、嘴也是这个颜色画的，
    但都在脸的正当中，够不到眼睛靠外的那一半。"""
    marked = [i for i, v in enumerate(flat) if v == EYE_INK]
    columns = [i % width for i in marked]
    middle = (min(columns) + max(columns)) / 2.0
    inner = (t.params["eye_dx"] - t.params["eye_rx"] * 0.5) * SCALE
    return [i for i in marked if abs(i % width - middle) >= inner]


@pytest.mark.parametrize("body", SCARVED)
@pytest.mark.parametrize("parts", [{}, dict(FOX)], ids=["没有部件", "有耳朵尾巴口鼻"])
def test_a_dropping_face_keeps_its_eyes_above_the_scarf(home, qapp, body, parts):
    """不戴项圈的形态，脸往下沉（叼东西、吃东西）的时候红围巾的带子不跟着走：脸最多沉到
    眼睛底快碰到带子上沿的地方，眼睛一个像素不少。嘴这时候缩到带子后面，不管。"""
    spec = dict(body=SCARVED[body], mouth="dot", **parts)
    character = _install(home, spec)
    t, _ = template.normalize_template(spec)
    for state, index in DEEPEST:
        assert POSES[state][index]["head_dy"] > 20  # 这一帧脸本来要沉得很深
        pose = dict(POSES[state][index])
        plain, width = _values(_frame(character, pose))
        worn, _ = _values(_frame(character, pose, ["red_scarf"]))
        assert worn != plain, (body, state)  # 围巾确实围上了
        eyes = _eye_pixels(plain, width, t)
        assert len(eyes) >= 60, (body, state)  # 量到的是眼睛
        for i in eyes:
            assert worn[i] == plain[i], (body, state)  # 眼睛一个像素不少
        resting, _ = _values(_frame(character, dict(POSES["idle"][0])))
        assert (
            min(i // width for i in eyes)
            > min(i // width for i in _eye_pixels(resting, width, t)) + 4 * SCALE
        ), (body, state)  # 脸确实往下沉了


# ---------------------------------------------------------------- 不贴边
@pytest.mark.parametrize("body", ["fox", "pebble"])
@pytest.mark.parametrize("parts", [FOX, EVERYTHING], ids=["小狐狸", "三样都写到头"])
def test_every_frame_keeps_ears_and_tail_inside_the_canvas(home, qapp, body, parts):
    """姿态表的每一帧，戴上节日帽子和红围巾再画一遍：都不空白，最外面两圈是透明的。"""
    character = _install(home, dict(body=BODIES[body], **parts))
    for accessories in (None, ["santa_hat", "red_scarf"], ["bow_tie"], ["lantern"]):
        for state in STATES:
            for index, pose in enumerate(POSES[state]):
                if accessories and accessories != ["santa_hat", "red_scarf"] and index:
                    continue  # 小领结、小灯笼只看每个状态的第一帧
                at = (body, accessories, state, index)
                alpha, width = _alpha(_frame(character, pose, accessories))
                assert _inked(alpha) > 2000 * SCALE * SCALE, at
                assert _edge_alpha(alpha, width) < CLEAR, at


@pytest.mark.parametrize("body", BODIES)
@pytest.mark.parametrize(
    "parts",
    [dict(tail=tail) for tail in TAILS.values()]
    + [dict(ears=ears) for ears in EARS.values()]
    + [dict(ears=BIG_EARS, tail=FAT_TAIL)],
    ids=list(TAILS) + list(EARS) + ["耳朵尾巴都写到头"],
)
def test_the_widest_swing_keeps_the_tail_inside_the_canvas(qapp, body, parts):
    """尾巴够不着的地方是悄悄让过的（写太长缩短、太靠下往上挪），按摇到最开的那一帧算：
    身子往两边转到底、往下沉到底、拉长缩扁到头，尾巴摇到底——都是算尾巴时留的那几个余量。
    脚不画：这个姿势下脚自己就压到边了（没有耳朵尾巴的团子也这样，姿态表里没有这么狠的
    姿势），这里只量耳朵和尾巴。"""
    character = _made(dict(body=BODIES[body], feet=False, **parts))
    swing = template.TAIL_WAG_MARGIN_DEG / template.TAIL_WAG_DEG
    for tail in (-swing, swing):
        for rot in (-template.BODY_TURN_MARGIN_DEG, template.BODY_TURN_MARGIN_DEG):
            for br in (1.0 / template.BODY_BREATH, template.BODY_BREATH):
                pose = dict(POSES["idle"][0], tail=tail, rot=rot, dy=template.BODY_SINK, br=br)
                alpha, width = _alpha(_frame(character, pose))
                assert _edge_alpha(alpha, width) < CLEAR, (body, tail, rot, br)


def _leftmost_inked(character, pose):
    """最左边画了东西的那一列（画面坐标）。"""
    alpha, width = _alpha(_frame(character, pose))
    inked = alpha.translate(INKED)
    column = next(c for c in range(width) if 1 in inked[c::width])
    return (column + 0.5) / SCALE - ART_DX


def test_a_tail_that_reaches_too_far_is_shortened_still_a_tail(qapp):
    """写到头的尾巴（60 长、18 粗、平伸）根在 x=36，不缩的话尾巴尖伸到 −24，早出了画面
    （画面左边是 −19）。得缩短到刚好在画面里：摇到最开的那一帧，尾巴最左的一点落在
    留的那条线上，不多不少。缩完还得看得出来是条尾巴。"""
    flat_tail = TAILS["又长又粗还平"]
    flat = _made({"body": BODIES["default"], "tail": flat_tail})
    swing = template.TAIL_WAG_MARGIN_DEG / template.TAIL_WAG_DEG
    worst = min(
        _leftmost_inked(flat, dict(POSES["idle"][0], tail=tail, rot=rot))
        for tail in (-swing, swing)
        for rot in (-template.BODY_TURN_MARGIN_DEG, template.BODY_TURN_MARGIN_DEG)
    )
    assert template.TAIL_TIP_MIN_X - 0.5 <= worst <= template.TAIL_TIP_MIN_X + 2.0, worst
    stub = _made({"body": BODIES["default"], "tail": dict(flat_tail, len=12)})
    more, _ = _alpha(_frame(flat, POSES["idle"][0]))
    less, _ = _alpha(_frame(stub, POSES["idle"][0]))
    assert _inked(more) - _inked(less) > 300 * SCALE * SCALE
