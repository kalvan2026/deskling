"""配饰登记表、几件配饰同时戴、小灯笼，还有主人挑的那一身（sim.outfit / 存档）。

像素的断言都拿同一个进程里现渲的两张图比，不存黄金快照（换一台机器、换一个 Qt
版本，抗锯齿的边缘就会差几个像素）。「迁移前后一张不差」在这儿是把迁移前的
``draw_pet`` 原样抄一遍来钉的；整包精灵图迁移前后的逐像素对照另外在本地做过。
"""

from __future__ import annotations

import dataclasses
import math
import random
import time

import pytest
from conftest import Clock
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from test_render_poses import template_character

from deskling.behavior import festivals
from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.sim import PetSim
from deskling.characters import accessories as registry
from deskling.characters import base as characters_base
from deskling.characters import get, registered
from deskling.characters.accessories import (
    FOLLOW_HEAD,
    FOLLOW_NECK,
    FOLLOW_NONE,
    SLOT_BACK,
    SLOT_FACE,
    SLOT_HEAD,
    SLOT_NECK,
    Accessory,
    AccessoryError,
    Fit,
)
from deskling.core import events
from deskling.core.events import EventBus
from deskling.layout import ART_DX, ART_DY, GROUND, SH, SW
from deskling.render import accessories as painting
from deskling.render import compose
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE, render_frame
from deskling.state.store import PetState, StateStore

BUILTINS = ("santa_hat", "red_scarf", "lantern")
# 迁移前 render/accessories.py 里围巾的那张表：按头顶锚点查。原样抄在这儿
OLD_SCARVES = {
    (88.0, 15.0): (90.0, 44.0, 33.5, 31.7, 228.0, 84.0, 74.0, 72.5),  # 猫
    (90.0, 9.0): (92.0, 32.0, 24.5, 24.5, 205.0, 95.0, 72.5, 48.5),  # 鸭
}
# 迁移前三个角色登记的头顶
OLD_HAT_ANCHORS = {"cat": (88.0, 15.0), "duck": (90.0, 9.0), "penguin": (89.0, 14.0)}
# 挑着比一遍的状态：老姿势、新姿势、趴着的、叼东西低着头的都有
SOME_STATES = ("idle", "walk", "dance", "read", "fetch", "eat", "sleep")
# 一帧里怎么戴：帽子和围巾一起（顺带看几件同时戴），小灯笼单戴（它也占着头上的位置）
COMBOS = (("santa_hat", "red_scarf"), ("lantern",))
# 迁移前就这样、这次照旧不动的：鸭子的圣诞帽在跳舞、追着跑跳起来的那几帧贴着画布顶边
# （旧代码画出来一模一样）。现在改它只要在登记表里给鸭子的帽子写一条 Fit
OLD_CLIPPED = {
    ("duck", "m", "santa_hat", "dance"),
    ("duck", "f", "santa_hat", "dance"),
    ("duck", "m", "santa_hat", "chase"),
    ("duck", "f", "santa_hat", "chase"),
}


# ---------------------------------------------------------------- 渲一帧、读像素
def frame(character, variant, pose, accessories=None, dpr=SCALE, **both):
    """走 ``compose.draw_pet`` 渲一帧。精灵图缓存的 ``render_frame`` 只认一件，
    几件一起戴的在这儿渲；``both`` 里可以再给 ``accessory=``。"""
    pm = QPixmap(int(SW * dpr), int(SH * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(dpr, dpr)
    compose.draw_pet(p, character, dict(pose), variant, accessories=accessories, **both)
    p.end()
    return pm


def image(pm):
    """位图的像素。两张都比格式、尺寸和每一个像素；这边来的图都是同一条路画出来的，
    格式一样。"""
    return pm if isinstance(pm, QImage) else pm.toImage()


def left_facing(img):
    """朝左的那一帧：左右镜像（精灵图缓存就是这么翻的）。"""
    return img.flipped(Qt.Orientation.Horizontal)


def _bytes(img):
    return bytes(img.constBits()), img.bytesPerLine()


def edge_alpha(img):
    """最外面两圈设备像素里最大的 alpha：贴边就是被画布裁掉了。"""
    data, bpr = _bytes(img)
    w, last = img.width(), img.height() - 1
    picks = [y * bpr + x * 4 + 3 for y in (0, 1, last - 1, last) for x in range(w)]
    picks += [y * bpr + x * 4 + 3 for y in range(img.height()) for x in (0, 1, w - 2, w - 1)]
    return max(data[offset] for offset in picks)


def top_row(img):
    """最上面一行有不透明像素（alpha ≥ 128）的在设备像素第几行；整张都透明返回 None。"""
    data, bpr = _bytes(img)
    w = img.width()
    for y in range(img.height()):
        row = data[y * bpr : y * bpr + w * 4]
        if any(row[x] >= 128 for x in range(3, len(row), 4)):
            return y
    return None


def _box(img):
    """不透明像素（alpha ≥ 8）的包围盒 (x0, y0, x1, y1)，设备像素。整张透明返回 None。"""
    data, bpr = _bytes(img)
    w, h = img.width(), img.height()
    xs, ys = [], []
    for y in range(h):
        row = data[y * bpr : y * bpr + w * 4]
        for x in range(w):
            if row[x * 4 + 3] >= 8:
                xs.append(x)
                ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def legacy_frame(character, variant, pose, accessory):
    """迁移前的 ``draw_pet``，照原样抄的：配饰画在角色自己的那个变换里，落点就是
    角色登记的头顶；帽子跟着头动，围巾等头低过 4 像素才按比例跟一部分；围巾的尺寸
    按头顶查上面那张旧表，查不到就不戴。"""
    pm = QPixmap(int(SW * SCALE), int(SH * SCALE))
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(SCALE, SCALE)
    p.translate(ART_DX, ART_DY)
    lift = max(0.0, -pose["dy"])
    shadow = QColor(40, 34, 40)
    shadow.setAlpha(max(18, 46 - int(lift * 3)))
    compose.no_pen(p)
    p.setBrush(shadow)
    compose.ell(p, 62, GROUND + 3, 42 - lift * 0.6, 5.5)
    p.save()
    compose._body(p, pose)  # noqa: SLF001 - 迁移前是内联的同一个变换
    character.draw(p, pose, variant)
    prop = pose.get("prop")
    if prop:
        compose.draw_prop(p, prop, pose, character.variant(variant).palette)
    anchor = character.hat_anchor
    if accessory and anchor is not None and not pose["lying"]:
        drop = pose.get("head_dy", 0.0)
        tilt = pose.get("head_rot", 0.0)
        px, py = character.head_pivot
        if accessory == "santa_hat" and (drop or tilt):
            p.translate(px, py + drop)
            p.rotate(tilt)
            p.translate(-px, -py)
        elif accessory == "red_scarf" and drop > 4.0:
            k = min(1.0, (drop - 4.0) / (18.0 - 4.0))
            p.translate(px, py + min(drop, 24.0) * k)
            p.rotate(tilt * k)
            p.translate(-px, -py)
        if accessory == "red_scarf":
            painting.draw_red_scarf(p, anchor[0], anchor[1], OLD_SCARVES[anchor])
        else:
            painting.draw_accessory(p, accessory, anchor[0], anchor[1])
    p.restore()
    p.end()
    return pm


def _blank():
    """一只什么都画不出来的角色：连头顶都没登记。"""
    return characters_base.Character(
        id="blank",
        name="空白",
        emoji="o",
        variants=(characters_base.Variant("m", "白", {}),),
        draw=lambda p, pose, vid: None,
        lines=characters_base.Lines(greeting="…"),
    )


def _bare():
    """有身子的团子，可是连头顶都没登记。"""
    return dataclasses.replace(template_character(), id="bare", hat_anchor=None, head_pivot=None)


def _cast():
    """每个角色的头一个形态、资源包那种团子，再加一只连头顶都没登记的。"""
    return (
        [(ch, ch.variant_ids[0]) for ch in registered()]
        + [(template_character(), "m")]
        + [(_bare(), "m")]
    )


def _first_variants():
    return {ch.variant_ids[0] for ch in registered()}


def _stirred():
    """身子摇、头点、跳起来、歪着的几种姿态。"""
    idle = POSES["idle"][0]
    return (
        POSES["dance"][-1],
        POSES["walk"][-1],
        dict(idle, head_dy=9.0, head_rot=-12.0),
        dict(idle, rot=-12.0, dy=-6.0),
    )


def _moved(character, pose, mover):
    """``mover`` 把画笔挪了之后，画面上 (90, 44) 那个点（猫的头心）落在哪儿、转了多少度。"""
    pm = QPixmap(8, 8)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.save()
    mover(p, character, pose)
    m = p.transform()
    p.restore()
    p.end()
    where = m.map(QPointF(90.0, 44.0))
    angle = math.degrees(math.atan2(-m.m21(), m.m11()))
    return (round(where.x(), 4), round(where.y(), 4), round(angle, 4))


def _hat(accessory_id, z=1):
    return Accessory(id=accessory_id, slot=SLOT_HEAD, z=z, follow=FOLLOW_HEAD, zh="帽子", en="Hat")


@pytest.fixture
def party_hat():
    """再登记一顶帽子（头顶的位置上第二件，层级比圣诞帽低），画法借圣诞帽的。"""
    item = registry.register(
        Accessory(
            id="party_hat", slot=SLOT_HEAD, z=5, follow=FOLLOW_HEAD, zh="派对帽", en="Party hat"
        )
    )
    painting.register_painter("party_hat", painting.painter_for("santa_hat").draw)
    yield item
    registry.unregister("party_hat")
    painting._PAINTERS.pop("party_hat", None)


# ==================================================================== 登记表
def test_the_builtin_accessories_are_what_they_were_before():
    """节日那三件还是原来的样子：登记在最先，往后添的都排在它们后面。"""
    hat, scarf, lantern = (registry.find(name) for name in BUILTINS)
    assert registry.all()[:3] == (hat, scarf, lantern), "节日的那三件在登记表的最前头"
    assert [item.id for item in registry.wardrobe()][:2] == ["santa_hat", "red_scarf"], (
        "小灯笼不进衣柜"
    )
    assert (hat.slot, hat.z, hat.follow) == (SLOT_HEAD, 20, FOLLOW_HEAD)
    assert (scarf.slot, scarf.z, scarf.follow) == (SLOT_NECK, 10, FOLLOW_NECK)
    assert (lantern.slot, lantern.z, lantern.follow, lantern.festival_only) == (
        SLOT_HEAD,
        30,
        FOLLOW_NONE,
        True,
    )
    assert (hat.zh, hat.en, hat.name("en"), hat.name("zh")) == (
        "圣诞帽",
        "Santa hat",
        "Santa hat",
        "圣诞帽",
    )
    assert (scarf.zh, scarf.en) == ("红围巾", "Red scarf")
    assert (lantern.zh, lantern.en) == ("小灯笼", "Little lantern")
    assert not any(item.worn_lying for item in registry.all()), "趴着一律不戴"
    # 按位置归拢：位置按 head / face / neck / back 的先后来（跟登记的先后无关），组里保持给的先后
    assert [[item.id for item in group] for group in registry.by_slot().values()] == [
        ["santa_hat", "star_clip", "flower", "crown", "beret", "straw_hat"],
        ["glasses", "sunglasses"],
        ["red_scarf", "bow_tie", "hundred_badge"],
        ["backpack", "cape"],
    ]
    beret = registry.find("beret")
    assert registry.by_slot((beret, lantern, scarf, hat)) == {
        SLOT_HEAD: (beret, lantern, hat),
        SLOT_NECK: (scarf,),
    }
    assert (SLOT_HEAD, SLOT_FACE, SLOT_NECK, SLOT_BACK) == ("head", "face", "neck", "back"), (
        "位置的名字存档里在用，不能随手改"
    )


def test_the_numbers_are_the_ones_that_were_hard_coded():
    """以前散在 compose.py / accessories.py 里的常量和两张表，现在都在登记表里，一个数没动。"""
    assert registry.HAT_DROP_MAX == 6.0
    assert (registry.SCARF_FOLLOW_FROM, registry.SCARF_FOLLOW_FULL, registry.SCARF_DROP_MAX) == (
        4.0,
        18.0,
        24.0,
    )
    scarf = registry.find("red_scarf")
    for cid, anchor in OLD_HAT_ANCHORS.items():
        assert get(cid).hat_anchor == anchor, cid
    for anchor, spec in OLD_SCARVES.items():
        assert painting.registered_params("red_scarf", *anchor) == spec, anchor
        assert painting.scarf_neck(*anchor) == (spec[0], spec[1] + spec[3])
    assert scarf.params("cat") == OLD_SCARVES[(88.0, 15.0)]
    assert scarf.params("duck") == OLD_SCARVES[(90.0, 9.0)]
    assert scarf.params("penguin") == (91.0, 35.0, 22.5, 22.0, 205.0, 117.0, 73.5, 51.0)
    assert scarf.params("cat") == scarf.fit("cat").params and scarf.params("nobody") == ()
    assert painting.scarf_neck(1.0, 2.0) is None, "没登记脖子的角色"
    lantern = registry.find("lantern")
    assert lantern.fit("cat").anchor == (93.0, 2.0)
    assert lantern.fit("nobody").offset == (10.0, -9.0), "没登记的角色：头顶靠前一点、往上一点"
    # 提环的顶够不到画布上边
    assert painting.LANTERN_TOP >= painting.LANTERN_HALF_H + 2.6 + 1.3 + 0.55, "算到了提环连描边"
    for cid in OLD_HAT_ANCHORS:
        spot = lantern.fit(cid).anchor
        assert spot[1] + ART_DY - painting.LANTERN_TOP > 0, cid
    lowest = min(anchor[1] for anchor in OLD_HAT_ANCHORS.values())
    assert lantern.default.offset[1] + lowest + ART_DY - painting.LANTERN_TOP > 0


def test_registering_is_checked_and_can_be_undone():
    good = Accessory(id="bow", slot="neck", z=1, follow=FOLLOW_NECK, zh="蝴蝶结", en="Bow")
    assert registry.register(good) is good and registry.find("bow") is good
    with pytest.raises(AccessoryError):
        registry.register(good)
    for broken in (
        dict(follow="maybe"),
        dict(id=" "),
        dict(slot=""),
        dict(z=1.5),
        dict(z=True),
        dict(zh=""),
        dict(en=None),
        dict(default=None),
        dict(fits={"cat": 5}),
    ):
        with pytest.raises(AccessoryError):
            registry.register(dataclasses.replace(good, **broken)), broken
    with pytest.raises(AccessoryError):
        registry.register({"id": "bow"})
    assert registry.unregister("bow") is good and registry.find("bow") is None
    assert registry.unregister("bow") is None and registry.unregister(3) is None
    assert registry.find(None) is None and registry.find(7) is None and registry.find("") is None
    replaced = dataclasses.replace(good, z=2)
    registry.register(good)
    registry.register(replaced, replace=True)
    assert registry.find("bow") is replaced
    registry.unregister("bow")


def test_only_the_front_one_of_a_slot_is_drawn(party_hat):
    hat, scarf, lantern = (registry.find(name) for name in BUILTINS)
    assert registry.resolve() == () and registry.resolve(None) == ()
    assert registry.resolve(("nope", None, 3)) == ()
    assert registry.resolve("santa_hat") == (hat,)
    assert registry.resolve(("santa_hat", "red_scarf")) == (scarf, hat), "层级低的先画"
    assert registry.resolve(("lantern", "santa_hat")) == (lantern,), "头上挤了两件留层级高的"
    assert registry.resolve(("santa_hat", "party_hat")) == (hat,)
    assert registry.resolve(["red_scarf", "red_scarf"]) == (scarf,)
    assert registry.resolve({"head": "santa_hat", "neck": "red_scarf"}) == (scarf, hat)
    assert registry.resolve({"head": "nope"}) == ()
    assert registry.resolve((hat, lantern)) == (lantern,), "给的也可以是配饰本身"
    registry.register(_hat("a_hat", z=20))
    b = registry.register(_hat("b_hat", z=20))
    try:
        assert registry.resolve(("a_hat", "santa_hat")) == (hat,), "一样高留 id 靠后的"
        assert registry.resolve(("b_hat", "a_hat")) == (b,)
    finally:
        registry.unregister("a_hat")
        registry.unregister("b_hat")


def test_festivals_win_their_slots_and_the_rest_is_yours(party_hat):
    hat, scarf, lantern = (registry.find(name) for name in BUILTINS)
    assert registry.dress() == ()
    assert registry.dress((), {"head": "santa_hat", "neck": "red_scarf"}) == (scarf, hat)
    assert registry.dress(("lantern", "red_scarf"), {"head": "santa_hat"}) == (scarf, lantern), (
        "节日占了头上，主人挑的帽子这几天先收着"
    )
    assert registry.dress(("santa_hat",), {"head": "lantern"}) == (hat,), "节日专属的轮不到主人挑"
    assert registry.dress((), {"head": "lantern"}) == ()
    assert registry.dress(("lantern",), {"neck": "red_scarf"}) == (scarf, lantern), "没占的位置照戴"
    assert registry.dress(("santa_hat",), {"neck": "red_scarf", "head": "party_hat"}) == (
        scarf,
        hat,
    )


def test_by_slot_orders_known_slots_first():
    tail = Accessory(
        id="tail_ribbon", slot="tail", z=1, follow=FOLLOW_NONE, zh="尾巴结", en="Tail bow"
    )
    ankle = Accessory(id="anklet", slot="ankle", z=1, follow=FOLLOW_NONE, zh="脚环", en="Anklet")
    scarf = registry.find("red_scarf")
    assert list(registry.by_slot((scarf, ankle, tail, scarf))) == ["neck", "ankle", "tail"]
    assert registry.by_slot((scarf, tail, scarf)) == {"neck": (scarf, scarf), "tail": (tail,)}
    assert registry.by_slot(()) == {}


# ==================================================================== 画出来
def test_the_old_single_accessory_argument_draws_the_same_pixels(qapp):
    """``accessory=`` 是老用法（精灵图缓存在用），``accessories=`` 是新的：一张一像素都不能差；
    两样一起给是合起来戴。"""
    for ch in registered():
        for state in SOME_STATES:
            for pose in _poses(state, 2):
                for name in BUILTINS:
                    old = render_frame(ch, ch.variant_ids[0], pose, accessory=name)
                    assert image(old) == image(frame(ch, ch.variant_ids[0], pose, (name,))), (
                        ch.id,
                        state,
                        name,
                    )
        for vid in ch.variant_ids:
            idle = POSES["idle"][0]
            both = image(frame(ch, vid, idle, ("red_scarf",), accessory="santa_hat"))
            assert both == image(frame(ch, vid, idle, ("santa_hat", "red_scarf")))
            assert both != image(frame(ch, vid, idle, ("santa_hat",)))
            assert both == image(frame(ch, vid, idle, {"head": "santa_hat", "neck": "red_scarf"}))
            assert both == image(frame(ch, vid, idle, "red_scarf", accessory="santa_hat"))


def test_the_new_path_draws_what_the_old_code_drew(qapp):
    """迁移前画得出来的每一种帧（三个角色的帽子、猫和鸭的围巾），新路径一像素不差。"""
    for cid, anchor in OLD_HAT_ANCHORS.items():
        ch = get(cid)
        names = ["santa_hat"] + (["red_scarf"] if anchor in OLD_SCARVES else [])
        for vid in ch.variant_ids:
            for state in SOME_STATES + ("stretch", "nod"):
                for pose in _poses(state, 2):
                    for name in names:
                        assert image(frame(ch, vid, pose, (name,))) == image(
                            legacy_frame(ch, vid, pose, name)
                        ), (cid, vid, state, name)


def _poses(state, step=1):
    """一个状态的帧。``step`` 大于 1 就隔几帧取一帧，头一帧和末一帧总要。"""
    frames = POSES[state]
    picked = frames[::step]
    return picked if picked[-1] is frames[-1] else (*picked, frames[-1])


def _check_frames(ch, vid, states, clipped, step=1):
    """这个角色这些状态下的每一帧：戴了和不戴不一样、趴着一样、朝左也画得出来、贴不到画布边上。"""
    for state in states:
        for pose in _poses(state, step):
            what = (ch.id, vid, state)
            plain = image(frame(ch, vid, pose))
            facing_left = left_facing(plain) if pose is POSES[state][0] else None
            for accessories in COMBOS:
                tag = (*what, accessories)
                img = image(frame(ch, vid, pose, accessories))
                if pose["lying"]:
                    assert img == plain, (*tag, "趴着不戴")
                    continue
                assert img != plain, (*tag, "戴了要看得出来")
                if facing_left is not None:
                    assert left_facing(img) != facing_left, (*tag, "朝左")
                if edge_alpha(img) >= 8:  # 贴边了：是哪一件贴的
                    for single in accessories:
                        if edge_alpha(image(frame(ch, vid, pose, (single,)))) >= 8:
                            clipped.add((ch.id, vid, single, state))


def test_any_character_can_wear_anything_in_any_state(qapp):
    """什么角色、什么状态、朝左朝右都画得出来；贴到画布边上的只有迁移前就那样那几帧
    （见 ``OLD_CLIPPED``）。每个角色的头一个形态走完全部的帧，团子、没登记头顶的也一样。"""
    clipped = set()
    for ch, vid in _cast():
        _check_frames(ch, vid, STATES, clipped)
    assert clipped == {entry for entry in OLD_CLIPPED if entry[1] in _first_variants()}


def test_the_other_variants_too(qapp):
    clipped = set()
    for ch in registered():
        for vid in ch.variant_ids[1:]:
            _check_frames(ch, vid, SOME_STATES + ("stretch", "chase"), clipped, step=2)
    assert clipped == {entry for entry in OLD_CLIPPED if entry[1] not in _first_variants()}


def test_both_at_once_and_only_the_front_one_of_a_slot(qapp):
    cat = get("cat")
    idle = POSES["idle"][0]
    plain = image(frame(cat, "f", idle))
    hat = image(frame(cat, "f", idle, ("santa_hat",)))
    scarf = image(frame(cat, "f", idle, ("red_scarf",)))
    both = image(frame(cat, "f", idle, ("santa_hat", "red_scarf")))
    assert both != hat and both != scarf and both != plain
    assert both == image(frame(cat, "f", idle, ("red_scarf", "santa_hat"))), "先后不要紧"
    assert both == image(frame(cat, "f", idle, {"head": "santa_hat", "neck": "red_scarf"}))
    # 帽子和小灯笼都在头上：留层级高的小灯笼，和只戴小灯笼一张图
    assert image(frame(cat, "f", idle, ("santa_hat", "lantern"))) == image(
        frame(cat, "f", idle, ("lantern",))
    )
    assert image(frame(cat, "f", idle, ("lantern", "santa_hat", "red_scarf"))) == image(
        frame(cat, "f", idle, ("lantern", "red_scarf"))
    )
    # 帽子在头上、围巾在脖子上，各画各的：谁也没碰的像素和原来一样，各自那一块各归各
    scarf_ink, hat_ink = _changed(plain, scarf), _changed(plain, hat)
    assert scarf_ink and hat_ink
    assert not scarf_ink & hat_ink, "帽子在头顶上、围巾贴着头的下缘，两件不叠"
    plain_px, hat_px, scarf_px, both_px = (_pixels(img) for img in (plain, hat, scarf, both))
    changed = {k for k, (a, d) in enumerate(zip(plain_px, both_px)) if a != d}
    assert changed == scarf_ink | hat_ink
    assert all(both_px[k] == scarf_px[k] for k in scarf_ink)
    assert all(both_px[k] == hat_px[k] for k in hat_ink)


def _pixels(img):
    """每个像素的四个字节（预乘的 BGRA），按行排成一列。"""
    data = bytes(img.constBits())
    return [data[i : i + 4] for i in range(0, len(data), 4)]


def _changed(plain, img):
    """``img`` 和 ``plain`` 不一样的像素，在像素列里的序号。"""
    return {k for k, (a, b) in enumerate(zip(_pixels(plain), _pixels(img))) if a != b}


def test_the_lower_layer_is_drawn_first(qapp):
    """层级低的先画：两件叠在一起的地方，看得见的是层级高的那件（和给的先后没关系）。"""

    def dot(p, ax, ay, params):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(120, 200, 120))
        p.drawEllipse(QPointF(ax, ay + 8.0), 27.0, 27.0)
        return True

    registry.register(
        Accessory(
            id="big_dot",
            slot="body",
            z=1,
            follow=FOLLOW_NONE,
            zh="大圆点",
            en="Big dot",
            default=Fit(anchor=(88.0, 15.0)),
        )
    )
    painting.register_painter("big_dot", dot)
    try:
        cat, idle = get("cat"), POSES["idle"][0]
        plain = image(frame(cat, "f", idle))
        hat = image(frame(cat, "f", idle, ("santa_hat",)))
        spot = image(frame(cat, "f", idle, ("big_dot",)))
        # 给的先后和层级正相反
        both = image(frame(cat, "f", idle, ("santa_hat", "big_dot")))
        assert both == image(frame(cat, "f", idle, ("big_dot", "santa_hat")))
        # 帽子单画在空画布上，不透明的那些像素是它盖严实的
        ghost = dataclasses.replace(_blank(), hat_anchor=(88.0, 15.0))
        solid = _pixels(image(frame(ghost, "m", idle, ("santa_hat",))))
        plain_px, hat_px, spot_px, both_px = (_pixels(img) for img in (plain, hat, spot, both))
        under = [
            k
            for k, (a, b, c) in enumerate(zip(plain_px, hat_px, spot_px))
            if b != a and c != a and solid[k][3] == 255
        ]
        assert under, "圆点和帽子有叠在一起的地方"
        assert all(both_px[k] == hat_px[k] for k in under), "叠着的地方看得见的是帽子"
        around = [
            k for k, (a, b, c) in enumerate(zip(plain_px, hat_px, spot_px)) if b == a and c != a
        ]
        assert around and all(both_px[k] == spot_px[k] for k in around), "帽子没盖到的地方是圆点"
    finally:
        registry.unregister("big_dot")
        painting._PAINTERS.pop("big_dot", None)


def test_what_has_no_painter_or_is_unknown_draws_nothing(qapp):
    cat = get("cat")
    idle = POSES["idle"][0]
    plain = image(frame(cat, "f", idle))
    registry.register(
        Accessory(id="bow", slot="neck", z=1, follow=FOLLOW_NECK, zh="蝴蝶结", en="Bow")
    )
    try:
        assert image(frame(cat, "f", idle, ("bow",))) == plain, "登记了、画法还没写：不画"
        assert image(frame(cat, "f", idle, ("nope", "santa_hat", "bow"))) == image(
            frame(cat, "f", idle, ("santa_hat",))
        ), "不认识的跳过，其余照戴"
        pm = QPixmap(8, 8)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        assert painting.draw_accessory(p, "nope", 88.0, 15.0) is False
        assert painting.draw_accessory(p, "bow", 88.0, 15.0) is False
        assert painting.draw_accessory(p, None, 88.0, 15.0) is False
        p.end()
    finally:
        registry.unregister("bow")


def test_a_new_accessory_needs_one_registration_and_one_painter(qapp):
    """加一件配饰：登记表一条、画法一条，角色一个字不用改。"""
    drawn = []

    def draw(p, ax, ay, params):
        drawn.append((ax, ay, params))
        painting.draw_santa_hat(p, ax, ay)
        return True

    registry.register(_hat("party_hat"))
    painting.register_painter("party_hat", draw)
    try:
        cat = get("cat")
        idle = POSES["idle"][0]
        assert image(frame(cat, "f", idle, ("party_hat",))) != image(frame(cat, "f", idle))
        assert drawn == [(88.0, 15.0, None)], "落在角色登记的头顶上；这种配饰没有尺寸"
        assert image(frame(cat, "f", idle, ("party_hat", "santa_hat"))) == image(
            frame(cat, "f", idle, ("santa_hat",))
        ), "头上留层级高的"
    finally:
        registry.unregister("party_hat")
        painting._PAINTERS.pop("party_hat", None)


def test_registering_a_painter_is_checked():
    with pytest.raises(TypeError):
        painting.register_painter("x", None)
    with pytest.raises(ValueError):
        painting.register_painter(" ", lambda p, ax, ay, params: True)
    assert painting.painter_for("x") is None and painting.painter_for(None) is None
    assert set(painting._PAINTERS) >= set(BUILTINS)


def test_a_hat_follows_the_head_and_a_scarf_only_when_it_drops():
    """跟头规则就是两个函数：帽子全跟（没登记头心最多挪 ``HAT_DROP_MAX``）；围巾小幅的
    头动不动，头低下去才跟一部分（没登记头心就不跟）。"""
    cat, idle = get("cat"), POSES["idle"][0]
    bare = _bare()
    with_pivot = dataclasses.replace(bare, head_pivot=cat.head_pivot)  # 有头心、没头顶
    assert bare.head_pivot is None and cat.head_pivot == (90.0, 44.0)
    hat, scarf = compose._with_head, compose._with_scarf  # noqa: SLF001
    assert _moved(cat, dict(idle, head_dy=9.0, head_rot=-12.0), hat) == (90.0, 53.0, -12.0)
    assert _moved(cat, dict(idle, head_dy=-3.0, head_rot=6.0), hat) == (90.0, 41.0, 6.0)
    assert _moved(cat, dict(idle), hat) == (90.0, 44.0, 0.0), "老姿势没有这两个键：不动"
    assert _moved(cat, dict(idle, head_dy=22.0), scarf) == (90.0, 66.0, 0.0), "叼东西：整个跟着走"
    assert _moved(cat, dict(idle, head_dy=3.6), scarf) == (90.0, 44.0, 0.0), "老姿势头最多低 3.6"
    half = (
        registry.SCARF_FOLLOW_FROM + (registry.SCARF_FOLLOW_FULL - registry.SCARF_FOLLOW_FROM) / 2
    )
    assert _moved(cat, dict(idle, head_dy=half), scarf) == (90.0, 44.0 + half / 2, 0.0), "跟一半"
    assert _moved(cat, dict(idle, head_dy=40.0, head_rot=-20.0), scarf) == (
        90.0,
        44.0 + registry.SCARF_DROP_MAX,
        -20.0,
    ), "跟到头为止，前倾照旧"
    assert _moved(bare, dict(idle, head_dy=22.0, head_rot=10.0), hat) == (
        90.0,
        44.0 + registry.HAT_DROP_MAX,
        0.0,
    ), "没有头心：最多挪这么多，不转"
    assert _moved(bare, dict(idle, head_dy=3.0), hat) == (90.0, 47.0, 0.0)
    assert _moved(bare, dict(idle, head_dy=22.0), scarf) == (90.0, 44.0, 0.0), "没有头可跟"
    assert _moved(with_pivot, dict(idle, head_dy=22.0), scarf) == (90.0, 66.0, 0.0)


def test_characters_without_a_registered_top_or_size_still_wear_things(qapp):
    """资源包那种团子（有头顶、没登记尺寸）和连头顶都没登记的角色，三件都戴得上；
    围巾是照量出来的轮廓估的，围在脸底下、脚上头。"""
    idle = POSES["idle"][0]
    for character in (template_character(), _bare()):
        plain = image(frame(character, "m", idle))
        for name in BUILTINS:
            img = image(frame(character, "m", idle, (name,)))
            assert img != plain and edge_alpha(img) < 8, (character.id, name)
        shape = compose._shape(character, "m")  # noqa: SLF001
        spec = painting.painter_for("red_scarf").guess(shape, shape.head_cx, shape.top)
        height = shape.bottom - shape.top
        assert shape.top + height * 0.4 < spec[1] - spec[3] < spec[1] + spec[3] < shape.bottom
        assert spec[2] < shape.body_half and spec[4] + spec[5] < 360.0
        # 登记过的尺寸优先于估的：猫的围巾带比估的宽
        cat_shape = compose._shape(get("cat"), "f")  # noqa: SLF001
        assert painting.painter_for("red_scarf").guess(cat_shape, 88.0, 15.0) != registry.find(
            "red_scarf"
        ).params("cat")
    assert compose._shape(_blank(), "m") == compose._EMPTY_SHAPE  # noqa: SLF001


def _above_ground(img):
    """影子上头的那一段（地上的影子照旧跟着跳起变淡变窄，和小灯笼没关系）。"""
    return img.copy(0, 0, img.width(), img.height() * 3 // 4)


def test_the_lantern_hangs_still_and_upright(qapp):
    """小灯笼钉在画布上：身子摇、头点、跳起来它都不动、也不歪；挂在头顶上方，够不到画布上边。"""
    idle = POSES["idle"][0]
    blank = _blank()
    alone = image(frame(blank, "m", idle, ("lantern",)))
    assert top_row(alone) is not None, "什么都画不出来的角色，小灯笼也画得出来"
    assert top_row(image(frame(blank, "m", idle))) is None
    assert edge_alpha(alone) < 8
    x0, y0, x1, y1 = _box(alone)
    assert y1 - y0 > x1 - x0, "竖着的"
    # 它落在哪儿只看登记的落点：拿一只什么都不画的角色顶替，身子怎么摇它都一张图
    for ch in registered():
        ghost = dataclasses.replace(blank, id="ghost", hat_anchor=ch.hat_anchor)
        still = image(frame(ghost, "m", idle, ("lantern",)))
        assert edge_alpha(still) < 8, ch.id
        for pose in _stirred():
            moved = image(frame(ghost, "m", pose, ("lantern",)))
            assert _above_ground(moved) == _above_ground(still), (ch.id, pose)
    for ch in registered():
        plain = image(frame(ch, "m", idle))
        worn = image(frame(ch, "m", idle, ("lantern",)))
        assert top_row(worn) < top_row(plain), f"{ch.id}：挂在头顶上方，比耳朵尖还高"
        assert edge_alpha(worn) < 8
        for pose in (POSES["dance"][-1], POSES["walk"][-1], POSES["chase"][-1]):
            assert edge_alpha(image(frame(ch, "m", pose, ("lantern",)))) < 8, (ch.id, pose)


def test_the_lantern_is_warm_white_and_orange_red():
    """灯面暖白、骨架橘红：缩到十来个像素还看得清是灯，不是红果子。"""
    assert painting.LANTERN_FACE.getRgb()[:3] == (255, 250, 232)
    assert painting.LANTERN_FACE_EDGE.getRgb()[:3] == (255, 220, 150)
    assert painting.LANTERN_FRAME.getRgb()[:3] == (228, 96, 62)
    assert painting.LANTERN_RIB.getRgb()[:3] == (216, 86, 54)
    assert painting.painter_for("lantern").guess is None, "走到哪儿都一个画法"


# ==================================================================== 节日
def _date(year, month, day, hour=12):
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


def test_festivals_ask_for_everything_that_is_on():
    eng = FestivalEngine(enabled=True)
    xmas, eve, rich_day, lantern_day, plain = (
        _date(2026, 12, 25),
        _date(2027, 2, 5),
        _date(2027, 2, 10),
        _date(2027, 2, 20),
        _date(2026, 11, 15),
    )
    assert eng.accessories(xmas) == ("santa_hat",)
    assert eng.accessories(eve) == ("red_scarf",), "年味期和除夕都要围巾，只说一回"
    assert eng.accessories(rich_day) == ("red_scarf",), "年味期和财神日也要围巾，只说一回"
    assert eng.accessories(lantern_day) == ("lantern", "red_scarf"), "元宵：小灯笼加红围巾"
    assert eng.accessories(plain) == () and eng.accessories(_date(2026, 12, 31)) == ()
    assert eng.accessory(lantern_day) == "lantern", "旧用法照旧：那天戴的是小灯笼"
    for now in (xmas, eve, rich_day, lantern_day, plain, _date(2027, 1, 1), _date(2026, 12, 21)):
        assert eng.accessory(now) == (eng.accessories(now) or (None,))[0], "accessory 是头一个"
    for hour in (0, 23):  # 两头的钟点也算这一天
        assert eng.accessories(_date(2027, 2, 20, hour)) == ("lantern", "red_scarf")


def test_festivals_off_means_nothing_to_wear():
    eng = FestivalEngine(enabled=False)
    for now in (_date(2026, 12, 25), _date(2027, 2, 20)):
        assert eng.accessories(now) == () and eng.accessory(now) is None
    eng.set_enabled(True)
    assert eng.accessories(_date(2026, 12, 25)) == ("santa_hat",)


def test_a_festival_can_only_ask_for_a_registered_accessory(party_hat):
    """节日表里写了个登记表没有的配饰 id：当没写，别让一件画不出来的东西卡在那儿。"""
    assert festivals.drawable("santa_hat") and festivals.drawable("lantern")
    assert festivals.drawable("party_hat") and not festivals.drawable("nope")
    assert not festivals.drawable("") and not festivals.drawable(None)
    day = {"id": "test_day", "name": "测试日", "start": "03-01", "end": "03-01"}
    known = festivals._parse_festival(dict(day, accessory="party_hat"))  # noqa: SLF001
    unknown = festivals._parse_festival(dict(day, accessory="nope"))  # noqa: SLF001
    assert known.accessory == "party_hat" and unknown.accessory is None
    table = {ev.accessory for ev in FestivalEngine()._events if ev.accessory}  # noqa: SLF001
    assert table <= {item.id for item in registry.all()}, "内置节日表里的配饰都登记过"


def test_the_whole_outfit_on_a_festival_day(qapp):
    """元宵那天：小灯笼在头顶、红围巾在脖子上；主人挑的帽子先收着。"""
    cat = get("cat")
    idle = POSES["idle"][0]
    that_day = registry.dress(("lantern", "red_scarf"), {"head": "santa_hat"})
    assert [item.id for item in that_day] == ["red_scarf", "lantern"]
    assert image(frame(cat, "f", idle, tuple(item.id for item in that_day))) == image(
        frame(cat, "f", idle, ("lantern", "red_scarf"))
    )


# ==================================================================== 主人挑的那一身
def _sim(**kw):
    clock = Clock()
    bus = EventBus()
    seen = []
    bus.subscribe("pet.outfit_changed", seen.append)
    sim = PetSim("cat", "f", True, clock=clock, bus=bus, **kw)
    return sim, seen, clock


def test_it_wears_what_you_pick_and_takes_it_off_again(party_hat, home):
    sim, seen, clock = _sim()
    assert sim.outfit == {}
    assert sim.wear("head", "santa_hat") is True
    assert sim.outfit == {"head": "santa_hat"}
    assert sim.wear("neck", "red_scarf") is True
    assert sim.outfit == {"head": "santa_hat", "neck": "red_scarf"}
    assert sim.wear("head", "party_hat") is True, "同一个位置：原来那件换下来"
    assert sim.outfit == {"head": "party_hat", "neck": "red_scarf"}
    assert sim.wear("head", "party_hat") is False, "本来就戴着这件：不算"
    assert sim.take_off("head") is True and sim.take_off("head") is False
    assert sim.outfit == {"neck": "red_scarf"}
    assert sim.take_off("face") is False
    assert [(e.type, e.data["slot"], e.data["accessory"]) for e in seen] == [
        ("pet.outfit_changed", "head", "santa_hat"),
        ("pet.outfit_changed", "neck", "red_scarf"),
        ("pet.outfit_changed", "head", "party_hat"),
        ("pet.outfit_changed", "head", None),
    ]
    assert all(e.at == clock.now for e in seen)
    copy = sim.outfit
    copy["head"] = "santa_hat"
    assert sim.outfit == {"neck": "red_scarf"}, "给的是拷贝，改它没用"
    assert "``pet.outfit_changed``" in events.__doc__, "事件表（文档跟着代码走）里有它"


def test_it_cannot_wear_what_does_not_belong_there(home):
    sim, seen, clock = _sim()
    assert sim.wear("head", "nope") is False
    assert sim.wear("neck", "santa_hat") is False, "帽子不戴在脖子上"
    assert sim.wear("head", "lantern") is False, "节日专属的轮不到主人挑"
    assert sim.wear("head", None) is False and sim.wear(None, "santa_hat") is False
    assert sim.wear("", "santa_hat") is False and sim.wear("head", 3) is False
    assert sim.outfit == {} and seen == []
    assert sim.wear("neck", "red_scarf", now=clock.now + 5) is True
    assert seen[0].at == clock.now + 5, "给了时间就用那个"


def test_a_saved_outfit_comes_back_and_junk_is_dropped(party_hat, home):
    sim, _, _ = _sim(outfit={"head": "santa_hat", "neck": " "})
    assert sim.outfit == {"head": "santa_hat"}
    assert _sim(outfit={"head": "party_hat"})[0].outfit == {"head": "party_hat"}
    for junk, expected in (
        ({"neck": "santa_hat"}, {}),  # 位置不对
        ({"head": "lantern"}, {}),  # 节日专属
        ({"head": "nope"}, {}),  # 不认识
        ({"head": 3}, {}),  # 不是字符串
        ({"head": "nope", "neck": "red_scarf"}, {"neck": "red_scarf"}),
        ("head", {}),  # 根本不是字典
        (["head"], {}),
        (None, {}),
        (7, {}),
    ):
        assert _sim(outfit=junk)[0].outfit == expected, junk


def test_changing_character_or_mood_leaves_the_outfit_alone(home):
    sim, seen, clock = _sim(outfit={"head": "santa_hat"})
    for change in (
        lambda: sim.set_character("duck", now=clock.now),
        lambda: sim.set_variant("m", now=clock.now),
        lambda: sim.set_muted(True, now=clock.now),
    ):
        assert change() is True
        assert sim.outfit == {"head": "santa_hat"}
    assert seen == [], "换角色、换形态、静音都不动这本账"


def test_an_accessory_that_is_gone_later_is_simply_not_drawn(party_hat, home):
    """戴着的时候那件配饰被拿掉了（卸了资源包）：账上还在，穿到身上时跳过。"""
    sim, _, _ = _sim(outfit={"head": "party_hat", "neck": "red_scarf"})
    registry.unregister("party_hat")
    painting._PAINTERS.pop("party_hat", None)
    assert sim.outfit == {"head": "party_hat", "neck": "red_scarf"}, "账不动，回来还戴着"
    assert sim.wear("head", "party_hat") is False, "已经不认识了：挑不了"
    assert [item.id for item in registry.dress((), sim.outfit)] == ["red_scarf"]


def test_dressing_up_leaves_the_sim_alone(home):
    """戴摘配饰只记「主人想让它戴什么」：状态、位置、随机流都不动，只发它自己那一种事件。"""
    rng = random.Random(7)
    bus = EventBus()
    seen = []
    bus.subscribe_all(seen.append)
    sim = PetSim("cat", "f", True, rng=rng, bus=bus)
    mark, dice = len(seen), rng.getstate()
    state, where = sim.state, (sim.x, sim.y)
    assert sim.wear("head", "santa_hat") and sim.take_off("head")
    assert (sim.state, sim.x, sim.y) == (state, *where)
    assert rng.getstate() == dice
    assert [e.type for e in seen[mark:]] == ["pet.outfit_changed"] * 2


# ==================================================================== 存档
def test_the_outfit_is_saved_only_when_there_is_one():
    fresh = PetState()
    assert fresh.outfit == {}
    assert "outfit" not in fresh.to_dict(), "没挑过就不写这一段"
    state = PetState(character="duck", variant="m")
    state.outfit = {"head": "santa_hat", "neck": "red_scarf"}
    data = state.to_dict()
    assert data["outfit"] == {"head": "santa_hat", "neck": "red_scarf"}
    assert PetState.from_dict(data).outfit == {"head": "santa_hat", "neck": "red_scarf"}
    # 老存档（没有这个键）照样读得出来
    old = {
        "schema_version": 2,
        "pet": {"character": "cat", "variant": "f"},
        "sound": {"muted": True},
    }
    assert PetState.from_dict(old).outfit == {}
    assert PetState.from_dict(dict(old, outfit=None)).outfit == {}
    # 写坏了的只收「位置和配饰 id 都是字符串」的条目，认不认识交给 sim 去筛
    assert PetState.from_dict(dict(old, outfit={"head": 3, 5: "x", "neck": ["y"]})).outfit == {}
    assert PetState.from_dict(dict(old, outfit="x")).outfit == {}
    assert PetState.from_dict(dict(old, outfit=["head"])).outfit == {}
    assert PetState.from_dict(dict(old, outfit={"head": "santa_hat", "face": "bow"})).outfit == {
        "head": "santa_hat",
        "face": "bow",
    }


def test_the_outfit_survives_a_save_and_a_load(tmp_path, home):
    store = StateStore(tmp_path / "pet.json", clock=lambda: 1_800_000_000.0)
    assert store.load().outfit == {}
    state = store.load()
    state.outfit = {"head": "santa_hat", "face": "bow"}
    assert store.save(state)
    back = store.load()
    assert back.outfit == {"head": "santa_hat", "face": "bow"}, "存档照原样存"
    sim = PetSim("cat", "f", True, clock=Clock(), outfit=back.outfit)
    assert sim.outfit == {"head": "santa_hat"}, "喂给 sim：戴得回去，不认识的筛掉"
    state.outfit = {}
    assert store.save(state) and "outfit" not in store.path.read_text(encoding="utf-8")
