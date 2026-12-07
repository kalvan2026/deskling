"""配置：内置默认值 → 用户 config.json → 环境变量，后者覆盖前者。

配置文件在应用主目录下（位置见 paths.app_home，默认 macOS 是
``~/Library/Application Support/deskling/config.json``）。
样例见仓库根目录的 ``config.example.json``。改完重启生效。

环境变量：

``DESKLING_API_KEY`` / ``DESKLING_API_BASE`` / ``DESKLING_MODEL``
    覆盖 ``ai`` 段的对应字段。只想临时试一下、不想写文件时用。
"""

from __future__ import annotations

import json
import logging
import math
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional

from deskling.core import paths

log = logging.getLogger(__name__)

ENV_API_KEY = "DESKLING_API_KEY"
ENV_API_BASE = "DESKLING_API_BASE"
ENV_MODEL = "DESKLING_MODEL"

DEFAULT_API_BASE = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
DEFAULT_MODEL = "glm-4-flash"

# 已认识的配置项。多出来的键会记进 AppConfig.warnings，方便发现拼写错误。
KNOWN_KEYS = {
    "ai": {
        "enabled",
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
    "behavior": {"nap_chance", "random_call_interval", "festivals_enabled"},
    "sleep": {"auto_min", "auto_max", "idle_sleep_sec"},
    "ui": {"language"},
    "update": {"auto_check"},
    "packs": {"enabled"},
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
    api_base: str = DEFAULT_API_BASE
    model: str = DEFAULT_MODEL
    api_key: str = ""
    # 单次回复的 token 预算。默认不设（None）：按台词长度自动推（字数×2+800，
    # 思考型模型的思考也计在内，余量给足免得正文被思考吃光）。想手动控制的
    # 高级用户在 config.json 里写 max_tokens（64 到 8192），设置面板不管它。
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
        """能不能调 AI：开着、且 Key 看起来是真的。"""
        return self.enabled and not is_placeholder(self.api_key)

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
    festivals_enabled: bool = True  # 节日彩蛋开关（冬至/圣诞/元旦）


@dataclass(frozen=True)
class SleepConfig:
    auto_min: float = 12.0  # 随机小憩时长下限（秒）
    auto_max: float = 20.0  # 随机小憩时长上限（秒）
    idle_sleep_sec: float = 300.0  # 键鼠空闲多久后自己睡下（秒），0 = 关闭


@dataclass(frozen=True)
class UIConfig:
    """界面偏好。language: auto 跟随系统，或 "zh" / "en"。"""

    language: str = "auto"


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


@dataclass(frozen=True)
class AppConfig:
    ai: AIConfig = field(default_factory=AIConfig)
    behavior: BehaviorConfig = field(default_factory=BehaviorConfig)
    sleep: SleepConfig = field(default_factory=SleepConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)
    packs: PacksConfig = field(default_factory=PacksConfig)
    source: str = "<defaults>"  # 配置文件路径；没找到文件时是 <defaults>
    warnings: tuple = ()  # 加载时发现的问题


def settings_values(cfg: AppConfig) -> dict:
    """设置面板里管的那几项，按配置文件的层级摆好。给 write_config 用。

    不含 api_key：它可能来自环境变量，不该被随手写进文件，由设置面板按需单独加。
    """
    return {
        "sleep": {
            "auto_min": cfg.sleep.auto_min,
            "auto_max": cfg.sleep.auto_max,
            "idle_sleep_sec": cfg.sleep.idle_sleep_sec,
        },
        "behavior": {
            "nap_chance": cfg.behavior.nap_chance,
            "random_call_interval": cfg.behavior.random_call_interval,
            "festivals_enabled": cfg.behavior.festivals_enabled,
        },
        "ai": {
            "api_base": cfg.ai.api_base,
            "model": cfg.ai.model,
            "reply_max_chars": cfg.ai.reply_max_chars,
            "daily_lines_enabled": cfg.ai.daily_lines_enabled,
            "daily_lines_count": cfg.ai.daily_lines_count,
        },
        "ui": {
            "language": cfg.ui.language,
        },
        "update": {
            "auto_check": cfg.update.auto_check,
        },
        "packs": {
            "enabled": list(cfg.packs.enabled),
        },
    }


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


def _behavior_config(raw: Mapping) -> BehaviorConfig:
    sec = _section(raw, "behavior")
    nap = min(max(0.0, _float(sec.get("nap_chance"), 0.2)), 1.0)
    interval = min(max(0.0, _float(sec.get("random_call_interval"), 150.0)), 86400.0)
    festivals = _bool(sec.get("festivals_enabled"), True)
    return BehaviorConfig(
        nap_chance=nap,
        random_call_interval=interval,
        festivals_enabled=festivals,
    )


# ui.language 认的值。"auto" 跟随系统；别的语言代码交给 core.i18n.register_language，
# 这里只放行不认识的一律回 auto，免得手滑写错值把界面弄成空文案。
def _ui_config(raw: Mapping) -> UIConfig:
    sec = _section(raw, "ui")
    language = str(sec.get("language") or "auto").strip().lower()
    return UIConfig(language=language or "auto")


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


def _ai_config(raw: Mapping, env: Mapping) -> AIConfig:
    sec = _section(raw, "ai")
    api_base = str(sec.get("api_base") or DEFAULT_API_BASE).strip()
    model = str(sec.get("model") or DEFAULT_MODEL).strip()
    api_key = str(sec.get("api_key") or "").strip()
    extra = sec.get("extra_body")
    extra_body = dict(extra) if isinstance(extra, Mapping) else None
    if extra_body is None:
        # 没显式配置：只对智谱自动带上关闭深度思考的参数
        extra_body = {"thinking": {"type": "disabled"}} if "bigmodel.cn" in api_base else {}

    api_key = str(env.get(ENV_API_KEY) or api_key)
    api_base = str(env.get(ENV_API_BASE) or api_base)
    model = str(env.get(ENV_MODEL) or model)
    return AIConfig(
        enabled=_bool(sec.get("enabled"), True),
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


def config_from_values(**values) -> AppConfig:
    """按设置面板上的值拼一份配置。走和读文件一样的规整与取值范围，所以不用另外校验。

    认这些参数：api_base、model、api_key、reply_max_chars、
    daily_lines_enabled、
    daily_lines_count、auto_min、auto_max、idle_sleep_sec、nap_chance、
    random_call_interval、festivals_enabled、language、update_auto_check、packs_enabled。
    """
    return config_from_dict(
        {
            "ai": {
                "api_base": values.get("api_base", DEFAULT_API_BASE),
                "model": values.get("model", DEFAULT_MODEL),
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
        },
        env={},
    )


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
        ui=_ui_config(raw),
        update=_update_config(raw),
        packs=_packs_config(raw),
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


def _deep_merge(target: dict, changes: Mapping) -> None:
    for key, value in changes.items():
        if isinstance(value, Mapping) and isinstance(target.get(key), dict):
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
