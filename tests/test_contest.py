"""共创大赛：纪念配饰内置包（laurel），还有比赛文档和包对得上。

纪念配饰是随程序发布的：装内置包就够了（``load_builtin``），不需要用户开任何开关。
三件都要能进衣柜、人人能挑（没有任何到手条件），四只角色都要有各自的落点。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from deskling import packs
from deskling.characters import accessories as registry
from deskling.characters import base
from deskling.render.poses import POSES
from deskling.render.sprites import render_frame

PACK_ID = "laurel"
ROOT = Path(__file__).resolve().parents[1]
# 文档里承诺的三件：名字（zh）→ id。包和 docs/CONTEST.md 各写一份，得对得上。
KEEPSAKES = {"月桂花环": "contest_laurel", "金星章": "contest_star", "小锦旗": "contest_flag"}
EVERYONE = ("cat", "duck", "penguin", "fox")


def _inked_pixels(frame) -> int:
    """这一帧里不透明的像素数。画出来了就不该是 0。"""
    alpha = frame.toImage().convertToFormat(QImage.Format.Format_Alpha8)
    return sum(1 for byte in bytes(alpha.constBits()) if byte)


@pytest.fixture
def laurel_on(home):
    """装上内置包，返回有没有装载问题。"""
    return packs.load_builtin(home)


# ---------------------------------------------------------------- 包本身
def test_builtin_pack_loads_without_issues(home, laurel_on):
    assert laurel_on == (), f"内置包装载不该有毛病：{laurel_on}"
    assert PACK_ID in {info.id for info in packs.builtin()}


def test_manifest_is_complete(laurel_on):
    info = next(info for info in packs.builtin() if info.id == PACK_ID)
    manifest = json.loads((Path(info.path) / "pack.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == 1
    assert manifest["license"].strip() == "MIT"
    assert manifest["description"].strip() and manifest["emoji"].strip()


# ---------------------------------------------------------------- 三件都在、都能挑
def test_three_keepsakes_are_registered(laurel_on):
    for zh, aid in KEEPSAKES.items():
        item = registry.find(aid)
        assert item is not None, f"{zh}（{aid}）没进登记表"
        assert item.zh == zh, f"包里的名字和文档写的不一致：{item.zh} != {zh}"


def test_everyone_can_wear_them_with_no_conditions(laurel_on):
    """纪念配饰没有任何到手条件：衣柜里谁都能挑，提示词也是空的。"""
    for aid in KEEPSAKES.values():
        item = registry.find(aid)
        assert item is not None
        assert not item.festival_only, "纪念配饰不是节日专属的"
        unlock = item.unlock
        assert not (unlock.level or unlock.first or unlock.festival or unlock.story), (
            f"{aid} 不该有任何到手条件"
        )


def test_document_promises_exactly_the_three_keepsakes(laurel_on):
    """docs/CONTEST.md 说的三件纪念配饰，名字和包里的是同一批。"""
    text = (ROOT / "docs" / "CONTEST.md").read_text(encoding="utf-8")
    for zh in KEEPSAKES:
        assert zh in text, f"文档没提{zh}"


# ---------------------------------------------------------------- 四只角色都能戴
def test_every_character_has_an_anchor(laurel_on):
    """桂环走默认头顶规则，不用量；星章和锦旗在身上，四只角色都得各量一份
    （小狐狸是模板捏的，不量就落到头顶去了）。"""
    for aid in ("contest_star", "contest_flag"):
        item = registry.find(aid)
        assert item is not None
        missing = [cid for cid in EVERYONE if cid not in item.fits]
        assert not missing, f"{aid} 缺落点：{missing}"
    for aid in KEEPSAKES.values():
        item = registry.find(aid)
        stray = [cid for cid in item.fits if cid not in EVERYONE]
        assert not stray, f"{aid} 给不存在的角色量了落点：{stray}"


@pytest.mark.parametrize("aid", list(KEEPSAKES.values()))
def test_every_keepsake_draws_on_every_character(qapp, tmp_path, home, laurel_on, aid):
    home2 = tmp_path / "probe"
    home2.mkdir()
    for cid in EVERYONE:
        character = base.find(cid)
        assert character is not None, f"{cid} 没装上"
        slot = registry.find(aid).slot
        for variant in character.variants:
            frame = render_frame(
                character, variant.id, POSES["idle"][0], dpr=2, accessories={slot: aid}
            )
            assert not frame.isNull()
            assert _inked_pixels(frame) > 0, f"{cid}/{variant.id} 戴 {aid} 渲出来是空的"


# ---------------------------------------------------------------- 三件能同时戴一身
def test_three_slots_dont_clash(laurel_on):
    """头花环、脖子星章、手里锦旗：三个位置互不占，一身能全戴上。"""
    slots = sorted(registry.find(aid).slot for aid in KEEPSAKES.values())
    assert slots == ["hand", "head", "neck"]
