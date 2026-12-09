"""界面文案的中英文方案：语言目录是数据，在 ``resources/i18n/<语言>.json``。

这里只管「界面说的话」：设置窗口、菜单、输入框提示，以及气泡里系统性质的
提示（思考中、连接出错这些）。桌宠嘴里的台词是另一份方案，在
``resources/lines/<角色id>.json``，由角色层读取。两边都按
``ui.language`` 取词，缺的语言回退中文。

用法::

    from deskling.core import i18n
    i18n.tr("save")          # 按当前语言取词
    i18n.set_language("en")  # 切语言（应用启动和保存设置时调用）

加一种语言：写一份 ``resources/i18n/<代码>.json``（key 和 zh.json 对齐），
想随程序内置就在 ``_BUILTIN_CODES`` 里登记；想由程序里别的代码提供，调
:func:`register_language` 即可，界面代码不用改。资源包是纯数据、没有入口，
带不了界面语言。
"""

from __future__ import annotations

import json
import logging
import os
from typing import Dict, Mapping

log = logging.getLogger(__name__)

ZH = "zh"
EN = "en"
AUTO = "auto"

# 随程序内置的语言（resources/i18n/<代码>.json）。「zh 排第一」没有含义，
# 取词回退永远落到 zh。
_BUILTIN_CODES = (ZH, EN)

# 运行时注册的额外语言（插件 / 皮肤包），优先级高于内置目录
_extra: Dict[str, Mapping[str, str]] = {}

_catalogs: Dict[str, Dict[str, str]] = {}
_loaded = False

_current = ZH  # 没人调用过 set_language 时按中文走，测试和文档都依赖这个默认值


def _read_catalog(path) -> Dict[str, str]:
    """读一份语言目录。文件缺失、不是 JSON、顶层不是对象都给空目录并记日志。"""
    try:
        with open(str(path), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        log.warning("语言方案读不到 (%s): %s", path, e)
        return {}
    if not isinstance(data, dict):
        log.warning("语言方案顶层应该是对象: %s", path)
        return {}
    # 以 _ 开头的键是注释（比如 _说明），不是词条
    return {str(k): str(v) for k, v in data.items() if not str(k).startswith("_")}


def _ensure_loaded() -> None:
    """第一次取词时把内置方案从资源目录读进来。缺文件只记日志，界面用 key 兜底。"""
    global _loaded
    if _loaded:
        return
    _loaded = True
    from deskling.core import paths

    for code in _BUILTIN_CODES:
        _catalogs[code] = _read_catalog(paths.resource("i18n") / f"{code}.json")


def register_language(code: str, catalog: Mapping[str, str], *, replace: bool = False) -> None:
    """登记一种语言。缺的词条回退中文，多余的不碍事。"""
    code = str(code).strip().lower()
    if not code:
        raise ValueError("语言代码不能为空")
    if code in _BUILTIN_CODES and not replace:
        raise ValueError(f"语言 {code} 已内置，换一个代码，或用 replace=True 覆盖")
    _extra[code] = dict(catalog)


def available() -> tuple:
    """全部可用语言，内置的在前。"""
    return tuple(list(_BUILTIN_CODES) + [c for c in _extra if c not in _BUILTIN_CODES])


def set_language(language: str) -> str:
    """设置当前语言。auto / 不认识的值按系统语言解析。返回解析后的语言代码。"""
    global _current
    _current = resolve(language)
    return _current


def language() -> str:
    return _current


def resolve(language: str) -> str:
    """把配置里的语言值解析成具体语言。auto 跟随系统，不认识回退系统语言。"""
    language = str(language or AUTO).strip().lower()
    if language in _BUILTIN_CODES or language in _extra:
        return language
    return detected()


def detected() -> str:
    """猜系统语言。先问平台层（macOS 读 AppleLanguages，Finder 启动没有 LANG），
    再看环境变量，最后 locale 兜底。zh 开头一律中文，其余英文
    （中文用户是主要受众，猜不准就中文）。"""
    try:
        from deskling import platform

        code = platform.preferred_language()
        if code:
            return ZH if code.lower().startswith("zh") else EN
    except Exception:  # noqa: BLE001 - 语言探测在任何环境下都不能把应用弄挂
        log.debug("平台层语言探测失败", exc_info=True)
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = os.environ.get(var, "")
        if code:
            return ZH if code.lower().startswith("zh") else EN
    try:
        import locale

        code = locale.getdefaultlocale()[0] or ""
    except Exception:  # noqa: BLE001 - 语言探测在任何环境下都不能把应用弄挂
        return ZH
    return ZH if code.lower().startswith("zh") else EN


def tr(key: str, **kw) -> str:
    """按当前语言取词。缺词条回退中文，中文也没有就原样返回 key（好发现拼写错误）。"""
    return translated(key, _current, **kw)


def translated(key: str, language: str, **kw) -> str:
    """按指定的语言取词，不动当前语言。设置窗口的搜索要拿每种语言的文案都比一比：
    中文界面里打「volume」也能找到「音量」那一行。回退办法和 :func:`tr` 一样。"""
    _ensure_loaded()
    catalog = _extra.get(language) or _catalogs.get(language) or {}
    text = catalog.get(key)
    if text is None:
        text = _catalogs.get(ZH, {}).get(key, key)
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):
            log.warning("文案 %s 的占位符和参数对不上", key)
    return text
