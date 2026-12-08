"""i18n：取词、回退、切语言、注册新语言。

界面默认中文是写死的约定（tests/conftest.py 的 zh_ui 夹具），这里的测试
自己显式 set_language，不依赖夹具的初始值。
"""

import json
import re
from pathlib import Path

import pytest

from deskling.core import i18n

UI_SOURCES = Path(__file__).resolve().parent.parent / "src" / "deskling" / "ui"


def _catalogs():
    """zh / en 两份词条表。"""
    from deskling.core import paths

    folder = paths.resource("i18n")
    return {
        lang: json.loads((folder / f"{lang}.json").read_text(encoding="utf-8"))
        for lang in ("zh", "en")
    }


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


# ---------------------------------------------------------------- 界面取过的词都得有
NEW_KEYS = {
    # 常规页：音量
    "volume",
    "volume_hint",
    # 作息页：深夜作息
    "sect_bedtime",
    "bedtime",
    "bedtime_hint",
    "bedtime_note",
    "bedtime_weekday",
    "bedtime_weekend",
    # 陪伴页；专注页（免打扰时段、专注与陪伴）和它共用下面这些词
    "tab_focus",
    "tab_company",
    "sect_restraint",
    "set_hourly_budget",
    "set_hourly_budget_hint",
    "set_line_dedup",
    "sect_quiet",
    "set_quiet",
    "set_quiet_start",
    "set_quiet_end",
    "set_quiet_hint",
    "set_quiet_note",
    "sect_focus",
    "set_focus",
    "set_focus_hint",
    "set_return_ritual",
    "set_pomodoro_work",
    "set_pomodoro_break",
    "set_pomodoro_hint",
    "unit_min",
    # 记忆页
    "tab_memory",
    "sect_memory",
    "set_memory",
    "set_memory_hint",
    "set_memory_hint_off",
    "memory_kind_name",
    "memory_kind_todo",
    "memory_kind_preference",
    "memory_kind_fact",
    "memory_empty",
    "memory_forget",
    "memory_forget_all",
    "memory_forget_all_title",
    "memory_forget_all_text",
    "memory_forgotten",
    "memory_forgotten_all",
    "memory_delete_failed",
    "memory_read_failed",
    "cancel",
    # 右键菜单 / 托盘
    "menu_focus",
    "menu_pomodoro_start",
    "menu_pomodoro_stop",
    "menu_festivals",
    "menu_feed",
    "menu_pocket",
    "tray_focus",
    "tray_pomodoro_start",
    "tray_pomodoro_stop",
    "tray_festivals",
    "tray_focus_tip",
    # 常规页：字号、高对比、隐私中心
    "set_text_size",
    "set_text_size_s",
    "set_text_size_m",
    "set_text_size_l",
    "set_high_contrast",
    "set_high_contrast_hint",
    "set_privacy",
    "set_privacy_hint",
    "set_privacy_open",
    "privacy_open_failed",
    # 快捷键页：全局快捷键（hotkey_* 是和 ui/hotkeys.py 共用的原因码词条）
    "tab_hotkeys",
    "sect_hotkeys",
    "set_hotkeys",
    "set_hotkeys_hint",
    "hotkey_unsupported",
    "set_hotkeys_note",
    "set_hotkey_come",
    "set_hotkey_pat",
    "set_hotkey_chat",
    "set_hotkey_none",
    "set_hotkey_taken",
    "hotkey_bad",
    "hotkey_duplicate",
    "hotkey_conflict",
    "hotkey_error",
    # AI 页：服务商、对话记录
    "set_provider",
    "set_provider_hint",
    "ai_provider_zhipu",
    "ai_provider_deepseek",
    "ai_provider_moonshot",
    "ai_provider_qwen",
    "ai_provider_openai",
    "ai_provider_ollama",
    "ai_provider_lmstudio",
    "ai_provider_custom",
    "set_api_key_local_hint",
    "set_chat_history",
    "set_chat_history_unread",
    "set_chat_history_clear",
    "set_chat_history_clear_title",
    "set_chat_history_clear_text",
    "set_chat_history_cleared",
    "set_chat_history_clear_failed",
    # 陪伴页：性格
    "sect_personality",
    "set_personality_hint",
    "set_personality_unclear",
    "set_personality_trait",
    "set_personality_unread",
    "set_personality_reset",
    "set_personality_reset_title",
    "set_personality_reset_text",
    "set_personality_reset_done",
    "set_personality_reset_failed",
}


def test_every_key_written_down_in_the_ui_code_exists():
    """代码里直接写出来的词条，zh 和 en 里都得有。取词缺了会静默回退，这一步把
    拼写错误拦在测试里（尤其是「保存失败」这种平时走不到的分支）。"""
    zh, en = _catalogs()["zh"], _catalogs()["en"]
    calls = re.compile(
        r"""(?:i18n\.tr|_put|_row_block|_row|_hint_row|_sect)\((?:[^,()]+,\s*)?"([a-z][a-z_0-9]*)\""""
    )
    hints = re.compile(
        r"""(?:hint_key|label_key|confirm_key|text_key|title_key)="([a-z][a-z_0-9]*)\""""
    )
    missing = []
    for name in ("settings", "menu", "tray"):
        code = (UI_SOURCES / f"{name}.py").read_text(encoding="utf-8")
        for key in calls.findall(code) + hints.findall(code):
            if key not in zh or key not in en:
                missing.append(f"{name}.py: {key}")
    assert missing == []


def test_every_new_key_is_really_used_by_the_ui(qtbot, tmp_path, monkeypatch, autostart):
    """界面走一遍：设置窗口的每一页、右键菜单、托盘菜单在各种状态下取过的词，
    两种语言里都得有，占位符也要对得上；新加的那几十个词也都要真的被界面取过
    （没有哪个是写进词条表了却忘了接到界面上）。"""
    from deskling import platform
    from deskling.characters import get
    from deskling.core.config import config_from_dict
    from deskling.ui import settings as settings_module
    from deskling.ui.menu import PetMenuBuilder
    from deskling.ui.settings import SettingsDialog
    from deskling.ui.tray import TrayIcon

    monkeypatch.setattr(platform, "open_file", lambda path: True)

    class FakeBox:
        """确认框的替身：``pick`` 说点哪颗就点哪颗。"""

        pick = "cancel"
        Icon = settings_module.QMessageBox.Icon
        ButtonRole = settings_module.QMessageBox.ButtonRole

        def __init__(self, parent=None):
            self.added = []

        def setIcon(self, icon):
            pass

        def setWindowTitle(self, text):
            pass

        def setText(self, text):
            pass

        def addButton(self, text, role):
            self.added.append(text)
            return text

        def setDefaultButton(self, button):
            pass

        def setEscapeButton(self, button):
            pass

        def exec(self):
            return 0

        def clickedButton(self):
            return self.added[-1] if FakeBox.pick == "confirm" else self.added[0]

    monkeypatch.setattr(settings_module, "QMessageBox", FakeBox)
    zh, en = _catalogs()["zh"], _catalogs()["en"]
    asked = []  # (词条, 取回来的文案, 带没带参数)
    real = i18n.tr

    def spy(key, **kw):
        text = real(key, **kw)
        asked.append((key, text, bool(kw)))
        return text

    monkeypatch.setattr(i18n, "tr", spy)

    def noop(*args, **kwargs):
        return None

    memories = [
        ("m1", "name", "叫我阿茶"),
        ("m2", "todo", "交周报"),
        ("m3", "preference", "乌龙茶"),
        ("m4", "fact", "薄荷"),
        ("m5", "不认识的类型", "别的"),
    ]
    broken = {"on": False}  # 打开它，三个回调一起出故障

    def list_memories():
        if broken["on"]:
            raise OSError("磁盘只读")
        return list(memories)

    def forget(memory_id):
        if broken["on"]:
            raise OSError("磁盘只读")
        memories[:] = [item for item in memories if item[0] != memory_id]

    def clear():
        if broken["on"]:
            raise OSError("磁盘只读")
        memories.clear()

    dialog = SettingsDialog(
        config_from_dict({"ai": {"api_key": "k"}}, env={}),
        home=tmp_path,
        muted=False,
        on_save=noop,
        memories=list_memories,
        forget_memory=forget,
        clear_memories=clear,
    )
    qtbot.addWidget(dialog)
    for index in range(dialog._content.count()):
        dialog._content.setCurrentIndex(index)
    broken["on"] = True
    dialog._on_forget("m1")  # 删不掉
    dialog._on_forget_all()  # 先问一句，点了取消
    broken["on"] = False
    dialog._load_memories()
    broken["on"] = True
    dialog._load_memories()  # 读不出来
    broken["on"] = False
    dialog._on_forget("m2")  # 忘掉一条
    FakeBox.pick = "confirm"
    dialog._on_forget_all()  # 全部忘掉 → 列表空了
    FakeBox.pick = "cancel"
    dialog.memory.setChecked(False)

    # 隐私、对话记录、性格这几行只在有人给了回调的时候才出，快捷键的说明看这个系统用不用得了：
    # 再建两个窗口把它们都走到
    state = {  # 它的脾气、对话记录的条数、上一次没登记上的快捷键
        "traits": {"clingy": 0.2, "lively": -0.1, "tsundere": 0.0},
        "chat_count": 7,
        "broken": False,  # 打开它，读、删、调回默认一起出故障
        "failures": {},
    }

    def answer(value):
        """``broken`` 开着就出故障，否则回答 ``value``（``value`` 可以是个算答案的函数）。"""
        if state["broken"]:
            raise OSError("磁盘只读")
        return value() if callable(value) else value

    def reset_personality():
        was_changed = answer(any(state["traits"].values()))
        state["traits"] = dict.fromkeys(state["traits"], 0.0)
        return was_changed

    def clear_chats():
        answer(None)
        state["chat_count"] = 0
        return True

    full = SettingsDialog(
        config_from_dict({"ai": {"api_key": "k"}}, env={}),
        home=tmp_path,
        muted=False,
        on_save=noop,
        personality=lambda: answer(dict(state["traits"])),
        reset_personality=reset_personality,
        open_privacy=lambda: answer(None),
        chat_history_count=lambda: answer(state["chat_count"]),
        clear_chat_history=clear_chats,
        hotkeys_supported=lambda: True,
        hotkey_failures=lambda: dict(state["failures"]),
    )
    no_hotkeys = SettingsDialog(  # 这个系统用不了快捷键：开关的说明换一句
        config_from_dict({}, env={}),
        home=tmp_path,
        muted=False,
        on_save=noop,
        hotkeys_supported=lambda: False,
    )
    for extra in (full, no_hotkeys):
        qtbot.addWidget(extra)
    monkeypatch.setitem(settings_module.TAKEN_SHORTCUTS, platform.platform_name(), ("Ctrl+Space",))
    full.hotkeys_on.blockSignals(True)  # 开关开着三行才校验；登记是应用层的事，这里不排保存
    full.hotkeys_on.setChecked(True)
    full.hotkeys_on.blockSignals(False)
    full._sync_hotkey_rows()

    def walk_the_new_rows(win):
        """这次新加的那几块挨个走一遍，每种提示都说一次。"""
        state.update(broken=False, chat_count=7, failures={})
        state["traits"] = {"clingy": 0.2, "lively": -0.1, "tsundere": 0.0}
        win._refresh_personality()
        win._refresh_chat_history()
        win.privacy_btn.click()
        win.api_base.setText("http://127.0.0.1:11434/v1/chat/completions")  # 本地模型：不用 Key
        win.api_base.setText("https://llm.example.invalid/v1/chat/completions")  # 哪家预设都不是
        edits = win._hotkey_edits
        edits["come"].setText("Ctrl+Space")
        win.show_hotkey_failures({})  # 系统常占着的组合键：提醒一句，不拦
        win.show_hotkey_failures({"come": "conflict"})  # 上一次没登记上：被占用了
        edits["pat"].setText("Ctrl+Space")
        win.show_hotkey_failures({})  # 和别的动作用了同一个组合键
        edits["chat"].setText("乱写")
        win.show_hotkey_failures({})  # 写法认不出来
        edits["chat"].setText("Ctrl+Alt+Shift+J")
        win.show_hotkey_failures({"chat": "bogus"})  # 不认识的原因码按出错说
        FakeBox.pick = "cancel"
        win.history_clear.click()  # 先问一句，点了取消
        win._personality_reset.click()
        state["broken"] = True
        FakeBox.pick = "confirm"  # 点了「清空」「调回默认」，可这会儿出故障了
        win.history_clear.click()  # 清不掉
        win._personality_reset.click()  # 调不回去
        win._refresh_personality()  # 读不出来
        win._refresh_chat_history()  # 数不出来
        win.privacy_btn.click()  # 打不开
        state["broken"] = False
        win._refresh_personality()  # 又读得出来了：「调回默认」亮回来
        win.history_clear.click()  # 清空了
        win._personality_reset.click()  # 调回默认了
        FakeBox.pick = "cancel"

    def menus(running):
        PetMenuBuilder(
            set_character=noop,
            set_variant=noop,
            toggle_chat=noop,
            chat_enabled=True,
            set_muted=noop,
            speak_random=noop,
            sleep=noop,
            walk=noop,
            dance=noop,
            quit_app=noop,
            open_settings=noop,
            show_companion_card=noop,
            toggle_focus=noop,
            is_focus=lambda: True,
            toggle_pomodoro=noop,
            pomodoro_active=lambda: running,
            pomodoro_remaining=lambda: 1505,
            toggle_festivals=noop,
            festivals_enabled=lambda: True,
            pocket_items=lambda: [("🍂", "落叶")],
            feed_items=lambda: [("fish", "一条鱼")],
            feed=noop,
        ).build(None, get("cat"), "f", False)
        tray = TrayIcon(
            is_hidden=lambda: False,
            set_hidden=noop,
            is_muted=lambda: False,
            set_muted=noop,
            quit_app=noop,
            open_settings=noop,
            toggle_focus=noop,
            is_focus=lambda: True,
            toggle_pomodoro=noop,
            pomodoro_active=lambda: running,
            pomodoro_remaining=lambda: 1505,
            toggle_festivals=noop,
            festivals_enabled=lambda: True,
        )
        tray.set_awake(False)
        tray._rebuild_menu()
        tray.set_focus(False)

    try:
        for lang in ("zh", "en"):
            i18n.set_language(lang)
            for window in (dialog, full, no_hotkeys):
                window._retranslate()
            walk_the_new_rows(full)
            for running in (False, True):
                menus(running)
    finally:
        i18n.set_language("zh")

    asked_keys = {key for key, _text, _kw in asked}
    assert asked_keys >= NEW_KEYS, sorted(NEW_KEYS - asked_keys)
    missing = sorted(key for key in asked_keys if key not in zh or key not in en)
    assert missing == []
    for key, text, had_args in asked:
        assert text != key, f"没有这个词: {key}"  # 缺词时 tr 会把 key 原样还回来
        if had_args:
            assert "{" not in text and "}" not in text, f"占位符对不上: {key}"
