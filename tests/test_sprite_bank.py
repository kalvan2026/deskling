"""精灵图库什么时候才花时间渲染。画面本身对不对（每一帧画得出来、镜像对、查不到能退回）
在 test_render.py / test_render_poses.py；这里只看「用到才渲染、太久没用就让出去」：

- 启动时不渲染任何一组；取谁的帧才渲染谁那一只的全部状态，画出来和一次全渲染的一模一样
- 换过角色之后上一只留一阵子（换回来不用重新渲染），再往前的那只让出内存
- 配饰帧、眼神帧也是用到才渲染，留着的数量有上限；节日的一件加衣柜里挑的一件算「一身」，
  看向鼠标的时候照样戴着
- 对照图用的那个精灵图库一次全渲染、不回收
"""

from __future__ import annotations

import pytest

from deskling.characters import get, registered
from deskling.render import sprites
from deskling.render.poses import POSES
from deskling.render.sprites import ACCESSORY_CACHE_MAX, GAZE_CACHE_MAX, GROUP_CACHE_MAX, SpriteBank


def same(a, b) -> bool:
    """两串帧画面完全一样。"""
    return len(a) == len(b) and all(x.toImage() == y.toImage() for x, y in zip(a, b))


@pytest.fixture(autouse=True)
def small_caches(monkeypatch):
    """上限写小一点，用两三组就能看出谁留下、谁让出去；上限本身的数在别的测试里看。"""
    monkeypatch.setattr(sprites, "GROUP_CACHE_MAX", 2)
    monkeypatch.setattr(sprites, "ACCESSORY_CACHE_MAX", 2)
    monkeypatch.setattr(sprites, "GAZE_CACHE_MAX", 2)


def test_nothing_is_drawn_until_someone_asks_for_it(qapp):
    bank = SpriteBank(dpr=1.0)
    assert len(bank) == 0
    assert bank.states() == tuple(sorted(POSES)), "状态的名单不用等帧渲染出来"

    idle = bank.frames("cat", "f", "idle")
    assert len(bank) == len(POSES), "取了一个状态：这一只、这个形态的全部状态一起渲染好"
    assert len(idle) == len(POSES["idle"])
    assert bank.frames("cat", "f", "walk", flipped=True) and len(bank) == len(POSES), (
        "别的状态不再花时间"
    )

    once = SpriteBank.build([get("cat")], dpr=1.0)
    assert same(idle, once.frames("cat", "f", "idle")), "按需渲染的和一次全渲染的一个像素不差"
    assert same(bank.frames("cat", "f", "fetch", True), once.frames("cat", "f", "fetch", True))


def test_the_one_you_left_stays_a_while_and_the_one_before_gives_up_its_frames(qapp):
    bank = SpriteBank(dpr=1.0)
    cat = bank.frames("cat", "f", "idle")
    duck = bank.frames("duck", "m", "idle")
    assert len(bank) == 2 * len(POSES)

    bank.frames("cat", "f", "walk")  # 又看了猫妹妹一眼：它成了最近用过的那只
    bank.frames("cat", "m", "idle")  # 第三只进来：让出去的是最早没再用的鸭哥哥
    assert bank.frames("cat", "f", "idle") is cat, "最近还用着的留着，不用重新渲染"
    assert len(bank) == 2 * len(POSES), "留着的组数有上限，内存不随着换过几只角色往上涨"

    again = bank.frames("duck", "m", "idle")
    assert again is not duck and same(again, duck), (
        "让出去的那只再换回来：重新渲染一次，画出来的一模一样"
    )
    assert len(bank) == 2 * len(POSES)
    bank.frames("cat", "f", "idle")  # 这会儿让出去的是猫妹妹
    assert len(bank) == 2 * len(POSES)


def test_the_limits_are_small_enough_to_sit_in_the_corner_all_day():
    """一组基本帧 130MB 左右：平时只留正在养的这一只和上一只；配饰帧、眼神帧各是一小撮。"""
    assert GROUP_CACHE_MAX == 2
    assert 8 <= ACCESSORY_CACHE_MAX <= 32
    assert GAZE_CACHE_MAX <= 128


def test_frames_with_an_accessory_are_drawn_the_first_time_they_are_worn(qapp, monkeypatch):
    bank = SpriteBank(dpr=1.0)
    plain = bank.frames("cat", "f", "idle")
    hat = bank.frames("cat", "f", "idle", accessory="santa_hat")
    assert hat is not plain and not same(hat, plain), "戴着帽子的帧另画一份"
    assert bank.frames("cat", "f", "idle", accessory="santa_hat") is hat, "第二次起就用画好的"

    walking = bank.frames("cat", "f", "walk", accessory="santa_hat")
    bank.frames("cat", "f", "idle", accessory="santa_hat")  # 发呆又用了一回
    bank.frames("cat", "f", "dance", accessory="santa_hat")  # 第三组：走路那一组让出去
    assert bank.frames("cat", "f", "idle", accessory="santa_hat") is hat
    again = bank.frames("cat", "f", "walk", accessory="santa_hat")
    assert again is not walking and same(again, walking)
    assert bank.frames("cat", "f", "idle") is plain, "配饰的来去不碰基本帧"

    # 睡着是趴着的：整个状态都不戴帽子，用的就是基本帧
    assert bank.frames("cat", "f", "sleep", accessory="santa_hat") is bank.frames(
        "cat", "f", "sleep"
    )


def test_gaze_frames_are_kept_for_the_directions_you_actually_looked(qapp):
    bank = SpriteBank(dpr=1.0)
    assert bank.gaze_frame("cat", "f", "idle", 0, False, (0.0, 0.0)) is None, "眼珠不偏：用基本帧"
    right = bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0))
    assert right is not None and right.toImage() != bank.frames("cat", "f", "idle")[0].toImage()
    assert bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0)) is right, (
        "同一个方向只渲染一次"
    )

    bank.gaze_frame("cat", "f", "idle", 1, False, (0.0, 0.5))
    bank.gaze_frame("cat", "f", "idle", 0, False, (-0.5, 0.0))  # 第三个方向：最早那个让出去
    again = bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0))
    assert again is not right and again.toImage() == right.toImage()
    assert len(bank) == len(POSES), "眼神帧的来去不碰基本帧"


def test_a_whole_outfit_is_one_set_of_frames_and_the_same_outfit_is_drawn_once(qapp):
    """节日要它戴的一件加上衣柜里挑的一件，合起来算一身：同一个位置留一件。
    给的先后、给的是 id 还是 {位置: id}，都不影响「是不是同一身」。"""
    bank = SpriteBank(dpr=1.0)
    plain = bank.frames("cat", "f", "idle")
    both = bank.frames("cat", "f", "idle", accessory="santa_hat", accessories="red_scarf")
    assert not same(both, plain), "戴着两件的帧另画一份"
    assert bank.frames("cat", "f", "idle", accessories=("red_scarf", "santa_hat")) is both
    assert bank.frames(
        "cat", "f", "idle", accessories={"neck": "red_scarf", "head": "santa_hat"}
    ) is (both)
    assert not same(both, bank.frames("cat", "f", "idle", accessory="santa_hat"))
    assert not same(both, bank.frames("cat", "f", "idle", accessories={"neck": "red_scarf"}))
    pose = dict(POSES["idle"][0], accessories=None)
    pose.pop("accessories")
    drawn = sprites.render_frame(
        get("cat"), "f", pose, dpr=1.0, accessories=("red_scarf", "santa_hat")
    )
    assert both[0].toImage() == drawn.toImage(), "和直接画一帧的两件一个像素不差"

    # 同一个位置挤了两件（帽子和小灯笼都在头上）：层级高的小灯笼留下
    lantern = bank.frames("cat", "f", "idle", accessory="lantern")
    assert bank.frames("cat", "f", "idle", accessories=("santa_hat", "lantern")) is lantern
    assert not same(lantern, bank.frames("cat", "f", "idle", accessory="santa_hat"))

    # 不认识的、这身上一件也没有的：就是基本帧
    assert bank.frames("cat", "f", "idle", accessories=("no_such_hat",)) is plain
    assert bank.frames("cat", "f", "sleep", accessories=("santa_hat", "red_scarf")) is bank.frames(
        "cat", "f", "sleep"
    ), "睡着趴着：什么都不戴"


def test_looking_at_the_mouse_keeps_what_it_is_wearing(qapp):
    """眼神帧身上戴着的照戴：它一看向鼠标，帽子、围巾不会消失。"""
    bank = SpriteBank(dpr=1.0)
    worn = {"head": "santa_hat", "neck": "red_scarf"}
    plain = bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0))
    dressed = bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0), accessories=worn)
    assert plain is not None and dressed is not None
    assert dressed.toImage() != plain.toImage()
    drawn = sprites.render_frame(
        get("cat"), "f", dict(POSES["idle"][0], gaze=(0.5, 0.0)), dpr=1.0, accessories=worn
    )
    assert dressed.toImage() == drawn.toImage()
    assert bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0), accessories=worn) is dressed

    # 面向左的那一侧也戴着
    left = bank.gaze_frame("cat", "f", "idle", 0, True, (0.5, 0.0), accessories=worn)
    bare_left = bank.gaze_frame("cat", "f", "idle", 0, True, (0.5, 0.0))
    assert left is not None and bare_left is not None
    assert left.toImage() != bare_left.toImage()

    # 这一身一件也没有（都不认识）：就是不戴的那张，不另占一格眼神缓存
    bare = bank.gaze_frame("cat", "f", "idle", 0, False, (-0.5, 0.0), accessories=("nope",))
    assert bank.gaze_frame("cat", "f", "idle", 0, False, (-0.5, 0.0)) is bare


def test_dropping_the_extras_keeps_the_basic_frames(qapp):
    bank = SpriteBank(dpr=1.0)
    plain = bank.frames("cat", "f", "idle")
    hat = bank.frames("cat", "f", "idle", accessory="santa_hat")
    right = bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0))

    bank.drop_cached()
    assert bank.frames("cat", "f", "idle") is plain
    assert bank.frames("cat", "f", "idle", accessory="santa_hat") is not hat
    assert bank.gaze_frame("cat", "f", "idle", 0, False, (0.5, 0.0)) is not right


def test_the_shared_bank_is_built_on_demand_and_rebuilt_from_nothing(qapp):
    bank = sprites.rebuild_sprites()
    assert len(bank) == 0 and sprites.sprites() is bank, "同一个倍率下大家共用一份"
    bank.frames("duck", "f", "idle")
    assert len(bank) == len(POSES)

    fresh = sprites.rebuild_sprites()  # 登记了新角色、改了配色之后
    assert fresh is not bank and len(fresh) == 0
    assert len(fresh.frames("duck", "f", "idle")) == len(POSES["idle"])


def test_the_bank_for_the_contact_sheet_draws_everything_at_once_and_keeps_it(qapp):
    bank = SpriteBank.build(dpr=1.0)
    everyone = {(ch.id, variant) for ch in registered() for variant in ch.variant_ids}
    assert set(bank._groups) == everyone and len(bank) == len(everyone) * len(POSES)
    before = len(bank)
    for character, variant in sorted(everyone):
        bank.frames(character, variant, "idle", accessory="santa_hat")
        bank.gaze_frame(character, variant, "idle", 0, False, (0.5, 0.0))
    assert len(bank) == before and set(bank._groups) == everyone, (
        "对照图要一次看全：换来换去也不回收"
    )
