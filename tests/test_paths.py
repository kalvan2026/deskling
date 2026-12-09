"""目录解析、便携模式与旧版目录迁移。全部在临时目录里进行。"""

import os
import wave

import pytest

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


# ---------------------------------------------------------------- 便携模式
def _portable_folder(tmp_path, monkeypatch, *, marker=True, frozen=True):
    """假装程序是打包出来的：可执行文件放在临时目录里，旁边带（或不带）标记文件。"""
    folder = tmp_path / "Deskling-portable"
    folder.mkdir()
    exe = folder / "Deskling.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(paths.sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(paths.sys, "executable", str(exe))
    if marker:
        (folder / paths.PORTABLE_FILE).write_text("便携版", encoding="utf-8")
    return folder


@pytest.mark.parametrize("kind", ["mac", "windows", "linux"])
def test_portable_mode_keeps_the_home_beside_the_executable_on_every_platform(
    tmp_path, monkeypatch, kind
):
    """可执行文件旁边有 PORTABLE.txt，主目录就是它所在目录下的 data/。
    三种系统一个样，不去碰系统默认的位置。"""
    _no_env(monkeypatch)
    folder = _portable_folder(tmp_path, monkeypatch)

    def no_default():
        raise AssertionError("便携模式不该去问系统默认的位置")

    monkeypatch.setattr(paths, "_config_root", no_default)
    monkeypatch.setattr(paths, "system", lambda: kind)
    assert paths.portable_marker() == folder / paths.PORTABLE_FILE
    assert paths.app_home() == folder / "data"
    assert (folder / "data").is_dir()  # 目录建好了，后面往里写东西才不会落空


def test_a_frozen_build_without_the_marker_uses_the_default_place(tmp_path, monkeypatch):
    """安装版、文件夹版都带着 Deskling.exe，但没有 PORTABLE.txt：照常放系统默认的位置。
    用过便携版以后把标记文件删了，下次启动也回到这里。"""
    _no_env(monkeypatch)
    _portable_folder(tmp_path, monkeypatch, marker=False)
    monkeypatch.setattr(paths, "_config_root", lambda: tmp_path / "root")
    assert paths.portable_marker() is None
    assert paths.app_home() == tmp_path / "root" / "deskling"


def test_the_environment_variable_still_wins_over_portable_mode(tmp_path, monkeypatch):
    """--home 和 DESKLING_HOME 是明说的，比「看见标记文件」大。"""
    _portable_folder(tmp_path, monkeypatch)
    monkeypatch.setenv(paths.ENV_HOME, str(tmp_path / "elsewhere"))
    assert paths.portable_marker() is not None
    assert paths.app_home() == tmp_path / "elsewhere"


def test_running_from_source_ignores_the_marker(tmp_path, monkeypatch):
    """源码运行时 sys.executable 是 Python 解释器，它旁边放了什么都不算数。"""
    _no_env(monkeypatch)
    _portable_folder(tmp_path, monkeypatch, frozen=False)
    monkeypatch.setattr(paths, "_config_root", lambda: tmp_path / "root")
    assert paths.portable_marker() is None
    assert paths.app_home() == tmp_path / "root" / "deskling"
    assert not (tmp_path / "Deskling-portable" / "data").exists()


def test_portable_mode_falls_back_when_nothing_can_be_written_there(tmp_path, monkeypatch):
    """文件夹写不进去（只读的镜像、没权限的共享目录）：退回默认位置，程序照样能起来。"""
    _no_env(monkeypatch)
    _portable_folder(tmp_path, monkeypatch)
    monkeypatch.setattr(paths, "_config_root", lambda: tmp_path / "root")
    monkeypatch.setattr(paths, "writable", lambda folder: False)
    assert paths.portable_home() is None
    assert paths.app_home() == tmp_path / "root" / "deskling"


@pytest.mark.skipif(os.name == "nt", reason="Windows 上目录属性不拦着建文件")
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root 不受权限位约束")
def test_a_read_only_folder_really_is_detected(tmp_path, monkeypatch):
    _no_env(monkeypatch)
    folder = _portable_folder(tmp_path, monkeypatch)
    monkeypatch.setattr(paths, "_config_root", lambda: tmp_path / "root")
    assert paths.app_home() == folder / "data"  # 能写的时候确实用便携目录
    (folder / "data").rmdir()
    folder.chmod(0o500)
    try:
        assert paths.writable(folder / "data") is False
        assert paths.app_home() == tmp_path / "root" / "deskling"
    finally:
        folder.chmod(0o700)


def test_writable_really_creates_a_file_and_leaves_nothing_behind(tmp_path, monkeypatch):
    folder = tmp_path / "new" / "data"
    assert paths.writable(folder) is True
    assert folder.is_dir() and list(folder.iterdir()) == []
    blocked = tmp_path / "taken"
    blocked.write_text("这是个文件，不是目录", encoding="utf-8")
    assert paths.writable(blocked) is False


def test_the_packager_and_the_program_agree_on_the_marker_name():
    """打包脚本往便携包里写的文件名，就是程序启动时找的那个。"""
    assert paths.PORTABLE_FILE == "PORTABLE.txt"
    assert paths.PORTABLE_DIR == "data"
