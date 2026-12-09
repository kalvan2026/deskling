"""配角与节日小物的绘制：蜗牛、灯笼、福字都画得出来、站在对的位置，参数不合法也不抛。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap

from deskling.render import decor

W, H, CX, GY = 200, 160, 100, 120  # 蜗牛：画布大小、水平中心、脚底
HX, HY = 60, 20  # 灯笼的挂点


def render(width, height, draw):
    """在透明画布上画一张图。"""
    pm = QPixmap(width, height)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    draw(p)
    p.end()
    return pm


def pixels(pixmap):
    """每个像素的 ARGB，用来逐像素比较两张图。"""
    img = pixmap.toImage()
    return [img.pixel(x, y) for y in range(img.height()) for x in range(img.width())]


def opaque_bounds(pixmap, alpha_floor=40):
    """不透明像素的外接框 (left, top, right, bottom)；整张透明返回 None。"""
    img = pixmap.toImage()
    xs, ys = [], []
    for y in range(img.height()):
        for x in range(img.width()):
            if (img.pixel(x, y) >> 24) >= alpha_floor:
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def has_color(pixmap, rgb, tolerance=6, where=None, min_alpha=200):
    """图里有没有接近 rgb 的颜色（默认要求基本不透明）；where 是一个 (x, y) -> bool 的筛选。"""
    img = pixmap.toImage()
    r, g, b = rgb
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixel(x, y)
            if (c >> 24) < min_alpha:
                continue
            if (
                abs((c >> 16) % 256 - r) <= tolerance
                and abs((c >> 8) % 256 - g) <= tolerance
                and abs(c % 256 - b) <= tolerance
                and (where is None or where(x, y))
            ):
                return True
    return False


def snail(phase=0.0, carrying=None):
    return render(W, H, lambda p: decor.draw_snail(p, CX, GY, phase, carrying=carrying))


def lantern(now, sway=1.0, glow=1.0):
    return render(120, 120, lambda p: decor.draw_lantern(p, HX, HY, now, sway, glow=glow))


def fu(size=48, inverted=False):
    return render(120, 120, lambda p: decor.draw_fu(p, 60, 60, size, inverted=inverted))


# ---------------------------------------------------------------- 蜗牛
def test_snail_stands_on_the_ground_and_is_about_64_wide(qapp):
    pm = snail()
    left, top, right, bottom = opaque_bounds(pm)
    assert bottom == GY  # 脚底正好踩在 ground_y 上
    assert opaque_bounds(pm.copy(0, GY + 2, W, H - GY - 2)) is None  # 脚下没有东西
    assert CX - 36 <= left <= CX - 30  # 以 cx 为中心，大约 64 宽
    assert CX + 28 <= right <= CX + 34
    assert GY - 58 <= top <= GY - 50  # 头顶（最长的触角尖）不超过 56 高
    assert decor.SNAIL_W == 64 and decor.SNAIL_H == 56


def test_snail_gait_changes_the_body_and_the_letter_is_optional(qapp):
    still = pixels(snail())
    assert pixels(snail(phase=0.5)) != still  # 身体伸缩、触角轻摆
    assert pixels(snail(phase=0.25)) != still
    with_letter = snail(carrying="letter")
    assert pixels(with_letter) != still
    assert opaque_bounds(with_letter)[2] > opaque_bounds(snail())[2] + 2  # 信伸出右边
    assert pixels(snail(carrying="banana")) == still  # 不认识的东西不叼


def test_snail_wears_a_postman_cap_and_carries_a_bag(qapp):
    pm = snail()
    hat = (decor.HAT.red(), decor.HAT.green(), decor.HAT.blue())
    bag = (decor.BAG_FLAP.red(), decor.BAG_FLAP.green(), decor.BAG_FLAP.blue())
    gold = (decor.GOLD.red(), decor.GOLD.green(), decor.GOLD.blue())
    # 帽子（墨绿）在头顶右上方——它面朝右；邮包（皮褐）在左边；帽徽和包扣是金的
    assert has_color(pm, hat, where=lambda x, y: x > CX + 4 and y < GY - 40)
    assert has_color(pm, bag, where=lambda x, y: x < CX - 8)
    assert has_color(pm, gold, where=lambda x, y: y < GY - 40)  # 帽徽
    buckle = lambda x, y: x < CX - 8 and y > GY - 30  # noqa: E731
    assert has_color(pm, gold, where=buckle, min_alpha=120, tolerance=10)  # 包扣只有两三个像素大
    assert has_color(pm, (47, 44, 66), tolerance=3)  # 眼睛


# ---------------------------------------------------------------- 灯笼
def test_lantern_hangs_from_its_hook_and_fits_its_box(qapp):
    pm = lantern(0.0, sway=0.0)
    left, top, right, bottom = opaque_bounds(pm)
    half = decor.LANTERN_W // 2
    assert decor.LANTERN_W == 28 and decor.LANTERN_H == 56
    assert HY - 1 <= top <= HY  # 吊绳从挂点开始
    assert bottom == HY + decor.LANTERN_H  # 流苏垂到 LANTERN_H
    assert left >= HX - half - 1 and right <= HX + half + 1
    assert right - left >= decor.LANTERN_W - 2  # 灯笼身是圆鼓的
    assert opaque_bounds(pm.copy(0, 0, 120, HY - 2)) is None  # 挂点上面没有东西


def test_lantern_is_a_soft_orange_red(qapp):
    body = lantern(0.0, sway=0.0, glow=0.0).toImage().pixel(HX, HY + decor.LANTERN_ROPE + 15)
    assert (body >> 16) % 256 > 180 and (body % 256) < 110  # 偏橘的红，不是刺眼的大红
    assert has_color(lantern(0.0, sway=0.0, glow=0.0), (240, 186, 88), tolerance=8)  # 金色收口


def test_lantern_stays_still_when_sway_is_zero(qapp):
    still = pixels(lantern(0.0, sway=0.0))
    assert pixels(lantern(2.7, sway=0.0)) == still
    assert pixels(lantern(123.4, sway=0.0)) == still
    assert pixels(lantern(0.0)) != pixels(lantern(1.35))  # 平时是会摆的
    assert pixels(lantern(1.35)) != pixels(lantern(2.7))


def test_lantern_glow_is_faint_and_optional(qapp):
    with_glow = lantern(0.0, sway=0.0)
    without = lantern(0.0, sway=0.0, glow=0.0)
    assert pixels(with_glow) != pixels(without)
    # 灯笼身旁边 20 像素处只是略微变暖，不是一块硬邦邦的黄
    beside = with_glow.toImage().pixel(HX + 20, HY + decor.LANTERN_ROPE + 15)
    assert 0 < (beside >> 24) < 60
    assert (
        opaque_bounds(with_glow, alpha_floor=1)[2] - opaque_bounds(without, alpha_floor=1)[2] >= 16
    )


# ---------------------------------------------------------------- 福字
def test_fu_is_a_diamond_of_red_paper(qapp):
    pm = fu()
    assert opaque_bounds(pm) == (60 - 25, 60 - 25, 60 + 24, 60 + 24)  # 对角线 48 加描边
    img = pm.toImage()
    assert (img.pixel(60, 60 - 22) >> 24) > 200  # 上角是纸
    assert (img.pixel(60 - 22, 60 - 22) >> 24) == 0  # 菱形：四个角是空的
    assert (img.pixel(60 + 22, 60 + 22) >> 24) == 0
    red = img.pixel(60 - 18, 60)
    assert (red >> 16) % 256 > 170 and (red % 256) < 90  # 红纸


def test_fu_can_be_hung_upside_down(qapp):
    assert pixels(fu()) != pixels(fu(inverted=True))  # 字倒过来了，纸还是那张纸
    assert opaque_bounds(fu()) == opaque_bounds(fu(inverted=True))


def test_fu_font_lists_chinese_families(qapp):
    font = decor.fu_font(24)
    # 候选只保留这台机器上真有的：把一串没有的族名交给 Qt 挑，字体引擎会卡。
    # 字体被裁过的机器（无头 CI）一个候选都没有，那时交给 Qt 自己挑，族名不验
    picked = decor.fu_candidate_families()
    if picked:
        assert list(font.families()) == picked
        assert all(f in decor.FU_FAMILIES for f in font.families())
    assert font.pixelSize() == 24
    assert decor.fu_font(0).pixelSize() >= 1


# ---------------------------------------------------------------- 防御
def test_bad_arguments_are_ignored_instead_of_raising(qapp):
    # 画笔是 None
    decor.draw_snail(None, 0, 0, 0.0)
    decor.draw_lantern(None, 0, 0, 0.0)
    decor.draw_fu(None, 0, 0, 10)

    # 画笔已经结束：什么都不画
    pm = QPixmap(40, 40)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.end()
    decor.draw_snail(p, 20, 30, 0.5)
    decor.draw_lantern(p, 20, 0, 1.0)
    decor.draw_fu(p, 20, 20, 20)
    assert opaque_bounds(pm) is None

    # 数值离谱：负数、NaN、无穷、相位超出 0~1、None——能画的画，不能画的跳过
    wild = render(
        200,
        160,
        lambda p: (
            decor.draw_snail(p, 100.0, 150.0, 7.0),
            decor.draw_snail(p, float("nan"), -5.0, 0.0),
            decor.draw_lantern(p, 150, 20, float("inf"), sway=-3.0, glow=99.0),
            decor.draw_fu(p, 20, 100, -4),
            decor.draw_fu(p, 40, 100, 0),
            decor.draw_fu(p, 60, 100, None),
        ),
    )
    bounds = opaque_bounds(wild)
    assert bounds is not None
    assert bounds[3] <= 150  # 没有任何东西画到 ground_y 以下
    assert bounds[2] - bounds[0] > 60  # 蜗牛和灯笼都在


@pytest.mark.parametrize("phase", [-1.0, 0.0, 0.5, 1.0, 2.0])
def test_phase_outside_0_1_is_clamped_and_still_draws(qapp, phase):
    bounds = opaque_bounds(snail(phase))
    assert bounds is not None
    assert bounds[3] == GY
