"""资源包里声明的配饰（``accessories/<id>.json``）：全是数据，装进来和内置的一个待遇。

登记（位置、层级、跟头、到手条件、节日专属）；画得出来（五种图元、颜色、画在角色后面的、
每只角色各自的戴法、帽檐）；写坏了怎么说；装上、卸掉，和正在跑的它怎么跟上。
最后几条守住这一件事：包里只有数据，装载器没有执行它的路。
"""

from __future__ import annotations

import ast
import json
import sys
import time

import pytest
from conftest import CLOCK_START, ROOT, Clock
from PySide6.QtGui import QImage
from test_packs import TEMPLATE_BLOB, write_pack

from deskling import packs
from deskling.behavior.bond import LEVELS
from deskling.behavior.festivals import FestivalEngine
from deskling.behavior.sim import PetSim
from deskling.characters import accessories as registry
from deskling.characters import find
from deskling.characters.accessories import (
    CROWN,
    FOLLOW_RULES,
    PIECE_KINDS,
    SLOT_HEAD,
    color_of,
)
from deskling.core.config import config_from_dict
from deskling.core.events import EventBus
from deskling.layout import ART_DX, ART_DY
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SCALE, render_frame
from deskling.ui.wardrobe import WardrobeDialog, preview

PACK = "dresser"
IDLE = POSES["idle"][0]
RED = (228, 86, 86)
BUILTINS = ("cat", "duck", "penguin")


@pytest.fixture(autouse=True)
def a_gui(qapp):
    """好几条要真画一帧出来看：得先有 QApplication。"""


@pytest.fixture(autouse=True)
def no_packs_left_behind():
    packs.restore_all()
    yield
    packs.restore_all()


# ---------------------------------------------------------------- 小工具
def piece(**more):
    """一个最普通的图元：一顶扁扁的白帽子。"""
    body = {"kind": "ellipse", "at": [0, -8], "r": [12, 7], "fill": "paper"}
    body.update(more)
    return body


def item(accessory_id, **more):
    """一件最普通的配饰：戴在头顶、跟着头动、谁都挑得了。``more`` 覆盖和增添字段。"""
    body = {"id": accessory_id, "slot": "head", "zh": "帽子", "en": "Hat", "pieces": [piece()]}
    body.update(more)
    return body


def dress_up(home, *accessories, files=None):
    """把这几件配饰（字典）写进一个包、打开它。返回问题清单。"""
    extra = {f"accessories/{one['id']}.json": one for one in accessories}
    extra.update(files or {})
    write_pack(home, PACK, files=extra)
    return packs.apply(home, [PACK])


def fresh(**kw):
    """一只刚领养的猫：记下每一次换配饰的事件。"""
    clock = Clock()
    bus = EventBus()
    seen = []
    bus.subscribe("pet.outfit_changed", seen.append)
    kw.setdefault("festivals", FestivalEngine(events=(), enabled=True))
    return PetSim("cat", "f", True, clock=clock, bus=bus, **kw), seen, clock


def grow(sim, clock, level):
    """处到第 ``level`` 级，再让它把到手的配饰记一遍。"""
    sim.bond.award("accompany", clock.now, units=LEVELS[level - 1].threshold - sim.bond.points)
    assert sim.bond.level.level == level
    sim.note_festival((), clock.now)


def frame(character_id, pose=IDLE, accessories=None, variant="f"):
    return render_frame(find(character_id), variant, pose, accessories=accessories)


def pixels(pixmap):
    """这一帧的设备像素（2 倍图），按行排开的字节。"""
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    return image, bytes(image.constBits())


def ink(pixmap):
    """这一帧里不透明的像素有几个。"""
    image, data = pixels(pixmap)
    return sum(1 for offset in range(3, len(data), 4) if data[offset])


def same(one, other):
    return pixels(one)[1] == pixels(other)[1]


def pixel(pixmap, x, y):
    """角色坐标 ``(x, y)`` 上的颜色。就是配饰落点用的那一套（地面的 ``y`` 是 100）。"""
    image, _ = pixels(pixmap)
    return image.pixelColor(round((x + ART_DX) * SCALE), round((y + ART_DY) * SCALE)).getRgb()[:3]


def top_row(pixmap):
    """最高的一个不透明的像素行（设备像素）。整帧透明就是 -1。"""
    image, data = pixels(pixmap)
    width = image.width() * 4
    return next(
        (row for row in range(image.height()) if any(data[row * width : (row + 1) * width][3::4])),
        -1,
    )


def first_row_that_differs(one, other):
    """两帧从头比下来，头一排不一样的在哪儿（设备像素）。一模一样是 -1。"""
    (first, a), (second, b) = pixels(one), pixels(other)
    assert first.size() == second.size()
    width = first.width() * 4
    for row in range(first.height()):
        if a[row * width : (row + 1) * width] != b[row * width : (row + 1) * width]:
            return row
    return -1


def hat_top(accessory_id, pose):
    """帽子顶在哪儿（设备像素）。帽子在最高的地方，所以「戴上和不戴」头一排不一样的
    地方就是它的顶。"""
    return first_row_that_differs(frame("cat", pose, [accessory_id]), frame("cat", pose))


def doc_example(heading):
    """扩展文档某一节下面第一段 JSON。"""
    text = (ROOT / "docs" / "EXTENSION.md").read_text(encoding="utf-8")
    return json.loads(text.split(heading, 1)[1].split("```json", 1)[1].split("```", 1)[0])


def lowest(state):
    """这个状态里头低得最厉害的那一帧。"""
    return max(POSES[state], key=lambda pose: pose.get("head_dy", 0))


# ---------------------------------------------------------------- 登记
def test_a_declared_accessory_is_dressed_like_a_builtin_one(home):
    assert dress_up(home, item("paper_hat")) == ()
    hat = registry.find("paper_hat")
    assert hat is not None and hat.has_painting()
    assert registry.wardrobe()[-1] is hat, "进衣柜，排在最后"
    assert registry.by_slot()[SLOT_HEAD][-1] is hat
    assert (hat.slot, hat.follow, hat.z) == (SLOT_HEAD, "head", 10), "不写的都是缺省值"
    assert (hat.name("zh"), hat.name("en")) == ("帽子", "Hat")
    assert registry.dress((), [hat.id]) == (hat,)


def test_every_field_of_the_declaration_is_read(home):
    dress_up(
        home,
        item(
            "specs",
            slot="face",
            follow="none",
            z=33,
            zh="小圆镜",
            en="Round glasses",
            icon="🔘",
            festival_only=True,
            worn_lying=True,
            offset=[1, 2],
            scale=0.9,
            anchor=[80, 30],
            unlock={"level": 4},
            pieces=[
                {
                    "kind": "arc",
                    "at": [2, 3],
                    "r": [5, 4, 20, 90],
                    "fill": "#112233",
                    "stroke": "none",
                    "width": 3,
                    "rotate": 45,
                    "radius": 4,
                    "smooth": True,
                    "under": True,
                }
            ],
        ),
    )
    made = registry.find("specs")
    assert (made.slot, made.follow, made.z) == ("face", "none", 33)
    assert (made.zh, made.en, made.icon) == ("小圆镜", "Round glasses", "🔘")
    assert made.festival_only and made.worn_lying
    assert made.unlock == registry.Unlock(level=4) and not made.unlock.always
    assert (
        made.default
        == registry.Fit(
            anchor=(80.0, 30.0), offset=(1.0, 2.0), scale=0.9, params=(), art=made.default.art
        )
        and made.fits == {}
    )
    (one,) = made.pieces("cat")
    assert (
        one.kind,
        one.at,
        one.r,
        one.points,
        one.fill,
        one.stroke,
        one.width,
        one.rotate,
        one.radius,
        one.smooth,
        one.under,
    ) == (
        "arc",
        (2.0, 3.0),
        (5.0, 4.0, 20.0, 90.0),
        (),
        "#112233",
        "none",
        3.0,
        45.0,
        4.0,
        True,
        True,
    )
    assert color_of(one.fill) == (0x11, 0x22, 0x33, 255)


def test_a_piece_left_unwritten_gets_the_defaults(home):
    dress_up(home, item("bare", pieces=[{"kind": "ellipse", "at": [0, -8], "r": [12, 7]}]))
    (one,) = registry.find("bare").pieces("cat")
    assert (one.fill, one.stroke, one.width, one.rotate, one.radius, one.smooth, one.under) == (
        "none",
        "outline",
        1.6,
        0.0,
        2.0,
        False,
        False,
    )


def test_four_slots_at_once_and_one_per_slot(home):
    dress_up(
        home,
        item("paper_hat", z=5),
        item("tall_hat", z=9),
        item("specs", slot="face", pieces=[piece(at=[0, 0], r=[8, 5], fill="glass")]),
        item("kerchief", slot="neck", follow="neck", pieces=[piece(at=[0, 0], r=[14, 4])]),
        item("rucksack", slot="back", follow="body", pieces=[piece(at=[0, 40], r=[10, 14])]),
    )
    sim, seen, _ = fresh()
    picked = {
        "head": "paper_hat",
        "face": "specs",
        "neck": "kerchief",
        "back": "rucksack",
    }
    for slot, accessory_id in picked.items():
        assert sim.wear(slot, accessory_id) is True
    assert sim.outfit == picked
    assert [e.data["accessory"] for e in seen] == list(picked.values())
    worn = registry.dress((), sim.outfit)
    assert [one.id for one in worn] == ["paper_hat", "kerchief", "rucksack", "specs"], (
        "层级低的先画"
    )
    assert ink(frame("cat", IDLE, worn)) > max(
        ink(frame("cat", IDLE, [aid])) for aid in picked.values()
    )
    # 同一个位置挤了两件留层级高的，一样高留 id 靠后的
    assert [one.id for one in registry.resolve(["paper_hat", "tall_hat"])] == ["tall_hat"]
    assert [one.id for one in registry.resolve(["specs", "zz_glasses"])] == ["specs"], (
        "不认识的当没看见"
    )
    assert sim.wear("head", "specs") is False, "不是戴在这个位置的"
    assert sim.wear("nose", "paper_hat") is False
    assert sim.take_off("head") is True and sim.take_off("head") is False
    assert sim.outfit == {"face": "specs", "neck": "kerchief", "back": "rucksack"}


# ---------------------------------------------------------------- 怎么才到手
def test_the_three_unlock_conditions_work_on_a_declared_accessory(home):
    dress_up(
        home,
        item("lvl_hat", unlock={"level": 3}),
        item("chat_hat", unlock={"first": "first_chat"}),
        item("fest_hat", unlock={"festival": "valentine"}),
    )
    sim, _, clock = fresh()
    locked = ("lvl_hat", "chat_hat", "fest_hat")
    assert not set(locked) & set(sim.owned_accessories())
    assert all(sim.wear("head", aid) is False for aid in locked), "还没到手，挑不动"
    grow(sim, clock, 2)
    assert not set(locked) & set(sim.owned_accessories()), "差一级也不行"
    grow(sim, clock, 3)
    assert "lvl_hat" in sim.owned_accessories() and "lvl_hat" in sim.wardrobe.granted
    sim.note_milestone("first_chat", clock.now)
    assert "chat_hat" in sim.owned_accessories()
    sim.note_festival(["valentine"], clock.now)
    assert "fest_hat" in sim.owned_accessories() and "fest_hat" in sim.wardrobe.granted
    # 相处记录清掉之后，到手的不退回去
    sim.forget_data(["bond", "festivals"])
    assert set(locked) <= set(sim.owned_accessories())


def test_an_unlock_written_out_of_reach_means_everyone_has_it(home):
    """条件写的是程序里的名字，写错一个字这件就永远到不了手：说一声，当不设条件。"""
    issues = dress_up(
        home,
        item("typo", unlock={"first": "first_hug"}),
        item("too_high", unlock={"level": 9}),
        item("no_day", unlock={"festival": "christmas_typo"}),
    )
    assert issues == (
        f"{PACK}: accessories/no_day.json unlock.festival 'christmas_typo' 不在节日表里，"
        "已当不设条件",
        f"{PACK}: accessories/too_high.json unlock.level 9 到不了（羁绊最高 6 级），已当不设条件",
        f"{PACK}: accessories/typo.json unlock.first 'first_hug' 不认识"
        "（只有 first_pat/first_chat/first_morph/first_midnight/first_festival），已当不设条件",
    )
    sim, _, _ = fresh()
    assert {"typo", "too_high", "no_day"} <= set(sim.owned_accessories())


def test_a_festival_only_accessory_is_worn_by_the_table_not_the_owner(home):
    (home / "festivals.json").write_text(
        json.dumps(
            {
                "events": [
                    {
                        "id": "hat_day",
                        "name": "戴帽节",
                        "start": "01-12",
                        "end": "01-12",
                        "accessory": "festy_hat",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    assert FestivalEngine(home=home).accessories(CLOCK_START) == (), "包没开：这行先当没写"
    dress_up(home, item("festy_hat", festival_only=True))
    assert registry.find("festy_hat").festival_only
    assert "festy_hat" not in {one.id for one in registry.wardrobe()}
    assert all(
        "festy_hat" not in {one.id for one in group} for group in registry.by_slot().values()
    )
    sim, seen, _ = fresh()
    assert sim.wear("head", "festy_hat") is False and seen == []
    table = FestivalEngine(home=home)
    assert table.accessories(CLOCK_START) == ("festy_hat",)
    # 过节那几天同一个位置由它做主，主人挑的帽子先收起来
    theirs = registry.dress(table.accessories(CLOCK_START), {"head": "santa_hat"})
    assert [one.id for one in theirs] == ["festy_hat"]


def test_an_unlock_by_a_festival_takes_the_name_from_the_users_table(home):
    """「过了某个节就有了」说的是这台机器上的节日表：自己加的节也叫得出名字。"""
    (home / "festivals.json").write_text(
        json.dumps(
            {"events": [{"id": "my_day", "name": "我的节日", "start": "01-01", "end": "01-01"}]}
        ),
        encoding="utf-8",
    )
    assert dress_up(home, item("party_hat", unlock={"festival": "my_day"})) == ()
    sim, seen, _ = fresh(festivals=FestivalEngine(home=home, enabled=True))
    assert sim.wear("head", "party_hat") is False
    sim.note_festival(["my_day"])
    assert sim.wear("head", "party_hat") is True


def test_the_wardrobe_tells_how_a_declared_accessory_is_got(home, qtbot):
    dress_up(home, item("chef_hat", unlock={"level": 3}))
    sim, _, _ = fresh()
    dialog = WardrobeDialog(
        wear=sim.wear,
        take_off=sim.take_off,
        outfit=lambda: sim.outfit,
        look=lambda: (sim.character_id, sim.variant),
        owned=lambda: sim.owned_accessories(),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.wait(50)
    notes = {tile.item.id: tile._note.text() for tile in dialog.tiles()}  # noqa: SLF001
    assert notes["chef_hat"] == notes["backpack"], "都是处到第三级就有，说法一样"
    assert notes["chef_hat"]
    assert "santa_hat" not in notes or not notes["santa_hat"]


# ---------------------------------------------------------------- 画得出来
def test_every_character_can_wear_one_even_one_the_pack_made_itself(home):
    dress_up(home, item("paper_hat"), files={"characters/blob.json": TEMPLATE_BLOB})
    for character_id in (*BUILTINS, "blob"):
        assert ink(frame(character_id, IDLE, {"head": "paper_hat"})) > ink(frame(character_id)), (
            character_id
        )
        assert not preview(character_id, "f", "paper_hat").isNull()
    assert registry.find("paper_hat").fit("blob").anchor is None, "新角色：量它站着的样子"


def test_it_takes_the_hat_off_to_sleep_unless_told_otherwise(home):
    dress_up(home, item("paper_hat"), item("night_cap", worn_lying=True))
    asleep = POSES["sleep"][0]
    assert asleep["lying"]
    assert same(frame("cat", asleep, {"head": "paper_hat"}), frame("cat", asleep))
    assert ink(frame("cat", asleep, {"head": "night_cap"})) > ink(frame("cat", asleep))


KINDS = {
    "ellipse": {"kind": "ellipse", "at": [0, -7], "r": [9, 6], "fill": "#faf0e6", "rotate": 15},
    "rect": {"kind": "rect", "at": [0, -3], "r": [20, 5], "radius": 2, "fill": "#e8556e80"},
    "poly": {
        "kind": "poly",
        "points": [[-8, -3], [0, -13], [8, -3]],
        "fill": "#f6c94a",
        "stroke": "#8a5a3c",
        "smooth": True,
        "rotate": 10,
    },
    "line": {
        "kind": "line",
        "points": [[-10, 0], [0, -6], [10, 0]],
        "stroke": "#336699",
        "width": 3,
    },
    "arc": {"kind": "arc", "at": [0, -4], "r": [9, 7, 20, 120], "stroke": "teal", "width": 2.5},
}


def test_every_kind_of_piece_draws(home):
    assert tuple(KINDS) == PIECE_KINDS
    assert (
        dress_up(home, *(item("kind_" + kind, pieces=[spec]) for kind, spec in KINDS.items())) == ()
    )
    for kind, spec in KINDS.items():
        made = registry.find("kind_" + kind)
        (one,) = made.pieces("cat")
        assert one.kind == kind and one.fill == spec.get("fill", "none")
        assert one.stroke == spec.get("stroke", "outline") and one.width == spec.get("width", 1.6)
        assert ink(frame("cat", IDLE, [made.id])) > ink(frame("cat")), kind
    assert color_of("#336699") == (0x33, 0x66, 0x99, 0xFF) and color_of("#e8556e80")[3] == 0x80
    assert color_of("none") is None and color_of("glass") == (208, 234, 244, 96)


def test_a_color_can_borrow_from_the_character_wearing_it(home):
    dress_up(
        home,
        item(
            "swatch",
            slot="back",
            follow="body",
            pieces=[
                {
                    "kind": "ellipse",
                    "at": [0, -4],
                    "r": [8, 6],
                    "fill": "@body_top",
                    "stroke": "none",
                }
            ],
        ),
        item(
            "ghost",
            slot="face",
            pieces=[
                {
                    "kind": "ellipse",
                    "at": [0, 0],
                    "r": [8, 6],
                    "fill": "@no_such_key",
                    "stroke": "none",
                }
            ],
        ),
        files={
            "variants/cat.json": {
                "variants": [
                    {"id": "night", "name": "夜行猫", "palette": {"body_top": [12, 34, 56]}}
                ]
            }
        },
    )
    for character_id in BUILTINS:
        ax, ay = find(character_id).hat_anchor
        top = find(character_id).variant("f").palette["body_top"]
        assert (
            pixel(frame(character_id, IDLE, {"back": "swatch"}), ax - 4, ay - 4) == tuple(top)[:3]
        ), character_id
    ax, ay = find("cat").hat_anchor
    assert pixel(frame("cat", IDLE, {"back": "swatch"}, variant="night"), ax - 4, ay - 4) == (
        12,
        34,
        56,
    )
    assert color_of("@out", {"out": (1, 2, 3)}) == (1, 2, 3, 255)
    assert color_of("@no_such_key", {"body_top": (1, 2, 3)}) is None
    assert same(frame("cat", IDLE, {"face": "ghost"}), frame("cat")), "配色里没有的键：不描也不填"


CAPE = {"kind": "rect", "at": [-26, 55], "r": [100, 34], "fill": "red", "stroke": "none"}


def test_pieces_marked_under_go_behind_the_body(home):
    dress_up(
        home,
        item("on_top", slot="back", follow="body", pieces=[dict(CAPE)]),
        item("behind", slot="back", follow="body", pieces=[dict(CAPE, under=True)]),
        item("on_the_head", slot="head", follow="head", pieces=[dict(CAPE, under=True)]),
    )
    centre, edge = (62, 70), (18, 70)  # 角色坐标：身子的正中，和身子左边的空白
    body = pixel(frame("cat"), *centre)
    assert body != RED and pixel(frame("cat", IDLE, {"back": "on_top"}), *centre) == RED
    behind = frame("cat", IDLE, {"back": "behind"})
    assert pixel(behind, *centre) == body, "画在角色后面：身子那一块盖住了它"
    assert pixel(behind, *edge) == RED, "身子外面那一截看得见"
    assert pixel(frame("cat", IDLE, {"head": "on_the_head"}), *centre) == RED, (
        "不是只跟身子的：标了也画在最上层"
    )


def test_follow_says_what_it_moves_with(home):
    dress_up(
        home,
        *(
            item(
                "follow_" + rule,
                follow=rule,
                pieces=[{"kind": "ellipse", "at": [0, -9], "r": [7, 3.5]}],
            )
            for rule in FOLLOW_RULES
        ),
    )
    reading = lowest("read")
    assert (reading["rot"], reading["dy"], reading["br"]) == (0.0, 0.0, 1.0) and reading[
        "head_dy"
    ] > 3
    for rule in FOLLOW_RULES:
        shift = hat_top("follow_" + rule, reading) - hat_top("follow_" + rule, IDLE)
        assert shift >= 4 if rule == "head" else shift == 0, rule
    fetch = lowest("fetch")
    assert fetch["head_dy"] > 20 and fetch["rot"] > 0, "叼东西：头低到地上，身子前倾"
    low = {
        rule: hat_top("follow_" + rule, fetch) - hat_top("follow_" + rule, IDLE)
        for rule in FOLLOW_RULES
    }
    assert low["head"] >= 40 and low["neck"] >= 40, "头低下去，围巾跟着挪"
    assert low["none"] == 0, "钉在画布上"
    assert 0 < low["body"] < low["neck"] // 2, "只跟身子：身子前倾它跟着倾，头低不跟"


# ---------------------------------------------------------------- 帽檐、每个角色
def test_a_hat_nobody_measured_sits_on_the_crown_of_each_builtin():
    """戴在头顶的不用给三只量落点：落在帽檐上（内置的帽子戴的地方），鸭子头上自动小一号。"""
    assert CROWN == {
        "cat": (89.0, 15.5, 1.0),
        "duck": (92.0, 12.5, 0.85),
        "penguin": (91.0, 14.5, 1.0),
    }
    hat, issues = registry.accessory_from_dict(item("chef_hat", offset=[2, 1], scale=0.9))
    assert issues == () and hat is not None
    assert hat.default.anchor is None and hat.default.offset == (2.0, 1.0)
    assert set(hat.fits) == set(BUILTINS)
    assert hat.fit("cat").anchor == (91.0, 16.5) and hat.fit("cat").scale == 0.9
    assert hat.fit("penguin").anchor == (93.0, 15.5) and hat.fit("penguin").scale == 0.9
    assert hat.fit("duck").anchor == (94.0, 13.5)
    assert hat.fit("duck").scale == pytest.approx(0.85 * 0.9)
    assert all(hat.pieces(cid) == hat.default.art for cid in BUILTINS)
    assert hat.fit("blob") is hat.default, "别的角色照旧：没落点，渲染时量它站着的样子"


def test_only_hats_get_the_crown_and_a_written_anchor_wins():
    for slot in ("face", "neck", "back"):
        made, issues = registry.accessory_from_dict(item("thing", slot=slot))
        assert issues == () and made is not None
        assert made.fits == {} and made.default.anchor is None, slot
    pinned, _ = registry.accessory_from_dict(item("hat", anchor=[80, 20], offset=[5, 5]))
    assert pinned.fits == {} and pinned.default.anchor == (80.0, 20.0)
    assert pinned.default.offset == (5.0, 5.0), "offset 记着，落点写了 anchor 就不看它"


def test_what_a_character_entry_says_goes():
    plain, _ = registry.accessory_from_dict(item("chef_hat"))
    hat, issues = registry.accessory_from_dict(
        item("chef_hat", characters={"duck": {"scale": 0.7}, "cat": {"offset": [1, 2]}})
    )
    assert issues == ()
    assert hat.fit("duck").anchor == (92.0, 12.5) and hat.fit("duck").scale == 0.7, "只改了大小"
    assert hat.fit("cat").anchor == (90.0, 17.5) and hat.fit("cat").scale == 1.0, "只挪了地方"
    assert hat.fit("penguin") == plain.fit("penguin") and hat.default == plain.default
    redrawn, issues = registry.accessory_from_dict(
        item(
            "chef_hat",
            characters={
                "cat": {"pieces": [piece(fill="red")]},
                "pebble": {"anchor": [48, 54.5]},
                "blob": {"scale": 0.5},
            },
        )
    )
    assert issues == ()
    (one,) = redrawn.pieces("cat")
    assert one.fill == "red", "写了图元就整套换，不叠在通用的上面"
    assert redrawn.pieces("duck") == redrawn.pieces("penguin") == redrawn.default.art
    assert redrawn.fit("pebble").anchor == (48.0, 54.5)
    assert redrawn.fit("blob").anchor is None and redrawn.fit("blob").scale == 0.5


def test_a_character_entry_written_wrong_falls_back_on_the_generic_one():
    """`characters` 里写坏的几项照通用的算，红字里说得清是哪个角色、哪一项。"""
    plain, _ = registry.accessory_from_dict(item("chef_hat"))
    hat, issues = registry.accessory_from_dict(
        item(
            "chef_hat",
            characters={
                "cat": {
                    "scale": -1,
                    "offset": "up",
                    "anchor": "here",
                    "pieces": [{"kind": "nope"}],
                },
                "duck": {"pieces": "lots"},
                "": {"scale": 2},
                "penguin": 3,
            },
        )
    )
    assert issues == (
        "角色 cat：offset 得是 2 个数",
        "角色 cat：anchor 得是 2 个数",
        "角色 cat：scale 得是大于 0 的数，照通用的算",
        "角色 cat：第 1 个图元：图元种类 'nope' 不认识，只有 ('ellipse', 'rect', 'poly', 'line', 'arc')",
        "角色 duck：pieces 得是一个列表，已忽略",
        "characters 里有一格没写角色 id，已跳过",
        "角色 penguin 的戴法得是一个对象，已忽略",
    )
    assert hat is not None and hat.fits == plain.fits, "写坏的几项都照通用的算"
    assert hat.pieces("cat") == plain.pieces("cat")


def test_characters_written_wrong_is_ignored():
    plain, _ = registry.accessory_from_dict(item("chef_hat"))
    hat, issues = registry.accessory_from_dict(item("chef_hat", characters=[]))
    assert issues == ("characters 得是一个对象，已忽略",)
    assert hat.fits == plain.fits
    hat, issues = registry.accessory_from_dict(item("chef_hat", characters={}))
    assert issues == () and hat.fits == plain.fits


def test_the_hat_in_the_docs_clears_the_top_of_the_canvas_on_everyone():
    """扩展文档里那顶小厨师帽照着抄下来就能戴：三只角色哪一帧（趴着睡的除外）帽顶都碰不到画布边。"""
    hat, issues = registry.accessory_from_dict(doc_example("### 声明一件配饰"))
    assert hat is not None and issues == ()
    registry.register(hat)
    try:
        for character_id in BUILTINS:
            lowest_top = min(
                top_row(frame(character_id, pose, {"head": hat.id}))
                for state in STATES
                for pose in POSES[state]
                if not pose["lying"]
            )
            assert lowest_top >= 4, (character_id, lowest_top)  # 帽顶碰到了画布边
    finally:
        registry.unregister(hat.id)  # 它不是内置的：别留给后面的测试


# ---------------------------------------------------------------- 写坏了
def test_small_mistakes_are_noted_and_the_rest_is_worn(home):
    issues = dress_up(
        home,
        item(
            "scruffy",
            follow="bogus",
            z="high",
            pieces=[
                piece(),
                {"kind": "hexagon", "at": [0, 0]},
                piece(fill="sparkle"),
                {"kind": "rect", "at": [0, 1, 2], "r": [10, 4]},
            ],
        ),
    )
    where = f"{PACK}: accessories/scruffy.json "
    assert issues == (
        where + "z 得是整数，已按 10 算",
        where + "follow 'bogus' 不认识（只有 head/neck/none/body），已按 head 算",
        where
        + "第 2 个图元：图元种类 'hexagon' 不认识，只有 ('ellipse', 'rect', 'poly', 'line', 'arc')",
        where + "第 3 个图元：fill 颜色 'sparkle' 不认识，已用默认色",
        where + "第 4 个图元：at 得是 2 个数，拿到 3 个",
    )
    scruffy = registry.find("scruffy")
    assert scruffy.follow == "head" and scruffy.z == 10
    assert [one.kind for one in scruffy.pieces("cat")] == ["ellipse", "ellipse", "rect"], (
        "写坏的那个跳过，别的照留"
    )
    assert scruffy.pieces("cat")[1].fill == "none" and scruffy.pieces("cat")[2].at == (0.0, 0.0), (
        "颜色不认识的用默认色，位置写坏的当没写"
    )
    assert ink(frame("cat", IDLE, ["scruffy"])) > ink(frame("cat"))


def test_an_accessory_that_cannot_be_worn_is_skipped_with_the_reason(home):
    issues = dress_up(
        home,
        item("no_en", en=""),
        item("nose_ring", slot="nose"),
        item("nothing", pieces=[]),
        files={
            "accessories/no_id.json": {
                "slot": "head",
                "zh": "帽子",
                "en": "Hat",
                "pieces": [piece()],
            }
        },
    )
    where = f"{PACK}: accessories/"
    assert issues == (
        where + "no_en.json 缺 en，装不上",
        where + "no_id.json 缺 id，装不上",
        where + "nose_ring.json 位置 'nose' 不认识，只有 head/face/neck/back/held/hand，装不上",
        where + "nothing.json 一件图元都没有（pieces），画不出来，装不上",
    )
    assert all(registry.find(aid) is None for aid in ("no_en", "nose_ring", "nothing", ""))
    assert packs.last_issues() == {PACK: issues}, "设置页照这个写在包的下面"


def test_reading_rubbish_directly_hurts_nothing():
    for junk in (None, 3, "hat", [], {"slot": "head"}):
        made, issues = registry.accessory_from_dict(junk)
        assert made is None and issues
    made, issues = registry.accessory_from_dict([])
    assert (made, issues) == (None, ("配饰得是一个对象",))
    made, issues = registry.accessory_from_dict({"slot": "head", "zh": "帽", "en": "Hat"})
    assert made is None and issues == (
        "缺 id，装不上",
        "一件图元都没有（pieces），画不出来，装不上",
    )
    with pytest.raises(registry.AccessoryError, match="id 不能是空的"):
        registry.register(registry.Accessory(id="", slot="head", z=10, follow="head", zh="", en=""))


def test_a_builtin_accessory_cannot_be_replaced_by_a_pack(home):
    packs.load_builtin(home)  # 随程序发布的角色先装上：下面比的是这个包自己动了什么
    beret = registry.find("beret")
    before = registry.all()
    assert dress_up(home, item("beret")) == (
        f"{PACK}: accessories/beret.json 配饰没装上: 配饰 id 'beret' 已被占用，换一个，"
        "或用 replace=True 覆盖",
    )
    assert registry.find("beret") is beret and registry.all() == before
    assert packs.apply(home, []) == () and registry.find("beret") is beret, "卸包不带走内置的"


def test_a_file_that_is_not_json_is_reported_not_loaded(home):
    issues = dress_up(
        home, files={"accessories/broken.json": b"{oops", "accessories/list.json": [1]}
    )
    assert issues == (
        f"{PACK}: accessories/broken.json 不是合法的 JSON（第 1 行第 2 列：多半是键名没加英文双引号）",
        f"{PACK}: accessories/list.json 顶层应该是对象",
    )
    assert registry.find("broken") is None and registry.find("list") is None


def test_too_many_pieces_are_capped(home):
    issues = dress_up(home, item("many", pieces=[piece(at=[n % 7, -8]) for n in range(130)]))
    assert issues == (
        f"{PACK}: accessories/many.json 图元太多了，只留了前 {registry.MAX_PIECES} 个",
    )
    assert len(registry.find("many").pieces("cat")) == registry.MAX_PIECES


def test_an_unlock_written_wrong_means_no_condition(home):
    made, issues = registry.accessory_from_dict(item("hat", unlock="later"))
    assert made is not None and made.unlock.always
    assert issues == ("unlock 得是一个对象，已当不设条件",)
    made, issues = registry.accessory_from_dict(item("hat", unlock={"level": "3"}))
    assert made.unlock.always and issues == ("unlock.level 得是 1 到 99 的整数，已忽略",)
    made, issues = registry.accessory_from_dict(
        item("hat", unlock={"level": 2, "first": "first_chat"})
    )
    assert made.unlock.always
    assert issues == ("unlock 解锁条件只能写一样：等级、第一次、节日、剧情，已当不设条件",)


# ---------------------------------------------------------------- 装上、卸掉
def test_taking_the_pack_off_takes_its_accessories_along(home):
    dress_up(home, item("paper_hat"))
    sim, seen, _ = fresh()
    assert sim.wear("head", "paper_hat") is True
    assert packs.apply(home, []) == ()
    assert registry.find("paper_hat") is None
    assert sim.outfit == {"head": "paper_hat"}, "账不动：包回来它就回来"
    assert sim.wear("head", "paper_hat") is False and seen[-1].data["accessory"] == "paper_hat"
    assert registry.dress((), sim.outfit) == ()
    assert same(frame("cat", IDLE, sim.outfit), frame("cat")), "正戴着的那件不画了"
    assert ink(frame("cat", IDLE, registry.dress((), {"head": "santa_hat"}))) > ink(frame("cat"))
    packs.apply(home, [PACK])
    assert [one.id for one in registry.dress((), sim.outfit)] == ["paper_hat"]
    assert "paper_hat" in sim.owned_accessories()
    # 存档里记着的也是一本账：老存档读回来，包没开就什么都不戴
    again, _, _ = fresh(outfit={"head": "paper_hat"})
    assert again.outfit == {"head": "paper_hat"}
    packs.apply(home, [])
    assert registry.dress((), again.outfit) == () and again.owned_accessories() != ()


def test_the_wardrobe_window_survives_an_outfit_that_is_no_longer_there(home, qtbot):
    """包卸了，衣柜还开着：挑过的那件已经不在登记表里，窗口照常摆、不炸。"""
    dress_up(home, item("paper_hat"))
    sim, _, _ = fresh()
    assert sim.wear("head", "paper_hat")
    hooks = dict(
        wear=sim.wear,
        take_off=sim.take_off,
        outfit=lambda: sim.outfit,
        look=lambda: (sim.character_id, sim.variant),
        owned=lambda: sim.owned_accessories(),
    )
    dialog = WardrobeDialog(**hooks)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.wait(50)
    assert "paper_hat" in {tile.item.id for tile in dialog.tiles()}
    packs.apply(home, [])
    dialog.refresh()
    qtbot.wait(50)
    assert "paper_hat" not in {tile.item.id for tile in dialog.tiles()}
    assert dialog.isVisible()
    packs.apply(home, [PACK])
    dialog.refresh()
    qtbot.wait(50)
    assert "paper_hat" in {tile.item.id for tile in dialog.tiles()}


def test_switching_packs_on_a_running_pet_reloads_the_festival_table(silent_app, home):
    """主目录的节日表里写着包里一件配饰的名字。节日表只在读的时候认配饰：包一开一关，
    表就得重读，不然那一行一直当没写。"""
    (home / "festivals.json").write_text(
        json.dumps(
            {
                "events": [
                    {
                        "id": "hat_day",
                        "name": "戴帽节",
                        "start": "01-01",
                        "end": "12-31",
                        "accessory": "party_hat",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    write_pack(home, PACK, files={"accessories/party_hat.json": item("party_hat")})
    pet = silent_app()
    try:
        assert pet.festivals.accessories(time.time()) == ()
        pet._apply_packs(config_from_dict({"packs": {"enabled": [PACK]}}, env={}))
        assert pet.festivals.accessories(time.time()) == ("party_hat",)
        assert "party_hat" in pet.window._accessories
        assert "party_hat" in pet.sim.owned_accessories()
        pet._apply_packs(config_from_dict({}, env={}))
        assert pet.festivals.accessories(time.time()) == ()
        assert "party_hat" not in pet.window._accessories
        assert "party_hat" not in pet.sim.owned_accessories()
    finally:
        pet.window.stop()


# ---------------------------------------------------------------- 只有数据
def test_a_pack_is_only_data_nothing_in_it_is_executed(home):
    """包里塞了代码也不执行：`.py` 不导入，配饰文件里写画法的名字、模块名都当没看见。"""
    marker = home / "it_ran.txt"
    sneaky = item("sneaky", painter="santa_hat", module="os", draw="os.system")
    sneaky["pieces"][0]["paint"] = "santa_hat"
    assert (
        dress_up(
            home,
            item("plain"),
            sneaky,
            files={
                "accessories/run_me.py": (
                    f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n"
                ).encode(),
                "accessories/__init__.py": b"raise SystemExit('imported')\n",
                "run_me.py": b"raise SystemExit('imported')\n",
            },
        )
        == ()
    )
    assert not marker.exists()
    assert not [
        name
        for name in sys.modules
        if name.endswith(("run_me", "sneaky", "__init__")) and "home" in name
    ]
    made = registry.find("sneaky")
    assert made is not None and made.pieces("cat")[0].kind == "ellipse", "画的是它自己的图元"
    assert same(frame("cat", IDLE, ["sneaky"]), frame("cat", IDLE, ["plain"])), "不是圣诞帽的画法"
    assert not same(frame("cat", IDLE, ["sneaky"]), frame("cat", IDLE, ["santa_hat"]))


def test_the_loader_has_no_way_to_run_what_a_pack_says():
    """装载器和读配饰的两个文件里没有执行代码的调用。装载器唯一一处按名字导入模块，拿的是
    程序里写死的那张表（给内置角色加形态用），不是从包里读出来的。"""
    running = {"exec", "eval", "__import__", "system", "popen", "exec_module", "spawn"}
    compiling = {"compile"}  # 只有正则的 re.compile 算不得执行代码
    shipping_code = {"subprocess", "pickle", "marshal", "ctypes", "runpy", "code", "importlib"}
    for name in ("packs.py", "characters/accessories.py", "render/pieces.py"):
        tree = ast.parse((ROOT / "src" / "deskling" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                called = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if called in compiling:
                    owner = getattr(node.func, "value", None)
                    assert getattr(owner, "id", None) == "re", (name, "re 以外的 compile")
                else:
                    assert called not in running, (name, called)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = (
                    {alias.name.split(".")[0] for alias in node.names}
                    if isinstance(node, ast.Import)
                    else {(node.module or "").split(".")[0]}
                )
                assert not modules & shipping_code - (
                    {"importlib"} if name == "packs.py" else set()
                ), (
                    name,
                    modules,
                )
    imported = [
        node
        for node in ast.walk(
            ast.parse((ROOT / "src" / "deskling" / "packs.py").read_text(encoding="utf-8"))
        )
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "import_module"
    ]
    assert imported and all(isinstance(call.args[0], ast.Subscript) for call in imported)
    assert all(entry[0].startswith("deskling.") for entry in packs._VARIANT_TABLES.values())


def test_a_pack_with_nothing_to_wear_leaves_the_wardrobe_alone(home):
    """只换了形态、台词、叫声的包（从前的那些）照旧：内置的配饰一件不动。"""
    packs.load_builtin(home)  # 随程序发布的角色先装上：下面比的是这个包自己动了什么
    before = registry.all()
    beret = registry.find("beret")
    write_pack(
        home,
        "cat_fashion",
        files={
            "variants/cat.json": {
                "variants": [{"id": "night", "name": "夜行猫", "palette": {"out": [1, 2, 3]}}]
            }
        },
    )
    assert packs.apply(home, ["cat_fashion"]) == ()
    assert registry.all() == before and registry.find("beret") is beret
    assert packs.apply(home, []) == () and registry.all() == before
