"""平时能挑的那几件配饰：全是图元拼出来的，导入这个文件就登记好了。

每一件写了怎么来（``unlock``：陪着陪着会到的等级、头一回做成的事、陪它过过的节日）、
戴在哪个位置、三只角色各自的落点和图样。图元的坐标都相对落点（画面坐标）；
``"default"`` 那一份给没单独画过的角色（资源包里捏的团子）。

改这儿的东西先看一眼对照图：每件 × 三只 × 两个形态 × 几个姿势，再 ``make preview``。
"""

from __future__ import annotations

import math
from typing import Mapping, Tuple

from deskling.characters.accessories import (
    FOLLOW_BODY,
    FOLLOW_HEAD,
    FOLLOW_NECK,
    SLOT_BACK,
    SLOT_FACE,
    SLOT_HEAD,
    SLOT_NECK,
    Accessory,
    Fit,
    Piece,
    Unlock,
    register,
    star_points,
)

Pieces = Tuple[Piece, ...]


def _flower() -> Pieces:
    """一朵五瓣小花，中心在落点。"""
    petals = tuple(
        Piece(
            "ellipse",
            at=(round(math.cos(a) * 4.3, 3), round(math.sin(a) * 4.3, 3)),
            r=(3.7, 3.3),
            fill="pink",
        )
        for a in (-math.pi / 2 + math.tau * k / 5 for k in range(5))
    )
    return petals + (Piece("ellipse", r=(2.8, 2.8), fill="yellow", width=1.3),)


def _crown() -> Pieces:
    """一顶三尖的小皇冠，底边压在头顶上（落点是头顶）。"""
    return (
        Piece(
            "poly",
            points=(
                (-12.0, 4.5),
                (12.0, 4.5),
                (10.5, -9.0),
                (5.5, -2.0),
                (0.0, -10.5),
                (-5.5, -2.0),
                (-10.5, -9.0),
            ),
            fill="gold",
        ),
        Piece("rect", at=(0.0, 2.6), r=(23.0, 2.6), radius=1.2, fill="gold_dark", stroke="none"),
        Piece("ellipse", at=(-10.5, -9.0), r=(1.7, 1.7), fill="red", width=1.1),
        Piece("ellipse", at=(0.0, -10.5), r=(1.9, 1.9), fill="blue", width=1.1),
        Piece("ellipse", at=(10.5, -9.0), r=(1.7, 1.7), fill="red", width=1.1),
    )


def _beret() -> Pieces:
    """一顶歪向右边的贝雷帽：帽身是扁扁的一团，底下一圈帽檐，顶上一个小揪揪。"""
    return (
        Piece("ellipse", at=(0.0, 0.5), r=(13.5, 4.6), fill="blue_dark"),
        Piece("ellipse", at=(2.0, -3.6), r=(18.5, 9.4), fill="blue", rotate=-5.0),
        Piece("ellipse", at=(2.4, -12.4), r=(2.0, 1.5), fill="blue", width=1.3),
    )


def _straw_hat() -> Pieces:
    """一顶草帽：宽帽檐、圆帽顶、一圈红帽带。"""
    return (
        Piece("ellipse", at=(0.0, -3.4), r=(13.6, 10.2), fill="straw"),
        Piece("rect", at=(0.0, 0.2), r=(27.0, 4.2), radius=1.8, fill="red", stroke="none"),
        Piece("ellipse", at=(0.0, 1.8), r=(25.0, 6.4), fill="straw"),
    )


def _spectacles_front(span: float = 9.5, lens: str = "glass") -> Pieces:
    """正脸的圆框眼镜（猫那种两只眼睛都看得见的）：落点是两只眼睛的正中。"""
    return (
        Piece("line", points=((-span - 5.0, -1.0), (-span - 16.0, -3.4)), stroke="ink", width=1.6),
        Piece("line", points=((span + 5.0, -1.0), (span + 16.0, -3.4)), stroke="ink", width=1.6),
        Piece("ellipse", at=(-span, 0.0), r=(6.6, 7.2), fill=lens, stroke="ink", width=1.6),
        Piece("ellipse", at=(span, 0.0), r=(6.6, 7.2), fill=lens, stroke="ink", width=1.6),
        Piece("line", points=((-span + 5.8, -2.0), (span - 5.8, -2.0)), stroke="ink", width=1.6),
    )


def _spectacles_side(back: float, lens: str = "glass") -> Pieces:
    """侧脸的圆框眼镜（鸭、企鹅那种只看得见一只眼睛的）：落点就是那只眼睛；
    ``back`` 是镜腿往脑后伸多长。"""
    return (
        Piece("line", points=((-5.4, -1.0), (-back, -3.6)), stroke="ink", width=1.6),
        Piece("ellipse", r=(6.6, 7.2), fill=lens, stroke="ink", width=1.6),
    )


def _shades(pieces: Pieces, ats: Tuple[Tuple[float, float], ...]) -> Pieces:
    """墨镜：眼镜换成深色的镜片，再各添一道反光。"""
    dark = tuple(
        Piece(
            piece.kind,
            piece.at,
            piece.r,
            piece.points,
            "ink" if piece.fill == "glass" else piece.fill,
            piece.stroke,
            piece.width,
        )
        for piece in pieces
    )
    shine = tuple(
        Piece("line", points=((x - 2.6, y - 2.4), (x + 1.2, y - 3.2)), stroke="white", width=1.2)
        for x, y in ats
    )
    return dark + shine


def _bow_tie() -> Pieces:
    """一个领结：两片翅膀、当中一个结。落点是结。"""
    return (
        Piece("ellipse", at=(-5.8, 0.0), r=(5.8, 4.1), fill="red", rotate=-16.0),
        Piece("ellipse", at=(5.8, 0.0), r=(5.8, 4.1), fill="red", rotate=16.0),
        Piece("rect", r=(4.6, 4.6), radius=1.8, fill="red_dark"),
    )


_STRAP = ((30.0, 58.0), (46.0, 48.5), (62.0, 48.0), (78.0, 50.0))
"""肩带走的线（画面坐标）：从包口出来，贴着背脊往肩上走，尽头藏到头后面。
三只角色的背脊和头根差不多都在这条线上，所以共用一条。"""


def _backpack() -> Pieces:
    """一个小背包：包身画在角色后面、从身侧露出半边；肩带画在身前，贴着背脊往肩上走。
    只跟身子的配饰落点钉在坐标原点，图元的坐标就是画面坐标。"""
    under = (
        Piece("rect", at=(21.0, 70.0), r=(26.0, 36.0), radius=9.0, fill="teal", under=True),
        Piece(
            "rect",
            at=(21.0, 77.5),
            r=(18.0, 12.5),
            radius=5.0,
            fill="green_dark",
            under=True,
            width=1.3,
        ),
        Piece(
            "rect", at=(21.0, 53.0), r=(12.0, 6.0), radius=2.8, fill="brown", under=True, width=1.3
        ),
    )
    over = (
        Piece("line", points=_STRAP, stroke="outline", width=6.4),
        Piece("line", points=_STRAP, stroke="brown", width=3.6),
    )
    return under + over


_CAPE = (
    (34.0, 44.0),
    (58.0, 40.0),
    (94.0, 48.0),
    (106.0, 72.0),
    (110.0, 95.0),
    (96.0, 99.5),
    (72.0, 97.0),
    (46.0, 99.5),
    (14.0, 99.0),
    (8.0, 92.0),
    (20.0, 62.0),
)


def _cape() -> Pieces:
    """一件小披风：领口藏在头后面，两片摆从身子两侧垂到脚边、下摆起起伏伏，整个画在
    角色后面：露出后背那一大片、身前窄窄的一条和脚下的一截。"""
    return (
        Piece(
            "poly",
            points=_CAPE,
            smooth=True,
            fill="purple",
            under=True,
        ),
    )


def _badge() -> Pieces:
    """一枚圆徽章：金边的圆、奶白的芯、当中一颗小星，底下一小截缎带。
    落点在章心，缎带先画，让章压住上头那一截。"""
    return (
        Piece("poly", points=((-2.6, 4.2), (-0.4, 4.6), (-4.4, 9.8), (-6.6, 8.8)), fill="red"),
        Piece("poly", points=((2.6, 4.2), (0.4, 4.6), (4.4, 9.8), (6.6, 8.8)), fill="red_dark"),
        Piece("ellipse", r=(6.2, 6.2), fill="gold", stroke="gold_dark", width=1.4),
        Piece("ellipse", r=(4.5, 4.5), fill="cream"),
        Piece("poly", points=star_points((0.0, -0.3), 3.0, 1.4), fill="yellow"),
    )


def _item(
    accessory_id: str,
    slot: str,
    z: int,
    follow: str,
    zh: str,
    en: str,
    icon: str,
    unlock: Unlock,
    art: Mapping[str, Pieces],
    spots: Mapping[str, Tuple[float, ...]],
    offset: Tuple[float, float] = (0.0, 0.0),
    pinned: bool = False,
) -> Accessory:
    """登记表的一条：``art`` / ``spots`` 按角色 id 给各自的图样和落点；``"default"``
    的图样给没单独画过的角色，落点是它的头顶再挪 ``offset``。

    落点后面可以再跟一个数：这件在这个角色身上整个缩成多少（头小的角色，帽子小一号）。
    ``pinned`` 的（只跟身子的背包、披风）：图元是按画面坐标画的，落点钉在坐标原点。"""
    default = art["default"]
    fits = {
        cid: Fit(
            anchor=(0.0, 0.0) if pinned else spot[:2],
            scale=spot[2] if len(spot) > 2 else 1.0,
            art=art.get(cid, default),
        )
        for cid, spot in spots.items()
    }
    base = Fit(anchor=(0.0, 0.0), art=default) if pinned else Fit(offset=offset, art=default)
    return Accessory(
        id=accessory_id,
        slot=slot,
        z=z,
        follow=follow,
        zh=zh,
        en=en,
        icon=icon,
        default=base,
        fits=fits,
        unlock=unlock,
    )


def items() -> Tuple[Accessory, ...]:
    """平时能挑的那几件（节日那三件在 accessories.py）。先后的次序就是衣柜里的次序：
    一直就有的两件排最前（在那边登记），底下按「头一回」「节日」「等级」。

    落点是照着三只角色站着的样子量的（各自的绘制文件里有眼睛、头顶、项圈的坐标）：
    架在眼睛上的跟着 ``head_pivot`` 转，戴在头顶的落点比登记的头顶（耳朵之间）
    居中一点，领结落在各自的项圈、领结、围巾上。

    帽子顶上画布只留了十来个像素。鸭子的头小、站得又高，跳舞跳到最高的那几帧
    大小一样的帽子会探出画布：所以它的三顶帽子都小一号、往头顶上多坐一点
    （落点后头跟的那个数，见 ``_item``）。改帽子的大小和落点之后把每个姿势的
    每一帧都渲一遍，看帽顶贴没贴到画布上边（tests/test_wardrobe_items.py 守着）。
    """
    flower, crown, beret, straw, bow = _flower(), _crown(), _beret(), _straw_hat(), _bow_tie()
    star = (Piece("poly", points=star_points((0.0, 0.0), 6.2, 2.9), fill="yellow"),)
    eyes = {"cat": (90.0, 50.5), "duck": (98.0, 31.0), "penguin": (96.0, 33.0)}
    front, side = _spectacles_front(), _spectacles_side(22.0)
    spectacles = {"default": front, "cat": front, "duck": side, "penguin": side}
    shades = {
        cid: _shades(art, ((-9.5, 0.0), (9.5, 0.0)) if cid in ("default", "cat") else ((0.0, 0.0),))
        for cid, art in spectacles.items()
    }
    return (
        # ---- 头一回做成一件事 ----
        _item(
            "glasses",
            SLOT_FACE,
            40,
            FOLLOW_HEAD,
            "圆框眼镜",
            "Round glasses",
            "👓",
            Unlock(first="first_chat"),
            spectacles,
            eyes,
            offset=(0.0, 25.0),
        ),
        _item(
            "bow_tie",
            SLOT_NECK,
            12,
            FOLLOW_NECK,
            "小领结",
            "Bow tie",
            "🎀",
            Unlock(first="first_morph"),
            {"default": bow},
            # 猫：压在项圈和铃铛上；鸭：盖住它自己的蓝领结；企鹅：系在喙底下的围巾前面
            {"cat": (86.0, 74.5), "duck": (79.0, 53.5), "penguin": (93.0, 55.0)},
            offset=(-12.0, 10.0),
        ),
        _item(
            "star_clip",
            SLOT_HEAD,
            15,
            FOLLOW_HEAD,
            "星星发夹",
            "Star clip",
            "⭐",
            Unlock(first="first_midnight"),
            {"default": star},
            # 都别在朝后那只耳朵（呆毛）的根上；猫的妹妹左耳根有自己的蝴蝶结，别到右耳
            {"cat": (111.0, 23.0), "duck": (75.0, 15.5), "penguin": (75.0, 20.0)},
            offset=(-13.0, 7.0),
        ),
        _item(
            "sunglasses",
            SLOT_FACE,
            41,
            FOLLOW_HEAD,
            "墨镜",
            "Sunglasses",
            "🕶️",
            Unlock(first="first_festival"),
            shades,
            eyes,
            offset=(0.0, 25.0),
        ),
        # ---- 陪它过过节 ----
        _item(
            "flower",
            SLOT_HEAD,
            15,
            FOLLOW_HEAD,
            "小花",
            "Little flower",
            "🌸",
            Unlock(festival="valentine"),
            {"default": flower},
            # 猫别在右耳根，鸭和企鹅别在头顶靠后的地方（脸在那一边，别挡着）
            {"cat": (105.0, 23.0), "duck": (75.0, 20.0), "penguin": (76.0, 24.0)},
            offset=(-14.0, 9.0),
        ),
        _item(
            "crown",
            SLOT_HEAD,
            20,
            FOLLOW_HEAD,
            "小皇冠",
            "Little crown",
            "👑",
            Unlock(festival="lantern_festival"),
            {"default": crown},
            {
                "cat": (90.0, 15.0),
                "duck": (92.0, 11.5, 0.85),
                "penguin": (91.0, 13.5),
            },
        ),
        # ---- 陪着陪着就熟了 ----
        _item(
            "backpack",
            SLOT_BACK,
            5,
            FOLLOW_BODY,
            "小背包",
            "Little backpack",
            "🎒",
            Unlock(level=3),
            {"default": _backpack()},
            {},
            pinned=True,
        ),
        _item(
            "beret",
            SLOT_HEAD,
            20,
            FOLLOW_HEAD,
            "贝雷帽",
            "Beret",
            "🧢",
            Unlock(level=4),
            {"default": beret},
            {
                "cat": (89.0, 15.5),
                "duck": (92.0, 12.5, 0.85),
                "penguin": (91.0, 14.5),
            },
        ),
        _item(
            "straw_hat",
            SLOT_HEAD,
            20,
            FOLLOW_HEAD,
            "小草帽",
            "Straw hat",
            "👒",
            Unlock(level=5),
            {"default": straw},
            {
                "cat": (90.0, 16.5),
                "duck": (92.0, 13.0, 0.85),
                "penguin": (91.0, 15.0),
            },
        ),
        _item(
            "cape",
            SLOT_BACK,
            4,
            FOLLOW_BODY,
            "小披风",
            "Little cape",
            "🦸",
            Unlock(level=6),
            {"default": _cape()},
            {},
            pinned=True,
        ),
        # ---- 一起数过的日子 ----
        _item(
            "hundred_badge",
            SLOT_NECK,
            12,
            FOLLOW_NECK,
            "常驻徽章",
            "Resident badge",
            "🏵️",
            Unlock(story="ch6_badge"),
            {"default": _badge()},
            # 三只都别在胸口：领结落点再往下一点，不挡项圈和铃铛
            {"cat": (87.5, 76.0), "duck": (80.0, 61.5), "penguin": (93.5, 63.5)},
            offset=(-11.0, 18.0),
        ),
    )


for _item_ in items():
    register(_item_)
