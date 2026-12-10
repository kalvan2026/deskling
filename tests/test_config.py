"""配置加载：默认值、旧格式兼容、环境变量、非法值回退；配置的导出和导入。"""

import json
import os

import pytest

from deskling.core import config as cfg


def test_defaults_when_nothing_is_given(clean_env):
    c = cfg.config_from_dict({}, env={})
    assert c.sleep.auto_min == 12 and c.sleep.auto_max == 20
    assert c.sleep.idle_sleep_sec == 300
    assert c.behavior.nap_chance == 0.2
    assert c.behavior.random_call_interval == 150
    assert c.ai.configured is False
    assert c.warnings == ()


def test_placeholder_detection():
    for value in (
        "",
        None,
        "API Key",
        "api_key",
        "your api key",
        "sk-xxx",
        "<your key>",
        "在这里填你的 Key",
        "todo",
        "placeholder",
    ):
        assert cfg.is_placeholder(value), value
    for value in ("sk-abcdef1234567890", "a.b-c:d", "ZHIPU-api-key_2026"):
        assert not cfg.is_placeholder(value), value
    assert cfg.is_placeholder("填好之后的key123")  # 含「填」一律当成没填（沿用原规则）


def test_flat_legacy_keys_move_into_ai_section():
    c = cfg.config_from_dict(
        {
            "api_base": "https://x/v1",
            "model": "m1",
            "api_key": "sk-abcdef1234567890",
            "count": 9,
        },
        env={},
    )
    assert c.ai.api_base == "https://x/v1"
    assert c.ai.model == "m1"
    assert c.ai.daily_lines_count == 9
    assert c.ai.configured
    assert c.warnings == ()  # 旧写法不算「不认识的配置项」


def test_nested_wins_over_flat():
    c = cfg.config_from_dict({"model": "old", "ai": {"model": "new"}}, env={})
    assert c.ai.model == "new"


def test_env_overrides_file(monkeypatch):
    monkeypatch.setenv("DESKLING_API_KEY", "sk-env-1234567890")
    monkeypatch.setenv("DESKLING_MODEL", "env-model")
    c = cfg.config_from_dict({"ai": {"model": "file-model", "api_key": "sk-file-1234567890"}})
    assert c.ai.model == "env-model"
    assert c.ai.api_key == "sk-env-1234567890"


def test_sleep_range_is_clamped_and_swapped():
    c = cfg.config_from_dict(
        {"sleep": {"auto_min": 9000, "auto_max": 1, "idle_sleep_sec": -5}}, env={}
    )
    assert c.sleep.auto_min == 3.0
    assert c.sleep.auto_max == 3600.0
    assert c.sleep.idle_sleep_sec == 0.0


def test_behavior_is_clamped():
    c = cfg.config_from_dict({"behavior": {"nap_chance": 7, "random_call_interval": -3}}, env={})
    assert c.behavior.nap_chance == 1.0
    assert c.behavior.random_call_interval == 0.0


def test_garbage_values_fall_back_to_defaults():
    c = cfg.config_from_dict(
        {
            "sleep": {"auto_min": "soon", "auto_max": None, "idle_sleep_sec": [1]},
            "behavior": {"nap_chance": "high"},
            "ai": {"daily_lines_count": "many", "timeout_sec": "slow", "max_tokens": "big"},
        },
        env={},
    )
    assert c.sleep == cfg.config_from_dict({}, env={}).sleep
    assert c.behavior == cfg.config_from_dict({}, env={}).behavior
    assert c.ai.daily_lines_count == 15
    assert c.ai.timeout_sec == 60.0
    assert c.ai.max_tokens is None


def test_max_tokens_default_and_clamp():
    assert cfg.config_from_dict({}, env={}).ai.max_tokens is None
    big = cfg.config_from_dict({"ai": {"max_tokens": 99999}}, env={})
    assert big.ai.max_tokens == 8192
    small = cfg.config_from_dict({"ai": {"max_tokens": 1}}, env={})
    assert small.ai.max_tokens == 64
    junk = cfg.config_from_dict({"ai": {"max_tokens": "big"}}, env={})
    assert junk.ai.max_tokens is None
    auto = cfg.config_from_dict(
        {"ai": {"max_tokens": None}}, env={}
    )  # 设置里选回「自动」写的是 null
    assert auto.ai.max_tokens is None and auto.ai.effective_max_tokens == 1000


def test_reply_max_chars_default_and_clamp():
    assert cfg.config_from_dict({}, env={}).ai.reply_max_chars == 100
    big = cfg.config_from_dict({"ai": {"reply_max_chars": 999}}, env={})
    assert big.ai.reply_max_chars == 200
    small = cfg.config_from_dict({"ai": {"reply_max_chars": 1}}, env={})
    assert small.ai.reply_max_chars == 20


def test_reply_budget_follows_the_line_length_when_unset():
    auto = cfg.config_from_dict({}, env={}).ai
    assert auto.effective_max_tokens == 1000  # 100 字 × 2 + 800
    longer = cfg.config_from_dict({"ai": {"reply_max_chars": 200}}, env={}).ai
    assert longer.effective_max_tokens == 1200
    pinned = cfg.config_from_dict({"ai": {"reply_max_chars": 200, "max_tokens": 500}}, env={}).ai
    assert pinned.effective_max_tokens == 500  # 显式写了就听用户的


def test_wrong_section_types_do_not_crash():
    c = cfg.config_from_dict({"sleep": 12, "behavior": "nope", "ai": [1, 2]}, env={})
    assert c.sleep.auto_min == 12


def test_missing_file_uses_defaults(tmp_path, clean_env):
    c = cfg.read_config_file(tmp_path / "nope.json")
    assert c.source == "<defaults>"
    assert c.ai.configured is False


def test_broken_json_is_a_warning_not_a_crash(tmp_path, clean_env):
    path = tmp_path / "config.json"
    path.write_text('{"model": "x"} 比', encoding="utf-8")  # 仓库里真实出现过的写法
    c = cfg.read_config_file(path)
    assert c.ai.model == cfg.DEFAULT_MODEL
    assert c.warnings and "无法解析" in c.warnings[0]


def test_non_object_json_is_rejected(tmp_path, clean_env):
    path = tmp_path / "config.json"
    path.write_text("[1, 2]", encoding="utf-8")
    c = cfg.read_config_file(path)
    assert any("对象" in w for w in c.warnings)


def test_unknown_keys_are_reported(tmp_path, clean_env):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"behaviour": {"nap_chance": 0.5}, "sleep": {"nap": 1}}),
        encoding="utf-8",
    )
    c = cfg.read_config_file(path)
    assert any("behaviour" in w and "sleep.nap" in w for w in c.warnings)


def test_extra_body_defaults_to_zhipu_only():
    zhipu = cfg.config_from_dict({}, env={})
    assert zhipu.ai.extra_body == {"thinking": {"type": "disabled"}}
    other = cfg.config_from_dict({"ai": {"api_base": "https://api.example.com/v1"}}, env={})
    assert other.ai.extra_body == {}
    explicit = cfg.config_from_dict(
        {"ai": {"api_base": "https://api.example.com/v1", "extra_body": {"foo": 1}}},
        env={},
    )
    assert explicit.ai.extra_body == {"foo": 1}


def test_load_config_reads_the_home_directory(home, clean_env):
    (home / "config.json").write_text(json.dumps({"ai": {"model": "from-disk"}}), encoding="utf-8")
    assert cfg.load_config(home).ai.model == "from-disk"


def test_empty_model_falls_back_to_default():
    c = cfg.config_from_dict({"ai": {"model": ""}}, env={})
    assert c.ai.model == cfg.DEFAULT_MODEL


def test_keys_starting_with_underscore_are_comments(tmp_path, clean_env):
    """config.example.json 靠这个在 JSON 里写说明。"""
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"_说明": "这是一段注释", "ai": {"_提示": "也是注释", "model": "m2"}}),
        encoding="utf-8",
    )
    c = cfg.read_config_file(path)
    assert c.warnings == ()
    assert c.ai.model == "m2"


def test_example_config_in_the_repo_is_valid_and_warning_free(clean_env):
    repo_example = (
        __import__("pathlib").Path(__file__).resolve().parent.parent / "config.example.json"
    )
    c = cfg.read_config_file(repo_example)
    assert c.warnings == (), c.warnings
    assert c.ai.configured is False  # 样例里的 Key 只是占位符
    assert c.ai.api_base.startswith("https://")


# ---------------------------------------------------------------- 写回配置
def test_write_config_merges_and_keeps_everything_else(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {"_说明": "别丢", "behavior": {"nap_chance": 0.5, "custom": 1}, "unknown_top": 7}
        ),
        encoding="utf-8",
    )
    ok = cfg.write_config(path, {"behavior": {"nap_chance": 0.9}, "sleep": {"idle_sleep_sec": 0}})
    assert ok is True
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "_说明": "别丢",
        "behavior": {"nap_chance": 0.9, "custom": 1},  # 同一段里的其它键还在
        "unknown_top": 7,  # 不认识的键也在
        "sleep": {"idle_sleep_sec": 0},
    }
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]  # 原子写，没留临时文件
    assert path.read_text(encoding="utf-8").endswith("\n")


def test_write_config_creates_missing_file_and_parent_folders(tmp_path):
    path = tmp_path / "nested" / "config.json"
    assert cfg.write_config(path, {"ai": {"model": "m1"}}) is True
    assert json.loads(path.read_text(encoding="utf-8")) == {"ai": {"model": "m1"}}


def test_write_config_backs_up_a_broken_file(tmp_path):
    path = tmp_path / "config.json"
    broken = '{"model": "x"} 比'
    path.write_text(broken, encoding="utf-8")
    assert cfg.write_config(path, {"ai": {"model": "m2"}}) is True
    assert json.loads(path.read_text(encoding="utf-8")) == {"ai": {"model": "m2"}}
    assert (tmp_path / "config.json.bak").read_text(encoding="utf-8") == broken  # 原文留着


def test_write_config_failure_is_reported_not_raised(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError("只读文件系统")

    path = tmp_path / "config.json"
    monkeypatch.setattr("deskling.core.config.os.replace", refuse)
    assert cfg.write_config(path, {"ai": {}}) is False


def test_settings_values_round_trip():
    original = cfg.config_from_dict(
        {
            "sleep": {"auto_min": 7, "auto_max": 33, "idle_sleep_sec": 42},
            "behavior": {"nap_chance": 0.35, "random_call_interval": 99},
            "ai": {"model": "m9", "daily_lines_count": 21, "daily_lines_enabled": False},
        },
        env={},
    )
    rebuilt = cfg.config_from_dict(cfg.settings_values(original), env={})
    assert rebuilt.sleep == original.sleep
    assert rebuilt.behavior == original.behavior
    assert rebuilt.ai.model == original.ai.model
    assert rebuilt.ai.daily_lines_count == 21 and rebuilt.ai.daily_lines_enabled is False
    assert "api_key" not in cfg.settings_values(original)["ai"]  # Key 不随手写进文件


def test_odd_values_fall_back_to_the_defaults():
    """写坏了的数值照清洗规则回退：夹回区间、负的回零、空模型回默认。"""
    values = cfg.config_from_dict(
        {
            "sleep": {"auto_min": 900, "auto_max": 5, "idle_sleep_sec": -3},
            "behavior": {"nap_chance": 1.4, "random_call_interval": -1},
            "ai": {"daily_lines_count": 0, "model": ""},
        },
        env={},
    )
    assert (
        values.sleep
        == cfg.config_from_dict(
            {"sleep": {"auto_min": 900, "auto_max": 5, "idle_sleep_sec": -3}}, env={}
        ).sleep
    )
    assert values.behavior.nap_chance == 1.0
    assert values.behavior.random_call_interval == 0.0
    assert values.ai.daily_lines_count == 1 and values.ai.model == cfg.DEFAULT_MODEL
    assert values.ai.configured is False


def test_ui_language_keeps_whatever_the_user_wrote(clean_env):
    """ui.language 放行任何值：插件注册的新语言要能存在配置里活过一次重启。"""
    assert cfg.config_from_dict({}, env={}).ui.language == "auto"
    assert cfg.config_from_dict({"ui": {"language": "en"}}, env={}).ui.language == "en"
    assert cfg.config_from_dict({"ui": {"language": "ZH"}}, env={}).ui.language == "zh"
    # 不认识的值不清洗掉——回退发生在 i18n.resolve 取词的时候，不在存盘的时候
    assert cfg.config_from_dict({"ui": {"language": "fr"}}, env={}).ui.language == "fr"
    assert cfg.config_from_dict({"ui": {"language": None}}, env={}).ui.language == "auto"


def test_packs_enabled_round_trip(clean_env):
    """资源包启用清单原样存取；包被删了 id 也不清洗，包回来时继续生效。"""
    original = cfg.config_from_dict({"packs": {"enabled": ["cat_fashion", "blob_friend"]}}, env={})
    assert original.packs.enabled == ("cat_fashion", "blob_friend")
    values = cfg.settings_values(original)
    assert values["packs"]["enabled"] == ["cat_fashion", "blob_friend"]
    rebuilt = cfg.config_from_dict({"packs": {"enabled": values["packs"]["enabled"]}}, env={})
    assert rebuilt.packs.enabled == ("cat_fashion", "blob_friend")
    # 坏值回默认，不报错
    assert cfg.config_from_dict({"packs": {"enabled": "oops"}}, env={}).packs.enabled == ()
    assert cfg.config_from_dict({}, env={}).packs.enabled == ()


def test_settings_values_carries_the_language(clean_env):
    c = cfg.config_from_dict({"ui": {"language": "en"}}, env={})
    assert cfg.settings_values(c)["ui"] == {
        "language": "en",
        "text_size": "m",
        "high_contrast": False,
    }


# ---------------------------------------------------------------- 服务商预设
def test_a_preset_fills_in_the_address_and_the_model():
    ai = cfg.config_from_dict(
        {"ai": {"provider": "deepseek", "api_key": "sk-fake-key-for-test-0000"}}
    ).ai
    assert ai.provider == "deepseek" and ai.api_base.startswith("https://api.deepseek.com/")
    assert ai.model == "deepseek-chat" and ai.configured
    # 写了地址和模型就听用户的
    mine = cfg.config_from_dict(
        {"ai": {"provider": "deepseek", "api_base": "https://x.example/v1", "model": "m"}}
    ).ai
    assert mine.api_base == "https://x.example/v1" and mine.model == "m"


def test_an_old_config_file_without_a_provider_still_names_the_right_one():
    """老配置文件里只有地址：从地址认出是哪家，对不上就是自定义。"""
    for base, name in [
        (cfg.DEFAULT_API_BASE, "zhipu"),
        ("https://api.moonshot.cn/v1/chat/completions", "moonshot"),
        ("http://127.0.0.1:11434/v1/chat/completions", "ollama"),
        ("https://example.invalid/v1/chat/completions", "custom"),
        ("http://127.0.0.1:8080/v1/chat/completions", "custom"),
    ]:
        assert cfg.config_from_dict({"ai": {"api_base": base}}).ai.provider == name, base
    assert cfg.config_from_dict({}, env={}).ai.provider == cfg.DEFAULT_PROVIDER
    assert cfg.config_from_dict({"ai": {"provider": "nope"}}).ai.provider == "zhipu"


def test_a_local_model_needs_no_key():
    """Ollama、LM Studio 这类本地模型：请求不出这台电脑，不用 Key。"""
    local = cfg.config_from_dict({"ai": {"provider": "ollama"}}).ai
    assert local.configured and local.local
    assert local.extra_body == {}, "关深度思考的参数只对智谱发，本地模型不认"
    remote = cfg.config_from_dict(
        {"ai": {"provider": "ollama", "api_base": cfg.DEFAULT_API_BASE}}
    ).ai
    assert not remote.configured and not remote.local, "地址改到网上去了，就还是要 Key"
    assert not cfg.config_from_dict({"ai": {"provider": "ollama", "enabled": False}}).ai.configured
    # 看着像本机、其实不是：地址里带着用户名或者写在了别的机器上
    assert not cfg.config_from_dict(
        {"ai": {"api_base": "http://localhost.example.com/v1"}}
    ).ai.configured


def test_the_provider_round_trips_through_the_settings():
    values = cfg.settings_values(
        cfg.config_from_dict({"ai": {"provider": "qwen", "api_key": "k"}}, env={})
    )
    assert values["ai"]["provider"] == "qwen"
    assert cfg.config_from_dict({"ai": {"provider": "qwen"}}, env={}).ai.provider == "qwen"


# ---------------------------------------------------------------- 字号、高对比、快捷键
def test_text_size_has_three_steps_and_falls_back_to_the_middle():
    ui = cfg.config_from_dict({}, env={}).ui
    assert ui.text_size == "m" and ui.high_contrast is False
    for size in ("s", "m", "l", " L "):
        assert (
            cfg.config_from_dict({"ui": {"text_size": size}}).ui.text_size == size.strip().lower()
        )
    for odd in ("xl", "", None, 3):
        assert cfg.config_from_dict({"ui": {"text_size": odd}}).ui.text_size == "m", odd
    assert cfg.config_from_dict({"ui": {"high_contrast": True}}).ui.high_contrast is True
    values = cfg.settings_values(
        cfg.config_from_dict({"ui": {"text_size": "l", "high_contrast": True}}, env={})
    )
    assert values["ui"] == {"language": "auto", "text_size": "l", "high_contrast": True}
    rebuilt = cfg.config_from_dict({"ui": {"text_size": "l", "high_contrast": True}}, env={})
    assert rebuilt.ui.text_size == "l" and rebuilt.ui.high_contrast is True


def test_shortcuts_are_off_until_the_user_turns_them_on():
    keys = cfg.config_from_dict({}, env={}).hotkeys
    assert keys.enabled is False and keys.come and keys.pat and keys.chat, "默认关着，组合键先想好"
    mine = cfg.config_from_dict(
        {"hotkeys": {"enabled": True, "come": "Ctrl+Alt+D", "pat": "", "chat": "x" * 99}}
    ).hotkeys
    assert mine.enabled and mine.come == "Ctrl+Alt+D" and mine.pat == ""
    assert mine.chat == keys.chat, "太长的不收，回默认"
    assert cfg.config_from_dict({"hotkeys": "oops"}).hotkeys == keys
    values = cfg.settings_values(cfg.config_from_dict({}, env={}))["hotkeys"]
    assert values == {
        "enabled": False,
        "come": keys.come,
        "pat": keys.pat,
        "chat": keys.chat,
        "mute": keys.mute,
        "palette": keys.palette,
        "ignore_fullscreen": keys.ignore_fullscreen,
    }
    rebuilt = cfg.config_from_dict({"hotkeys": {"enabled": True, "pat": "Ctrl+Alt+P"}}, env={})
    assert rebuilt.hotkeys.enabled and rebuilt.hotkeys.pat == "Ctrl+Alt+P"
    toggled = cfg.config_from_dict({"hotkeys": {"ignore_fullscreen": False}}, env={})
    assert toggled.hotkeys.ignore_fullscreen is False


def test_plugins_enabled_round_trip(clean_env):
    """集成的开关原样存取；默认一个都不开，坏值回默认。"""
    assert cfg.config_from_dict({}, env={}).plugins.enabled == ()
    original = cfg.config_from_dict({"plugins": {"enabled": ["git_buddy", "weather"]}}, env={})
    assert original.plugins.enabled == ("git_buddy", "weather")
    values = cfg.settings_values(original)
    assert values["plugins"] == {"enabled": ["git_buddy", "weather"], "settings": {}}
    rebuilt = cfg.config_from_dict({"plugins": {"enabled": values["plugins"]["enabled"]}}, env={})
    assert rebuilt.plugins.enabled == ("git_buddy", "weather")
    for broken in ("oops", {"enabled": "oops"}, {"enabled": None}, {"enabled": 3}, "plugins"):
        assert cfg.config_from_dict({"plugins": broken}, env={}).plugins.enabled == ()
    # 名字去空白、去重复；空的不要
    messy = cfg.config_from_dict({"plugins": {"enabled": [" a ", "a", "", " ", "b"]}}, env={})
    assert messy.plugins.enabled == ("a", "b")


def test_plugin_settings_round_trip_and_shape(clean_env):
    """集成自己问的那几样：配置只管形状（一层集成、一层键，文字、数、一串文字），原样存取。"""
    raw = {
        "plugins": {
            "enabled": ["a"],
            "settings": {
                "a": {"city": "  北京 ", "repos": [" r1 ", "", 3, "r1"], "n": 2, "x": None},
                "oops": "x",
                "": {"k": "v"},
            },
        }
    }
    original = cfg.config_from_dict(raw, env={})
    kept = {"a": {"city": "北京", "repos": ["r1", "r1"], "n": 2}}
    assert original.plugins.settings == kept
    values = cfg.settings_values(original)
    assert values["plugins"]["settings"] == kept
    rebuilt = cfg.config_from_dict(
        {
            "plugins": {
                "enabled": values["plugins"]["enabled"],
                "settings": values["plugins"]["settings"],
            }
        },
        env={},
    )
    assert rebuilt.plugins == original.plugins
    assert cfg.config_from_dict({"plugins": {"settings": "oops"}}, env={}).plugins.settings == {}
    assert cfg.config_from_dict({}, env={}).plugins.values_for("a") == {}
    assert original.plugins.values_for("a") == kept["a"]
    # 开关那一项写得不像一份名单：一条都不开，可你答过的那几样照常留着
    for broken in ("oops", None, 3, {"a": 1}):
        parsed = cfg.config_from_dict(
            {"plugins": {"enabled": broken, "settings": raw["plugins"]["settings"]}}, env={}
        ).plugins
        assert (parsed.enabled, parsed.settings) == ((), kept), broken


def test_the_home_is_off_until_the_user_turns_it_on():
    """小窝默认没有：想养才在右键菜单里点一下。这几项归右键菜单管，不在设置窗口里。"""
    off = cfg.config_from_dict({}, env={}).home
    assert off == cfg.HomeConfig() and off.enabled is False
    mine = cfg.config_from_dict(
        {"home": {"enabled": True, "hidden": True, "screen": "  外接显示器  ", "corner": "LEFT"}}
    ).home
    assert mine == cfg.HomeConfig(True, True, "外接显示器", "left"), "角落不分大小写"
    assert cfg.config_from_dict({"home": {"corner": "top-left"}}).home.corner == "right", (
        "只认 left / right，别的回右下角"
    )
    assert cfg.config_from_dict({"home": "oops"}).home == off, "写坏了整段都回默认"
    long_name = cfg.config_from_dict({"home": {"screen": "x" * 500}}, env={}).home.screen
    assert long_name == "x" * 80, "屏幕的名字只是认屏幕用的，太长的截掉"
    settings = cfg.settings_values(cfg.config_from_dict({}, env={}))
    assert "home" not in settings, "设置窗口不管小窝"


def test_saving_the_settings_leaves_the_home_alone(tmp_path):
    """在设置窗口里保存，不会把右键菜单里定下的小窝冲掉。"""
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"home": {"enabled": True, "corner": "left", "screen": "副屏"}}),
        encoding="utf-8",
    )
    assert cfg.write_config(path, cfg.settings_values(cfg.config_from_dict({}, env={})))
    assert json.loads(path.read_text(encoding="utf-8"))["home"] == {
        "enabled": True,
        "corner": "left",
        "screen": "副屏",
    }
    assert cfg.read_config_file(path).home == cfg.HomeConfig(True, False, "副屏", "left")


def test_settings_values_carry_the_ai_options_that_used_to_be_json_only():
    c = cfg.config_from_dict(
        {"ai": {"enabled": False, "timeout_sec": 30, "max_tokens": 512, "api_key": "k"}}, env={}
    )
    values = cfg.settings_values(c)["ai"]
    assert (values["enabled"], values["timeout_sec"], values["max_tokens"]) == (False, 30.0, 512)
    assert "api_key" not in values and "extra_body" not in values  # 这两项还是只在你动过时才写
    rebuilt = cfg.config_from_dict(cfg.settings_values(c), env={})
    assert (
        rebuilt.ai.enabled is False
        and rebuilt.ai.timeout_sec == 30
        and rebuilt.ai.max_tokens == 512
    )
    assert cfg.config_from_dict(cfg.full_values(c), env={}).ai == c.ai  # 整份配置能原样走一个来回
    auto = cfg.settings_values(cfg.config_from_dict({}, env={}))["ai"]["max_tokens"]
    assert auto is None and json.loads(json.dumps({"max_tokens": auto})) == {"max_tokens": None}


def test_persisted_keys_list_everything_that_can_be_in_the_file():
    keys = cfg.persisted_keys()
    assert keys == {(section, key) for section, group in cfg.KNOWN_KEYS.items() for key in group}
    for advanced in ("enabled", "timeout_sec", "max_tokens", "extra_body"):
        assert ("ai", advanced) in keys


def test_full_values_covers_every_persisted_key():
    """导入是按清单逐项到 full_values 里取「认下来的值」的：加了一项却忘了登记进
    settings_values，导入一份带着它的文件就会在这一项上炸。"""
    full = cfg.full_values(cfg.config_from_dict({}, env={}))
    listed = {(section, key) for section, values in full.items() for key in values}
    assert listed == cfg.persisted_keys(), sorted(cfg.persisted_keys() ^ listed)
    # 反过来也一样：文件里写了清单里的每一项，导入都算得出一笔改动来，不会漏、不会炸
    patch = {section: dict.fromkeys(group, 1) for section, group in cfg.KNOWN_KEYS.items()}
    patch["ai"]["api_key"] = "sk-fake-key-0000000000000000"
    patch["ai"]["extra_body"] = {"a": 1}
    cfg.plan_import(json.dumps(patch))


# ---------------------------------------------------------------- 配置带得走：导出、导入
KEY = "sk-export-me-1234567890abcdef"
OTHER_KEY = "sk-another-one-abcdefghijklmnop"


def _config_file(tmp_path, data) -> object:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_export_is_the_config_file_with_the_key_masked(tmp_path, clean_env):
    path = _config_file(
        tmp_path,
        {
            "_说明": "我的配置",
            "ai": {"api_key": KEY, "model": "m1", "extra_body": {"x": 1}},
            "hotkeys": {"enabled": True},
            "_我的备注": "key 是 " + KEY,
        },
    )
    text = cfg.export_settings(path, cfg.read_config_file(path), env={})
    out = json.loads(text)
    assert out["ai"]["api_key"] == "***"  # 打码的记号
    assert KEY not in text  # 别处出现过的（比如你写进了注释）也不留
    assert out["_说明"] == "我的配置" and out["_我的备注"] == "key 是 ***"
    assert out["hotkeys"] == {"enabled": True}  # 其余原样
    assert out["ai"]["model"] == "m1" and out["ai"]["extra_body"] == {"x": 1}


def test_the_key_is_written_out_only_when_the_user_asks_for_it(tmp_path, clean_env):
    path = _config_file(tmp_path, {"ai": {"api_key": KEY}})
    config = cfg.read_config_file(path)
    asked = json.loads(cfg.export_settings(path, config, include_key=True, env={}))
    assert asked["ai"]["api_key"] == KEY


def test_the_key_that_came_from_the_environment_is_masked_too(tmp_path, clean_env):
    """文件里没有 Key、环境变量里有：默认照样不带走。"""
    path = _config_file(tmp_path, {"ai": {"model": "m"}})
    env = {"DESKLING_API_KEY": KEY}
    out = json.loads(cfg.export_settings(path, cfg.config_from_dict({}, env=env), env=env))
    assert out["ai"]["api_key"] == "***"
    assert KEY not in path.read_text(encoding="utf-8")  # 现有的文件没有被改动


def test_export_without_a_config_file_writes_the_current_settings(tmp_path, clean_env):
    config = cfg.config_from_dict(
        {"ai": {"api_key": KEY, "timeout_sec": 30}, "sound": {"volume": 0.5}}, env={}
    )
    out = json.loads(cfg.export_settings(tmp_path / "config.json", config, env={}))
    assert out["ai"]["api_key"] == "***" and out["ai"]["timeout_sec"] == 30.0
    assert out["sound"]["volume"] == 0.5 and out["sleep"]["auto_min"] == 12.0
    rebuilt = cfg.config_from_dict(out, env={})
    assert rebuilt.sound == config.sound and rebuilt.ai.timeout_sec == 30
    # 一个 Key 都没有：这一栏就是空的，不装模作样写 ***
    plain = json.loads(
        cfg.export_settings(tmp_path / "config.json", cfg.config_from_dict({}, env={}), env={})
    )
    assert plain["ai"]["api_key"] == ""


def test_import_puts_the_file_on_top_of_the_current_config(tmp_path, clean_env):
    path = _config_file(
        tmp_path,
        {
            "_说明": "留着",
            "ai": {"api_key": KEY, "model": "old"},
            "sound": {"volume": 0.3},
            "hotkeys": {"enabled": False, "come": "Ctrl+Alt+D"},
            "my_own": 1,
        },
    )
    plan = cfg.plan_import(json.dumps({"ai": {"model": "new"}, "hotkeys": {"enabled": True}}))
    assert (plan.unknown, plan.corrected, plan.masked_key) == ((), (), False)
    assert cfg.apply_import(path, plan) is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["ai"] == {"api_key": KEY, "model": "new"}  # 文件里没写的 Key 不动
    assert data["hotkeys"] == {
        "enabled": True,
        "come": "Ctrl+Alt+D",
    }  # 没写的项、注释、自己的键都留着
    assert data["sound"] == {"volume": 0.3}
    assert data["_说明"] == "留着" and data["my_own"] == 1
    assert cfg.read_config_file(path).warnings == (
        "不认识的配置项: my_own",
    )  # 原来就有的，不多不少


def test_a_masked_key_never_wipes_the_one_that_is_already_there(tmp_path, clean_env):
    path = _config_file(tmp_path, {"ai": {"api_key": KEY}})
    for masked in ("***", "", "sk-xxx", None):
        plan = cfg.plan_import(json.dumps({"ai": {"api_key": masked, "model": "new"}}))
        assert plan.masked_key is True, masked
        assert "api_key" not in plan.changes["ai"]
        assert cfg.apply_import(path, plan) is True
        assert json.loads(path.read_text(encoding="utf-8"))["ai"] == {
            "api_key": KEY,
            "model": "new",
        }
    # 导出去再导回来，Key 还在
    exported = cfg.export_settings(path, cfg.read_config_file(path), env={})
    assert cfg.apply_import(path, cfg.plan_import(exported)) is True
    assert cfg.read_config_file(path).ai.api_key == KEY


def test_a_real_key_in_the_file_replaces_the_old_one(tmp_path, clean_env):
    path = _config_file(tmp_path, {"ai": {"api_key": KEY}})
    plan = cfg.plan_import(json.dumps({"ai": {"api_key": OTHER_KEY}}))
    assert plan.masked_key is False and plan.changes == {"ai": {"api_key": OTHER_KEY}}
    assert cfg.apply_import(path, plan) is True
    assert cfg.read_config_file(path).ai.api_key == OTHER_KEY


def test_a_file_that_only_has_a_masked_key_changes_nothing_at_all():
    plan = cfg.plan_import('{"ai": {"api_key": "***"}}')
    assert plan.changes == {} and plan.masked_key is True


def test_extra_request_fields_are_replaced_whole_not_merged(tmp_path, clean_env):
    """请求的额外字段是用户自己写的一整个对象：导进来的是整个换掉现有的，不和它一层层合并。
    空对象就是「什么都不带」，能把现有的清掉。"""
    path = _config_file(tmp_path, {"ai": {"api_key": KEY, "extra_body": {"a": {"x": 1}, "b": 2}}})
    for incoming, want in (
        ({"c": 3}, {"c": 3}),  # 旧的 a、b 不留着
        ({"a": {"y": 2}}, {"a": {"y": 2}}),  # 嵌套的也是整个换
        ({}, {}),  # 清空
    ):
        plan = cfg.plan_import(json.dumps({"ai": {"extra_body": incoming}}))
        assert (plan.corrected, plan.masked_key) == ((), False)
        assert cfg.apply_import(path, plan) is True
        assert json.loads(path.read_text(encoding="utf-8"))["ai"] == {
            "api_key": KEY,
            "extra_body": want,
        }
        assert cfg.read_config_file(path).ai.extra_body == want


def test_only_a_whole_replaces_and_everything_else_still_merges(tmp_path):
    """深合并照旧：普通的字典（哪怕是空的）不动文件里已有的内容。要整个换掉得明说（Whole）。"""
    stored = {"ai": {"api_key": KEY, "my_own": {"deep": 1}}}
    path = _config_file(tmp_path, stored)
    for changes in ({"ai": {}}, {"ai": {"my_own": {}}}, {"ai": {"my_own": {"deep": 1}}}):
        assert cfg.write_config(path, changes) is True
        assert json.loads(path.read_text(encoding="utf-8")) == stored, changes
    assert cfg.write_config(path, {"ai": {"my_own": cfg.Whole({})}}) is True
    assert json.loads(path.read_text(encoding="utf-8")) == {"ai": {"api_key": KEY, "my_own": {}}}
    assert type(json.loads(path.read_text(encoding="utf-8"))["ai"]["my_own"]) is dict


def test_the_extra_fields_that_come_with_a_provider_follow_the_address():
    """没写 extra_body 时跟着地址自动带：只有智谱要显式关掉深度思考。"""
    assert cfg.auto_extra_body("https://open.bigmodel.cn/api/paas/v4/chat/completions") == {
        "thinking": {"type": "disabled"}
    }
    assert cfg.auto_extra_body("http://127.0.0.1:11434/v1/chat/completions") == {}
    both = cfg.config_from_dict(
        {
            "ai": {
                "api_base": "http://127.0.0.1:11434/v1/chat/completions",
                "extra_body": cfg.auto_extra_body("https://open.bigmodel.cn/x"),
            }
        },
        env={},
    )
    assert both.ai.extra_body == {"thinking": {"type": "disabled"}}, "写了就以写的为准"


@pytest.mark.parametrize(
    "text, code",
    [
        ("{不是 json", "bad_json"),
        ("", "empty"),  # 空文件单说一句「是空的」，不说成「第 1 行写坏了」
        ("  \n\t\n", "empty"),
        ('{"ai": "unterminated', "bad_json"),
        ("[1, 2, 3]", "not_object"),
        ('"就是一句话"', "not_object"),
        ("null", "not_object"),
        ("[" * 3000, "bad_json"),  # 套得太深也不把它当崩溃
    ],
)
def test_broken_files_are_refused_with_a_reason(text, code):
    with pytest.raises(cfg.ConfigImportError) as caught:
        cfg.plan_import(text)
    assert caught.value.code == code


def test_the_line_of_a_syntax_error_is_kept():
    with pytest.raises(cfg.ConfigImportError) as caught:
        cfg.plan_import('{\n  "ai": {\n    "model": oops\n  }\n}\n')
    assert (caught.value.code, caught.value.line) == ("bad_json", 3)


def test_unknown_keys_are_left_out_and_wrong_values_are_corrected(tmp_path, clean_env):
    path = _config_file(tmp_path, {})
    plan = cfg.plan_import(
        json.dumps(
            {
                "ai": {
                    "timeout_sec": 999,
                    "model": 123,
                    "enabled": "false",
                    "extra_body": [1, 2],
                    "max_tokens": 0,
                },
                "typo_here": 1,
                "nest": {"corner": "top"},
                "sleep": {"auto_min": 50, "auto_max": 20},
                "pomodoro": {"work_min": 25},
                "hotkeys": {"come": "Ctrl+Alt+D"},
            }
        )
    )
    assert sorted(plan.unknown) == ["nest", "typo_here"]  # 说了人话，但没有带进来
    assert sorted(plan.corrected) == [
        "ai.enabled",
        "ai.extra_body",
        "ai.max_tokens",
        "ai.model",
        "ai.timeout_sec",
        "sleep.auto_max",
        "sleep.auto_min",
    ]
    assert plan.changes["ai"] == {
        "enabled": True,  # 字符串 "false" 以前会被当成真，现在照实告诉用户改成了什么
        "model": "123",
        "timeout_sec": 120.0,
        "max_tokens": 64,  # 0 不在范围里，按下限来
    }  # extra_body 写得不像对象：当作没写，不把自动带的默认值钉进文件
    assert plan.changes["sleep"] == {"auto_min": 20.0, "auto_max": 50.0}  # 写反了，换回来
    assert cfg.apply_import(path, plan) is True
    assert cfg.read_config_file(path).warnings == ()  # 不认识的键没有进文件
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["pomodoro"] == {"work_min": 25} and stored["hotkeys"] == {"come": "Ctrl+Alt+D"}
    assert "nest" not in stored and "typo_here" not in stored
    assert "extra_body" not in stored["ai"] and cfg.read_config_file(path).ai.extra_body != {}


def test_flat_old_keys_are_imported_like_nested_ones(tmp_path, clean_env):
    path = _config_file(tmp_path, {})
    plan = cfg.plan_import(json.dumps({"model": "flat", "api_key": "***", "count": 9}))
    assert plan.masked_key is True and plan.unknown == ()
    assert cfg.apply_import(path, plan) is True
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "ai": {"model": "flat", "daily_lines_count": 9}
    }


def test_import_reads_utf8_with_or_without_bom_utf16_and_gbk(tmp_path):
    text = '{"_说明": "中文注释", "ai": {"model": "m1"}}'
    for encoding in ("utf-8", "utf-8-sig", "utf-16", "gb18030"):
        path = tmp_path / encoding / "in.json"
        path.parent.mkdir()
        path.write_bytes(text.encode(encoding))
        plan = cfg.plan_import(cfg.read_import_file(path))
        assert plan.changes == {"ai": {"model": "m1"}}, encoding
    for junk in (b"\xff", b"\xff\xfe\x00\xd8"):  # 不是任何一种认识的编码
        with pytest.raises(cfg.ConfigImportError) as caught:
            cfg.decode_config_text(junk)
        assert caught.value.code == "unreadable"


def test_a_file_that_is_missing_or_too_big_is_refused(tmp_path):
    with pytest.raises(cfg.ConfigImportError) as caught:
        cfg.read_import_file(tmp_path / "nope.json")
    assert caught.value.code == "unreadable"
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (cfg.IMPORT_MAX_BYTES + 1))
    with pytest.raises(cfg.ConfigImportError) as caught:
        cfg.read_import_file(big)
    assert caught.value.code == "too_big"


def test_writing_an_export_leaves_no_half_file_and_keeps_it_private(tmp_path):
    target = tmp_path / "out" / "deskling-config.json"
    cfg.write_export(target, "{}\n")
    assert target.read_text(encoding="utf-8") == "{}\n"
    assert [p.name for p in target.parent.iterdir()] == ["deskling-config.json"]
    if os.name != "nt":
        assert target.stat().st_mode & 0o777 == 0o600  # 只让本人读
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("这是个文件", encoding="utf-8")
    with pytest.raises(OSError):  # 写不进去：只抛异常，不留临时文件
        cfg.write_export(blocked / "x.json", "{}\n")
    # 目录项给出来什么顺序是文件系统说了算（NTFS 按名字排，ext4 按哈希）：排好了再比
    assert sorted(p.name for p in tmp_path.iterdir()) == ["not-a-folder", "out"]
