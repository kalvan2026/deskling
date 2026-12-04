#!/usr/bin/env python3
"""生成 README 用的图，输出到 docs/assets/：

    spritesheet.png   所有角色、形态、状态的动画帧对照图
    hero.png          首页主图：两只桌宠、两个气泡、几颗爱心

都是用桌宠自己的绘制代码渲染的，没有外部素材。改了造型之后跑一遍
（``make assets``），README 里的图就跟着变。

主图是示意，代替不了一段真实的桌面录屏。有的话录一段放到 docs/assets/demo.gif。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskling.layout import GROUND, PIVOT_X, PIVOT_Y  # noqa: E402
from deskling.render.sheet import render_sheet  # noqa: E402
from deskling.render.speech import bubble_path, wrap_text  # noqa: E402
from deskling.ui.fonts import ui_font  # noqa: E402

ASSETS = ROOT / "docs" / "assets"

WIDTH, HEIGHT = 1200, 630
BACKGROUND_TOP = (255, 244, 230)
BACKGROUND_BOTTOM = (250, 214, 182)
BUBBLE_BG = (255, 253, 248, 250)
BUBBLE_EDGE = (90, 70, 58)
BUBBLE_TEXT = (70, 58, 52)
HEART = (255, 100, 130)
HEART_EDGE = (210, 60, 90)

GROUND_Y = 555  # 两只桌宠的脚底落在这条线上
SCALE = 1.6  # 帧的放大倍数（每设备像素；帧是 2 倍分辨率渲染的 324 × 244）
UPSCALE = SCALE * 2  # 每逻辑像素在成图里占多少
FEET_LINE = GROUND_Y - 3  # 脚底画在线上方 3px，影子压在线上
BUBBLE_FONT = 26

# (角色, 形态, 用哪一帧, 脚底枢轴的屏幕 x, 头顶中心的画面 x, 说一句什么)
CAST = [
    ("cat", "f", "idle", 3, 398, 90, "键盘好暖和"),
    ("duck", "m", "dance", 2, 838, 92, "今天也要加油鸭"),
]
HEARTS = [(632, 300, 52), (712, 250, 40), (668, 190, 30)]  # (中心 x, 中心 y, 宽度)


def heart(cx, cy, width):
    """一条闭合曲线画出的爱心，可以带描边。高度约为宽度的 0.9 倍。"""
    h = width * 0.9
    x, y = cx - width / 2, cy - h / 2
    path = QPainterPath()
    path.moveTo(x + width * 0.5, y + h * 0.33)
    path.cubicTo(x + width * 0.5, y + h * 0.17, x + width * 0.36, y, x + width * 0.23, y)
    path.cubicTo(x + width * 0.06, y, x, y + h * 0.17, x, y + h * 0.33)
    path.cubicTo(x, y + h * 0.6, x + width * 0.25, y + h * 0.78, x + width * 0.5, y + h)
    path.cubicTo(x + width * 0.75, y + h * 0.78, x + width, y + h * 0.6, x + width, y + h * 0.33)
    path.cubicTo(x + width, y + h * 0.17, x + width * 0.94, y, x + width * 0.77, y)
    path.cubicTo(
        x + width * 0.64,
        y,
        x + width * 0.5,
        y + h * 0.17,
        x + width * 0.5,
        y + h * 0.33,
    )
    path.closeSubpath()
    return path


def draw_background(p, width, height):
    gradient = QLinearGradient(0, 0, 0, height)
    gradient.setColorAt(0, QColor(*BACKGROUND_TOP))
    gradient.setColorAt(1, QColor(*BACKGROUND_BOTTOM))
    p.setPen(Qt.NoPen)
    p.setBrush(gradient)
    p.drawRect(QRectF(0, 0, width, height))
    # 几个很淡的大圆，让背景不至于是一片纯色
    for cx, cy, radius, alpha in (
        (980, 90, 210, 22),
        (120, 560, 260, 16),
        (620, 640, 330, 12),
    ):
        color = QColor(255, 255, 255, alpha)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, cy), radius, radius)


def draw_bubble(p, text, anchor_x, tail_y, font):
    """在 tail_y 上方画一个气泡，尾巴指向 (anchor_x, tail_y)。"""
    p.setFont(font)
    rect, flags = wrap_text(p.fontMetrics(), text, 300)
    bw, bh = rect.width() + 44, rect.height() + 30
    bx, by = anchor_x - bw // 2, tail_y - 26 - bh
    p.setPen(QPen(QColor(*BUBBLE_EDGE), 2.4))
    p.setBrush(QColor(*BUBBLE_BG))
    p.drawPath(bubble_path(bx, by, bw, bh, anchor_x))
    p.setPen(QColor(*BUBBLE_TEXT))
    p.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter | flags, text)


def render_hero():
    """两只桌宠站在一条线上，各自头顶一个气泡，中间飘着三颗爱心。"""
    from deskling.characters import get
    from deskling.render.poses import POSES
    from deskling.render.sprites import render_frame

    canvas = QImage(WIDTH, HEIGHT, QImage.Format_ARGB32)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    draw_background(p, WIDTH, HEIGHT)

    font = ui_font(BUBBLE_FONT)
    for character, variant, state, index, px, head_cx, text in CAST:
        frame = render_frame(get(character), variant, POSES[state][index])
        image = frame.toImage()  # 324 × 244 的设备像素
        w, h = image.width() * SCALE, image.height() * SCALE
        # 帧按脚底枢轴定位：枢轴落在 (px, FEET_LINE)，画作在画布里的位置不用关心
        left = px - PIVOT_X * UPSCALE
        top = FEET_LINE - PIVOT_Y * UPSCALE
        p.drawImage(QRectF(left, top, w, h), image, QRectF(0, 0, image.width(), image.height()))
        # 气泡的尾巴指向头顶正上方。画面坐标里猫头的中心在 x = 90，鸭头在 x = 92
        head_x = px + (head_cx - 62) * UPSCALE
        head_top = FEET_LINE - (GROUND - 1) * UPSCALE  # 耳朵尖差不多贴着画面顶边
        draw_bubble(p, text, int(head_x), int(head_top + 6), font)

    p.setPen(QPen(QColor(*HEART_EDGE), 2.4))
    p.setBrush(QColor(*HEART))
    for cx, cy, width in HEARTS:
        p.drawPath(heart(cx, cy, width))
    p.end()
    return canvas


def main():
    QApplication.instance() or QApplication([])
    ASSETS.mkdir(parents=True, exist_ok=True)
    render_sheet().save(str(ASSETS / "spritesheet.png"))
    render_hero().save(str(ASSETS / "hero.png"))
    print(f"已生成 {ASSETS / 'spritesheet.png'} 和 {ASSETS / 'hero.png'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
