"""对照图：把所有角色、形态、状态的动画帧排到一张图上（调美术用）。"""

import math

from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

from deskling.characters import registered
from deskling.layout import SH, SW
from deskling.render.poses import STATES
from deskling.render.sprites import SpriteBank

COLS = 8
CELL_W, CELL_H = SW * 2 + 20, SH * 2 + 34
SHEET_BG = (228, 224, 232)
LABEL = (50, 40, 46)


def render_sheet(bank: SpriteBank = None) -> QPixmap:
    """需要在 QApplication 创建之后调用。只画面向右的帧（朝左的是它的镜像）。"""
    bank = bank or SpriteBank.build()
    characters = registered()
    total = sum(
        len(bank.frames(ch.id, v.id, state))
        for ch in characters
        for v in ch.variants
        for state in STATES
    )
    rows = math.ceil(total / COLS)
    sheet = QPixmap(CELL_W * COLS, CELL_H * rows)
    sheet.fill(QColor(*SHEET_BG))
    p = QPainter(sheet)
    p.setFont(QFont("PingFang SC", 10))
    p.setPen(QColor(*LABEL))
    i = 0
    for ch in characters:
        for variant in ch.variants:
            for state in STATES:
                for j, frame in enumerate(bank.frames(ch.id, variant.id, state)):
                    gx, gy = (i % COLS) * CELL_W, (i // COLS) * CELL_H
                    p.drawText(gx + 6, gy + 14, f"{ch.id}:{variant.id} {state} #{j}")
                    p.drawPixmap(gx + 10, gy + 20, frame)
                    i += 1
    p.end()
    return sheet
