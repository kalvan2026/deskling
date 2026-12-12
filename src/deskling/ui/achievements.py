"""成就页：到了手的小徽章摆一摆。没到手的不出现——不提示进度，得了才知道。

只负责摆：徽章是哪些、什么时候到的手，都从存档的 achievements 段来（behavior/
achievements.py）。页面不说一共有多少个，只说到了手几个；空的页面平静地说一句。
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

from PySide6.QtCore import QMargins, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskling.behavior.achievements import BY_ID, Achievement
from deskling.core import i18n
from deskling.ui.album import format_day
from deskling.ui.fonts import ui_font
from deskling.ui.screens import screen_of

PAGE_W, PAGE_H = 420, 380  # 默认大小。徽章多了在里头滚动
MIN_W, MIN_H = 300, 220
MARGIN = 20

SURFACE_CSS = "QDialog { background-color: #fbf6f0; }"
INTRO_CSS = "color: #9a9188;"
DAY_CSS = "color: #9a9188;"
ROW_CSS = (
    "QWidget#row { background-color: #fffdf8; border: 1px solid #e9d8c3; border-radius: 12px; }"
    "QWidget#row QLabel { background: transparent; border: none; }"
)
SCROLL_CSS = (
    "QScrollArea { background: transparent; border: none; }"
    "QScrollArea > QWidget > QWidget { background: transparent; }"
)


def _frame(widget: QWidget) -> QMargins:
    """窗口边框占了多少（标题栏也算）。窗口还没建出来（没 show 过）就是 0。"""
    frame, client = widget.frameGeometry(), widget.geometry()
    return QMargins(
        client.left() - frame.left(),
        client.top() - frame.top(),
        frame.right() - client.right(),
        frame.bottom() - client.bottom(),
    )


def _styled(widget: QWidget, css: str, name: str) -> QWidget:
    widget.setObjectName(name)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    widget.setStyleSheet(css)
    return widget


class _Badge(QWidget):
    """一枚到了手的徽章：图标、名字、到手那天。"""

    def __init__(self, badge: Achievement, day: str, parent=None) -> None:
        super().__init__(parent)
        _styled(self, ROW_CSS, "row")

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(10)

        icon = QLabel(badge.icon or "🏅")
        icon.setFont(ui_font(18))
        row.addWidget(icon)

        name = QLabel(badge.name(i18n.language()))
        name.setFont(ui_font(13, bold=True))
        name.setWordWrap(True)
        row.addWidget(name, 1)

        self._day = QLabel("")
        self._day.setFont(ui_font(11))
        self._day.setStyleSheet(DAY_CSS)
        self._day.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        row.addWidget(self._day)
        self._day_text = day
        self.retranslate()

    def retranslate(self) -> None:
        self._day.setText(format_day(self._day_text))

    def text(self) -> str:
        """这一枚上的全部字（测试里看）。"""
        return "\n".join(w.text() for w in self.findChildren(QLabel))


class _Shelf(QScrollArea):
    """摆徽章的那一面墙：内容多了出滚动条，窗口不变大。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setStyleSheet(SCROLL_CSS)
        self._holder = QWidget()
        self._box = QVBoxLayout(self._holder)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(8)
        self._box.addStretch(1)
        self.setWidget(self._holder)
        self._badges: List[_Badge] = []

    def set_items(self, earned: Sequence[Tuple[str, str]]) -> None:
        for old in self._badges:
            old.hide()
            old.setParent(None)
            old.deleteLater()
        self._badges = []
        # 挨个插到 stretch 前面：到手先后就是摆的顺序
        for badge_id, day in earned:
            badge = BY_ID.get(str(badge_id))
            if badge is None:  # 名单里已经没有的（比如以后删了某个）：不摆一个空壳
                continue
            item = _Badge(badge, str(day))
            self._box.insertWidget(self._box.count() - 1, item)
            self._badges.append(item)

    def badges(self) -> tuple:
        return tuple(self._badges)

    def retranslate(self) -> None:
        for item in self._badges:
            item.retranslate()


class AchievementsDialog(QDialog):
    """成就的小窗（非模态）。已经开着时可以重复用（``set_items`` 换一批）。"""

    def __init__(self, pet_name: str = "", *, parent=None) -> None:
        super().__init__(parent)
        self._pet_name = str(pet_name or "").strip()
        self._shown = False
        self.setFont(ui_font(13))
        self.setStyleSheet(SURFACE_CSS)

        self._title = QLabel("")
        self._title.setFont(ui_font(18, bold=True))
        self._close = QPushButton()
        self._close.clicked.connect(self.close)
        self._intro = QLabel("")
        self._intro.setStyleSheet(INTRO_CSS)
        self._intro.setWordWrap(True)
        self._shelf = _Shelf()

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN - 2, MARGIN, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._title, 1)
        head.addWidget(self._close)
        root.addLayout(head)
        root.addWidget(self._intro)
        root.addWidget(self._shelf, 1)

        self.resize(PAGE_W, PAGE_H)
        self.retranslate()

    # ------------------------------------------------------------ 内容
    def set_items(self, earned: Sequence[Tuple[str, str]]) -> None:
        """换一批已得的徽章（窗口可以重复用）。``earned`` 是 (成就 id, 到手那天)。"""
        self._shelf.set_items(earned)
        self.retranslate()

    def badges(self) -> tuple:
        return self._shelf.badges()

    # ------------------------------------------------------------ 文案
    def retranslate(self) -> None:
        if self._pet_name:
            self._title.setText(i18n.tr("ach_title_named", name=self._pet_name))
        else:
            self._title.setText(i18n.tr("ach_title"))
        self.setWindowTitle(self._title.text())
        self._close.setText(i18n.tr("companion_card_close"))
        count = len(self._shelf.badges())
        self._intro.setText(
            i18n.tr("ach_empty") if not count else i18n.tr("ach_intro", count=count)
        )
        self._shelf.retranslate()

    # ------------------------------------------------------------ 屏幕
    def fit_screen(self, rect) -> None:  # noqa: ANN001
        """屏幕比窗口小就缩小（徽章在里头滚动），并把窗口挪回 ``rect`` 里面。"""
        frame = _frame(self)
        self.resize(
            max(MIN_W, min(PAGE_W, rect.width() - frame.left() - frame.right())),
            max(MIN_H, min(PAGE_H, rect.height() - frame.top() - frame.bottom())),
        )
        if self.isVisible() or self.testAttribute(Qt.WidgetAttribute.WA_Moved):
            box = self.frameGeometry()
            self.move(
                rect.left() + max(0, min(box.x() - rect.left(), rect.width() - box.width())),
                rect.top() + max(0, min(box.y() - rect.top(), rect.height() - box.height())),
            )

    def showEvent(self, event) -> None:  # noqa: ANN001
        if not self._shown:  # 第一次出来：屏幕比窗口小就先收进去
            self._shown = True
            screen = screen_of(self)
            if screen is not None:
                self.fit_screen(screen.availableGeometry())
        super().showEvent(event)


__all__ = ["AchievementsDialog"]
