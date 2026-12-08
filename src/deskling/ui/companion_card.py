"""陪伴卡：一张暖色的小卡片，写着你们在一起多久了。可以存成本地图片。

卡片里只有三样东西：在一起多少天、陪着多少小时、它的名字。没有排名，
没有比较，没有任何个人数据。存图片是用户自己点的那一下——不联网，
不自动发到哪里去。

元旦那天它会自己出现一次（一年只一次）；平时想看，右键菜单里有「陪伴卡」。
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from deskling.behavior.stats import CompanionStats
from deskling.core import i18n
from deskling.render.particles import heart_path
from deskling.ui.fonts import set_scaled_style, ui_font

CARD_W, CARD_H = 480, 320  # 逻辑像素。实际按 2 倍画，存出来的图也是 2 倍，发出去才清楚
CARD_SCALE = 2

# 底部那句状态小字的两个样子。都从 set_scaled_style 走，字号跟着界面档位换。
STATUS_CSS = "color: #9a9188; font-size: 12px;"
STATUS_FAIL_CSS = "color: #b4433a; font-size: 12px;"

SURFACE = QColor(251, 246, 240)  # 卡片的暖白底（colors.surface）
PAPER = QColor(255, 253, 248)  # 标题条的纸白（colors.neutral）
BORDER = QColor(90, 70, 58)  # 暖褐描边（colors.primary）
INK = QColor(70, 58, 52)  # 正文
HINT = QColor(154, 145, 136)  # 说明小字
HEART_FILL = QColor(255, 100, 130)
HEART_STROKE = QColor(210, 60, 90)


def card_text(
    pet_name: str, stats: CompanionStats, *, year: str = "", lang: str = "zh"
) -> Tuple[str, List[str]]:
    """卡片上的字：(标题, 正文几行)。``year`` 给了就只算那一年（比如跨年那张是「2026 年」）。"""
    english = str(lang or "").lower().startswith("en")
    days, hours, moments = (
        stats.days_together(year),
        stats.hours(year),
        stats.interactions(year),
    )
    pomodoros = stats.pomodoros(year)  # 一起专注过的番茄钟；一个都没有就不提
    if english:
        heading = f"{pet_name} · {year}" if year else f"{pet_name} · since day one"
        lines = [
            f"{days} day{'' if days == 1 else 's'} together",
            f"{hours} hours by your side",
            f"{moments} little moments",
        ]
        if pomodoros:
            lines.append(f"{pomodoros} pomodoro{'' if pomodoros == 1 else 's'} focused together")
        lines.append("Thank you for keeping me on your desk.")
    else:
        heading = f"{pet_name} · {year} 年" if year else f"{pet_name} · 自从你来"
        lines = [
            f"在一起 {days} 天",
            f"安静陪着 {hours} 小时",
            f"互动了 {moments} 次",
        ]
        if pomodoros:
            lines.append(f"一起专注了 {pomodoros} 个番茄钟")
        lines.append("谢谢你让我住在屏幕边上。")
    return heading, lines


def render_companion_card(
    pet_name: str, stats: CompanionStats, *, year: str = "", lang: str = "zh"
) -> QPixmap:
    """画一张陪伴卡。位图是 960×640，devicePixelRatio 记着 2，所以摆出来是 480×320。"""
    pixmap = QPixmap(CARD_W * CARD_SCALE, CARD_H * CARD_SCALE)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(CARD_SCALE, CARD_SCALE)

    # 卡片本体：暖白的圆角纸片，一圈暖褐描边（贴纸风，和气泡一个样子）
    p.setPen(QPen(BORDER, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(SURFACE)
    p.drawRoundedRect(QRect(10, 10, CARD_W - 20, CARD_H - 20), 16, 16)
    p.setBrush(PAPER)
    p.drawRoundedRect(QRect(20, 20, CARD_W - 40, 64), 10, 10)

    heading, lines = card_text(pet_name, stats, year=year, lang=lang)
    left = 42
    p.setPen(INK)
    p.setFont(ui_font(18, bold=True))
    p.drawText(QRect(left, 24, CARD_W - left * 2 - 40, 56), Qt.AlignLeft | Qt.AlignVCenter, heading)

    # 右上角一颗爱心：全项目唯一的强调色，只在表达喜欢的时候出现
    p.setPen(QPen(HEART_STROKE, 1.4))
    p.setBrush(HEART_FILL)
    p.drawPath(heart_path(CARD_W - 62, 40, 13))

    y = 108
    for i, line in enumerate(lines):
        last = i == len(lines) - 1
        if last:
            y += 14 if len(lines) <= 4 else 6  # 最后一句是道别的小字，和上面的数字隔开一点
            p.setPen(HINT)
            p.setFont(ui_font(12))
        else:
            p.setPen(INK)
            p.setFont(ui_font(14))
        p.drawText(QRect(left, y, CARD_W - left * 2, 28), Qt.AlignLeft | Qt.AlignVCenter, line)
        y += 38
    p.end()
    pixmap.setDevicePixelRatio(CARD_SCALE)
    return pixmap


def save_companion_card(
    target, pet_name: str, stats: CompanionStats, *, year: str = "", lang: str = "zh"
) -> bool:
    """把陪伴卡存成 PNG。存的是 2 倍的原图（960×640），发出去才清楚。"""
    target = Path(target)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(render_companion_card(pet_name, stats, year=year, lang=lang))
        pixmap.setDevicePixelRatio(1.0)
        return bool(pixmap.save(str(target), "PNG"))
    except OSError:
        return False


class CompanionCardDialog(QDialog):
    """陪伴卡的小窗：卡片 + 「保存图片」「关闭」。非模态，开着也不挡着跟桌宠玩。"""

    def __init__(
        self,
        pet_name: str,
        stats: CompanionStats,
        *,
        year: str = "",
        lang: str = "zh",
        save_dir: Optional[Path] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._pet_name, self._stats, self._year, self._lang = pet_name, stats, year, lang
        self._save_dir = Path(save_dir) if save_dir else None
        # 文案登记表：换界面语言时重放一遍（和设置窗口同一个办法）
        self._tr: List[Tuple[object, str, dict]] = []
        self.setFont(ui_font(13))
        self.setStyleSheet("QDialog { background-color: #fbf6f0; }")

        picture = QLabel()
        picture.setPixmap(render_companion_card(pet_name, stats, year=year, lang=lang))
        picture.setFixedSize(CARD_W, CARD_H)
        picture.setAlignment(Qt.AlignCenter)

        self._save = QPushButton()
        self._save.clicked.connect(self.save_image)
        self._close = QPushButton()
        self._close.clicked.connect(self.close)
        self._status = QLabel("")
        set_scaled_style(self._status, STATUS_CSS)
        self._status.setWordWrap(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 14)
        root.setSpacing(10)
        root.addWidget(picture)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._status, 1)
        row.addWidget(self._save)
        row.addWidget(self._close)
        root.addLayout(row)
        self.retranslate()

    def _put(self, setter, key: str, **kw) -> None:
        setter(i18n.tr(key, **kw))
        self._tr.append((setter, key, kw))

    def retranslate(self) -> None:
        """界面语言变了：把登记过的文案重放一遍。"""
        self._tr.clear()
        self._put(self.setWindowTitle, "companion_card_title")
        self._put(self._save.setText, "companion_card_save")
        self._put(self._close.setText, "companion_card_close")
        self._status.setText("")

    def save_image(self, target: Optional[Path] = None) -> Optional[Path]:
        """存成图片。没给路径就弹一个「另存为」。返回存到了哪，没存返回 None。"""
        if target is None:
            start = self._save_dir or Path.home()
            stem = f"deskling-companion-{self._year}" if self._year else "deskling-companion"
            chosen, _filter = QFileDialog.getSaveFileName(
                self,
                i18n.tr("companion_card_save"),
                str(start / (stem + ".png")),
                "PNG (*.png)",
            )
            if not chosen:
                return None
            target = Path(chosen)
        if save_companion_card(
            target, self._pet_name, self._stats, year=self._year, lang=self._lang
        ):
            set_scaled_style(self._status, STATUS_CSS)
            self._status.setText(i18n.tr("companion_card_saved", path=str(target)))
            return Path(target)
        set_scaled_style(self._status, STATUS_FAIL_CSS)
        self._status.setText(i18n.tr("companion_card_save_failed", path=str(target)))
        return None
