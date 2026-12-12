"""平时能挑的那十件配饰（characters/wardrobe_items.py）：登记得对不对、画不画得出来、
戴在身上跟不跟着动、画在角色后面的那两件、没单独画过的角色怎么兜底。

像素的断言都拿同一个进程里现渲的图比，不存黄金快照（见 test_accessories.py）。
「跟着动」量的是画在一只什么都画不出来的角色身上的那一件：画面里只有它，
它挪到哪儿一目了然。
"""

from __future__ import annotations

import dataclasses

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPainter, QPixmap, QTransform
from test_accessories import edge_alpha, frame, image
from test_render_poses import template_character

from deskling.characters import accessories as registry
from deskling.characters import base as characters_base
from deskling.characters import get, registered
from deskling.characters.accessories import (
    COLORS,
    FOLLOW_BODY,
    FOLLOW_HEAD,
    FOLLOW_NECK,
    FOLLOW_NONE,
    SLOT_BACK,
    SLOT_FACE,
    SLOT_HAND,
    SLOT_HEAD,
    SLOT_HELD,
    SLOT_NECK,
    color_problem,
)
from deskling.layout import ART_DX, ART_DY
from deskling.render import accessories as painting
from deskling.render import compose
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE

# id → 位置、层级、跟头规则、名字、图标
THE_TEN = (
    ("glasses", SLOT_FACE, 40, FOLLOW_HEAD, "圆框眼镜", "Round glasses", "👓"),
    ("bow_tie", SLOT_NECK, 12, FOLLOW_NECK, "小领结", "Bow tie", "🎀"),
    ("star_clip", SLOT_HEAD, 15, FOLLOW_HEAD, "星星发夹", "Star clip", "⭐"),
    ("sunglasses", SLOT_FACE, 41, FOLLOW_HEAD, "墨镜", "Sunglasses", "🕶️"),
    ("flower", SLOT_HEAD, 15, FOLLOW_HEAD, "小花", "Little flower", "🌸"),
    ("crown", SLOT_HEAD, 20, FOLLOW_HEAD, "小皇冠", "Little crown", "👑"),
    ("backpack", SLOT_BACK, 5, FOLLOW_BODY, "小背包", "Little backpack", "🎒"),
    ("beret", SLOT_HEAD, 20, FOLLOW_HEAD, "贝雷帽", "Beret", "🧢"),
    ("straw_hat", SLOT_HEAD, 20, FOLLOW_HEAD, "小草帽", "Straw hat", "👒"),
    ("cape", SLOT_BACK, 4, FOLLOW_BODY, "小披风", "Little cape", "🦸"),
    ("hundred_badge", SLOT_NECK, 12, FOLLOW_NECK, "常驻徽章", "Resident badge", "🏵️"),
)
NAMES = tuple(row[0] for row in THE_TEN)
DUCK_HATS = ("beret", "straw_hat", "crown")
IDLE = POSES["idle"][0]
NOD = dict(IDLE, head_dy=9.0, head_rot=-12.0)
HEAD_DOWN = dict(IDLE, head_dy=22.0, head_rot=-20.0)  # 叼着东西：头低到地上
# 跳到最高、歪得最狠、头低下去、头仰起来的几种姿态
STIRRED = (
    POSES["dance"][6],
    POSES["dance"][2],
    POSES["chase"][4],
    POSES["walk"][3],
    POSES["stretch"][3],
    POSES["hug"][1],
    POSES["listen"][6],
    POSES["nod"][2],
    POSES["yawn"][3],
    POSES["read"][0],
    HEAD_DOWN,
)


def _ten():
    return tuple(registry.find(name) for name in NAMES)


# ---------------------------------------------------------------- 登记得对不对
def test_the_ten_are_registered_the_way_they_were_designed():
    """十件都在、都进衣柜（不是节日专属）、平时趴着不戴。怎么来的见 test_unlocks.py。"""
    wardrobe = [item.id for item in registry.wardrobe()]
    assert wardrobe == ["santa_hat", "red_scarf", *NAMES], "衣柜里的先后就是登记的先后"
    for name, slot, z, follow, zh, en, icon in THE_TEN:
        item = registry.find(name)
        assert (item.slot, item.z, item.follow) == (slot, z, follow), name
        assert (item.zh, item.en, item.icon) == (zh, en, icon), name
        assert item.name("zh") == zh and item.name("en-US") == en
        assert not item.festival_only and not item.worn_lying, name
    assert [item.id for item in registry.all()] == [
        "santa_hat",
        "red_scarf",
        "lantern",
        "umbrella",
        "fan",
        *NAMES,
    ]


def test_they_are_all_drawn_from_pieces_with_their_own_colours():
    """十件都是图元拼的（没写一行画法）；图元的颜色都是配饰自己那张表里的，不借角色的
    配色——所以换个形态、换只角色，背包还是那个背包。"""
    for item in _ten():
        assert item.default.art, f"{item.id}：没单独画过的角色也得有一份图样"
        assert painting.painter_of(item) is painting.pieces_painter(), item.id
        for character_id in (None, *item.fits):
            for piece in item.pieces(character_id):
                for spec in (piece.fill, piece.stroke):
                    assert not color_problem(spec), (item.id, piece)
                    assert not spec.startswith("@"), (item.id, piece, "内置的不借角色配色")


def test_what_it_follows_follows_from_where_it_sits():
    """戴在哪儿就跟什么：头顶上、架在眼睛上的跟头；脖子上的跟头下缘；背在身后的只跟身子。
    画在角色后面的图元只许出现在只跟身子的那两件上。"""
    for item in registry.all():
        where, follow = item.slot, item.follow
        if where in (SLOT_HEAD, SLOT_FACE):
            assert follow in (FOLLOW_HEAD, FOLLOW_NONE), item.id
        elif where == SLOT_NECK:
            assert follow == FOLLOW_NECK, item.id
        elif where == SLOT_BACK:
            assert follow == FOLLOW_BODY, item.id
        elif where == SLOT_HELD:
            assert follow == FOLLOW_NONE, item.id  # 举着的（伞）钉在画布上，始终竖着
        elif where == SLOT_HAND:
            assert follow == FOLLOW_BODY, item.id  # 拿在爪里的（扇）只跟身子
        behind = [
            piece for fit in (item.default, *item.fits.values()) for piece in fit.art if piece.under
        ]
        assert bool(behind) == (item.id in ("backpack", "cape")), item.id
    # 只跟身子的那两件：图元照画面坐标画，落点钉在原点，哪只角色都一样
    for name in ("backpack", "cape"):
        item = registry.find(name)
        assert item.fits == {} and item.default.anchor == (0.0, 0.0)
        assert item.default.offset == (0.0, 0.0) and item.default.scale == 1.0
    # 其余八件三只角色各有一个落点，没另外缩放
    for name in NAMES:
        if name in ("backpack", "cape"):
            continue
        fits = registry.find(name).fits
        assert set(fits) == {"cat", "duck", "penguin"}, name
        assert all(fit.anchor is not None for fit in fits.values()), name
        assert all(fit.scale == 1.0 for cid, fit in fits.items() if cid != "duck"), name


def test_the_ducks_hats_are_a_size_down():
    """画布在头顶上方只留了十来个像素。鸭子的头小、站得高：三顶帽子小一号，跳舞跳到
    最高的那几帧才不出画布（画出来贴没贴边由下面的 ``test_every_character_…`` 守着）。"""
    for name in NAMES:
        item = registry.find(name)
        duck = item.fit("duck")
        assert (duck.scale < 1.0) is (name in DUCK_HATS), name
        if name in DUCK_HATS:
            assert duck.art == item.default.art, "同一份图样"
            assert duck.scale == 0.85, name


# ---------------------------------------------------------------- 画得出来
def _poses(state, step=1):
    frames = POSES[state]
    picked = frames[::step]
    return picked if picked[-1] is frames[-1] else (*picked, frames[-1])


def _check(character, variant, states, step=1):
    """这个角色这些状态下的每一帧：戴了看得出来、趴着不戴、贴不到画布边上。"""
    for state in states:
        for index, pose in enumerate(_poses(state, step)):
            plain = image(frame(character, variant, pose))
            for name in NAMES:
                tag = (character.id, variant, state, index, name)
                worn = compose.worn_items(character, variant, pose, (name,))
                img = image(frame(character, variant, pose, (name,)))
                if pose["lying"]:
                    assert not worn and img == plain, (*tag, "趴着不戴")
                    continue
                assert len(worn) == 1 and img != plain, (*tag, "戴了要看得出来")
                assert edge_alpha(img) < 8, (*tag, "贴到画布边上了")


def test_every_character_wears_every_one_in_every_state(qapp):
    """每个角色的头一个形态走完全部的帧；别的形态隔帧走几个动得最凶的状态。
    哪一件、哪一帧都不许贴到画布边上。"""
    for character in registered():
        _check(character, character.variant_ids[0], STATES)
        for variant in character.variant_ids[1:]:
            _check(
                character, variant, ("idle", "dance", "chase", "walk", "stretch", "sleep"), step=2
            )


def test_they_fit_characters_they_were_never_drawn_for(qapp):
    """资源包里捏的团子（登记了头顶）和连头顶都没登记的：十件都戴得上。没登记落点的
    落在它自己的头顶上（架在眼睛上的落在脸那一带），只跟身子的照旧钉在原点，
    图样用通用那一份。"""
    blob = template_character()
    bare = dataclasses.replace(blob, id="bare", hat_anchor=None, head_pivot=None)
    top = blob.hat_anchor
    assert top is not None
    measured = compose._shape(bare, "m")  # noqa: SLF001
    face = measured.top + (measured.bottom - measured.top) * painting.SHAPE_FACE_AT
    casts = (
        (blob, top, None),
        (bare, (measured.head_cx, measured.top), face),
    )
    for character, head, glass in casts:
        plain = image(frame(character, "m", IDLE))
        for item in _ten():
            fit = item.default
            if item.follow == FOLLOW_BODY:
                want = (0.0, 0.0)
            elif item.slot == SLOT_FACE and glass is not None:
                want = (measured.head_cx, glass + fit.offset[1])
            else:
                want = (head[0] + fit.offset[0], head[1] + fit.offset[1])
            worn = compose.worn_items(character, "m", IDLE, (item.id,))
            assert [spot.anchor for _, spot in worn] == [want], (character.id, item.id)
            assert worn[0][1].params[0] is item.default.art, "没单独画过的用通用那份图样"
            for pose in (IDLE, POSES["dance"][6]):
                img = image(frame(character, "m", pose, (item.id,)))
                assert img != image(frame(character, "m", pose)), (character.id, item.id)
                assert edge_alpha(img) < 8, (character.id, item.id, "贴到画布边上了")
        assert image(frame(character, "m", IDLE)) == plain


def test_the_glasses_sit_on_the_eyes_and_you_still_see_them(qapp):
    """眼镜架在眼睛上：镜片底下那个点正是角色的眼睛。镜片是淡的，眼睛还看得出来；
    墨镜的镜片是深色的，把眼睛挡严实。"""
    glass, ink = COLORS["glass"][:3], COLORS["ink"][:3]
    for character in registered():
        for variant in character.variant_ids:
            plain = _Raster(image(frame(character, variant, IDLE)))
            for name in ("glasses", "sunglasses"):
                item = registry.find(name)
                worn = _Raster(image(frame(character, variant, IDLE, (name,))))
                ax, ay = item.fits[character.id].anchor
                lenses = [piece for piece in item.pieces(character.id) if piece.kind == "ellipse"]
                assert lenses, name
                for lens in lenses:
                    x = int((ax + lens.at[0] + ART_DX) * SCALE)
                    y = int((ay + lens.at[1] + ART_DY) * SCALE)
                    eye, seen = plain.at(x, y), worn.at(x, y)
                    tag = (character.id, variant, name)
                    assert sum(eye) < 330, (*tag, "镜片底下原来是眼睛")
                    if name == "glasses":
                        assert _nearer(seen, eye, glass), (*tag, "镜片是淡的，眼睛还看得见")
                    else:
                        assert seen == ink, (*tag, "墨镜挡严实")


# ---------------------------------------------------------------- 跟着动
def _ghost(pivot):
    """什么都画不出来的角色：登记了头顶和头心，于是画面里只有它戴的那一件。"""
    return characters_base.Character(
        id="ghost",
        name="影子",
        emoji="o",
        variants=(characters_base.Variant("m", "白", {}),),
        draw=lambda p, pose, vid: None,
        lines=characters_base.Lines(greeting="…"),
        hat_anchor=(88.0, 15.0),
        head_pivot=pivot,
    )


def _carried(character, pose, follow):
    """画笔照 compose 的跟头规则挪到「这件配饰这会儿待的地方」之后的变换
    （设备像素 ← 画面坐标，含整幅画的平移和缩放）。"""
    pm = QPixmap(8, 8)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.scale(SCALE, SCALE)
    p.translate(ART_DX, ART_DY)
    compose._body(p, pose)  # noqa: SLF001
    if follow == FOLLOW_HEAD:
        compose._with_head(p, character, pose)  # noqa: SLF001
    elif follow == FOLLOW_NECK:
        compose._with_scarf(p, character, pose)  # noqa: SLF001
    matrix = p.transform()
    p.end()
    return matrix


def _same(one, other):
    """两张变换是同一张：横竖两个方向各转了多少、拉了多少，挪了多少，全都一样。"""
    parts = (QTransform.m11, QTransform.m12, QTransform.m21, QTransform.m22)
    parts += (QTransform.dx, QTransform.dy)
    return all(abs(part(one) - part(other)) < 1e-9 for part in parts)


def test_each_goes_where_its_rule_says(qapp, monkeypatch):
    """每一帧里，画笔挪到配饰跟前的那个变换，正好是「身子的变换 × 跟头规则」说的那个：
    戴在头上的全跟（点头、仰起、低头），领结小幅的头动不动、头低下去才跟，背包和
    披风只有身子的变换。全部两百来帧走一遍。"""
    cat = get("cat")
    seen = []
    place = compose._place  # noqa: SLF001

    def spying(p, spot):
        seen.append(p.transform())
        place(p, spot)

    monkeypatch.setattr(compose, "_place", spying)
    for state in STATES:
        for index, pose in enumerate(POSES[state]):
            if pose["lying"]:
                continue
            for item in _ten():
                seen.clear()
                image(frame(cat, "f", dict(pose), (item.id,)))
                want = _carried(cat, pose, item.follow)
                # 背包、披风先在角色底下画一遍，再轮到最上层那一遍：两遍是同一个变换
                assert len(seen) == (2 if item.follow == FOLLOW_BODY else 1), (state, item.id)
                assert all(_same(one, want) for one in seen), (state, index, item.id)


def test_the_hat_nods_and_the_pack_does_not(qapp):
    """画面上量：帽子、发夹、眼镜跟着头走；背包、披风点头时不动，跳起来跟着身子走；
    领结看书那种小幅点头不动、叼东西低头才跟。量的是那一件在画面里的重心，
    和按跟头规则它该在的地方比（差不到半个逻辑像素）。"""
    cat = get("cat")
    ghost = _ghost(cat.head_pivot)
    for item in _ten():
        rest = _ink(ghost, IDLE, item.id)
        for pose in STIRRED:
            want = _where(rest, ghost, pose, item.follow)
            got = _ink(ghost, pose, item.id)
            assert abs(got[0] - want[0]) <= SCALE / 2 and abs(got[1] - want[1]) <= SCALE / 2, (
                item.id,
                pose,
                got,
                want,
            )
    # 不靠上面那套算法，光看重心挪没挪，再说一遍
    reading = POSES["read"][0]

    def centre(pose, name):
        return _ink(ghost, pose, name)[:2]

    for name in ("beret", "glasses", "flower", "star_clip", "crown", "straw_hat", "sunglasses"):
        still = centre(IDLE, name)
        assert centre(NOD, name) != still, name
        assert centre(reading, name) != still, name
    for name in ("backpack", "cape"):
        still = centre(IDLE, name)
        assert centre(NOD, name) == still, name
        assert centre(POSES["dance"][6], name) != still, name
    bow = centre(IDLE, "bow_tie")
    assert centre(reading, "bow_tie") == bow
    assert centre(HEAD_DOWN, "bow_tie") != bow


def _ink(character, pose, name):
    """这件配饰戴着 ``pose`` 画出来之后在画面里的重心（设备像素）和它一共有多少墨。
    拿同一个姿势不戴它的那张比：影子都抵掉了，剩下的只有它。手里的书不算——它画在
    披风、包身的前头，盖住的那块墨量不出来。"""
    pose = {k: v for k, v in pose.items() if k != "prop"}
    plain = _Raster(image(frame(character, "m", pose)))
    worn = _Raster(image(frame(character, "m", pose, (name,))))
    total = sx = sy = 0
    for i in plain.changed(worn):
        weight = worn.a[i] - plain.a[i]  # 压在影子上的那几个少算一点，不要紧
        if weight > 0:
            total += weight
            sx += (i % worn.w + 0.5) * weight
            sy += (i // worn.w + 0.5) * weight
    assert total > 0, (name, "一件都没画出来")
    return (sx / total, sy / total, total)


def _where(rest, character, pose, follow):
    """``rest``（站着不动时的重心）按跟头规则挪到 ``pose`` 之后该在的地方。"""
    still = _carried(character, IDLE, follow)
    moving = _carried(character, pose, follow)
    back = still.inverted()[0]  # inverted() 还附带一句「翻得过来吗」
    out = moving.map(back.map(QPointF(rest[0], rest[1])))
    return (out.x(), out.y(), rest[2])


# ---------------------------------------------------------------- 画在角色后面的
def test_the_pack_hangs_behind_the_body_and_its_strap_in_front(qapp):
    """包身从身侧露出半边、被身子盖住的地方看不见；肩带压在角色身上，画在最上层。"""
    teal, pocket = COLORS["teal"][:3], COLORS["green_dark"][:3]
    brown, outline = COLORS["brown"][:3], COLORS["outline"][:3]
    for character in registered():
        for variant in character.variant_ids:
            tag = (character.id, variant)
            plain = _Raster(image(frame(character, variant, IDLE)))
            worn = _Raster(image(frame(character, variant, IDLE, ("backpack",))))
            body = plain.solid()
            assert body, tag
            pack = worn.where(teal) | worn.where(pocket)
            strap = worn.where(brown)
            assert pack and strap and strap & body, tag
            assert not pack & body, (*tag, "包身在角色后面：角色盖严实的地方看不到它")
            assert strap & body, (*tag, "肩带在角色前面：压在角色身上")
            assert not strap & pack, (*tag, "肩带和包身不叠")
            on_body = [i for i in body if worn.rgb(i) != plain.rgb(i)]
            assert on_body, (*tag, "肩带压在角色身上")
            strap_colours = worn.where(brown) | (worn.where(outline) & plain.changed(worn))
            for i in on_body:
                assert any(j in strap_colours for j in worn.around(i, 2)), (
                    *tag,
                    "角色身上变的只有肩带和它的边",
                )
                # 抗锯齿的边缘是混色：现色得是原来的颜色和肩带那两种颜色调出来的
                assert _blended(worn.rgb(i), plain.rgb(i), brown, outline), (
                    *tag,
                    "角色身上变的只有肩带",
                )
                # 包身从身侧露出来：它压着的地方原来是空的，顶多沾到轮廓的抗锯齿边
                assert all(plain.a[i] < 32 for i in pack), (*tag, "包身在角色后面")


def test_the_cape_hangs_behind_the_body(qapp):
    """披风整个画在角色后面：露出后背那一大片、身前窄窄一条、脚下的一截；角色盖严实
    的地方一个像素都不变。"""
    purple = COLORS["purple"][:3]
    for character in registered():
        for variant in character.variant_ids:
            tag = (character.id, variant)
            plain = _Raster(image(frame(character, variant, IDLE)))
            worn = _Raster(image(frame(character, variant, IDLE, ("cape",))))
            body = plain.solid()
            shown = worn.where(purple)
            assert shown and not shown & body, (*tag, "角色盖严实的地方看不到披风")
            assert shown <= plain.changed(worn), tag
            assert not any(worn.rgb(i) != plain.rgb(i) for i in body), (*tag, "身上一个像素都不变")


def test_all_four_slots_at_once_and_over_a_festival(qapp):
    """四个位置各戴一件：层级低的先画。同一个位置留层级高的。过节那天节日的先来，
    主人挑的头上的那件先收起来。"""
    cat = get("cat")
    outfit = {"head": "beret", "face": "glasses", "neck": "bow_tie", "back": "backpack"}
    assert [item.id for item, _ in compose.worn_items(cat, "f", IDLE, outfit)] == [
        "backpack",
        "bow_tie",
        "beret",
        "glasses",
    ]
    dressed = image(frame(cat, "f", IDLE, outfit))
    assert dressed != image(frame(cat, "f", IDLE))
    both = compose.worn_items(cat, "f", IDLE, ("glasses", "sunglasses"))
    assert [item.id for item, _ in both] == ["sunglasses"], "同一个位置留层级高的"
    picks = {**outfit, "head": "straw_hat", "back": "cape"}
    over = registry.dress(("santa_hat", "red_scarf"), picks)
    assert [item.id for item in over] == ["cape", "red_scarf", "santa_hat", "glasses"]
    over_frame = image(frame(cat, "f", IDLE, over))
    assert over_frame != dressed and over_frame != image(frame(cat, "f", IDLE, picks))


# ---------------------------------------------------------------- 读像素
def _nearer(a, b, c):
    """``a`` 离 ``b`` 比离 ``c`` 近。"""
    return _distance(a, b) < _distance(a, c)


def _distance(a, b):
    return _dot([x - y for x, y in zip(a, b)], [x - y for x, y in zip(a, b)])


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _mixed(a, b, c):
    """``a`` 是 ``b`` 和 ``c`` 按某个比例调出来的（盖了一半的像素就是这样的混色）。"""
    return _off_line(a, b, c) <= 3


def _off_line(a, b, c):
    """``a`` 离 ``b``、``c`` 之间那条线段多远（最大的那个通道）：颜色在这条线段上，
    就是这两种颜色按某个比例调出来的，不在就是掺了别的。"""
    step = [y - x for x, y in zip(b, c)]
    length = sum(s * s for s in step)
    share = sum((x - y) * s for x, y, s in zip(a, b, step)) / length if length else 0.0
    share = min(1.0, max(0.0, share))
    return max(abs((x - y) - share * s) for x, y, s in zip(a, b, step))


def _blended(a, b, *paints):
    """``a`` 是 ``b`` 掺上 ``paints``（最多两种）调出来的，掺进去的比例都不为负：
    落在这几种颜色围成的那块地方（或者它的边上）。抗锯齿的边缘就是这样的混色。"""
    paints = [c for c in paints if c != b]
    if len(paints) < 2:
        return all(_mixed(a, b, c) for c in paints) if paints else _off_line(a, b, b) <= 3
    u = [y - x for x, y in zip(paints[0], b)]
    v = [y - x for x, y in zip(paints[1], b)]
    w = [y - x for x, y in zip(a, b)]
    uu, uv, vv = _dot(u, u), _dot(u, v), _dot(v, v)
    wu, wv = _dot(w, u), _dot(w, v)
    det = uu * vv - uv * uv
    if det > 1e-9 * uu * vv:
        first = (wu * vv - wv * uv) / det
        second = (wv * uu - wu * uv) / det
        if first >= 0 and second >= 0 and first + second <= 1:
            return all(abs(x - first * y - second * z) <= 3 for x, y, z in zip(w, u, v))
    return min(_off_line(a, b, paints[0]), _off_line(a, b, paints[1]), _off_line(a, *paints)) <= 3


class _Raster:
    """一张图的像素。四个通道各排成一列（按行），下标 = y * 宽 + x。"""

    def __init__(self, img):
        raw = memoryview(bytes(img.constBits()))
        self.w, self.h = img.width(), img.height()
        assert img.bytesPerLine() == self.w * 4, "行尾有填充：这儿的下标就不对了"
        self.a, self.r, self.g, self.b = raw[3::4], raw[2::4], raw[1::4], raw[0::4]
        self.rows = [bytes(raw[y * self.w * 4 : (y + 1) * self.w * 4]) for y in range(self.h)]

    def rgb(self, i):
        return (self.r[i], self.g[i], self.b[i])

    def at(self, x, y):
        """第 ``y`` 行第 ``x`` 列那个像素的颜色。"""
        return self.rgb(y * self.w + x)

    def around(self, i, reach):
        """离下标 ``i`` 不超过 ``reach`` 个像素的下标（出界的不算）。"""
        x, y = i % self.w, i // self.w
        return [
            yy * self.w + xx
            for yy in range(max(0, y - reach), min(self.h, y + reach + 1))
            for xx in range(max(0, x - reach), min(self.w, x + reach + 1))
        ]

    def solid(self):
        """不透明（alpha = 255）的下标。"""
        return {i for i, a in enumerate(self.a) if a == 255}

    def where(self, rgb):
        """正好是这个颜色的不透明像素的下标。"""
        return {i for i in self.solid() if (self.r[i], self.g[i], self.b[i]) == rgb}

    def changed(self, other):
        """和 ``other`` 不一样的像素的下标。"""
        out = set()
        for y, (mine, theirs) in enumerate(zip(self.rows, other.rows)):
            if mine != theirs:
                base = y * self.w
                out.update(
                    base + x
                    for x in range(self.w)
                    if mine[x * 4 : x * 4 + 4] != theirs[x * 4 : x * 4 + 4]
                )
        return out
