"""儿童节的幼年版：随程序发布的 kids 包、变回去的编排、吹泡泡的小动作。

幼年版是「替补一天」的：儿童节当天它变成小时候的样子，天一过换回来
（``PetSim.settle_kid`` 每轮对表，不用记账）。幼年版不进右键菜单——
不能被挑来长期当角色。
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from conftest import Clock, Recorder
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMenu

from deskling import packs
from deskling.behavior.sim import PetSim
from deskling.characters import base
from deskling.core.config import config_from_dict
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import render_frame

ROOT = Path(__file__).resolve().parents[1]
LITTLE = ("kid_cat", "kid_duck", "kid_penguin", "kid_fox")
ORIGINALS = ("cat", "duck", "penguin", "fox")


def _inked_pixels(frame) -> int:
    """这一帧里不透明的像素数。画出来了就不该是 0。"""
    alpha = frame.toImage().convertToFormat(QImage.Format.Format_Alpha8)
    return sum(1 for byte in bytes(alpha.constBits()) if byte)


@pytest.fixture
def kids_on(home):
    return packs.load_builtin(home)


def make_sim(clock, character="cat", variant="m", recorder=None):
    sim = PetSim(
        character,
        variant,
        config=config_from_dict({}, env={}),
        sink=recorder or Recorder(),
        rng=random.Random(7),
        clock=clock,
    )
    sim.PAUSE_CHANCE = 0.0
    return sim


# ---------------------------------------------------------------- 包与登记
def test_kids_pack_loads_without_issues(home, kids_on):
    assert kids_on == (), f"幼年包装载不该有毛病：{kids_on}"
    assert "kids" in {info.id for info in packs.builtin()}


def test_each_kid_points_at_a_real_original(kids_on):
    """四只幼年版都在登记表里，kid_of 指向真的存在的那只原型；原型不是幼年版。"""
    ids = set(base.ids())
    for kid_id in LITTLE:
        ch = base.find(kid_id)
        assert ch is not None, f"{kid_id} 没装上"
        assert ch.kid_of in ids, f"{kid_id} 的原型 {ch.kid_of!r} 不存在"
        assert ch.kid_of not in LITTLE, "原型不该也是幼年版"
        assert set(ch.variant_ids) == {"m", "f"}, f"{kid_id} 该有两个形态"


def test_originals_are_not_kids(kids_on):
    for cid in ORIGINALS:
        assert base.find(cid).kid_of == "", f"{cid} 不该是幼年版"


def test_kid_inherits_the_catchphrase(kids_on):
    """小时候的同一只：名字多个「小」字，口头禅一个字都不改（小冰冰也嘎唧）。"""
    for kid_id in LITTLE:
        kid = base.find(kid_id)
        origin = base.get(kid.kid_of)
        assert kid.catchphrase == origin.catchphrase, f"{kid_id} 的口头禅该跟着 {kid.kid_of}"
        assert origin.name in kid.name, f"{kid_id} 的名字里该有原型"


def test_kids_are_not_in_the_role_menu(qapp, kids_on):
    """右键菜单的「角色」里没有幼年版：它们只是替补一天，不能挑来长期当。
    原来那四只照旧在，一只不能少。"""
    from deskling.ui.menu import PetMenuBuilder

    def noop(*args, **kwargs):
        return None

    builder = PetMenuBuilder(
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
    menu = builder.build(None, base.get("cat"), "m", False)
    role_menu = menu.findChildren(QMenu)[0]
    names = [action.text() for action in role_menu.actions()]
    assert names == ["猫猫", "鸭鸭", "冰冰", "茸茸"], f"角色菜单不对：{names}"


# ---------------------------------------------------------------- 变回去的编排
def test_settle_kid_swaps_and_swaps_back(kids_on):
    clock = Clock()
    sim = make_sim(clock, "cat", "m")
    assert sim.settle_kid(True) is True
    assert sim.character_id == "kid_cat"
    assert sim.settle_kid(True) is False, "已经是幼年版，再对一次表不该动"
    assert sim.settle_kid(False) is True
    assert sim.character_id == "cat"
    assert sim.settle_kid(False) is False


def test_settle_kid_keeps_the_variant(kids_on):
    """变幼年、变回来，形态都留着：妹妹变完还是妹妹。"""
    clock = Clock()
    sim = make_sim(clock, "cat", "f")
    assert sim.settle_kid(True) is True
    assert (sim.character_id, sim.variant) == ("kid_cat", "f")
    assert sim.settle_kid(False) is True
    assert (sim.character_id, sim.variant) == ("cat", "f")


def test_booted_as_a_kid_it_still_settles(kids_on):
    """存档落在幼年版上、开机就是它：对表两边都不乱动，节后一轮换回来。"""
    clock = Clock()
    sim = make_sim(clock, "kid_cat", "m")
    assert sim.settle_kid(True) is False, "开机就是幼年版，儿童节当天不该动"
    assert sim.character_id == "kid_cat"
    assert sim.settle_kid(False) is True
    assert sim.character_id == "cat"


def test_settle_kid_without_a_kid_version(kids_on, monkeypatch):
    """哪天新来了没有幼年版的角色（这里假装猫的幼年版没登记）：过节也不动它。"""
    import deskling.behavior.sim as sim_module

    clock = Clock()
    sim = make_sim(clock, "cat", "m")
    monkeypatch.setattr(
        sim_module,
        "registered",
        lambda: [c for c in base.registered() if not c.kid_of],
    )
    assert sim.settle_kid(True) is False
    assert sim.character_id == "cat"


def test_save_left_as_a_kid_recovers_on_boot(kids_on):
    """昨天是儿童节、退出时还是幼年版：今天一开机对表就该换回来。"""
    clock = Clock()
    sim = make_sim(clock, "duck", "m")
    assert sim.settle_kid(True) is True
    assert sim.character_id == "kid_duck"  # 存档落成了幼年版
    fresh = make_sim(clock, sim.character_id, sim.variant)  # 带着这个角色重启
    assert fresh.character_id == "kid_duck"
    assert fresh.settle_kid(False) is True  # 今天不是儿童节：开机对表换回来
    assert fresh.character_id == "duck"


def test_kid_says_its_own_lines(kids_on):
    """变幼年之后台词也换成幼年版的：变身那一句就是它自己的 morph 栏。"""
    clock = Clock()
    rec = Recorder()
    sim = make_sim(clock, "cat", "m", recorder=rec)
    assert sim.settle_kid(True) is True
    assert any("变小猫" in text for text in rec.said), f"说的：{rec.said}"


# ---------------------------------------------------------------- 节日条目与小动作
def test_children_day_entry_turns_the_pet_little(kids_on):
    from deskling.behavior.festivals import _read_table

    table = _read_table(ROOT / "src/deskling/resources/festivals.json")
    days = [ev for ev in table if ev.kid]
    assert len(days) == 1, f"标了 kid 的节日应该只有儿童节：{[ev.id for ev in days]}"
    day = days[0]
    assert day.id == "children_day"
    assert day.idle == ("blow",), "这一天的发呆小动作是吹泡泡"


def test_blow_is_a_real_idle_action(kids_on):
    """「blow」在姿势表里：八帧一轮，鼓腮、撅嘴、眯眼笑，节拍是齐的。"""
    assert "blow" in STATES
    poses = POSES["blow"]
    assert len(poses) == 8
    assert poses[2]["mouth"] == "o" and poses[4]["mouth"] == "o"  # 撅嘴吹出去
    assert poses[5]["eye"] == "closed" and poses[6]["eye"] == "closed"  # 眯眼笑


def test_bubble_particles_live_and_die():
    """泡泡：往上飘、边飘边鼓，活过一阵、最后散干净。"""
    from deskling.behavior.particles import Bubble

    for _ in range(6):
        b = Bubble(80, 80, random.Random(3))
        assert b.alpha() == 1.0
        y0, s0 = b.y, b.size
        for _ in range(20):
            b.tick(0.05)
        assert b.y < y0 and b.size > s0, "泡泡该往上飘、变大"
        for _ in range(60):
            b.tick(0.05)
        assert b.alpha() == 0.0, "泡泡最后该散掉"


# ---------------------------------------------------------------- 都画得出来
@pytest.mark.parametrize("kid_id", list(LITTLE))
def test_every_kid_variant_draws(qapp, home, kids_on, kid_id):
    ch = base.find(kid_id)
    for vid in ch.variant_ids:
        frame = render_frame(ch, vid, POSES["idle"][0], dpr=2)
        assert not frame.isNull()
        assert _inked_pixels(frame) > 0, f"{kid_id}/{vid} 渲出来是空的"
    blow = render_frame(ch, ch.variant_ids[0], POSES["blow"][3], dpr=2)
    assert _inked_pixels(blow) > 0, f"{kid_id} 的吹泡泡帧是空的"


def test_kid_lines_are_short(kids_on):
    """幼年版的台词一句不超过 14 个字（中文全栏，children_day 的闲话另在节日表里）。"""
    for kid_id in LITTLE:
        path = ROOT / f"src/deskling/resources/packs/kids/characters/{kid_id}.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for value in data["lines"]["zh"].values():
            _check_short(value)


def _check_short(value):
    if isinstance(value, str):
        assert len(value) <= 14, f"超了 14 个字：{value}（{len(value)}）"
    elif isinstance(value, dict):
        for inner in value.values():
            _check_short(inner)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _check_short(item)
