"""头顶气泡和漂浮小装饰（睡觉的 Zzz、跳舞的音符）。

气泡排在窗口顶部的气泡区里（高 BUBBLE_AREA）。台词先按窗口宽度换行，
超过 BUBBLE_MAX_LINES 行就截断加省略号，所以再长的句子也不会被窗口裁掉，
也不会盖住脑袋。
"""

from __future__ import annotations

from typing import Tuple

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen

from deskling.layout import BUBBLE_AREA, PAD, SW

BUBBLE_BG = (255, 253, 248, 242)  # 暖白，略透
BUBBLE_BORDER = (90, 70, 58)  # 描边褐
BUBBLE_TEXT = (70, 58, 52)  # 正文字色
BUBBLE_RADIUS = 9  # 圆角
BUBBLE_PAD_X = 22  # 文字区左右一共多留的宽度
BUBBLE_PAD_Y = 12  # 文字区上下一共多留的高度
BUBBLE_MAX_W = 230  # 气泡里文字区的最大宽度（还要受窗口宽度限制）
BUBBLE_MAX_LINES = 3  # 最多排这么多行，再长就截断
BUBBLE_TOP_GAP = 2  # 气泡顶离窗口上沿的最小距离
BUBBLE_HEAD_GAP = 14  # 气泡底离宠物头顶的距离
BUBBLE_TAIL_H = 9  # 小尾巴的高度
ELLIPSIS = "…"

SLEEP_FLOAT = (120, 130, 180, 200)  # Zzz 的蓝紫
DANCE_FLOAT = (240, 130, 170, 210)  # 音符的粉


def text_max_width(window_width: int) -> int:
    """气泡里文字区最多多宽：不超过 BUBBLE_MAX_W，也不能把气泡挤出窗口。"""
    return max(40, min(BUBBLE_MAX_W, window_width - BUBBLE_PAD_X))


def wrap_text(fm: QFontMetrics, text: str, max_w: int):
    """排好版的文本矩形和所用的换行方式。

    平时按词换行；碰到一个词就超过宽度的（长网址之类）改成任意位置换行，
    否则气泡会宽到出界。
    """
    flags = Qt.TextWordWrap
    rect = fm.boundingRect(QRect(0, 0, max_w, 400), flags | Qt.AlignCenter, text)
    if rect.width() > max_w:
        flags = Qt.TextWrapAnywhere
        rect = fm.boundingRect(QRect(0, 0, max_w, 400), flags | Qt.AlignCenter, text)
    return rect, flags


def fit_bubble_text(
    fm: QFontMetrics, text: str, max_w: int, max_lines: int = BUBBLE_MAX_LINES
) -> str:
    """把台词裁到 max_lines 行以内（超出的部分换成省略号）。"""
    line_height = fm.lineSpacing()
    limit = line_height * max_lines + 1

    def height_of(candidate: str) -> int:
        return wrap_text(fm, candidate, max_w)[0].height()

    if height_of(text) <= limit:
        return text
    lo, hi = 0, len(text)  # 二分：找最长的前缀，加上省略号后还放得下
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if height_of(text[:mid] + ELLIPSIS) <= limit:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + ELLIPSIS


def measure_bubble(
    fm: QFontMetrics, text: str, anchor_x: int, window_width: int
) -> Tuple[int, int, int, int]:
    """气泡的位置和大小 (x, y, 宽, 高)。text 应该已经经过 fit_bubble_text。"""
    rect, _flags = wrap_text(fm, text, text_max_width(window_width))
    bw, bh = rect.width() + BUBBLE_PAD_X, rect.height() + BUBBLE_PAD_Y
    bx = min(max(anchor_x - bw // 2, 0), window_width - bw)
    by = max(BUBBLE_AREA - bh - BUBBLE_HEAD_GAP, BUBBLE_TOP_GAP)
    return bx, by, bw, bh


def bubble_path(bx: int, by: int, bw: int, bh: int, anchor_x: int) -> QPainterPath:
    """圆角矩形 + 指向 anchor_x 的小尾巴。"""
    path = QPainterPath()
    path.addRoundedRect(QRectF(bx, by, bw, bh), BUBBLE_RADIUS, BUBBLE_RADIUS)
    tx = min(max(anchor_x, bx + 14), bx + bw - 14)
    path.moveTo(tx - 5, by + bh - 1)
    path.lineTo(tx, by + bh + BUBBLE_TAIL_H)
    path.lineTo(tx + 5, by + bh - 1)
    return path


def draw_bubble(p: QPainter, text: str, anchor_x: int, window_width: int, font: QFont) -> None:
    """在头顶画一个带小尾巴的圆角气泡。anchor_x 是尾巴指向的位置（宠物头顶）。"""
    p.setFont(font)
    fm = p.fontMetrics()
    text = fit_bubble_text(fm, text, text_max_width(window_width))
    bx, by, bw, bh = measure_bubble(fm, text, anchor_x, window_width)
    _rect, flags = wrap_text(fm, text, text_max_width(window_width))
    p.setPen(QPen(QColor(*BUBBLE_BORDER), 1.4))
    p.setBrush(QColor(*BUBBLE_BG))
    p.drawPath(bubble_path(bx, by, bw, bh, anchor_x))
    p.setPen(QColor(*BUBBLE_TEXT))
    p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter | flags, text)


def draw_floats(p: QPainter, glyph: str, color, now: float, font: QFont) -> None:
    """Zzz / 音符等漂浮小装饰：三个错相位向上飘、渐隐。"""
    p.setFont(font)
    for k in range(3):
        phase = (now * 0.7 + k / 3) % 1.0
        x = PAD + SW // 2 + (18 if k % 2 else -24) + k * 6
        y = BUBBLE_AREA + 8 - phase * 46
        c = QColor(color)
        c.setAlpha(int(c.alpha() * (1 - phase)))
        p.setPen(QPen(c, 1))
        p.drawText(QPoint(int(x), int(y)), glyph * (k + 1) if glyph == "Z" else glyph)


def float_color(state: str):
    """状态对应的漂浮装饰；没有的话返回 (None, None)。"""
    if state == "sleep":
        return "Z", QColor(*SLEEP_FLOAT)
    if state == "dance":
        return "♪", QColor(*DANCE_FLOAT)
    return None, None
