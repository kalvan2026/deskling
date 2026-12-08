"""角色注册表。导入这个包，内置角色就都登记好了。

新增角色::

    from deskling.characters.base import Character, Lines, Variant, register

    register(Character(id="fox", name="狐狸", emoji="🦊", variants=(...,),
                       draw=draw_fox, lines=Lines(...)))

把角色写成一个文件放进这个目录，再到下面 import 它。完整步骤见 docs/EXTENSION.md。
"""

# 内置角色。新增的角色在这里 import。
from deskling.characters import cat, duck, penguin  # noqa: E402,F401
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
