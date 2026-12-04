"""绘制小工具：所有角色共用的画笔、渐变、椭圆、贴纸块。"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPen


def pen(p, color, width):
    p.setPen(QPen(QColor(*color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))


def no_pen(p):
    p.setPen(Qt.NoPen)


def vgrad(p, y0, y1, top, bot):
    """竖直线性渐变画刷"""
    g = QLinearGradient(0, y0, 0, y1)
    g.setColorAt(0, QColor(*top))
    g.setColorAt(1, QColor(*bot))
    p.setBrush(g)


def ell(p, cx, cy, rx, ry):
    p.drawEllipse(QRectF(cx - rx, cy - ry, rx * 2, ry * 2))


def rrect(p, x0, y0, x1, y1, r):
    p.drawRoundedRect(QRectF(x0, y0, x1 - x0, y1 - y0), r, r)


def outline_ell(p, cx, cy, rx, ry, top, bot, outline, ow=2.1):
    """带描边的渐变椭圆（身体、脑袋都是它）"""
    vgrad(p, cy - ry, cy + ry, top, bot)
    pen(p, outline, ow)
    ell(p, cx, cy, rx, ry)


def blob(p, pts, fill, outline=None, ow=2.1):
    """多边形贴纸块"""
    path = QPainterPath()
    path.moveTo(*pts[0])
    for pt in pts[1:]:
        path.lineTo(*pt)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(*fill))
    p.drawPath(path)
    if outline:
        pen(p, outline, ow)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
