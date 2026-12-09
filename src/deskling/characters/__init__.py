"""角色注册表。导入这个包，内置角色就都登记好了。

加一只角色有两条路。大多数时候不用写代码：写一个资源包（一份 JSON 配上几句台词），
圆润的团子、尖耳朵、大尾巴、口鼻都写得出来，入门看 docs/MAKE_CHARACTER.md，
字段看 docs/EXTENSION.md 的「资源包」一节。

造型是代码画出来的才走这里::

    from deskling.characters.base import Character, Lines, Variant, register

    register(Character(id="bunny", name="兔子", emoji="🐰", variants=(...,),
                       draw=draw_bunny, lines=Lines(...)))

把角色写成一个文件放进这个目录，再到下面 import 它。完整步骤见 docs/EXTENSION.md。
"""

# 内置角色：新增的角色在这里 import。
# 内置配饰导入这个包就登记好了：节日那三件在 accessories.py，平时能挑的在 wardrobe_items.py。
from deskling.characters import accessories, cat, duck, penguin, wardrobe_items  # noqa: E402,F401
from deskling.characters.base import (  # noqa: F401
    DEFAULT_CHARACTER_ID,
    Character,
    CharacterError,
    Lines,
    Variant,
    default,
    find,
    get,
    ids,
    register,
    registered,
)

__all__ = [
    "Character",
    "CharacterError",
    "Lines",
    "Variant",
    "register",
    "get",
    "find",
    "ids",
    "default",
    "registered",
    "DEFAULT_CHARACTER_ID",
]
