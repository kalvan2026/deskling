"""菜单的小图标：把 emoji 画成 QIcon，交给 Qt 菜单的图标列。

直接把 emoji 塞进菜单文案会让文字参差不齐——各 emoji 的字形宽度不一样
（⚙ 是单色窄符号，❌ 是彩色宽符号），文字的起点就歪了。画成图标放进
菜单统一的图标列之后，文字永远从同一条线开始，emoji 的大小也统一了。
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon, QPainter, QPixmap

SIZE = 16  # 菜单图标的边长（逻辑像素），macOS 菜单的图标列就是这个尺寸
SCALE = 2  # 位图按 2 倍画，高分屏上才清楚


def emoji_icon(emoji: str) -> QIcon:
    """把一个 emoji 渲染成菜单图标。

    系统没有彩色 emoji 字体时画出来就是单色字形，不影响使用。
    """
    pixmap = QPixmap(SIZE * SCALE, SIZE * SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    font = QFont()
    font.setPixelSize(SIZE - 3)  # 留一点边，别顶满
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, emoji)
    painter.end()
    pixmap.setDevicePixelRatio(SCALE)
    return QIcon(pixmap)
