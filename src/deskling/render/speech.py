"""头顶气泡和漂浮小装饰（睡觉的 Zzz、跳舞的音符）。

气泡排在窗口顶部的气泡区里（高 BUBBLE_AREA；界面字号调大时窗口会把这一段加高）。台词先按窗口宽度换行，
超过 BUBBLE_MAX_LINES 行就截断加省略号，所以再长的句子也不会被窗口裁掉，
也不会盖住脑袋。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Tuple

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QRegion,
    QTextLayout,
    QTextLine,
    QTextOption,
)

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


@dataclass(frozen=True)
class BubbleStyle:
    """气泡的配色。默认是暖白、略透、细描边。高对比给看小字吃力的人：
    底色完全不透明（后面的壁纸再花也不透过来）、描边粗一倍而且更深、字色更深。"""

    bg: Tuple[int, ...] = BUBBLE_BG
    border: Tuple[int, ...] = BUBBLE_BORDER
    border_width: float = 1.4
    text: Tuple[int, ...] = BUBBLE_TEXT


BUBBLE_STYLE = BubbleStyle()
HIGH_CONTRAST_STYLE = BubbleStyle(
    bg=(255, 254, 252, 255),
    border=(48, 36, 30),
    border_width=2.0,
    text=(26, 20, 18),
)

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
    fm: QFontMetrics, text: str, anchor_x: int, window_width: int, extra: int = 0
) -> Tuple[int, int, int, int]:
    """气泡的位置和大小 (x, y, 宽, 高)。text 应该已经经过 fit_bubble_text。
    ``extra`` 是气泡区比默认高出来多少（窗口为了大字号加高的那一截）。"""
    rect, _flags = wrap_text(fm, text, text_max_width(window_width))
    bw, bh = rect.width() + BUBBLE_PAD_X, rect.height() + BUBBLE_PAD_Y
    bx = min(max(anchor_x - bw // 2, 0), window_width - bw)
    by = max(BUBBLE_AREA + extra - bh - BUBBLE_HEAD_GAP, BUBBLE_TOP_GAP)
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


def draw_bubble(
    p: QPainter,
    text: str,
    anchor_x: int,
    window_width: int,
    font: QFont,
    *,
    full: str = "",
    style: BubbleStyle = BUBBLE_STYLE,
    extra: int = 0,
) -> None:
    """在头顶画一个带小尾巴的圆角气泡。anchor_x 是尾巴指向的位置（宠物头顶）。

    ``full`` 是这句话的全文：给了它，说明 ``text`` 只是开头的一段（打字机一个字一个字
    往外冒）。气泡按全文的大小一次画好，字往里填——不然气泡会跟着每个字抖。
    填到最后一个字时，画出来的和平时一模一样。"""
    p.setFont(font)
    fm = p.fontMetrics()
    max_w = text_max_width(window_width)
    whole = fit_bubble_text(fm, str(full or text), max_w)
    typing = bool(full) and len(str(text)) < len(whole)
    shown = whole[: len(str(text))] if typing else whole
    bx, by, bw, bh = measure_bubble(fm, whole, anchor_x, window_width, extra)
    _rect, flags = wrap_text(fm, whole, max_w)
    p.setPen(QPen(QColor(*style.border), style.border_width))
    p.setBrush(QColor(*style.bg))
    p.drawPath(bubble_path(bx, by, bw, bh, anchor_x))
    p.setPen(QColor(*style.text))
    if not typing:
        p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter | flags, whole)
        return
    # 只写了开头：整句话照最后的样子画一遍，再把还没写到的部分裁掉（见 reveal_region）。
    # 画法和平时是同一句，所以最后一个字露出来那一帧不会跳。
    # 代价是打字的时候每帧多排一次版：在这台开发机上量下来一帧多花 0.02～0.03 毫秒（一拍 70 毫秒）。
    units = len(shown.encode("utf-16-le")) // 2  # 排版按 UTF-16 数字数（一个表情算两个）
    region = reveal_region(
        p.font(),
        p.device(),
        whole,
        units,
        QTextOption.WrapMode.WrapAnywhere
        if flags & Qt.TextWrapAnywhere
        else QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere,
        QRectF(bx, by, bw, bh),
    )
    if region.isEmpty():
        return
    p.save()
    p.setClipRegion(region, Qt.ClipOperation.IntersectClip)
    p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter | flags, whole)
    p.restore()


def reveal_region(
    font: QFont,
    device,
    whole: str,
    units: int,
    wrap: QTextOption.WrapMode,
    box: QRectF,
) -> QRegion:
    """一句话正在一个字一个字往外冒：前 ``units`` 个字（按 UTF-16 数）写在气泡的哪些地方。

    写完的行是整条，正在写的那一行只到当前这个字的左边，后面的行还没有。
    行的分法和 ``QPainter.drawText`` 一样（同一个排版引擎、同一种换行），所以裁出来的
    正好是已经写出来的那几个字。"""
    layout = QTextLayout(whole, font, device)
    option = QTextOption()
    option.setWrapMode(wrap)
    option.setAlignment(Qt.AlignHCenter)  # 和 drawText 对齐方式的设置保持一致
    layout.setTextOption(option)
    layout.beginLayout()
    lines: List[QTextLine] = []
    block = 0.0
    while True:
        line = layout.createLine()
        if not line.isValid():
            break
        line.setLineWidth(box.width())
        lines.append(line)
        block += line.height()
    layout.endLayout()
    if not lines:
        return QRegion()
    if len(lines) == 1:
        block = QFontMetrics(font).height()  # 只有一行时 drawText 按字体行高居中
    y = box.top() + (box.height() - block) / 2  # 和平时一样竖直居中
    left = math.floor(box.left()) - 2
    right = math.ceil(box.right()) + 2
    region = QRegion()
    for line in lines:
        start = line.textStart()
        if units <= start:
            break  # 这一行一个字都还没写出来
        top, bottom = round(y), round(y + line.height())
        if units < start + line.textLength():
            # 正在写的这一行：裁到下一个字的开头。排版设了居中，cursorToX 给的就是这个字
            # 在气泡里的横向位置（从整句话开头数起）
            x = box.left() + line.cursorToX(units)[0]
            region += QRect(left, top, max(0, math.floor(x) - left), bottom - top)
            break
        region += QRect(left, top, right - left, bottom - top)
        y += line.height()
    return region


def draw_floats(p: QPainter, glyph: str, color, now: float, font: QFont, *, extra: int = 0) -> None:
    """Zzz / 音符等漂浮小装饰：三个错相位向上飘、渐隐。
    ``extra`` 是气泡区比默认高出来多少（和 draw_bubble 的同一个数）。"""
    p.setFont(font)
    for k in range(3):
        phase = (now * 0.7 + k / 3) % 1.0
        x = PAD + SW // 2 + (18 if k % 2 else -24) + k * 6
        y = BUBBLE_AREA + extra + 8 - phase * 46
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
