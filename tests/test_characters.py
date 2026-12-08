"""角色注册表与角色定义的自检。"""

import pytest

from deskling.characters import base
from deskling.characters.base import (
    Character,
    CharacterError,
    Lines,
    Variant,
    default,
    find,
    get,
    ids,
    register,
    registered,
)
from deskling.render.poses import POSES, STATES

TEMP_ID = "unit_test_pet"  # 测试里登记又注销的角色


def make_character(character_id=TEMP_ID, **overrides):
    """一个合法的最小角色，可以按需改坏。"""
    spec = dict(
        id=character_id,
        name="测试宠",
        emoji="🧪",
        variants=(Variant("a", "甲", {}),),
        draw=lambda painter, pose, variant: None,
        lines=Lines(
            idle=("一",),
            land=("二",),
            sleep=("三",),
            wake=("四",),
            owner_back=("五",),
            greeting="六",
        ),
    )
    spec.update(overrides)
    return Character(**spec)


@pytest.fixture
def cleanup():
    yield
    base._REGISTRY.pop(TEMP_ID, None)


# ---------------------------------------------------------------- 内置角色
def test_builtin_characters_are_registered():
    assert set(ids()) >= {"cat", "duck", "penguin"}
    assert default().id == "duck"


def test_get_falls_back_to_default_for_unknown_ids():
    assert get("no-such-pet") is default()
    assert get(None) is default()
    assert find("no-such-pet") is None
    assert find("cat").id == "cat"


# ---------------------------------------------------------------- 显示名的语言回退
def test_display_name_falls_back_to_the_default_name(cleanup):
    base.register(make_character(names={"en": "Testy"}))
    ch = base.get(TEMP_ID)
    assert ch.display_name("en") == "Testy"
    assert ch.display_name("zh") == "测试宠"
    assert ch.display_name("fr") == "测试宠"  # 没登记的语言回退默认名


def test_variant_display_falls_back_to_the_default_name(cleanup):
    ch = make_character(variants=(Variant("a", "甲", {}, {"en": "Alpha"}),))
    base.register(ch)
    assert ch.variant("a").display("en") == "Alpha"
    assert ch.variant("a").display("zh") == "甲"


def test_variant_lookup_and_role_name():
    cat = get("cat")
    assert cat.variant("m").id == "m"
    assert cat.variant("f").name == "奶油猫妹妹"
    assert cat.variant("nope").id == cat.variant_ids[0]  # 不认识就退回第一个
    assert cat.has_variant("f") and not cat.has_variant("x")
    assert cat.role_name("m") == "橘猫弟弟"


def test_every_character_has_frames_for_every_state():
    for state in STATES:
        assert POSES[state]


def test_every_character_declares_what_ai_and_lines_need():
    for character in registered():
        assert character.check() == []
        assert character.catchphrase and character.persona and character.emoji
        assert len(character.variants) >= 2
        for variant in character.variants:
            assert variant.palette


# ---------------------------------------------------------------- 登记
def test_register_accepts_a_valid_character(cleanup):
    mine = make_character()
    assert register(mine) is mine
    assert find(TEMP_ID) is mine
    assert TEMP_ID in ids()


def test_duplicate_ids_are_rejected(cleanup):
    register(make_character())
    with pytest.raises(CharacterError, match="已被占用"):
        register(make_character(name="另一个"))
    assert find(TEMP_ID).name == "测试宠"


def test_duplicates_can_be_replaced_explicitly(cleanup):
    register(make_character())
    skin = make_character(name="皮肤版")
    register(skin, replace=True)
    assert find(TEMP_ID) is skin


@pytest.mark.parametrize(
    "overrides",
    [
        dict(id="Bad-ID"),  # id 只能小写
        dict(id="1abc"),
        dict(variants=()),  # 至少一个形态
        dict(variants=(Variant("a", "甲", {}), Variant("a", "乙", {}))),  # 形态 id 重复
        dict(variants=(Variant("A!", "甲", {}),)),  # 形态 id 非法
        dict(variants=(Variant("a", "", {}),)),  # 形态没名字
        dict(name=" "),
        dict(
            lines=Lines(
                idle=(),
                land=("二",),
                sleep=("三",),
                wake=("四",),
                owner_back=("五",),
                greeting="六",
            )
        ),
        dict(
            lines=Lines(
                idle=("一", "  "),
                land=("二",),
                sleep=("三",),
                wake=("四",),
                owner_back=("五",),
                greeting="六",
            )
        ),
        dict(
            lines=Lines(
                idle=("一",),
                land=("二",),
                sleep=("三",),
                wake=("四",),
                owner_back=("五",),
                greeting=" ",
            )
        ),
    ],
)
def test_check_catches_broken_definitions(cleanup, overrides):
    problems = make_character(**overrides).check()
    assert problems, overrides
    with pytest.raises(CharacterError, match="不合法"):
        register(make_character(**overrides))
    assert TEMP_ID not in ids()


# ---------------------------------------------------------------- 台词方案
def test_line_schemes_cover_both_languages():
    """台词方案是数据：resources/lines/<id>.json 每个角色一份，中英文都要齐。"""
    import json

    from deskling.core import paths

    for cid in ("cat", "duck", "penguin"):
        data = json.loads((paths.resource("lines") / f"{cid}.json").read_text(encoding="utf-8"))
        for lang in ("zh", "en"):
            pools = data[lang]
            for event in ("idle", "land", "sleep", "wake", "owner_back"):
                assert pools.get(event), (cid, lang, event)
            for event in ("come", "morph", "morph_variant"):
                assert pools.get(event), (cid, lang, event)  # 指令与变身的回应也是台词
            assert pools.get("greeting", "").strip(), (cid, lang)


def test_lines_come_from_the_scheme_not_the_code():
    from deskling.characters.base import load_lines, localized_lines

    duck = get("duck")
    assert duck.lines == load_lines("duck")  # 注册时读的就是方案文件，不是写死的
    assert localized_lines(duck, "en").greeting.startswith("Quack~")
    assert localized_lines(duck, "fr") == duck.lines  # 缺的语言回退角色自带的（中文）
    with pytest.raises(base.CharacterError):
        load_lines("duck", "fr")  # 方案里真没有这份语言就直接报错，别哑着上屏


def test_a_broken_scheme_fails_loudly(cleanup, monkeypatch, tmp_path):
    """方案文件坏了要在登记时就炸出来，不是到了屏幕上才哑掉。"""
    from deskling.core import paths

    monkeypatch.setattr(paths, "resource", lambda *parts: tmp_path.joinpath(*parts))
    (tmp_path / "duck.json").write_text("{ not json", encoding="utf-8")
    from deskling.characters import base

    with pytest.raises(base.CharacterError, match="台词方案读不到"):
        base.load_lines("duck")
