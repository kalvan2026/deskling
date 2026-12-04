"""界面字体与配色。气泡、输入框的观感都在这里定，数值与 DESIGN.md 对应。"""

from PySide6.QtGui import QFont

from deskling import platform
from deskling.core import i18n


def ui_family() -> str:
    """界面用的中文字体名，由平台层决定。系统没有这个字体时 Qt 会自动回退。"""
    return platform.ui_font_family()


def ui_font(size: int, bold: bool = False) -> QFont:
    font = QFont(ui_family(), size)
    font.setBold(bold)
    return font


# ---- 气泡 ----
BUBBLE_FONT_SIZE = 12
FLOAT_FONT_SIZE = 13  # Zzz / 音符

# ---- 聊天输入框 ----
CHAT_WIDTH, CHAT_HEIGHT = 300, 38


def chat_placeholder() -> str:
    return i18n.tr("chat_placeholder")


def chat_thinking_placeholder() -> str:
    return i18n.tr("chat_thinking")


CHAT_STYLE = f"""
QLineEdit {{
    background: rgba(255, 255, 255, 242);
    border: 2px solid #f5a35c;
    border-radius: 16px;
    padding: 8px 14px;
    font: 13px "{ui_family()}";
    color: #4a4038;
    selection-background-color: #ffd9b0;
}}
"""
