"""i18n：取词、回退、切语言、注册新语言。

界面默认中文是写死的约定（tests/conftest.py 的 zh_ui 夹具），这里的测试
自己显式 set_language，不依赖夹具的初始值。
"""

import pytest

from deskling.core import i18n


def test_default_language_is_chinese():
    i18n.set_language("zh")
    assert i18n.tr("status_saved") == "已保存"
    assert i18n.language() == "zh"


def test_switch_to_english_and_back():
    i18n.set_language("en")
    assert i18n.tr("status_saved") == "Saved"
    assert i18n.tr("tab_general") == "General"
    i18n.set_language("zh")
    assert i18n.tr("tab_general") == "常规"


def test_language_schemes_live_in_resource_files():
    """中英文对照是数据不是代码：resources/i18n/ 下每语言一份，key 要对齐。

    en 缺哪个词就静默回退中文——少一个 key 用户就看到夹生文案，所以在这里拦住。
    """
    import json

    from deskling.core import paths

    folder = paths.resource("i18n")
    zh = json.loads((folder / "zh.json").read_text(encoding="utf-8"))
    en = json.loads((folder / "en.json").read_text(encoding="utf-8"))
    zh_keys = {k for k in zh if not k.startswith("_")}
    en_keys = {k for k in en if not k.startswith("_")}
    assert zh_keys == en_keys
    assert i18n.tr("status_saved") == "已保存"  # 资源文件真的被读进来了（zh 是母本）


def test_unknown_key_returns_the_key_itself():
    assert i18n.tr("no_such_key") == "no_such_key"


def test_auto_follows_the_system_language(monkeypatch):
    """平台层没有答案时，按环境变量猜。"""
    from deskling import platform

    monkeypatch.setattr(platform, "preferred_language", lambda: "")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert i18n.resolve("auto") == "zh"
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert i18n.resolve("auto") == "en"
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    assert i18n.resolve("auto") == "en"  # 猜不准就英文，别猜小语种


def test_auto_asks_the_platform_first(monkeypatch):
    """系统界面语言以平台层为准：macOS 的 Finder 启动没有 LANG，locale 只能瞎猜。"""
    from deskling import platform

    monkeypatch.setattr(platform, "preferred_language", lambda: "zh-Hans-CN")
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")  # 环境变量说英文也不算数
    assert i18n.resolve("auto") == "zh"
    monkeypatch.setattr(platform, "preferred_language", lambda: "en-US")
    assert i18n.resolve("auto") == "en"
    monkeypatch.setattr(platform, "preferred_language", lambda: "")
    assert i18n.resolve("auto") == "en"  # 平台层没答案，才轮到环境变量


def test_auto_matches_the_real_platform_language(monkeypatch):
    """端到端：真机上加锁——auto 的答案必须和平台层的答案一致。

    在哪台机器上都成立：中文 Mac 上是 zh，英文 Mac 上是 en。
    """
    import sys

    if sys.platform != "darwin":
        pytest.skip("只在 macOS 上有 Finder 启动没有 LANG 的问题")

    from deskling import platform

    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(var, raising=False)
    preferred = platform.preferred_language()
    if not preferred:
        pytest.skip("这台机器读不到 AppleLanguages")
    assert i18n.resolve("auto") == i18n.resolve(preferred)


def test_resolve_passes_known_codes_through():
    assert i18n.resolve("zh") == "zh"
    assert i18n.resolve("EN") == "en"  # 大小写不敏感
    assert i18n.resolve("") == i18n.resolve("auto")
    assert i18n.resolve("klingon") == i18n.detected()  # 不认识的回系统语言


def test_format_arguments_fill_placeholders():
    i18n.set_language("en")
    assert i18n.tr("ping_ok") == "Connected."
    assert i18n.tr("ping_ok", text="hi") == "Connected."  # 多给的参数不碍事
    assert i18n.tr("window_title", app="Deskling") == "Settings · Deskling"
    i18n.set_language("zh")
    assert i18n.tr("ping_ok") == "连上了。"
    assert i18n.tr("window_title", app="Deskling") == "设置 · Deskling"
    # 占位符对不上时原样返回，不抛异常
    assert "设置" in i18n.tr("window_title")
    assert i18n.tr("status_saved", extra="x") == "已保存"  # 多给的参数不碍事


def test_a_registered_language_extends_the_ui(monkeypatch):
    import uuid

    code = f"x{uuid.uuid4().hex[:6]}"  # 随机代码，免得测试之间串
    i18n.register_language(code, {"status_saved": "Gespeichert"})
    i18n.set_language(code)
    assert i18n.tr("status_saved") == "Gespeichert"
    assert i18n.tr("tab_general") == "常规"  # 缺的词条回退中文
    assert code in i18n.available()
    i18n.set_language("zh")


def test_builtin_languages_cannot_be_shadowed():
    with pytest.raises(ValueError, match="已内置"):
        i18n.register_language("zh", {"status_saved": "hack"})
    with pytest.raises(ValueError):
        i18n.register_language("", {})
