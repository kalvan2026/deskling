"""心意卡：它写给你的一张小卡片（比如情人节那张），可以存成本地图片。

卡上的字在 behavior/cards.py 里就写好了（``NoteCard``，已经是界面那种语言），
这里只管排版：一张暖白的纸，标题、「给谁」、正文几行、收尾那句，右下角一枚
小爪印和落款。纸上的每一行都从本地记录里来，这里不添一个字。

存图片是用户自己点的那一下——不联网，不自动发到哪里去。
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QMargins, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from deskling.behavior.cards import NoteCard
from deskling.core import i18n
from deskling.ui.fonts import set_scaled_style, ui_font
from deskling.ui.screens import screen_of

NOTE_W = 460  # 卡片的宽（逻辑像素）。实际按 2 倍画，存出来的图也是 2 倍，发出去才清楚
NOTE_SCALE = 2
PAD = 10  # 四周留的透明边，贴纸的样子
SIDE = 48  # 文字离纸左右两边的距离
PAW = 26.0  # 爪印的大小
STAGGER = (0.0, 14.0, 5.0, 9.0, 3.0)  # 正文每行往右错开一点，像手写的；别做过头

SURFACE_CSS = "QDialog { background-color: #fbf6f0; }"  # 窗口的底（colors.surface）
STATUS_CSS = "color: #9a9188; font-size: 12px;"  # 状态条的小字（设置窗口的说明灰）
STATUS_FAIL_CSS = "color: #b4433a; font-size: 12px;"  # 没存下来的时候换成警示红
PAPER = QColor(255, 253, 248)  # 纸白（colors.neutral）
BORDER = QColor(90, 70, 58)  # 暖褐描边（colors.primary）
RULE = QColor(233, 216, 195)  # 纸边内侧那圈细线（选项药丸的描边色）
INK = QColor(70, 58, 52)  # 正文
HINT = QColor(154, 145, 136)  # 「给谁」和落款的小字
STAMP = QColor(90, 70, 58, 150)  # 爪印：像盖上去的章，不到全黑

# 折行时的避头尾：这些落在行首不好看
_NO_START = "，。、；：！？）》」』…—"
# 这些留在行尾不好看
_NO_END = "（《「『"


# ---------------------------------------------------------------- 字
def _rows(card: NoteCard) -> List[Tuple[str, str]]:
    """纸上每一行是哪一种：(种类, 字)。种类是 to / line / closing。空的不列。"""
    rows: List[Tuple[str, str]] = []
    to = str(card.to or "").strip()
    if to:
        rows.append(("to", i18n.tr("note_card_to", to=to)))
    rows.extend(("line", str(line).strip()) for line in (card.lines or ()) if str(line).strip())
    closing = str(card.closing or "").strip()
    if closing:
        rows.append(("closing", closing))
    return rows


def card_text(card: NoteCard) -> Tuple[str, List[str], str]:
    """卡片上的字：(标题, 从「给谁」到收尾的每一行, 落款)。没写给谁，就没有「给」那一行。"""
    title = str(card.title or "").strip()
    sign = str(card.sign or "").strip()
    return title, [text for _kind, text in _rows(card)], sign


def full_text(card: NoteCard) -> str:
    """卡上全部的字，一行一句（给读屏软件听，测试也拿它对）。"""
    title, lines, sign = card_text(card)
    return "\n".join([part for part in (title, *lines, sign) if part])


def _font(size: int, bold: bool = False, italic: bool = False) -> QFont:
    font = ui_font(size, bold=bold)
    font.setItalic(italic)
    return font


def wrap(text: str, metrics: QFontMetricsF, width: float) -> List[str]:
    """把一行字折成几行，每行不超过 ``width``。中文按字断，英文在空格处断。

    逗号、句号这些不掉到行首：宁可让它挂在行尾多出来一点。开括号不留在行尾。
    """
    text = " ".join(str(text or "").split())
    lines: List[str] = []
    current = ""
    for ch in text:
        if not current:
            current = ch
            continue
        if metrics.horizontalAdvance(current + ch) <= width:
            current += ch
            continue
        if ch in _NO_START:
            current += ch
            lines.append(current)
            current = ""
            continue
        cut = current.rfind(" ")
        if cut > len(current) // 2:  # 英文：在靠后的那个空格处断开
            lines.append(current[:cut].rstrip())
            current = current[cut + 1 :] + ch
            continue
        carry = current[-1] if current[-1] in _NO_END else ""
        lines.append(current[: len(current) - len(carry)])
        current = carry + ch
    if current:
        lines.append(current)
    return lines


# ---------------------------------------------------------------- 爪印
_paw_cache: Dict[str, QPainterPath] = {}


def paw_path(kind: str = "cat") -> QPainterPath:
    """一枚脚印的轮廓，大小是 1（用的时候按需要放大）。

    猫是一块掌垫加四根脚趾；鸟（鸭鸭、企鹅）是三根往前岔开的脚趾带一根后趾。
    几块并成一条轮廓再填色，半透明的时候重叠处才不会颜色更深。
    """
    kind = "bird" if str(kind) == "bird" else "cat"
    path = _paw_cache.get(kind)
    if path is not None:
        return path

    def oval(cx: float, cy: float, rx: float, ry: float) -> QPainterPath:
        out = QPainterPath()
        out.addEllipse(QRectF(cx - rx, cy - ry, rx * 2.0, ry * 2.0))
        return out

    def capsule(x0: float, y0: float, x1: float, y1: float, width: float) -> QPainterPath:
        line = QPainterPath()
        line.moveTo(x0, y0)
        line.lineTo(x1, y1)
        stroker = QPainterPathStroker()
        stroker.setWidth(width)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        return stroker.createStroke(line)

    parts: List[QPainterPath] = []
    if kind == "cat":
        parts.append(oval(0.0, 0.14, 0.27, 0.22))  # 掌垫
        for degrees in (-62.0, -22.0, 22.0, 62.0):  # 四根脚趾排成一道弧
            angle = math.radians(degrees)
            reach = 0.36
            parts.append(oval(math.sin(angle) * reach, 0.1 - math.cos(angle) * reach, 0.115, 0.14))
    else:
        base_x, base_y = 0.0, 0.24
        for degrees in (-40.0, 0.0, 40.0):  # 三根脚趾往前岔开
            angle = math.radians(degrees)
            parts.append(
                capsule(
                    base_x,
                    base_y,
                    math.sin(angle) * 0.62,
                    base_y - math.cos(angle) * 0.62,
                    0.1,
                )
            )
        parts.append(capsule(base_x, base_y, 0.1, 0.5, 0.09))  # 后趾
    path = QPainterPath(parts[0])
    for part in parts[1:]:
        path = path.united(part)
    _paw_cache[kind] = path
    return path


def draw_paw(
    p: QPainter, x: float, y: float, size: float, *, kind: str = "cat", color: QColor = STAMP
) -> None:
    """在 (x, y)（脚印的中心）盖一枚爪印，略略歪一点，像随手按上去的。"""
    p.save()
    p.translate(QPointF(float(x), float(y)))
    p.rotate(-18.0)
    p.scale(size, size)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawPath(paw_path(kind))
    p.restore()


# ---------------------------------------------------------------- 画卡片
class _Block:
    """纸上一段字：折好的几行、字体、颜色、从哪开始画、行距。"""

    __slots__ = ("lines", "font", "color", "x", "y", "step")

    def __init__(
        self, lines: List[str], font: QFont, color: QColor, x: float, y: float, step: float
    ) -> None:
        self.lines, self.font, self.color = lines, font, color
        self.x, self.y, self.step = x, y, step

    @property
    def height(self) -> float:
        return len(self.lines) * self.step


class _Layout:
    """算好的版面：几段字、爪印盖在哪、纸要多高。"""

    __slots__ = ("blocks", "paw", "height")

    def __init__(self, blocks: List[_Block], paw: Optional[Tuple[float, float]], height: float):
        self.blocks, self.paw, self.height = blocks, paw, height


def layout_card(card: NoteCard) -> _Layout:
    """算出每段字摆在哪、纸要多高。一行放不下的字折行，纸就长高一点。"""
    x0 = float(PAD + SIDE)
    width = NOTE_W - x0 * 2
    y = float(PAD + 30)
    blocks: List[_Block] = []

    title, _lines, sign = card_text(card)
    font = _font(18, bold=True)
    metrics = QFontMetricsF(font)
    block = _Block([title] if title else [], font, BORDER, x0, y, metrics.height())
    blocks.append(block)
    y += block.height + (8.0 if title else 0.0)

    index = 0
    for kind, text in _rows(card):
        if kind == "to":
            font, color, shift, loose, gap = _font(13), HINT, 0.0, 4.0, 16.0
        elif kind == "closing":
            font, color, shift, loose, gap = _font(14), INK, 0.0, 6.0, 0.0
            y += 14.0  # 收尾那句和正文隔开一点
        else:
            font, color = _font(15, italic=True), INK
            shift, loose, gap = STAGGER[index % len(STAGGER)], 9.0, 10.0
            index += 1
        metrics = QFontMetricsF(font)
        block = _Block(
            wrap(text, metrics, width - shift), font, color, x0 + shift, y, metrics.height() + loose
        )
        blocks.append(block)
        y += block.height + gap

    # 右下角：落款靠右，爪印盖在落款左边；没有落款就只盖章
    y += 18.0
    font = _font(13, italic=True)
    metrics = QFontMetricsF(font)
    right = NOTE_W - PAD - SIDE
    paw_x = right - PAW / 2.0
    if sign:
        sign_width = metrics.horizontalAdvance(sign)
        blocks.append(_Block([sign], font, HINT, right - sign_width, y, metrics.height()))
        paw_x = right - sign_width - 12.0 - PAW / 2.0
    row = max(metrics.height(), PAW)
    paw_point = (paw_x, y + row / 2.0)
    y += row + PAD + 26.0
    return _Layout(blocks, paw_point, math.ceil(y))


def render_note_card(card: NoteCard, *, paw: str = "cat") -> QPixmap:
    """画一张心意卡。宽 NOTE_W，高按字数现算；位图是 2 倍，devicePixelRatio 记着 2。"""
    layout = layout_card(card)
    pixmap = QPixmap(NOTE_W * NOTE_SCALE, int(layout.height) * NOTE_SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.scale(NOTE_SCALE, NOTE_SCALE)

    # 纸：暖白的圆角纸片，一圈暖褐描边（和陪伴卡一张样子），里面再套一圈细线
    p.setPen(
        QPen(BORDER, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    )
    p.setBrush(PAPER)
    p.drawRoundedRect(QRectF(PAD, PAD, NOTE_W - PAD * 2, layout.height - PAD * 2), 16, 16)
    p.setPen(QPen(RULE, 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    inset = PAD + 7
    p.drawRoundedRect(QRectF(inset, inset, NOTE_W - inset * 2, layout.height - inset * 2), 11, 11)

    for block in layout.blocks:
        if not block.lines:
            continue
        p.setFont(block.font)
        p.setPen(block.color)
        ascent = QFontMetricsF(block.font).ascent()
        for i, line in enumerate(block.lines):
            p.drawText(QPointF(block.x, block.y + i * block.step + ascent), line)
    if layout.paw is not None:
        draw_paw(p, layout.paw[0], layout.paw[1], PAW, kind=paw)
    p.end()
    pixmap.setDevicePixelRatio(NOTE_SCALE)
    return pixmap


def save_note_card(target, card: NoteCard, *, paw: str = "cat") -> bool:
    """把心意卡存成 PNG。存的是 2 倍的原图，发出去才清楚。"""
    target = Path(target)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(render_note_card(card, paw=paw))
        pixmap.setDevicePixelRatio(1.0)
        return bool(pixmap.save(str(target), "PNG"))
    except OSError:
        return False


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


class NoteCardDialog(QDialog):
    """心意卡的小窗：卡片 + 「存成图片」「收好」。非模态，开着也不挡着跟桌宠玩。

    ``card`` 是写好的那张卡（``NoteCard``）；``paw`` 是左下角那枚脚印的样子，
    猫是 "cat"，鸭鸭和企鹅用 "bird"（三根脚趾）。屏幕小的时候卡片在里头滚动，
    窗口本身不出屏幕。
    """

    def __init__(
        self,
        card: NoteCard,
        *,
        parent=None,
        save_dir=None,
        paw: str = "cat",
    ) -> None:
        super().__init__(parent)
        self._card = card
        self._paw = paw
        self._save_dir = Path(save_dir) if save_dir else None
        self._shown = False
        self._limit: Optional[QRect] = None  # 上一次 fit_screen 拿到的屏幕范围
        self._card_size = QSize(NOTE_W, 0)  # 卡片的逻辑尺寸；画完才知道多高
        # 文案登记表：换界面语言时重放一遍（和陪伴卡同一个办法）
        self._tr: List[Tuple[object, str, dict]] = []
        self.setFont(ui_font(13))
        self.setStyleSheet(SURFACE_CSS)

        self._picture = QLabel()
        self._picture.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._scroll = QScrollArea()
        self._scroll.setWidget(self._picture)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )

        self._save = QPushButton()
        self._save.clicked.connect(self.save_image)
        self._copy = QPushButton()
        self._copy.clicked.connect(self.copy_draft)
        if not str(card.draft or "").strip():  # 没有草稿的卡没有「复制」这个动作
            self._copy.hide()
        self._keep = QPushButton()
        self._keep.clicked.connect(self.close)
        self._status = QLabel("")
        set_scaled_style(self._status, STATUS_CSS)
        self._status.setWordWrap(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 14)
        root.setSpacing(10)
        root.addWidget(self._scroll)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._status, 1)
        row.addWidget(self._copy)
        row.addWidget(self._save)
        row.addWidget(self._keep)
        root.addLayout(row)
        self.retranslate()

    # ------------------------------------------------------------ 文案
    def _put(self, setter, key: str, **kw) -> None:
        setter(i18n.tr(key, **kw))
        self._tr.append((setter, key, kw))

    def retranslate(self) -> None:
        """界面语言变了：把登记过的文案重放一遍。

        「给谁」那一行是界面词条，纸要重画；卡片本身的字在 ``NoteCard`` 里，
        要换语言得换一张卡（重新构造这个窗口）。
        """
        self._tr.clear()
        self._put(self.setWindowTitle, "note_card_title")
        self._put(self._save.setText, "note_card_save")
        self._put(self._copy.setText, "note_card_copy")
        self._put(self._keep.setText, "note_card_keep")
        self._put(self._picture.setAccessibleName, "note_card_title")
        self._picture.setAccessibleDescription(full_text(self._card))  # 「给谁」跟着语言换
        self._status.setText("")
        set_scaled_style(self._status, STATUS_CSS)
        self._show_card()

    def _show_card(self) -> None:
        """把纸重画一遍摆出来。之前因为屏幕小限过高的，照旧限着。"""
        pixmap = render_note_card(self._card, paw=self._paw)
        # 逻辑像素：位图是 2 倍，QPixmap.size() 给的是像素，要除回去
        self._card_size = QSize(
            int(round(pixmap.width() / NOTE_SCALE)), int(round(pixmap.height() / NOTE_SCALE))
        )
        self._picture.setPixmap(pixmap)
        self._picture.setFixedSize(self._card_size)
        if self._limit is None:
            self._scroll.setFixedSize(self._card_size)
            self.adjustSize()
        else:
            self.fit_screen(self._limit)

    # ------------------------------------------------------------ 卡片
    def full_text(self) -> str:
        """卡上全部的字，一行一句。"""
        return full_text(self._card)

    def card_size(self) -> QRect:
        """卡片在窗口里占的位置（窗口坐标）。"""
        return self._scroll.frameGeometry()

    # ------------------------------------------------------------ 屏幕
    def fit_screen(self, rect: QRect) -> None:
        """屏幕小就限高限宽（卡片改成在里头滚动），并把窗口挪回 ``rect`` 里面。

        量和挪的都是连窗口边框一起的尺寸（标题栏也占地方；``move`` 挪的是边框的左上角）。
        窗口还没摆过位置（刚构造出来、没 show 过也没 move 过）就只管大小，
        位置照旧交给系统，免得每次都跳到屏幕左上角。
        """
        self._limit = QRect(rect)
        width, height = self._card_size.width(), self._card_size.height()
        self._scroll.setFixedSize(width, height)
        extra_w = self.sizeHint().width() - width  # 卡片以外窗口自己还占多少
        extra_h = self.sizeHint().height() - height
        frame = _frame(self)
        self._scroll.setFixedSize(
            max(120, min(width, rect.width() - frame.left() - frame.right() - extra_w)),
            max(120, min(height, rect.height() - frame.top() - frame.bottom() - extra_h)),
        )
        self.adjustSize()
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

    # ------------------------------------------------------------ 存图
    def copy_draft(self) -> None:
        """把替你起草的那句话复制进剪贴板，拿去就能发。只复制草稿那一句，
        不带卡上的别的字；没有草稿的卡没有这个按钮。"""
        QApplication.clipboard().setText(str(self._card.draft or ""))
        set_scaled_style(self._status, STATUS_CSS)
        self._status.setText(i18n.tr("note_card_copied"))

    def save_image(self, target: Optional[Path] = None) -> Optional[Path]:
        """存成图片。没给路径就弹一个「另存为」。返回存到了哪，没存返回 None。"""
        if target is None:
            start = self._save_dir or Path.home()
            chosen, _filter = QFileDialog.getSaveFileName(
                self,
                i18n.tr("note_card_save"),
                str(start / "deskling-note.png"),
                "PNG (*.png)",
            )
            if not chosen:
                return None
            target = Path(chosen)
        if save_note_card(target, self._card, paw=self._paw):
            set_scaled_style(self._status, STATUS_CSS)
            self._status.setText(i18n.tr("companion_card_saved", path=str(target)))
            return Path(target)
        set_scaled_style(self._status, STATUS_FAIL_CSS)
        self._status.setText(i18n.tr("companion_card_save_failed", path=str(target)))
        return None
