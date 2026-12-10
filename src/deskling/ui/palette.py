"""命令面板：一个极简的小框，打两个字、回车，就把一件事办了。

召唤、摸一下、聊天、说句话、睡觉、散步、跳舞、静音、藏起来、设置——都是
右键菜单里就有的那些事，这里是给用键盘的人留的一条近路（全局快捷键只能
各管一件事，面板能挑）。面板自己什么都不做：命令从外面递进来，标签是递
进来那一刻的说法（「静音」还是「取消静音」由此刻的状态定）。

样子跟聊天输入框一个来源（无边框、暖白、手画落影），出现在的屏幕跟鼠标走：
鼠标在哪块屏上，面板就出在哪块屏的下沿中间。Esc 关掉，什么都不留。
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter
from PySide6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QWidget

from deskling.ui.fonts import scaled

MARGIN = 8
PANEL_WIDTH = 240  # 逻辑像素，和聊天胶囊一个量级
ROW_HEIGHT = 30
VISIBLE_ROWS = 7  # 列表最多露这么多行，多的滚

Command = Tuple[str, str, Callable[[], None]]  # (动作 id, 一句名字, 怎么办)


def _panel_style() -> str:
    return f"""
    QWidget {{ background: transparent; }}
    QLineEdit {{
        background: rgba(255, 252, 246, 245);
        border: 2px solid #F5A66B;
        border-radius: {scaled(12)}px;
        padding: {scaled(6)}px {scaled(10)}px;
        color: #5A4636;
        selection-background-color: #FFD9B0;
    }}
    QListWidget {{
        background: rgba(255, 252, 246, 245);
        border: 2px solid #F5A66B;
        border-radius: {scaled(12)}px;
        color: #5A4636;
        outline: none;
    }}
    QListWidget::item {{ min-height: {scaled(ROW_HEIGHT - 8)}px; padding: 2px 8px; }}
    QListWidget::item:selected {{ background: #FFD9B0; color: #5A4636; }}
    """


class CommandPalette(QWidget):
    """命令面板的小窗。open_commands() 递进来的那一刻的命令清单和位置。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Tool  # 不进任务栏/程序坞
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._commands: List[Command] = []
        self.input = QLineEdit(self)
        self.input.setPlaceholderText("")
        self.input.textEdited.connect(lambda _t: self._refill())
        self.list = QListWidget(self)
        self.list.itemActivated.connect(lambda _item: self._run())
        self._restyle()

    # ------------------------------------------------------------ 画面
    def _restyle(self) -> None:
        """按现在这一档界面字号量一遍大小、换一遍样式表。构造时和换字号之后各做一次。"""
        self.setStyleSheet(_panel_style())
        w = scaled(PANEL_WIDTH)
        row = scaled(ROW_HEIGHT)
        input_h = scaled(34)
        list_h = row * VISIBLE_ROWS
        self.input.setGeometry(MARGIN, MARGIN, w - MARGIN * 2, input_h)
        self.list.setGeometry(MARGIN, MARGIN + input_h + 6, w - MARGIN * 2, list_h)
        self.setFixedSize(w, MARGIN * 2 + input_h + 6 + list_h)

    def refresh_text_size(self) -> None:
        self._restyle()
        self.update()

    def paintEvent(self, _event) -> None:
        """手画一层柔和的落影，把小卡托起来（和聊天胶囊同一个画法）。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(MARGIN, MARGIN, self.width() - MARGIN * 2, self.height() - MARGIN * 2)
        for i, alpha in enumerate((18, 12, 7)):
            spread = (len((18, 12, 7)) - i) * 2.5
            shadow = rect.adjusted(spread / 2, spread / 2 + 1.5, -spread / 2, spread / 2 + 1.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(shadow, scaled(14), scaled(14))
        p.end()

    # ------------------------------------------------------------ 开与关
    def open_commands(
        self,
        commands: Sequence[Command],
        placeholder: str,
        accessible_name: str,
        x: int,
        y: int,
    ) -> None:
        """摆好命令、挪到 (x, y)（窗口左上角）、亮出来。上一次的过滤和选择都清掉。"""
        self._commands = list(commands)
        self.input.setPlaceholderText(placeholder)
        self.input.setAccessibleName(accessible_name)
        self.list.setAccessibleName(accessible_name)
        self.input.clear()
        self._refill()
        self.move(x, y)
        self.show()
        self.raise_()
        self.input.setFocus()

    def _refill(self) -> None:
        """按输入框里的字把列表重新填一遍：名字里含着这几个字的才算数（空了就全列）。"""
        needle = self.input.text().strip().lower()
        self.list.clear()
        for action_id, label, _cb in self._commands:
            if needle and needle not in label.lower():
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, action_id)
            self.list.addItem(item)
        if self.list.count() > 0:
            self.list.setCurrentRow(0)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        key = e.key()
        if key == Qt.Key.Key_Escape:
            self.close()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._run()
            return
        if key == Qt.Key.Key_Down:
            self._step(1)
            return
        if key == Qt.Key.Key_Up:
            self._step(-1)
            return
        super().keyPressEvent(e)

    def _step(self, delta: int) -> None:
        """↑↓ 挑一条。列表有多行就滚着挑；只有一行或空着就原地不动。"""
        count = self.list.count()
        if count == 0:
            return
        row = (self.list.currentRow() + delta) % count
        self.list.setCurrentRow(row)

    def _run(self) -> None:
        """回车：把选中的那条办了，面板收起来。没有选中的（空列表）就只收面板。"""
        item = self.list.currentItem()
        action_id = str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else ""
        self.close()
        for known_id, _label, callback in self._commands:
            if known_id == action_id:
                callback()
                return


__all__ = ["Command", "CommandPalette"]
