"""回忆相册：你们一起经过的事，摆成一条从相识到今天的线。

只负责摆：条目从存档里聚合（behavior/album.py），这里不做任何记录。
每一条右侧有一个小小的「删掉」，删的是这一条在相册里的位置，不是那段经历本身
（数据还在它原来的地方）。空的相册只平静地说一句，不显得凄凉。
"""

from __future__ import annotations

from datetime import date
from typing import Callable, List, Optional, Sequence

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

from deskling.behavior.album import AlbumEntry
from deskling.behavior.cards import MONTHS_EN
from deskling.core import i18n
from deskling.ui.fonts import ui_font
from deskling.ui.screens import screen_of

BOOK_W, BOOK_H = 520, 460  # 默认大小。条目多了在里头滚动
MIN_W, MIN_H = 320, 240
MARGIN = 20

SURFACE_CSS = "QDialog { background-color: #fbf6f0; }"
INTRO_CSS = "color: #9a9188;"
HEAD_CSS = "color: #7a6e66;"
ROW_CSS = (
    "QWidget#row { background-color: #fffdf8; border: 1px solid #e9d8c3; border-radius: 12px; }"
    "QWidget#row QLabel { background: transparent; border: none; }"
    "QPushButton#remove { background: transparent; border: none; color: #b3a795; }"
    "QPushButton#remove:hover { color: #c0483c; }"
)
SCROLL_CSS = (
    "QScrollArea { background: transparent; border: none; }"
    "QScrollArea > QWidget > QWidget { background: transparent; }"
)


def _today() -> date:
    """今天是哪天（本地时间）。单独成一个函数，测试里好换成固定的日子。"""
    lt = date.today()
    return lt


def _frame(widget: QWidget) -> QMargins:
    """窗口边框占了多少（标题栏也算）。窗口还没建出来（没 show 过）就是 0。"""
    frame, client = widget.frameGeometry(), widget.geometry()
    return QMargins(
        client.left() - frame.left(),
        client.top() - frame.top(),
        frame.right() - client.right(),
        frame.bottom() - client.bottom(),
    )


def format_day(day: str, *, today: Optional[date] = None) -> str:
    """「3月5日」「Mar 5」；不是今年的带上年份。认不出来返回空串。"""
    text = str(day or "").strip()
    if len(text) != 10:
        return ""
    try:
        d = date.fromisoformat(text)
    except ValueError:
        return ""
    today = today or _today()
    words = {"m": d.month, "mon": MONTHS_EN[d.month - 1], "d": d.day, "y": d.year}
    if d.year != today.year:
        return i18n.tr("album_day_year", **words)
    return i18n.tr("album_day", **words)


def _styled(widget: QWidget, css: str, name: str) -> QWidget:
    widget.setObjectName(name)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    widget.setStyleSheet(css)
    return widget


class _Row(QWidget):
    """时间线上的一行：日期、图标、标题和说明，右侧一个「删掉」。"""

    def __init__(self, entry: AlbumEntry, on_remove: Callable[[str], None], parent=None) -> None:
        super().__init__(parent)
        _styled(self, ROW_CSS, "row")
        self._entry = entry

        box = QHBoxLayout(self)
        box.setContentsMargins(12, 8, 8, 8)
        box.setSpacing(10)

        self._day = QLabel("")
        self._day.setFont(ui_font(11))
        self._day.setStyleSheet(INTRO_CSS)
        self._day.setMinimumWidth(64)
        self._day.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        box.addWidget(self._day)

        icon = QLabel(entry.icon or "📄")
        icon.setFont(ui_font(18))
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        box.addWidget(icon)

        text = QVBoxLayout()
        text.setSpacing(2)
        self._title = QLabel(entry.title)
        self._title.setFont(ui_font(13, bold=True))
        self._title.setWordWrap(True)
        text.addWidget(self._title)
        self._detail = QLabel(entry.detail)
        self._detail.setFont(ui_font(12))
        self._detail.setStyleSheet(INTRO_CSS)
        self._detail.setWordWrap(True)
        self._detail.setVisible(bool(entry.detail))
        text.addWidget(self._detail)
        box.addLayout(text, 1)

        self._remove = QPushButton()
        self._remove.setObjectName("remove")
        self._remove.setFont(ui_font(11))
        self._remove.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove.setFlat(True)
        self._remove.clicked.connect(lambda: on_remove(self._entry.id))
        box.addWidget(self._remove, 0, Qt.AlignmentFlag.AlignTop)
        self.retranslate()

    def entry_id(self) -> str:
        return self._entry.id

    def text(self) -> str:
        """这一行上全部的字（测试里看）。"""
        return "\n".join(
            w.text()
            for w in (self._day, self._title, self._detail, self._remove)
            if w.isVisible() or isinstance(w, QLabel)
        )

    def retranslate(self) -> None:
        self._day.setText(format_day(self._entry.day))
        self._remove.setText(i18n.tr("album_remove"))


class _Timeline(QScrollArea):
    """一条竖线串起全部条目：内容多了出滚动条，窗口不变大。"""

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
        self._rows: List[_Row] = []

    def set_entries(self, entries: Sequence[AlbumEntry], on_remove: Callable[[str], None]) -> None:
        for old in self._rows:
            old.hide()
            old.setParent(None)
            old.deleteLater()
        self._rows = []
        # 挨个插到 stretch 前面：行序和传入的（升序）一致，rows() 也是这个顺序
        for entry in list(entries):
            row = _Row(entry, on_remove)
            self._box.insertWidget(self._box.count() - 1, row)
            self._rows.append(row)

    def rows(self) -> tuple:
        return tuple(self._rows)

    def retranslate(self) -> None:
        for row in self._rows:
            row.retranslate()


class AlbumDialog(QDialog):
    """回忆相册的小窗（非模态）。已经开着时可以重复用（``set_entries`` 换一批）。"""

    def __init__(
        self,
        pet_name: str = "",
        *,
        on_remove: Optional[Callable[[str], None]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._pet_name = str(pet_name or "").strip()
        self._on_remove = on_remove or (lambda _entry_id: None)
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
        self._timeline = _Timeline()

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN - 2, MARGIN, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._title, 1)
        head.addWidget(self._close)
        root.addLayout(head)
        root.addWidget(self._intro)
        root.addWidget(self._timeline, 1)

        self.resize(BOOK_W, BOOK_H)
        self.retranslate()

    # ------------------------------------------------------------ 内容
    def set_entries(self, entries: Sequence[AlbumEntry]) -> None:
        """换成另一批条目（窗口可以重复用）。"""
        self._timeline.set_entries(entries, self._on_remove)
        self.retranslate()

    def rows(self) -> tuple:
        return self._timeline.rows()

    # ------------------------------------------------------------ 文案
    def retranslate(self) -> None:
        title = (
            i18n.tr("album_title_named", name=self._pet_name)
            if self._pet_name
            else i18n.tr("album_title")
        )
        self._title.setText(title)
        self.setWindowTitle(title)
        self._close.setText(i18n.tr("companion_card_close"))
        self._intro.setText(
            i18n.tr("album_empty") if not self._timeline.rows() else i18n.tr("album_intro")
        )
        self._timeline.retranslate()

    # ------------------------------------------------------------ 屏幕
    def fit_screen(self, rect) -> None:  # noqa: ANN001
        """屏幕比窗口小就缩小（条目在里头滚动），并把窗口挪回 ``rect`` 里面。

        量和挪的都是连窗口边框一起的尺寸（标题栏也占地方）。窗口还没摆过位置
        （没 show 过也没 move 过）就只管大小，位置照旧交给系统。
        """
        frame = _frame(self)
        self.resize(
            max(MIN_W, min(BOOK_W, rect.width() - frame.left() - frame.right())),
            max(MIN_H, min(BOOK_H, rect.height() - frame.top() - frame.bottom())),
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
