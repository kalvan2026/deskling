"""资源包：扫描、装载、卸载、冲突与恢复。坏包不能致命，卸载必须干净。"""

import json
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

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
from deskling.render.sprites import SCALE, SpriteBank, render_frame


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


def test_broken_json_says_where_and_what_is_probably_wrong(home):
    """JSON 写坏了是写包最常见的毛病：说清第几行第几列、多半是什么，不甩一句英文报错；
    也不带出磁盘上的完整路径（「诊断信息」的报告是要拿给别人看的）。"""
    root = write_pack(home, "typo", files={})
    manifest = root / "pack.json"

    def issues():
        return packs.scan(home)[0].issues

    manifest.write_text('{\n  "id": "typo",\n  "name": "小石头",\n}\n', encoding="utf-8")
    # 3.13 起解析器认得尾逗号，报错点落在逗号上（第 3 行第 16 列）；
    # 旧版本指到下一行的花括号（第 4 行第 1 列）
    if sys.version_info >= (3, 13):
        expected = "pack.json 不是合法的 JSON（第 3 行第 16 列：多半是最后一项后面多了一个逗号）"
    else:
        expected = "pack.json 不是合法的 JSON（第 4 行第 1 列：多半是最后一项后面多了一个逗号）"
    assert issues() == (expected,)
    (info,) = packs.scan(home)  # 读不出内容就只说这一句，不再跟着「缺 name」那些
    assert info.id == "typo" and info.path == root and not info.name

    manifest.write_text('{"id": “typo"}', encoding="utf-8")
    assert issues() == ("pack.json 不是合法的 JSON（第 1 行第 8 列：多半是用成了中文引号）",)

    manifest.write_bytes(b"\xff\xfe{")
    assert issues() == ("pack.json 不是 UTF-8 编码（存文件的时候选 UTF-8）",)

    manifest.unlink()
    assert issues() == ("pack.json 读不到（文件不在了）",)
    assert str(home) not in issues()[0]


def test_broken_json_inside_a_pack_says_where_too(home):
    write_pack(home, "lines_pack", files={"lines/cat.json": b'{"zh": }'})
    issues = packs.apply(home, ["lines_pack"])
    assert issues == (
        "lines_pack: cat.json 不是合法的 JSON（第 1 行第 8 列：多半是值没写，或者值的两边少了英文双引号）",
    )


def test_scan_rejects_newer_schema(home):
    write_pack(home, "future", manifest={"schema_version": 2})
    infos = packs.scan(home)
    assert any("schema_version" in i for i in infos[0].issues)


def test_schema_one_is_frozen(home):
    """给做包人的承诺锁在这儿：schema 1 是唯一认的版本，也是永远不会过时的版本——
    连 ``schema_version`` 都不写的包当作 1、零毛病装载；更大的版本号整包跳过。
    哪天这条红了，就是真的在考虑 schema 2 了：那天起新版要两个版本都会读。"""
    assert packs.SUPPORTED_SCHEMA == 1
    root = write_pack(home, "plain")
    data = json.loads((root / "pack.json").read_text(encoding="utf-8"))
    del data["schema_version"]  # 这个键本来就是可选的：缺省就是 1
    (root / "pack.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    infos = packs.scan(home)
    assert [info.id for info in infos] == ["plain"]
    assert infos[0].issues == ()
    assert packs.apply(home, ["plain"]) == ()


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


def test_template_body_keys_work_with_and_without_the_prefix():
    """教程里写的 ``body.rx`` 和 ``body.body_rx`` 是同一个参数，两种写法都得认。"""
    from deskling.render.template import normalize_template

    short, notes = normalize_template({"body": {"rx": 30, "ry": 20, "cy": 66}})
    assert notes == ()
    assert (short.params["body_rx"], short.params["body_ry"], short.params["body_cy"]) == (
        30.0,
        20.0,
        66.0,
    )
    long, notes = normalize_template({"body": {"body_rx": 30, "body_ry": 20, "body_cy": 66}})
    assert notes == () and long.params == short.params
    both, _ = normalize_template({"body": {"rx": 30, "body_rx": 44}})
    assert both.params["body_rx"] == 30.0  # 两种都写了，听不带前缀的


def test_template_says_when_a_number_is_replaced():
    from deskling.render.template import normalize_template

    t, notes = normalize_template(
        {"body": {"rx": 9999, "ry": "wide"}, "eyes": {"dy": 6, "dx": 9}, "blush": {"dy": -3}}
    )
    assert t.params["body_rx"] == 48.0 and t.params["body_ry"] == 27.0
    assert t.params["eye_dy"] == 6.0  # 范围里的数照用，不多嘴
    assert t.params["blush_dy"] == 0.0
    said = "\n".join(notes)
    assert "template.body.rx = 9999 超出范围" in said
    assert "template.body.ry 不是数字" in said
    assert "template.blush.dy = -3 超出范围" in said
    assert "eye_" not in said and "eyes.dy" not in said


def test_template_says_which_misspelled_keys_it_ignored():
    from deskling.render.template import normalize_template

    t, notes = normalize_template(
        {"body": {"widht": 40, "rx": 30}, "eyes": {"dxx": 3, "dx": 8}, "blush": {"show": False}}
    )
    assert t.params["body_rx"] == 30.0 and t.params["eye_dx"] == 8.0  # 写对的照用
    assert t.params["show_blush"] == 0.0
    assert "template.body 里不认识的键已忽略: widht" in notes
    assert "template.eyes 里不认识的键已忽略: dxx" in notes
    assert not any("blush" in n for n in notes)  # show 是认识的


def _template_blob(t, character_id="collar_blob"):
    """一只不登记的模板团子，形态 m 戴不戴什么由调用方先写进 t.decors。"""
    from deskling.characters.base import Character, Lines, Variant
    from deskling.render.template import make_draw

    t.pals["m"] = dict(t.palette)
    return Character(
        id=character_id,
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
    )


def _spots(pose_pm, colors, tolerance=10):
    """这一帧里接近这几个颜色的像素在哪：{颜色: [(x, y), ...]}（设备像素）。"""
    img = pose_pm.toImage().convertToFormat(QImage.Format_ARGB32)
    w = img.width()
    out = {rgb: [] for rgb in colors}
    for index, px in enumerate(memoryview(img.constBits()).cast("I")):
        if px >> 24 < 200:
            continue
        r, g, b = (px >> 16) & 255, (px >> 8) & 255, px & 255
        for rgb, spots in out.items():
            if (
                abs(r - rgb[0]) <= tolerance
                and abs(g - rgb[1]) <= tolerance
                and abs(b - rgb[2]) <= tolerance
            ):
                spots.append((index % w, index // w))
    return out


def _rows(pose_pm, colors, tolerance=10):
    """_spots 的结果只留行号：{颜色: {行, ...}}。"""
    return {rgb: {y for _, y in spots} for rgb, spots in _spots(pose_pm, colors, tolerance).items()}


def test_template_collar_is_worn_and_the_mouth_never_sinks_into_the_bell(qapp):
    """``collar`` 画在身子上：站着的时候看得见，趴着的时候不画；不管哪个姿势，
    嘴都在铃铛上面。"""
    from deskling.render.parts import BELL_GOLD, BOW_BLUE
    from deskling.render.template import DEFAULT_PALETTE, collar_fits, normalize_template

    t, notes = normalize_template({"eyes": {"dx": 9}})
    assert notes == () and collar_fits(t)
    t.decors["m"] = ("collar",)
    blob = _template_blob(t)
    bare = _template_blob(normalize_template({"eyes": {"dx": 9}})[0], "bare_blob")
    ink = DEFAULT_PALETTE["eye"]  # 眼睛和嘴用的深色
    # 每个姿势看头一帧；脸往下沉、张着嘴的几个另外多看一帧
    extra = {"read": 2, "nod": 2, "yawn": 2, "eat": 3, "fetch": 10, "listen": 5}
    checked = 0
    for state in STATES:
        for index in {0, extra.get(state, 0)}:
            pose = POSES[state][index]
            pm = render_frame(blob, "m", pose)
            found = _spots(pm, (BOW_BLUE, BELL_GOLD, ink))
            blue, bell, dark = found[BOW_BLUE], found[BELL_GOLD], found[ink]
            checked += 1
            if pose["lying"]:
                assert not blue and not bell, state  # 趴着：脸偏到身侧，底下没地方
                continue
            assert blue and bell, (state, index)  # 项圈和铃铛都画了
            bell_top = min(y for _, y in bell)
            mouth_bottom = max(y for _, y in dark)  # 深色最低的一行是嘴
            assert mouth_bottom + 4 <= bell_top, (state, index, mouth_bottom, bell_top)
            # 铃铛芯是个圆（半径约 2.6 个画面像素）。嘴要是压到了铃铛上，深色就会画进这个圆里
            cx = sum(x for x, _ in bell) / len(bell)
            cy = max(y for _, y in bell) + 0.5 - 2.6 * SCALE
            inside = [
                (x, y) for x, y in dark if (x - cx) ** 2 + (y - cy) ** 2 < (2.6 * SCALE - 1) ** 2
            ]
            assert not inside, (state, index, round(cx), round(cy), inside[:3])
            # 铃铛整个挂在身子上：底边还在身子轮廓上面（拿不戴项圈的同一帧量身子底边）
            body = render_frame(bare, "m", pose).toImage()
            column = [
                y
                for y in range(body.height())
                for x in (round(cx) - 1, round(cx), round(cx) + 1)
                if body.pixel(x, y) >> 24 >= 200
            ]
            assert max(y for _, y in bell) < max(column), (state, index)
    assert checked == len(STATES) + len(extra)


def _same_picture(a, b) -> bool:
    return (a.width(), a.height(), bytes(a.constBits())) == (
        b.width(),
        b.height(),
        bytes(b.constBits()),
    )


def test_template_collar_lifts_a_low_face_or_gives_up(qapp):
    from deskling.render.template import DEFAULT_PALETTE, collar_fits, normalize_template

    low = {"body": {"rx": 45, "ry": 26, "cy": 74}, "eyes": {"dy": 6}}
    # 脸靠下的团子：戴上项圈，脸往上让，让完眼睛还在身子里
    assert collar_fits(normalize_template(low)[0])
    bare = _template_blob(normalize_template(low)[0], "bare_blob")
    dressed_t = normalize_template(low)[0]
    dressed_t.decors["m"] = ("collar",)
    dressed = _template_blob(dressed_t, "collared_blob")
    ink = DEFAULT_PALETTE["eye"]
    eyes_bare = min(_rows(render_frame(bare, "m", POSES["idle"][0]), (ink,))[ink])
    eyes_dressed = min(_rows(render_frame(dressed, "m", POSES["idle"][0]), (ink,))[ink])
    assert (
        eyes_bare - 24 < eyes_dressed < eyes_bare - 12
    )  # 让上去 6~12 个画面像素，不是把脸顶到头上

    # 身子太矮的：挂不下就不画，脸也不动（包加载器另外说一声，见下一个用例）
    flat = {"body": {"rx": 18, "ry": 14}}
    assert not collar_fits(normalize_template(flat)[0])
    flat_bare = _template_blob(normalize_template(flat)[0], "flat_bare")
    flat_t = normalize_template(flat)[0]
    flat_t.decors["m"] = ("collar",)
    flat_dressed = _template_blob(flat_t, "flat_dressed")
    pose = POSES["idle"][0]
    assert _same_picture(
        render_frame(flat_dressed, "m", pose).toImage(),
        render_frame(flat_bare, "m", pose).toImage(),
    )


def test_pack_says_when_the_collar_cannot_be_worn(home, qapp):
    files = json.loads(json.dumps(TEMPLATE_BLOB))
    files["template"] = {"body": {"rx": 18, "ry": 14}}
    files["variants"] = [{"id": "m", "name": "小团子", "decor": ["collar"]}]
    write_pack(home, "tiny_collar", files={"characters/blob.json": files})
    issues = packs.apply(home, ["tiny_collar"])
    assert any("形态 m 的项圈挂不下" in i for i in issues)
    assert get("blob").id == "blob"  # 角色照常装上，只是少了这项圈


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


WHOLE = {  # 整份替换时必须写全的六栏
    "greeting": "喵~ 整份",
    "idle": ["整份的闲逛"],
    "land": ["整份的落地"],
    "sleep": ["整份的入睡"],
    "wake": ["整份的睡醒"],
    "owner_back": ["整份的你回来啦"],
}


def test_an_overlay_cannot_blank_out_a_column(home):
    """叠加里把一栏写成空列表等于没写，底下那一栏照旧，并且说一声。

    从前它真的会把这一栏换成空的：闲逛那一栏还有一层兜底，入睡、落地那几栏没有，
    它到了要说话的时候才发现没话可抽。
    """
    write_pack(
        home,
        "quiet",
        manifest={"lines_overlay": True},
        files={
            "lines/cat.json": {
                "zh": {"idle": [], "sleep": [], "come": [], "timed": {"morning": []}}
            }
        },
    )
    assert packs.apply(home, ["quiet"]) == (
        "quiet: cat.json 把 idle、sleep、come 写成了空列表，当没写（想让哪一栏照旧，就别写它）",
    )
    own = get("cat").lines
    now = base.load_lines("cat", "zh")
    assert now.idle == own.idle and now.sleep == own.sleep
    assert now.come == own.come and now.timed["morning"] == own.timed["morning"]
    write_pack(
        home,
        "loud",
        manifest={"lines_overlay": True},
        files={"lines/cat.json": {"zh": {"idle": ["换了的闲逛"], "sleep": ["换了的入睡"]}}},
    )
    assert packs.apply(home, ["loud"]) == ()
    now = base.load_lines("cat", "zh")
    assert now.idle == ("换了的闲逛",) and now.sleep == ("换了的入睡",)
    assert now.land == own.land  # 没写的照旧


def test_the_pet_still_sleeps_and_wakes_under_such_a_pack(home, monkeypatch):
    """真到了屏幕上：装着把入睡、落地那几栏写空的叠加，它照样睡得着、醒得来、落得了地。"""
    from deskling.behavior.sim import Bounds, PetSim

    write_pack(
        home,
        "quiet",
        manifest={"lines_overlay": True},
        files={"lines/cat.json": {"zh": {"sleep": [], "wake": [], "land": [], "owner_back": []}}},
    )
    packs.apply(home, ["quiet"])
    said = []
    sim = PetSim("cat", "f")
    monkeypatch.setattr(sim, "speak", said.append)
    sim.set_language("zh", force=True)
    own = get("cat").lines
    local = time.localtime()
    noon = time.mktime((local.tm_year, local.tm_mon, local.tm_mday, 12, 0, 0, 0, 0, -1))
    # 它自己想说的话深夜不发（本地 22 点到次日 5 点安静）：给本地正午，哪个时区都算白天
    sim.set_state("sleep", kind="manual", now=noon, announce=True)
    assert sim.state == "sleep" and said[0] in own.sleep
    sim.start_walk(now=1.0)  # 睡着时叫它走：先说一句睡醒的
    assert sim.state == "walk" and said[-1] in own.wake
    screen = Bounds(0, 0, 1080)
    sim.y = screen.bottom + 5  # 被拎到半空松手，下一拍落地
    sim._fall(2.0, 0.016, screen)
    assert sim.state == "idle" and said[-1] in own.land


def test_a_misspelled_column_is_pointed_out(home):
    """栏目名拼错了一栏都不会换，从前还不吭声：现在说没有这一栏。下划线开头的备注不算。"""
    write_pack(
        home,
        "typo",
        manifest={"lines_overlay": True},
        files={
            "lines/cat.json": {
                "zh": {
                    "idle": ["换了的闲逛"],
                    "idel": ["没人读这一栏"],
                    "timed": {"moring": ["早"]},
                    "_备注": "写给人看的",
                }
            }
        },
    )
    assert packs.apply(home, ["typo"]) == (
        "typo: cat.json 没有 idel、timed.moring 这一栏，已忽略（栏目名照扩展规范的表写）",
    )
    assert base.load_lines("cat", "zh").idle == ("换了的闲逛",)


def test_a_replacement_short_of_a_required_column_is_not_installed(home):
    """整份替换的台词少了必须的一栏：从前照装，它落地时才因为没话可抽而出错。"""
    half = {key: value for key, value in WHOLE.items() if key != "owner_back"}
    write_pack(home, "half", files={"lines/cat.json": {"zh": half}})
    assert packs.apply(home, ["half"]) == (
        "half: cat.json 缺了必须的台词栏 owner_back，已跳过"
        "（整份替换时见面话和 idle、land、sleep、wake、owner_back 都得写，各至少一句）",
    )
    own = get("cat").lines
    now = base.load_lines("cat", "zh")
    assert now.greeting == own.greeting and now.owner_back == own.owner_back  # 内置的原封不动


def test_an_incomplete_translation_falls_back_for_that_language_only(home):
    english = {key: value for key, value in WHOLE.items() if key not in ("greeting", "owner_back")}
    write_pack(home, "half_en", files={"lines/cat.json": {"zh": WHOLE, "en": english}})
    assert packs.apply(home, ["half_en"]) == (
        "half_en: cat.json 的 en 段缺了必须的台词栏 owner_back，en 段不采用，用内置的",
    )
    assert base.load_lines("cat", "zh").idle == ("整份的闲逛",)
    english = base.load_lines("cat", "en")
    assert "整份" not in english.greeting and english.owner_back  # 英文整份落回内置的


def test_a_source_registered_behind_the_loaders_back_cannot_blank_a_pool(tmp_path):
    """加载器是第一道（说一声、不装）；这里是第二道：有人绕过它登记了一份缺栏的方案，
    取词的时候也不用它。"""
    half = tmp_path / "cat.json"
    half.write_text(json.dumps({"zh": {"idle": ["只有这一栏"]}}), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(base._LINES_SOURCES, "cat", half)
        now = base.load_lines("cat", "zh")
    assert now.greeting == get("cat").lines.greeting and now.idle != ("只有这一栏",)
    assert base.missing_pools(WHOLE) is None
    for key in WHOLE:
        assert base.missing_pools({k: v for k, v in WHOLE.items() if k != key}) == key
    assert base.missing_pools({**WHOLE, "idle": [], "sleep": "不是列表"}) == "idle"
    assert base.emptied_pools({"idle": [], "sleep": ["x"], "greeting": ""}) == ("idle",)
    assert base.unknown_pools({"idle": [], "timed": {"morning": [], "moring": []}, "_x": 1}) == (
        "timed.moring",
    )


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
    assert packs.last_issues() == {}  # 它不在设置窗口的列表里，没有哪一行能写


def test_an_enabled_pack_that_did_not_load_says_why(home):
    """清单里开着、却没装上的包说得出原因：id 和文件夹名不一致（最常见的一种）、
    pack.json 写坏了、不在了。只说「不存在」的话，写包的人不知道该改哪儿。"""
    root = write_pack(home, "peble", manifest={"id": "pebble", "name": "小石头"})
    assert packs.apply(home, ["pebble"]) == (
        "资源包 pebble 没装：包 id 'pebble' 和目录名 'peble' 不一致",
    )
    (root / "pack.json").write_text("{oops", encoding="utf-8")
    assert packs.apply(home, ["peble"]) == (
        "资源包 peble 没装：pack.json 不是合法的 JSON（第 1 行第 2 列：多半是键名没加英文双引号）",
    )
    (root / "pack.json").unlink()
    assert packs.apply(home, ["peble"]) == ("资源包 peble 没装：pack.json 读不到（文件不在了）",)


def test_issues_are_remembered_per_pack_for_the_settings_window(home):
    """设置窗口把问题写在包的那一行下面，所以装载器得按包记住上一次装的时候出了什么。"""
    write_pack(home, "good", files={})
    write_pack(home, "bad", files={"lines/cat.json": b"[]"})
    issues = packs.apply(home, ["bad", "good"])
    assert packs.last_issues() == {"bad": issues}  # 没出问题的包不在里面
    packs.apply(home, ["good"])
    assert packs.last_issues() == {}  # 上一回的问题不挂着：那个包已经不开着了
    packs.apply(home, ["bad"])
    assert packs.last_issues()
    packs.restore_all()
    assert packs.last_issues() == {}


def test_pack_accessory_with_an_unlock_nobody_can_reach_is_always_available(home):
    """解锁条件写的是程序里的名字。写错一个字这件就永远到不了手，可装载时什么现象都没有：
    所以对着真的等级表、「第一次」、节日表核一遍，说一声，当不设条件。"""
    from deskling.characters import accessories as registry

    def hat(aid, **unlock):
        return {
            "id": aid,
            "slot": "head",
            "zh": "帽子",
            "en": "Hat",
            "unlock": unlock,
            "pieces": [{"kind": "ellipse", "at": [0, -8], "r": [15, 9], "fill": "paper"}],
        }

    write_pack(
        home,
        "hats",
        files={
            "accessories/a_typo.json": hat("a_typo", first="first_hug"),
            "accessories/b_too_high.json": hat("b_too_high", level=9),
            "accessories/c_no_festival.json": hat("c_no_festival", festival="christmas_typo"),
            "accessories/d_festival.json": hat("d_festival", festival="christmas"),
            "accessories/e_first.json": hat("e_first", first="first_chat"),
            "accessories/f_level.json": hat("f_level", level=6),
        },
    )
    issues = packs.apply(home, ["hats"])
    assert issues == (
        "hats: accessories/a_typo.json unlock.first 'first_hug' 不认识"
        "（只有 first_pat/first_chat/first_morph/first_midnight/first_festival），已当不设条件",
        "hats: accessories/b_too_high.json unlock.level 9 到不了（羁绊最高 6 级），已当不设条件",
        "hats: accessories/c_no_festival.json unlock.festival 'christmas_typo' 不在节日表里，"
        "已当不设条件",
    )
    for aid in ("a_typo", "b_too_high", "c_no_festival"):
        assert registry.find(aid).unlock.always
    assert registry.find("d_festival").unlock.festival == "christmas"
    assert registry.find("e_first").unlock.first == "first_chat"
    assert registry.find("f_level").unlock.level == 6


def test_pack_accessory_unlock_accepts_a_festival_from_the_users_own_table(home):
    """主目录里自己加的节日也算数：条件指的是这台机器上的节日表，不只是内置的那一份。"""
    from deskling.characters import accessories as registry

    write_pack(
        home,
        "hats",
        files={
            "accessories/party_hat.json": {
                "id": "party_hat",
                "slot": "head",
                "zh": "聚会帽",
                "en": "Party hat",
                "unlock": {"festival": "my_day"},
                "pieces": [{"kind": "ellipse", "at": [0, -8], "r": [15, 9], "fill": "paper"}],
            }
        },
    )
    (home / "festivals.json").write_text(
        json.dumps(
            {"events": [{"id": "my_day", "name": "我的节日", "start": "01-01", "end": "01-01"}]}
        ),
        encoding="utf-8",
    )
    issues = packs.apply(home, ["hats"])
    assert issues == ()
    assert registry.find("party_hat").unlock.festival == "my_day"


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
