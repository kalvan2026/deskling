"""陪伴周报的卡片：上一周你们处得怎么样，画成一张暖色的小纸片，可以存成本地图片。

数字全部来自陪伴统计和羁绊里早就记下的数（behavior/report.py 的 ``WeeklyReport``），
不采集任何新东西。存图片是用户自己点的那一下——不联网，不自动发到哪里去。
每张一周最多出一次（陪它露面时它递出来）；设置里关掉就再也不会出现。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from deskling.behavior.report import WeeklyReport
from deskling.core import i18n
from deskling.render.particles import heart_path
from deskling.ui.fonts import set_scaled_style, ui_font

CARD_W, CARD_H = 480, 356  # 逻辑像素。实际按 2 倍画，存出来的图也是 2 倍，发出去才清楚
CARD_SCALE = 2

STATUS_CSS = "color: #9a9188; font-size: 12px;"
STATUS_FAIL_CSS = "color: #b4433a; font-size: 12px;"

SURFACE = QColor(251, 246, 240)  # 卡片的暖白底（colors.surface），陪伴卡同款
PAPER = QColor(255, 253, 248)  # 标题条的纸白（colors.neutral）
BORDER = QColor(90, 70, 58)  # 暖褐描边（colors.primary）
INK = QColor(70, 58, 52)  # 正文
HINT = QColor(154, 145, 136)  # 说明小字
HEART_FILL = QColor(255, 100, 130)
HEART_STROKE = QColor(210, 60, 90)

# 脾气的显示名（behavior/personality.py 的 TRAITS），和 personality.describe 同一套叫法
TRAIT_NAMES = {
    "clingy": ("黏人", "Clingy"),
    "independent": ("独立", "Independent"),
    "lively": ("活泼", "Lively"),
    "quiet": ("安静", "Quiet"),
    "tsundere": ("傲娇", "Tsundere"),
    "direct": ("直率", "Direct"),
}

# 星期几的名字（time.localtime 的 tm_wday：周一 是 0）
WEEKDAYS = (
    ("周一", "Monday"),
    ("周二", "Tuesday"),
    ("周三", "Wednesday"),
    ("周四", "Thursday"),
    ("周五", "Friday"),
    ("周六", "Saturday"),
    ("周日", "Sunday"),
)


def _english(lang: str) -> bool:
    return str(lang or "").lower().startswith("en")


def day_name(iso_day: str, lang: str) -> str:
    """'2027-04-12' → '周二' / 'Tuesday'。认不出的日子原样返回。"""
    try:
        lt = time.mktime(
            (int(iso_day[0:4]), int(iso_day[5:7]), int(iso_day[8:10]), 12, 0, 0, 0, 0, -1)
        )
    except (ValueError, OverflowError, OSError):
        return iso_day
    name = WEEKDAYS[time.localtime(lt).tm_wday]
    return name[1] if _english(lang) else name[0]


def trait_names(report: WeeklyReport, lang: str) -> str:
    """它最近的脾气，摆成一行字；没有明显偏向就是空串。"""
    english = _english(lang)
    pick = 1 if english else 0
    parts = [TRAIT_NAMES[t][pick] for t in report.traits if t in TRAIT_NAMES]
    return ", ".join(parts) if english else "、".join(parts)


def moment_text(report: WeeklyReport, lang: str) -> str:
    """「记得的瞬间」那一行的话。没有就是空串。"""
    kind, day, n = report.moment
    english = _english(lang)
    if kind == "level":
        return f"Reached level {n} that week" if english else f"这一周到了第 {n} 级"
    if kind == "focus":
        name = day_name(day, lang)
        if english:
            return f"That day — {name}, {n} pomodoro{'' if n == 1 else 's'} focused together"
        return f"记得那天：{name}，一起专注了 {n} 个番茄钟"
    if kind == "pats":
        name = day_name(day, lang)
        if english:
            return f"That day — {name}, {n} pats in one day"
        return f"记得那天：{name}，被摸了 {n} 下"
    return ""


def card_text(report: WeeklyReport, pet_name: str, *, lang: str = "zh") -> Tuple[str, List[str]]:
    """卡片上的字：(标题, 正文几行)。每个数字都来自 WeeklyReport 自己的字段。"""
    english = _english(lang)
    if english:
        heading = f"{pet_name} · week of {report.week}"
        lines = [
            f"{report.days} day{'' if report.days == 1 else 's'} together",
            f"{report.hours} hours by your side",
            f"{report.pats} pats · {report.chats} chats",
            f"{report.pomodoros} pomodoro{'' if report.pomodoros == 1 else 's'} focused · "
            f"{report.feeds} treats",
            f"Level {report.level} now",
        ]
    else:
        heading = f"{pet_name} · {report.week} 那一周"
        lines = [
            f"在一起 {report.days} 天",
            f"安静陪着 {report.hours} 小时",
            f"被摸了 {report.pats} 下 · 聊了 {report.chats} 句",
            f"一起专注了 {report.pomodoros} 个番茄钟 · 喂了 {report.feeds} 口",
            f"它到第 {report.level} 级了",
        ]
    moment = moment_text(report, lang)
    if moment:
        lines.append(moment)
    traits = trait_names(report, lang)
    if traits:
        lines.append(f"It has been {traits} lately" if english else f"它最近的脾气：{traits}")
    lines.append(
        "Another week on your desk. Thanks for having me."
        if english
        else "谢谢你这一周还让我住在屏幕边上。"
    )
    return heading, lines


def render_weekly_card(report: WeeklyReport, pet_name: str, *, lang: str = "zh") -> QPixmap:
    """画一张周报卡。位图是 2 倍，摆出来是 480×356。"""
    pixmap = QPixmap(CARD_W * CARD_SCALE, CARD_H * CARD_SCALE)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(CARD_SCALE, CARD_SCALE)

    p.setPen(QPen(BORDER, 2.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(SURFACE)
    p.drawRoundedRect(QRect(10, 10, CARD_W - 20, CARD_H - 20), 16, 16)
    p.setBrush(PAPER)
    p.drawRoundedRect(QRect(20, 20, CARD_W - 40, 64), 10, 10)

    heading, lines = card_text(report, pet_name, lang=lang)
    left = 42
    p.setPen(INK)
    p.setFont(ui_font(18, bold=True))
    p.drawText(QRect(left, 24, CARD_W - left * 2 - 40, 56), Qt.AlignLeft | Qt.AlignVCenter, heading)

    p.setPen(QPen(HEART_STROKE, 1.4))
    p.setBrush(HEART_FILL)
    p.drawPath(heart_path(CARD_W - 62, 40, 13))

    y = 104
    for i, line in enumerate(lines):
        last = i == len(lines) - 1
        if last:
            y += 12
            p.setPen(HINT)
            p.setFont(ui_font(12))
        else:
            p.setPen(INK)
            p.setFont(ui_font(14))
        p.drawText(QRect(left, y, CARD_W - left * 2, 28), Qt.AlignLeft | Qt.AlignVCenter, line)
        y += 34
    p.end()
    pixmap.setDevicePixelRatio(CARD_SCALE)
    return pixmap


def save_weekly_card(target, report: WeeklyReport, pet_name: str, *, lang: str = "zh") -> bool:
    """把周报卡存成 PNG。存的是 2 倍的原图，发出去才清楚。"""
    target = Path(target)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(render_weekly_card(report, pet_name, lang=lang))
        pixmap.setDevicePixelRatio(1.0)
        return bool(pixmap.save(str(target), "PNG"))
    except OSError:
        return False


class WeeklyReportDialog(QDialog):
    """周报的小窗：卡片 + 「保存图片」「关闭」。非模态，开着也不挡着跟桌宠玩。"""

    def __init__(
        self,
        report: WeeklyReport,
        pet_name: str,
        *,
        lang: str = "zh",
        save_dir: Optional[Path] = None,
        open_portrait: Optional[Callable[[], None]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._report, self._pet_name, self._lang = report, pet_name, lang
        self._save_dir = Path(save_dir) if save_dir else None
        self._open_portrait = open_portrait
        self._tr: List[Tuple[object, str, dict]] = []
        self.setFont(ui_font(13))
        self.setStyleSheet("QDialog { background-color: #fbf6f0; }")

        picture = QLabel()
        picture.setPixmap(render_weekly_card(report, pet_name, lang=lang))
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
        if self._open_portrait is not None:
            # 周报是这半年的一个切片；想看整幅的，旁边这一下就是「它眼里的你」
            self._portrait_btn = QPushButton()
            self._portrait_btn.clicked.connect(self._open_portrait)
            row.addWidget(self._portrait_btn)
            self._put(self._portrait_btn.setText, "report_open_portrait")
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
        self._put(self.setWindowTitle, "report_card_title")
        self._put(self._save.setText, "report_card_save")
        self._put(self._close.setText, "report_card_close")
        self._status.setText("")

    def save_image(self, target: Optional[Path] = None) -> Optional[Path]:
        """存成图片。没给路径就弹一个「另存为」。返回存到了哪，没存返回 None。"""
        if target is None:
            start = self._save_dir or Path.home()
            stem = f"deskling-weekly-{self._report.week}"
            chosen, _filter = QFileDialog.getSaveFileName(
                self,
                i18n.tr("report_card_save"),
                str(start / (stem + ".png")),
                "PNG (*.png)",
            )
            if not chosen:
                return None
            target = Path(chosen)
        if save_weekly_card(target, self._report, self._pet_name, lang=self._lang):
            set_scaled_style(self._status, STATUS_CSS)
            self._status.setText(i18n.tr("companion_card_saved", path=str(target)))
            return Path(target)
        set_scaled_style(self._status, STATUS_FAIL_CSS)
        self._status.setText(i18n.tr("companion_card_save_failed", path=str(target)))
        return None
