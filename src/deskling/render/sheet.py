"""对照图：把所有角色、形态、状态的动画帧排到一张图上（调美术用）。

除了基本帧，末尾还多两段，都是按需渲染、启动时不画的那些：

- **节日配饰**：每个角色形态戴圣诞帽的发呆帧（``make preview`` 时要能看到
  戴帽子的样子）；
- **眼神跟随**：每个角色发呆的第一帧，眼珠朝八个方向各偏一点的样子。
"""

import math

from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

from deskling.characters import registered
from deskling.layout import SH, SW
from deskling.render.gaze import GAZE_DIRECTIONS
from deskling.render.poses import STATES
from deskling.render.sprites import SpriteBank

COLS = 8
CELL_W, CELL_H = SW * 2 + 20, SH * 2 + 34
SHEET_BG = (228, 224, 232)
LABEL = (50, 40, 46)
PREVIEW_ACCESSORY = "santa_hat"


def sheet_cells(bank: SpriteBank) -> list:
    """对照图上的每一格：(标签, 位图)。先基本帧，再配饰帧，再眼神帧。"""
    cells = []
    characters = registered()
    for ch in characters:
        for variant in ch.variants:
            for state in STATES:
                for j, frame in enumerate(bank.frames(ch.id, variant.id, state)):
                    cells.append((f"{ch.id}:{variant.id} {state} #{j}", frame))

    for ch in characters:
        if ch.hat_anchor is None:
            continue
        for variant in ch.variants:
            for j, frame in enumerate(
                bank.frames(ch.id, variant.id, "idle", accessory=PREVIEW_ACCESSORY)
            ):
                cells.append((f"{ch.id}:{variant.id} idle +{PREVIEW_ACCESSORY} #{j}", frame))

    for ch in characters:
        variant = ch.variant_ids[0]
        for dx, dy in GAZE_DIRECTIONS:
            frame = bank.gaze_frame(ch.id, variant, "idle", 0, False, (dx, dy))
            if frame is not None:
                cells.append((f"{ch.id}:{variant} gaze {dx:+.1f},{dy:+.1f}", frame))
    return cells


def render_sheet(bank: SpriteBank = None) -> QPixmap:
    """需要在 QApplication 创建之后调用。只画面向右的帧（朝左的是它的镜像）。"""
    bank = bank or SpriteBank.build()
    cells = sheet_cells(bank)
    rows = math.ceil(len(cells) / COLS)
    sheet = QPixmap(CELL_W * COLS, CELL_H * max(1, rows))
    sheet.fill(QColor(*SHEET_BG))
    p = QPainter(sheet)
    p.setFont(QFont("PingFang SC", 10))
    p.setPen(QColor(*LABEL))
    for i, (label, frame) in enumerate(cells):
        gx, gy = (i % COLS) * CELL_W, (i // COLS) * CELL_H
        p.drawText(gx + 6, gy + 14, label)
        p.drawPixmap(gx + 10, gy + 20, frame)
    p.end()
    return sheet
