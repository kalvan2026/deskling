"""照着图元画配饰：不写画法、用几个几何图形拼出来的那一种。

图元是 ``characters/accessories.py`` 里的 ``Piece``（纯数据），这儿只管把它画出来：
暖色贴纸风，描边圆头圆角。内置的多数配饰和资源包里声明的配饰都走这一条路，
所以包的作者不写一行代码也能做一顶帽子。
"""

from __future__ import annotations

from typing import Iterable, List, Mapping, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTransform

from deskling.characters.accessories import Piece, color_of

Point = Tuple[float, float]


def _pen(color: str, pal: Optional[Mapping], width: float) -> Optional[QPen]:
    rgba = color_of(color, pal)
    if rgba is None:
        return None
    return QPen(
        QColor(*rgba),
        max(0.0, float(width)),
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )


def _brush(color: str, pal: Optional[Mapping]) -> Optional[QColor]:
    rgba = color_of(color, pal)
    return None if rgba is None else QColor(*rgba)


def _center(points: Iterable[Point]) -> QPointF:
    xs = [pt[0] for pt in points]
    ys = [pt[1] for pt in points]
    return QPointF((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0)


def _smooth(points: List[QPointF]) -> QPainterPath:
    """把一圈点连成闭合的圆润曲线：每一段是过顶点的二次曲线，接头处是相邻两点的中点。"""
    count = len(points)
    path = QPainterPath()

    def mid(i: int) -> QPointF:
        return (points[i % count] + points[(i + 1) % count]) / 2.0

    path.moveTo(mid(count - 1))
    for i in range(count):
        path.quadTo(points[i], mid(i))
    path.closeSubpath()
    return path


def _polyline(points: Iterable[Point], closed: bool, smooth: bool) -> QPainterPath:
    pts = [QPointF(x, y) for x, y in points]
    path = QPainterPath()
    if len(pts) < 2:
        return path
    if closed and smooth and len(pts) >= 3:
        return _smooth(pts)
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    if closed:
        path.closeSubpath()
    return path


def _piece_path(piece: Piece) -> QPainterPath:
    """一个图元的轮廓，已经挪到 ``at``、转好 ``rotate``。"""
    if piece.kind == "ellipse":
        path = QPainterPath()
        path.addEllipse(QPointF(0.0, 0.0), float(piece.r[0]), float(piece.r[1]))
    elif piece.kind == "rect":
        path = QPainterPath()
        width, height = float(piece.r[0]), float(piece.r[1])
        path.addRoundedRect(
            QRectF(-width / 2.0, -height / 2.0, width, height), piece.radius, piece.radius
        )
    elif piece.kind in ("poly", "line"):
        path = _polyline(piece.points, piece.kind == "poly", piece.smooth)
        if piece.rotate and not path.isEmpty():
            c = _center(piece.points)
            turn = QTransform()
            turn.translate(c.x(), c.y())
            turn.rotate(float(piece.rotate))
            turn.translate(-c.x(), -c.y())
            path = turn.map(path)
        return path
    else:
        return QPainterPath()
    if piece.rotate:
        turn = QTransform()
        turn.rotate(float(piece.rotate))
        path = turn.map(path)
    move = QTransform()
    move.translate(float(piece.at[0]), float(piece.at[1]))
    return move.map(path)


def draw_pieces(
    p: QPainter,
    pieces: Iterable[Piece],
    ax: float,
    ay: float,
    pal: Optional[Mapping] = None,
    under: Optional[bool] = None,
) -> bool:
    """把一串图元画在落点 ``(ax, ay)``。

    ``pal`` 是角色这个形态的配色，图元写 ``@键`` 的颜色从这儿取。``under`` 是
    ``None`` 就全画；给 ``True`` 只画 ``under`` 的那几个（画在角色后面的），给
    ``False`` 只画其余的。返回画没画（一个能画的图元都没有就是 False）。
    """
    p.save()
    p.translate(float(ax), float(ay))
    drew = False
    for piece in pieces:
        if under is not None and bool(piece.under) is not under:
            continue
        fill = _brush(piece.fill, pal)
        stroke = _pen(piece.stroke, pal, piece.width)
        if fill is None and stroke is None:
            continue  # 颜色都没写对：这一笔不描也不填
        p.save()
        if piece.kind == "arc":
            if stroke is not None:
                rx, ry, start, span = (float(v) for v in piece.r)
                if rx > 0.0 and ry > 0.0 and span:
                    p.translate(float(piece.at[0]), float(piece.at[1]))
                    p.rotate(float(piece.rotate))
                    p.setPen(stroke)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawArc(
                        QRectF(-rx, -ry, rx * 2.0, ry * 2.0), round(start * 16), round(span * 16)
                    )
                    drew = True
        else:
            path = _piece_path(piece)
            if not path.isEmpty():
                p.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
                p.setPen(stroke if stroke is not None else Qt.PenStyle.NoPen)
                p.drawPath(path)
                drew = True
        p.restore()
    p.restore()
    return drew
