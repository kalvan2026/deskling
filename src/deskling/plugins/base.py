"""集成是什么：随程序带来的一个小模块，把外面的事递给桌宠。

一个集成只做三件事，接口也就只有这三样：

- **能力**（``permissions``）：它要碰你的什么。只能从 :data:`PERMISSIONS` 里挑，
  每一项都有一句给人看的说明，挨着设置里的开关写出来。按键、鼠标、屏幕、窗口标题
  永远不在里头（:data:`FORBIDDEN`）——那是隐私红线上划掉的。
- **状态**：它自己此刻怎么样（``status``：好好跑着、等你先选个文件夹、系统没给权限），
  和它知道的外面此刻是什么样（``fact``：在放音乐、外面在下雨）。
- **事件**：它关心桌宠的哪些事（``watches``，只听得到桌宠自己的 ``pet.*``），和它
  要告诉桌宠的时刻（``moment``：你刚提交了一次、放到了一首没听过的歌）。

它还可以问你几样东西（``settings``：哪个仓库、哪个城市），你答的存进 ``config.json`` 的
``plugins`` 段，宿主在起它之前洗一遍再递给它（``values``）。

集成的代码跑在它自己的线程里（见 ``host.py``）：``start``、``poll``、``on_event``、
``stop`` 都不在界面线程上调用，慢一点、卡住、抛异常都只到它自己为止。
界面线程只会调 ``answer``，所以那一个必须立刻返回。

**只有内置的。** 这里不加载任何外部可执行代码；资源包照旧只能是纯数据
（docs/EXTENSION.md）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from string import Formatter
from typing import Any, Dict, Mapping, Optional, Tuple

from deskling.core import i18n

# ---------------------------------------------------------------- 能力（权限）

PERM_FILES = "files"
PERM_SYSTEM = "system"
PERM_NETWORK = "network"
PERM_LOCATION = "location"


@dataclass(frozen=True)
class Permission:
    """一种权限。名字和说明是界面词条：``plug_perm_<id>``、``plug_perm_<id>_why``。
    说明只此一份：设置窗口里挨着开关写的、隐私中心里列的，取的都是这两句。"""

    id: str

    def title(self, language: Optional[str] = None) -> str:
        return i18n.translated("plug_perm_" + self.id, language or i18n.language())

    def why(self, language: Optional[str] = None) -> str:
        return i18n.translated("plug_perm_" + self.id + "_why", language or i18n.language())


# 集成能要的全部权限。顺序就是在设置窗口和隐私中心里列出来的顺序。
PERMISSIONS: Tuple[Permission, ...] = (
    Permission(PERM_FILES),
    Permission(PERM_SYSTEM),
    Permission(PERM_NETWORK),
    Permission(PERM_LOCATION),
)

# 永远不开放的几样：隐私红线上写着不记录按键、鼠标轨迹、屏幕内容和窗口标题。
# 列在这里是为了让「哪天有人往 PERMISSIONS 里添了一条」成为一件过不了测试的事。
FORBIDDEN: Tuple[str, ...] = ("keys", "mouse", "screen", "window_titles")

# ---------------------------------------------------------------- 状态

OFF = "off"  # 开关关着：一行代码都不跑
STARTING = "starting"  # 刚打开，还没起来
ACTIVE = "active"  # 好好跑着
SETUP = "setup"  # 等你先做一步：选个文件夹、填个城市
DENIED = "denied"  # 权限没给：系统的，或者你自己的
UNAVAILABLE = "unavailable"  # 这会儿做不了：离线、服务不通、这个系统上没有
FAILED = "failed"  # 它自己出错了：这一次运行里不再起来

# 安静地缺失：它在，但什么都不做、不出声，桌宠和没有这个功能时一模一样
QUIET: Tuple[str, ...] = (SETUP, DENIED, UNAVAILABLE)
# 到了这几样，这条集成的线程就收工：宿主不再来问，等你改了什么（或者重启）才重来
# 「这会儿做不了」不算收工：那种隔很久再看一眼，网接上了、服务回来了它自己就接上
SETTLED: Tuple[str, ...] = (OFF, SETUP, DENIED, FAILED)
LEVELS: Tuple[str, ...] = (OFF, STARTING, ACTIVE, SETUP, DENIED, UNAVAILABLE, FAILED)

_ARG_MAX = 64  # 说明里填的参数，文字最长这么多


def _tidy_args(args: Mapping[str, Any]) -> Mapping[str, Any]:
    out = {}
    for key, value in args.items():
        if isinstance(value, (bool, int)):
            out[key] = value
        elif isinstance(value, float):
            out[key] = value if value == value else 0
        elif isinstance(value, str):
            out[key] = value[:_ARG_MAX]
    return out


def _filled(text: str) -> bool:
    """一句话里没有剩下没填上的 ``{占位符}``。"""
    try:
        return not any(field for _, field, _, _ in Formatter().parse(text) if field)
    except ValueError:  # 括号落单了
        return False


@dataclass(frozen=True)
class Status:
    """集成此刻的状态。

    ``note`` 是一句说明的词条（可省），``args`` 是填进那句话里的东西（文字和数字）；
    ``detail`` 是给程序看的短码，比如被拒的是哪一项权限（``"calendar"``），
    界面不直接显示它。
    """

    level: str = OFF
    note: Optional[str] = None
    args: Mapping[str, Any] = field(default_factory=dict)
    detail: str = ""

    @property
    def quiet(self) -> bool:
        return self.level in QUIET

    def text(self, language: Optional[str] = None) -> str:
        """那句说明。集成自己写了就按它写的；没写、或者写的那句参数对不上，就按状态说一句通用的。"""
        where = language or i18n.language()
        text = self.note if self.note else ""
        if text:
            said = i18n.translated(text, where, **_tidy_args(self.args))
            if _filled(said):
                return said
        return i18n.translated("plug_state_" + self.level, where)


# ---------------------------------------------------------------- 它问你什么

TEXT = "text"  # 一行字：城市名
PATH = "path"  # 一个文件或文件夹：待办文件、日历文件
CHOICE = "choice"  # 几个里挑一个
LINES = "lines"  # 好几行字，一行一条：仓库的路径
# 不要往这里加「令牌」这样的种类：它得明文存进 config.json，导出配置时还得记得打码。
# 真有集成要用，把这两件事一起想清楚了再加
KINDS: Tuple[str, ...] = (TEXT, PATH, CHOICE, LINES)

PICK_FILE = "file"  # 要的是一个文件：待办文件、日历文件
PICK_FOLDER = "folder"  # 要的是一个文件夹：一个仓库
_PICKS = (PICK_FILE, PICK_FOLDER)

TEXT_MAX = 200  # 一行字最长这么多
PATH_MAX = 1024  # 一个路径最长这么多
ITEMS_MAX = 64  # 「好几行」最多这么多行
_SETTING_KEY = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_CHOICE_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


@dataclass(frozen=True)
class Setting:
    """一条集成问你的一样东西。名字和说明是界面词条：``plug_set_<id>_<key>``、
    ``plug_set_<id>_<key>_why``；挑一个的时候每个选项各有一句 ``plug_opt_<id>_<key>_<选项>``。

    ``default`` 是你还没答的时候它用的值；``kind`` 是 ``lines`` 时默认值是一个列表。
    ``pick`` 只对 ``path`` 有用：旁边那颗「选…」打开的是选文件还是选文件夹的对话框。
    """

    key: str
    kind: str = TEXT
    default: Any = None
    choices: Tuple[str, ...] = ()
    max_items: int = 16
    pick: str = PICK_FILE

    def title(self, plugin_id: str, language: Optional[str] = None) -> str:
        return i18n.translated(f"plug_set_{plugin_id}_{self.key}", language or i18n.language())

    def why(self, plugin_id: str, language: Optional[str] = None) -> str:
        return i18n.translated(f"plug_set_{plugin_id}_{self.key}_why", language or i18n.language())

    def option_name(self, plugin_id: str, choice: str, language: Optional[str] = None) -> str:
        return i18n.translated(
            f"plug_opt_{plugin_id}_{self.key}_{choice}", language or i18n.language()
        )


def _one_line(value: Any, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def value_of(setting: Setting, raw: Any) -> Any:
    """一样东西的值按声明洗一遍：对不上类型的，回它声明的默认值。"""
    if setting.kind == CHOICE:
        return raw if isinstance(raw, str) and raw in setting.choices else setting.default
    if setting.kind == LINES:
        lines: list = []
        for item in raw if isinstance(raw, (list, tuple)) else ():
            line = _one_line(item, PATH_MAX)
            if line and line not in lines:
                lines.append(line)
        limit = setting.max_items if isinstance(setting.max_items, int) else 16
        return lines[: max(1, limit)]
    limit = PATH_MAX if setting.kind == PATH else TEXT_MAX
    text = _one_line(raw, limit)
    return text if text else _one_line(setting.default, limit)


def values_of(integration: Any, raw: Any) -> Dict[str, Any]:
    """一条集成问的全部东西的值：``{键: 值}``。没答的、答得不像样的，都是它声明的默认值。"""
    given = raw if isinstance(raw, Mapping) else {}
    out: Dict[str, Any] = {}
    for setting in getattr(integration, "settings", ()):
        default = (
            list(setting.default) if isinstance(setting.default, (list, tuple)) else setting.default
        )
        out[setting.key] = value_of(setting, given.get(setting.key, default))
    return out


def same_values(one: Any, other: Any) -> bool:
    """两份值是不是一样的（宿主拿它判断要不要把一条集成重起）。"""
    return json.dumps(one, sort_keys=True, ensure_ascii=False) == json.dumps(
        other, sort_keys=True, ensure_ascii=False
    )


# ---------------------------------------------------------------- 集成本身

_ID = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
_EVENT = re.compile(r"^pet\.[a-z][a-z0-9_.]{0,47}$")


def problems_of(integration: Any) -> Tuple[str, ...]:
    """一条集成的声明哪里不合规。空元组就是没问题。

    宿主登记之前都会过一遍这一关：内置的集成在定义类的时候就过（见 ``__init_subclass__``），
    所以写错了在测试里就露馅；宿主再查一遍，是为了任何地方都不留「声明错了却照跑」的口子。
    """
    if not isinstance(integration, type) or not issubclass(integration, Integration):
        return ("不是一个集成类",)
    found = []
    plugin_id = getattr(integration, "id", "")
    if not isinstance(plugin_id, str) or not _ID.match(plugin_id):
        found.append("id 要是 2 到 32 个小写字母、数字、下划线，字母开头")
    known = {permission.id for permission in PERMISSIONS}
    for permission in getattr(integration, "permissions", ()):
        if permission in FORBIDDEN:
            found.append(f"权限 {permission} 永远不开放")
        elif permission not in known:
            found.append(f"不认识的权限 {permission}")
    for event_type in getattr(integration, "watches", ()):
        if not isinstance(event_type, str) or not _EVENT.match(event_type):
            found.append(f"只能听桌宠自己的事件（pet.*），不认 {event_type}")
    keys = set()
    for setting in getattr(integration, "settings", ()):
        if not isinstance(setting, Setting) or not _SETTING_KEY.match(setting.key or ""):
            found.append("设置的键要是 2 到 32 个小写字母、数字、下划线，字母开头")
            continue
        if setting.key in keys:
            found.append(f"设置 {setting.key} 问了两回")
        keys.add(setting.key)
        if setting.kind not in KINDS:
            found.append(f"设置 {setting.key} 的种类不认识")
        elif setting.kind == CHOICE and (
            len(setting.choices) < 2
            or any(not isinstance(c, str) or not _CHOICE_ID.match(c) for c in setting.choices)
        ):
            found.append(f"设置 {setting.key} 要挑的话，至少给两个像样的选项")
        elif setting.kind == CHOICE and setting.default not in setting.choices:
            found.append(f"设置 {setting.key} 的默认值得是选项里的一个")
        if setting.pick not in _PICKS or (setting.pick != PICK_FILE and setting.kind != PATH):
            found.append(f"设置 {setting.key} 只有路径分选文件还是选文件夹")
    interval = getattr(integration, "poll_interval", 60.0)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not interval > 0:
        found.append("poll_interval 要是正数")
    return tuple(found)


class Bridge:
    """宿主递给集成的那一小截线头。集成只能经它往里递东西，摸不到桌宠本身。

    这只是个样子（协议）；真的那一个在 ``host.py`` 里，每个集成各有一根。
    """

    def fact(self, plugin_id: str, name: str, value: Any, ttl: Optional[float]) -> None:
        raise NotImplementedError

    def clear_fact(self, plugin_id: str, name: str) -> None:
        raise NotImplementedError

    def moment(self, plugin_id: str, kind: str, data: Mapping[str, Any]) -> None:
        raise NotImplementedError


class Integration:
    """所有集成的底子。写一个集成就是继承它，填上声明，覆写下面「集成自己写的」几样。"""

    id: str = ""  # 唯一的名字：小写字母、数字、下划线。事实和事件都挂在它下面
    permissions: Tuple[str, ...] = ()  # 它要碰你的什么，见 PERMISSIONS
    watches: Tuple[str, ...] = ()  # 关心桌宠的哪些事件，比如 ("pet.state_changed",)
    poll_interval: float = 60.0  # 隔多久看一眼外面（秒）。宿主给设了下限
    settings: Tuple[Setting, ...] = ()  # 它问你什么；你答的在实例的 ``values`` 里

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        problems = problems_of(cls)
        if problems:
            raise ValueError(f"集成 {cls.__name__} 的声明不合规：{'；'.join(problems)}")

    def __init__(
        self, bridge: Optional[Bridge] = None, values: Optional[Mapping[str, Any]] = None
    ) -> None:
        self.status = Status(OFF)
        self._bridge = bridge
        # 你答的东西（宿主已经按声明洗过）：``self.values["city"]``
        self.values: Dict[str, Any] = values_of(self, values)

    @classmethod
    def current_values(cls, raw: Any) -> Dict[str, Any]:
        """把你答的（``config.json`` 里那一段）洗成这条集成用的值；没答的就是默认值。"""
        return values_of(cls, raw)

    # ------------------------------------------------------------ 集成自己写的
    # start / poll / on_event / stop 跑在集成的线程里，慢一点没关系；
    # answer 跑在界面线程里，必须立刻返回。

    def start(self, now: float) -> None:
        """你打开了它。默认什么都不查，直接算跑起来了。要做先决条件检查的集成覆写它：
        条件不够就把状态设成 setup / denied / unavailable——那之后宿主不再来问。"""
        self.set_status(ACTIVE)

    def poll(self, now: float) -> None:
        """隔一阵看一眼外面：有新情况就 ``fact`` / ``moment`` 递进来。"""

    def on_event(self, event: Any) -> None:
        """它 ``watches`` 里列了的桌宠事件发生了（``core.events.Event``）。"""

    def stop(self) -> None:
        """它要收工了：关掉的、出错的、程序退出的，都会走到这里（在它的线程里）。"""

    def answer(self, question: str, now: float) -> Optional[str]:
        """你问它一句（「下一场会是几点」）。答得上给一句话，答不上给 None。
        只能拿上一次 ``poll`` 攒下的现成答案，不许在这儿做慢事。"""
        return None

    # ------------------------------------------------------------ 给集成用的

    def set_status(self, level: str, note: Optional[str] = None, **args: Any) -> None:
        """改自己的状态。``note`` 是一句说明的词条，``args`` 填进那句话里。"""
        # 写了不认识的状态，按「出错了」算：界面上不会冒出一个词都没有的东西
        self.status = Status(level if level in LEVELS else FAILED, note, args)

    def fact(self, name: str, value: Any, ttl: Optional[float] = None) -> None:
        """告诉桌宠外面现在怎么样：``music.playing``、``weather.sky``。

        值只能是小块的纯数据（文字、数字、是/否，或者由它们拼成的一层列表和字典），
        别的会被当成「没有」。``ttl`` 写了就是这件事还能作数多久——集成要是忽然不出声了，
        事实到了点自己就散，桌宠回到平常的样子；不写就一直留着，直到你来改或撤。
        """
        if self._bridge is not None:
            self._bridge.fact(self.id, name, value, ttl)

    def clear_fact(self, name: str) -> None:
        """撤掉一条事实（音乐停了）。"""
        if self._bridge is not None:
            self._bridge.clear_fact(self.id, name)

    def moment(self, kind: str, **data: Any) -> None:
        """告诉桌宠「此刻发生了一件事」：``moment("commit")``。

        发上事件总线，名字是 ``plugin.<id>.<kind>``（``kind`` 用小写字母、数字、下划线）。
        ``data`` 只带文字和数字，最多几项；**不要往里放主人的内容**——事件总线上的
        东西只说时间和状态。怎么反应由行为那边（``behavior/``）按分寸定，集成不管。
        """
        if self._bridge is not None:
            self._bridge.moment(self.id, kind, data)

    # ------------------------------------------------------------ 给界面用的

    @classmethod
    def display_name(cls, language: Optional[str] = None) -> str:
        """设置窗口和隐私中心里写的名字：词条 ``plug_name_<id>``。"""
        return i18n.translated("plug_name_" + cls.id, language or i18n.language())

    @classmethod
    def summary(cls, language: Optional[str] = None) -> str:
        """一句话说它干什么：词条 ``plug_what_<id>``。"""
        return i18n.translated("plug_what_" + cls.id, language or i18n.language())


__all__ = [
    "ACTIVE",
    "CHOICE",
    "Bridge",
    "DENIED",
    "FAILED",
    "FORBIDDEN",
    "Integration",
    "KINDS",
    "LEVELS",
    "LINES",
    "OFF",
    "PERM_FILES",
    "PERM_LOCATION",
    "PERM_NETWORK",
    "PERM_SYSTEM",
    "PERMISSIONS",
    "PATH",
    "PICK_FILE",
    "PICK_FOLDER",
    "Permission",
    "QUIET",
    "SETTLED",
    "SETUP",
    "Setting",
    "STARTING",
    "Status",
    "TEXT",
    "UNAVAILABLE",
    "problems_of",
    "same_values",
    "value_of",
    "values_of",
]
