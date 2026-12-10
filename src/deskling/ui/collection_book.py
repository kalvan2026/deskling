"""收藏册：它叼回来的东西、它送你的纪念物，摆在一扇小窗里。

没有进度：不写「几件了」「还差几件」，也没有进度条。没叼回来的东西只留一块灰底的
「?」，不写名字、不写说明——它想给你的时候自然会给。没有兑换，没有奖励，也不催谁。
空的时候只平静地说一句「它还没叼回来过东西」。

这里只负责摆：东西的名单、说明都在 behavior/collection.py、剧情数据和节日表里
（「它送你的」那一组：剧情纪念物，加上元宵的小灯笼、劳动节的奖章这些节日里到手的）。
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Iterable, List, Optional, Sequence, Tuple

from PySide6.QtCore import QMargins, QRect, Qt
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

from deskling.behavior.cards import MONTHS_EN
from deskling.behavior.collection import describe
from deskling.core import i18n
from deskling.ui.fonts import ui_font
from deskling.ui.screens import screen_of

BOOK_W, BOOK_H = 560, 460  # 默认大小。东西多了在里头滚动，窗口不长个
MIN_W, MIN_H = 320, 240  # 屏幕再小也不比这更小，不然一格都摆不下
MARGIN = 20  # 窗口四边的留白
TILE_MIN_W = 150  # 一格至少这么宽：放得下 emoji、名字和两三行说明
TILE_GAP = 12
UNKNOWN_H = 110  # 「?」格的高度（和摆了东西的格同行时跟着变高）

SURFACE_CSS = "QDialog { background-color: #fbf6f0; }"  # 窗口的底（colors.surface）
INTRO_CSS = "color: #9a9188;"  # 说明的小字（设置窗口的说明灰）
HEAD_CSS = "color: #7a6e66;"  # 分组的小标题，比说明深一点
TILE_CSS = (
    "QWidget#tile { background-color: #fffdf8; border: 1px solid #e9d8c3; border-radius: 12px; }"
    "QWidget#tile QLabel { background: transparent; border: none; }"
)
UNKNOWN_CSS = "QWidget#unknown { background-color: #f1eae2; border: 1px dashed #d9cbb8; border-radius: 12px; }"
SCROLL_CSS = (
    "QScrollArea { background: transparent; border: none; }"
    "QScrollArea > QWidget > QWidget { background: transparent; }"
)


def _today() -> date:
    """今天是哪天（本地时间）。单独成一个函数，测试里好换成固定的日子。"""
    lt = time.localtime()
    return date(lt.tm_year, lt.tm_mon, lt.tm_mday)


def parse_when(when: Any) -> Optional[date]:
    """叼回来的时间存的是 ISO 写法（"2000-01-01T00:00:00"）。认不出来返回 None。"""
    text = str(when or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def format_when(when: Any, *, today: Optional[date] = None) -> str:
    """「3月5日」「Mar 5」，跟着界面语言走。不是今年的才带上年份；认不出来返回空串。"""
    day = parse_when(when)
    if day is None:
        return ""
    today = today or _today()
    # 中文的占位符是 {m}，英文是 {mon}：两个都给上，取到哪种语言都填得上（多的那个不碍事）
    words = {"m": day.month, "mon": MONTHS_EN[day.month - 1], "d": day.day, "y": day.year}
    if day.year != today.year:
        return i18n.tr("collection_day_year", **words)
    return i18n.tr("collection_day", **words)


def columns_for(width: float, *, min_tile: float = TILE_MIN_W, gap: float = TILE_GAP) -> int:
    """这么宽的地方摆几列：每格至少 min_tile 宽，摆得下就多摆一列，至少一列。"""
    width = float(width)
    if width <= 0:
        return 1
    return max(1, int((width + gap) // (min_tile + gap)))


def _entry(values: Sequence[Any], size: int) -> List[str]:
    """一条数据补齐、都转成字。"""
    parts = [str(value) if value is not None else "" for value in list(values)[:size]]
    return parts + [""] * (size - len(parts))


def _styled(widget: QWidget, css: str, name: str) -> QWidget:
    """给一块 QWidget 套样式表（子类要自己打开 WA_StyledBackground 才会画底色）。"""
    widget.setObjectName(name)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    widget.setStyleSheet(css)
    return widget


# ---------------------------------------------------------------- 格子
class _Tile(QWidget):
    """一格：emoji 大一点、名字、会换行的说明、小字的日期。"""

    def __init__(self, emoji: str, name: str, note: str, when: Any = "", parent=None) -> None:
        super().__init__(parent)
        _styled(self, TILE_CSS, "tile")
        self._when = str(when or "")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 12, 12, 10)
        box.setSpacing(4)

        self._emoji = QLabel(str(emoji or ""))
        self._emoji.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._emoji.setFont(ui_font(26))
        self._emoji.setFixedHeight(40)

        self._name = QLabel(str(name or ""))
        self._name.setFont(ui_font(13, bold=True))
        self._name.setWordWrap(True)

        self._note = QLabel(str(note or ""))
        self._note.setFont(ui_font(12))
        self._note.setStyleSheet(INTRO_CSS)
        self._note.setWordWrap(True)

        self._date = QLabel("")
        self._date.setFont(ui_font(11))
        self._date.setStyleSheet(INTRO_CSS)
        self._date.setWordWrap(True)

        for widget in (self._emoji, self._name, self._note, self._date):
            box.addWidget(widget)
        self.retranslate()

    def text(self) -> str:
        """这一格上写的全部的字（名字、说明、日期）。"""
        return "\n".join(
            label.text() for label in (self._emoji, self._name, self._note, self._date)
        )

    def retranslate(self) -> None:
        shown = format_when(self._when)
        self._date.setText(i18n.tr("collection_brought", date=shown) if shown else "")
        self._date.setVisible(bool(shown))


class _Unknown(QWidget):
    """没叼回来的一格：灰底，一个「?」。不写名字，不写说明。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        _styled(self, UNKNOWN_CSS, "unknown")
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 12, 12, 12)
        mark = QLabel("?")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFont(ui_font(22, bold=True))
        mark.setStyleSheet(INTRO_CSS)
        box.addWidget(mark)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return UNKNOWN_H


class _Grid(QWidget):
    """一组格子，自动换行：给多宽就排几列，摆不下就换一行。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(TILE_GAP)
        self._tiles: List[QWidget] = []
        self._rows: List[QHBoxLayout] = []
        self.setVisible(False)

    def set_items(self, tiles: Sequence[QWidget]) -> None:
        for old in self._tiles:
            old.hide()
            old.setParent(None)
            old.deleteLater()
        self._tiles = list(tiles)
        for tile in self._tiles:
            tile.setParent(self)
        self.setVisible(bool(self._tiles))

    def reflow(self, width: float) -> int:
        """按 ``width`` 这么宽重排一遍，返回排好之后整组有多高。"""
        for row in self._rows:
            self._box.removeItem(row)
            while row.count():
                row.takeAt(0)
        self._rows = []
        if not self._tiles:
            self.setFixedHeight(0)
            return 0
        cols = columns_for(width)
        # 每格一样宽（取整）。除下来的零头留在行尾，别让同一行的格子差一两个像素
        tile_w = max(1, int((float(width) - (cols - 1) * TILE_GAP) // cols))
        total = 0.0
        for start in range(0, len(self._tiles), cols):
            chunk = self._tiles[start : start + cols]
            row = QHBoxLayout()
            row.setSpacing(TILE_GAP)
            for tile in chunk:
                tile.setFixedWidth(tile_w)
                row.addWidget(tile)
            row.addStretch(1)  # 最后一行没排满：格子靠左，不跟着拉宽
            self._box.addLayout(row)
            self._rows.append(row)
            # 高度按这一行最高的那格算。量的时候少给 1 像素：真排下来差一个像素，别多折一行
            height = max(tile.heightForWidth(tile_w - 1) for tile in chunk)
            for tile in chunk:
                tile.setFixedHeight(height)
            total += height
        total += TILE_GAP * (len(self._rows) - 1)
        self.setFixedHeight(int(total))
        self._box.activate()
        return int(total)

    def tiles(self) -> Tuple[QWidget, ...]:
        return tuple(self._tiles)


class _Book(QScrollArea):
    """摆格子的那块：内容多了出滚动条，窗口不变大。"""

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
        self._box.setSpacing(10)
        self.setWidget(self._holder)
        self._parts: List[QWidget] = []
        self._sized = False  # 头一回 resizeEvent 之前 viewport 还没量过，先按默认宽度排

    def add(self, widget: QWidget, gap: int = 0) -> None:
        self._box.addWidget(widget)
        if gap:
            self._box.addSpacing(gap)
        self._parts.append(widget)

    def reflow(self) -> None:
        """按现在 viewport 的宽度把每组重排一遍。"""
        width = self.viewport().width() if self._sized else BOOK_W - MARGIN * 2
        width = max(1, width)
        height = self._arrange(width)
        viewport_h = self.viewport().height() if self._sized else 0
        if self._sized and height > viewport_h > 0 and not self.verticalScrollBar().isVisible():
            # 排不下、要出滚动条：先把滚动条的地方让出来再排一遍。宽度只取决于内容，
            # 不取决于滚动条在不在，它才不会一出一没地来回跳
            extent = self.verticalScrollBar().sizeHint().width()
            self._arrange(max(1, width - extent))

    def _arrange(self, width: float) -> int:
        """每样东西按这个宽度排好，返回一共多高。"""
        total, count = 0, 0
        for part in self._parts:
            if isinstance(part, _Grid):
                if not part.tiles():
                    continue
                total += part.reflow(width)
            else:
                if not part.text():
                    continue
                total += part.sizeHint().height()
            count += 1
        return total + self._box.spacing() * max(0, count - 1)

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        # 窗口变了大小会走到这里；滚动条出来、收回去，viewport 跟着变了宽，也会走到这里
        # （QAbstractScrollArea 把 viewport 的 Resize 事件转给自己的 resizeEvent）。
        # 重排只看 viewport 的宽度，所以这一处就够了。
        super().resizeEvent(event)
        self._sized = True
        self.reflow()

    def refresh(self) -> None:
        """内容换了：窗口已经摆出来了就按现在的宽度重排（还没摆出来就等 resizeEvent）。"""
        if self._sized:
            self.reflow()


# ---------------------------------------------------------------- 窗口
def _frame(widget: QWidget) -> QMargins:
    """窗口边框占了多少（标题栏也算）。窗口还没建出来（没 show 过）就是 0。"""
    frame, client = widget.frameGeometry(), widget.geometry()
    return QMargins(
        client.left() - frame.left(),
        client.top() - frame.top(),
        frame.right() - client.right(),
        frame.bottom() - client.bottom(),
    )


class CollectionBookDialog(QDialog):
    """收藏册的小窗。只有「关闭」一个按钮。

    ``found`` 是叼回来的东西 ``[(emoji, 名字, 说明, 什么时候), ...]``，按叼回来的先后；
    ``hidden`` 是还没叼回来的件数，摆这么多块「?」（一件都没叼回来过的时候不摆，
    只留一句说明）；``gifts`` 是它送你的纪念物 ``[(emoji, 名字, 说明), ...]``，单独一组。
    ``pet_name`` 用在标题里，没有就只叫「收藏册」。
    """

    def __init__(
        self,
        found: Iterable[Sequence[Any]],
        hidden: int = 0,
        *,
        gifts: Iterable[Sequence[Any]] = (),
        pet_name: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._pet_name = str(pet_name or "").strip()
        self._shown = False
        self._found_count = 0  # 叼回来过几件
        self.setFont(ui_font(13))
        self.setStyleSheet(SURFACE_CSS)

        self._title = QLabel("")
        self._title.setFont(ui_font(18, bold=True))
        self._close = QPushButton()
        self._close.clicked.connect(self.close)
        self._intro = QLabel("")
        self._intro.setStyleSheet(INTRO_CSS)
        self._intro.setWordWrap(True)
        self._found_head = QLabel("")
        self._found_head.setFont(ui_font(13, bold=True))
        self._found_head.setStyleSheet(HEAD_CSS)
        self._gift_head = QLabel("")
        self._gift_head.setFont(ui_font(13, bold=True))
        self._gift_head.setStyleSheet(HEAD_CSS)

        self._found = _Grid()
        self._gifts = _Grid()
        self._book = _Book()
        self._book.add(self._found_head)
        self._book.add(self._found, gap=8)
        self._book.add(self._gift_head)
        self._book.add(self._gifts)

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN - 2, MARGIN, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._title, 1)
        head.addWidget(self._close)
        root.addLayout(head)
        root.addWidget(self._intro)
        root.addWidget(self._book, 1)

        self.set_items(found, hidden, gifts=gifts)
        self.resize(BOOK_W, BOOK_H)
        self._book.reflow()

    # ------------------------------------------------------------ 内容
    def set_items(
        self,
        found: Iterable[Sequence[Any]],
        hidden: int = 0,
        *,
        gifts: Iterable[Sequence[Any]] = (),
    ) -> None:
        """换成另一批东西（窗口可以重复用）。"""
        items = [_entry(entry, 4) for entry in (found or ())]
        self._found_count = len(items)
        tiles: List[QWidget] = [_Tile(*item) for item in items]
        if items:  # 一件都没叼回来过的时候不摆「?」，只留那句说明
            tiles.extend(_Unknown() for _ in range(max(0, int(hidden or 0))))
        self._found.set_items(tiles)
        self._gifts.set_items([_Tile(*_entry(gift, 3)) for gift in (gifts or ())])
        self.retranslate()
        self._book.refresh()

    def tiles(self) -> Tuple[QWidget, ...]:
        """窗口里全部的格子（叼回来的、「?」、送你的）。"""
        return self._found.tiles() + self._gifts.tiles()

    # ------------------------------------------------------------ 文案
    def retranslate(self) -> None:
        """界面语言变了：把文案重放一遍（格子里的小字日期也跟着换）。"""
        title = (
            i18n.tr("collection_title_named", name=self._pet_name)
            if self._pet_name
            else i18n.tr("collection_title")
        )
        self._title.setText(title)
        self.setWindowTitle(title)
        self._close.setText(i18n.tr("companion_card_close"))
        self._found_head.setText(i18n.tr("collection_group_found"))
        self._gift_head.setText(i18n.tr("collection_group_gifts"))
        if self._found_count:
            self._intro.setText(describe(self._found_count, i18n.language()))
        else:
            self._intro.setText(i18n.tr("collection_empty"))
        self._found_head.setVisible(bool(self._found.tiles()))
        self._gift_head.setVisible(bool(self._gifts.tiles()))
        for grid in (self._found, self._gifts):
            for tile in grid.tiles():
                if isinstance(tile, _Tile):
                    tile.retranslate()

    # ------------------------------------------------------------ 屏幕
    def fit_screen(self, rect: QRect) -> None:
        """屏幕比窗口小就缩小（东西在里头滚动），并把窗口挪回 ``rect`` 里面。

        量和挪的都是连窗口边框一起的尺寸（标题栏也占地方；``move`` 挪的是边框的左上角）。
        窗口还没摆过位置（没 show 过也没 move 过）就只管大小，位置照旧交给系统。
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
