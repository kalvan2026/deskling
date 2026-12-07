"""合成一帧：地面阴影 + 造型（+ 节日配饰）。"""

from typing import Optional

from PySide6.QtGui import QColor, QPainter

from deskling.characters.base import Character
from deskling.layout import ART_DX, ART_DY, GROUND
from deskling.render.accessories import draw_accessory
from deskling.render.primitives import ell, no_pen


def draw_pet(
    p: QPainter, character: Character, pose: dict, variant: str, accessory: Optional[str] = None
) -> None:
    """在逻辑画布上画完整的一帧（阴影 + 桌宠）。

    角色按画面坐标画（地面 y = GROUND），先整体平移进画布中央：旋转、跳跃、
    甩尾巴的余量都留在画布里，不再被边缘裁掉。

    ``accessory`` 是节日配饰名（比如 ``santa_hat``）。它画在角色之后、同一个
    变换里，所以跟着一起呼吸和歪头。趴着睡觉时不戴（睡着就不戴帽子了），
    角色没登记帽子落点（``hat_anchor``）的也不戴。
    """
    p.translate(ART_DX, ART_DY)
    # 阴影(不随旋转/跳跃)
    lift = max(0.0, -pose["dy"])
    shadow = QColor(40, 34, 40)
    shadow.setAlpha(max(18, 46 - int(lift * 3)))
    no_pen(p)
    p.setBrush(shadow)
    ell(p, 62, GROUND + 3, 42 - lift * 0.6, 5.5)

    p.save()
    p.translate(62, GROUND)
    p.rotate(pose["rot"])
    p.translate(0, pose["dy"])
    p.scale(1.0, pose["br"])
    p.translate(-62, -GROUND)
    character.draw(p, pose, variant)
    anchor = character.hat_anchor
    if accessory and anchor is not None and not pose["lying"]:
        draw_accessory(p, accessory, anchor[0], anchor[1])
    p.restore()
