"""配饰怎么到手（behavior/unlocks.py）：条件判定的纯函数、跟着存档走的那一小段、
sim 里的接线（挑、摘、升级和第一次和过节时记牢、清掉相处记录后还在、存档往返）。

规矩只有一条：只有往上走的一边。有了就不会再没有，不看连续天数，没有倒计时。
"""

from __future__ import annotations

import time

import pytest
from conftest import Clock

from deskling.behavior.bond import FIRSTS, LEVELS, level_numbered
from deskling.behavior.festivals import Festival, FestivalEngine
from deskling.behavior.sim import PetSim
from deskling.behavior.story import StoryPlayer, load_stories
from deskling.behavior.unlocks import Wardrobe, is_unlocked, newly_granted, satisfied
from deskling.characters import accessories as registry
from deskling.characters.accessories import SLOT_HEAD, Accessory, Fit, Piece, Unlock
from deskling.core.events import EventBus
from deskling.state.store import PetState, StateStore
from deskling.ui.upkeep import Upkeep

# 内置的每一件怎么来。先后的次序就是衣柜里的次序
HOW = {
    "santa_hat": Unlock(),
    "red_scarf": Unlock(),
    "glasses": Unlock(first="first_chat"),
    "bow_tie": Unlock(first="first_morph"),
    "star_clip": Unlock(first="first_midnight"),
    "sunglasses": Unlock(first="first_festival"),
    "flower": Unlock(festival="valentine"),
    "crown": Unlock(festival="lantern_festival"),
    "backpack": Unlock(level=3),
    "beret": Unlock(level=4),
    "straw_hat": Unlock(level=5),
    "cape": Unlock(level=6),
    "hundred_badge": Unlock(story="ch6_badge"),
}
FRESH = ("santa_hat", "red_scarf")  # 刚领养就有的两件
FULL = tuple(HOW)  # 处到家人才算全


def the_day(month, day):
    """某个固定年份里这一天中午的时间戳（节日表按月-日算）。"""
    return time.mktime((1970, month, day, 12, 0, 0, 0, 0, -1))


def _builtin_beats():
    """内置剧情里全部片段的 id（unlock.story 写的要在这里面）。"""
    import json
    import pathlib

    root = (
        pathlib.Path(__file__).resolve().parent.parent
        / "src"
        / "deskling"
        / "resources"
        / "stories"
    )
    out = set()
    for path in sorted(root.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for beat in data.get("beats", []) if isinstance(data, dict) else []:
            if isinstance(beat, dict) and beat.get("id"):
                out.add(str(beat["id"]))
    return out


@pytest.fixture
def make(home, clean_env):
    """开一只刚领养的：记下每一次换配饰的事件。"""

    def build(**kw):
        clock = Clock()
        seen = []
        bus = EventBus()
        bus.subscribe("pet.outfit_changed", seen.append)
        kw.setdefault("festivals", FestivalEngine(events=(), enabled=True))
        sim = PetSim("cat", "f", True, clock=clock, bus=bus, **kw)
        return sim, seen, clock

    return build


def grow(sim, clock, level):
    """把 sim 处到第 ``level`` 级（陪伴点数没有每日上限），再让它记一遍到手的配饰。
    不用聊天、摸头去触发：那些会顺带记下「第一次」，掺进别的配饰。"""
    sim.bond.award("accompany", clock.now, units=LEVELS[level - 1].threshold - sim.bond.points)
    assert sim.bond.level.level == level
    sim.note_festival((), clock.now)


# ---------------------------------------------------------------- 纯函数
def test_no_condition_means_everyone_has_it():
    assert Unlock().always
    assert satisfied(Unlock(), level=0, firsts=(), visited=())
    assert is_unlocked(registry.find("santa_hat"), level=0, firsts=(), visited=())
    assert newly_granted([registry.find("santa_hat")], level=6, firsts=FIRSTS, visited=("a",)) == ()


def test_a_level_a_first_and_a_festival():
    far = registry.find("cape")
    assert not satisfied(far.unlock, level=5, firsts=FIRSTS, visited=("x",)), "差一级也不行"
    assert satisfied(far.unlock, level=6, firsts=(), visited=())
    assert satisfied(far.unlock, level=9, firsts=(), visited=()), "往后只会有更多的级"
    glasses = registry.find("glasses").unlock
    assert not satisfied(glasses, level=6, firsts=("first_pat",), visited=("x",))
    assert satisfied(glasses, level=1, firsts=("first_pat", "first_chat"), visited=())
    flower = registry.find("flower").unlock
    assert not satisfied(flower, level=6, firsts=FIRSTS, visited=("new_year",))
    assert satisfied(flower, level=1, firsts=(), visited=("new_year", "valentine"))


def test_once_unlocked_it_stays_unlocked():
    """判定和记下是两回事：``satisfied`` 只看此刻，``is_unlocked`` 才算数。"""
    beret = registry.find("beret")
    assert not satisfied(beret.unlock, level=1, firsts=(), visited=())
    assert is_unlocked(beret, level=1, firsts=(), visited=(), granted=("beret",))
    assert not is_unlocked(beret, level=1, firsts=(), visited=(), granted=("cape",))


def test_newly_granted_names_only_the_new_ones():
    items = registry.wardrobe()
    everything = dict(
        level=6, firsts=FIRSTS, visited=("valentine", "lantern_festival"), seen=("ch6_badge",)
    )
    assert newly_granted(items, granted=(), **everything) == tuple(
        name for name in HOW if name not in FRESH
    )
    assert newly_granted(items, granted=("beret", "nope"), **everything) == tuple(
        name for name in HOW if name not in (*FRESH, "beret")
    )
    assert newly_granted(items, granted=FULL, **everything) == ()
    assert newly_granted(items, level=1, firsts=(), visited=(), granted=()) == ()


def test_the_wardrobe_round_trips_and_shrugs_off_rubbish():
    wardrobe = Wardrobe()
    assert wardrobe.grant("beret") and not wardrobe.grant("beret") and not wardrobe.grant("")
    wardrobe.grant("cape")
    assert wardrobe.granted == ("beret", "cape") and wardrobe.to_dict() == {
        "granted": ["beret", "cape"]
    }
    assert Wardrobe.from_dict(wardrobe.to_dict()) == wardrobe
    assert Wardrobe.from_dict({"granted": ["a", "a", "", 3, None, ["x"], "b"]}).granted == (
        "a",
        "b",
    )
    for junk in (None, "x", 7, [], {"granted": "abc"}, {"granted": [3]}):
        assert Wardrobe.from_dict(junk) == Wardrobe(), junk


def test_level_numbered_is_asked_by_number_not_points():
    """配饰的条件写的是等级号：第 4 级是亲近，不是「7500 点」那一档的另一种问法。"""
    assert (level_numbered(4).level, level_numbered(4).name_zh) == (4, "亲近")
    assert [level_numbered(n).level for n in range(1, 7)] == [1, 2, 3, 4, 5, 6]
    assert level_numbered(0) == LEVELS[0] and level_numbered(-3) == LEVELS[0]
    assert level_numbered(99) == LEVELS[-1] and level_numbered(None) == LEVELS[0]
    assert level_numbered(1).threshold == 0


# ---------------------------------------------------------------- 内置的怎么来
def test_the_builtins_unlock_the_way_they_were_designed():
    assert {item.id: item.unlock for item in registry.wardrobe()} == HOW
    table = FestivalEngine()
    for item in registry.wardrobe():
        how = item.unlock
        assert sum(1 for value in (how.level, how.first, how.festival, how.story) if value) <= 1, (
            item.id
        )
        assert how.level != 1, f"{item.id}：写 1 级就是一直都有，不如不写"
        if how.first:
            assert how.first in FIRSTS, item.id
        if how.festival:
            assert table.find(how.festival) is not None, f"{item.id}：节日表里没有 {how.festival}"
        if how.story:
            assert how.story in _builtin_beats(), f"{item.id}：内置剧情里没有 {how.story}"
    assert all(registry.find(name).unlock.always for name in FRESH)
    # 摸头不挂任何一件：头一回摸到它就给东西，太急了
    assert not any(item.unlock.first == "first_pat" for item in registry.wardrobe())


def test_unlock_conditions_can_be_declared_in_a_pack():
    raw = {
        "id": "chef_hat",
        "slot": "head",
        "follow": "head",
        "zh": "小厨师帽",
        "en": "Chef hat",
        "unlock": {"level": 3},
        "pieces": [{"kind": "ellipse", "at": [0, -8], "r": [15, 9], "fill": "paper"}],
    }
    hat, issues = registry.accessory_from_dict(raw)
    assert issues == () and hat is not None and hat.unlock == Unlock(level=3)
    hat, issues = registry.accessory_from_dict(dict(raw, unlock={"level": 0}))
    assert hat is not None and issues == () and hat.unlock == Unlock(), "写 0 就是不设条件"
    for bad in ({"level": "3"}, {"level": True}, {"level": 100}, {"level": 2, "first": "a"}):
        hat, issues = registry.accessory_from_dict(dict(raw, unlock=bad))
        assert hat is not None and hat.unlock == Unlock() and issues, (
            bad,
            "写坏了当不设条件，照样装",
        )
    hat, issues = registry.accessory_from_dict(dict(raw, unlock="later"))
    assert hat is not None and hat.unlock == Unlock() and issues
    with pytest.raises(registry.AccessoryError, match="只能写一样"):
        registry.register(
            Accessory(
                id="greedy",
                slot=SLOT_HEAD,
                z=1,
                follow="head",
                zh="贪心",
                en="Greedy",
                default=Fit(art=(Piece("ellipse", r=(1.0, 1.0)),)),
                unlock=Unlock(level=2, first="first_chat"),
            )
        )
    with pytest.raises(registry.AccessoryError, match="first"):
        registry.register(
            Accessory(
                id="spaced",
                slot=SLOT_HEAD,
                z=1,
                follow="head",
                zh="带空格",
                en="Spaced",
                default=Fit(art=(Piece("ellipse", r=(1.0, 1.0)),)),
                unlock=Unlock(first="first chat"),
            )
        )


# ---------------------------------------------------------------- sim：挑、摘
def test_a_fresh_pet_can_only_pick_two(make):
    sim, seen, clock = make()
    assert sim.owned_accessories() == FRESH
    assert sim.wardrobe.granted == (), "一直就有的不用记"
    assert not sim.progress_dirty, "刚领养没什么要记的，不用写盘"
    assert sim.wear("head", "santa_hat") and sim.wear("neck", "red_scarf")
    assert [e.data["accessory"] for e in seen] == ["santa_hat", "red_scarf"]


def test_wearing_what_is_not_unlocked_changes_nothing(make):
    sim, seen, clock = make()
    for name in HOW:
        if name not in FRESH:
            assert sim.wear(registry.find(name).slot, name) is False, name
    assert sim.outfit == {} and seen == []
    assert not sim.progress_dirty, "挑不动就不算有变动，不用写盘"


def test_taking_off_is_always_allowed(make):
    """身上那件是老存档带过来的、此刻还没到手：照旧戴着，摘永远摘得了。"""
    sim, seen, clock = make(outfit={"head": "beret", "neck": "red_scarf"})
    assert sim.outfit == {"head": "beret", "neck": "red_scarf"}, "账不动"
    assert "beret" not in sim.owned_accessories()
    assert sim.take_off("head") is True and sim.take_off("head") is False
    assert [(e.data["slot"], e.data["accessory"]) for e in seen] == [("head", None)]
    assert sim.wear("head", "beret") is False, "摘了就挑不回去了"


# ---------------------------------------------------------------- sim：什么时候到手
def test_levels_bring_theirs_as_you_get_there(make):
    sim, _, clock = make()
    for level in (2, 3, 4, 5, 6):
        grow(sim, clock, level)
        have = {n for n, how in HOW.items() if how.level and how.level <= level}
        assert set(sim.owned_accessories()) == set(FRESH) | have, level
        assert set(sim.wardrobe.granted) == have, "到手了的记牢，只往上走"
        for name, slot in (
            ("backpack", "back"),
            ("beret", "head"),
            ("straw_hat", "head"),
            ("cape", "back"),
        ):
            assert sim.wear(slot, name) is (name in have), (level, name)
            assert sim.take_off(slot) is (name in have), (level, name)


def test_firsts_bring_theirs(make):
    sim, _, clock = make()
    sim.note_chat(clock.now)
    assert sim.owned_accessories() == (*FRESH, "glasses")
    sim.note_chat(clock.now + 1)
    assert sim.owned_accessories() == (*FRESH, "glasses"), "第一次只算一次"
    sim.set_character("duck", now=clock.now)
    assert sim.owned_accessories() == (*FRESH, "glasses", "bow_tie")
    assert sim.set_variant("m", now=clock.now) is True
    assert sim.owned_accessories() == (*FRESH, "glasses", "bow_tie"), "换形态不算换角色"
    sim.note_milestone("first_midnight", clock.now)
    sim.note_milestone("first_festival", clock.now)
    assert sim.owned_accessories() == (*FRESH, "glasses", "bow_tie", "star_clip", "sunglasses")
    sim.note_milestone("first_pat", clock.now)
    assert set(sim.owned_accessories()) == set(FRESH) | {
        "glasses",
        "bow_tie",
        "star_clip",
        "sunglasses",
    }, "摸头不挂配饰"
    assert set(sim.wardrobe.granted) == {"glasses", "bow_tie", "star_clip", "sunglasses"}


def test_festivals_bring_theirs(make):
    sim, _, clock = make()
    assert sim.note_festival(["valentine"], clock.now) is True
    assert sim.note_festival(["valentine"], clock.now) is False, "过过的节只记一次"
    assert sim.note_festival([], clock.now) is False
    assert sim.note_festival(["lantern_festival"], clock.now) is True
    assert sim.owned_accessories() == (*FRESH, "flower", "crown")
    assert sim.note_festival(["made_up_day"], clock.now) is True, "表外的节也记下：资源包的节日"
    assert sim.note_festival(["made_up_day", "valentine"], clock.now) is False
    assert sim.festivals.visited == ("valentine", "lantern_festival", "made_up_day")
    assert set(sim.wardrobe.granted) == {"flower", "crown"}


def test_a_festival_is_noted_while_it_is_on(home, clean_env):
    """陪它过过的节 = 应用开着、那个节日在档。第一拍不跑（它还在往里走），之后每 20 秒看一眼。"""
    table = (
        Festival(id="valentine", name="情人节", start="02-14", end="02-14"),
        Festival(id="made_up_day", name="随意", start="03-01", end="03-03"),
    )
    clock = Clock(the_day(2, 14))
    sim = PetSim("cat", "f", True, clock=clock, festivals=FestivalEngine(events=table))
    upkeep = Upkeep(sim, None, festivals=sim.festivals)
    assert sim.festivals.visited == ()
    upkeep.tick(clock.now)
    assert sim.festivals.visited == (), "启动后的第一拍不跑"
    clock.advance(21)
    upkeep.tick(clock.now)
    assert sim.festivals.visited == ("valentine",) and "flower" in sim.owned_accessories()
    clock.advance(86400)  # 过了那天：不再记新的
    upkeep.tick(clock.now)
    upkeep.tick(clock.now + 21)
    assert sim.festivals.visited == ("valentine",)
    # 节日关着的人：什么都不过，也就什么都不记
    sim.festivals.set_enabled(False)
    sim.festivals.load_dict({"visited": []})
    upkeep.tick(clock.now + 43)
    upkeep.tick(clock.now + 64)
    assert sim.festivals.visited == ()


def test_clearing_the_history_keeps_what_it_had(make):
    player = StoryPlayer(load_stories(lang="zh"))
    player.seen.append("ch6_badge")  # 「一百天」看完了，徽章到过手
    sim, _, clock = make(story=player)
    grow(sim, clock, 6)
    sim.note_chat(clock.now)
    sim.set_character("duck", now=clock.now)
    sim.note_milestone("first_midnight", clock.now)
    sim.note_milestone("first_festival", clock.now)
    sim.note_festival(["valentine", "lantern_festival"], clock.now)
    assert set(sim.owned_accessories()) == set(FULL)
    assert set(sim.wardrobe.granted) == set(FULL) - set(FRESH)
    sim.forget_data(["bond", "festivals"])
    assert sim.bond.level.level == 1 and sim.festivals.visited == (), "相处记录是清掉了"
    assert set(sim.owned_accessories()) == set(FULL), "到过手的不跟着退回去"
    assert set(sim.wardrobe.granted) == set(FULL) - set(FRESH)
    assert sim.wear("head", "straw_hat") is True
    # 相处记录还在、配饰还没到手的那几件：清了之后也不会凭空到手
    sim2, _, clock2 = make()
    grow(sim2, clock2, 2)
    sim2.forget_data(["bond"])
    assert sim2.owned_accessories() == FRESH and sim2.wardrobe.granted == ()


def test_it_survives_a_restart(make):
    sim, _, clock = make()
    grow(sim, clock, 5)
    sim.note_milestone("first_midnight", clock.now)
    again, _, _ = make(wardrobe=sim.wardrobe.to_dict())
    assert again.bond.level.level == 1 and again.bond.firsts == ()
    assert set(again.owned_accessories()) == set(FRESH) | {
        "backpack",
        "beret",
        "straw_hat",
        "star_clip",
    }
    assert again.wear("head", "cape") is False, "没到过手的不会凭空到手"
    assert again.wear("head", "straw_hat") is True


def test_an_old_save_whose_conditions_are_already_met_gets_them_on_load(make):
    """解锁是后来才加的：早就处熟了的人一升级就该能挑，不用再等一回。"""
    sim, _, clock = make(bond={"points": 7500, "firsts": ["first_chat"]}, festivals=None)
    assert set(sim.owned_accessories()) == set(FRESH) | {"backpack", "beret", "glasses"}
    assert set(sim.wardrobe.granted) == {"backpack", "beret", "glasses"}


def test_a_pack_accessory_unlocks_like_a_builtin(make, tmp_path):
    """资源包里声明的配饰和内置的一个待遇：写等级就按等级到。"""
    hat, issues = registry.accessory_from_dict(
        {
            "id": "chef_hat",
            "slot": "head",
            "follow": "head",
            "zh": "小厨师帽",
            "en": "Chef hat",
            "unlock": {"level": 3},
            "pieces": [{"kind": "ellipse", "at": [0, -8], "r": [15, 9], "fill": "paper"}],
        }
    )
    assert hat is not None and issues == ()
    registry.register(hat)
    try:
        sim, _, clock = make()
        assert "chef_hat" not in sim.owned_accessories() and sim.wear("head", "chef_hat") is False
        grow(sim, clock, 3)
        assert "chef_hat" in sim.owned_accessories() and sim.wear("head", "chef_hat") is True
    finally:
        registry.unregister("chef_hat")


# ---------------------------------------------------------------- 存档
def test_the_wardrobe_is_saved_with_the_rest(tmp_path, home):
    store = StateStore(tmp_path / "pet.json", clock=lambda: 1_800_000_000.0)
    state = store.load()
    assert state.wardrobe == {} and "wardrobe" not in state.to_dict(), "没到手的就不写这一段"
    state.wardrobe = Wardrobe(granted=("beret",)).to_dict()
    assert store.save(state)
    back = store.load()
    assert back.wardrobe == {"granted": ["beret"]}
    sim = PetSim("cat", "f", True, clock=Clock(), wardrobe=back.wardrobe)
    assert sim.wardrobe.granted == ("beret",) and sim.owned_accessories() == (*FRESH, "beret")
    state.wardrobe = {}
    assert store.save(state) and "wardrobe" not in store.path.read_text(encoding="utf-8")
    # 老存档（没有这一段）照样读
    old = {"schema_version": 2, "pet": {"character": "cat", "variant": "f"}, "sound": {}}
    assert PetState.from_dict(old).wardrobe == {}
    for junk in ({"granted": "abc"}, {"granted": [3]}, "x", 7, None):
        assert Wardrobe.from_dict(junk) == Wardrobe(), junk


def test_the_festival_record_is_saved_and_backfilled():
    """陪它过过的节记在节日那一段里；这一段是后来才有的，老存档按「打过招呼的节日」补上。"""
    engine = FestivalEngine(events=())
    assert engine.visited == () and engine.visit(["a", "b"]) is True
    assert engine.visit(["a"]) is False and engine.visit([None, "", 5]) is False
    assert engine.to_dict()["visited"] == ["a", "b"]
    again = FestivalEngine(events=())
    again.load_dict({"visited": ["a", "b", "a", "", 3, None, "c"]})
    assert again.visited == ("a", "b", "c")
    old = FestivalEngine(events=())
    old.load_dict({"greeted": {"new_year": "2000-01-01", "spring": "2000-01-02"}})
    assert old.visited == ("new_year", "spring"), "打过招呼的节日一定是陪它过的"
    blank = FestivalEngine(events=())
    blank.load_dict({"greeted": "new_year", "visited": "x"})
    assert blank.visited == ()
    blank.load_dict(None)
    assert blank.visited == ()


def test_festivals_have_names_in_both_languages():
    table = FestivalEngine()
    assert table.find("valentine").display_name("zh") == "情人节"
    assert table.find("valentine").display_name("en") == "Valentine's Day"
    assert table.find("valentine").display_name("en-US") == "Valentine's Day"
    for ev in table.active(the_day(2, 14)):
        assert ev.display_name("zh") and ev.display_name("en")
    assert Festival(id="x", name="甲", start="01-01", end="01-01").display_name("en") == "甲", (
        "没写英文名就用中文"
    )


def test_every_festival_in_the_table_has_an_english_name():
    for ev in FestivalEngine()._events:  # noqa: SLF001
        assert ev.name_en and ev.name_en != ev.name, ev.id
