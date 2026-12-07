"""渲染：每个角色、每种形态、每个状态的每一帧都画得出来，镜像正确，查不到能回退。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics, QPainter, QPixmap

from deskling.characters import get, registered
from deskling.layout import BUBBLE_AREA, PAD, SH, SW
from deskling.render.particles import heart_path
from deskling.render.poses import POSES, STATES
from deskling.render.sheet import CELL_H, CELL_W, COLS, render_sheet
from deskling.render.speech import (
    BUBBLE_HEAD_GAP,
    BUBBLE_PAD_X,
    BUBBLE_PAD_Y,
    BUBBLE_TOP_GAP,
    ELLIPSIS,
    draw_bubble,
    fit_bubble_text,
    float_color,
    measure_bubble,
    text_max_width,
    wrap_text,
)
from deskling.render.sprites import SCALE, SpriteBank, render_frame
from deskling.ui.fonts import BUBBLE_FONT_SIZE, ui_font

SAMPLE = 4  # 数不透明像素时的采样间隔（全数太慢）


@pytest.fixture(scope="module")
def bank(qapp):
    return SpriteBank.build()


def opaque_samples(pixmap):
    """位图里不透明采样点的个数。"""
    img = pixmap.toImage()
    return sum(
        1
        for y in range(0, img.height(), SAMPLE)
        for x in range(0, img.width(), SAMPLE)
        if (img.pixel(x, y) >> 24) != 0
    )


def all_keys():
    for ch in registered():
        for variant in ch.variants:
            for state in STATES:
                yield ch.id, variant.id, state


def test_bank_covers_every_character_variant_and_state(bank):
    for cid, vid, state in all_keys():
        assert len(bank.frames(cid, vid, state)) == len(POSES[state]), (cid, vid, state)
        assert len(bank.frames(cid, vid, state, flipped=True)) == len(POSES[state])
    assert set(bank.states()) == set(STATES)


def test_every_frame_is_visible_and_the_right_size(bank):
    for cid, vid, state in all_keys():
        for frame in bank.frames(cid, vid, state):
            assert frame.width() == SW * SCALE and frame.height() == SH * SCALE
            assert frame.devicePixelRatio() == SCALE
            assert opaque_samples(frame) > 40, (cid, vid, state)  # 不是一张空图


def opaque_span_row(img, y, alpha_floor=24):
    """一行里不透明像素的 (最左, 最右)；整行透明返回 None。

    阈值取 24 而不是 1：抗锯齿在轮廓外会留下 alpha 1～2 的「幽灵列」，
    镜像重采样时这一侧消失、那一侧还在，跨度比较就会被几像素的噪声带偏。
    """
    xs = [x for x in range(img.width()) if (img.pixel(x, y) >> 24) >= alpha_floor]
    return (xs[0], xs[-1]) if xs else None


@pytest.mark.parametrize(
    "cid,vid,state",
    [
        ("cat", "f", "walk"),
        ("cat", "m", "sleep"),
        ("duck", "m", "dance"),
        ("duck", "f", "held"),
        ("cat", "f", "fall"),
        ("duck", "m", "blink"),
        ("cat", "m", "read"),
        ("cat", "f", "nod"),
        ("duck", "f", "hug"),
        ("duck", "m", "yawn"),
        ("cat", "f", "sweep"),
    ],
)
def test_flipped_frames_are_horizontal_mirrors(bank, cid, vid, state):
    """镜像帧是用平滑变换得到的，边缘像素有半像素级的重采样，
    所以这里比的是轮廓：每一行不透明像素的范围应该是左右翻转的。"""
    for frame, mirror in zip(bank.frames(cid, vid, state), bank.frames(cid, vid, state, True)):
        a, b = frame.toImage(), mirror.toImage()
        last = a.width() - 1
        for y in range(0, a.height(), 5):
            span, flipped = opaque_span_row(a, y), opaque_span_row(b, y)
            assert (span is None) == (flipped is None), (cid, vid, state, y)
            if span is None:
                continue
            # 边缘极淡的一列像素可能在重采样时消失或出现，允许 2 像素误差
            assert abs(flipped[0] - (last - span[1])) <= 2, (cid, vid, state, y)
            assert abs(flipped[1] - (last - span[0])) <= 2, (cid, vid, state, y)
        drawn = opaque_samples(frame)
        assert abs(opaque_samples(mirror) - drawn) <= max(4, drawn // 20)


def test_unknown_character_falls_back_to_the_default_one(bank):
    fallback = bank.frames("duck", "m", "idle")  # 默认角色的第一个形态
    assert bank.frames("nope", "x", "idle") is fallback


def test_unknown_variant_falls_back_to_the_first_one(bank):
    assert bank.frames("cat", "x", "walk") is bank.frames("cat", "m", "walk")


def test_state_without_frames_falls_back_to_idle(bank):
    assert bank.frames("cat", "f", "moonwalk") is bank.frames("cat", "f", "idle")
    assert bank.frames("cat", "f", "moonwalk", True) is bank.frames("cat", "f", "idle", True)


def test_characters_and_variants_look_different(bank):
    cat_f = bank.frames("cat", "f", "idle")[0].toImage()
    assert bank.frames("duck", "f", "idle")[0].toImage() != cat_f
    assert bank.frames("cat", "m", "idle")[0].toImage() != cat_f  # 形态配色不同


def test_single_frame_can_be_rendered_without_a_bank(qapp):
    assert opaque_samples(render_frame(get("cat"), "f", POSES["idle"][0])) > 40


def test_sheet_contains_every_frame(qapp):
    from deskling.render.sheet import sheet_cells

    bank = SpriteBank.build()
    sheet = render_sheet(bank)
    total = len(sheet_cells(bank))
    assert sheet.width() == COLS * CELL_W
    assert sheet.height() == ((total + COLS - 1) // COLS) * CELL_H
    assert (sheet.toImage().pixel(1, 1) >> 24) != 0  # 画了底色


def _paint(text, anchor):
    canvas = QPixmap(SW + PAD * 2, BUBBLE_AREA + SH)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    draw_bubble(painter, text, anchor, canvas.width(), ui_font(BUBBLE_FONT_SIZE))
    painter.end()
    return canvas.toImage()


def test_bubble_is_drawn_above_the_head(qapp):
    img = _paint("喵~ 我来啦", PAD + SW // 2)
    above_head = sum(
        1
        for y in range(BUBBLE_AREA)
        for x in range(0, img.width(), 2)
        if (img.pixel(x, y) >> 24) != 0
    )
    assert above_head > 200


def test_short_bubble_is_one_line_and_the_same_size_as_before(qapp):
    fm = QFontMetrics(ui_font(BUBBLE_FONT_SIZE))
    width = SW + PAD * 2
    text = "喵~ 我来啦"
    assert fit_bubble_text(fm, text, text_max_width(width)) == text
    bx, by, bw, bh = measure_bubble(fm, text, PAD + SW // 2, width)
    rect, flags = wrap_text(fm, text, text_max_width(width))
    assert flags == Qt.TextWordWrap
    assert (bw, bh) == (rect.width() + BUBBLE_PAD_X, rect.height() + BUBBLE_PAD_Y)
    assert by == BUBBLE_AREA - bh - BUBBLE_HEAD_GAP


def test_one_oversized_word_is_broken_anywhere(qapp):
    fm = QFontMetrics(ui_font(BUBBLE_FONT_SIZE))
    max_w = text_max_width(SW + PAD * 2)
    assert wrap_text(fm, "喵~ 我来啦", max_w)[1] == Qt.TextWordWrap
    rect, flags = wrap_text(fm, "x" * 200, max_w)
    assert flags == Qt.TextWrapAnywhere
    assert rect.width() <= max_w


@pytest.mark.parametrize(
    "text",
    [
        "摸鱼督察大队长就是我",  # 10 个字，原来刚好放得下
        "好嘞，今天也要一起把 bug 改完哦~",  # 16 个字，原来会被窗口两边裁掉
        "这是一条特别特别长的话" * 6,  # 远超三行
        "x" * 200,  # 一个超长的英文「单词」
        "https://example.com/a/very/long/path?query=1&other=2",
        "喵",
        "",
        "……",
    ],
)
def test_bubble_always_fits_inside_the_window_and_off_the_head(qapp, text):
    fm = QFontMetrics(ui_font(BUBBLE_FONT_SIZE))
    width = SW + PAD * 2
    for anchor in (0, PAD + SW // 2, width):
        fitted = fit_bubble_text(fm, text, text_max_width(width))
        bx, by, bw, bh = measure_bubble(fm, fitted, anchor, width)
        assert bx >= 0 and bx + bw <= width, ("超出窗口", text[:12], anchor)
        assert by >= BUBBLE_TOP_GAP
        assert by + bh <= BUBBLE_AREA - BUBBLE_HEAD_GAP + 1, ("盖住头顶", text[:12])
        # 短句原样显示；被截断的句子一定带省略号
        assert fitted == text or ELLIPSIS in fitted


def test_long_bubble_wraps_onto_more_lines(qapp):
    fm = QFontMetrics(ui_font(BUBBLE_FONT_SIZE))
    width = SW + PAD * 2
    max_w = text_max_width(width)
    short = measure_bubble(fm, "喵~", width // 2, width)
    two_lines = measure_bubble(
        fm,
        fit_bubble_text(fm, "好嘞，今天也要一起把 bug 改完哦~", max_w),
        width // 2,
        width,
    )
    assert two_lines[3] > short[3]  # 变高了
    assert two_lines[2] <= max_w + BUBBLE_PAD_X  # 但没有变宽到出界


def test_float_decorations_per_state():
    assert float_color("sleep")[0] == "Z"
    assert float_color("dance")[0] == "♪"
    assert float_color("idle") == (None, None)


def test_heart_path_has_extent():
    rect = heart_path(10, 10, 8).boundingRect()
    assert rect.width() > 8 and rect.height() > 8
