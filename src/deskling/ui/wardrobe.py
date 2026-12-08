"""衣柜：给它打扮的小窗。能挑的配饰按戴的位置分组摆开，每一件是它戴着这一件的样子；
点一下戴上，再点一下摘下。

不打分、不收集、不卖货：没有「还没拥有」，不戴也一样。过节那几天同一个位置上由节日
说了算（圣诞节它自己戴上帽子、元宵自己提灯笼），这儿照实说：那一组那几天点不动，
旁边写一句「过节这几天它自己戴着」。过完节，主人挑的还是主人挑的。

这里只管摆和转达。有哪些配饰、戴在哪个位置、同一个位置留哪件，都在
``characters/accessories.py``；主人挑了什么记在 ``PetSim.outfit`` 里，跟着存档走。
窗口不认识 sim：``outfit`` / ``wear`` / ``take_off`` / ``look`` / ``festival`` 都是调用方
递进来的回调，出了错只记日志、在窗口上说一句，不把主循环带崩。
"""

from __future__ import annotations

import logging
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QLineF, QMargins, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskling.characters import accessories as registry
from deskling.characters import get as get_character
from deskling.core import i18n
from deskling.layout import ART_DX, ART_DY
from deskling.render.poses import POSES
from deskling.render.sprites import render_frame
from deskling.ui.fonts import set_scaled_style, ui_font
from deskling.ui.screens import screen_of

log = logging.getLogger(__name__)

# 回调都由调用方给（app.py 里接 sim 和节日表）。返回值：成没成。
Look = Callable[[], Sequence[Optional[str]]]  # (角色 id, 形态 id)：它现在是谁、什么形态
OutfitReader = Callable[[], Mapping[str, str]]  # 主人挑的 {位置: 配饰 id}
Wear = Callable[[str, str], bool]  # (位置, 配饰 id) → 戴上没有
TakeOff = Callable[[str], bool]  # (位置) → 摘下没有
FestivalSource = Callable[[], Sequence[str]]  # 这几天节日要它戴的配饰

WARDROBE_W = 480  # 默认多宽（中文下一个位置摆得下两件）；高度跟着内容走
MIN_W, MIN_H = 280, 200  # 屏幕再小也不比这更小，装不下的在里头滚动
MARGIN = 20  # 窗口四边的留白
HEAD_GAP = 8  # 标题和「关闭」之间
SLOT_W = 64  # 左边位置名那一栏：至少这么宽（中文的位置名都在这个宽度里）
SLOT_MAX = 170  # 英文的位置名长一些：按最长的那个放宽，再长就折行
TILE_W = 176  # 一格（一件配饰）多宽：节日那句「过节这几天它自己戴着」一行写得完
TILE_GAP = 12
TILE_PAD = 12  # 一格四边的留白
PIC_W = 122  # 预览图多宽（逻辑像素）
PREVIEW_DPR = 2.0  # 预览图按几倍画（屏幕是高分屏时也清楚）
# 预览从整帧里裁出来的一块（画面坐标，角色按这套坐标画）：左右各去掉一点空白，
# 上下留足：帽子、挂在头顶上的小灯笼都比头高
CROP = (-6.0, -12.0, 132.0, 110.0)

# 配色和设置窗口一致（ui/settings.py 顶部那一份）。各窗口自己写一份，不跨窗口导入
SURFACE = "#fbf6f0"  # 窗口底色
ROW_EDGE = "#f1ebe2"  # 行与行之间的细分隔
FIELD_EDGE = "#e9d8c3"  # 格子描边
FIELD_HOVER = "#e8c79a"  # 鼠标停上去的描边
ACCENT = "#f5a35c"  # 橘色：戴上的那件
INK = "#463a34"  # 正文文字
HINT = "#9a9188"  # 说明文字的暖灰
SECT = "#96897c"  # 小节标题的暖灰
ERROR = "#b4433a"
PAPER = "#fffdf8"  # 格子的白底
PAPER_ON = "#fff4e6"  # 戴上的那格：染一点橘
PAPER_OFF = "#fbf8f4"  # 这几天点不动的那几格：淡下去
EDGE_OFF = "#f0e8dd"

# 样式表里不放字号：字都从 ui_font 拿，换档时 fonts.refresh_text 会重设
STYLE = f"""
QDialog {{ background-color: {SURFACE}; }}
QLabel {{ color: {INK}; background: transparent; border: none; }}
QLabel#hint {{ color: {HINT}; }}
QLabel#sect {{ color: {SECT}; }}
QLabel#error {{ color: {ERROR}; }}
QPushButton {{
    background-color: #ffffff;
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: 8px;
    padding: 5px 14px;
    min-height: 20px;
}}
QPushButton:hover {{ background-color: #fff3e2; border-color: {ACCENT}; }}
QPushButton:pressed {{ background-color: #ffe8cb; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
"""
ROW_CSS = f"QWidget#row {{ background: transparent; border-bottom: 1px solid {ROW_EDGE}; }}"
PIC_CSS = f"background-color: #ffffff; border: 1px solid {ROW_EDGE}; border-radius: 10px;"


def slot_name(slot: str) -> str:
    """位置的名字，跟着界面语言走；没写词条的位置原样显示它的 id。"""
    key = f"wardrobe_slot_{slot}"
    text = i18n.tr(key)
    return slot if text == key else text


def states(outfit: Mapping[str, str], festival: Sequence[str]) -> Dict[str, Tuple[bool, bool]]:
    """每件配饰此刻在画面上的样子：``{配饰 id: (戴着没有, 是不是节日说了算的位置)}``。

    节日占了的位置上，戴哪件由节日定（同一个位置两件都想要就留层级高的，比如帽子和
    小灯笼都在头上）；主人那天挑的先收着，不显示。
    """
    worn = {item.id for item in registry.dress(festival, outfit)}
    taken = {item.slot for item in registry.resolve(festival)}
    return {item.id: (item.id in worn, item.slot in taken) for item in registry.all()}


def preview(
    character_id: Optional[str], variant: Optional[str], accessory_id: str, width: float = PIC_W
) -> QPixmap:
    """它戴着这一件、站着发呆的样子（一格预览图）。宽 ``width`` 个逻辑像素，高按比例。

    没登记落点的角色也画得出来（落点由渲染时量轮廓兜底，见 render/compose.py）。
    """
    character = get_character(character_id)
    frame = render_frame(
        character, character.variant(variant).id, POSES["idle"][0], PREVIEW_DPR, accessory_id
    )
    dpr = frame.devicePixelRatio()
    crop = QRectF(
        (CROP[0] + ART_DX) * dpr,
        (CROP[1] + ART_DY) * dpr,
        (CROP[2] - CROP[0]) * dpr,
        (CROP[3] - CROP[1]) * dpr,
    ).toRect()
    pic = frame.copy(crop.intersected(frame.rect()))
    pic.setDevicePixelRatio(1.0)  # 接下来按设备像素算
    target = max(1, int(round(width * PREVIEW_DPR)))
    pic = pic.scaled(
        target,
        int(round(pic.height() * target / max(1, pic.width()))),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    pic.setDevicePixelRatio(PREVIEW_DPR)
    return pic


def _frame(widget: QWidget) -> QMargins:
    """窗口边框占了多少（标题栏也算）。窗口还没建出来（没 show 过）就是 0。"""
    frame, client = widget.frameGeometry(), widget.geometry()
    return QMargins(
        client.left() - frame.left(),
        client.top() - frame.top(),
        frame.right() - client.right(),
        frame.bottom() - client.bottom(),
    )


# ---------------------------------------------------------------- 一格（一件配饰）
class _Tile(QAbstractButton):
    """一件配饰：预览图、名字、戴着时的一句小字。勾上 = 此刻画面上戴着它。

    底和描边自己画（戴上的那格描橘边、右上角一枚小勾），字和图是摆在里面的子控件。
    """

    relayout = Signal()  # 字换了（换档字号）：高度得重量

    def __init__(self, item: registry.Accessory, pixmap: QPixmap, parent=None) -> None:
        super().__init__(parent)
        self.item = item
        self._locked = False
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._body = QWidget(self)
        box = QVBoxLayout(self._body)
        box.setContentsMargins(TILE_PAD, TILE_PAD, TILE_PAD, TILE_PAD)
        box.setSpacing(4)
        self._pic = QLabel()
        self._pic.setPixmap(pixmap)
        self._pic.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._pic.setFixedSize(pixmap.deviceIndependentSize().toSize())
        set_scaled_style(self._pic, PIC_CSS)
        self._name = QLabel()
        self._name.setFont(ui_font(13, bold=True))
        self._name.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._name.setWordWrap(True)
        self._note = QLabel()
        self._note.setObjectName("hint")
        self._note.setFont(ui_font(11))
        self._note.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._note.setWordWrap(True)
        for widget in (self._pic, self._name, self._note):
            # 图和字不接鼠标：点在它们身上也算点在这一格上
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            box.addWidget(widget)
        for widget in (self._name, self._note):
            widget.installEventFilter(self)
        self.set_text(item.name(i18n.language()), "")

    def set_text(self, name: str, note: str) -> None:
        self._name.setText(name)
        self._note.setText(note)
        self._note.setVisible(bool(note))

    def text(self) -> str:
        """这一格上写着的字（名字、小字）。"""
        return "\n".join(label.text() for label in (self._name, self._note))

    def is_locked(self) -> bool:
        """这几天这一格点不点得动。"""
        return self._locked

    def set_state(self, on: bool, locked: bool, note: str = "") -> None:
        """把格子摆成此刻的样子。勾选状态是窗口告诉它的，不往外发 toggled。

        这几天点不动的那几格只是底色淡下去，图和字照常是亮的：那是它正戴着的东西，
        不做成「灰的、没有的」。
        """
        was = self.blockSignals(True)
        try:
            self.setChecked(on)
        finally:
            self.blockSignals(was)
        self._locked = bool(locked)
        self.setCursor(Qt.CursorShape.ArrowCursor if locked else Qt.CursorShape.PointingHandCursor)
        self.set_text(self.item.name(i18n.language()), note)
        self.update()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._body.heightForWidth(max(1, width))

    def sizeHint(self) -> QSize:
        return QSize(TILE_W, self.heightForWidth(TILE_W))

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        self._body.setGeometry(self.rect())

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001
        if event.type() == QEvent.Type.FontChange:
            self.relayout.emit()
        return super().eventFilter(watched, event)

    def paintEvent(self, event) -> None:  # noqa: ANN001
        on = self.isChecked()
        if on:
            edge, width, paper = ACCENT, 2.0, PAPER_ON
        elif self._locked:
            edge, width, paper = EDGE_OFF, 1.0, PAPER_OFF
        elif self.underMouse():
            edge, width, paper = FIELD_HOVER, 1.0, PAPER
        else:
            edge, width, paper = FIELD_EDGE, 1.0, PAPER
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(QColor(paper))
        p.setPen(QPen(QColor(edge), width))
        p.drawRoundedRect(box, 12.0, 12.0)
        if on:
            # 右上角一枚小勾：这一格正戴着
            r = 8.0
            cx, cy = box.right() - TILE_PAD * 0.5 - r, box.top() + TILE_PAD * 0.5 + r
            p.setBrush(QColor(ACCENT))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ffffff"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QLineF(cx - 3.6, cy + 0.2, cx - 0.8, cy + 3.0))
            p.drawLine(QLineF(cx - 0.8, cy + 3.0, cx + 3.8, cy - 2.8))
        p.end()


# ---------------------------------------------------------------- 一行（一个位置）
class _Shelf(QWidget):
    """一行里摆格子的那块：给多宽排几个，摆不下换一行。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(TILE_GAP)
        self._tiles: List[_Tile] = []
        self._rows: List[QHBoxLayout] = []

    def set_items(self, tiles: Sequence[_Tile]) -> None:
        keep = list(tiles)
        for tile in self._tiles:
            if tile not in keep:  # 换下来的才销毁；还在的（往后头再添一件）留着接着用
                tile.hide()
                tile.setParent(None)
                tile.deleteLater()
        self._tiles = keep
        for tile in self._tiles:
            tile.setParent(self)

    def tiles(self) -> Tuple[_Tile, ...]:
        return tuple(self._tiles)

    def reflow(self, width: float) -> int:
        """按 ``width`` 这么宽重排一遍，返回排好之后整块有多高。"""
        for row in self._rows:
            self._box.removeItem(row)
            while row.count():
                row.takeAt(0)
        self._rows = []
        if not self._tiles:
            self.setFixedHeight(0)
            return 0
        per_row = max(1, int((float(width) + TILE_GAP) // (TILE_W + TILE_GAP)))
        total = 0
        for start in range(0, len(self._tiles), per_row):
            chunk = self._tiles[start : start + per_row]
            row = QHBoxLayout()
            row.setSpacing(TILE_GAP)
            height = max(tile.heightForWidth(TILE_W) for tile in chunk)
            for tile in chunk:
                tile.setFixedSize(TILE_W, height)
                row.addWidget(tile)
            row.addStretch(1)  # 最后一行没排满：格子靠左，不跟着拉宽
            self._box.addLayout(row)
            self._rows.append(row)
            total += height
        total += TILE_GAP * (len(self._rows) - 1)
        self.setFixedHeight(int(total))
        self._box.activate()
        return int(total)


class _Row(QWidget):
    """一个位置一行：左边位置名，右边这一组能挑的。底下一条细分隔。"""

    def __init__(self, slot: str, parent=None) -> None:
        super().__init__(parent)
        self.slot = slot
        self.setObjectName("row")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_scaled_style(self, ROW_CSS)
        self._title = QLabel()
        self._title.setFont(ui_font(13, bold=True))
        self._title.setWordWrap(True)  # 位置名比那一栏还长（字号放大、别的语言）就折行，不截断
        self._title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._shelf = _Shelf()
        self._view: Dict[str, Tuple[bool, bool]] = {}
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 10, 0, 12)
        box.setSpacing(TILE_GAP)
        box.addWidget(self._title)
        box.addWidget(self._shelf, 1)
        self.retranslate()

    def add(self, tile: _Tile) -> None:
        self._shelf.set_items((*self._shelf.tiles(), tile))

    def tiles(self) -> Tuple[_Tile, ...]:
        return self._shelf.tiles()

    def set_state(self, view: Dict[str, Tuple[bool, bool]]) -> None:
        """按 ``states()`` 算出来的样子摆这一行的格子。"""
        self._view = dict(view)
        self._apply()

    def retranslate(self) -> None:
        self._title.setText(slot_name(self.slot))
        self._apply()

    def _apply(self) -> None:
        for tile in self.tiles():
            on, locked = self._view.get(tile.item.id, (False, False))
            if locked:
                # 这几天这个位置节日说了算：不管这会儿戴的是不是这一件（元宵那天头上是
                # 小灯笼，这一格是圣诞帽），都说明一句，别让人点了没反应还不知道为什么
                note = i18n.tr("wardrobe_festival_wearing")
            elif on:
                note = i18n.tr("wardrobe_wearing")
            else:
                note = ""
            tile.set_state(on, locked, note)

    def title_width(self) -> int:
        """位置名一行写完要多宽。"""
        return self._title.fontMetrics().horizontalAdvance(self._title.text()) + 2

    def arrange(self, width: float, side: int = SLOT_W) -> int:
        """按 ``width`` 这么宽、位置名那一栏 ``side`` 这么宽排好，返回这一行排好之后有多高。"""
        self._title.setFixedWidth(side)
        height = self._shelf.reflow(max(1.0, float(width) - side - TILE_GAP)) + 22
        self.setFixedHeight(int(height))
        return int(height)


# ---------------------------------------------------------------- 摆行的那块
class _Rack(QScrollArea):
    """摆行的那块：屏幕小、装不下的时候在里头滚动，窗口不长个。"""

    relaid = Signal()  # 重排了一遍，内容的高度变了

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._holder = QWidget()
        self._box = QVBoxLayout(self._holder)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(0)
        self.setWidget(self._holder)
        self._rows: List[QWidget] = []
        self._sized = False  # 头一回 resizeEvent 之前 viewport 还没量过，先按默认宽度排
        self._height = 0  # 上一回排出来内容有多高（holder 也就这么高）
        # 「等这一轮事件处理完再重排」的活儿交给挂在自己身上的定时器：自己没了它也跟着
        # 没了（QTimer.singleShot(0, self.reflow) 是拦不住的，窗口刚销毁时它会落空报错）
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.timeout.connect(self.reflow)
        # 出了滚动条 viewport 会变窄：行得按新宽度再排一遍
        self.viewport().installEventFilter(self)

    def content_height(self) -> int:
        """里面的行、说明，此刻排出来一共多高。"""
        return max(0, self._height)

    def clear(self) -> None:
        for widget in self._rows:
            self._box.removeWidget(widget)
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        self._rows = []

    def add(self, widget: QWidget) -> None:
        self._box.addWidget(widget)
        self._rows.append(widget)

    def widgets(self) -> Tuple[QWidget, ...]:
        return tuple(self._rows)

    def relayout_later(self) -> None:
        """字换了（换档字号）：等这一轮换完再按新字的高度重排。"""
        self._later.start(0)

    def reflow(self) -> int:
        """按现在 viewport 的宽度把每一行重排一遍，返回内容一共多高。"""
        width = self.viewport().width() if self._sized else WARDROBE_W - MARGIN * 2
        height = self._arrange(max(1, width))
        if (
            self._sized
            and height > self.viewport().height() > 0
            and not self.verticalScrollBar().isVisible()
        ):
            # 排不下、要出滚动条：先把滚动条的地方让出来再排一遍，免得它一出一没地来回跳
            extent = self.verticalScrollBar().sizeHint().width()
            height = self._arrange(max(1, width - extent))
        if height != self._height:
            self._height = height
            self._holder.setFixedHeight(height)
            self.relaid.emit()
        return height

    def _arrange(self, width: float) -> int:
        rows = [row for row in self._rows if isinstance(row, _Row)]
        # 位置名那一栏各行一样宽：按最长的那个名字来，格子才对得齐
        side = (
            min(SLOT_MAX, max([SLOT_W] + [row.title_width() for row in rows])) if rows else SLOT_W
        )
        total = 0
        for widget in self._rows:
            height = (
                widget.arrange(width, side)
                if isinstance(widget, _Row)
                else widget.sizeHint().height()
            )
            total += height
        return total

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        self._sized = True
        self.reflow()

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            # 这会儿滚动条还在出没的半道上，等这一轮事件处理完再按它的宽度重排
            self._later.start(0)
        return super().eventFilter(watched, event)


def _height_of(widget: QLabel, width: int) -> int:
    """这个标签在 ``width`` 这么宽的地方要多高。不折行的标签没有按宽算高这一说，问它自己的 sizeHint。"""
    if widget.hasHeightForWidth():
        return max(0, widget.heightForWidth(max(1, width)))
    return max(0, widget.sizeHint().height())


# ---------------------------------------------------------------- 窗口
class WardrobeDialog(QDialog):
    """衣柜的小窗（非模态）。只有「关闭」一个按钮。

    ``wear(slot, accessory_id)`` / ``take_off(slot)`` 是转达主人这一下的回调，返回成没成；
    ``outfit()`` 读主人挑的 ``{位置: 配饰 id}``；``look()`` 读它现在是谁 ``(角色 id, 形态 id)``；
    ``festival()`` 读这几天节日要它戴的配饰 id。换角色、换形态、别处改了打扮之后调
    ``refresh()``。回调出了错只记日志、在窗口底下说一句，窗口照常开着。
    """

    def __init__(
        self,
        *,
        wear: Wear,
        take_off: TakeOff,
        outfit: OutfitReader,
        look: Look,
        festival: Optional[FestivalSource] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._settle = QTimer(self)  # 等这一轮换字号、样式换完再按新字的高度收窗口
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._fit)
        self._wear = wear
        self._take_off = take_off
        self._outfit = outfit
        self._look = look
        self._festival = festival or (lambda: ())
        self._busy = False  # 正在照实情摆格子：格子上的 toggled 不是人点的
        self._failed = False  # 上一回调出错，底下那句先留着
        self._shown = False
        self._max_h = 0  # 屏幕给的最大高度（fit_screen 量的），0 = 还没量
        self._look_now: Tuple[str, str] = ("", "")
        self._ids_now: Tuple[str, ...] = ()
        self._rows: List[_Row] = []
        self._empty = QLabel()
        self._empty.setObjectName("hint")
        self._empty.setWordWrap(True)
        self._empty.hide()
        self.setFont(ui_font(13))
        set_scaled_style(self, STYLE)

        self._title = QLabel()
        self._title.setFont(ui_font(18, bold=True))
        self._close = QPushButton()
        self._close.clicked.connect(self.close)
        self._intro = QLabel()
        self._intro.setObjectName("hint")
        self._intro.setWordWrap(True)
        self._rack = _Rack()
        self._rack.relaid.connect(self._fit)
        self._status = QLabel()
        self._status.setWordWrap(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN - 2, MARGIN, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(HEAD_GAP)
        head.addWidget(self._title, 1)
        head.addWidget(self._close)
        root.addLayout(head)
        root.addWidget(self._intro)
        root.addWidget(self._rack, 1)
        root.addWidget(self._status)
        self.retranslate()
        self.refresh()
        self.resize(WARDROBE_W, max(MIN_H, self._wanted_height()))

    # ------------------------------------------------------------ 内容
    def refresh(self) -> None:
        """把它现在的样子重新读一遍：角色、形态、挑了什么、节日占了哪儿。"""
        self._busy = True
        try:
            look = self._pair(self._read(self._look, self._look_now, "看它现在是谁"))
            outfit = self._read(self._outfit, {}, "读它挑的配饰")
            festival = self._read(self._festival, (), "看节日要它戴什么")
            ids = tuple(item.id for item in registry.wardrobe())
            if look != self._look_now or ids != self._ids_now:
                self._look_now, self._ids_now = look, ids
                self._build(look)
            view = states(outfit, festival)
            for row in self._rows:
                row.set_state(view)
        finally:
            self._busy = False
        self._rack.reflow()

    def _pair(self, value) -> Tuple[str, str]:
        """回调给的 (角色, 形态) 规整成两个字符串；给得不像就还按上一回的算。"""
        try:
            return (str(value[0] or ""), str(value[1] or ""))
        except (TypeError, IndexError, KeyError):
            log.warning("角色回调给的不是 (角色, 形态)")
            return self._look_now

    def tiles(self) -> Tuple[_Tile, ...]:
        """窗口里全部的格子，按摆出来的先后（头上那组在前）。"""
        return tuple(tile for row in self._rows for tile in row.tiles())

    def slot_of(self, tile: _Tile) -> str:
        return next((row.slot for row in self._rows if tile in row.tiles()), "")

    def _build(self, look: Tuple[str, str]) -> None:
        self._rack.clear()
        self._rows = []
        self._empty.hide()
        self._empty.setParent(None)
        groups = registry.by_slot()
        if not groups:
            self._empty.setText(i18n.tr("wardrobe_empty"))
            self._rack.add(self._empty)
            self._empty.show()
            return
        for slot, group in groups.items():
            row = _Row(slot)
            for item in group:
                tile = _Tile(item, preview(look[0], look[1], item.id))
                tile.toggled.connect(lambda on, it=item, t=tile: self._on_toggle(it, on, t))
                tile.relayout.connect(self._rack.relayout_later)
                row.add(tile)
            self._rack.add(row)
            self._rows.append(row)

    def _on_toggle(self, item: registry.Accessory, on: bool, tile: _Tile) -> None:
        if self._busy:
            return
        if tile.is_locked():
            # 这几天这个位置节日说了算：这一下不算，格子照实摆回去
            self.refresh()
            return
        try:
            ok = self._wear(item.slot, item.id) if on else self._take_off(item.slot)
        except Exception:  # noqa: BLE001 - 回调是别人给的，出错也不能把窗口带崩
            log.exception("换配饰 %s 出错", item.id)
            self._fail()
            self.refresh()
            return
        if not ok:
            log.warning("换配饰 %s 没成", item.id)
            self._fail()
            self.refresh()
            return
        self._fail(False)
        self.refresh()

    def _fail(self, failed: bool = True) -> None:
        self._failed = bool(failed)
        self._status.setObjectName("error" if failed else "hint")
        self._status.setText(i18n.tr("wardrobe_failed") if failed else "")
        # 换了 objectName 得把样式表重设一遍才认
        self._status.style().unpolish(self._status)
        self._status.style().polish(self._status)
        self._fit()  # 这句可能折成两行，窗口跟着长一点

    def _read(self, source: Callable, fallback, what: str):
        """跑一个回调；出了错记日志、窗口底下说一句，用 ``fallback`` 顶上。"""
        try:
            return source()
        except Exception:  # noqa: BLE001 - 回调是别人给的
            log.exception("%s 出错", what)
            self._fail()
            return fallback

    # ------------------------------------------------------------ 文案
    def retranslate(self) -> None:
        """界面语言变了：把文案重放一遍。"""
        self._title.setText(i18n.tr("wardrobe_title"))
        self.setWindowTitle(i18n.tr("wardrobe_title"))
        self._close.setText(i18n.tr("companion_card_close"))
        self._intro.setText(i18n.tr("wardrobe_intro"))
        self._empty.setText(i18n.tr("wardrobe_empty"))
        for row in self._rows:
            row.retranslate()
        if not self._busy:
            self.refresh()
        self._fail(self._failed)
        self._fit()

    def changeEvent(self, event) -> None:  # noqa: ANN001
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            # 换字号是一层层往下换的：等这一轮换完，再按新字的高度收窗口
            timer = getattr(self, "_settle", None)
            if timer is not None:
                timer.start(0)

    # ------------------------------------------------------------ 大小
    def _wanted_height(self) -> int:
        """刚好装下内容要多高（按窗口现在的宽度算）。

        不问窗口自己的 ``sizeHint()``：窗口开着的时候，格子大小变了给布局发的「重量一下」
        排在事件队列里，这会儿问到的还是上一回的缓存。这儿照摆法自己加：标题一行、
        说明、内容、底下一句。
        """
        root = self.layout()
        left, top, right, bottom = root.getContentsMargins()
        width = (self.width() if self._shown else WARDROBE_W) - left - right
        close = self._close.sizeHint()
        height = top + bottom
        height += max(close.height(), _height_of(self._title, width - close.width() - HEAD_GAP))
        height += root.spacing() + _height_of(self._intro, width)
        height += root.spacing() + self._rack.content_height()
        height += root.spacing() + _height_of(self._status, width)
        return max(1, height)

    def _fit(self) -> None:
        """内容的高度变了：窗口（开着的话）收到刚好装下，但不超过屏幕给的。"""
        if not self.isVisible():
            return
        wanted = self._wanted_height()
        if self._max_h:
            wanted = min(wanted, self._max_h)
        height = max(MIN_H, wanted)
        if height != self.height():
            self.resize(self.width(), height)

    def fit_screen(self, rect: QRect) -> None:
        """屏幕比窗口小就缩小（装不下的在里头滚动），并把窗口挪回 ``rect`` 里面。

        量和挪的都是连窗口边框一起的尺寸（标题栏也占地方；``move`` 挪的是边框的左上角）。
        窗口还没摆过位置（没 show 过也没 move 过）就只管大小，位置照旧交给系统。
        """
        frame = _frame(self)
        self._max_h = max(MIN_H, rect.height() - frame.top() - frame.bottom())
        self.resize(
            max(MIN_W, min(self.width(), rect.width() - frame.left() - frame.right())),
            max(MIN_H, min(self._wanted_height(), self._max_h)),
        )
        if self.isVisible() or self.testAttribute(Qt.WidgetAttribute.WA_Moved):
            box = self.frameGeometry()
            self.move(
                rect.left() + max(0, min(box.x() - rect.left(), rect.width() - box.width())),
                rect.top() + max(0, min(box.y() - rect.top(), rect.height() - box.height())),
            )

    def showEvent(self, event) -> None:  # noqa: ANN001
        screen = screen_of(self)
        if not self._shown:  # 第一次出来：屏幕比窗口小就先收进去
            self._shown = True
            if screen is not None:
                self.fit_screen(screen.availableGeometry())
        else:  # 关着的时候它可能换了打扮：按现在的内容重新收一次
            self._fit()
        super().showEvent(event)
