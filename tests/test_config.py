"""配置加载：默认值、旧格式兼容、环境变量、非法值回退。"""

import json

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


def test_config_from_values_goes_through_the_same_rules():
    values = cfg.config_from_values(
        auto_min=900, auto_max=5, idle_sleep_sec=-3, nap_chance=1.4,
        random_call_interval=-1, daily_lines_count=0, model="",
    )  # fmt: skip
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
    rebuilt = cfg.config_from_values(packs_enabled=values["packs"]["enabled"])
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
    assert cfg.config_from_values(provider="qwen").ai.provider == "qwen"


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
    rebuilt = cfg.config_from_values(text_size="l", high_contrast=True)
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
    assert values == {"enabled": False, "come": keys.come, "pat": keys.pat, "chat": keys.chat}
    rebuilt = cfg.config_from_values(hotkeys_enabled=True, hotkey_pat="Ctrl+Alt+P")
    assert rebuilt.hotkeys.enabled and rebuilt.hotkeys.pat == "Ctrl+Alt+P"


def test_config_from_values_takes_a_language(clean_env):
    assert cfg.config_from_values(language="en").ui.language == "en"
    assert cfg.config_from_values().ui.language == "auto"
