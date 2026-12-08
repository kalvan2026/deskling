"""悬浮在宠物头顶的聊天输入框（按回车发送，Esc 关闭）。

外壳是一个无边框的透明窗口，我们自己画胶囊：96% 的暖白、两像素橘描边、
一圈手画的落影——桌面上只有胶囊本体，不套系统的窗口壳（以前用 Qt.Tool
当窗口，macOS 会给它套上一层白壳，见设计提案里的问题 1）。
窗口标志跟桌宠本体走同一个来源（platform.pet_window_flags），那个在本机验证过。
"""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QLineEdit, QWidget

from deskling import platform
from deskling.ui.fonts import (
    CHAT_HEIGHT,
    CHAT_WIDTH,
    chat_placeholder,
    chat_style,
    chat_thinking_placeholder,
    scaled,
)

# 胶囊外留白：给落影和描边的呼吸空间（逻辑像素）
MARGIN = 8


class ChatPanel(QWidget):
    def __init__(self, send_cb) -> None:
        super().__init__(
            None,
            platform.pet_window_flags()
            | Qt.WindowType.Tool  # 不进任务栏/程序坞
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self.input = QLineEdit(self)
        self._restyle()
        self.input.returnPressed.connect(lambda: send_cb(self.input.text()))
        self.send_cb = send_cb
        self.setPlaceholder(chat_placeholder())

    # ------------------------------------------------------------ 画面
    def _restyle(self) -> None:
        """按现在这一档界面字号量一遍大小、换一遍样式表。构造时和换字号之后各做一次。"""
        self.input.setStyleSheet(chat_style())
        w, h = scaled(CHAT_WIDTH), scaled(CHAT_HEIGHT)
        self.input.setGeometry(MARGIN, MARGIN, w, h)
        self.setFixedSize(w + MARGIN * 2, h + MARGIN * 2)

    def refresh_text_size(self) -> None:
        """界面字号换了：胶囊和里面的字跟着变。"""
        self._restyle()
        self.update()

    def paintEvent(self, _event) -> None:
        """手画一层柔和的落影：无边框窗口没有系统投影，深色壁纸上全靠它把胶囊托起来。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(MARGIN, MARGIN, self.input.width(), self.input.height())
        for i, alpha in enumerate((18, 12, 7)):  # 由大到小的三圈，比一层硬影柔和
            spread = (len((18, 12, 7)) - i) * 2.5
            shadow = rect.adjusted(spread / 2, spread / 2 + 1.5, -spread / 2, spread / 2 + 1.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(shadow, scaled(16), scaled(16))
        p.end()

    # ------------------------------------------------------------ 输入
    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)

    def focus(self) -> None:
        self.input.setFocus()

    def setFocus(self) -> None:  # noqa: A003 - 与 QWidget 同名，转发给里面的输入框
        self.input.setFocus()

    def text(self) -> str:
        return self.input.text()

    def clear(self) -> None:
        self.input.clear()

    # ------------------------------------------------------------ 提示语
    def refresh_language(self) -> None:
        """界面语言变了就换提示语。思考中的提示也跟着换。"""
        self.setPlaceholder(
            chat_thinking_placeholder() if self.input.isReadOnly() else chat_placeholder()
        )

    def setPlaceholder(self, text: str) -> None:  # noqa: N802 - 跟 QLineEdit 的方法对齐
        self.input.setPlaceholderText(text)

    def begin_send(self) -> None:
        self.input.setReadOnly(True)
        self.setPlaceholder(chat_thinking_placeholder())

    def end_send(self) -> None:
        self.input.setReadOnly(False)
        self.setPlaceholder(chat_placeholder())
        self.input.setFocus()

    # ------------------------------------------------------------ 位置
    def place_above(self, x: int, y: int) -> None:
        """把自己的胶囊对到桌宠头顶（x, y 是胶囊左上角该在的位置）。"""
        self.move(x - MARGIN, y - MARGIN)
