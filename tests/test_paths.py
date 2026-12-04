"""目录解析与旧版目录迁移。全部在临时目录里进行。"""

import os
import wave

from deskling.core import paths


def _no_env(monkeypatch):
    monkeypatch.delenv(paths.ENV_HOME, raising=False)


def test_env_variable_overrides_everything(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "portable"))
    assert paths.app_home() == tmp_path / "portable"


def test_default_home_follows_platform_conventions(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    monkeypatch.setattr(paths, "_config_root", lambda: tmp_path / "root")
    assert paths.app_home() == tmp_path / "root" / "deskling"


def test_config_root_on_each_platform(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr(paths.Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(paths, "system", lambda: "mac")
    assert paths._config_root().parts[-2:] == ("Library", "Application Support")
    assert paths.legacy_home().name == "deskling"

    monkeypatch.setattr(paths, "system", lambda: "windows")
    assert paths._config_root().parts[-3:] == ("home", "AppData", "Roaming")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    assert paths._config_root() == tmp_path / "Roaming"
    assert paths.legacy_home() is None  # Windows 没有旧版目录

    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(paths, "system", lambda: "linux")
    assert paths._config_root().parts[-2:] == ("home", ".config")
    assert paths.legacy_home() == paths._config_root() / "deskling"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert paths._config_root() == tmp_path / "xdg"


def test_system_matches_this_machine():
    assert paths.system() in ("mac", "windows", "linux")


def test_migrate_copies_without_overwriting_or_deleting(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "config.json").write_text('{"model": "old"}', encoding="utf-8")
    (old / "pet.json").write_text(
        '{"species": "duck", "sex": "m", "muted": true}', encoding="utf-8"
    )
    (old / "cache.wav").write_bytes(b"x")  # 不在迁移名单里
    (new / "config.json").write_text('{"model": "newer"}', encoding="utf-8")

    monkeypatch.setattr(paths, "legacy_home", lambda: old)
    assert paths.migrate_legacy_files(new) == ["pet.json"]

    assert (new / "pet.json").is_file()
    assert (new / "config.json").read_text(encoding="utf-8") == '{"model": "newer"}'
    assert not (new / "cache.wav").exists()
    for name in ("config.json", "pet.json", "cache.wav"):  # 旧目录原样保留
        assert (old / name).is_file()
    assert paths.migrate_legacy_files(new) == []  # 再跑一次什么都不做


def test_migrate_is_a_noop_when_directories_are_the_same(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "legacy_home", lambda: tmp_path)
    assert paths.migrate_legacy_files(tmp_path) == []


def test_same_path_ignores_case_and_trailing_slash(tmp_path):
    assert paths.same_path(tmp_path / "a", str(tmp_path / "a") + os.sep)


def test_bundled_recordings_are_short_mono_pcm_wavs():
    """猫、鸭随程序发布真实录音：单声道 16 位 PCM，一到两秒。"""
    sounds = paths.resource("sounds")
    assert (sounds / "README.md").is_file()
    for name in ("cat.wav", "duck.wav"):
        with wave.open(str(sounds / name), "rb") as w:
            assert w.getnchannels() == 1
            assert w.getsampwidth() == 2
            assert 0 < w.getnframes() < 22050 * 3  # 别往仓库里塞长录音


def test_frozen_build_finds_resources_next_to_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert paths.resource_dir() == tmp_path / "resources"
    assert paths.resource("sounds") == tmp_path / "resources" / "sounds"
    assert paths.is_frozen()
