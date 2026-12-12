"""网盘目录同步（state/sync.py）：存档镜像到用户选的文件夹，两台电脑上是同一只。

规则：谁后存的算数，旧的一份在主目录留备份；记号（sync.json）写着两边一致的时间，
认「谁动过」全靠它。时间都是存档里自己盖的章（updated_at），不看文件的修改时间。

文件夹都指到临时目录里，不碰真实的网盘。
"""

from __future__ import annotations

import json
import time

import pytest

from deskling.state.sync import (
    BACKUP_NAME,
    EXPORTED,
    EXPORTED_CONFLICT,
    IMPORTED,
    IMPORTED_CONFLICT,
    SAME,
    StateSync,
)

SAVE = "%Y-%m-%dT%H:%M:%S"


def _stamp(minute: int) -> str:
    """一个固定下午里的第 minute 分钟，当存档的 updated_at。"""
    t = time.mktime((2027, 5, 1, 14, minute, 0, 0, 0, -1))
    return time.strftime(SAVE, time.localtime(t))


def _save(path, minute: int, marker: str = "") -> str:
    """写一份像样的存档（只带同步逻辑看得的字段）。marker 让内容可分辨。"""
    stamp = _stamp(minute)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"schema_version": 2, "updated_at": stamp, "pet": {"name": marker}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return stamp


def _read(path) -> str:
    data = json.loads(path.read_text(encoding="utf-8"))
    return str(data.get("pet", {}).get("name", ""))


@pytest.fixture
def homes(tmp_path):
    """主目录和网盘文件夹（都不先建出来，用到谁谁建），加一只关着的同步器。"""
    home = tmp_path / "home"
    drive = tmp_path / "drive"
    return home, drive, StateSync(home)


def _on(sync, drive):
    sync.configure(True, str(drive))
    return sync


# ---------------------------------------------------------------- 不活跃
def test_it_does_nothing_while_off(homes):
    home, drive, sync = homes
    local = home / "pet.json"
    _save(local, 10, "本地")
    assert sync.target() is None
    assert sync.reconcile() == SAME
    assert sync.export() is False
    assert not (drive / "deskling").exists(), "关着的时候一个文件都不该碰"
    assert _read(local) == "本地"


def test_an_empty_folder_means_off(homes):
    home, drive, sync = homes
    sync.configure(True, "")
    assert sync.reconcile() == SAME
    sync.configure(False, str(drive))
    assert sync.reconcile() == SAME


def test_a_tilde_folder_gets_expanded(homes):
    _, _, sync = homes
    sync.configure(True, "~/sync-folder")
    assert "~" not in str(sync.folder())


# ---------------------------------------------------------------- 第一次
def test_the_first_turn_publishes_the_local_save(homes):
    home, drive, sync = homes
    _save(home / "pet.json", 10, "本地")
    assert _on(sync, drive).reconcile() == EXPORTED
    copied = drive / "deskling" / "pet.json"
    assert copied.is_file() and _read(copied) == "本地"
    mark = drive / "deskling" / "sync.json"
    assert mark.is_file(), "记号也写下了"
    assert json.loads(mark.read_text(encoding="utf-8"))["updated_at"] == _stamp(10)
    assert sync.reconcile() == SAME, "对完了再对一遍，什么都不做"


def test_both_empty_says_nothing(homes):
    home, drive, sync = homes
    assert _on(sync, drive).reconcile() == SAME
    assert not (drive / "deskling").exists()


# ---------------------------------------------------------------- 换电脑
def test_a_new_computer_pulls_the_save_back(homes):
    home, drive, sync = homes
    drive.mkdir(parents=True, exist_ok=True)
    stamp = _save(drive / "deskling" / "pet.json", 30, "对面")
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": stamp}), encoding="utf-8"
    )
    assert _on(sync, drive).reconcile() == IMPORTED
    assert _read(home / "pet.json") == "对面"
    assert sync.reconcile() == SAME


def test_a_local_save_the_drive_never_saw_goes_out(homes):
    """本机玩过（比记号新），对面没动过：放过去。"""
    home, drive, sync = homes
    known = _save(home / "pet.json", 10, "旧")
    (drive / "deskling").mkdir(parents=True)
    (drive / "deskling" / "pet.json").write_text(
        json.dumps({"updated_at": known, "pet": {"name": "旧"}}), encoding="utf-8"
    )
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": known}), encoding="utf-8"
    )
    _save(home / "pet.json", 20, "新")  # 本机又玩了一阵
    assert _on(sync, drive).reconcile() == EXPORTED
    assert _read(drive / "deskling" / "pet.json") == "新"


def test_the_other_computer_played_pulls_it_in(homes):
    """对面玩过（比记号新），本机没动过：拉回来。"""
    home, drive, sync = homes
    known = _save(home / "pet.json", 10, "这边")
    (drive / "deskling").mkdir(parents=True)
    (drive / "deskling" / "pet.json").write_text(
        json.dumps({"updated_at": known, "pet": {"name": "这边"}}), encoding="utf-8"
    )
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": known}), encoding="utf-8"
    )
    _save(drive / "deskling" / "pet.json", 40, "对面新")
    assert _on(sync, drive).reconcile() == IMPORTED
    assert _read(home / "pet.json") == "对面新"
    assert json.loads((drive / "deskling" / "sync.json").read_text(encoding="utf-8"))[
        "updated_at"
    ] == _stamp(40)


# ---------------------------------------------------------------- 冲突
def test_a_conflict_keeps_the_newer_and_backs_the_older_remote_won(homes):
    """两边都玩过，对面晚一步：对面的赢，本地的留成备份。"""
    home, drive, sync = homes
    known = _save(home / "pet.json", 10, "一起")
    (drive / "deskling").mkdir(parents=True)
    (drive / "deskling" / "pet.json").write_text(
        json.dumps({"updated_at": known, "pet": {"name": "一起"}}), encoding="utf-8"
    )
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": known}), encoding="utf-8"
    )
    _save(home / "pet.json", 20, "这边新")
    _save(drive / "deskling" / "pet.json", 30, "对面更新")
    assert _on(sync, drive).reconcile() == IMPORTED_CONFLICT
    assert _read(home / "pet.json") == "对面更新"
    assert _read(home / BACKUP_NAME) == "这边新", "输掉的那份留了底"
    assert _read(drive / "deskling" / "pet.json") == "对面更新"


def test_a_conflict_keeps_the_newer_and_backs_the_older_local_won(homes):
    """两边都玩过，这边晚一步：这边的赢，对面的留成备份。"""
    home, drive, sync = homes
    known = _save(home / "pet.json", 10, "一起")
    (drive / "deskling").mkdir(parents=True)
    (drive / "deskling" / "pet.json").write_text(
        json.dumps({"updated_at": known, "pet": {"name": "一起"}}), encoding="utf-8"
    )
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": known}), encoding="utf-8"
    )
    _save(home / "pet.json", 40, "这边更新")
    _save(drive / "deskling" / "pet.json", 30, "对面旧")
    assert _on(sync, drive).reconcile() == EXPORTED_CONFLICT
    assert _read(home / "pet.json") == "这边更新"
    assert _read(home / BACKUP_NAME) == "对面旧", "对面那份没丢"
    assert _read(drive / "deskling" / "pet.json") == "这边更新"


def test_a_lost_mark_treats_both_as_changed_and_still_keeps_one(homes):
    """记号丢了（第一次开同步、被网盘吞了）：两边都当动过，取新留旧，谁也不吃掉谁。"""
    home, drive, sync = homes
    _save(home / "pet.json", 20, "这边")
    (drive / "deskling").mkdir(parents=True)
    _save(drive / "deskling" / "pet.json", 30, "对面")
    assert _on(sync, drive).reconcile() == IMPORTED_CONFLICT
    assert _read(home / "pet.json") == "对面"
    assert _read(home / BACKUP_NAME) == "这边"


def test_a_broken_save_counts_as_the_oldest(homes):
    home, drive, sync = homes
    _save(home / "pet.json", 10, "好的")
    (drive / "deskling").mkdir(parents=True)
    (drive / "deskling" / "pet.json").write_text("{not json", encoding="utf-8")
    assert _on(sync, drive).reconcile() == EXPORTED
    assert _read(drive / "deskling" / "pet.json") == "好的", "坏的这份被好的换掉了"


# ---------------------------------------------------------------- 生态
def test_export_after_every_save_keeps_them_equal(homes):
    """每次存档后镜像一次：再开机时两边和记号一致，什么都不用做。"""
    home, drive, sync = homes
    _save(home / "pet.json", 10, "本地")
    assert _on(sync, drive).reconcile() == EXPORTED
    _save(home / "pet.json", 20, "后来")
    assert sync.export() is True
    assert _read(drive / "deskling" / "pet.json") == "后来"
    assert sync.reconcile() == SAME


def test_an_unmakeable_drive_folder_is_ignored(homes):
    home, drive, sync = homes
    drive.mkdir(parents=True)
    drive_file = drive / "不是文件夹"  # 一个占着名字的文件：子文件夹建不出来
    drive_file.write_text("x", encoding="utf-8")
    _save(home / "pet.json", 10, "本地")
    assert _on(sync, drive_file).reconcile() == SAME, "办不成只当没同步，别挡着启动"
    assert _read(home / "pet.json") == "本地"


def test_export_without_a_local_save_is_noop(homes):
    home, drive, sync = homes
    assert _on(sync, drive).export() is False
    assert not (drive / "deskling").exists()


def test_a_fresh_home_takes_whatever_the_drive_has(homes):
    """主目录整个没了（重装、换机）：只要网盘里有，就是同一只。"""
    home, drive, sync = homes
    stamp = _save(drive / "deskling" / "pet.json", 30, "对面")
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": stamp}), encoding="utf-8"
    )
    assert _on(sync, drive).reconcile() == IMPORTED
    assert _read(home / "pet.json") == "对面"
