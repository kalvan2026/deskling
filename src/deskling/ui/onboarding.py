"""领养：头一回打开时的那一场小仪式，和以后给它改名。

头一次运行（还没有存档）它从屏幕边上走进来，站定以后旁边开一个小窗：挑一只、起个名、
点一下它刚来时的性子。三页，每一页右上角都是「先这样」，按 Esc、直接关掉也一样——
跳过了什么不少，它照常住下。办过一回就不再来（记在存档里；老存档没有这个记号，一律
当作办过）。

这里只管摆和转达，窗口不认识 sim：「换一只」和「它现在是谁」是调用方递进来的回调，
出了错只记日志、在窗口底下说一句。它自己只认一条规矩：名字按汉字的宽度算，最多
``NAME_UNITS`` 个宽（见 ``clean_name``），它开口叫自己时那句台词才不会太长。

窗口摆在桌宠旁边，大小自己算：内容多高窗口就多高，不超过屏幕；装不下的在里头滚动。
"""

from __future__ import annotations

import logging
import unicodedata
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QLineF, QMargins, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QValidator
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskling.behavior.personality import AXES, describe
from deskling.characters import get as get_character
from deskling.characters import registered
from deskling.core import i18n
from deskling.layout import ART_DX, ART_DY
from deskling.render.poses import POSES
from deskling.render.sprites import render_frame
from deskling.ui.fonts import set_scaled_style, ui_font
from deskling.ui.screens import screen_of

log = logging.getLogger(__name__)

# 回调都由调用方给（app.py 里接 sim）。返回值：成没成。
Pick = Callable[[str, str], bool]  # (角色 id, 形态 id) → 屏幕上换成它没有
Look = Callable[[], Sequence[Optional[str]]]  # (角色 id, 形态 id)：它现在是谁、什么形态
Anchor = Callable[[], Sequence[Optional[QRect]]]  # (桌宠的窗口, 它所在的那块屏幕)
Line = Callable[[str], str]  # 一个名字 → 名字框底下那句话

CARD_W = 560  # 窗口默认多宽（一排摆得下三只）；高度跟着内容走
MIN_W, MIN_H = 300, 200  # 屏幕再小也不比这更小，装不下的在里头滚动
MARGIN = 20  # 窗口四边的留白
HEAD_GAP = 8  # 标题和右上角那个按钮之间
FOOT_GAP = 8  # 底下那几个按钮之间
TILE_W = 152  # 一格（一只）至少多宽；名字更长就一起放宽
TILE_GAP = 12
TILE_PAD = 12  # 一格四边的留白
PIC_W = 100  # 格子里预览图多宽（逻辑像素）
BIG_PIC_W = 168  # 起名、改名那一页大图多宽
EDIT_W = 280  # 名字框多宽
PAGE_GAP = 14  # 起名那一页里，图、名字框、底下那句话之间
ROW_GAP = 18  # 性子那一页，一行和一行之间
ASK_GAP = 6  # 一行里，问话和三个选项之间
OPT_GAP = 22  # 三个选项之间
PREVIEW_DPR = 2.0  # 预览图按几倍画（屏幕是高分屏时也清楚）
NEAR_GAP = 16  # 小窗离桌宠的窗口多远
# 预览从整帧里裁出来的一块（画面坐标，角色按这套坐标画）：左右各去掉一点空白，
# 上下留足，和衣柜里的一格是同一种裁法
CROP = (-6.0, -12.0, 132.0, 110.0)
NAME_UNITS = 8.0  # 名字最多这么多个汉字宽
NAME_CHARS = 16  # 名字框里最多收这么多个字符（半个宽的字算两个）

# 配色和设置窗口一致（ui/settings.py 顶部那一份）。各窗口自己写一份，不跨窗口导入
SURFACE = "#fbf6f0"  # 窗口底色
FIELD_EDGE = "#e9d8c3"  # 格子、输入框的描边
FIELD_HOVER = "#e8c79a"  # 鼠标停上去的描边
ACCENT = "#f5a35c"  # 橘色：挑中的那格、默认的那个按钮
INK = "#463a34"  # 正文文字
HINT = "#9a9188"  # 说明文字的暖灰
ERROR = "#b4433a"
PAPER = "#fffdf8"  # 格子的白底
PAPER_ON = "#fff4e6"  # 挑中的那格：染一点橘

# 样式表里不放字号：字都从 ui_font 拿，换档时 fonts.refresh_text 会重设。
# 单选按钮交给系统画，这儿只管自己的格子、名字框和按钮
STYLE = f"""
QDialog {{ background-color: {SURFACE}; }}
QLabel {{ color: {INK}; background: transparent; border: none; }}
QLabel#hint {{ color: {HINT}; }}
QLabel#error {{ color: {ERROR}; }}
QLineEdit {{
    background-color: #ffffff;
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: 8px;
    padding: 4px 8px;
    min-height: 22px;
    selection-background-color: #ffd9b0;
}}
QLineEdit:hover {{ border-color: {FIELD_HOVER}; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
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
QPushButton:default {{ border-color: {ACCENT}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
"""


# ---------------------------------------------------------------- 名字
def name_units(text: str) -> float:
    """一个名字折合多少个汉字宽：汉字和全角标点算 1，别的算半个；组合符号、
    零宽的东西不占地方（它们是跟着前一个字的，不算一格）。"""
    return sum(_units(ch) for ch in str(text or ""))


def _units(ch: str) -> float:
    if unicodedata.combining(ch) or unicodedata.category(ch) in ("Cf", "Cc"):
        return 0.0
    return 1.0 if ord(ch) >= 0x2E80 else 0.5


def clean_name(text: str) -> str:
    """把一个名字规整成能用的样子：空白收成一个空格、首尾去掉，控制字符不留，
    太长的截到 ``NAME_UNITS`` 个汉字宽以内。"""
    out = ""
    for ch in " ".join(str(text or "").split()):
        if _units(ch) == 0.0:
            # 组合符号是跟着前一个字的：前一个字留下了，它也留下
            if out and out[-1] != " " and unicodedata.category(ch) == "Mn":
                out += ch
            continue
        if name_units(out) + _units(ch) > NAME_UNITS:
            break
        out += ch
    return out.strip()


class _NameValidator(QValidator):
    """名字框的规矩：控制字符不让进来；太长的先让看着（底下那句照规矩里的名字写），
    落盘时取的还是 ``clean_name``。"""

    def validate(self, text: str, pos: int) -> Tuple[QValidator.State, str, int]:
        for ch in text:
            if unicodedata.category(ch) == "Cc" and not ch.isspace():
                return (QValidator.State.Invalid, text, pos)
        within = name_units(text) <= NAME_UNITS
        state = QValidator.State.Acceptable if within else QValidator.State.Intermediate
        return (state, text, pos)


# ---------------------------------------------------------------- 能挑的几只、预览图
def choices() -> List[Tuple[str, str]]:
    """能挑的几只：``(角色 id, 形态 id)``，按登记的先后，每个角色的形态挨着摆。"""
    pairs: List[Tuple[str, str]] = []
    for character in registered():
        for variant_id in character.variant_ids:
            pairs.append((character.id, variant_id))
    return pairs


def preview(
    character_id: Optional[str], variant_id: Optional[str], width: float = PIC_W
) -> QPixmap:
    """它站着发呆的样子（一张预览图）。宽 ``width`` 个逻辑像素，高按比例。"""
    character = get_character(character_id)
    frame = render_frame(character, character.variant(variant_id).id, POSES["idle"][0], PREVIEW_DPR)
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


def _height_of(label: QLabel, width: int) -> int:
    """这个标签在 ``width`` 这么宽的地方要多高。不折行的标签就问它自己的 sizeHint。"""
    if label.hasHeightForWidth():
        return max(0, label.heightForWidth(max(1, width)))
    return max(0, label.sizeHint().height())


# ---------------------------------------------------------------- 一格（一只）
class _Pick(QAbstractButton):
    """能挑的一只：预览图、它是什么、哪个形态。勾上 = 此刻屏幕上就是它。

    底和描边自己画（挑中的那格描橘边、右上角一枚小勾），图和字是摆在里面的子控件。
    """

    def __init__(self, character_id: str, variant_id: str, pixmap: QPixmap, parent=None) -> None:
        super().__init__(parent)
        self.character_id = character_id
        self.variant_id = variant_id
        self.setCheckable(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pic = QLabel(self)
        self._pic.setPixmap(pixmap)
        self._pic.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._pic.setFixedSize(pixmap.deviceIndependentSize().toSize())
        self._name = QLabel(self)
        self._name.setFont(ui_font(13, bold=True))
        self._name.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._form = QLabel(self)
        self._form.setObjectName("hint")
        self._form.setFont(ui_font(11))
        self._form.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        for widget in (self._pic, self._name, self._form):
            # 图和字不接鼠标：点在它们身上也算点在这一格上
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.retranslate()

    def retranslate(self) -> None:
        lang = i18n.language()
        character = get_character(self.character_id)
        self._name.setText(character.display_name(lang))
        self._form.setText(character.variant(self.variant_id).display(lang))
        self.setAccessibleName(self.text())

    def text(self) -> str:
        """这一格上写的字（它是什么、哪个形态）。"""
        return " ".join(label.text() for label in (self._name, self._form))

    def text_width(self) -> int:
        """这一格至少多宽才写得下它上面的字。"""
        widest = max(
            label.fontMetrics().horizontalAdvance(label.text())
            for label in (self._name, self._form)
        )
        return widest + TILE_PAD * 2

    def wanted_height(self) -> int:
        y = TILE_PAD + self._pic.height() + 6
        for label in (self._name, self._form):
            y += label.sizeHint().height() + 2
        return y + TILE_PAD - 2

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        pic = self._pic
        pic.setGeometry(
            max(0, (self.width() - pic.width()) // 2), TILE_PAD, pic.width(), pic.height()
        )
        y = TILE_PAD + pic.height() + 6
        for label in (self._name, self._form):
            label.setGeometry(0, y, self.width(), label.sizeHint().height())
            y += label.height() + 2

    def enterEvent(self, event) -> None:  # noqa: ANN001
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: ANN001
        super().leaveEvent(event)
        self.update()

    def edge(self) -> Tuple[str, float, str]:
        """这一格此刻的样子：``(描边的颜色, 多粗, 底色)``。"""
        if self.isChecked():
            return ACCENT, 2.0, PAPER_ON
        if self.underMouse():
            return FIELD_HOVER, 1.0, PAPER
        return FIELD_EDGE, 1.0, PAPER

    def paintEvent(self, event) -> None:  # noqa: ANN001
        edge, width, paper = self.edge()
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(QColor(paper))
        p.setPen(QPen(QColor(edge), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawRoundedRect(box, 12.0, 12.0)
        if self.isChecked():
            # 右上角一枚小勾：屏幕上此刻就是它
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


class _Grid(QWidget):
    """能挑的几只，一只一格：给多宽排一行几格，摆不下换一行，最后一行靠左。"""

    picked = Signal(object)  # 点了哪一格（``_Pick``）

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tiles: List[_Pick] = []
        for character_id, variant_id in choices():
            tile = _Pick(character_id, variant_id, preview(character_id, variant_id), self)
            tile.clicked.connect(lambda _on=False, tile=tile: self.picked.emit(tile))
            self._tiles.append(tile)

    def tiles(self) -> Tuple[_Pick, ...]:
        return tuple(self._tiles)

    def retranslate(self) -> None:
        for tile in self._tiles:
            tile.retranslate()

    def arrange(self, width: int) -> int:
        """按 ``width`` 这么宽摆一遍，返回摆完有多高。"""
        if not self._tiles:
            self.setFixedHeight(0)
            return 0
        # 每格一样宽、一样高，格子才对得齐：按字最宽、最高的那一格来
        tile_w = max(TILE_W, max(tile.text_width() for tile in self._tiles))
        tile_h = max(tile.wanted_height() for tile in self._tiles)
        per_row = max(1, (max(1, width) + TILE_GAP) // (tile_w + TILE_GAP))
        for index, tile in enumerate(self._tiles):
            tile.setFixedSize(tile_w, tile_h)
            tile.move(
                (index % per_row) * (tile_w + TILE_GAP),
                (index // per_row) * (tile_h + TILE_GAP),
            )
        rows = (len(self._tiles) + per_row - 1) // per_row
        height = rows * tile_h + (rows - 1) * TILE_GAP
        self.setFixedHeight(height)
        return height


# ---------------------------------------------------------------- 起名那一页
class _NamePage(QWidget):
    """它此刻的样子、名字框、底下一句话——那句话照框里的名字现算（``line_for``）。"""

    def __init__(self, line_for: Line, initial: str = "", parent=None) -> None:
        super().__init__(parent)
        self._line_for = line_for
        self._pic = QLabel(self)
        self._pic.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._edit = QLineEdit(self)
        self._edit.setFont(ui_font(15))
        self._edit.setMaxLength(NAME_CHARS)
        self._edit.setClearButtonEnabled(True)
        self._edit.setValidator(_NameValidator(self._edit))
        self._echo = QLabel(self)
        self._echo.setObjectName("hint")
        self._echo.setFont(ui_font(12))
        self._echo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._echo.setWordWrap(True)
        for widget in (self._pic, self._echo):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._edit.textChanged.connect(self._refresh_echo)
        self._edit.setText(clean_name(initial))  # 预填它现在叫什么
        self._refresh_echo()

    def set_look(self, character_id: Optional[str], variant_id: Optional[str]) -> None:
        """换成它此刻的样子。"""
        pic = preview(character_id, variant_id, BIG_PIC_W)
        self._pic.setPixmap(pic)
        self._pic.setFixedSize(pic.deviceIndependentSize().toSize())

    def name(self) -> str:
        """框里的名字，规整过。空着就是没起。"""
        return clean_name(self._edit.text())

    def focus_edit(self) -> None:
        self._edit.setFocus()

    def retranslate(self) -> None:
        self._refresh_echo()

    def arrange(self, width: int) -> int:
        inner = max(1, width)
        pic, edit, echo = self._pic, self._edit, self._echo
        w, h = pic.width(), pic.height()
        pic.setGeometry(max(0, (inner - w) // 2), 0, w, h)
        y = h + PAGE_GAP if h else 0
        edit_w = min(EDIT_W, inner)
        edit_h = edit.sizeHint().height()
        edit.setGeometry((inner - edit_w) // 2, y, edit_w, edit_h)
        y += edit_h + PAGE_GAP
        echo_h = _height_of(echo, inner)
        echo.setGeometry(0, y, inner, echo_h)
        self.setFixedHeight(y + echo_h)
        return self.height()

    def _refresh_echo(self, *_args) -> None:
        self._echo.setText(self._line_for(self.name()))


# ---------------------------------------------------------------- 性子那一页
class _TemperRow(QWidget):
    """一根轴一行：一句问话，底下三个选项（偏这头 / 顺其自然 / 偏那头）。

    三个单选钮都归这一行管，只在本行里互斥；默认是「顺其自然」——什么都不改。
    """

    def __init__(self, axis: str, parent=None) -> None:
        super().__init__(parent)
        self.axis = axis
        self._ask = QLabel(self)
        self._ask.setFont(ui_font(13))
        self._ask.setWordWrap(True)
        self._ask.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._plus = QRadioButton(self)
        self._even = QRadioButton(self)
        self._minus = QRadioButton(self)
        for radio in self.radios():
            radio.setFont(ui_font(13))
        self._even.setChecked(True)
        self.retranslate()

    def radios(self) -> Tuple[QRadioButton, ...]:
        return (self._plus, self._even, self._minus)

    def pick(self) -> int:
        """挑了哪一头：1 是正的那头，-1 是反的那头，0 是顺其自然。"""
        if self._plus.isChecked():
            return 1
        if self._minus.isChecked():
            return -1
        return 0

    def retranslate(self) -> None:
        lang = i18n.language()
        plus, minus = describe(self.axis, True, lang), describe(self.axis, False, lang)
        if lang.startswith("en"):
            plus, minus = plus.lower(), minus.lower()
        self._ask.setText(i18n.tr(f"adopt_row_{self.axis}"))
        self._plus.setText(i18n.tr("adopt_opt_more", trait=plus))
        self._even.setText(i18n.tr("adopt_opt_even"))
        self._minus.setText(i18n.tr("adopt_opt_more", trait=minus))

    def arrange(self, width: int) -> int:
        inner = max(1, width)
        y = _height_of(self._ask, inner)
        self._ask.setGeometry(0, 0, inner, y)
        y += ASK_GAP
        radios = self.radios()
        height = max(radio.sizeHint().height() for radio in radios)
        x = 0
        for radio in radios:
            w = radio.sizeHint().width()
            if x and x + w > inner:  # 摆不下了换一行
                x, y = 0, y + height + ASK_GAP
            radio.setGeometry(x, y, w, height)
            x += w + OPT_GAP
        y += height
        self.setFixedHeight(y)
        return y


class _TemperPage(QWidget):
    """三根轴各一行。只管摆和转达，挑了什么由窗口来取（``picks``）。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows = [_TemperRow(axis, self) for axis in AXES]

    def rows(self) -> Tuple[_TemperRow, ...]:
        return tuple(self._rows)

    def picks(self) -> Dict[str, int]:
        """``{轴: 1 或 -1}``，只留挑了的；都是「顺其自然」就是空的。"""
        picked: Dict[str, int] = {}
        for row in self._rows:
            side = row.pick()
            if side:
                picked[row.axis] = side
        return picked

    def retranslate(self) -> None:
        for row in self._rows:
            row.retranslate()

    def arrange(self, width: int) -> int:
        """一行挨一行从上往下摆，返回摆完有多高。"""
        inner = max(1, width)
        y = 0
        for row in self._rows:
            if y:
                y += ROW_GAP
            height = row.arrange(inner)
            row.setGeometry(0, y, inner, height)
            y += height
        self.setFixedHeight(y)
        return y


# ---------------------------------------------------------------- 摆内容的那块
class _Stage(QScrollArea):
    """摆内容的那块：一次只摆一页，内容比它矮就上下居中，比它高就在里头滚动。"""

    relaid = Signal()  # 这块自己变了大小（出了滚动条会变窄）：内容得按新宽度重排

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
        self._box.addStretch(1)  # 内容比这块矮：上下各留一样多的空白
        self._box.addStretch(1)
        self.setWidget(self._holder)
        self._pages: List[QWidget] = []
        self._sized = False  # 头一回 resizeEvent 之前 viewport 还没量过，先按默认宽度排
        # 「等这一轮事件处理完再重排」的活儿交给挂在自己身上的定时器：自己没了它也跟着没了
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.timeout.connect(self.relaid)
        self.viewport().installEventFilter(self)

    def width_now(self) -> int:
        """内容此刻有多宽可用。还没摆过就按窗口默认宽度算。"""
        return self.viewport().width() if self._sized else CARD_W - MARGIN * 2

    def add(self, page: QWidget) -> None:
        """添一页，排在上一次添的那页后面。新添的先藏着，换页见 ``show_only``。"""
        self._box.insertWidget(self._box.count() - 1, page)
        self._pages.append(page)
        page.hide()
        self.settle()

    def show_only(self, page: QWidget) -> None:
        """只摆这一页，别的几页先收着（还在，换回来不用重建）。"""
        for other in self._pages:
            other.setVisible(other is page)
        self.settle()

    def settle(self) -> None:
        """窗口还藏着的时候，布局要等下一轮事件才轮到它：这儿直接摆到位，截图才画得全。"""
        if not self._holder.isVisible():
            self._box.activate()

    def sync_bars(self) -> None:
        """内容刚换过高矮、窗口自己没动的时候，滚动条未必自己跟着想：这儿提醒它一句。"""
        if self._sized:
            QApplication.sendEvent(self, QEvent(QEvent.Type.LayoutRequest))

    def resizeEvent(self, event) -> None:  # noqa: ANN001
        super().resizeEvent(event)
        self._sized = True
        self._later.start(0)

    def eventFilter(self, watched, event) -> bool:  # noqa: ANN001
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            # 出了滚动条 viewport 会变窄：等这一轮事件处理完再按新宽度排
            self._later.start(0)
        return super().eventFilter(watched, event)


# ---------------------------------------------------------------- 窗口
class _Card(QDialog):
    """领养、改名两个小窗共用的架子：标题、右上角一枚按钮、一句说明、中间的内容
    （比屏幕高就在里头滚动）、底下一排按钮（最左边是窗口底下那句话）。

    大小自己算，不问窗口自己的 ``sizeHint()``（开着的时候布局缓存的尺寸会慢一拍）：
    内容多高窗口就多高，不超过屏幕。第一次摆出来的时候挪到桌宠旁边。
    """

    def __init__(
        self, *, title_key: str, top_key: str, anchor: Optional[Anchor] = None, parent=None
    ):
        super().__init__(parent)
        self._title_key = title_key
        self._top_key = top_key
        self._anchor = anchor
        self._settle = QTimer(self)  # 等这一轮换字号、样式换完，再按新字的高度收窗口
        self._settle.setSingleShot(True)
        self._settle.timeout.connect(self._relayout)
        self._shown = False
        self._max_h = 0  # 屏幕给的最大高度（fit_screen 量的），0 = 还没量
        self._content_h = 0  # 上一回排出来内容有多高
        self.setFont(ui_font(13))
        set_scaled_style(self, STYLE)

        self._title = QLabel()
        self._title.setFont(ui_font(18, bold=True))
        self._top = QPushButton()
        self._top.clicked.connect(self._top_clicked)
        self._intro = QLabel()
        self._intro.setObjectName("hint")
        self._intro.setWordWrap(True)
        self._stage = _Stage()
        self._stage.relaid.connect(self._relayout)
        self._status = QLabel()
        self._status.setObjectName("hint")
        self._status.setWordWrap(True)
        self._foot = QHBoxLayout()
        self._foot.setSpacing(FOOT_GAP)
        self._foot.addWidget(self._status, 1)

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN - 2, MARGIN, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(HEAD_GAP)
        head.addWidget(self._title, 1)
        head.addWidget(self._top)
        root.addLayout(head)
        root.addWidget(self._intro)
        root.addWidget(self._stage, 1)
        root.addLayout(self._foot)

        self._build()  # 子类：内容放进 stage，按钮放进 foot
        self.retranslate()
        self._relayout()
        self.resize(CARD_W, max(MIN_H, self._wanted_height()))

    # ------------------------------------------------------------ 子类要给的
    def _build(self) -> None:
        raise NotImplementedError

    def _top_clicked(self) -> None:
        raise NotImplementedError

    def content_height(self, width: int) -> int:
        """把各页按 ``width`` 这么宽重排一遍，返回最高的那一页有多高。"""
        raise NotImplementedError

    def retranslate_content(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------ 文案
    def retranslate(self) -> None:
        """界面语言变了：把文案重放一遍（内容和底下的按钮由子类重说）。"""
        title = i18n.tr(self._title_key)
        self._title.setText(title)
        self.setWindowTitle(title)
        self._top.setText(i18n.tr(self._top_key))
        self.retranslate_content()
        self._relayout()

    # ------------------------------------------------------------ 出错时
    def _fail(self) -> None:
        self._say(i18n.tr("wardrobe_failed"), error=True)

    def _say(self, text: str, error: bool = False) -> None:
        """窗口底下那一句：出错是暗红，提示是暖灰；空字就收走。"""
        self._status.setObjectName("error" if error else "hint")
        self._status.setText(text)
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

    @staticmethod
    def _pair(value) -> Tuple[str, str]:
        """回调给的 (角色, 形态) 规整成两个字符串；给得不像就当没给。"""
        try:
            return (str(value[0] or ""), str(value[1] or ""))
        except (TypeError, IndexError, KeyError):
            log.warning("回调给的不是 (角色, 形态)")
            return ("", "")

    # ------------------------------------------------------------ 大小
    def _relayout(self) -> None:
        """按内容区现在的宽度把各页重排一遍，再把窗口收到刚好装下。"""
        self._content_h = self.content_height(self._stage.width_now())
        self._stage.settle()
        self._stage.sync_bars()
        self._fit()
        # 按钮的字刚换过长短（「下一步」→「就是它了」）：不等下一轮事件，这会儿就摆好，
        # 紧接着截图也不会截掉半个字
        self.layout().activate()

    def _wanted_height(self) -> int:
        """刚好装下内容要多高（按窗口现在的宽度算）。照摆法自己加：标题一行、说明、
        内容、底下一排。"""
        root = self.layout()
        left, top, right, bottom = root.getContentsMargins()
        width = (self.width() if self._shown else CARD_W) - left - right
        top_size = self._top.sizeHint()
        height = top + bottom
        height += max(
            top_size.height(), _height_of(self._title, width - top_size.width() - HEAD_GAP)
        )
        height += root.spacing() + self._intro_height(width)
        height += root.spacing() + self._content_h
        height += root.spacing() + self._foot_height(width)
        return max(1, height)

    def _intro_height(self, width: int) -> int:
        """标题底下那句说明要多高。分了好几页的窗口取最高的那句，翻页时窗口不跳。"""
        return _height_of(self._intro, width)

    def _foot_height(self, width: int) -> int:
        """底下一排多高：按钮那么高，底下那句话折起行来就更高。"""
        taken, tallest = 0, 0
        for index in range(1, self._foot.count()):  # 0 是底下那句话，别的都是按钮
            item = self._foot.itemAt(index)
            if item is None or item.isEmpty():
                continue
            size = item.sizeHint()
            taken += size.width() + FOOT_GAP
            tallest = max(tallest, size.height())
        return max(tallest, _height_of(self._status, width - taken))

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
        """
        frame = _frame(self)
        self._max_h = max(MIN_H, rect.height() - frame.top() - frame.bottom())
        self.resize(
            max(MIN_W, min(self.width(), rect.width() - frame.left() - frame.right())),
            max(MIN_H, min(self._wanted_height(), self._max_h)),
        )
        box = self.frameGeometry()
        self.move(
            rect.left() + max(0, min(box.x() - rect.left(), rect.width() - box.width())),
            rect.top() + max(0, min(box.y() - rect.top(), rect.height() - box.height())),
        )

    def _room(self) -> Tuple[Optional[QRect], Optional[QRect]]:
        """问桌宠的窗口在哪、它在哪块屏幕上。没给这个回调、或者问不出来，就都是 None。"""
        if self._anchor is None:
            return None, None
        try:
            near, room = self._anchor()
        except Exception:  # noqa: BLE001 - 回调是别人给的
            log.exception("问桌宠在哪儿出错")
            return None, None
        return (
            near if isinstance(near, QRect) else None,
            room if isinstance(room, QRect) else None,
        )

    def _place(self, near: Optional[QRect], room: QRect) -> None:
        """挪到桌宠的窗口旁边：先放左边、底边对齐，左边放不下放右边；再夹回屏幕里。"""
        box = self.frameGeometry()
        width, height = box.width(), box.height()
        if near is not None and not near.isEmpty():
            x = near.left() - NEAR_GAP - width
            if x < room.left():
                x = near.right() + 1 + NEAR_GAP
            y = near.bottom() + 1 - height
        else:
            x, y = room.center().x() - width // 2, room.center().y() - height // 2
        self.move(
            room.left() + max(0, min(x - room.left(), room.width() - width)),
            room.top() + max(0, min(y - room.top(), room.height() - height)),
        )

    def changeEvent(self, event) -> None:  # noqa: ANN001
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            # 换字号是一层层往下换的：等这一轮换完，再按新字的高度收窗口
            timer = getattr(self, "_settle", None)
            if timer is not None:
                timer.start(0)

    def showEvent(self, event) -> None:  # noqa: ANN001
        if not self._shown:  # 第一次出来：按现在的宽度排好，挪到桌宠旁边
            self._shown = True
            self._relayout()
            near, room = self._room()
            screen = screen_of(self)
            if room is None and screen is not None:
                room = screen.availableGeometry()
            if room is not None:
                self.fit_screen(room)
                self._place(near, room)
        else:  # 关着的时候内容可能变了：按现在的内容重新收一次
            self._fit()
        super().showEvent(event)


# ---------------------------------------------------------------- 领养
HINTS = ("adopt_pick_hint", "adopt_name_hint", "adopt_temper_hint")  # 三页各一句说明


class AdoptionDialog(_Card):
    """领养的小窗（非模态）。三页：挑一只 → 起个名 → 它刚来时的性子。

    ``pick`` 是「换成这一只」的回调，返回成没成；``look()`` 读它现在是谁
    ``(角色 id, 形态 id)``。点格子就换，起了名、挑了性子都先只记在窗口上，按「就是它了」
    或者「先这样」收尾时由调用方来取（``name()``、``picks()``）。回调出了错只记日志、
    在窗口底下说一句，窗口照常开着。
    """

    def __init__(
        self,
        *,
        pick: Pick,
        look: Look,
        anchor: Optional[Anchor] = None,
        parent=None,
    ) -> None:
        self._pick = pick
        self._look = look
        self._look_now: Tuple[str, str] = ("", "")
        self._page = 0
        super().__init__(
            title_key="adopt_title", top_key="adopt_skip", anchor=anchor, parent=parent
        )
        self.refresh()

    def _build(self) -> None:
        self._grid = _Grid()
        self._grid.picked.connect(self._on_pick)
        self._name = _NamePage(self._line_for)
        self._temper = _TemperPage()
        self._pages = (self._grid, self._name, self._temper)
        for page in self._pages:
            self._stage.add(page)
        self._back = QPushButton()
        self._back.clicked.connect(self.back)
        self._next = QPushButton()
        self._next.clicked.connect(self.next)
        self._next.setDefault(True)  # 名字框里按回车也是「下一步」
        self._foot.addWidget(self._back)
        self._foot.addWidget(self._next)
        # 一把只量、不摆出来的尺子：量另外两页的说明有多高（字和说明那行是同一套）
        self._ruler = QLabel(self)
        self._ruler.setWordWrap(True)
        self._ruler.hide()

    def _intro_height(self, width: int) -> int:
        height = 0
        for key in HINTS:  # 三页的说明取最高的：翻页的时候窗口不跳
            self._ruler.setText(i18n.tr(key))
            height = max(height, _height_of(self._ruler, width))
        return height

    # ------------------------------------------------------------ 内容
    def refresh(self) -> None:
        """它现在是谁重新读一遍：勾上那一格，起名那一页的大图跟着换。"""
        self._look_now = self._pair(self._read(self._look, self._look_now, "看它现在是谁"))
        for tile in self._grid.tiles():
            was = tile.blockSignals(True)
            try:
                tile.setChecked((tile.character_id, tile.variant_id) == self._look_now)
            finally:
                tile.blockSignals(was)
        self._name.set_look(*self._look_now)

    def _on_pick(self, tile) -> None:  # noqa: ANN001 - 格子（``_Pick``）
        if (tile.character_id, tile.variant_id) == self._look_now:
            self.refresh()  # 点的就是屏幕上这一只：把勾补回去
            return
        try:
            ok = bool(self._pick(tile.character_id, tile.variant_id))
        except Exception:  # noqa: BLE001 - 回调是别人给的，出错也不能把窗口带崩
            log.exception("领养时换角色出错")
            self._fail()
            self.refresh()
            return
        if not ok:
            log.warning("领养时换角色 %s/%s 没成", tile.character_id, tile.variant_id)
            self._fail()
        elif self._status.objectName() == "error":
            self._say("")  # 上一回没换成：这回换上了，底下那句收走
        self.refresh()

    def tiles(self) -> Tuple[_Pick, ...]:
        return self._grid.tiles()

    def page(self) -> int:
        """停在第几页（0 起数）。"""
        return self._page

    def name(self) -> str:
        """名字框里的名字，规整过。空着就是没起。"""
        return self._name.name()

    def picks(self) -> Dict[str, int]:
        """挑了的性子：``{轴: 1 或 -1}``，没挑的轴不写。"""
        return self._temper.picks()

    # ------------------------------------------------------------ 翻页
    def show_page(self, index: int) -> None:
        self._page = max(0, min(int(index), len(self._pages) - 1))
        last = self._page == len(self._pages) - 1
        self._stage.show_only(self._pages[self._page])
        self._intro.setText(i18n.tr(HINTS[self._page]))
        self._back.setVisible(self._page > 0)
        self._next.setText(i18n.tr("adopt_finish" if last else "adopt_next"))
        if self._page == 1:
            self._name.focus_edit()
        self._relayout()

    def next(self) -> None:
        """下一步；最后一页上就是「就是它了」。"""
        if self._page >= len(self._pages) - 1:
            self.accept()
        else:
            self.show_page(self._page + 1)

    def back(self) -> None:
        self.show_page(self._page - 1)

    def skip(self) -> None:
        """先这样：起了的名、挑了的性子照样算，只是不再往下走。"""
        self.reject()

    def _top_clicked(self) -> None:
        self.skip()

    def content_height(self, width: int) -> int:
        # 三页取最高：翻页的时候窗口不跳；矮的那几页上下居中
        return max(
            self._grid.arrange(width), self._name.arrange(width), self._temper.arrange(width)
        )

    def retranslate_content(self) -> None:
        self._grid.retranslate()
        self._name.retranslate()
        self._temper.retranslate()
        self._back.setText(i18n.tr("adopt_back"))
        self.show_page(self._page)

    def _line_for(self, name: str) -> str:
        line = i18n.tr("adopt_line_named", name=name) if name else i18n.tr("adopt_line_unnamed")
        return i18n.tr("adopt_name_preview", line=line)


# ---------------------------------------------------------------- 改名
class RenameDialog(_Card):
    """改名的小窗（非模态）：一张大图、名字框（预填它现在叫什么）、底下一句话。

    「就叫这个」是 ``accept()``，清空了名字就是不带名字（它还按形态叫）。
    """

    def __init__(
        self,
        *,
        name: str,
        look: Look,
        anchor: Optional[Anchor] = None,
        parent=None,
    ) -> None:
        self._initial = clean_name(name)
        self._look = look
        super().__init__(
            title_key="rename_title", top_key="companion_card_close", anchor=anchor, parent=parent
        )
        self.refresh()

    def _build(self) -> None:
        self._page = _NamePage(self._line_for, initial=self._initial)
        self._stage.add(self._page)
        self._cancel = QPushButton()
        self._cancel.clicked.connect(self.reject)
        self._ok = QPushButton()
        self._ok.clicked.connect(self.accept)
        self._ok.setDefault(True)  # 名字框里按回车就是「就叫这个」
        self._foot.addWidget(self._cancel)
        self._foot.addWidget(self._ok)

    def refresh(self) -> None:
        self._page.set_look(*self._pair(self._read(self._look, ("", ""), "看它现在是谁")))

    def name(self) -> str:
        """名字框里的名字，规整过。空着就是不带名字。"""
        return self._page.name()

    def _top_clicked(self) -> None:
        self.close()

    def content_height(self, width: int) -> int:
        return self._page.arrange(width)

    def retranslate_content(self) -> None:
        self._page.retranslate()
        self._stage.show_only(self._page)
        self._intro.setText(i18n.tr("rename_intro", variant=self._variant_text()))
        self._cancel.setText(i18n.tr("cancel"))
        self._ok.setText(i18n.tr("rename_ok"))

    def _variant_text(self) -> str:
        """它这个形态叫什么（跟着界面语言）。"""
        character_id, variant_id = self._pair(self._read(self._look, ("", ""), "看它现在是谁"))
        return get_character(character_id).variant(variant_id).display(i18n.language())

    def _line_for(self, name: str) -> str:
        if name:
            return i18n.tr("adopt_line_renamed", name=name)
        return i18n.tr("adopt_line_cleared", variant=self._variant_text())


__all__ = ["AdoptionDialog", "RenameDialog", "NAME_UNITS", "clean_name", "name_units"]
