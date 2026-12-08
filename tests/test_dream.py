"""梦境泡泡：挑哪个梦只看当天那几个数，画出来不越界、要停就能停。"""

import math
import random
from collections import Counter

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QPainter

from deskling.behavior.stats import DayStat
from deskling.render.dream import (
    DREAM_KINDS,
    DREAM_OPACITY,
    Dream,
    draw_dream,
    dream_rect,
    pick_dream,
)

FULL = DayStat(pomodoros=2, night=1800.0, pats=9, chats=1)  # 这一天什么事都有一点
PAD = 6  # 画的时候四周再留这么多，dream_rect 之外有没有画到东西一眼能看出来


def _image(kind, count=0, now=0.0, scale=1.0, reduced=False, opacity=None):
    """把一个梦泡画在一张透明图上，泡泡的 dream_rect 离图边正好 PAD 像素。

    返回 (图, dream_rect 在图上的位置)。
    """
    box = dream_rect(0.0, 0.0, scale)
    center = QPointF(PAD - box.left(), PAD - box.top())
    image = QImage(
        int(math.ceil(box.width())) + PAD * 2,
        int(math.ceil(box.height())) + PAD * 2,
        QImage.Format.Format_ARGB32,
    )
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    if opacity is not None:
        p.setOpacity(opacity)
    draw_dream(p, center.x(), center.y(), now, Dream(kind, count), scale, reduced)
    p.end()
    return image, QRectF(box).translated(center)


def _alphas(image):
    """每个像素的 alpha，按行排成一个列表。"""
    raw = bytes(image.constBits())
    return [raw[i] for i in range(3, len(raw), 4)]


def _lit(image, rect=None):
    """有多少像素不是透明的。给了 rect 就只数 rect 外面的。

    「里面」按最宽的算法算：像素格只要沾到 rect 一点就算在里面，报出来的外面像素才是真外面。
    """
    width = image.width()
    inside = None
    if rect is not None:
        inside = (
            math.floor(rect.left()),
            math.floor(rect.top()),
            math.ceil(rect.right()),
            math.ceil(rect.bottom()),
        )
    count = 0
    for index, alpha in enumerate(_alphas(image)):
        if not alpha:
            continue
        if inside is not None:
            x, y = index % width, index // width
            if inside[0] <= x < inside[2] and inside[1] <= y < inside[3]:
                continue
        count += 1
    return count


# ---------------------------------------------------------------- 选哪个梦
def test_the_day_decides_in_a_fixed_order():
    assert pick_dream(None) is None, "没记录就没梦"
    assert pick_dream(DayStat()) is None, "什么都没做也没梦"
    assert pick_dream(FULL) == Dream("pomodoro", 2), "先梦一起专注过的番茄钟，个数照实"
    assert pick_dream(FULL, used=["pomodoro"]) == Dream("night")
    assert pick_dream(FULL, used=["pomodoro", "night"]) == Dream("pat")
    assert pick_dream(FULL, used=("pomodoro", "night", "pat")) == Dream("chat")
    fetch = pick_dream(FULL, used=DREAM_KINDS[:4], fetched=True, fed=1)
    assert fetch == Dream("fetch")
    assert pick_dream(FULL, used=DREAM_KINDS[:5], fed=1) == Dream("feed")
    assert pick_dream(FULL, used=DREAM_KINDS[:6], fetched=True, fed=1) is None, "都梦过了就不梦"


def test_each_thing_needs_enough_of_it():
    assert pick_dream(DayStat(pats=4)) is None, "摸了四下还不够"
    assert pick_dream(DayStat(pats=5)) == Dream("pat"), "摸够五下才梦到摸头"
    assert pick_dream(DayStat(night=1.0)) == Dream("night")
    assert pick_dream(DayStat(chats=1)) == Dream("chat")
    assert pick_dream(None, fetched=True) == Dream("fetch")
    assert pick_dream(None, fetched=False, fed=0) is None
    assert pick_dream(None, fed=1) == Dream("feed")
    assert pick_dream(DayStat(), fed=1, fetched=True) == Dream("fetch"), "叼回来排在吃过前面"


def test_a_night_never_repeats_a_dream():
    seen = []
    while True:
        dream = pick_dream(FULL, used=seen, fetched=True, fed=1)
        if dream is None:
            break
        assert dream.kind not in seen
        seen.append(dream.kind)
    assert seen == list(DREAM_KINDS[:6]), "一件事一个梦，做完就歇"


def test_bad_records_are_just_zero():
    class Odd:
        pomodoros = "three"
        night = None
        pats = -3
        chats = 2.7

    assert pick_dream(Odd()) == Dream("chat"), "认不出来的当 0，小数取整，不抛错"
    assert pick_dream(object()) is None
    assert pick_dream("not a day") is None


def test_the_shadow_comes_occasionally_and_only_once():
    day = DayStat(chats=1)
    # 骰子（rng.random()）小于三分之一才梦到剪影：种子 1 掷出 0.134，种子 0 掷出 0.844
    assert pick_dream(day, echo=True, rng=random.Random(1)) == Dream("echo")
    assert pick_dream(day, echo=True, rng=random.Random(0)) == Dream("chat")
    assert pick_dream(day, rng=random.Random(1)) == Dream("chat"), "不在等待期就不梦到它"
    assert pick_dream(day, echo=True) == Dream("chat"), "没有骰子就不掷，照旧梦当天的事"
    already = pick_dream(day, echo=True, rng=random.Random(1), used=["echo"])
    assert already == Dream("chat"), "一晚只出现一次"
    # 大约每三个梦里有一个
    rng = random.Random(7)
    hits = sum(pick_dream(day, echo=True, rng=rng).kind == "echo" for _ in range(3000))
    assert 900 <= hits <= 1100, hits
    # 当天一件可梦的事都没有：不为剪影硬造一个梦
    assert pick_dream(None, echo=True, rng=random.Random(1)) is None


# ---------------------------------------------------------------- 画出来
def test_every_kind_draws_inside_dream_rect_and_nowhere_else(qapp):
    for kind in DREAM_KINDS:
        for count in (0, 1, 3, 5, 7, 12):
            image, rect = _image(kind, count)
            assert image.width() > 0 and image.height() > 0
            assert _lit(image) > 200, (kind, count, "泡泡是画得出来的")
            assert _lit(image, rect) == 0, (kind, count, "dream_rect 之外一个像素都没画到")
            assert _lit(image) == _lit(_image(kind, count)[0]), (kind, "画两遍一样")


def test_dream_rect_is_the_size_it_claims(qapp):
    box = dream_rect(10.0, 20.0)
    assert box.width() <= 100 and box.height() <= 88, "盖不过头顶 88 像素的气泡区"
    assert box.contains(QPointF(10.0, 20.0)), "中心在矩形里"
    double = dream_rect(10.0, 20.0, 2.0)
    assert double.width() == 2 * box.width() and double.height() == 2 * box.height()
    assert double.top() < box.top() and double.bottom() > box.bottom(), "以中心为基准放大"
    image, rect = _image("pomodoro", 5, scale=2.0)
    assert _lit(image) > 200 and _lit(image, rect) == 0


def test_reduced_motion_means_exactly_the_same_picture(qapp):
    for kind in DREAM_KINDS:
        still_a, _ = _image(kind, 3, now=0.0, reduced=True)
        still_b, _ = _image(kind, 3, now=1.7, reduced=True)
        assert still_a == still_b, kind
    # 平时是轻轻浮动的：0.6 秒是四分之一个来回，正好挪到最低处（往下 1.2 像素）
    low, _ = _image("pomodoro", 3, now=0.0)
    high, _ = _image("pomodoro", 3, now=0.6)
    assert low != high
    assert low.size() == high.size()
    assert 1 <= _extent(high)[0] - _extent(low)[0] <= 3, "头一行往下挪了一两个像素"
    assert 1 <= _extent(high)[1] - _extent(low)[1] <= 3, "末一行也往下挪了同样多"
    assert abs((_extent(low)[1] - _extent(low)[0]) - (_extent(high)[1] - _extent(high)[0])) <= 1


def _extent(image):
    """画到东西的头一行和最后一行。"""
    width = image.width()
    rows = [index // width for index, alpha in enumerate(_alphas(image)) if alpha]
    return (rows[0], rows[-1]) if rows else (-1, -1)


def _body_alpha(image):
    """泡泡底色那一片的不透明度（最多的那个非零 alpha；描边和小圆叠上去的地方更深，不算）。"""
    counted = Counter(alpha for alpha in _alphas(image) if alpha)
    return counted.most_common(1)[0][0]


def test_the_caller_keeps_its_own_fade_and_transform(qapp):
    plain, _ = _image("night")
    assert abs(_body_alpha(plain) - int(round(DREAM_OPACITY * 255))) <= 2, "本来就不到 1"
    faded, _ = _image("night", opacity=0.5)
    assert abs(_body_alpha(faded) - int(round(0.5 * DREAM_OPACITY * 255))) <= 2, (
        "调用方的淡入和泡泡自己的透明度乘在一起"
    )
    assert abs(_lit(faded) - _lit(plain)) <= 20, "淡入只改浓淡，不改样子"
    # 画完以后画笔还是调用方的那样
    canvas = QImage(60, 60, QImage.Format.Format_ARGB32)
    canvas.fill(Qt.GlobalColor.transparent)
    p = QPainter(canvas)
    p.setOpacity(0.3)
    p.translate(5.0, 6.0)
    before = p.transform()
    draw_dream(p, 20.0, 20.0, 0.0, Dream("night"))
    assert p.opacity() == 0.3 and p.transform() == before
    p.end()
    assert _lit(canvas) > 200, "真的画上去了"


def test_an_unknown_kind_is_just_an_empty_bubble(qapp):
    image, rect = _image("no-such-dream")
    assert _lit(image) > 200 and _lit(image, rect) == 0
