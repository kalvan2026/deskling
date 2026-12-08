"""对照图：把所有角色、形态、状态的动画帧排到一张图上（调美术用）。

除了基本帧，末尾还有几段，都是按需渲染、启动时不画的那些：

- **节日配饰**：每个角色形态戴圣诞帽的发呆帧（``make preview`` 时要能看到
  戴帽子的样子）；
- **红围巾**：每个角色形态戴红围巾的发呆帧，外加戴着围巾做新姿势的关键帧
  （头低下去、仰起来的时候最容易穿帮，要能一眼看到）；
- **帽子和围巾一起戴**（衣柜里挑的一身）：每个形态的发呆帧、头低下去和歪到一边的
  关键帧，再看一眼它看向鼠标的时候两件都还在；
- **眼神跟随**：每个角色发呆的第一帧，眼珠朝八个方向各偏一点的样子。
"""

import math

from PySide6.QtGui import QColor, QFont, QPainter, QPixmap

from deskling.characters import registered
from deskling.layout import SH, SW
from deskling.render.accessories import scarf_neck
from deskling.render.gaze import GAZE_DIRECTIONS, gaze_vector
from deskling.render.poses import STATES
from deskling.render.sprites import SpriteBank

COLS = 8
CELL_W, CELL_H = SW * 2 + 20, SH * 2 + 34
SHEET_BG = (228, 224, 232)
LABEL = (50, 40, 46)
PREVIEW_ACCESSORY = "santa_hat"
PREVIEW_SCARF = "red_scarf"
PREVIEW_OUTFIT = {"head": PREVIEW_ACCESSORY, "neck": PREVIEW_SCARF}  # 帽子和围巾一起戴
OUTFIT_CHECKS = (("fetch", 12), ("listen", 5), ("yawn", 3))  # 头低到地上、歪到一边、仰起来
SCARF_IDLE_FRAMES = 2  # 每个形态戴围巾的发呆帧取几帧（四个形态正好一行）
# 戴着围巾看一遍的新姿势关键帧：头低下去、仰起来的时候最容易和围巾穿帮
# （侧耳听歪到最狠、叼东西低到地上、吃东西咬一口和嚼、摇头甩到一边）
SCARF_CHECKS = (
    ("yawn", 3),
    ("nod", 2),
    ("read", 0),
    ("hug", 1),
    ("sweep", 2),
    ("listen", 5),
    ("fetch", 12),
    ("eat", 3),
    ("eat", 14),
    ("shake", 3),
)


def sheet_cells(bank: SpriteBank) -> list:
    """对照图上的每一格：(标签, 位图)。先基本帧，再配饰帧，再围巾帧，再一身两件，
    再眼神帧。"""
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

        if scarf_neck(ch.hat_anchor[0], ch.hat_anchor[1]) is None:
            continue  # 这个角色没登记脖子在哪儿，围巾戴不上
        # 红围巾：发呆帧每个形态都看，新姿势只看第一个形态
        for variant in ch.variants:
            scarf = bank.frames(ch.id, variant.id, "idle", accessory=PREVIEW_SCARF)
            for j, frame in enumerate(scarf[:SCARF_IDLE_FRAMES]):
                cells.append((f"{ch.id}:{variant.id} idle +{PREVIEW_SCARF} #{j}", frame))
        variant = ch.variant_ids[0]
        for state, j in SCARF_CHECKS:
            scarf = bank.frames(ch.id, variant, state, accessory=PREVIEW_SCARF)
            if j < len(scarf):
                cells.append((f"{ch.id}:{variant} {state} #{j} +{PREVIEW_SCARF}", scarf[j]))

        # 帽子和围巾一起戴：帽子整个跟着头走、围巾只跟一部分，头低下去、歪到一边的时候看一眼
        # 挤没挤到一起；再看一眼它看向鼠标的时候（眼神帧）两件都还在
        for variant in ch.variants:
            frames = bank.frames(ch.id, variant.id, "idle", accessories=PREVIEW_OUTFIT)
            if frames:
                tag = f" +{PREVIEW_ACCESSORY} +{PREVIEW_SCARF}"
                cells.append((f"{ch.id}:{variant.id} idle{tag}", frames[0]))
        variant = ch.variant_ids[0]
        for state, j in OUTFIT_CHECKS:
            frames = bank.frames(ch.id, variant, state, accessories=PREVIEW_OUTFIT)
            if j < len(frames):
                cells.append((f"{ch.id}:{variant} {state} #{j} +hat +scarf", frames[j]))
        frame = bank.gaze_frame(
            ch.id, variant, "idle", 0, False, gaze_vector((1, 1)), accessories=PREVIEW_OUTFIT
        )
        if frame is not None:
            cells.append((f"{ch.id}:{variant} gaze +hat +scarf", frame))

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
