"""「它眼里的你」：热力图、两条曲线和几句画像文字，摆在一页里。

图的原料是 behavior/portrait.py 现算的（不新采集）。图表自己拿 QPainter 画，
不引第三方：颜色是写死的一小套色阶，窗口底色也是固定的浅色——系统换深浅外观，
这页看得清的样子不变。图画的是描述，不评价：没有排名、没有百分比、没有目标线。
"""

from __future__ import annotations

from datetime import date
from typing import List

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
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

from deskling.behavior.portrait import HALF_YEAR_DAYS, Portrait
from deskling.core import i18n
from deskling.ui.fonts import ui_font
from deskling.ui.screens import screen_of

PAGE_W, PAGE_H = 460, 520
MIN_W, MIN_H = 320, 300
MARGIN = 20

SURFACE_CSS = "QDialog { background-color: #fbf6f0; }"
HINT_CSS = "color: #9a9188;"

# 热力图的四档色阶（0 没见着 → 3 一整天）。浅底上的固定一套，深浅外观都看得清
HEAT_COLORS = ("#efe7db", "#dcE3c8", "#a8c48a", "#5e8f4e")
CURVE_COLOR = "#5e8f4e"
CURVE_FILL = QColor(94, 143, 78, 36)
GRID_COLOR = QColor("#e3d9cb")
MARK_COLOR = QColor("#c47a3d")
AXIS_COLOR = QColor("#9a9188")


def _frame(widget: QWidget):
    """窗口边框占了多少。窗口还没 show 过就是 0。"""
    from PySide6.QtCore import QMargins

    frame, client = widget.frameGeometry(), widget.geometry()
    return QMargins(
        client.left() - frame.left(),
        client.top() - frame.top(),
        frame.right() - client.right(),
        frame.bottom() - client.bottom(),
    )


class _Heat(QWidget):
    """陪伴时长的热力图：一列一个星期，一格一天，颜色深浅是那天陪着的小时。"""

    CELL = 11  # 格子边长
    GAP = 3  # 格子之间的缝

    def __init__(self, portrait: Portrait, parent=None) -> None:
        super().__init__(parent)
        self._portrait = portrait
        self._marks = dict()  # 日子 -> 第几级（升级的那天画个小点）
        for level, day in portrait.level_marks:
            self._marks[day] = level
        weeks = (len(portrait.hour_series) + 6) // 7
        self.setFixedSize(
            weeks * (self.CELL + self.GAP) + 4,
            7 * (self.CELL + self.GAP) + 4,
        )

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        series = self._portrait.hour_series
        first = date.fromisoformat(series[0][0])
        pad = 2
        for index, (day, _) in enumerate(series):
            weekday = (date.fromisoformat(day) - first).days % 7
            week = index // 7
            x = pad + week * (self.CELL + self.GAP)
            y = pad + weekday * (self.CELL + self.GAP)
            level = self._portrait.heat_level(day)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(HEAT_COLORS[level]))
            painter.drawRoundedRect(QRectF(x, y, self.CELL, self.CELL), 3, 3)
            if day in self._marks:  # 升级的那天描一圈
                painter.setPen(QPen(MARK_COLOR, 1.6))
                painter.setBrush(Qt.GlobalColor.transparent)
                painter.drawRoundedRect(
                    QRectF(x + 1, y + 1, self.CELL - 2, self.CELL - 2), 2.5, 2.5
                )
        painter.end()


class _Curve(QWidget):
    """一条按天的线：陪着的小时（面）或你动手的次数（线）。"""

    H = 96  # 图高

    def __init__(self, series, *, filled: bool, parent=None) -> None:
        super().__init__(parent)
        self._series = list(series)
        self._filled = filled
        self.setMinimumHeight(self.H)
        self.setMinimumWidth(240)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if len(self._series) < 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = self.width(), self.height()
        pad = 4.0
        values = [v for _, v in self._series]
        top = max(1.0, max(values))
        n = len(values)
        step = (w - pad * 2) / (n - 1)
        points = [
            QPointF(pad + i * step, h - pad - (v / top) * (h - pad * 2))
            for i, v in enumerate(values)
        ]
        if self._filled:  # 面积图：陪着的小时
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(CURVE_FILL)
            painter.drawPolygon(
                [QPointF(points[0].x(), h - pad), *points, QPointF(points[-1].x(), h - pad)]
            )
            line = QPen(QColor(CURVE_COLOR), 1.4)
            painter.setPen(line)
            painter.setBrush(Qt.GlobalColor.transparent)
            painter.drawPolyline(points)
        else:  # 折线：动手的次数
            painter.setPen(QPen(QColor(CURVE_COLOR), 1.4))
            painter.drawPolyline(points)
        painter.setPen(QPen(AXIS_COLOR, 1.0))
        painter.drawLine(QPointF(pad, h - pad), QPointF(w - pad, h - pad))
        painter.end()


class PortraitDialog(QDialog):
    """画像的小窗（非模态）。开着时可以 ``set_portrait`` 换一份。"""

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
        self._body = QVBoxLayout()
        self._body.setSpacing(8)

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN, MARGIN - 2, MARGIN, 14)
        root.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self._title, 1)
        head.addWidget(self._close)
        root.addLayout(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        holder = QWidget()
        holder.setLayout(self._body)
        scroll.setWidget(holder)
        root.addWidget(scroll, 1)

        self.resize(PAGE_W, PAGE_H)
        self.retranslate()

    # ------------------------------------------------------------ 内容
    def set_portrait(self, portrait: Portrait) -> None:
        """换一份画像（窗口可以重复用）。"""
        while self._body.count():
            item = self._body.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._body.addWidget(self._text_block("\n".join(_intro_lines(portrait, self._pet_name))))
        self._body.addSpacing(6)
        self._body.addWidget(_hint(i18n.tr("portrait_heat_hint")))
        self._body.addWidget(_Heat(portrait), 0, Qt.AlignmentFlag.AlignLeft)
        self._body.addSpacing(6)
        self._body.addWidget(_hint(i18n.tr("portrait_touch_hint")))
        self._body.addWidget(
            _Curve(portrait.touch_series, filled=False), 0, Qt.AlignmentFlag.AlignTop
        )
        self._body.addStretch(1)
        self.retranslate()

    def _text_block(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setFont(ui_font(13))
        label.setWordWrap(True)
        return label

    # ------------------------------------------------------------ 文案
    def retranslate(self) -> None:
        if self._pet_name:
            self._title.setText(i18n.tr("portrait_title_named", name=self._pet_name))
        else:
            self._title.setText(i18n.tr("portrait_title"))
        self.setWindowTitle(self._title.text())
        self._close.setText(i18n.tr("companion_card_close"))

    # ------------------------------------------------------------ 屏幕
    def fit_screen(self, rect) -> None:  # noqa: ANN001
        """屏幕比窗口小就缩小，并把窗口挪回 ``rect`` 里面。"""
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
        if not self._shown:
            self._shown = True
            screen = screen_of(self)
            if screen is not None:
                self.fit_screen(screen.availableGeometry())
        super().showEvent(event)


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setFont(ui_font(11))
    label.setStyleSheet(HINT_CSS)
    label.setWordWrap(True)
    return label


def _intro_lines(portrait: Portrait, pet_name: str) -> List[str]:
    """画像的文字（判空在 behavior 层：一天都没见过面只说一句）。"""
    from deskling.behavior.portrait import portrait_lines

    return portrait_lines(portrait, pet_name=pet_name)


__all__ = ["PortraitDialog", "HALF_YEAR_DAYS"]
