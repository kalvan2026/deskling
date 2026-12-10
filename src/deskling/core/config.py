"""配置：内置默认值 → 用户 config.json → 环境变量，后者覆盖前者。

配置文件在应用主目录下（位置见 paths.app_home，默认 macOS 是
``~/Library/Application Support/deskling/config.json``）。
样例见仓库根目录的 ``config.example.json``。

每一项都能在设置窗口里改，改了立刻生效；设置窗口里还能把配置导出成一份同种写法的
文件、再导入回来（见文末「配置带得走」）。手改文件的话，改完要重启才生效。

环境变量：

``DESKLING_API_KEY`` / ``DESKLING_API_BASE`` / ``DESKLING_MODEL``
    覆盖 ``ai`` 段的对应字段。只想临时试一下、不想写文件时用。
"""

from __future__ import annotations

import codecs
import contextlib
import copy
import json
import logging
import math
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from deskling.ai import providers
from deskling.core import paths

log = logging.getLogger(__name__)

ENV_API_KEY = "DESKLING_API_KEY"
ENV_API_BASE = "DESKLING_API_BASE"
ENV_MODEL = "DESKLING_MODEL"

DEFAULT_PROVIDER = "zhipu"  # 默认那家服务商（预设表见 ai/providers.py）
DEFAULT_API_BASE = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
DEFAULT_MODEL = "glm-4-flash"

# 气泡字号的三档：小、中、大（设置里选）。数值见 ui/fonts.py
TEXT_SIZES = ("s", "m", "l")

# 已认识的配置项。多出来的键会记进 AppConfig.warnings，方便发现拼写错误。
KNOWN_KEYS = {
    "ai": {
        "enabled",
        "provider",
        "api_base",
        "model",
        "api_key",
        "max_tokens",
        "reply_max_chars",
        "timeout_sec",
        "daily_lines_enabled",
        "daily_lines_count",
        "extra_body",
    },
    "behavior": {
        "nap_chance",
        "random_call_interval",
        "festivals_enabled",
        "hourly_line_budget",
        "line_dedup_enabled",
        "quiet_hours_start",
        "quiet_hours_end",
        "focus_mode",
        "return_ritual",
        "bedtime_enabled",
        "bedtime_weekday",
        "bedtime_weekend",
        "memory_enabled",
        "weekly_report",
    },
    "sleep": {"auto_min", "auto_max", "idle_sleep_sec"},
    "health": {"sitting", "water", "eyes"},
    "ui": {"language", "text_size", "high_contrast"},
    "hotkeys": {"enabled", "come", "pat", "chat", "mute", "palette", "ignore_fullscreen"},
    "update": {"auto_check"},
    "packs": {"enabled"},
    "plugins": {"enabled", "settings"},
    "sound": {"volume", "voice"},
    "pomodoro": {"work_min", "break_min"},
    "home": {"enabled", "hidden", "screen", "corner"},
}
# 0.1 之前的配置是平铺的，这些键现在归到 ai 段。
LEGACY_FLAT_KEYS = {
    "api_base": "api_base",
    "model": "model",
    "api_key": "api_key",
    "count": "daily_lines_count",
}

_PLACEHOLDER_WORDS = {
    "api key",
    "apikey",
    "your api key",
    "your key",
    "sk",
    "sk xxx",
    "xxx",
    "placeholder",
    "changeme",
    "todo",
    "none",
    "null",
}


def is_placeholder(value: Any) -> bool:
    """API Key 是不是没填（空、样例值、「请填…」之类）。"""
    text = str(value or "").strip()
    if not text:
        return True
    if "填" in text:  # 「在这里填你的 Key」
        return True
    if text.startswith("<") and text.endswith(">"):
        return True
    if text.startswith(("sk-xxx", "sk-xxxx", "sk-your", "your")):
        return True
    normalized = text.lower().replace("_", " ").replace("-", " ")
    return normalized in _PLACEHOLDER_WORDS


def _float(value: Any, default: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    return bool(value)


def _int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(result, lo), hi)


@dataclass(frozen=True)
class AIConfig:
    enabled: bool = True
    # 哪家服务商（ai/providers.py 里的预设 id）。只认 provider、不写地址时用预设的地址和模型
    provider: str = DEFAULT_PROVIDER
    api_base: str = DEFAULT_API_BASE
    model: str = DEFAULT_MODEL
    api_key: str = ""
    # 单次回复的 token 预算。默认不设（None）：按台词长度自动推（字数×2+800，
    # 思考型模型的思考也计在内，余量给足免得正文被思考吃光）。想手动控制的在设置
    # 窗口「高级」里填一个数（64 到 8192）；文件里写 null（或者不写）就是自动。
    max_tokens: Optional[int] = None
    # 模型一次最多说多少个字（提示词和截断都跟着它走）。气泡只显示前三行，
    # 更长的内容用右键「复制上一句话」拿全文。
    reply_max_chars: int = 100
    timeout_sec: float = 60.0  # 思考型模型写一段话经常超过半分钟，25 秒太紧
    daily_lines_enabled: bool = True
    daily_lines_count: int = 15
    # 随请求体一起发送的额外字段。智谱要显式关掉深度思考，否则思考会吃光
    # max_tokens；别家 OpenAI 兼容接口多半不认识这个字段，所以默认只对智谱发。
    extra_body: Mapping[str, Any] = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        """能不能调 AI：开着，且 Key 看起来是真的。地址指向本机（Ollama、LM Studio
        这类本地模型）时不用 Key：请求不出这台电脑。"""
        return self.enabled and (
            providers.is_local(self.api_base) or not is_placeholder(self.api_key)
        )

    @property
    def local(self) -> bool:
        """模型跑在这台电脑上：对话不联网。"""
        return providers.is_local(self.api_base)

    @property
    def effective_max_tokens(self) -> int:
        """真正发给接口的回复预算：显式配置优先，否则按台词长度自动推。

        中文一个字大约一到两个 token，再算上 JSON 包装；思考型模型的思考
        也从这份预算里出，所以余量固定加 800。100 字 → 1000。
        """
        if self.max_tokens is not None:
            return self.max_tokens
        return self.reply_max_chars * 2 + 800


@dataclass(frozen=True)
class BehaviorConfig:
    nap_chance: float = 0.2  # 发呆结束后睡着的概率（0~1）
    random_call_interval: float = 150.0  # 随机自言自语叫声的最小间隔（秒）
    festivals_enabled: bool = True  # 节日模式总开关（配饰、氛围、节日剧情、节日互动）
    # ---- 回应策略：什么时候该说、什么时候闭嘴 ----
    hourly_line_budget: int = 2  # 每小时最多主动冒泡几次；0 = 不限
    line_dedup_enabled: bool = True  # 同一句话一天只说一次
    quiet_hours_start: str = ""  # 免打扰时段（"HH:MM"，留空关闭）：不冒泡、不出声
    quiet_hours_end: str = ""
    focus_mode: bool = True  # 主人连续工作时自动安静下来（专注模式）
    # 主人回来时按离开时长迎接。关掉只是它不迎上来；pet.owner_returned 事件照发
    return_ritual: bool = True
    # ---- 深夜作息 ----
    bedtime_enabled: bool = True  # 关掉之后深夜的行为和白天完全一样
    bedtime_weekday: str = "23:30"  # 工作日就寝时间（"HH:MM"）
    bedtime_weekend: str = "00:30"  # 周末就寝时间（周五、周六晚上）
    # ---- 记忆 ----
    memory_enabled: bool = True  # 记住主人说过的事（只存本地）
    weekly_report: bool = True  # 每周最多一张小报（上一周你们处得怎么样）


@dataclass(frozen=True)
class SoundConfig:
    """叫声与呼噜的音量（0~1）。免打扰时段里一律不出声，和音量无关。

    ``voice`` 是「把它的话读出来」（系统语音合成）：默认关，开了才会在气泡出现时
    出声，音高语速随角色不同（audio/tts.py 的 ``VOICE_SPECS``）。"""

    volume: float = 1.0
    voice: bool = False


@dataclass(frozen=True)
class PomodoroConfig:
    """番茄钟时长（分钟）。"""

    work_min: int = 25
    break_min: int = 5


@dataclass(frozen=True)
class SleepConfig:
    auto_min: float = 12.0  # 随机小憩时长下限（秒）
    auto_max: float = 20.0  # 随机小憩时长上限（秒）
    idle_sleep_sec: float = 300.0  # 键鼠空闲多久后自己睡下（秒），0 = 关闭


@dataclass(frozen=True)
class HealthConfig:
    """健康提醒：久坐、喝水、护眼。全部默认关——提醒本身是好意，不合时宜就是打扰，
    要它开口才开。每种一小时最多一次，专注和免打扰里不说（behavior 层管）。"""

    sitting: bool = False  # 久坐提醒：到点伸个懒腰，邀你一起起来晃晃
    water: bool = False  # 喝水提醒：到点低头抿一口，你也抿一口
    eyes: bool = False  # 护眼提醒：到点望向远处，你也看看远处


@dataclass(frozen=True)
class UIConfig:
    """界面偏好。language: auto 跟随系统，或 "zh" / "en"。
    text_size 是气泡字号的三档（s / m / l），high_contrast 是高对比气泡。"""

    language: str = "auto"
    text_size: str = "m"
    high_contrast: bool = False


@dataclass(frozen=True)
class HotkeysConfig:
    """全局快捷键：召唤、摸一下、对话、静音、命令面板。默认关着——登记全局组合键会一直
    占着它，别的程序就用不了这个组合了，用户打开开关才登记。空串表示这个动作不设快捷键。

    ``ignore_fullscreen`` 是「游戏全屏时不触发」：前台是一个全屏应用的时候，全局快捷键
    一个都不响应（全屏游戏里弹窗口、把宠物叫走都会把人吓一跳）。开关跟着快捷键的总开关走。"""

    enabled: bool = False
    come: str = "Ctrl+Alt+Shift+D"
    pat: str = "Ctrl+Alt+Shift+P"
    chat: str = "Ctrl+Alt+Shift+C"
    mute: str = "Ctrl+Alt+Shift+M"
    palette: str = "Ctrl+Alt+Shift+K"
    ignore_fullscreen: bool = True


@dataclass(frozen=True)
class UpdateConfig:
    """检查更新。联网是隐私红线上的动作：默认不查，auto_check 打开才会在
    后台定期向 GitHub 问一句最新版本号（每天最多一次）。"""

    auto_check: bool = False


@dataclass(frozen=True)
class PacksConfig:
    """资源包启用清单：只有列在 enabled 里的包才会被加载，扫到但没列的
    不生效——包会覆盖台词、改变外观，「丢进文件夹就悄悄生效」太主动了。
    列表里的 id 现在不存在也无害（包被删了就跳过），原样保留，用户不用
    手改配置就能在包回来时继续生效。"""

    enabled: tuple = ()


# 小窝能放的两个角：屏幕的左下角、右下角（它只沿着屏幕下沿走）
HOME_CORNERS = ("left", "right")
_HOME_SCREEN_MAX = 80  # 配置里屏幕名字的最大长度：只是认屏幕用的，不用长篇大论


@dataclass(frozen=True)
class HomeConfig:
    """小窝：屏幕角落里的垫子、食盆和玩具，困了自己回去睡。默认没有——想养才点一下。

    enabled 是有没有小窝；hidden 是暂时收起来（设置都留着，从右键菜单里找回来）。
    screen 是那块屏幕的名字（空串 = 主屏幕；名字找不到就回主屏幕）。
    corner 是左下角（left）还是右下角（right）。在右键菜单里改，不进设置窗口。"""

    enabled: bool = False
    hidden: bool = False
    screen: str = ""
    corner: str = "right"


@dataclass(frozen=True)
class PluginsConfig:
    """集成（plugins/）的开关：只有列在 enabled 里的才会起来，默认一个都没有——
    集成要碰你的东西（读文件夹、联网、问系统），每一项都得你亲手打开才算数。"""

    enabled: tuple = ()
    # 各条集成自己问的那几样：{集成 id: {键: 值}}。这里只管形状（见 _plugin_settings），
    # 哪一项是什么意思、合不合法，由那条集成按自己的声明洗一遍（plugins/base.py）
    settings: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def values_for(self, plugin_id: str) -> Dict[str, Any]:
        """某一条集成的设置原样拿出来（没写过就是空的）。"""
        return dict(self.settings.get(plugin_id, {}))


@dataclass(frozen=True)
class AppConfig:
    ai: AIConfig = field(default_factory=AIConfig)
    behavior: BehaviorConfig = field(default_factory=BehaviorConfig)
    sleep: SleepConfig = field(default_factory=SleepConfig)
    health: HealthConfig = field(default_factory=HealthConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)
    packs: PacksConfig = field(default_factory=PacksConfig)
    plugins: PluginsConfig = field(default_factory=PluginsConfig)
    sound: SoundConfig = field(default_factory=SoundConfig)
    pomodoro: PomodoroConfig = field(default_factory=PomodoroConfig)
    hotkeys: HotkeysConfig = field(default_factory=HotkeysConfig)
    home: HomeConfig = field(default_factory=HomeConfig)
    source: str = "<defaults>"  # 配置文件路径；没找到文件时是 <defaults>
    warnings: tuple = ()  # 加载时发现的问题


def settings_values(cfg: AppConfig) -> dict:
    """设置面板里管的那几项，按配置文件的层级摆好。给 write_config 用。

    不含 api_key 和 extra_body：api_key 可能来自环境变量，不该被随手写进文件；
    extra_body 没写时是按服务商自动带的，照抄进文件就等于把它钉死了。
    这两项由设置面板在你动过那个框之后单独加（见 full_values）。
    """
    return {
        "sleep": {
            "auto_min": cfg.sleep.auto_min,
            "auto_max": cfg.sleep.auto_max,
            "idle_sleep_sec": cfg.sleep.idle_sleep_sec,
        },
        "health": {
            "sitting": cfg.health.sitting,
            "water": cfg.health.water,
            "eyes": cfg.health.eyes,
        },
        "behavior": {
            "nap_chance": cfg.behavior.nap_chance,
            "random_call_interval": cfg.behavior.random_call_interval,
            "festivals_enabled": cfg.behavior.festivals_enabled,
            "hourly_line_budget": cfg.behavior.hourly_line_budget,
            "line_dedup_enabled": cfg.behavior.line_dedup_enabled,
            "quiet_hours_start": cfg.behavior.quiet_hours_start,
            "quiet_hours_end": cfg.behavior.quiet_hours_end,
            "focus_mode": cfg.behavior.focus_mode,
            "return_ritual": cfg.behavior.return_ritual,
            "bedtime_enabled": cfg.behavior.bedtime_enabled,
            "bedtime_weekday": cfg.behavior.bedtime_weekday,
            "bedtime_weekend": cfg.behavior.bedtime_weekend,
            "memory_enabled": cfg.behavior.memory_enabled,
            "weekly_report": cfg.behavior.weekly_report,
        },
        "ai": {
            "enabled": cfg.ai.enabled,
            "provider": cfg.ai.provider,
            "api_base": cfg.ai.api_base,
            "model": cfg.ai.model,
            "reply_max_chars": cfg.ai.reply_max_chars,
            "timeout_sec": cfg.ai.timeout_sec,
            "max_tokens": cfg.ai.max_tokens,
            "daily_lines_enabled": cfg.ai.daily_lines_enabled,
            "daily_lines_count": cfg.ai.daily_lines_count,
        },
        "ui": {
            "language": cfg.ui.language,
            "text_size": cfg.ui.text_size,
            "high_contrast": cfg.ui.high_contrast,
        },
        "hotkeys": {
            "enabled": cfg.hotkeys.enabled,
            "come": cfg.hotkeys.come,
            "pat": cfg.hotkeys.pat,
            "chat": cfg.hotkeys.chat,
            "mute": cfg.hotkeys.mute,
            "palette": cfg.hotkeys.palette,
            "ignore_fullscreen": cfg.hotkeys.ignore_fullscreen,
        },
        "update": {
            "auto_check": cfg.update.auto_check,
        },
        "packs": {
            "enabled": list(cfg.packs.enabled),
        },
        "plugins": {
            "enabled": list(cfg.plugins.enabled),
            "settings": {
                plugin_id: {
                    key: list(value) if isinstance(value, list) else value
                    for key, value in values.items()
                }
                for plugin_id, values in cfg.plugins.settings.items()
            },
        },
        "sound": {
            "volume": cfg.sound.volume,
            "voice": cfg.sound.voice,
        },
        "pomodoro": {
            "work_min": cfg.pomodoro.work_min,
            "break_min": cfg.pomodoro.break_min,
        },
    }


def full_values(cfg: AppConfig) -> dict:
    """配置里的每一项：settings_values 再加上 api_key 和 extra_body，按配置文件的层级摆好。

    导出和导入用它：带走的、盖进来的都是「程序真正认下来的值」。
    """
    values = settings_values(cfg)
    values["ai"]["api_key"] = cfg.ai.api_key
    values["ai"]["extra_body"] = dict(cfg.ai.extra_body)
    # 小窝在右键菜单里改，设置窗口不写它；导出和导入照常带上
    values["home"] = {
        "enabled": cfg.home.enabled,
        "hidden": cfg.home.hidden,
        "screen": cfg.home.screen,
        "corner": cfg.home.corner,
    }
    return values


def persisted_keys() -> frozenset:
    """会存进 config.json 的全部配置项，``(段, 键)`` 的集合。

    设置窗口拿它对账：每一项要么在窗口里有个控件，要么在「在别处改」的表里
    （见 ui/settings.py 的 CHANGED_ELSEWHERE），不能只剩手改 JSON 这一条路。
    """
    return frozenset((section, key) for section, keys in KNOWN_KEYS.items() for key in keys)


def _section(raw: Mapping, name: str) -> dict:
    value = raw.get(name)
    return dict(value) if isinstance(value, Mapping) else {}


def _sleep_config(raw: Mapping) -> SleepConfig:
    sec = _section(raw, "sleep")
    lo = _float(sec.get("auto_min"), 12.0)
    hi = _float(sec.get("auto_max"), 20.0)
    idle = _float(sec.get("idle_sleep_sec"), 300.0)
    if lo > hi:
        lo, hi = hi, lo
    lo = max(3.0, lo)
    hi = min(3600.0, hi)
    lo = min(lo, hi)
    idle = min(max(0.0, idle), 86400.0)
    return SleepConfig(auto_min=lo, auto_max=hi, idle_sleep_sec=idle)


def _hhmm(value: Any, default: str) -> str:
    """把 "23:30" / "9:05" 规整成 "HH:MM"；空串原样返回（表示关闭）；写得不合法用默认值。"""
    text = str(value or "").strip()
    if not text:
        return default if default else ""
    parts = text.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return default
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        return default
    return f"{hour:02d}:{minute:02d}"


def _behavior_config(raw: Mapping) -> BehaviorConfig:
    sec = _section(raw, "behavior")
    nap = min(max(0.0, _float(sec.get("nap_chance"), 0.2)), 1.0)
    interval = min(max(0.0, _float(sec.get("random_call_interval"), 150.0)), 86400.0)
    return BehaviorConfig(
        nap_chance=nap,
        random_call_interval=interval,
        festivals_enabled=_bool(sec.get("festivals_enabled"), True),
        hourly_line_budget=_int(sec.get("hourly_line_budget"), 2, 0, 20),
        line_dedup_enabled=_bool(sec.get("line_dedup_enabled"), True),
        quiet_hours_start=_hhmm(sec.get("quiet_hours_start"), ""),
        quiet_hours_end=_hhmm(sec.get("quiet_hours_end"), ""),
        focus_mode=_bool(sec.get("focus_mode"), True),
        return_ritual=_bool(sec.get("return_ritual"), True),
        bedtime_enabled=_bool(sec.get("bedtime_enabled"), True),
        bedtime_weekday=_hhmm(sec.get("bedtime_weekday"), "23:30"),
        bedtime_weekend=_hhmm(sec.get("bedtime_weekend"), "00:30"),
        memory_enabled=_bool(sec.get("memory_enabled"), True),
        weekly_report=_bool(sec.get("weekly_report"), True),
    )


def _sound_config(raw: Mapping) -> SoundConfig:
    sec = _section(raw, "sound")
    return SoundConfig(
        volume=round(min(max(_float(sec.get("volume"), 1.0), 0.0), 1.0), 2),
        voice=bool(sec.get("voice", False)),
    )


def _home_config(raw: Mapping) -> HomeConfig:
    sec = _section(raw, "home")
    corner = str(sec.get("corner") or "").strip().lower()
    screen = str(sec.get("screen") or "").strip()[:_HOME_SCREEN_MAX]
    return HomeConfig(
        enabled=_bool(sec.get("enabled"), False),
        hidden=_bool(sec.get("hidden"), False),
        screen=screen,
        corner=corner if corner in HOME_CORNERS else "right",
    )


def _pomodoro_config(raw: Mapping) -> PomodoroConfig:
    sec = _section(raw, "pomodoro")
    return PomodoroConfig(
        work_min=_int(sec.get("work_min"), 25, 5, 120),
        break_min=_int(sec.get("break_min"), 5, 1, 60),
    )


# ui.language 认的值。"auto" 跟随系统；别的语言代码交给 core.i18n.register_language，
# 这里只放行不认识的一律回 auto，免得手滑写错值把界面弄成空文案。
def _health_config(raw: Mapping) -> HealthConfig:
    sec = _section(raw, "health")
    return HealthConfig(
        sitting=_bool(sec.get("sitting"), False),
        water=_bool(sec.get("water"), False),
        eyes=_bool(sec.get("eyes"), False),
    )


def _ui_config(raw: Mapping) -> UIConfig:
    sec = _section(raw, "ui")
    language = str(sec.get("language") or "auto").strip().lower()
    size = str(sec.get("text_size") or "m").strip().lower()
    return UIConfig(
        language=language or "auto",
        text_size=size if size in TEXT_SIZES else "m",
        high_contrast=_bool(sec.get("high_contrast"), False),
    )


# 写法认不认得出由 ui/hotkeys.py 管（它会把写法翻成键码）；这里只管长短和去空白
_HOTKEY_MAX = 40


def _combo(value: Any, default: str) -> str:
    """组合键的写法：原样留着（空串表示不设），太长的截掉，免得一句长话写进配置文件。"""
    text = str(value if value is not None else default).strip()
    if len(text) > _HOTKEY_MAX:
        return default
    return text


def _hotkeys_config(raw: Mapping) -> HotkeysConfig:
    sec = _section(raw, "hotkeys")
    return HotkeysConfig(
        enabled=_bool(sec.get("enabled"), False),
        come=_combo(sec.get("come"), HotkeysConfig.come),
        pat=_combo(sec.get("pat"), HotkeysConfig.pat),
        chat=_combo(sec.get("chat"), HotkeysConfig.chat),
        mute=_combo(sec.get("mute"), HotkeysConfig.mute),
        palette=_combo(sec.get("palette"), HotkeysConfig.palette),
        ignore_fullscreen=_bool(sec.get("ignore_fullscreen"), True),
    )


def _update_config(raw: Mapping) -> UpdateConfig:
    sec = _section(raw, "update")
    return UpdateConfig(auto_check=_bool(sec.get("auto_check"), False))


def _packs_config(raw: Mapping) -> PacksConfig:
    sec = _section(raw, "packs")
    enabled = sec.get("enabled")
    if not isinstance(enabled, (list, tuple)):
        return PacksConfig()
    seen = []
    for item in enabled:
        pack_id = str(item).strip()
        if pack_id and pack_id not in seen:
            seen.append(pack_id)
    return PacksConfig(enabled=tuple(seen))


def _plugins_config(raw: Mapping) -> PluginsConfig:
    sec = _section(raw, "plugins")
    enabled = sec.get("enabled")
    seen = []
    if isinstance(enabled, (list, tuple)):  # 写得不像一份名单：一条都不开
        for item in enabled:
            plugin_id = str(item).strip()
            if plugin_id and plugin_id not in seen:
                seen.append(plugin_id)
    # 开关写坏了只是一条都不开；你答过的那几样照常留着
    return PluginsConfig(enabled=tuple(seen), settings=_plugin_settings(sec.get("settings")))


_PLUGIN_TEXT_MAX = 1024  # 集成的一项设置是一段文字时最长这么多
_PLUGIN_ITEMS_MAX = 64  # 一条集成最多存这么多项；一串文字最多这么长
_PLUGIN_IDS_MAX = 32  # 最多给这么多条集成存设置


def _plugin_settings(raw: Any) -> Dict[str, Dict[str, Any]]:
    """各条集成自己问的那几样（``plugins.settings.<集成 id>``）。这里只管形状，不认内容：
    一层集成 id、一层键，值是一段文字、一个数，或者一串文字；别的丢掉。文字的两头空白去掉、
    太长的截掉。合不合法由那条集成自己按声明洗（plugins/base.py 的 values_of）。"""
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(raw, Mapping):
        return out
    for plugin_id, section in raw.items():
        if len(out) >= _PLUGIN_IDS_MAX:
            break
        if not isinstance(section, Mapping):
            continue
        values: Dict[str, Any] = {}
        for key, value in section.items():
            if len(values) >= _PLUGIN_ITEMS_MAX:
                break
            name = str(key).strip()[:32]
            if not name:
                continue
            if isinstance(value, str):
                values[name] = value.strip()[:_PLUGIN_TEXT_MAX]
            elif isinstance(value, (bool, int, float)):
                values[name] = value
            elif isinstance(value, (list, tuple)):
                items = [
                    item.strip()[:_PLUGIN_TEXT_MAX]
                    for item in value
                    if isinstance(item, str) and item.strip()
                ]
                values[name] = items[:_PLUGIN_ITEMS_MAX]
        wanted = plugin_id.strip()[:32] if isinstance(plugin_id, str) else ""
        if wanted and values:
            out[wanted] = values
    return out


def auto_extra_body(api_base: str) -> dict:
    """没显式写 extra_body 时跟着地址自动带的那份：只对智谱带上关闭深度思考的参数。
    设置窗口靠它分清「文件里自己写的」和「按服务商自动带的」。"""
    return {"thinking": {"type": "disabled"}} if "bigmodel.cn" in api_base else {}


def _ai_config(raw: Mapping, env: Mapping) -> AIConfig:
    sec = _section(raw, "ai")
    # 选了哪家预设：没写地址和模型就填预设的。没写预设（老配置文件）就从地址认
    preset = providers.provider_by_id(str(sec.get("provider") or "").strip().lower())
    fallback_url = preset.base_url if preset is not None else DEFAULT_API_BASE
    fallback_model = (preset.model if preset is not None else "") or DEFAULT_MODEL
    api_base = str(sec.get("api_base") or fallback_url).strip()
    model = str(sec.get("model") or fallback_model).strip()
    api_key = str(sec.get("api_key") or "").strip()
    extra = sec.get("extra_body")
    extra_body = dict(extra) if isinstance(extra, Mapping) else auto_extra_body(api_base)

    api_key = str(env.get(ENV_API_KEY) or api_key)
    api_base = str(env.get(ENV_API_BASE) or api_base)
    model = str(env.get(ENV_MODEL) or model)
    return AIConfig(
        enabled=_bool(sec.get("enabled"), True),
        provider=providers.provider_for(api_base).id,
        api_base=api_base,
        model=model,
        api_key=api_key,
        timeout_sec=min(max(3.0, _float(sec.get("timeout_sec"), 60.0)), 120.0),
        # 没写或写得不合法都是 None：预算交给 effective_max_tokens 自动推
        max_tokens=_int(sec.get("max_tokens"), 0, 64, 8192) or None,
        reply_max_chars=_int(sec.get("reply_max_chars"), 100, 20, 200),
        daily_lines_enabled=_bool(sec.get("daily_lines_enabled"), True),
        daily_lines_count=_int(sec.get("daily_lines_count"), 15, 1, 100),
        extra_body=extra_body,
    )


# 设置面板里新增的项：平铺的参数名 -> (段, 键)。config_from_values 认这些名字。
_FLAT_EXTRA_KEYS = {
    "hourly_line_budget": ("behavior", "hourly_line_budget"),
    "line_dedup_enabled": ("behavior", "line_dedup_enabled"),
    "quiet_hours_start": ("behavior", "quiet_hours_start"),
    "quiet_hours_end": ("behavior", "quiet_hours_end"),
    "focus_mode": ("behavior", "focus_mode"),
    "return_ritual": ("behavior", "return_ritual"),
    "bedtime_enabled": ("behavior", "bedtime_enabled"),
    "bedtime_weekday": ("behavior", "bedtime_weekday"),
    "bedtime_weekend": ("behavior", "bedtime_weekend"),
    "memory_enabled": ("behavior", "memory_enabled"),
    "weekly_report": ("behavior", "weekly_report"),
    "volume": ("sound", "volume"),
    "sound_voice": ("sound", "voice"),
    "health_sitting": ("health", "sitting"),
    "health_water": ("health", "water"),
    "health_eyes": ("health", "eyes"),
    "pomodoro_work_min": ("pomodoro", "work_min"),
    "pomodoro_break_min": ("pomodoro", "break_min"),
    "text_size": ("ui", "text_size"),
    "high_contrast": ("ui", "high_contrast"),
    "hotkeys_enabled": ("hotkeys", "enabled"),
    "hotkey_come": ("hotkeys", "come"),
    "hotkey_pat": ("hotkeys", "pat"),
    "hotkey_chat": ("hotkeys", "chat"),
    "hotkey_mute": ("hotkeys", "mute"),
    "hotkey_palette": ("hotkeys", "palette"),
    "hotkeys_ignore_fullscreen": ("hotkeys", "ignore_fullscreen"),
}


def config_from_values(**values) -> AppConfig:
    """按设置面板上的值拼一份配置。走和读文件一样的规整与取值范围，所以不用另外校验。

    认这些参数：api_base、model、api_key、reply_max_chars、
    daily_lines_enabled、
    daily_lines_count、auto_min、auto_max、idle_sleep_sec、nap_chance、
    random_call_interval、festivals_enabled、language、update_auto_check、packs_enabled、
    plugins_enabled、plugins_settings、provider,
    以及 ``_FLAT_EXTRA_KEYS`` 里的那些（hourly_line_budget、quiet_hours_start、
    focus_mode、bedtime_weekday、volume、pomodoro_work_min……）。没传的用默认值。
    """
    raw: dict = {
        "ai": {
            "provider": values.get("provider", DEFAULT_PROVIDER),
            "api_base": values.get("api_base", ""),
            "model": values.get("model", ""),
            "api_key": values.get("api_key", ""),
            "reply_max_chars": values.get("reply_max_chars", 100),
            "daily_lines_enabled": values.get("daily_lines_enabled", True),
            "daily_lines_count": values.get("daily_lines_count", 15),
        },
        "sleep": {
            "auto_min": values.get("auto_min", 12),
            "auto_max": values.get("auto_max", 20),
            "idle_sleep_sec": values.get("idle_sleep_sec", 300),
        },
        "behavior": {
            "nap_chance": values.get("nap_chance", 0.2),
            "random_call_interval": values.get("random_call_interval", 150),
            "festivals_enabled": values.get("festivals_enabled", True),
        },
        "ui": {
            "language": values.get("language", "auto"),
        },
        "update": {
            "auto_check": values.get("update_auto_check", False),
        },
        "packs": {
            "enabled": values.get("packs_enabled", ()),
        },
        "plugins": {
            "enabled": values.get("plugins_enabled", ()),
            "settings": values.get("plugins_settings", {}),
        },
    }
    for name, (section, key) in _FLAT_EXTRA_KEYS.items():
        if name in values:
            raw.setdefault(section, {})[key] = values[name]
    return config_from_dict(raw, env={})


def _unknown_keys(raw):
    """用户写了、但我们不认识的键。以 _ 开头的键是注释，不算。"""
    known_top = set(KNOWN_KEYS) | set(LEGACY_FLAT_KEYS) | {"schema_version"}
    found = [str(k) for k in raw if k not in known_top and not str(k).startswith("_")]
    for section, keys in KNOWN_KEYS.items():
        value = raw.get(section)
        if isinstance(value, Mapping):
            found.extend(
                f"{section}.{k}" for k in value if k not in keys and not str(k).startswith("_")
            )
    return found


def _normalize(raw: dict) -> dict:
    """平铺的旧键归到 ai 段（嵌套写法优先），原地去掉旧键。"""
    if not isinstance(raw.get("ai"), dict):
        raw["ai"] = {}
    for old, new in LEGACY_FLAT_KEYS.items():
        if old in raw:
            raw["ai"].setdefault(new, raw.pop(old))
    return raw


def config_from_dict(
    raw: Optional[Mapping],
    *,
    env: Optional[Mapping] = None,
    source: str = "<dict>",
    warnings: tuple = (),
) -> AppConfig:
    """把一个字典（通常来自 config.json）规整成 AppConfig。非法值回退默认。"""
    env = os.environ if env is None else env
    raw = _normalize(dict(raw or {}))
    unknown = _unknown_keys(raw)
    if unknown:
        warnings = tuple(warnings) + ("不认识的配置项: " + ", ".join(sorted(unknown)),)
    return AppConfig(
        ai=_ai_config(raw, env),
        behavior=_behavior_config(raw),
        sleep=_sleep_config(raw),
        health=_health_config(raw),
        ui=_ui_config(raw),
        update=_update_config(raw),
        packs=_packs_config(raw),
        plugins=_plugins_config(raw),
        sound=_sound_config(raw),
        pomodoro=_pomodoro_config(raw),
        hotkeys=_hotkeys_config(raw),
        home=_home_config(raw),
        source=source,
        warnings=warnings,
    )


def read_config_file(path: Path, env: Optional[Mapping] = None) -> AppConfig:
    """读配置文件。文件不存在、不是合法 JSON、顶层不是对象时，用默认值。"""
    env = os.environ if env is None else env
    path = Path(path)
    if not path.is_file():
        return config_from_dict({}, env=env, source="<defaults>")
    try:
        with open(str(path), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        log.warning("配置文件 %s 读取失败，使用默认值: %s", path, e)
        return config_from_dict(
            {},
            env=env,
            source=str(path),
            warnings=(f"配置文件无法解析，已使用默认值: {e}",),
        )
    if not isinstance(raw, dict):
        return config_from_dict(
            {},
            env=env,
            source=str(path),
            warnings=("配置文件顶层应该是对象，已使用默认值",),
        )
    cfg = config_from_dict(raw, env=env, source=str(path))
    for warning in cfg.warnings:
        log.warning("配置: %s", warning)
    return cfg


def load_config(home: Optional[Path] = None, env: Optional[Mapping] = None) -> AppConfig:
    """加载配置。home 省略时用 paths.app_home()。"""
    home = paths.app_home() if home is None else Path(home)
    return read_config_file(home / paths.CONFIG_FILE, env=env)


class Whole(dict):
    """深合并时整个换掉的一小块。

    配置文件里有的项是用户自己写的一整个对象（请求的额外字段 extra_body）：框里写什么
    文件里就是什么。要是不加记号、照常一层层合并，删掉一个字段以后旧的还留在文件里，
    清空更是清不掉（空对象合并不动任何东西）。只有这种「整体」的值才包一层；
    别的段照旧深合并，文件里不归面板管的键、注释都留着。
    """


def _deep_merge(target: dict, changes: Mapping) -> None:
    for key, value in changes.items():
        if isinstance(value, Whole):
            target[key] = dict(value)  # 整个换掉，不和旧的层层合并
        elif isinstance(value, Mapping) and isinstance(target.get(key), dict):
            _deep_merge(target[key], value)
        else:
            target[key] = value


def write_config(path: Path, changes: Mapping) -> bool:
    """把 changes 深合并进配置文件，其余内容原样保留。

    保留的东西包括：不归设置面板管的键、以 _ 开头的注释、用户自己加的未知键。
    写入是原子的。原文件不是合法 JSON 时，先留一份 .bak 再用新内容覆盖。
    返回是否写成功；失败只记日志。
    """
    path = Path(path)
    raw: dict = {}
    if path.is_file():
        try:
            with open(str(path), encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, ValueError):
            try:
                shutil.copy2(str(path), str(path) + ".bak")
            except OSError:
                log.warning("配置文件损坏，且备份失败: %s", path, exc_info=True)
    _deep_merge(raw, changes)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(str(tmp), "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(str(tmp), str(path))
        return True
    except OSError:
        log.exception("配置写入失败: %s", path)
        return False


# ---------------------------------------------------------------- 配置带得走：导出、导入
# 导出的文件和 config.json 是同一种写法。它和隐私中心的导出是两回事：那边是
# 「它本地存了你的什么」的留底（存档、对话、配置都有），这边只带设置，为的是换电脑、
# 重装、备份一份自己调好的参数。两个导出并存，各有各的用处。
#
# 打码不另起一套，用的就是 core/privacy.py 里那几个函数。那边在模块顶层 import 了
# 这里，所以这里只能等到真要导出的时候再反过来拿（延迟导入）。

# 一份配置文件最大也就几 KB。拿来导入的文件比这大得多，多半是选错了。
IMPORT_MAX_BYTES = 256 * 1024

# 导出的都是 UTF-8。手改过的文件可能是带 BOM 的，或者老一点的记事本存成了 GBK。
_FALLBACK_ENCODINGS = ("utf-8-sig",)
try:  # 极个别精简过的 Python 没带 GBK
    codecs.lookup("gb18030")
    _FALLBACK_ENCODINGS = _FALLBACK_ENCODINGS + ("gb18030",)
except LookupError:  # pragma: no cover - 看打包环境
    pass


class ConfigImportError(ValueError):
    """拿来的配置文件用不了。``code`` 说的是哪一种用不了，界面照它说人话：
    ``empty`` 是空的、``unreadable`` 读不出来、``too_big`` 大得不像一份配置、
    ``bad_json`` 不是合法的 JSON、``not_object`` 顶层不是对象。``line`` 是解析器报错的
    行号，没有就是 0。
    """

    def __init__(self, code: str, line: int = 0):
        super().__init__(code, line)
        self.code = code
        self.line = line


@dataclass(frozen=True)
class ImportPlan:
    """一份拿来导入的配置文件读过、校过之后的东西。"""

    changes: Mapping[str, Any] = field(default_factory=dict)  # 要盖到 config.json 上的内容
    unknown: tuple = ()  # 文件里写了、这里不认识的键：没有导入
    corrected: tuple = ()  # 写得不对、已经改正的键（按取值范围或默认值来了）
    masked_key: bool = False  # 文件里的 Key 是打码的或空的：现在的 Key 原样留着


def _same_as_file(written: Any, loaded: Any) -> bool:
    """文件里写的值和程序认下来的值是不是一回事：45 和 45.0、列表和元组算一样。
    其余对不上的（超出范围、类型不对、写反了被换回来）导入时要告诉用户「改正过了」。"""
    if isinstance(written, bool) or isinstance(loaded, bool):
        return written is loaded
    if isinstance(written, (int, float)) and isinstance(loaded, (int, float)):
        return float(written) == float(loaded)
    if isinstance(written, (list, tuple)) and isinstance(loaded, (list, tuple)):
        return len(written) == len(loaded) and all(
            _same_as_file(a, b) for a, b in zip(written, loaded)
        )
    if isinstance(written, Mapping) and isinstance(loaded, Mapping):
        return dict(written) == dict(loaded)
    return written == loaded


def _real_key(value: Any) -> bool:
    """文件里的 api_key 是不是一个真 Key：不是打码的记号，不是空的，不是样例值。"""
    from deskling.core import privacy

    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(text) and text != privacy.MASK and not is_placeholder(text)


def export_settings(
    config_path: Path, cfg: AppConfig, *, include_key: bool = False, env: Optional[Mapping] = None
) -> str:
    """设置窗口「导出配置」写出来的文本（config.json 的写法）。

    内容就是 config.json 原样，你自己加的注释也在；还没有这个文件、或者它坏了，
    就按现在的配置现拼一份。

    **API Key 默认打码**：文件里写的是 ``***``，别处出现的、长得像密钥的串也换掉。
    打码的办法和隐私中心的导出是同一套。``include_key=True`` 才写明文，
    这一步只能由用户自己选。
    """
    env = os.environ if env is None else env
    raw: dict = {}
    if Path(config_path).is_file():
        try:
            stored = json.loads(read_import_file(config_path))
        except (ConfigImportError, ValueError, RecursionError):
            stored = None  # 现有的文件坏了：导出现用的这一份，别把坏文件带出去
        raw = dict(stored) if isinstance(stored, dict) else {}
    if not raw:
        raw = full_values(cfg)

    # 和 privacy.export_data 一个次序：先记下密钥的值（等会儿按值在整份里找），再按字段名清掉
    raw = copy.deepcopy(raw)
    secrets: list = [cfg.ai.api_key, str(env.get(ENV_API_KEY) or "")]
    from deskling.core import privacy

    privacy._secret_values(raw, secrets)
    secrets = [s for s in secrets if s]
    privacy._mask_by_name(raw)
    out = privacy._scrub(raw, secrets)

    key = str(cfg.ai.api_key or "").strip()
    has_key = bool(key) and not is_placeholder(key)
    if has_key:
        ai = out.get("ai")
        if not isinstance(ai, dict):
            ai = {}
            out["ai"] = ai
        ai["api_key"] = key if include_key else privacy.MASK
    return json.dumps(out, ensure_ascii=False, indent=2) + "\n"


def read_import_file(path: Path) -> str:
    """把拿来导入的文件读成文字。读不出来、大得不像配置，抛 ConfigImportError。"""
    try:
        with open(str(path), "rb") as f:
            data = f.read(IMPORT_MAX_BYTES + 1)
    except OSError:
        raise ConfigImportError("unreadable") from None
    if len(data) > IMPORT_MAX_BYTES:
        raise ConfigImportError("too_big")
    return decode_config_text(data)


def decode_config_text(data: bytes) -> str:
    """配置文件的字节转成文字：UTF-8（带不带 BOM 都行）、UTF-16，最后试 GBK。"""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise ConfigImportError("unreadable") from None
    for encoding in _FALLBACK_ENCODINGS:
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ConfigImportError("unreadable")


def plan_import(text: str) -> ImportPlan:
    """校验一份拿来导入的配置，算出要盖到 config.json 上的内容。不写任何文件。

    文件坏了（空的、读不出来、不是 JSON、顶层不是对象）抛 ConfigImportError。能读的文件
    一定能导入，也不会让程序起不来：不认识的键只是不带进来，写得不对的值按取值
    范围改正，这两样都记下来告诉用户，不挡着。
    """
    if not text.strip():
        raise ConfigImportError("empty")  # 空文件说成「第 1 行写坏了」不像人话
    try:
        raw = json.loads(text)
    except ValueError as e:
        raise ConfigImportError("bad_json", getattr(e, "lineno", 0)) from None
    except RecursionError:
        raise ConfigImportError("bad_json") from None
    if not isinstance(raw, dict):
        raise ConfigImportError("not_object")
    raw = _normalize(dict(raw))  # 平铺的旧键归位；顶层是新建的字典，不动调用方的
    loaded = config_from_dict(raw, env={})
    full = full_values(loaded)
    changes: dict = {}
    corrected = []
    for section, key in sorted(persisted_keys()):
        given = raw.get(section)
        if not isinstance(given, Mapping) or key not in given:
            continue
        value = full[section][key]
        if not _same_as_file(given[key], value):
            corrected.append(f"{section}.{key}")
            if key == "extra_body" and not isinstance(given[key], Mapping):
                # 写得不像个对象：当作没写。别把按服务商自动带的那份钉进文件
                continue
        # 额外字段是拿来导入的人自己写的一整个对象：整个换掉，不和现在的层层合并
        changes.setdefault(section, {})[key] = Whole(value) if key == "extra_body" else value

    masked_key = False
    ai = changes.get("ai")
    if ai is not None and "api_key" in ai and not _real_key(raw["ai"]["api_key"]):
        # 打码的（***）、空的、样例值：都不拿来盖现在的 Key。把它删掉以后
        # write_config 深合并时就不会碰这一项
        del ai["api_key"]
        masked_key = True
        if not ai:
            changes.pop("ai")
    return ImportPlan(
        changes=changes,
        unknown=tuple(_unknown_keys(raw)),
        corrected=tuple(corrected),
        masked_key=masked_key,
    )


def apply_import(config_path: Path, plan: ImportPlan) -> bool:
    """把导入的内容盖到配置文件上：文件里写了的项才改，没写的、注释、不认识的键都原样留着。
    返回是否写成功（失败只记日志）。"""
    return write_config(config_path, plan.changes)


def write_export(path: Path, text: str) -> None:
    """把导出的配置写到 ``path``：先写临时文件再换名，文件只让本人读
    （写法和隐私中心的导出一样）。写不进去抛 OSError，不留下一半的文件。"""
    from deskling.core import privacy

    tmp = Path(str(path) + ".tmp")
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        privacy._write_text(tmp, text)
        os.replace(str(tmp), str(path))
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(str(tmp))
        raise
