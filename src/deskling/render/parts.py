"""表情部件与装饰：眼睛、腮红、四肢、蝴蝶结、项圈、睫毛。"""

import math

from PySide6.QtCore import QLineF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from deskling.render.primitives import ell, no_pen, pen

BOW_PINK = (255, 122, 156)  # 蝴蝶结粉
BOW_BLUE = (108, 146, 255)  # 领结 / 项圈蓝
BELL_GOLD = (255, 202, 88)  # 铃铛金

# 前爪握道具的落点（画面坐标）。角色的近侧前爪往前伸到这儿（姿态键 reach = 1），
# 手持道具也以它为握点跟着转，见 render/compose.py 的 draw_prop。
GRIP = (98.0, 80.0)


def eye(p, cx, cy, mode, pal, rx=5.4, ry=7.0, gaze=None):
    """mode: open / closed / happy / wide

    gaze 是 ``(dx, dy)``：整颗眼珠往这个方向偏几像素（发呆时眼睛跟着鼠标看）。
    不传就是 0，画出来的和从前一模一样。
    """
    if gaze:
        cx, cy = cx + gaze[0], cy + gaze[1]
    c = QColor(*pal["eye"])
    if mode == "closed":  # 闭眼: 下弯弧
        pen(p, pal["eye"], 2.4)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - rx, cy - ry * 0.5, rx * 2, ry), 20 * 16, 140 * 16)
    elif mode == "happy":  # 眯眼笑: 上弯弧
        pen(p, pal["eye"], 2.6)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - rx, cy - ry * 0.4, rx * 2, ry), 200 * 16, 140 * 16)
    else:
        w = QColor(255, 255, 255, 245)
        if mode == "wide":
            rx, ry = rx + 0.6, ry + 1.2
            no_pen(p)
            p.setBrush(w)
            ell(p, cx, cy, rx + 1.6, ry + 1.4)
        no_pen(p)
        p.setBrush(c)
        ell(p, cx, cy, rx, ry)  # 眼球
        g = QColor(255, 196, 178)  # 下缘淡暖反光(水灵感,不发红)
        g.setAlpha(72)
        p.setBrush(g)
        ell(p, cx, cy + ry * 0.44, rx * 0.66, ry * 0.26)
        p.setBrush(w)
        ell(p, cx - rx * 0.36, cy - ry * 0.42, rx * 0.50, ry * 0.42)  # 主高光
        ell(p, cx + rx * 0.32, cy + ry * 0.12, rx * 0.22, ry * 0.19)  # 次高光


def blush(p, cx, cy, pal, a=95):
    no_pen(p)
    c = QColor(*pal["blush"])
    c.setAlpha(a)
    p.setBrush(c)
    ell(p, cx, cy, 6.2, 3.5)


def turn(p, px, py, deg):
    """让接下来画的东西绕 (px, py) 转 deg 度。QPainter.rotate 绕的是原点，所以先挪到
    转轴上、转完再挪回来。正数和 rotate 一样是顺时针（屁股往下坐是负数）。"""
    p.translate(px, py)
    p.rotate(deg)
    p.translate(-px, -py)


def turned(x, y, px, py, deg):
    """点 (x, y) 绕 (px, py) 转 deg 度之后落在哪儿。给不跟着转、只要挪一下起点的东西用。"""
    rad = math.radians(deg)
    dx, dy = x - px, y - py
    return (
        px + dx * math.cos(rad) - dy * math.sin(rad),
        py + dx * math.sin(rad) + dy * math.cos(rad),
    )


def limb(p, hx, hy, fx, fy, w, color, outline, paw_rx=4.3, paw_ry=3.0):
    """髋(hx,hy)到脚掌(fx,fy)的一段圆头肢体 + 脚掌(朝前)"""
    pen(p, outline, w + 2.4)
    p.drawLine(QLineF(hx, hy, fx, fy))
    pen(p, color, w)
    p.drawLine(QLineF(hx, hy, fx, fy))
    p.setPen(QPen(QColor(*outline), 1.5))
    p.setBrush(QColor(*color))
    ell(p, fx + paw_rx * 0.35, fy, paw_rx, paw_ry)  # 脚掌(朝行进方向)


def bow(p, cx, cy, s, color, outline, ang=-16):
    """蝴蝶结: 两瓣 + 中心结"""
    p.save()
    p.translate(cx, cy)
    p.rotate(ang)
    pen(p, outline, 1.8)
    p.setBrush(QColor(*color))
    ell(p, -s * 0.66, 0, s * 0.72, s * 0.52)
    ell(p, s * 0.66, 0, s * 0.72, s * 0.52)
    ell(p, 0, 0, s * 0.34, s * 0.34)
    p.restore()


def collar(p, cx, cy, pal):
    """项圈 + 铃铛。画在头之前, 上半弧被头遮住, 只露下巴下一小段弧"""
    p.setBrush(Qt.NoBrush)
    pen(p, BOW_BLUE, 4.4)
    p.drawArc(QRectF(cx - 13, cy - 11.5, 26, 23), -175 * 16, 170 * 16)
    pen(p, pal["out"], 1.6)
    p.setBrush(QColor(*BELL_GOLD))
    ell(p, cx, cy + 13.2, 3.4, 3.4)
    pen(p, pal["out"], 1.0)
    p.drawLine(QLineF(cx - 2.6, cy + 14.0, cx + 2.6, cy + 14.0))  # 铃口
    no_pen(p)
    p.setBrush(QColor(255, 255, 255, 180))
    ell(p, cx - 1.1, cy + 11.9, 1.0, 0.9)  # 铃铛高光


def lashes(p, cx, cy, pal, side):
    """眼角小睫毛, side=-1 左眼 / +1 右眼"""
    pen(p, pal["eye"], 1.3)
    p.drawLine(QLineF(cx + side * 3.4, cy - 4.8, cx + side * 5.8, cy - 7.0))
    p.drawLine(QLineF(cx + side * 1.8, cy - 6.2, cx + side * 3.2, cy - 8.8))
