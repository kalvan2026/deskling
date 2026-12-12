"""备份与迁移：带密码的文件没密码打不开；备份里不带 Key；大版本升级前自动留一份；
导入排队。加密的本体（state/backup.py）在这单测，接在 app 上的两条在 test_app_wiring.py。"""

from __future__ import annotations

import json
import os

import pytest

from deskling.state import PetState, StateStore
from deskling.state.backup import (
    AUTOBACKUP_KEEP,
    MAGIC,
    BackupError,
    decrypt_bytes,
    encrypt_bytes,
    export_backup,
    import_backup,
    maybe_autobackup,
    pending_import_path,
    prepare_payload,
    queue_pending_import,
    take_pending_import,
)

FAST = {"iterations": 200}  # 测试里轮数放低：等的是逻辑，不是慢


# ------------------------------------------------------------ 加密的本体


def test_round_trip_with_password():
    blob = encrypt_bytes("一条对得起主人的密码", "存档的样子".encode(), **FAST)
    assert blob.startswith(MAGIC)
    assert decrypt_bytes("一条对得起主人的密码", blob, **FAST) == "存档的样子".encode()


def test_wrong_password_or_broken_file_cannot_open():
    blob = encrypt_bytes("对的密码", b"secret", **FAST)
    with pytest.raises(BackupError) as wrong:
        decrypt_bytes("错的密码", blob, **FAST)
    assert wrong.value.reason == "wrong_pw"
    with pytest.raises(BackupError) as cut:
        decrypt_bytes("对的密码", blob[:-1], **FAST)
    assert cut.value.reason == "wrong_pw"
    with pytest.raises(BackupError) as junk:
        decrypt_bytes("对的密码", "不是备份".encode(), **FAST)
    assert junk.value.reason == "bad_file"
    with pytest.raises(BackupError) as empty:
        decrypt_bytes("对的密码", b"", **FAST)
    assert empty.value.reason == "bad_file"


def test_same_plaintext_two_blobs_differ():
    one = encrypt_bytes("pw", b"same", **FAST)
    two = encrypt_bytes("pw", b"same", **FAST)
    assert one != two, "盐是随机的：两次加密长不一样"


def test_backup_file_roundtrips_and_carries_no_key(tmp_path):
    store_data = PetState(name="皮皮", adopted_at="2026-01-01T09:00:00").to_dict()
    config = {"ai": {"api_key": "sk-secret", "model": "sample"}, "ui": {"language": "zh"}}
    target = tmp_path / "带走.desklingbak"
    export_backup(target, "pw", store_data=store_data, config_data=config)
    payload = import_backup(target, "pw")
    assert payload["store"]["pet"]["name"] == "皮皮"
    assert "api_key" not in payload["config"]["ai"], "Key 不出门"
    assert payload["config"]["ai"]["model"] == "sample"
    with pytest.raises(BackupError):
        import_backup(target, "别的密码")


def test_prepare_payload_keeps_ai_section_without_the_key():
    out = prepare_payload({"a": 1}, {"ai": {"api_key": "k", "provider": "ollama"}})
    assert out["config"] == {"ai": {"provider": "ollama"}}
    assert prepare_payload({"a": 1}, {"ai": {"api_key": "k"}})["config"] == {}
    assert prepare_payload({"a": 1}, None)["config"] == {}


# ------------------------------------------------------------ 大版本升级前的自动备份


def _write_save(path, version: str) -> None:
    store = StateStore(path)
    store.save(PetState(name="皮皮", app_version=version))


def test_autobackup_fires_when_major_goes_up(tmp_path):
    save = tmp_path / "pet.json"
    _write_save(save, "0.9.9")
    done = maybe_autobackup(save, "0.9.9", "1.0.0")
    assert done is not None and done.is_file()
    assert json.loads(done.read_text(encoding="utf-8"))["app"] == "0.9.9", "留下的是旧版写的原样"


def test_autobackup_skips_when_not_a_major_jump(tmp_path):
    save = tmp_path / "pet.json"
    _write_save(save, "0.6.0.dev0")
    assert maybe_autobackup(save, "0.6.0.dev0", "0.7.0") is None
    assert maybe_autobackup(save, "1.0.0", "1.0.0") is None
    assert maybe_autobackup(save, "2.0.0", "1.0.0") is None, "版本不往回走"
    assert maybe_autobackup(save, "怪版本", "1.0.0") is None, "认不出的不动"
    gone = tmp_path / "没有.json"
    assert maybe_autobackup(gone, "0.9.0", "1.0.0") is None


def test_autobackup_keeps_only_the_newest_few(tmp_path):
    save = tmp_path / "pet.json"
    _write_save(save, "0.9.0")
    folder = tmp_path / "backups"
    folder.mkdir()
    for name, age in (("pre-v0.json", 30), ("pre-v-1.json", 20), ("pre-v-2.json", 10)):
        p = folder / f"{name}.json"
        p.write_text("{}", encoding="utf-8")
        os.utime(p, (age, age))
    assert maybe_autobackup(save, "0.9.0", "1.0.0") is not None
    left = sorted(p.name for p in folder.glob("*.json"))
    assert len(left) == AUTOBACKUP_KEEP, f"只留最近几份：实际 {left}"
    assert "pre-v1.json" in left, "这次升上去的那份在"


# ------------------------------------------------------------ 导入排队


def test_pending_import_roundtrip(tmp_path):
    home = tmp_path
    assert take_pending_import(home) is None
    assert queue_pending_import(home, {"schema_version": 2, "pet": {"name": "导入的"}})
    data = take_pending_import(home)
    assert data == {"schema_version": 2, "pet": {"name": "导入的"}}
    assert not pending_import_path(home).exists(), "取走就把文件删掉"


def test_pending_import_drops_broken_files(tmp_path):
    home = tmp_path
    pending_import_path(home).write_text("{写坏了", encoding="utf-8")
    assert take_pending_import(home) is None
    assert not pending_import_path(home).exists(), "坏了不赖着"


def test_store_restore_and_next_load(tmp_path):
    store = StateStore(tmp_path / "pet.json")
    incoming = PetState(character="duck", name="新来的").to_dict()
    assert store.restore(incoming)
    loaded = store.load()
    assert loaded.name == "新来的" and loaded.character == "duck"


def test_app_version_roundtrips():
    state = PetState(app_version="0.6.0.dev0")
    data = state.to_dict()
    assert data["app"] == "0.6.0.dev0"
    assert PetState.from_dict(data).app_version == "0.6.0.dev0"
    assert "app" not in PetState().to_dict(), "没有就不写这一项"
    assert PetState.from_dict({}).app_version == ""
