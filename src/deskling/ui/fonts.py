"""界面字体与配色。气泡、输入框的观感都在这里定，数值与 DESIGN.md 对应。

界面字号有三档（设置里的「界面 → 字号」）：所有从这里拿字体的地方一起放大或缩小，
样式表里写死的 ``font-size: Npx`` 走 ``scale_css`` / ``set_scaled_style``，也会跟着变。
默认是中档，放大系数正好是 1.0——和没有这个功能时画出来的一模一样。
"""

from __future__ import annotations

import re
from typing import Dict

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QWidget

from deskling import platform
from deskling.core import i18n

# 字号档位 -> 相对默认的倍数。「大」比默认大一成七：看得清小字的人不用调，再大桌面上的窗口就挤了。
TEXT_SCALES: Dict[str, float] = {"s": 0.9, "m": 1.0, "l": 1.17}
DEFAULT_TEXT_SIZE = "m"

_scale = [1.0]  # 现在的倍数（只有 set_text_size 改它）
_PX = re.compile(r"font-size:\s*(\d+)px")
_BASE_CSS = "_deskling_base_css"  # 样式表的原文挂在控件的这个属性上，换字号时按它重算


def ui_family() -> str:
    """界面用的中文字体名，由平台层决定。系统没有这个字体时 Qt 会自动回退。"""
    return platform.ui_font_family()


def text_factor() -> float:
    """现在的字号是默认的几倍。"""
    return _scale[0]


def scaled(size: int) -> int:
    """一个按默认字号写的点数，换成现在这一档下的点数（最小 8）。"""
    return max(8, int(round(size * _scale[0])))


def set_text_size(size: str) -> float:
    """换一档字号。返回换之前的倍数（和现在一样时返回现在的倍数，调用方据此判断有没有变）。"""
    before = _scale[0]
    _scale[0] = TEXT_SCALES.get(str(size or ""), TEXT_SCALES[DEFAULT_TEXT_SIZE])
    return before


def ui_font(size: int, bold: bool = False) -> QFont:
    font = QFont(ui_family(), scaled(size))
    font.setBold(bold)
    return font


def scale_css(css: str) -> str:
    """把样式表里写死的 ``font-size: 12px`` 换成现在这一档字号下的大小。别的字一个不动。"""
    if _scale[0] == 1.0:
        return css
    return _PX.sub(lambda m: f"font-size: {scaled(int(m.group(1)))}px", css)


def set_scaled_style(widget: QWidget, css: str) -> None:
    """给控件设样式表，里面的字号跟着界面字号走。之后用 ``refresh_text`` 还能再换一档。"""
    widget.setProperty(_BASE_CSS, css)
    widget.setStyleSheet(scale_css(css))


def refresh_text(root: QWidget, before: float) -> None:
    """界面字号刚从 ``before`` 倍换到另一档：把这个控件（和它下面的）已经设好的
    字体、样式表按新的一档重设一遍。只动明确设过字体或样式表的控件，
    其余的照旧跟着父控件走。"""
    if before == _scale[0]:
        return
    for widget in (root, *root.findChildren(QWidget)):
        base = widget.property(_BASE_CSS)
        if base:
            widget.setStyleSheet(scale_css(str(base)))
        if widget.testAttribute(Qt.WA_SetFont):
            font = widget.font()
            points = font.pointSizeF()
            if points > 0:
                widget.setFont(ui_font(int(round(points / before)), bold=font.bold()))


# ---- 气泡 ----
BUBBLE_FONT_SIZE = 12
FLOAT_FONT_SIZE = 13  # Zzz / 音符


def bubble_style(*, high_contrast: bool):
    """气泡的配色（``render.speech.BubbleStyle``）：平时是暖白略透，高对比是不透明、粗描边。"""
    from deskling.render.speech import BUBBLE_STYLE, HIGH_CONTRAST_STYLE

    return HIGH_CONTRAST_STYLE if high_contrast else BUBBLE_STYLE


def bubble_extra_px() -> int:
    """字号放大之后，头顶留给气泡的高度要多出来多少像素：三行字还是排在窗口里，
    不会压到耳朵上。默认字号下是 0（窗口大小一点不变）。"""
    return int(round(max(0.0, (_scale[0] - 1.0) * 100.0)))


# ---- 聊天输入框 ----
CHAT_WIDTH, CHAT_HEIGHT = 300, 38


def chat_placeholder() -> str:
    return i18n.tr("chat_placeholder")


def chat_thinking_placeholder() -> str:
    return i18n.tr("chat_thinking")


def chat_style() -> str:
    """聊天输入框（一个胶囊）的样式表。每次现算：字号跟着界面那一档走。"""
    pad = scaled(8)
    radius = scaled(16)
    return f"""
QLineEdit {{
    background: rgba(255, 255, 255, 242);
    border: 2px solid #f5a35c;
    border-radius: {radius}px;
    padding: {pad}px 14px;
    font: {scaled(13)}px "{ui_family()}";
    color: #4a4038;
    selection-background-color: #ffd9b0;
}}
"""


# 导入时按默认字号算好的那一份。界面字号换了之后要现算：用 chat_style()
CHAT_STYLE = chat_style()
