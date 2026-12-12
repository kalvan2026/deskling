#!/usr/bin/env python3
"""生成应用图标，输出到 packaging/icons/：

    deskling.png      1024×1024 原图
    deskling.icns     macOS（需要在 Mac 上跑，用到系统自带的 iconutil）
    deskling.ico      Windows

图标直接用桌宠自己的矢量绘制代码画（小黄鸭妹妹的脑袋 + 一颗爱心），
所以改了造型之后重跑一次，图标就跟着变。

用法::

    python scripts/make_icon.py            # 有 iconutil 的系统上三种都生成
    python scripts/make_icon.py --png-only  # 只生成 png 和 ico
"""

import argparse
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskling.characters import duck  # noqa: E402
from deskling.render.poses import POSES  # noqa: E402
from deskling.render.primitives import no_pen, pen  # noqa: E402

OUT_DIR = ROOT / "packaging" / "icons"
BASE = "deskling"

# 配色（与 DESIGN.md 一致）：暖奶油底 + 橘色描边。底色要够暖，
# 太淡的话缩到 Dock 的小尺寸里会读成灰白，跟旁边的图标比发虚。
BG_TOP = (255, 233, 195)
BG_BOTTOM = (249, 190, 134)
HEART = (255, 122, 156)
HEART_EDGE = (214, 84, 120)
SQUIRCLE_RADIUS = 0.23  # 圆角占边长的比例，接近 macOS 的图标轮廓
# 底板四周留白：Dock 是把整张画布缩着摆的，透明边越多图标显得越小。
# 按 Apple 图标网格留白（1024 画布、底板 824，边距约 9.8%），
# Dock 和访达里才跟旁边的图标一样大。
ICON_INSET = 0.098


def inset_bounds(size: int) -> tuple[float, float, float, float]:
    """返回留白后底板的 (x, y, 宽, 高)。"""
    inset = size * ICON_INSET
    return inset, inset, size - 2 * inset, size - 2 * inset


def heart_shape(x, y, width):
    """一条闭合曲线画出的爱心（可以带描边）。width 是宽度，高度约 0.9 倍。"""
    h = width * 0.9
    path = QPainterPath()
    path.moveTo(x + width * 0.5, y + h * 0.33)
    path.cubicTo(x + width * 0.5, y + h * 0.17, x + width * 0.36, y + 0, x + width * 0.23, y)
    path.cubicTo(x + width * 0.06, y, x, y + h * 0.17, x, y + h * 0.33)
    path.cubicTo(x, y + h * 0.6, x + width * 0.25, y + h * 0.78, x + width * 0.5, y + h)
    path.cubicTo(x + width * 0.75, y + h * 0.78, x + width, y + h * 0.6, x + width, y + h * 0.33)
    path.cubicTo(x + width, y + h * 0.17, x + width * 0.94, y, x + width * 0.77, y)
    path.cubicTo(
        x + width * 0.64,
        y,
        x + width * 0.5,
        y + h * 0.17,
        x + width * 0.5,
        y + h * 0.33,
    )
    path.closeSubpath()
    return path


def draw_icon(p: QPainter, size: int) -> None:
    """在 size×size 的画布上画图标：鸭鸭的头居中偏下，一颗爱心在右上角。"""
    # 阴影：先渲染一张底板形状的剪影，按不同偏移和透明度叠几次，近似软阴影。
    # 系统图标的阴影都刻在图里（Chrome 就是这样），没有这层平底板会显得发飘。
    shape = QPixmap(size, size)
    shape.fill(Qt.transparent)
    sp = QPainter(shape)
    sp.setRenderHint(QPainter.Antialiasing, True)
    body = QPainterPath()
    radius = size * SQUIRCLE_RADIUS
    body.addRoundedRect(QRectF(*inset_bounds(size)), radius, radius)
    no_pen(sp)
    sp.setBrush(QColor(120, 80, 40))
    sp.drawPath(body)
    sp.end()
    for offset, opacity in ((0.010, 0.10), (0.016, 0.07), (0.024, 0.04)):
        p.setOpacity(opacity)
        p.drawPixmap(0, int(size * offset), shape)
    p.setOpacity(1.0)

    # 底：圆角方块 + 竖直渐变（四周留白按 Apple 图标网格）
    bg = QPainterPath()
    radius = size * SQUIRCLE_RADIUS
    bg.addRoundedRect(QRectF(*inset_bounds(size)), radius, radius)
    gradient = QLinearGradient(0, 0, 0, size)
    gradient.setColorAt(0, QColor(*BG_TOP))
    gradient.setColorAt(1, QColor(*BG_BOTTOM))
    no_pen(p)
    p.setBrush(gradient)
    p.drawPath(bg)

    x, y, inner, _ = inset_bounds(size)
    # 鸭头：造型画布上头的半径是 23，按原始比例放大，嘴和眼睛的位置才和游戏里一致。
    # 头 + 嘴 + 蝴蝶弓的包围盒大约是 x[-23, 38]、y[-31, 23]，中心在 (7.5, -4)，
    # 整个包围盒放大到底板的约七成，挪到中心偏下的位置。
    unit = inner * 0.70 / 61.0
    p.save()
    p.translate(x + inner * 0.47 - 7.5 * unit, y + inner * 0.58 + 4 * unit)
    p.scale(unit, unit)
    duck._head(p, duck.DUCK_PAL_F, (0, 0), 23, POSES["idle"][0], "f")
    p.restore()

    # 一颗爱心：摸它时会冒的那种，放在右上角的空位上
    heart = heart_shape(x + inner * 0.725, y + inner * 0.085, inner * 0.185)
    pen(p, HEART_EDGE, inner * 0.008)
    p.setBrush(QColor(*HEART))
    p.drawPath(heart)


def render(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    draw_icon(p, size)
    p.end()
    return pm


def save_png(pm: QPixmap, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not pm.save(str(path), "PNG"):
        raise SystemExit(f"写入失败: {path}")


def make_icns(work: Path) -> bool:
    """用系统自带的 iconutil 打包 icns。不在 macOS 上就跳过。"""
    iconset = work / (BASE + ".iconset")
    iconset.mkdir(exist_ok=True)
    for points in (16, 32, 128, 256, 512):
        save_png(render(points), iconset / f"icon_{points}x{points}.png")
        save_png(render(points * 2), iconset / f"icon_{points}x{points}@2x.png")
    target = OUT_DIR / (BASE + ".icns")
    result = subprocess.run(
        ["iconutil", "-c", "icns", str(iconset), "-o", str(target)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print("iconutil 失败:", result.stderr.strip(), file=sys.stderr)
        return False
    return True


def make_ico(work: Path) -> None:
    """ICO 容器里直接放 PNG（Vista 起支持），不需要额外的图像库。"""
    sizes = (16, 32, 48, 64, 128, 256)
    blobs = []
    for size in sizes:
        buf = work / f"{size}.png"
        save_png(render(size), buf)
        blobs.append((size, buf.read_bytes()))
    target = OUT_DIR / (BASE + ".ico")
    with open(target, "wb") as f:
        f.write(struct.pack("<HHH", 0, 1, len(blobs)))  # 保留位、类型 1、数量
        offset = 6 + 16 * len(blobs)
        for size, data in blobs:
            f.write(
                struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
            )
            offset += len(data)
        for _size, data in blobs:
            f.write(data)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成应用图标")
    parser.add_argument("--png-only", action="store_true", help="跳过 icns")
    args = parser.parse_args(argv)
    QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix="deskling-icon-") as tmp:
        work = Path(tmp)
        save_png(render(1024), OUT_DIR / (BASE + ".png"))
        make_ico(work)
        made_icns = False if args.png_only else make_icns(work)
    print("图标 ->", OUT_DIR, "(icns: %s)" % ("已生成" if made_icns else "跳过"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
