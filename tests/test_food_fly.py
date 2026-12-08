"""一口吃的从菜单飞到它嘴边：走的是一条抛物线，到了只通知一次，不飞了自己收起来；
窗口层只在它吃得下的时候才让吃的飞（投喂的行为本身在 test_feeding.py）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter

from deskling.render.motion import (
    FOOD_ARC_MAX_PX,
    FOOD_ARC_MIN_PX,
    food_arc,
    food_flight_sec,
)
from deskling.ui import food_fly
from deskling.ui.food_fly import FLY_SIZE, FoodFly


class Clock:
    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def nothing_left_flying():
    yield
    food_fly.cancel_all()
    assert food_fly.flying() == 0


# ---------------------------------------------------------------- 纯数学
def test_the_arc_starts_and_ends_exactly_where_told_and_bulges_upward():
    start, end = (100.0, 500.0), (600.0, 300.0)
    assert food_arc(start, end, 0.0) == start
    assert food_arc(start, end, 1.0) == end
    assert food_arc(start, end, -3.0) == start and food_arc(start, end, 7.0) == end
    top = food_arc(start, end, 0.5)
    assert top[1] < (start[1] + end[1]) / 2  # 中间比两端连线高：是抛出来的一道弧
    rise = (start[1] + end[1]) / 2 - top[1]
    assert FOOD_ARC_MIN_PX <= rise <= FOOD_ARC_MAX_PX


def test_short_throws_still_arc_and_very_long_ones_do_not_loop_the_loop():
    near = food_arc((0.0, 0.0), (40.0, 0.0), 0.5)
    assert 0.0 < -near[1] <= FOOD_ARC_MIN_PX + 0.01  # 近处也拱一下，不至于贴着直线滚过去
    far = food_arc((0.0, 0.0), (4000.0, 0.0), 0.5)
    assert -far[1] == pytest.approx(FOOD_ARC_MAX_PX)  # 再远也不飞到屏幕外面去


def test_flight_time_grows_with_distance_but_stays_quick():
    assert food_flight_sec(0) == 0.4 and food_flight_sec(50) == 0.4
    assert food_flight_sec(320) == 0.6
    assert food_flight_sec(480) == 0.9 and food_flight_sec(5000) == 0.9
    assert food_flight_sec(200) < food_flight_sec(400)


# ---------------------------------------------------------------- 飞行
def test_the_food_flies_along_the_arc_and_lands_exactly_once(qtbot):
    clk = Clock()
    landed, asked = [], []
    target = QPoint(600, 500)

    def where():
        asked.append(1)
        return target

    fly = FoodFly.launch("🐟", QPoint(100, 500), where, lambda: landed.append(1), clock=clk)
    qtbot.addWidget(fly)
    assert food_fly.flying() == 1 and fly.isVisible()
    assert fly.progress() == 0.0
    assert fly.pos() == QPoint(100 - FLY_SIZE // 2, 500 - FLY_SIZE // 2)  # 从出手的地方开始
    assert fly._sec == 0.9  # 五百像素：零点九秒

    clk.now += 0.45
    fly.step()
    assert fly.progress() == pytest.approx(0.5)
    x, y = food_arc((100.0, 500.0), (600.0, 500.0), 0.5)
    assert center(fly) == pytest.approx((x, y), abs=1.0)  # 窗口位置只能取整，差不到一个像素
    assert fly.y() < 500 - FLY_SIZE  # 半路上还在半空
    image = fly.grab().toImage()
    assert opaque_pixels(image) > 100, "看得到一个图标"

    clk.now += 0.45
    fly.step()
    assert landed == [1], "到嘴边了只通知一次"
    assert food_fly.flying() == 0 and not fly.isVisible()
    fly.step()
    assert asked == [1, 1, 1], "问过三次它在哪儿：出手前、半路上、到嘴边；落地之后不再问"


def test_a_moving_target_is_followed_until_the_last_moment(qtbot):
    clk = Clock()
    spot = QPoint(300, 400)
    fly = FoodFly.launch("🐟", QPoint(100, 400), lambda: spot, lambda: None, clock=clk)
    qtbot.addWidget(fly)
    spot = QPoint(900, 200)  # 它走开了
    clk.now += 0.2  # 这段路本来飞 0.4 秒：现在飞到一半
    fly.step()
    x, y = food_arc((100.0, 400.0), (900.0, 200.0), 0.5)
    assert center(fly) == pytest.approx((x, y), abs=1.0)  # 窗口位置只能取整，差不到一个像素


def test_cancelling_puts_it_away_without_saying_it_arrived(qtbot):
    clk = Clock()
    landed = []
    fly = FoodFly.launch("🐟", QPoint(100, 400), lambda: QPoint(300, 400), lambda: landed.append(1))
    qtbot.addWidget(fly)
    clk.now += 0.1
    fly.step()
    fly.cancel()
    assert landed == [] and food_fly.flying() == 0 and not fly.isVisible()
    fly.step()
    assert landed == []

    food_fly.cancel_all()
    again = FoodFly.launch(
        "🐟", QPoint(100, 400), lambda: QPoint(300, 400), lambda: landed.append(1)
    )
    qtbot.addWidget(again)
    other = FoodFly.launch(
        "🍙", QPoint(100, 400), lambda: QPoint(300, 400), lambda: landed.append(2)
    )
    qtbot.addWidget(other)
    assert food_fly.flying() == 2
    food_fly.cancel_all()
    assert food_fly.flying() == 0
    assert landed == []


def test_the_fly_never_gets_in_the_way_of_clicks(qtbot):
    fly = FoodFly.launch("🐟", QPoint(100, 400), lambda: QPoint(300, 400), lambda: None)
    qtbot.addWidget(fly)
    assert fly.testAttribute(Qt.WA_TransparentForMouseEvents)  # 点得到它下面的东西
    assert fly.focusPolicy() == Qt.NoFocus  # 也不抢焦点：你正在打的字不会断


def test_if_it_cannot_even_start_the_bite_is_handed_over_straight_away(caplog):
    landed = []

    def broken():
        raise RuntimeError("找不到它")

    with caplog.at_level("ERROR", logger="deskling.ui.food_fly"):
        assert FoodFly.launch("🐟", QPoint(100, 400), broken, lambda: landed.append(1)) is None
    assert landed == [1] and food_fly.flying() == 0, "不飞，直接算到了"
    assert "没飞起来" in caplog.text


def test_an_error_on_the_way_down_still_hands_the_bite_over(qtbot, caplog):
    clk = Clock()
    landed = []
    fly = FoodFly.launch(
        "🐟", QPoint(100, 400), lambda: QPoint(300, 400), lambda: landed.append(1), clock=clk
    )
    qtbot.addWidget(fly)
    fly._on_land = None  # 到了之后要做的这件事自己坏了
    clk.now += 1.0
    with caplog.at_level("ERROR", logger="deskling.ui.food_fly"):
        fly.step()
    assert landed == [] and food_fly.flying() == 0, "出错了也收干净，不留一个挂着的窗口"


def test_a_blank_emoji_still_draws_something_round(qtbot):
    clk = Clock()
    fly = FoodFly.launch("", QPoint(100, 400), lambda: QPoint(300, 400), lambda: None, clock=clk)
    qtbot.addWidget(fly)
    assert fly._emoji == ""
    assert opaque_pixels(fly.grab().toImage()) > 100  # 至少还有那一圈底


# ---------------------------------------------------------------- 小工具
def center(fly) -> tuple:
    """飞的那个图标此刻在屏幕上的中心点。"""
    return (fly.x() + fly.width() / 2, fly.y() + fly.height() / 2)


def opaque_pixels(image: QImage) -> int:
    """图里不透明（alpha > 0）的像素有几个。"""
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    w, stride = image.width(), image.bytesPerLine()
    raw = image.constBits()
    raw = bytes(raw)
    count = 0
    for y in range(image.height()):
        row = raw[y * stride : y * stride + w * 4]
        count += sum(1 for a in row[3::4] if a)
    return count


def test_opaque_pixels_counts_what_is_drawn(qtbot):
    image = QImage(40, 40, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    assert opaque_pixels(image) == 0
    p = QPainter(image)
    p.fillRect(4, 4, 10, 10, Qt.GlobalColor.red)
    p.setPen(Qt.GlobalColor.transparent)
    p.drawText(QPointF(30, 30), "x")
    p.end()
    assert opaque_pixels(image) == 100
