"""i18n：取词、回退、切语言、注册新语言。

界面默认中文是写死的约定（tests/conftest.py 的 zh_ui 夹具），这里的测试
自己显式 set_language，不依赖夹具的初始值。
"""

import json
import re
from pathlib import Path

import pytest

from deskling.core import i18n
from deskling.plugins.base import PATH, PERM_FILES, Integration, Setting
from deskling.plugins.host import PluginHost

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


def test_a_word_can_be_read_in_another_language_without_switching():
    """搜索要把每种语言的文案都比一比，得能按指定的语言取词，又不动当前语言。"""
    import uuid

    i18n.set_language("zh")
    assert i18n.translated("tab_general", "en") == "General"
    assert i18n.translated("tab_general", "zh") == "常规"
    assert i18n.translated("search_count", "en", n=3) == "3 matches"
    assert i18n.translated("search_count", "zh", n=3) == "找到 3 项"
    assert i18n.language() == "zh" and i18n.tr("tab_general") == "常规"
    # 回退的办法和 tr 一样：这门语言没写的回中文，中文也没有就把 key 原样还回来
    code = f"x{uuid.uuid4().hex[:6]}"
    i18n.register_language(code, {"tab_general": "Allgemein"})
    assert i18n.translated("tab_general", code) == "Allgemein"
    assert i18n.translated("tab_hotkeys", code) == "快捷键"
    assert i18n.translated("tab_hotkeys", "en") == "Shortcuts"
    assert i18n.translated("no_such_key", "en") == "no_such_key"
    assert i18n.language() == "zh"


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
    # 集成页：没给宿主（或者一条集成都没带）的时候只有一句说明和这一句
    "plugins_empty",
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
    # 右键菜单：改名字；领养的小窗、改名的小窗
    "menu_rename",
    "adopt_title",
    "adopt_skip",
    "adopt_back",
    "adopt_next",
    "adopt_finish",
    "adopt_pick_hint",
    "adopt_name_hint",
    "adopt_name_preview",
    "adopt_temper_hint",
    "adopt_row_clingy",
    "adopt_row_lively",
    "adopt_row_tsundere",
    "adopt_opt_more",
    "adopt_opt_even",
    "adopt_line_named",
    "adopt_line_unnamed",
    "adopt_line_renamed",
    "adopt_line_cleared",
    "rename_title",
    "rename_intro",
    "rename_ok",
}


class _FakeBox:
    """确认框、提示框的替身：``pick`` 说点哪颗就点哪颗。

    ``"cancel"`` 是第一颗，``"confirm"`` 是最后一颗，整数是下标（三颗按钮的问话用）。
    弹出来的每一个框按先后记在 ``made`` 里。"""

    pick = "cancel"
    made = []

    def __init__(self, parent=None):
        self.added = []
        self.title = ""
        self.text = ""
        _FakeBox.made.append(self)

    def setIcon(self, icon):
        self.icon = icon

    def setWindowTitle(self, text):
        self.title = text

    def setTextFormat(self, text_format):
        pass

    def setText(self, text):
        self.text = text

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
        if _FakeBox.pick == "confirm":
            return self.added[-1]
        if _FakeBox.pick == "cancel":
            return self.added[0]
        return self.added[_FakeBox.pick]


def _fake_boxes(monkeypatch, settings_module):
    """设置窗口弹出来的框都换成 _FakeBox。图标、按钮角色的枚举跟真的 QMessageBox 借。"""
    _FakeBox.Icon = settings_module.QMessageBox.Icon
    _FakeBox.ButtonRole = settings_module.QMessageBox.ButtonRole
    _FakeBox.made = []
    _FakeBox.pick = "cancel"
    monkeypatch.setattr(settings_module, "QMessageBox", _FakeBox)


# 设置窗口：高级页、搜索、配置的导入导出
TRANSFER_KEYS = {
    # 高级页
    "tab_advanced",
    "sect_config_file",
    "sect_ai_master",
    "sect_ai_advanced",
    "sect_elsewhere",
    "set_ai_enabled",
    "set_ai_enabled_hint",
    "set_timeout",
    "set_timeout_hint",
    "set_max_tokens",
    "set_max_tokens_hint",
    "set_auto",
    "unit_tokens",
    "set_extra_body",
    "set_extra_body_hint",
    "set_extra_body_bad",
    # 搜索
    "search_placeholder",
    "search_count",
    "search_none",
    # 导入和导出
    "set_transfer",
    "set_transfer_hint",
    "export_config",
    "import_config",
    "export_dialog_title",
    "config_file_filter",
    "export_overwrite_title",
    "export_overwrite_text",
    "export_overwrite",
    "export_key_title",
    "export_key_text",
    "export_with_key",
    "export_masked",
    "export_done",
    "export_failed",
    "import_dialog_title",
    "import_confirm_title",
    "import_confirm_text",
    "import_confirm",
    "import_done",
    "import_nothing_title",
    "import_nothing_text",
    "import_notes_title",
    "import_unknown",
    "import_corrected",
    "import_key_kept",
    "import_more",
    "import_failed_title",
    "import_err_unreadable",
    "import_err_too_big",
    # import_err_bad_json（不带行号的那句）不在这里：走到它靠旧解释器对超深 JSON 直接
    # RecursionError（不给行号），新解释器报得出行号、走的是带行号那句。单测直接问映射钉住它
    "import_err_bad_json_line",
    "import_err_not_object",
    "import_err_empty",
    "import_write_failed",
    "dismiss",
    # 集成页
    "tab_plugins",
    "sect_plugins",
    "plugins_what",
    "plugins_pick",
    "plugins_pick_file",
    # 陪伴页：每周小报
    "set_weekly_report",
    "set_weekly_report_hint",
    # 高级页：小窝的那几项在右键菜单里改
    "set_elsewhere_home",
    "set_elsewhere_home_why",
}


# 这一条集成只为了把集成页走到：它问一个文件（「选…」那条路只有它才走得到）
class _Asking(Integration):
    id = "asking"
    permissions = (PERM_FILES,)
    settings = (Setting("todo", PATH),)


ASKING_WORDS = {  # 它那几句话，(中, 英)；内置集成的话在词条表里
    "plug_name_asking": ("问一句", "Asking"),
    "plug_what_asking": ("问你一个文件。", "Asks you for a file."),
    "plug_set_asking_todo": ("待办", "To-do"),
    "plug_set_asking_todo_why": ("一个文件。", "One file."),
}


def test_every_key_written_down_in_the_ui_code_exists():
    """代码里直接写出来的词条，zh 和 en 里都得有。取词缺了会静默回退，这一步把
    拼写错误拦在测试里（尤其是「保存失败」这种平时走不到的分支）。"""
    zh, en = _catalogs()["zh"], _catalogs()["en"]
    calls = re.compile(
        # 词条都是完整的词，末尾不会是下划线："plug_name_" + cls.id 这样拼出来的前缀不算
        r"""(?:i18n\.tr|_put|_row_block|_row|_hint_row|_sect)\((?:[^,()]+,\s*)?"([a-z][a-z0-9_]*[a-z0-9])\""""
    )
    hints = re.compile(
        r"""(?:hint_key|label_key|confirm_key|text_key|title_key|top_key)="([a-z][a-z_0-9]*)\""""
    )
    missing = []
    for name in ("settings", "integrations", "menu", "tray", "onboarding"):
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
    _fake_boxes(monkeypatch, settings_module)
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
    _FakeBox.pick = "confirm"
    dialog._on_forget_all()  # 全部忘掉 → 列表空了
    _FakeBox.pick = "cancel"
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
        _FakeBox.pick = "cancel"
        win.history_clear.click()  # 先问一句，点了取消
        win._personality_reset.click()
        state["broken"] = True
        _FakeBox.pick = "confirm"  # 点了「清空」「调回默认」，可这会儿出故障了
        win.history_clear.click()  # 清不掉
        win._personality_reset.click()  # 调不回去
        win._refresh_personality()  # 读不出来
        win._refresh_chat_history()  # 数不出来
        win.privacy_btn.click()  # 打不开
        state["broken"] = False
        win._refresh_personality()  # 又读得出来了：「调回默认」亮回来
        win.history_clear.click()  # 清空了
        win._personality_reset.click()  # 调回默认了
        _FakeBox.pick = "cancel"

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
            rename_pet=noop,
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

    from deskling.ui.onboarding import AdoptionDialog, RenameDialog

    who = {"now": ("cat", "f"), "broken": False}  # 屏幕上是谁；打开 broken：换不成

    def pick(character_id, variant_id):
        if who["broken"]:
            raise OSError("磁盘只读")
        who["now"] = (character_id, variant_id)
        return True

    adopt = AdoptionDialog(pick=pick, look=lambda: who["now"])
    rename = RenameDialog(name="皮皮", look=lambda: who["now"])
    for window in (adopt, rename):
        qtbot.addWidget(window)

    def side_windows():
        """领养的小窗三页走一遍（名字空着、起了名、换不成一只），改名的小窗改名、清空。"""
        adopt.show_page(0)
        adopt._name._edit.setText("")  # noqa: SLF001
        who["broken"] = True
        adopt.tiles()[0].click()  # 换不成：底下说一句
        who["broken"] = False
        adopt.next()
        adopt._name._edit.setText("皮皮")  # noqa: SLF001
        adopt.next()
        adopt.back()
        rename._page._edit.setText("毛毛")  # noqa: SLF001
        rename._page._edit.setText("")  # noqa: SLF001

    try:
        for lang in ("zh", "en"):
            i18n.set_language(lang)
            for window in (dialog, full, no_hotkeys):
                window._retranslate()
            adopt.retranslate()
            rename.retranslate()
            side_windows()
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


def test_the_advanced_search_and_transfer_words_are_really_used_by_the_ui(
    qtbot, tmp_path, monkeypatch, autostart, clean_env
):
    """高级页、搜索、配置的导入导出：每一条路都走一遍（导出打码 / 明文 / 不导了 / 盖掉旧文件 /
    写不进去，导入顺顺当当 / 有话要说 / 没要改的 / 各种坏文件 / 写不进去），沿路的词
    两种语言里都得有，占位符也要对得上。"""
    import uuid

    from deskling import platform
    from deskling.core import config as config_module
    from deskling.core.config import config_from_dict
    from deskling.ui import settings as settings_module
    from deskling.ui.settings import SettingsDialog

    monkeypatch.setattr(platform, "open_file", lambda path: True)
    _fake_boxes(monkeypatch, settings_module)
    i18n._ensure_loaded()  # 运行时那份目录：样例集成的话写在这里，界面才取得到
    zh, en = i18n._catalogs["zh"], i18n._catalogs["en"]
    for key, (zh_text, en_text) in ASKING_WORDS.items():
        monkeypatch.setitem(zh, key, zh_text)
        monkeypatch.setitem(en, key, en_text)
    asked = []  # (词条, 取回来的文案, 带没带参数)
    real = i18n.tr

    def spy(key, **kw):
        text = real(key, **kw)
        asked.append((key, text, bool(kw)))
        return text

    monkeypatch.setattr(i18n, "tr", spy)

    chosen = {"path": ""}  # 文件对话框这一次说选的是哪个文件

    def fake_save(parent, title, start, name_filter, selected_filter="", options=None):
        return chosen["path"], ""

    def fake_open(parent, title, start, name_filter=""):
        return chosen["path"], ""

    monkeypatch.setattr(settings_module.QFileDialog, "getSaveFileName", staticmethod(fake_save))
    monkeypatch.setattr(settings_module.QFileDialog, "getOpenFileName", staticmethod(fake_open))
    failing = {"write": False, "apply": False}
    real_write = settings_module.write_export
    real_apply = settings_module.apply_import

    def write_export(path, text):
        if failing["write"]:
            raise OSError("磁盘满了")
        real_write(path, text)

    def apply_import(path, plan):
        return False if failing["apply"] else real_apply(path, plan)

    monkeypatch.setattr(settings_module, "write_export", write_export)
    monkeypatch.setattr(settings_module, "apply_import", apply_import)

    # 和真的打开设置窗口时一样：配置是从主目录里那份文件读出来的
    code = f"x{uuid.uuid4().hex[:6]}"  # 随机代码，免得测试之间串
    key = f"sk-{code}-1234567890"
    stored = {"ai": {"api_key": key, "model": "m0"}}
    (tmp_path / "config.json").write_text(json.dumps(stored), encoding="utf-8")
    win = SettingsDialog(  # 带着一条会问你要文件的集成：集成页才有东西可走
        config_from_dict(stored, env={}),
        home=tmp_path,
        muted=False,
        on_save=lambda cfg, m: None,
        integrations=PluginHost([_Asking]),
    )
    qtbot.addWidget(win)
    incoming = tmp_path / "incoming.json"
    exported = tmp_path / "export.json"
    exported.write_text("旧的内容", encoding="utf-8")

    def pick_file(path, data=None):
        if data is not None:
            path.write_text(data, encoding="utf-8")
        chosen["path"] = str(path)

    def walk():
        chosen["path"] = ""  # 文件对话框这一回什么都没选
        win._plugin_fields[("asking", "todo")]._pick.click()  # 集成页：「选…」
        win._search.setText("key")  # 有找到的
        win._search.setText("zzz-nothing")  # 什么都没找到
        win.extra_body.setText("不是 JSON")
        win.extra_body.editingFinished.emit()  # 行下面的红字
        pick_file(exported)
        win.export_btn.click()  # 已经有这个文件了：不盖
        _FakeBox.pick = "confirm"
        win.export_btn.click()  # 盖掉。接着问 Key 怎么写：最后一颗是「取消」，不导了
        _FakeBox.pick = 1  # 导出，Key 打码（默认落在的那颗）
        win.export_btn.click()
        _FakeBox.pick = 0  # 带上 Key 明文
        win.export_btn.click()
        pick_file(tmp_path / "fails.json")  # 另存一个新名字：只问 Key 怎么写，这一颗就是明文
        failing["write"] = True
        win.export_btn.click()  # 没能导出
        failing["write"] = False
        _FakeBox.pick = "cancel"
        for data in (
            "",  # 空的
            "[1, 2, 3]",  # 最外层不是一对花括号
            '{\n  "ai": {\n    "model": "x",\n  }\n}\n',  # 第 4 行写坏了
            "[" * 3000,  # 套得太深
            "x" * (config_module.IMPORT_MAX_BYTES + 1),  # 太大
        ):
            pick_file(incoming, data)
            win.import_btn.click()
        pick_file(tmp_path)  # 选了个文件夹：读不出来
        win.import_btn.click()
        pick_file(incoming, "{}")
        win.import_btn.click()  # 没有要改的
        pick_file(incoming, json.dumps({"sound": {"volume": 0.2}}))
        win.import_btn.click()  # 先问一句，点了取消
        _FakeBox.pick = "confirm"
        pick_file(
            incoming,
            json.dumps(
                {
                    "sound": {"volume": 5},  # 超出范围：按能用的值来了
                    "what": 1,  # 不认识的键
                    "ai": {"api_key": "***", **{f"new_key_{n}": n for n in range(10)}},
                }
            ),
        )
        win.import_btn.click()  # 导入了，有几句要说的（不认识的键多到只报个数）
        pick_file(incoming, json.dumps({"sound": {"volume": 0.4}}))
        win.import_btn.click()  # 顺顺当当
        failing["apply"] = True
        win.import_btn.click()  # 写不进去
        failing["apply"] = False
        _FakeBox.pick = "cancel"

    try:
        for lang in ("zh", "en"):
            i18n.set_language(lang)
            walk()
    finally:
        i18n.set_language("zh")

    asked_keys = {key for key, _text, _kw in asked}
    assert asked_keys >= TRANSFER_KEYS, sorted(TRANSFER_KEYS - asked_keys)
    missing = sorted(key for key in asked_keys if key not in zh or key not in en)
    assert missing == []
    for key, text, had_args in asked:
        assert text != key, f"没有这个词: {key}"  # 缺词时 tr 会把 key 原样还回来
        if had_args:
            assert "{" not in text and "}" not in text, f"占位符对不上: {key}"
    # 带占位的词，占位真的换成了内容：不认识的键是 what 加十个 ai.new_key_*，
    # 列到第 8 个（what 和前七个），后面的只报个数
    shown = [box.text for box in _FakeBox.made]
    notes = [text for text in shown if "new_key_0" in text]
    assert len(notes) == 2, "中文、英文各说了一遍"
    assert all("new_key_6" in text and "new_key_7" not in text for text in notes)
    assert any("3" in text for text in notes)
    for lang in ("zh", "en"):  # 读不出来的那句，两种语言都真的弹出来过
        assert i18n.translated("import_err_unreadable", lang) in shown


def test_the_plain_bad_json_word_is_really_used(monkeypatch):
    """JSON 写坏、不带行号的那句只有「套得太深」才走到：旧解释器对超深 JSON 直接
    RecursionError（不给行号），新解释器给得出行号、走的是带行号那句。沿 UI 的路
    问不出它，直接问弹窗文案的映射，把这个词和带行号那句一起钉住。"""
    from deskling.core.config import ConfigImportError
    from deskling.ui.settings import SettingsDialog

    i18n._ensure_loaded()
    zh, en = i18n._catalogs["zh"], i18n._catalogs["en"]
    assert "import_err_bad_json" in zh and "import_err_bad_json" in en
    assert "import_err_bad_json_line" in zh and "import_err_bad_json_line" in en

    asked = []
    real = i18n.tr

    def spy(key, **kw):
        asked.append(key)
        return real(key, **kw)

    monkeypatch.setattr(i18n, "tr", spy)
    SettingsDialog._import_error(ConfigImportError("bad_json"))
    SettingsDialog._import_error(ConfigImportError("bad_json", 4))
    assert asked == ["import_err_bad_json", "import_err_bad_json_line"]
