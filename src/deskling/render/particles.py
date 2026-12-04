"""粒子形状：爱心。粒子的运动在 behavior/particles.py（不依赖 Qt）。"""

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath


def heart_path(cx, cy, size):
    path = QPainterPath()
    r = size / 2
    path.addEllipse(QRectF(cx - r, cy - r, size, size))
    path.addEllipse(QRectF(cx, cy - r, size, size))
    path.moveTo(cx - r, cy)
    path.lineTo(cx, cy + size * 0.9)
    path.lineTo(cx + r, cy)
    path.closeSubpath()
    return path
