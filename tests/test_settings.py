"""设置窗口：没有保存按钮，改了什么就立刻落盘并生效，而且绝不碰系统里真的开机自启。"""

import json
import sys
import time
from pathlib import Path

import pytest
from conftest import FakeWinreg
from PySide6.QtWidgets import QMessageBox

from deskling import platform
from deskling.ai import client as ai_client
from deskling.core import paths
from deskling.core.config import config_from_dict, read_config_file
from deskling.ui.settings import SettingsDialog, _Switch

KEY = "sk-original-1234567890"


@pytest.fixture
def make(tmp_path, qtbot, autostart, monkeypatch):
    """建一个设置窗口。返回 (窗口, 主目录, 保存回调收到的内容)。"""
    built = []

    def _make(config=None, muted=False, diagnose=None, **extra):
        """``extra`` 原样交给 SettingsDialog（记忆页的三个回调这些）。"""
        home = tmp_path / "home"
        home.mkdir(exist_ok=True)
        saved = []
        config = config or config_from_dict({"ai": {"api_key": KEY, "model": "m0"}}, env={})
        monkeypatch.setattr(platform, "open_file", lambda path: True)
        dialog = SettingsDialog(
            config,
            home=home,
            muted=muted,
            on_save=lambda cfg, is_muted: saved.append((cfg, is_muted)),
            diagnose=diagnose,
            **extra,
        )
        qtbot.addWidget(dialog)
        built.append((dialog, home, saved))
        return built[-1]

    return _make


def read(home):
    return json.loads((home / paths.CONFIG_FILE).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 打开时显示的是现在的值
def test_dialog_shows_current_values(make):
    dialog, _home, _saved = make(
        config_from_dict(
            {
                "sleep": {"auto_min": 7, "auto_max": 30, "idle_sleep_sec": 42},
                "behavior": {"nap_chance": 0.35, "random_call_interval": 99},
                "ai": {"api_key": KEY, "model": "m0", "api_base": "https://x/v1"},
            },
            env={},
        ),
        muted=True,
    )
    assert (dialog.nap_min.value(), dialog.nap_max.value(), dialog.idle_sleep.value()) == (
        7,
        30,
        42,
    )
    assert dialog.nap_chance.value() == 35 and dialog.call_interval.value() == 99
    assert dialog.api_key.text() == KEY
    assert dialog.model.text() == "m0"  # 地址/模型摆出存好的值，看得见才敢确认它存了
    assert dialog.api_base.text() == "https://x/v1"
    assert dialog.sound.isChecked() is False  # muted=True 进来，叫声是关的
    assert dialog.is_muted() is True


def test_key_is_masked_until_shown(make, qtbot):
    from PySide6.QtWidgets import QLineEdit

    dialog, _home, _saved = make()
    assert dialog.api_key.echoMode() == QLineEdit.EchoMode.Password
    dialog._show_key_action.setChecked(True)  # 框内的眼睛：显示明文
    assert dialog.api_key.echoMode() == QLineEdit.EchoMode.Normal


# ---------------------------------------------------------------- 改动即时落盘
def _settled(dialog, timeout=2.0):
    """等数字框的防抖过去，落盘并应用完成（要跑事件循环，QTimer 才会触发）。"""
    from PySide6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if not dialog._save_timer.isActive():
            return True
        time.sleep(0.01)
    return False


def test_editing_a_value_writes_and_applies_at_once(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.idle_sleep.setValue(0)
    dialog.call_interval.setValue(600)
    dialog.sound.setChecked(False)
    dialog.model.setText("new-model")
    dialog.model.editingFinished.emit()  # 文本框在失焦/回车时才算数
    (home / paths.CONFIG_FILE).write_text('{"_说明": "留着我"}', encoding="utf-8")

    assert _settled(dialog) and len(saved) == 1
    new_config, muted = saved[0]
    assert muted is True
    assert new_config.sleep.idle_sleep_sec == 0
    assert new_config.behavior.random_call_interval == 600
    assert new_config.ai.model == "new-model"
    data = read(home)
    assert data["_说明"] == "留着我"  # 原有的内容还在
    assert data["sleep"] == {"auto_min": 12, "auto_max": 20, "idle_sleep_sec": 0}
    assert "api_key" not in data["ai"]  # 没动过的 Key 不被写进文件


def test_nothing_is_written_until_something_changes(make, clean_env, qapp):
    dialog, home, saved = make()
    # 跑着事件循环等：防抖定时器真有机会触发（谁来一下，这里就会露馅）
    end = time.monotonic() + 0.8
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.01)
    assert saved == []
    assert not (home / paths.CONFIG_FILE).exists()
    assert dialog._status.text() == "改动即时生效"  # 没改过，就别闪「已保存」


def test_api_key_is_written_only_after_it_is_edited(make, clean_env):
    dialog, home, _saved = make(muted=False)
    dialog.api_key.setText(
        "sk-abcdef-typed-not-counted"
    )  # 程序改的不算用户改的；值长得假，敏感信息扫描能认出
    dialog.idle_sleep.setValue(0)
    assert _settled(dialog)
    assert "api_key" not in read(home)["ai"]


def test_an_edited_key_is_saved(make, clean_env, qtbot):
    dialog, home, _saved = make(muted=False)
    dialog.api_key.clear()
    qtbot.keyClicks(dialog.api_key, "sk-typed-by-user-1234567890")
    qtbot.keyPress(dialog.api_key, __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Key.Key_Return)
    assert _settled(dialog)
    assert read(home)["ai"]["api_key"] == "sk-typed-by-user-1234567890"


def test_backwards_nap_range_is_straightened(make, clean_env):
    dialog, home, _saved = make(muted=False)
    dialog.nap_min.setValue(40)
    dialog.nap_max.setValue(10)
    assert _settled(dialog)
    assert read(home)["sleep"] == {"auto_min": 10, "auto_max": 40, "idle_sleep_sec": 300}


def test_what_was_saved_can_be_read_back(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.nap_chance.setValue(80)
    dialog.daily_lines.setChecked(False)
    assert _settled(dialog)
    ((new_config, _muted),) = saved
    assert new_config == read_config_file(home / paths.CONFIG_FILE, env={})
    assert new_config.behavior.nap_chance == 0.8
    assert new_config.ai.daily_lines_enabled is False


# ---------------------------------------------------------------- 开机自启：只认系统
def test_autostart_is_toggled_through_the_system_not_the_config_file(make, autostart, clean_env):
    dialog, home, _saved = make(muted=False)
    assert dialog.autostart.isChecked() is False  # 系统里现在是关的
    dialog.autostart.setChecked(True)
    assert autostart["calls"] == [True] and autostart["enabled"] is True
    # 配置文件里不存这个状态（即时模式下压根没动过配置文件）
    data = read(home) if (home / paths.CONFIG_FILE).exists() else {}
    assert "autostart" not in json.dumps(data)


def test_checkbox_reflects_the_system_even_if_it_was_changed_elsewhere(make, autostart):
    autostart["enabled"] = True
    dialog, _home, _saved = make(muted=False)
    assert dialog.autostart.isChecked() is True


def test_turning_autostart_off_removes_it(make, autostart, clean_env):
    autostart["enabled"] = True
    dialog, _home, _saved = make(muted=False)
    dialog.autostart.setChecked(False)
    assert autostart["calls"] == [False] and autostart["enabled"] is False


def test_a_failed_autostart_change_rolls_the_switch_back(make, autostart, clean_env):
    autostart["error"] = "没能打开开机自启：拒绝访问"
    dialog, home, saved = make(muted=False)
    dialog.autostart.setChecked(True)
    assert dialog.autostart.isChecked() is False  # 开关回滚到系统里的事实
    assert "拒绝访问" in dialog._status.text()
    assert saved == [] and not (home / paths.CONFIG_FILE).exists()


def test_unchanged_autostart_is_left_alone(make, autostart, clean_env):
    dialog, _home, _saved = make(muted=False)
    dialog.idle_sleep.setValue(0)
    assert _settled(dialog)
    assert autostart["calls"] == []


def test_autostart_is_disabled_when_the_system_cannot_do_it(make, autostart, clean_env):
    autostart["supported"] = False
    dialog, _home, _saved = make(muted=False)
    assert dialog.autostart.isEnabled() is False and dialog.autostart.isChecked() is False
    assert autostart["calls"] == []


# ---------------------------------------------------------------- 测试连接
def test_connection_test_reports_success(make, qtbot, monkeypatch):
    monkeypatch.setattr(
        "deskling.ui.settings.chat_completion",
        lambda ai, messages, **kw: json.dumps({"say": "喵"}, ensure_ascii=False),
    )
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert dialog.ping_status.styleSheet() == ""  # 成功不标红
    assert "喵" not in dialog.ping_status.text()  # 只报通不通，不展示回复内容


def test_connection_test_counts_an_unreadable_reply_as_reachable(make, qtbot, monkeypatch):
    """服务器应答了、只是内容读不出来：链路是通的，也算成功。"""

    def unreadable(ai, messages, **kw):
        raise ai_client.AIError("回复是空的", kind="empty")

    monkeypatch.setattr("deskling.ui.settings.chat_completion", unreadable)
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert dialog.ping_status.styleSheet() == ""


def test_line_length_cap_is_saved(make, qtbot):
    dialog, home, _saved = make(muted=False)
    dialog.reply_max_chars.setValue(150)
    assert _settled(dialog)
    assert read(home)["ai"]["reply_max_chars"] == 150


def test_connection_test_reports_failure(make, qtbot, monkeypatch):
    def fail(ai, messages, **kw):
        raise ai_client.AIError("API Key 不对，去配置里看看（HTTP 401）", kind="http", status=401)

    monkeypatch.setattr("deskling.ui.settings.chat_completion", fail)
    dialog, _home, _saved = make(muted=False)
    dialog._test_connection()
    qtbot.waitUntil(lambda: "API Key" in dialog.ping_status.text(), timeout=5000)
    assert "#b4433a" in dialog.ping_status.styleSheet()


def test_connection_test_needs_a_key(make, monkeypatch):
    monkeypatch.setattr(
        "deskling.ui.settings.chat_completion",
        lambda *a, **k: pytest.fail("没有 Key 不应该发请求"),
    )
    dialog, _home, _saved = make(config=config_from_dict({}, env={}), muted=False)
    dialog._test_connection()
    assert "API Key" in dialog.ping_status.text()


def test_connection_test_uses_what_is_typed_not_what_is_saved(make, qtbot, monkeypatch):
    seen = []
    monkeypatch.setattr(
        "deskling.ui.settings.chat_completion",
        lambda ai, messages, **kw: seen.append(ai.model) or "ok",
    )
    dialog, _home, _saved = make(muted=False)
    dialog.model.setText("brand-new-model")
    dialog._test_connection()
    qtbot.waitUntil(lambda: "连上了" in dialog.ping_status.text(), timeout=5000)
    assert seen == ["brand-new-model"]


# ---------------------------------------------------------------- 诊断
def test_diagnose_button_writes_a_report_and_opens_it(make, monkeypatch, tmp_path):
    opened = []
    dialog, home, _saved = make(muted=False, diagnose=lambda: "诊断内容")
    monkeypatch.setattr(platform, "open_file", lambda path: opened.append(path) or True)
    dialog._run_diagnose()
    assert (home / "check-report.txt").read_text(encoding="utf-8") == "诊断内容\n"
    assert opened == [home / "check-report.txt"]


# ---------------------------------------------------------------- 开机自启的三个平台实现
def test_macos_autostart_writes_a_launch_agent(tmp_path):
    import plistlib

    from deskling.core import paths
    from deskling.platform import macos

    home = tmp_path / "home"
    assert macos.set_autostart(True, home=home) is None
    agent = plistlib.loads(macos.autostart_path(home).read_bytes())
    assert agent["Label"].endswith(".autostart") and agent["RunAtLoad"] is True
    if paths.is_frozen():
        assert agent["ProgramArguments"] == [sys.executable]
    else:
        assert agent["ProgramArguments"][1:] == ["-m", "deskling"]
        src = Path(agent["EnvironmentVariables"]["PYTHONPATH"])
        assert (src / "deskling" / "__init__.py").is_file()  # PYTHONPATH 真的指得到包
    assert macos.set_autostart(False, home=home) is None
    assert not macos.autostart_path(home).exists()
    assert macos.set_autostart(False, home=home) is None  # 本来就没开，再关一次也不报错


def test_windows_autostart_writes_a_run_entry(fake_winreg):
    from deskling.platform import windows

    reg = fake_winreg
    assert windows.autostart_enabled(reg=reg) is False
    assert windows.set_autostart(True, reg=reg) is None
    assert windows.autostart_enabled(reg=reg) is True
    command = reg.values()[windows.VALUE_NAME]
    assert "deskling" in command
    assert windows.set_autostart(False, reg=reg) is None
    assert windows.autostart_enabled(reg=reg) is False
    assert windows.set_autostart(False, reg=reg) is None


def test_windows_autostart_reports_errors(fake_winreg):
    from deskling.platform import windows

    class Locked(FakeWinreg):
        def OpenKey(self, root, path, reserved=0, access=0):
            raise OSError("拒绝访问")

    assert "拒绝访问" in windows.set_autostart(True, reg=Locked())
    assert "拒绝访问" in windows.set_autostart(False, reg=Locked())


def test_linux_autostart_writes_a_desktop_entry(tmp_path):
    from deskling.platform import linux

    home = tmp_path / "home"
    assert linux.set_autostart(True, home=home) is None
    entry = linux.autostart_path(home).read_text(encoding="utf-8")
    assert entry.startswith("[Desktop Entry]") and "Exec=" in entry and "deskling" in entry
    assert linux.set_autostart(False, home=home) is None
    assert not linux.autostart_path(home).exists()


def test_facade_functions_never_raise(monkeypatch):
    class Broken:
        autostart_supported = autostart_enabled = staticmethod(lambda: 1 / 0)

        @staticmethod
        def set_autostart(enabled):
            raise RuntimeError("炸了")

    monkeypatch.setattr(platform, "current", lambda: Broken())
    assert platform.autostart_supported() is False
    assert platform.autostart_enabled() is False
    assert "炸了" in platform.set_autostart(True)


# ---------------------------------------------------------------- 界面语言
def test_language_choice_is_saved_and_applies_at_once(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    assert len(saved) == 1  # 语言不进防抖，立刻落盘
    assert read(home)["ui"] == {"language": "en"}
    ((new_config, _muted),) = saved
    assert new_config.ui.language == "en"


def test_language_defaults_to_the_configured_value(make):
    dialog, _home, _saved = make(
        config=config_from_dict({"ui": {"language": "en"}}, env={}), muted=False
    )
    assert dialog.current_language() == "en"


def test_dialog_speaks_the_current_ui_language(make):
    from deskling.core import i18n

    i18n.set_language("en")
    try:
        dialog, _home, _saved = make(muted=False)
        from PySide6.QtWidgets import QToolButton

        assert dialog.windowTitle() == "Settings · Deskling"
        navs = [b.text() for b in dialog.findChildren(QToolButton) if b.objectName() == "nav"]
        assert navs[0] == "General"
        assert dialog._status.text() == "Changes apply instantly"
    finally:
        i18n.set_language("zh")


def test_switching_language_refreshes_everything(make):
    """开着窗口换语言：窗口标题、数字框单位、语言下拉都要跟着换，不能留夹生文案。"""
    from deskling.core import i18n

    dialog, _home, _saved = make(muted=False)
    assert dialog.windowTitle() == "设置 · Deskling"  # 建窗口时是中文
    assert dialog.nap_min.suffix() == " 秒"
    assert dialog.daily_count.suffix() == " 句"
    assert dialog.language.itemText(0) == "自动（跟随系统）"

    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert dialog.windowTitle() == "Settings · Deskling"
        assert dialog.nap_min.suffix() == " s"
        assert dialog.call_interval.suffix() == " s"
        assert dialog.daily_count.suffix() == " lines"
        assert dialog.language.itemText(0) == "Automatic (follow system)"
    finally:
        i18n.set_language("zh")
    dialog._retranslate()
    assert dialog.windowTitle() == "设置 · Deskling"
    assert dialog.daily_count.suffix() == " 句"


# ---------------------------------------------------------------- 动效与减弱动态
def _drive(dialog, ms=400):
    """跑一会儿事件循环，让动画播完。"""
    from PySide6.QtCore import QElapsedTimer

    timer = QElapsedTimer()
    timer.start()
    while not timer.hasExpired(ms):
        qapp_process_events()


def qapp_process_events():
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()


def test_reduced_motion_removes_displacement(make, monkeypatch):
    """系统开「减弱动态效果」：换页只剩淡入，页面不位移，胶囊直接落位。"""
    import pytest

    pytest.importorskip("PySide6")
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: True)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    qapp_process_events()
    page_before = dialog._content.currentWidget().pos()

    dialog._nav_buttons[1].setChecked(True)
    dialog._slide_pill(animate=True)  # 内部应因减弱动态直接落位，不播动画
    dialog._content.setCurrentIndex(1)
    for _ in range(5):
        qapp_process_events()
    assert dialog._content.currentWidget().pos() == page_before  # 页面没有位移
    g = dialog._nav_buttons[1].geometry()
    target = __import__("PySide6.QtCore", fromlist=["QRect"]).QRect(
        g.x() - 4, g.y() - 2, g.width() + 8, g.height() + 4
    )
    assert dialog._pill.geometry() == target  # 胶囊立刻落到新位置（没有中间帧）


def test_page_switch_slides_in_and_settles(make, monkeypatch):
    """正常动效：新页从侧栏同侧（左侧）进入，动画结束钉回真实位置。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: False)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    final = dialog._content.widget(1).pos()

    dialog._nav_buttons[1].setChecked(True)
    dialog._content.setCurrentIndex(1)
    qapp_process_events()
    assert dialog._content.widget(1).x() <= final.x()  # 动画中在落位左侧（从左进入）
    _drive(dialog, 400)
    assert dialog._content.widget(1).pos() == final  # 末帧钉回真实位置


def test_rapid_page_switching_never_sticks(make, monkeypatch):
    """快速连点：中途换目标也从当前帧接管，最后一页落位正确、不锁死。"""
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module.platform, "reduce_motion_enabled", lambda: False)
    dialog, _home, _saved = make(muted=False)
    dialog.show()
    for _ in range(5):
        qapp_process_events()

    for i in (1, 2, 0):  # 连着点三个分类
        dialog._nav_buttons[i].setChecked(True)
        dialog._content.setCurrentIndex(i)
        for _ in range(3):
            qapp_process_events()
    _drive(dialog, 500)
    current = dialog._content.widget(0)
    expected = current.pos()
    _drive(dialog, 300)
    assert dialog._content.currentWidget() is current
    assert current.pos() == expected  # 停在真实落位，不漂移


# ---------------------------------------------------------------- 资源包
def test_pack_switches_list_packs_and_values_follow_them(make, tmp_path):
    """主目录 packs/ 里有的包出现在设置里；开关状态进 values。"""
    home = tmp_path / "home"
    pack_root = home / "packs" / "cat_fashion"
    pack_root.mkdir(parents=True)
    (pack_root / "pack.json").write_text(
        json.dumps(
            {"id": "cat_fashion", "name": "猫猫换装", "description": "给猫猫加一套夜行配色"}
        ),
        encoding="utf-8",
    )
    dialog, _home, _saved = make()
    assert dialog.packs_enabled() == ()  # 默认不启用（显式白名单）
    dialog._pack_switches["cat_fashion"].setChecked(True)
    assert dialog.values().packs.enabled == ("cat_fashion",)
    dialog._pack_switches["cat_fashion"].setChecked(False)
    assert dialog.values().packs.enabled == ()


def test_packs_get_their_own_tab(make, tmp_path):
    """资源包独立一页：侧栏六个分类，最后一页是包列表（不在常规页里）。"""
    home = tmp_path / "home"
    pack_root = home / "packs" / "cat_fashion"
    pack_root.mkdir(parents=True)
    (pack_root / "pack.json").write_text(
        json.dumps({"id": "cat_fashion", "name": "猫猫换装"}), encoding="utf-8"
    )
    dialog, _home, _saved = make()
    assert len(dialog._nav_buttons) == 6
    dialog._nav_buttons[5].setChecked(True)
    dialog._content.setCurrentIndex(5)
    page = dialog._content.widget(5)
    assert dialog._pack_switches["cat_fashion"] in page.findChildren(_Switch)


def test_open_packs_dir_creates_the_folder_first(make, tmp_path, monkeypatch):
    """「打开包目录」先把还不存在的 packs/ 建出来再打开——对着不存在的
    路径 open，macOS 上只会静默失败，按钮看起来就是「没反应」。"""
    dialog, home, _saved = make()
    # make 内部也 patch 了 open_file，这里要放在它之后才盖得住
    opened = []
    monkeypatch.setattr(platform, "open_file", lambda path: opened.append(Path(path)) or True)
    assert not (home / "packs").exists()
    dialog._open_packs_dir()
    assert (home / "packs").is_dir()
    assert opened == [home / "packs"]


# ---------------------------------------------------------------- 六个分类
def test_sidebar_lists_six_categories_and_each_page_sits_in_its_slot(make):
    """侧栏从上到下六个分类；内容区按同一个下标取页，所以每页得在自己的位置上。"""
    from PySide6.QtWidgets import QToolButton

    dialog, _home, _saved = make()
    navs = [b.text() for b in dialog.findChildren(QToolButton) if b.objectName() == "nav"]
    assert navs == ["常规", "作息", "陪伴", "记忆", "AI 对话", "资源包"]
    content = dialog._content
    assert content.count() == 6
    general, rhythm, company, memory, ai, _packs = (content.widget(i) for i in range(6))
    # 控件都嵌在各自的行里，问「这一页是不是它的祖先」
    assert general.isAncestorOf(dialog.volume) and general.isAncestorOf(dialog.sound)
    assert rhythm.isAncestorOf(dialog.nap_min) and rhythm.isAncestorOf(dialog.bedtime_weekday)
    assert company.isAncestorOf(dialog.hourly_budget) and company.isAncestorOf(dialog.quiet)
    assert company.isAncestorOf(dialog.focus_mode) and company.isAncestorOf(dialog.pomodoro_work)
    assert memory.isAncestorOf(dialog.memory)
    assert ai.isAncestorOf(dialog.api_key)
    assert dialog._memory_page_index == 3
    assert [btn.text() for btn in dialog._nav_buttons] == navs


# ---------------------------------------------------------------- 常规页：音量
def test_volume_slider_shows_the_saved_volume(make):
    from PySide6.QtWidgets import QSlider

    dialog, _home, _saved = make(
        config=config_from_dict({"sound": {"volume": 0.37}}, env={}), muted=False
    )
    assert dialog.findChild(QSlider) is dialog.volume
    assert (dialog.volume.minimum(), dialog.volume.maximum(), dialog.volume.value()) == (0, 100, 37)
    assert dialog.volume_label.text() == "37 %"
    assert dialog.values().sound.volume == 0.37


def test_volume_slider_saves_the_volume(make, clean_env):
    dialog, home, saved = make(muted=False)
    dialog.volume.setValue(64)
    assert dialog.volume_label.text() == "64 %"  # 旁边的百分数立刻跟着动
    assert _settled(dialog) and len(saved) == 1
    assert read(home)["sound"] == {"volume": 0.64}
    (new_config, _muted) = saved[0]
    assert new_config.sound.volume == 0.64
    dialog.volume.setValue(0)
    assert _settled(dialog)
    assert read(home)["sound"] == {"volume": 0.0}  # 拉到头是 0，不是「没存」


def test_volume_slider_paints_its_own_track():
    """滑块的轨道是用主题配色画的，不能交回给系统。

    macOS 深色外观下系统的轨道是半透明的浅色，落在这块白底上就看不见了，
    只剩一枚悬空的圆把手。测试环境（fusion）里复现不出来，所以在这里守着这几条样式。
    """
    from deskling.ui import settings as settings_module

    style = settings_module.STYLE
    for selector in (
        "QSlider::groove:horizontal",
        "QSlider::sub-page:horizontal",
        "QSlider::handle:horizontal",
    ):
        assert selector in style, selector
    groove = style.split("QSlider::groove:horizontal", 1)[1].split("}", 1)[0]
    assert f"background: {settings_module.SWITCH_OFF}" in groove  # 没走到的那一截
    filled = style.split("QSlider::sub-page:horizontal", 1)[1].split("}", 1)[0]
    assert f"background: {settings_module.ACCENT}" in filled  # 走过的那一截，和开关一个颜色


# ---------------------------------------------------------------- 作息页：深夜作息
def test_bedtime_switch_greys_out_the_two_times_and_is_saved(make, clean_env):
    dialog, home, _saved = make()
    assert dialog.bedtime.isChecked()
    assert (dialog.bedtime_weekday.hhmm(), dialog.bedtime_weekend.hhmm()) == ("23:30", "00:30")
    assert all(row.isEnabled() for row in dialog._bedtime_rows)

    dialog.bedtime.setChecked(False)
    assert not any(row.isEnabled() for row in dialog._bedtime_rows)  # 两行连标签一起淡下去
    assert dialog.bedtime_weekday.isEnabled() is False
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert data["bedtime_enabled"] is False
    # 关掉只是不生效，时间留着：再打开还是自己定的那两个点
    assert (data["bedtime_weekday"], data["bedtime_weekend"]) == ("23:30", "00:30")

    dialog.bedtime.setChecked(True)
    assert all(row.isEnabled() for row in dialog._bedtime_rows)


def test_saved_bedtimes_are_shown_even_when_written_loosely(make, clean_env):
    """存成 "9:05" 也能读出来摆进框里；写坏了的那个回到默认值。"""
    from PySide6.QtCore import QTime

    config = config_from_dict(
        {"behavior": {"bedtime_weekday": "9:05", "bedtime_weekend": "写坏了"}}, env={}
    )
    assert config.behavior.bedtime_weekday == "09:05"  # config_from_dict 已经规整过了
    dialog, home, _saved = make(config=config)
    assert (dialog.bedtime_weekday.hhmm(), dialog.bedtime_weekend.hhmm()) == ("09:05", "00:30")
    dialog.bedtime_weekend.setTime(QTime(1, 15))
    assert _settled(dialog)
    assert read(home)["behavior"]["bedtime_weekend"] == "01:15"


def test_time_steps_in_quarter_hours_and_wraps_around_midnight(make):
    from PySide6.QtCore import QTime
    from PySide6.QtWidgets import QTimeEdit

    dialog, _home, _saved = make()
    edit = dialog.bedtime_weekday
    assert edit.displayFormat() == "HH:mm"  # 24 小时制
    edit.setTime(QTime(23, 50))
    edit.setCurrentSection(QTimeEdit.Section.MinuteSection)
    edit.stepBy(1)  # 向上一档：越过午夜回到 0 点
    assert edit.hhmm() == "00:00"
    edit.stepBy(-1)  # 向下一档：23:45
    assert edit.hhmm() == "23:45"
    edit.stepBy(-1)
    assert edit.hhmm() == "23:30"
    edit.stepBy(-2)  # 一次跨两档
    assert edit.hhmm() == "23:00"


# ---------------------------------------------------------------- 陪伴页
def test_company_page_saves_how_much_it_talks(make, clean_env):
    dialog, home, _saved = make()
    assert dialog.hourly_budget.value() == 2 and dialog.line_dedup.isChecked()
    assert (dialog.hourly_budget.minimum(), dialog.hourly_budget.maximum()) == (0, 20)
    dialog.hourly_budget.setValue(0)  # 0 = 不限
    dialog.line_dedup.setChecked(False)
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert data["hourly_line_budget"] == 0
    assert data["line_dedup_enabled"] is False


def test_quiet_hours_switch_off_saves_empty_strings(make, clean_env):
    """免打扰的开关关着，配置里两个时间就是空串（空串才表示「没开」）。"""
    config = config_from_dict(
        {"behavior": {"quiet_hours_start": "22:00", "quiet_hours_end": "08:00"}}, env={}
    )
    dialog, home, _saved = make(config=config)
    assert dialog.quiet.isChecked()
    assert (dialog.quiet_start.hhmm(), dialog.quiet_end.hhmm()) == ("22:00", "08:00")
    assert all(row.isEnabled() for row in dialog._quiet_rows)

    dialog.quiet.setChecked(False)
    assert not any(row.isEnabled() for row in dialog._quiet_rows)  # 两行置灰
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert (data["quiet_hours_start"], data["quiet_hours_end"]) == ("", "")


def test_turning_quiet_hours_on_saves_the_times(make, clean_env):
    from PySide6.QtCore import QTime

    dialog, home, _saved = make()  # 默认没开
    assert dialog.quiet.isChecked() is False
    assert not any(row.isEnabled() for row in dialog._quiet_rows)
    dialog.quiet.setChecked(True)
    assert all(row.isEnabled() for row in dialog._quiet_rows)
    # 刚打开、还没存过时间：框里摆的是建议值 22:00 ~ 08:00，可以跨过午夜
    assert (dialog.quiet_start.hhmm(), dialog.quiet_end.hhmm()) == ("22:00", "08:00")
    dialog.quiet_start.setTime(QTime(21, 30))
    dialog.quiet_end.setTime(QTime(7, 0))
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert (data["quiet_hours_start"], data["quiet_hours_end"]) == ("21:30", "07:00")


def test_focus_and_return_ritual_switches_are_saved(make, clean_env):
    dialog, home, _saved = make()
    assert dialog.focus_mode.isChecked() and dialog.return_ritual.isChecked()
    dialog.focus_mode.setChecked(False)
    dialog.return_ritual.setChecked(False)
    assert _settled(dialog)
    data = read(home)["behavior"]
    assert data["focus_mode"] is False and data["return_ritual"] is False


def test_pomodoro_lengths_stay_in_range_and_are_saved(make, clean_env):
    config = config_from_dict({"pomodoro": {"work_min": 50, "break_min": 10}}, env={})
    dialog, home, _saved = make(config=config)
    assert (dialog.pomodoro_work.value(), dialog.pomodoro_break.value()) == (50, 10)
    assert (dialog.pomodoro_work.minimum(), dialog.pomodoro_work.maximum()) == (5, 120)
    assert (dialog.pomodoro_break.minimum(), dialog.pomodoro_break.maximum()) == (1, 60)
    dialog.pomodoro_work.setValue(999)  # 数字框自己会夹在范围里
    dialog.pomodoro_break.setValue(0)
    assert (dialog.pomodoro_work.value(), dialog.pomodoro_break.value()) == (120, 1)
    assert _settled(dialog)
    assert read(home)["pomodoro"] == {"work_min": 120, "break_min": 1}


# ---------------------------------------------------------------- 保存：以打开时的配置为底
def test_values_start_from_the_config_the_dialog_was_opened_with(make, monkeypatch):
    """界面上还没有的配置项，保存时要原样留着，不能被默认值冲掉。"""
    from deskling.ui import settings as settings_module

    config = config_from_dict({"ai": {"api_key": KEY, "model": "m0"}}, env={})
    real = settings_module.settings_values

    def with_a_field_the_ui_does_not_show(cfg):
        data = real(cfg)
        data["ai"]["timeout_sec"] = 77  # 假装以后配置里多了这一项、界面还没跟上
        return data

    monkeypatch.setattr(settings_module, "settings_values", with_a_field_the_ui_does_not_show)
    dialog, _home, _saved = make(config=config)
    dialog.idle_sleep.setValue(60)
    assert dialog.values().ai.timeout_sec == 77  # 原样带过去
    assert dialog.values().sleep.idle_sleep_sec == 60  # 界面上改的照改
    assert config.ai.timeout_sec != 77  # 传进来的那份配置没被动过


def test_saving_one_thing_leaves_the_untouched_keys_alone(make, clean_env):
    """只改一项，别的键（包括新加的那些）落盘时和打开时一模一样。"""
    config = config_from_dict(
        {
            "behavior": {
                "quiet_hours_start": "21:00",
                "quiet_hours_end": "07:30",
                "bedtime_weekday": "22:45",
                "hourly_line_budget": 6,
                "line_dedup_enabled": False,
                "focus_mode": False,
                "return_ritual": False,
                "bedtime_enabled": False,
                "memory_enabled": False,
            },
            "sound": {"volume": 0.2},
            "pomodoro": {"work_min": 45, "break_min": 15},
        },
        env={},
    )
    dialog, home, saved = make(config=config)
    dialog.nap_chance.setValue(10)
    assert _settled(dialog) and len(saved) == 1
    behavior = read(home)["behavior"]
    assert behavior["hourly_line_budget"] == 6 and behavior["line_dedup_enabled"] is False
    assert behavior["focus_mode"] is False and behavior["return_ritual"] is False
    assert behavior["bedtime_enabled"] is False and behavior["memory_enabled"] is False
    assert (behavior["bedtime_weekday"], behavior["bedtime_weekend"]) == ("22:45", "00:30")
    assert (behavior["quiet_hours_start"], behavior["quiet_hours_end"]) == ("21:00", "07:30")
    data = read(home)
    assert data["sound"] == {"volume": 0.2}
    assert data["pomodoro"] == {"work_min": 45, "break_min": 15}


# ---------------------------------------------------------------- 记忆页
MEMORIES = [
    ("m1", "name", "叫我阿茶"),
    ("m2", "todo", "周五之前交周报"),
    ("m3", "preference", "喜欢喝乌龙茶"),
    ("m4", "fact", "养了一盆薄荷"),
]


class MemoryBox:
    """记忆的替身：一个列表，加两本流水账。"""

    def __init__(self, items=MEMORIES):
        self.items = list(items)
        self.forgotten = []
        self.cleared = 0

    def list(self):
        return list(self.items)

    def forget(self, memory_id):
        self.forgotten.append(memory_id)
        self.items = [item for item in self.items if item[0] != memory_id]

    def clear(self):
        self.cleared += 1
        self.items = []


def memory_dialog(make, **overrides):
    """带记忆回调的设置窗口。返回 (窗口, 主目录, 保存回调收到的内容, 替身)。"""
    box = MemoryBox()
    callbacks = dict(memories=box.list, forget_memory=box.forget, clear_memories=box.clear)
    callbacks.update(overrides)
    dialog, home, saved = make(**callbacks)
    return dialog, home, saved, box


def memory_tags(dialog):
    from PySide6.QtWidgets import QLabel

    return [
        label.text()
        for row in dialog._memory_rows
        for label in row.findChildren(QLabel)
        if label.objectName() == "tag"
    ]


def memory_texts(dialog):
    from PySide6.QtWidgets import QLabel

    return [
        label.text()
        for row in dialog._memory_rows
        for label in row.findChildren(QLabel)
        if label.objectName() != "tag"
    ]


def forget_buttons(dialog):
    from PySide6.QtWidgets import QPushButton

    return [button for row in dialog._memory_rows for button in row.findChildren(QPushButton)]


def test_memory_page_lists_what_it_remembers_with_a_kind_tag_each(make):
    dialog, _home, _saved, _box = memory_dialog(make)
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert memory_texts(dialog) == ["叫我阿茶", "周五之前交周报", "喜欢喝乌龙茶", "养了一盆薄荷"]
    assert len(forget_buttons(dialog)) == 4  # 每条都能单独忘掉
    assert dialog._forget_all.text() == "全部忘掉" and not dialog._forget_all.isHidden()
    assert dialog._memory_hint.text() == "只存在这台电脑上，可以随时删掉。"
    assert dialog._memory_list.isEnabled()
    assert dialog._status.text() == "改动即时生效"  # 读列表不算改动，状态条不动


def test_forgetting_one_memory_calls_back_and_refreshes_the_list(make):
    dialog, home, saved, box = memory_dialog(make)
    forget_buttons(dialog)[1].click()
    assert box.forgotten == ["m2"]
    assert memory_tags(dialog) == ["称呼", "喜好", "其他"]  # 那一行当场消失
    assert memory_texts(dialog) == ["叫我阿茶", "喜欢喝乌龙茶", "养了一盆薄荷"]
    assert dialog._status.text() == "忘掉了"
    # 记忆不在配置里：不落盘、不惊动正在运行的桌宠
    assert saved == [] and not (home / paths.CONFIG_FILE).exists()


def test_an_unknown_memory_kind_falls_back_to_other(make):
    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [("m9", "secret", "不知道是什么")]
    )
    assert memory_tags(dialog) == ["其他"]


def test_an_empty_memory_list_says_so_and_hides_the_button(make):
    dialog, _home, _saved, box = memory_dialog(make, memories=lambda: [])
    assert memory_tags(dialog) == [] and memory_texts(dialog) == ["它还没记住什么。"]
    assert dialog._forget_all.isHidden()  # 没东西可忘，按钮就不露面
    dialog._on_forget_all()  # 空列表直接返回，连确认框都不弹
    assert box.cleared == 0


class FakeMessageBox:
    """确认框的替身：记下摆出来的两颗按钮，点哪颗由 ``pick`` 说了算。"""

    made = []  # 每次弹出来的框，按顺序
    pick = "cancel"  # cancel：点「取消」；confirm：点最后一颗
    Icon = QMessageBox.Icon  # 枚举借用真的
    ButtonRole = QMessageBox.ButtonRole

    def __init__(self, parent=None):
        self.added = []  # (文字, 角色)
        self.default = None
        self.escape = None
        FakeMessageBox.made.append(self)

    def setIcon(self, icon):
        pass

    def setWindowTitle(self, text):
        self.title = text

    def setText(self, text):
        self.text = text

    def addButton(self, text, role):
        self.added.append((text, role))
        return text

    def setDefaultButton(self, button):
        self.default = button

    def setEscapeButton(self, button):
        self.escape = button

    def exec(self):
        return 0

    def clickedButton(self):
        if FakeMessageBox.pick == "confirm":
            return self.added[-1][0]
        return self.added[0][0]


def test_forget_all_asks_first_and_cancel_leaves_everything_alone(make, monkeypatch):
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module, "QMessageBox", FakeMessageBox)
    dialog, _home, _saved, box = memory_dialog(make)
    FakeMessageBox.made.clear()
    FakeMessageBox.pick = "cancel"
    dialog._forget_all.click()
    (popped,) = FakeMessageBox.made
    assert (popped.title, popped.text) == ("全部忘掉？", "它记住的这些都会删掉，删了就想不起来了。")
    assert [text for text, _role in popped.added] == ["取消", "全部忘掉"]
    # 回车和 Esc 都落在「取消」上：清空这件事要专门去点那一下
    assert popped.default == "取消" and popped.escape == "取消"
    assert box.cleared == 0
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert not dialog._forget_all.isHidden()


def test_forget_all_clears_only_after_the_confirm_button(make, monkeypatch):
    from deskling.ui import settings as settings_module

    monkeypatch.setattr(settings_module, "QMessageBox", FakeMessageBox)
    dialog, _home, _saved, box = memory_dialog(make)
    FakeMessageBox.made.clear()
    FakeMessageBox.pick = "confirm"
    dialog._forget_all.click()
    assert box.cleared == 1
    assert memory_tags(dialog) == [] and memory_texts(dialog) == ["它还没记住什么。"]
    assert dialog._forget_all.isHidden()
    assert dialog._status.text() == "都忘掉了"


def test_memory_page_without_callbacks_shows_only_the_switch(make):
    from PySide6.QtWidgets import QPushButton

    dialog, _home, _saved = make()
    assert dialog._memory_list is None and dialog._forget_all is None
    memory_page = dialog._content.widget(3)
    assert not memory_page.findChildren(QPushButton)
    dialog._load_memories()  # 这些都不该炸
    dialog._on_forget("m1")
    dialog._on_forget_all()
    dialog._retranslate()
    dialog.memory.setChecked(False)
    assert dialog._memory_hint.text() == "关掉之后不再记新的事，已经记下的可以在这里删掉。"


def test_memory_page_with_only_a_list_callback(make):
    """只给了列表：能看，不能删（两颗按钮都不出）。"""
    dialog, _home, _saved = make(memories=lambda: list(MEMORIES))
    assert dialog._memory_list is not None and dialog._forget_all is None
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert forget_buttons(dialog) == []
    dialog._on_forget("m1")
    dialog._on_forget_all()


def test_memory_callbacks_that_fail_do_not_break_the_window(make, monkeypatch):
    from deskling.ui import settings as settings_module

    def explode(*args):
        raise OSError("磁盘只读")

    monkeypatch.setattr(settings_module, "_confirm", lambda *args: True)
    dialog, _home, _saved = make(
        memories=lambda: list(MEMORIES), forget_memory=explode, clear_memories=explode
    )
    forget_buttons(dialog)[0].click()
    assert dialog._status.text() == "没能删掉，再试一次。"
    assert len(dialog._memory_rows) == 4  # 删失败了，列表原样留着
    dialog._on_forget_all()
    assert dialog._status.text() == "没能删掉，再试一次。"
    assert len(dialog._memory_rows) == 4
    dialog.memory.setChecked(True)  # 窗口还活着，照常能用


def test_a_memory_list_that_cannot_be_read_is_reported_not_fatal(make):
    def explode():
        raise OSError("磁盘只读")

    dialog, _home, _saved = make(memories=explode)
    assert dialog._status.text() == "没能读到它记住的事。"
    assert memory_texts(dialog) == ["它还没记住什么。"]  # 读不到就当空的，窗口照常打开


def test_turning_memory_off_greys_out_the_list_and_is_saved(make, clean_env):
    dialog, home, _saved, _box = memory_dialog(make)
    dialog.memory.setChecked(False)
    assert dialog._memory_list.isEnabled() is False  # 列表整块淡下去
    assert dialog._memory_hint.text() == "关掉之后不再记新的事，已经记下的可以在这里删掉。"
    assert _settled(dialog)
    assert read(home)["behavior"]["memory_enabled"] is False
    dialog.memory.setChecked(True)
    assert dialog._memory_list.isEnabled()
    assert dialog._memory_hint.text() == "只存在这台电脑上，可以随时删掉。"


def test_memories_are_read_again_each_time_the_page_is_opened(make):
    dialog, _home, _saved, box = memory_dialog(make)
    box.items.append(("m5", "fact", "下午三点开会"))
    assert len(dialog._memory_rows) == 4  # 还没翻过去，列表没变
    dialog._content.setCurrentIndex(3)
    assert memory_texts(dialog)[-1] == "下午三点开会"  # 翻过来重新读
    box.items = []
    dialog._content.setCurrentIndex(0)
    dialog._content.setCurrentIndex(3)
    assert memory_texts(dialog) == ["它还没记住什么。"]
    assert dialog._forget_all.isHidden()


def test_a_lot_of_memories_scroll_instead_of_stretching_the_window(make):
    from deskling.ui.settings import MEMORY_LIST_MAX

    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [(f"m{i}", "fact", f"第 {i} 件小事") for i in range(40)]
    )
    assert len(dialog._memory_rows) == 40
    dialog._content.setCurrentIndex(3)  # 翻到记忆页再显示：没显示过的页量不出真实宽度
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    assert dialog._memory_list.width() == 408  # 640 - 侧栏 184 - 页边距 48
    assert dialog._memory_list.height() == MEMORY_LIST_MAX
    assert dialog._memory_list.verticalScrollBar().maximum() > 0  # 多出来的在框里滚
    assert dialog.height() <= 720  # 小笔记本的屏幕也放得下


def test_long_memories_wrap_instead_of_widening_the_dialog(make):
    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [("m1", "fact", "这是一条很长的记忆" * 12)]
    )
    dialog._content.setCurrentIndex(3)
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    assert dialog.width() == 640  # 窗口宽度不变
    assert dialog._memory_list.height() > 60  # 换行之后列表变高了，没有把文字挤成一行省略
    assert dialog._memory_list.horizontalScrollBar().maximum() == 0  # 也没有横向溢出去被裁掉
    assert dialog._memory_list.height() < 264  # 一条长记忆还用不着滚动


def test_short_memories_sit_centered_in_their_rows(make):
    """一行记忆：小牌、内容、「忘掉」各占各的，都竖着居中，谁也不被谁拉长。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    dialog, _home, _saved, _box = memory_dialog(
        make, memories=lambda: [("m1", "fact", "这是一条很长的记忆" * 12), ("m2", "name", "阿茶")]
    )
    dialog._content.setCurrentIndex(3)
    dialog.show()
    for _ in range(5):
        qapp_process_events()
    long_row, short_row = dialog._memory_rows
    tag = long_row.findChild(QLabel, "tag")
    text = next(label for label in long_row.findChildren(QLabel) if label.objectName() != "tag")
    button = long_row.findChild(QPushButton)
    assert text.height() > 60  # 内容折成了多行
    assert tag.height() == tag.sizeHint().height() <= 24  # 小牌还是那一枚小牌
    assert button.height() == button.sizeHint().height()
    middle = long_row.height() / 2
    assert abs(tag.y() + tag.height() / 2 - middle) <= 2  # 竖着居中
    assert abs(button.y() + button.height() / 2 - middle) <= 2
    assert short_row.height() < long_row.height()


def test_memory_page_retranslates(make):
    from deskling.core import i18n

    dialog, _home, _saved, _box = memory_dialog(make)
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert memory_tags(dialog) == ["Name", "To-do", "Likes", "Other"]
        assert dialog._forget_all.text() == "Forget all"
        assert [button.text() for button in forget_buttons(dialog)] == ["Forget"] * 4
        assert dialog._memory_hint.text() == "Kept only on this computer. Delete it anytime."
    finally:
        i18n.set_language("zh")
    dialog._retranslate()
    assert memory_tags(dialog) == ["称呼", "待办", "喜好", "其他"]
    assert memory_texts(dialog) == ["叫我阿茶", "周五之前交周报", "喜欢喝乌龙茶", "养了一盆薄荷"]


def test_memory_texts_line_up_under_each_other_in_every_language(make, qapp):
    """英文里 Name 比 To-do 短：小牌不统一宽度，每条记忆的内容就从不同的位置起头。"""
    from PySide6.QtWidgets import QLabel

    from deskling.core import i18n

    dialog, _home, _saved, _box = memory_dialog(make)
    dialog._content.setCurrentIndex(3)
    dialog.show()
    try:
        for kinds in (["称呼", "待办", "喜好", "其他"], ["Name", "To-do", "Likes", "Other"]):
            dialog._retranslate()
            qapp.processEvents()
            tags, texts = [], []
            for row in dialog._memory_rows:
                for label in row.findChildren(QLabel):
                    (tags if label.objectName() == "tag" else texts).append(label)
            assert [tag.text() for tag in tags] == kinds
            assert len({tag.width() for tag in tags}) == 1
            assert len({text.x() for text in texts}) == 1  # 内容那一列对得齐
            i18n.set_language("en")
    finally:
        i18n.set_language("zh")


def test_new_pages_retranslate_their_labels(make):
    from deskling.core import i18n

    dialog, _home, _saved = make()
    assert dialog.pomodoro_work.suffix() == " 分钟" and dialog.hourly_budget.suffix() == " 句"
    assert dialog.volume.accessibleName() == "音量"
    i18n.set_language("en")
    try:
        dialog._retranslate()
        assert dialog.pomodoro_work.suffix() == " min"
        assert dialog.hourly_budget.suffix() == " lines"
        assert dialog.volume.accessibleName() == "Volume"
    finally:
        i18n.set_language("zh")


def test_switching_language_with_the_dialog_open_carries_the_rest_along(make, clean_env):
    """开着窗口换语言：语言立刻落盘，别的东西原样带走（以打开时的配置为底）。"""
    config = config_from_dict({"sound": {"volume": 0.5}, "pomodoro": {"work_min": 40}}, env={})
    dialog, home, _saved = make(config=config, muted=False)
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    data = read(home)
    assert data["ui"] == {"language": "en"}
    assert data["sound"] == {"volume": 0.5} and data["pomodoro"]["work_min"] == 40
    assert data["behavior"]["hourly_line_budget"] == 2
    assert data["behavior"]["bedtime_weekday"] == "23:30"
