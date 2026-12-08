"""资源包：扫描、装载、卸载、冲突与恢复。坏包不能致命，卸载必须干净。"""

import json
from pathlib import Path

import pytest

from deskling import packs
from deskling.audio import synth
from deskling.audio.player import SoundPlayer
from deskling.characters import base, find, get, registered
from deskling.characters.cat import _DECOR as CAT_DECOR
from deskling.characters.cat import CAT_PALS
from deskling.characters.duck import _DECOR as DUCK_DECOR
from deskling.characters.duck import DUCK_PALS
from deskling.characters.penguin import _DECOR as PENGUIN_DECOR
from deskling.characters.penguin import PENGUIN_PALS
from deskling.core.config import config_from_dict
from deskling.render import sprites
from deskling.render.poses import POSES, STATES
from deskling.render.sprites import SpriteBank, render_frame


@pytest.fixture(autouse=True)
def clean_global_state():
    """每个用例前后都把包动过的全局态拍平，用例之间互不污染。"""
    yield
    packs.restore_all()
    base._REGISTRY.clear()
    base._REGISTRY.update(_SNAPSHOT_REGISTRY)
    base._LINES_SOURCES.clear()
    CAT_PALS.clear()
    CAT_PALS.update(_SNAPSHOT_CAT_PALS)
    CAT_DECOR.clear()
    CAT_DECOR.update(_SNAPSHOT_CAT_DECOR)
    DUCK_PALS.clear()
    DUCK_PALS.update(_SNAPSHOT_DUCK_PALS)
    DUCK_DECOR.clear()
    DUCK_DECOR.update(_SNAPSHOT_DUCK_DECOR)
    PENGUIN_PALS.clear()
    PENGUIN_PALS.update(_SNAPSHOT_PENGUIN_PALS)
    PENGUIN_DECOR.clear()
    PENGUIN_DECOR.update(_SNAPSHOT_PENGUIN_DECOR)
    sprites._banks.clear()  # 登记了新角色、改了配色：精灵图要重建，别拿着旧帧
    synth._VOICES.clear()
    synth._VOICES.update(_SNAPSHOT_VOICES)
    synth._RECIPES.clear()
    synth._RECIPES.update(_SNAPSHOT_RECIPES)
    synth._EXTRA_VERSIONS.clear()


_SNAPSHOT_REGISTRY = dict(base._REGISTRY)
_SNAPSHOT_CAT_PALS = dict(CAT_PALS)
_SNAPSHOT_CAT_DECOR = dict(CAT_DECOR)
_SNAPSHOT_DUCK_PALS = dict(DUCK_PALS)
_SNAPSHOT_DUCK_DECOR = dict(DUCK_DECOR)
_SNAPSHOT_PENGUIN_PALS = dict(PENGUIN_PALS)
_SNAPSHOT_PENGUIN_DECOR = dict(PENGUIN_DECOR)
_SNAPSHOT_VOICES = dict(synth._VOICES)
_SNAPSHOT_RECIPES = dict(synth._RECIPES)


# ---------------------------------------------------------------- 造包
def write_pack(home: Path, pack_id: str, *, manifest=None, files=None) -> Path:
    root = home / "packs" / pack_id
    root.mkdir(parents=True, exist_ok=True)
    body = {"schema_version": 1, "id": pack_id, "name": pack_id}
    body.update(manifest or {})
    (root / "pack.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    for rel, content in (files or {}).items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, (dict, list)):
            target.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        else:
            target.write_bytes(content)
    return root


TEMPLATE_BLOB = {
    "name": "团子",
    "names": {"en": "Blob"},
    "emoji": "🍡",
    "template": {
        "colors": {
            "out": [150, 122, 104],
            "body_top": [255, 255, 255],
            "body_bot": [246, 232, 214],
        },
        "eyes": {"dx": 9},
    },
    "variants": [
        {"id": "m", "name": "白团子"},
        {"id": "f", "name": "粉团子", "palette": {"body_top": [255, 240, 244]}},
    ],
    "lines": {
        "zh": {
            "greeting": "啾~ 团子来啦",
            "idle": ["啾~", "软软的"],
            "land": ["啾！"],
            "sleep": ["Zzz…"],
            "wake": ["啾？"],
            "owner_back": ["你回来啦！"],
        },
        "en": {
            "greeting": "Chu~ Blob is here",
            "idle": ["Chu~"],
            "land": ["Chu!"],
            "sleep": ["Zzz…"],
            "wake": ["Chu?"],
            "owner_back": ["You're back!"],
        },
    },
}


# ---------------------------------------------------------------- scan
def test_scan_empty_home_is_no_packs(home):
    assert packs.scan(home) == []


def test_scan_reports_missing_manifest(home):
    (home / "packs" / "lonely").mkdir(parents=True)
    infos = packs.scan(home)
    assert len(infos) == 1
    assert infos[0].issues  # 缺 pack.json：记了问题，没有抛


def test_scan_reports_broken_json_and_missing_name(home):
    write_pack(home, "bad-json", files={})
    (home / "packs" / "bad-json" / "pack.json").write_text("{oops", encoding="utf-8")
    write_pack(home, "no-name", manifest={"name": ""})
    issues = {info.id: info.issues for info in packs.scan(home)}
    assert issues["bad-json"]
    assert issues["no-name"]


def test_scan_reports_id_and_dir_mismatch(home):
    write_pack(home, "actual", manifest={"id": "declared"})
    infos = packs.scan(home)
    assert any("不一致" in i for i in infos[0].issues)


def test_scan_rejects_newer_schema(home):
    write_pack(home, "future", manifest={"schema_version": 2})
    infos = packs.scan(home)
    assert any("schema_version" in i for i in infos[0].issues)


# ---------------------------------------------------------------- 模板角色
def test_template_character_registers_and_renders(home, qapp):
    write_pack(home, "blob_friend", files={"characters/blob.json": TEMPLATE_BLOB})
    issues = packs.apply(home, ["blob_friend"])
    assert issues == ()
    blob = get("blob")
    assert blob.check() == []
    assert blob.name == "团子"
    bank = SpriteBank.build([blob])
    for variant in blob.variant_ids:
        for state in STATES:
            assert bank.frames("blob", variant, state, flipped=True), (variant, state)
    rect = packs.head_rect_for("blob")
    assert rect and len(rect) == 4 and rect[2] > 0 and rect[3] > 0


def test_template_character_can_be_adopted_by_sim(home, qapp):
    from deskling.behavior.sim import PetSim

    write_pack(home, "blob_friend", files={"characters/blob.json": TEMPLATE_BLOB})
    packs.apply(home, ["blob_friend"])
    sim = PetSim("blob", "m")
    assert sim.character.id == "blob"
    assert sim.voice.greeting == "啾~ 团子来啦"


def test_template_lines_fall_back_by_language(home):
    """模板角色文件自带 zh/en 两段；只删掉 en 段时，en 取词经 localized_lines
    回退到角色内联的中文（load_lines 本身两层都取不到会抛错，符合分层）。"""
    files = json.loads(json.dumps(TEMPLATE_BLOB))
    del files["lines"]["en"]
    write_pack(home, "blob_friend", files={"characters/blob.json": files})
    packs.apply(home, ["blob_friend"])
    from deskling.characters.base import localized_lines

    blob = get("blob")
    assert base.load_lines("blob", "zh").greeting == "啾~ 团子来啦"
    with pytest.raises(base.CharacterError):
        base.load_lines("blob", "en")
    assert localized_lines(blob, "en").greeting == "啾~ 团子来啦"


def test_template_unknown_keys_and_out_of_range_params_are_clamped(home, qapp):
    files = json.loads(json.dumps(TEMPLATE_BLOB))
    files["template"] = {
        "mystery": 1,
        "body": {"rx": 9999, "ry": -5},
        "colors": {"nope": [1, 2, 3], "body_top": [300, -5, 128]},
        "mouth": "grin",
    }
    write_pack(home, "blob_friend", files={"characters/blob.json": files})
    issues = packs.apply(home, ["blob_friend"])
    assert any("不认识的键" in i for i in issues)
    assert any("嘴型" in i for i in issues)
    blob = get("blob")
    pal = blob.variants[0].palette
    assert pal["body_top"] == (255, 0, 128)  # 夹进 0~255
    bank = SpriteBank.build([blob])  # 夹取之后每一帧都画得出来
    assert bank.frames("blob", "m", "idle")


def test_template_variant_conflict_with_builtin_id_is_rejected(home):
    write_pack(home, "blob_friend", files={"characters/cat.json": TEMPLATE_BLOB})
    issues = packs.apply(home, ["blob_friend"])
    assert any("没装上" in i for i in issues)
    assert find("cat") is registered()[0]  # 内置猫猫原样


# ---------------------------------------------------------------- 形态 overlay
def test_pack_variant_extends_cat(home, qapp):
    write_pack(
        home,
        "cat_fashion",
        files={
            "variants/cat.json": {
                "variants": [
                    {
                        "id": "night",
                        "name": "夜行猫",
                        "names": {"en": "Night"},
                        "base": "m",
                        "palette": {
                            "out": [24, 24, 34],
                            "body_top": [70, 74, 100],
                            "mystery": [1, 1, 1],
                        },
                        "decor": ["lashes"],
                    }
                ]
            }
        },
    )
    issues = packs.apply(home, ["cat_fashion"])
    assert issues == () or all("mystery" in i for i in issues)  # 未知键只是提醒
    cat = get("cat")
    assert "night" in cat.variant_ids
    merged = CAT_PALS["night"]
    assert merged["out"] == (24, 24, 34)  # overlay 生效
    assert merged["body_bot"] == CAT_PALS["m"]["body_bot"]  # 其余继承底形态
    assert CAT_DECOR["night"] == ("lashes",)
    # 新形态画得出一帧
    render_frame(cat, "night", POSES["idle"][0])


def test_a_pack_can_give_the_penguin_a_new_look_too(home, qapp):
    """企鹅和猫、鸭留的是同一个口子：包里写的新形态换上配色，画得出来，也养得了。"""
    write_pack(
        home,
        "penguin_fashion",
        files={
            "variants/penguin.json": {
                "variants": [
                    {
                        "id": "emperor",
                        "name": "帝企鹅",
                        "names": {"en": "Emperor"},
                        "base": "m",
                        "palette": {"out": [20, 24, 40], "body_top": [60, 64, 92]},
                        "decor": ["lashes"],
                    }
                ]
            }
        },
    )
    assert packs.apply(home, ["penguin_fashion"]) == ()
    penguin = get("penguin")
    assert "emperor" in penguin.variant_ids
    assert PENGUIN_PALS["emperor"]["out"] == (20, 24, 40)
    assert PENGUIN_PALS["emperor"]["belly"] == PENGUIN_PALS["m"]["belly"], "没写的键继承底形态"
    assert PENGUIN_DECOR["emperor"] == ("lashes",)
    render_frame(penguin, "emperor", POSES["idle"][0])
    packs.restore_all()
    assert "emperor" not in get("penguin").variant_ids and "emperor" not in PENGUIN_PALS


def test_pack_variant_collision_with_builtin_variant_id_is_rejected(home):
    write_pack(
        home,
        "cat_fashion",
        files={"variants/cat.json": {"variants": [{"id": "m", "name": "冒牌橘猫"}]}},
    )
    issues = packs.apply(home, ["cat_fashion"])
    assert any("撞名" in i for i in issues)
    assert get("cat").variant("m").name == "橘猫弟弟"  # 内置形态没被改掉


def test_pack_variant_unsupported_character_is_skipped(home):
    write_pack(home, "blob_friend", files={"variants/blob.json": {"variants": []}})
    issues = packs.apply(home, ["blob_friend"])
    assert any("不支持" in i for i in issues)


# ---------------------------------------------------------------- 台词覆盖
def test_pack_lines_override_builtin_per_language(home):
    write_pack(
        home,
        "cat_fashion",
        files={
            "lines/cat.json": {
                "zh": {
                    "greeting": "喵~ 夜晚的猫",
                    "idle": ["夜猫子上线"],
                    "land": ["落地"],
                    "sleep": ["睡了"],
                    "wake": ["醒了"],
                    "owner_back": ["回来了"],
                },
            }
        },
    )
    packs.apply(home, ["cat_fashion"])
    assert base.load_lines("cat", "zh").greeting == "喵~ 夜晚的猫"
    assert base.load_lines("cat", "en").greeting != "喵~ 夜晚的猫"  # 包没译英文，回内置
    packs.restore_all()
    assert base.load_lines("cat", "zh").greeting != "喵~ 夜晚的猫"


def test_pack_broken_lines_are_skipped_builtin_still_works(home):
    write_pack(home, "cat_fashion", files={})
    (home / "packs" / "cat_fashion" / "lines").mkdir(parents=True)
    (home / "packs" / "cat_fashion" / "lines" / "cat.json").write_text("[]", encoding="utf-8")
    issues = packs.apply(home, ["cat_fashion"])
    assert any("顶层应该是对象" in i for i in issues)
    assert "喵" in base.load_lines("cat", "zh").greeting


# ---------------------------------------------------------------- 叫声
def test_pack_sound_dir_sits_between_user_and_builtin(tmp_path):
    user = tmp_path / "sounds"
    pack = tmp_path / "packs" / "p" / "sounds"
    builtin = tmp_path / "res"
    for d, marker in ((user, "user"), (pack, "pack"), (builtin, "builtin")):
        d.mkdir(parents=True)
        (d / "cat.wav").write_bytes(marker.encode())
    player = SoundPlayer(user, builtin, tmp_path / "cache", pack_dirs=[pack])
    assert player.source_for("cat").read_bytes() == b"user"
    (user / "cat.wav").unlink()
    assert player.source_for("cat").read_bytes() == b"pack"  # 包录音压过内置
    player.pack_dirs = ()
    assert player.source_for("cat").read_bytes() == b"builtin"


def test_pack_voice_registers_a_working_recipe(home):
    write_pack(
        home,
        "cat_fashion",
        files={
            "voices/cat.json": {
                "keys": [
                    [0.0, 720, 0.05, 2400, 3100],
                    [0.2, 660, 0.9, 2400, 2000],
                    [0.5, 500, 0.0, 900, 1100],
                ],
                "tilt": 0.6,
                "syllables": [[0.0, 1.0]],
            }
        },
    )
    issues = packs.apply(home, ["cat_fashion"])
    assert issues == ()
    assert synth.has_recipe("cat")
    assert synth.cache_name("cat").startswith("cat-v") and "-v" + synth._EXTRA_VERSIONS[
        "cat"
    ] in synth.cache_name("cat")
    out = home / "cache" / "sounds"
    assert synth.synth_wav(out / synth.cache_name("cat"), "cat")
    assert (out / synth.cache_name("cat")).stat().st_size > 1000
    packs.restore_all()
    assert not synth.has_recipe("cat") or synth._VOICES["cat"][0] is not None  # 内置配方还在
    assert "cat" not in synth._EXTRA_VERSIONS


def test_pack_voice_with_bad_keys_is_skipped(home):
    write_pack(home, "cat_fashion", files={"voices/cat.json": {"keys": "nope"}})
    issues = packs.apply(home, ["cat_fashion"])
    assert any("关键帧" in i for i in issues)


# ---------------------------------------------------------------- 开关与恢复
def test_disabled_pack_does_not_load(home):
    write_pack(home, "blob_friend", files={"characters/blob.json": TEMPLATE_BLOB})
    packs.apply(home, [])
    assert find("blob") is None


def test_unknown_enabled_id_is_reported_not_fatal(home):
    issues = packs.apply(home, ["ghost-pack"])
    assert issues == ("资源包 ghost-pack 不存在或 pack.json 有问题，已跳过",)


def test_disable_restores_everything(home):
    write_pack(
        home,
        "cat_fashion",
        files={
            "variants/cat.json": {
                "variants": [{"id": "night", "name": "夜行猫", "palette": {"out": [1, 2, 3]}}]
            },
            "lines/cat.json": {
                "zh": {
                    "greeting": "喵~ 覆盖",
                    "idle": ["覆盖"],
                    "land": ["落"],
                    "sleep": ["睡"],
                    "wake": ["醒"],
                    "owner_back": ["回"],
                }
            },
        },
    )
    packs.apply(home, ["cat_fashion"])
    packs.apply(home, [])  # 关掉
    assert "night" not in CAT_PALS and "night" not in CAT_DECOR
    assert get("cat").variant_ids == ("m", "f")
    assert base.load_lines("cat", "zh").greeting != "喵~ 覆盖"
    assert packs.loaded() == ()
    assert packs.sound_dirs() == ()


def test_two_packs_same_template_character_first_wins(home):
    write_pack(home, "aaa", files={"characters/ditto.json": TEMPLATE_BLOB})
    files = json.loads(json.dumps(TEMPLATE_BLOB))
    files["name"] = "另一个"
    write_pack(home, "bbb", files={"characters/ditto.json": files})
    issues = packs.apply(home, ["aaa", "bbb"])
    assert get("ditto").name == "团子"  # 包 id 字典序在前者赢
    assert any("没装上" in i for i in issues)


def test_two_packs_same_variant_first_wins(home):
    """两个包给同一个角色加同一个形态 id：先到先得，后者记问题被拒——
    谁也不能悄悄改掉别人定义好的样子。"""
    files_a = {
        "variants/cat.json": {
            "variants": [{"id": "night", "name": "夜行猫", "palette": {"out": [1, 1, 1]}}]
        }
    }
    files_b = {
        "variants/cat.json": {
            "variants": [{"id": "night", "name": "深空猫", "palette": {"out": [2, 2, 2]}}]
        }
    }
    write_pack(home, "aaa", files=files_a)
    write_pack(home, "bbb", files=files_b)
    issues = packs.apply(home, ["aaa", "bbb"])
    assert get("cat").variant("night").name == "夜行猫"
    assert CAT_PALS["night"]["out"] == (1, 1, 1)
    assert any("撞名" in i for i in issues)


# ---------------------------------------------------------------- 回归红线
def test_load_lines_without_packs_is_unchanged(home):
    """没装包时，内置台词的读取行为必须和从前逐字节一致（fail-fast）。"""
    assert "嘎" in base.load_lines("duck", "zh").greeting
    assert "Quack" in base.load_lines("duck", "en").greeting
    with pytest.raises(base.CharacterError):
        base.load_lines("不存在的角色", "zh")


def test_enabled_config_round_trips_as_written(home):
    """packs.enabled 原样存取，不认识包 id 也不清洗（包回来时继续生效）。"""
    cfg = config_from_dict(
        {"packs": {"enabled": ["cat_fashion", "", "cat_fashion", "ghost"]}}, env={}
    )
    assert cfg.packs.enabled == ("cat_fashion", "ghost")  # 去空、去重、保序
    assert cfg.warnings == ()
