"""隐私中心：它知道我什么，一目了然，想删就删。

逻辑（core/privacy.py）和页面（ui/privacy_center.py）都只在临时主目录里测：
不联网、不弹真窗口、不碰真的主目录。Key 一律用明显的假值。
"""

import errno
import json
import os
import re
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

from deskling import APP_NAME, VERSION
from deskling.core import i18n, paths, privacy
from deskling.core.config import ENV_API_KEY
from deskling.plugins.base import PERM_FILES, PERM_LOCATION, PERM_NETWORK, PERM_SYSTEM, PERMISSIONS
from deskling.ui import privacy_center
from deskling.ui.privacy_center import GROUPS, PrivacyCenter

SRC = Path(__file__).resolve().parent.parent / "src"

# 明显是假值的 Key：一个嵌在 ai 下面（现在的写法），一个平铺在最外层（老版本的写法）
FAKE_KEY = "sk-fake-key-for-test-0000"
SPARE_KEY = "sk-abcdef-dummy-1234567890"
# 环境变量里的、和只出现在对话里的（哪儿都没配过，只是长得像）
ENV_KEY = "sk-fake-env-key-for-test-1111"
SHAPE_KEY = "sk-abcdefghijklmnop"

NOW = time.mktime((2026, 12, 8, 10, 0, 0, 0, 0, -1))
NOTED_AT = time.mktime((2026, 12, 5, 10, 0, 0, 0, 0, -1))

DELETABLE = [cat for cat in privacy.CATEGORIES if cat != "config"]


# ---------------------------------------------------------------- 造主目录
def sample_state():
    """一份每样都有一点、形状和真的存档一样的 pet.json。"""
    return {
        "pet": "cat",
        "variant": "white",
        "adopted_at": "2026-12-04T09:00:00",
        "sound": {"muted": False},
        "bond": {"points": 612, "today": {"date": "2026-12-08"}, "firsts": ["first_pat"]},
        "mood": {"name": "calm", "until": 0.0},
        "stats": {
            "days": {
                "2026-12-07": {"seconds": 3600, "pats": 3, "chats": 1},
                "2026-12-08": {"seconds": 1800, "chats": 2, "pomodoros": 1},
            }
        },
        "story": {
            "seen": ["ch1_first_hour", "ch1_first_day"],
            "flags": {"first_return": 1.0},
            "items": ["blank_paper"],
            "seen_at": {"ch1_first_hour": "2026-12-04T09:30:00"},
            "choices": {},
        },
        "respond": {"date": "2026-12-08", "seen_lines": ["line_a", "line_b"]},
        "memory": {
            "items": [
                {"id": "m1", "kind": "name", "content": "小陈", "created_at": NOTED_AT},
                {"id": "m2", "kind": "preference", "content": "喝乌龙茶", "created_at": NOTED_AT},
            ]
        },
        "festivals": {
            "spring_goods": ["dumplings"],
            "red_packets": ["bell"],
            "goods_days": ["2026-02-16"],
        },
        "personality": {"clingy": 0.12, "lively": -0.04, "tsundere": 0.2, "day": "2026-12-08"},
        "collection": {"items": {"leaf": "2026-12-05T08:00:00", "coin": "2026-12-06T08:00:00"}},
    }


def chat_history():
    return {
        "cat": [
            {"role": "user", "content": "你叫什么名字", "at": "2026-12-08T10:00:00"},
            {"role": "assistant", "content": "我叫小猫", "at": "2026-12-08T10:00:05"},
            # 用户在对话里手打过 Key：导出里不能原样出现
            {
                "role": "user",
                "content": f"帮我看看这个 {SPARE_KEY} 对不对",
                "at": "2026-12-08T10:01:00",
            },
            {"role": "user", "content": f"还有 {SHAPE_KEY}", "at": "2026-12-08T10:02:00"},
        ],
        "dog": [{"role": "assistant", "content": "汪", "at": "2026-12-08T11:00:00"}],
    }


def sample_config():
    return {
        "ai": {"api_key": FAKE_KEY, "model": "m0", "max_tokens": 300},
        "api_key": SPARE_KEY,
        "update": {"auto_check": False},
    }


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _touch(path, size=1):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\0" * size)
    return path


def make_home(home):
    """一个每样数据都有一点的临时主目录。返回写进去的 pet.json 内容。"""
    state = sample_state()
    _write_json(home / paths.STATE_FILE, state)
    _write_json(home / privacy.CHAT_HISTORY_FILE, chat_history())
    _write_json(home / paths.CONFIG_FILE, sample_config())
    _touch(home / "logs" / "deskling.log", 300)
    _touch(home / "logs" / "old" / "deskling.log.1", 100)
    _touch(home / "cache" / "update-check.json", 18)
    _touch(home / "cache" / "sounds" / "cat-v1.wav", 2048)
    return state


def _items(home):
    return {item.id: item for item in privacy.inventory(home)}


def _snapshot(home):
    """主目录里每个文件的内容：用来断言「别的一个字节都没动」。"""
    return {
        str(path.relative_to(home)): path.read_bytes()
        for path in sorted(Path(home).rglob("*"))
        if path.is_file()
    }


def _state(home):
    return _read(Path(home) / paths.STATE_FILE)


@pytest.fixture
def full_home(home):
    make_home(home)
    return home


# ---------------------------------------------------------------- 盘点
def test_inventory_lists_every_category_with_count_size_and_where(full_home):
    items = {item.id: item for item in privacy.inventory(full_home)}
    assert list(items) == list(privacy.CATEGORIES)
    assert [cat for cat, item in items.items() if not item.deletable] == ["config"]
    assert items["memory"].count == 2 and items["memory"].where == "pet.json#memory"
    assert items["stats"].count == 2  # 按天记的：两天就是两条
    assert items["story"].count == 2  # 看过的片段
    assert items["respond"].count == 2  # 今天说过的台词
    assert items["collection"].count == 2
    assert items["festivals"].count == 3  # 一件年货、一个红包小玩意、一个置办过的日子
    assert items["chat"].count == 5 and items["chat"].where == "chat-history.json"
    # 羁绊、心情、性格、配置数不出整数条数
    assert [cat for cat, item in items.items() if item.count is None] == [
        "bond",
        "mood",
        "personality",
        "config",
    ]
    # 文件夹递归求和：日志两个文件 300 + 100 字节，缓存两个文件 18 + 2048 字节
    assert (items["logs"].bytes, items["logs"].count, items["logs"].where) == (400, 2, "logs/")
    assert (items["cache"].bytes, items["cache"].count, items["cache"].where) == (2066, 2, "cache/")
    assert items["config"].bytes == (full_home / paths.CONFIG_FILE).stat().st_size
    assert all(item.bytes > 0 for item in items.values())


def test_inventory_splits_the_save_file_between_its_sections(full_home):
    state_size = (full_home / paths.STATE_FILE).stat().st_size
    items = _items(full_home)
    sections = [item for item in items.values() if item.where.startswith("pet.json#")]
    total = sum(item.bytes for item in sections)
    # 各段加起来不超过文件本身，又差不多是它（差额是括号、缩进，和不算隐私的 pet、sound）
    assert 0 < total <= state_size
    assert state_size - total < state_size * 0.2
    assert items["memory"].bytes > items["mood"].bytes


def test_inventory_of_an_empty_home_is_all_zero(home):
    items = privacy.inventory(home)
    assert [item.id for item in items] == list(privacy.CATEGORIES)
    assert all(item.empty and item.count in (None, 0) for item in items)


@pytest.mark.parametrize("broken", ["{not json", "[]", "", "null", '{"memory": 3, "bond": null}'])
def test_inventory_survives_a_damaged_save(home, broken):
    (home / paths.STATE_FILE).write_text(broken, encoding="utf-8")
    (home / privacy.CHAT_HISTORY_FILE).write_text("{oops", encoding="utf-8")
    (home / paths.CONFIG_FILE).write_text("\x00\x01", encoding="utf-8")
    items = privacy.inventory(home)
    assert [item.id for item in items] == list(privacy.CATEGORIES)
    assert all(item.bytes >= 0 for item in items)
    assert all(item.count in (None, 0) for item in items)
    assert _items(home)["chat"].count == 0


def test_human_size_reads_short():
    sizes = [privacy.human_size(n) for n in (0, 512, 1023, 1024, 1536, 10240, 1048576)]
    assert sizes == ["0 B", "512 B", "1023 B", "1.0 KB", "1.5 KB", "10 KB", "1.0 MB"]
    assert privacy.human_size(-5) == "0 B"


def test_privacy_doc_is_found_next_to_the_source():
    doc = privacy.privacy_doc_path()
    assert doc is not None and doc.name == "PRIVACY.md" and doc.is_file()


# ---------------------------------------------------------------- 导出
def test_export_writes_three_files_and_masks_the_api_key(full_home, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_API_KEY, ENV_KEY)
    dest = tmp_path / "export"
    summary = privacy.export_data(full_home, dest, now=NOW)
    assert summary == dest / "一览.md"
    # 三个文件都在，没有写了一半的临时文件留下
    names = ["一览.md", "说明.txt", "数据.json"]
    assert sorted(path.name for path in dest.iterdir()) == sorted(names)
    data = _read(dest / "数据.json")
    assert data["_程序"] == APP_NAME and data["_版本"] == VERSION
    # 配置原样带着，只有 Key 清空
    config = data["config.json"]
    assert config["ai"]["api_key"] == "" and config["api_key"] == ""
    assert config["ai"]["model"] == "m0" and config["ai"]["max_tokens"] == 300
    assert config["update"] == {"auto_check": False}
    # 存档和对话历史全文都在
    assert data["pet.json"] == sample_state()
    assert data["chat-history.json"]["dog"][0]["content"] == "汪"
    assert len(data["chat-history.json"]["cat"]) == 4
    # 四个 Key 在三个文件里一个都找不到：配置里的两个、环境变量里的那个、对话里手打的那个
    for name in names:
        text = (dest / name).read_text(encoding="utf-8")
        for secret in (FAKE_KEY, SPARE_KEY, ENV_KEY, SHAPE_KEY):
            assert secret not in text, f"{name} 里出现了 {secret}"
    assert privacy.MASK in (dest / "数据.json").read_text(encoding="utf-8")
    readme = (dest / "说明.txt").read_text(encoding="utf-8")
    assert APP_NAME in readme and VERSION in readme and "数据.json" in readme


def test_export_summary_is_written_for_a_person(full_home, tmp_path):
    text = privacy.export_data(full_home, tmp_path / "out", now=NOW).read_text(encoding="utf-8")
    for expected in (
        "领养于 2026-12-04，到今天 4 天",
        "在一起 2 天",
        "累计陪伴 1.5 小时",
        "互动 6 次",
        "一起专注 1 个番茄钟",
        "它的阶段：眼熟",
        "称呼：小陈",
        "喜好：喝乌龙茶",
        "《安家》· 第一个小时（2026-12-04）",
        "空白信纸",
        "一片落叶",
        "一袋饺子",
        "小铃铛",
        "对话历史（5 条）",
    ):
        assert expected in text, expected
    personality = text.split("## 它的性格")[1].split("## 没有导出的")[0]
    assert "黏人 ↔ 独立：+0.12（偏黏人）" in personality
    assert "活泼 ↔ 安静：−0.04" in personality  # 没偏过线，不下结论
    assert "2026-12-08" not in personality  # 记账用的日子不写


def test_export_follows_the_language(full_home, tmp_path):
    text = privacy.export_data(full_home, tmp_path / "out", lang="en", now=NOW).read_text(
        encoding="utf-8"
    )
    for expected in (
        "## Time together",
        "2 days together",
        "Its stage: Familiar",
        "- Name: 小陈 (2026-12-05 noted)",
        "Chat history (5 messages)",
        "A fallen leaf (2026-12-05)",
        "Dumplings",
    ):
        assert expected in text, expected
    assert "黏人" not in text


def test_export_names_the_axes_the_way_the_settings_page_does():
    """导出里三根轴两头叫什么、「偏得明显」的线画在哪，要和设置页、和它自己的脾气是同一份。"""
    from deskling.behavior import personality

    assert set(privacy._AXES) == set(personality.AXES)
    for axis in personality.AXES:
        assert privacy._AXES[axis] == (
            personality.describe(axis, True, "zh"),
            personality.describe(axis, False, "zh"),
            personality.describe(axis, True, "en"),
            personality.describe(axis, False, "en"),
        )
    assert privacy._CLEAR_AT == personality.CLEAR_AT


def test_export_works_from_an_empty_home(home, tmp_path):
    dest = tmp_path / "out"
    summary = privacy.export_data(home, dest, now=NOW)
    text = summary.read_text(encoding="utf-8")
    assert "它还没有记下任何东西" in text
    assert "## 相伴" not in text and "API Key" in text
    data = _read(dest / "数据.json")
    assert data["pet.json"] == {} and data["chat-history.json"] == {} and data["config.json"] == {}
    assert APP_NAME in (dest / "说明.txt").read_text(encoding="utf-8")


def test_export_of_a_damaged_save_says_so_and_keeps_the_rest(home, tmp_path):
    (home / paths.STATE_FILE).write_text("{oops", encoding="utf-8")
    _write_json(home / privacy.CHAT_HISTORY_FILE, chat_history())
    summary = privacy.export_data(home, tmp_path / "out", now=NOW)
    text = summary.read_text(encoding="utf-8")
    assert "存档文件读不出来" in text and "对话历史（5 条）" in text
    data = _read(tmp_path / "out" / "数据.json")
    assert data["pet.json"] is None
    # 对话历史照常全文导出，只是用户手打在里面的 Key 换掉了
    expected = chat_history()
    expected["cat"][2]["content"] = f"帮我看看这个 {privacy.MASK} 对不对"
    expected["cat"][3]["content"] = f"还有 {privacy.MASK}"
    assert data["chat-history.json"] == expected


def test_export_never_overwrites_an_earlier_export(full_home, tmp_path):
    dest = tmp_path / "out"
    privacy.export_data(full_home, dest, now=NOW)
    before = _snapshot(dest)
    with pytest.raises(FileExistsError) as caught:
        privacy.export_data(full_home, dest, now=NOW)
    assert caught.value.errno == errno.EEXIST
    assert _snapshot(dest) == before  # 上一份原样没动，也没多出临时文件


def test_export_does_not_mind_other_files_in_the_folder(full_home, tmp_path):
    dest = tmp_path / "out"
    mine = dest / "我自己记的.txt"
    mine.parent.mkdir(parents=True)
    mine.write_text("别动我", encoding="utf-8")
    privacy.export_data(full_home, dest, now=NOW)
    assert mine.read_text(encoding="utf-8") == "别动我"
    assert len(list(dest.iterdir())) == 4


def test_export_raises_when_the_destination_cannot_be_written(full_home, tmp_path):
    blocker = tmp_path / "not-a-folder.txt"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(OSError):
        privacy.export_data(full_home, blocker, now=NOW)
    with pytest.raises(OSError):
        privacy.export_data(full_home, blocker / "out", now=NOW)


@pytest.mark.skipif(os.name == "nt", reason="Windows 不记 POSIX 权限位")
def test_export_files_are_for_your_eyes_only(full_home, tmp_path):
    dest = tmp_path / "out"
    privacy.export_data(full_home, dest, now=NOW)
    for path in dest.iterdir():
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path.name


def test_export_only_reads_the_home_folder(full_home, tmp_path):
    before = _snapshot(full_home)
    privacy.export_data(full_home, tmp_path / "out", now=NOW)
    assert _snapshot(full_home) == before


# ---------------------------------------------------------------- 删除
def test_delete_removes_only_the_named_section(full_home):
    before = _state(full_home)
    assert privacy.delete_data(full_home, ["memory"]) == ["memory"]
    after = _state(full_home)
    assert "memory" not in after
    assert after == {key: value for key, value in before.items() if key != "memory"}
    # 角色和形态这些顶层字段原样保留，写盘没留下临时文件
    assert (
        after["pet"] == "cat" and after["variant"] == "white" and after["sound"] == {"muted": False}
    )
    assert not (full_home / "pet.tmp").exists()
    assert _items(full_home)["memory"].empty
    assert not _items(full_home)["story"].empty


def test_delete_ignores_config_and_unknown_ids(full_home):
    config_before = (full_home / paths.CONFIG_FILE).read_bytes()
    assert privacy.delete_data(full_home, ["config", "bogus", ""]) == []
    assert (full_home / paths.CONFIG_FILE).read_bytes() == config_before
    assert len(_state(full_home)) == len(sample_state())
    assert privacy.delete_data(full_home, "mood") == ["mood"]  # 传单个字符串也行
    assert "mood" not in _state(full_home) and "bond" in _state(full_home)


@pytest.mark.parametrize("category", ["chat", "logs", "cache"])
def test_delete_removes_the_files_and_leaves_the_rest_alone(full_home, category):
    before = _items(full_home)
    assert privacy.delete_data(full_home, [category]) == [category]
    after = _items(full_home)
    assert after[category].empty
    # 存档、配置、别的文件夹：一个字节都没动
    assert {cat: item for cat, item in after.items() if cat != category} == {
        cat: item for cat, item in before.items() if cat != category
    }
    if category == "chat":
        assert not (full_home / privacy.CHAT_HISTORY_FILE).exists()
    else:
        folder = full_home / category
        sub = {"logs": "old", "cache": "sounds"}[category]
        assert folder.is_dir() and (folder / sub).is_dir()
        assert not [path for path in folder.rglob("*") if path.is_file()]  # 文件全没了，壳留着


@pytest.mark.parametrize(
    "category",
    ["bond", "mood", "stats", "story", "respond", "festivals", "personality", "collection"],
)
def test_delete_removes_a_section_and_leaves_the_rest_of_the_save_alone(full_home, category):
    before = _state(full_home)
    assert privacy.delete_data(full_home, [category]) == [category]
    assert _state(full_home) == {key: value for key, value in before.items() if key != category}
    assert _items(full_home)[category].empty and not (full_home / "pet.tmp").exists()
    for name in (privacy.CHAT_HISTORY_FILE, "logs/deskling.log", paths.CONFIG_FILE):
        assert (full_home / name).is_file()


def test_delete_all_leaves_only_the_config(full_home):
    config_before = (full_home / paths.CONFIG_FILE).read_bytes()
    assert privacy.delete_data(full_home, [privacy.ALL]) == DELETABLE
    assert _state(full_home) == {
        "pet": "cat",
        "variant": "white",
        "adopted_at": "2026-12-04T09:00:00",
        "sound": {"muted": False},
    }
    assert not (full_home / privacy.CHAT_HISTORY_FILE).exists()
    assert not (full_home / "logs" / "deskling.log").exists()
    assert not (full_home / "cache" / "sounds" / "cat-v1.wav").exists()
    assert (full_home / "logs").is_dir() and (full_home / "cache" / "sounds").is_dir()
    assert (full_home / paths.CONFIG_FILE).read_bytes() == config_before
    items = _items(full_home)
    assert all(items[cat].empty for cat in DELETABLE)
    assert not items["config"].empty


def test_delete_all_on_an_empty_home_deletes_nothing(home):
    assert privacy.delete_data(home, [privacy.ALL]) == []
    assert not (home / paths.STATE_FILE).exists()  # 不为了删而造出一个存档
    assert not list(home.iterdir())


def test_delete_does_not_touch_a_damaged_save(home):
    broken = "{ this is not json"
    (home / paths.STATE_FILE).write_text(broken, encoding="utf-8")
    _write_json(home / privacy.CHAT_HISTORY_FILE, chat_history())
    with pytest.raises(privacy.DeleteError) as caught:
        privacy.delete_data(home, ["memory", "chat", "logs"])
    # 存档没动，同一批里不靠存档的照删
    assert caught.value.failed == {"memory": "corrupt"}
    assert caught.value.deleted == ["chat"]
    assert (home / paths.STATE_FILE).read_text(encoding="utf-8") == broken
    assert not (home / "pet.tmp").exists()
    assert not (home / privacy.CHAT_HISTORY_FILE).exists()
    assert "memory" in str(caught.value)


def test_delete_reports_io_errors_and_leaves_the_save_as_it_was(full_home, monkeypatch):
    real_replace = os.replace

    def refuse(src, dst):
        if str(dst).endswith(paths.STATE_FILE):  # 存档正被别的程序占着
            raise PermissionError(errno.EACCES, "file is busy")
        return real_replace(src, dst)

    monkeypatch.setattr(privacy.os, "replace", refuse)
    with pytest.raises(privacy.DeleteError) as caught:
        privacy.delete_data(full_home, ["memory"])
    assert caught.value.failed == {"memory": "io"} and caught.value.deleted == []
    assert _state(full_home) == sample_state()
    assert not (full_home / "pet.tmp").exists()


@pytest.mark.skipif(os.name == "nt", reason="Windows 上建符号链接要管理员权限")
def test_delete_does_not_follow_links_out_of_the_home(home, tmp_path):
    outside = tmp_path / "elsewhere"
    _touch(outside / "precious.txt", 10)
    (home / "logs").symlink_to(outside, target_is_directory=True)
    _touch(home / "cache" / "real.bin", 5)
    (home / "cache" / "link.bin").symlink_to(outside / "precious.txt")
    with pytest.raises(privacy.DeleteError) as caught:
        privacy.delete_data(home, [privacy.ALL])
    # 整个文件夹是指到别处的链接：不进去删，链接本身也留着
    assert caught.value.failed == {"logs": "link"}
    assert "logs" not in caught.value.deleted and "cache" in caught.value.deleted
    assert (home / "logs").is_symlink() and (outside / "precious.txt").exists()
    # 文件夹里指向外面的链接：只删掉链接这一项，外面那个文件还在
    assert not (home / "cache" / "real.bin").exists() and not (home / "cache" / "link.bin").exists()
    assert (outside / "precious.txt").read_bytes() == b"\0" * 10


def test_logic_runs_without_qt(tmp_path):
    """core 不依赖 Qt：一个干净的进程里把三件事都做一遍，PySide6 一个模块都不该被带进来。"""
    home = tmp_path / "h"
    make_home(home)
    code = textwrap.dedent(
        """
        import sys
        from pathlib import Path
        from deskling.core import privacy

        home, dest = Path(sys.argv[1]), Path(sys.argv[2])
        privacy.inventory(home)
        privacy.export_data(home, dest)
        privacy.delete_data(home, ["all"])
        print("QT=" + ",".join(name for name in sys.modules if name.startswith("PySide6")))
        """
    )
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    env.pop("QT_QPA_PLATFORM", None)
    done = subprocess.run(
        [sys.executable, "-c", code, str(home), str(tmp_path / "export")],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().endswith("QT="), done.stdout


# ---------------------------------------------------------------- 页面的词条和确认框
# 只列测试要断言的那几句；别的词条缺了会显示成 key，不影响布局
WORDS = {
    "privacy_title": ("隐私中心", "Privacy"),
    "privacy_home": ("主目录：{path}", "Home folder: {path}"),
    "privacy_total": ("一共 {size}", "{size} in total"),
    "privacy_name_memory": ("它记住的事", "What it remembers"),
    "privacy_name_logs": ("运行日志", "Logs"),
    "privacy_where_memory": ("它的记忆，在存档里", "Its memories, in the save file"),
    "privacy_unit_memory": ("条", "items"),
    "privacy_unit_logs": ("个文件", "files"),
    "privacy_count": ("{n} {unit}", "{n} {unit}"),
    "privacy_empty": ("没有", "Nothing"),
    "privacy_delete": ("删除", "Delete"),
    "privacy_delete_all": ("全部删除…", "Delete everything…"),
    "privacy_confirm_delete_title": ("删掉「{name}」？", "Delete “{name}”?"),
    "privacy_confirm_delete_text": ("删了就找不回来了。", "This cannot be undone."),
    "privacy_confirm_all_title": ("全删掉？", "Delete everything?"),
    "privacy_confirm_all_text": ("角色和配置都留着。", "Your pet and settings stay."),
    "privacy_confirm_all": ("全删", "Delete all"),
    "privacy_status_idle": ("都在这台电脑上。", "All on this computer."),
    "privacy_status_deleted": ("删掉了：{names}。", "Deleted: {names}."),
    "privacy_status_nothing": ("没什么可删的。", "Nothing to delete."),
    "privacy_status_failed": ("没删掉：{reasons}", "Not deleted: {reasons}"),
    "privacy_status_callback": ("但它心里那份没清掉。", "But its in-memory copy was not cleared."),
    "privacy_reason_corrupt": ("存档读不出来，没动它", "the save file could not be read"),
    "privacy_status_exported": ("导出到 {path}", "Exported to {path}"),
    "privacy_status_export_exists": (
        "那里已经有同名的文件了",
        "A file with that name is already there",
    ),
    "privacy_status_export_failed": ("没能导出：{reason}", "Could not export: {reason}"),
    "privacy_status_open_failed": ("打不开主目录", "Could not open the home folder"),
}


@pytest.fixture
def words(monkeypatch):
    """把隐私中心的词条并进内置的中英目录，就像以后合进 resources/i18n 那样。"""
    i18n._ensure_loaded()
    for code in (i18n.ZH, i18n.EN):
        merged = dict(i18n._catalogs.get(code, {}))
        merged.update({key: pair[int(code == i18n.EN)] for key, pair in WORDS.items()})
        monkeypatch.setitem(i18n._extra, code, merged)


class _Button:
    def __init__(self, text, role):
        self.text, self.role = text, role


class FakeBox:
    """确认框的替身：``answer`` 说点哪颗就点哪颗，``made`` 记下弹过的每一个。"""

    answer = "confirm"
    made = []
    Icon = QMessageBox.Icon
    ButtonRole = QMessageBox.ButtonRole

    def __init__(self, parent=None):
        self.title = self.text = ""
        self.icon = None
        self.added = []
        self.default = self.escape = None
        FakeBox.made.append(self)

    def setIcon(self, icon):
        self.icon = icon

    def setWindowTitle(self, text):
        self.title = text

    def setText(self, text):
        self.text = text

    def addButton(self, text, role):
        self.added.append(_Button(text, role))
        return self.added[-1]

    def setDefaultButton(self, button):
        self.default = button

    def setEscapeButton(self, button):
        self.escape = button

    def clickedButton(self):
        wanted = (
            QMessageBox.ButtonRole.AcceptRole
            if FakeBox.answer == "confirm"
            else QMessageBox.ButtonRole.RejectRole
        )
        return next((button for button in self.added if button.role == wanted), None)

    def exec(self):
        return 0


@pytest.fixture
def boxes(monkeypatch):
    FakeBox.answer = "confirm"
    FakeBox.made = []
    monkeypatch.setattr(privacy_center, "QMessageBox", FakeBox)
    return FakeBox


@pytest.fixture
def make_page(qtbot, words, monkeypatch):
    opened = []
    monkeypatch.setattr(
        privacy_center.platform, "open_file", lambda path: opened.append(Path(path)) or True
    )

    def _make(home, **hooks):
        calls = []
        widget = PrivacyCenter(home, on_deleted=lambda ids: calls.append(list(ids)), **hooks)
        qtbot.addWidget(widget)
        return widget, calls, opened

    return _make


def _labels(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def _button(widget, text):
    return next(button for button in widget.findChildren(QPushButton) if button.text() == text)


# ---------------------------------------------------------------- 页面
def test_page_lists_every_category_once_with_what_is_there(make_page, full_home):
    page, _calls, _opened = make_page(full_home)
    grouped = [cat for _key, cats in GROUPS for cat in cats]
    assert sorted(grouped) == sorted(privacy.CATEGORIES) and len(grouped) == len(set(grouped))
    assert sorted(page.categories()) == sorted(privacy.CATEGORIES)
    assert page.windowTitle() == "隐私中心"
    # 先「它记得的」，再「记录」，缓存和配置排在后面
    assert grouped.index("memory") < grouped.index("bond") < grouped.index("cache")
    assert grouped.index("cache") < grouped.index("config")
    # 顶部：主目录在哪、一共多大
    total = sum(item.bytes for item in privacy.inventory(full_home))
    texts = _labels(page)
    assert f"主目录：{full_home}" in texts and f"一共 {privacy.human_size(total)}" in texts
    # 每行：名字、在哪、有多少
    row = page.row("memory")
    assert row.name.text() == "它记住的事" and row.where.text() == "它的记忆，在存档里"
    assert row.amount.text() == f"2 条 · {privacy.human_size(page.item('memory').bytes)}"
    assert row.delete_button.isEnabled()
    assert page.row("logs").amount.text() == "2 个文件 · 400 B"
    # 配置只盘点、不可删：没有按钮
    assert page.row("config").delete_button is None
    assert sum(1 for cat in page.categories() if page.row(cat).delete_button is not None) == len(
        DELETABLE
    )
    # 每个可删的类别只有一个删除按钮，加起来正好那么多
    # 每个可删的类别一颗「删除」，再加 打开主目录、导出…、全部删除…、看完整说明
    assert len(page.findChildren(QPushButton)) == len(DELETABLE) + 4
    assert page.status_message() == "都在这台电脑上。"


def test_deleting_needs_a_confirmation(make_page, full_home, boxes):
    page, calls, _opened = make_page(full_home)
    boxes.answer = "cancel"
    page.row("memory").delete_button.click()
    box = boxes.made[-1]
    assert box.title == "删掉「它记住的事」？" and box.text == "删了就找不回来了。"
    # 取消是默认按钮，也是 Esc：手滑按下回车不会删
    assert box.default.role == QMessageBox.ButtonRole.RejectRole
    assert box.escape.role == QMessageBox.ButtonRole.RejectRole
    assert box.icon == QMessageBox.Icon.Warning
    assert "memory" in _state(full_home) and calls == []
    assert page.row("memory").delete_button.isEnabled()


def test_delete_button_removes_it_on_disk_and_tells_the_caller(make_page, full_home, boxes):
    page, calls, _opened = make_page(full_home)
    before = _state(full_home)
    page.row("memory").delete_button.click()
    assert calls == [["memory"]]
    after = _state(full_home)
    assert "memory" not in after
    assert after == {key: value for key, value in before.items() if key != "memory"}
    # 表格跟着刷新：这一行变成「没有」，按钮灰掉；别的行照旧
    row = page.row("memory")
    assert row.amount.text() == "没有" and not row.delete_button.isEnabled()
    assert page.row("story").delete_button.isEnabled()
    assert page.status_message() == "删掉了：它记住的事。"


def test_delete_all_asks_once_and_spares_the_config(make_page, full_home, boxes):
    page, calls, _opened = make_page(full_home)
    config_before = (full_home / paths.CONFIG_FILE).read_bytes()
    _button(page, "全部删除…").click()
    assert len(boxes.made) == 1
    box = boxes.made[0]
    assert box.title == "全删掉？" and box.text == "角色和配置都留着。"
    assert calls == [DELETABLE]
    assert (full_home / paths.CONFIG_FILE).read_bytes() == config_before
    assert "bond" not in _state(full_home)
    assert all(not page.row(cat).delete_button.isEnabled() for cat in DELETABLE)
    assert page.row("config").amount.text() != "没有"
    names = "、".join(i18n.tr("privacy_name_" + cat) for cat in DELETABLE)
    assert page.status_message() == f"删掉了：{names}。"


def test_page_says_when_the_save_is_damaged_and_leaves_it_alone(make_page, home, boxes):
    broken = "{ not json"
    (home / paths.STATE_FILE).write_text(broken, encoding="utf-8")
    _write_json(home / privacy.CHAT_HISTORY_FILE, chat_history())
    page, calls, _opened = make_page(home)
    _button(page, "全部删除…").click()
    assert (home / paths.STATE_FILE).read_text(encoding="utf-8") == broken
    assert not (home / privacy.CHAT_HISTORY_FILE).exists()
    # 盘上删不掉的、和盘上本来就没有的，都交给回调：内存里那一份照样得清
    assert calls == [DELETABLE]
    status = page.status_message()
    assert "没删掉：" in status and "存档读不出来，没动它" in status


def test_page_says_when_the_caller_did_not_keep_up(qtbot, words, boxes, full_home):
    def broken_hook(ids):
        raise RuntimeError("sim 里的状态没清掉")

    page = PrivacyCenter(full_home, on_deleted=broken_hook)
    qtbot.addWidget(page)
    page.row("memory").delete_button.click()
    assert "memory" not in _state(full_home)  # 盘上照删
    assert "但它心里那份没清掉。" in page.status_message()


def test_before_delete_hook_runs_first_and_cannot_block(qtbot, words, boxes, full_home):
    order = []

    def let_go(ids):
        order.append("before")

    def boom(ids):
        raise RuntimeError("日志句柄没放开")

    page = PrivacyCenter(
        full_home, on_deleted=lambda ids: order.append("after"), before_delete=let_go
    )
    qtbot.addWidget(page)
    assert page.delete(["logs"]) == ["logs"] and order == ["before", "after"]
    other = PrivacyCenter(full_home, before_delete=boom)
    qtbot.addWidget(other)
    assert other.delete(["cache"]) == ["cache"]
    assert not (full_home / "cache" / "update-check.json").exists()


def test_export_button_writes_to_the_chosen_folder(make_page, full_home, monkeypatch, tmp_path):
    page, _calls, _opened = make_page(full_home)
    dest = tmp_path / "chosen"
    monkeypatch.setattr(
        privacy_center.QFileDialog, "getExistingDirectory", lambda *a, **k: str(dest)
    )
    assert page.choose_and_export() is True
    assert (dest / "一览.md").is_file()
    assert page.status_message() == f"导出到 {dest / '一览.md'}"
    assert page.row("memory").delete_button.isEnabled()  # 导出不删东西
    # 同一个地方再导一次：不覆盖上一份，状态条里说原因
    assert page.choose_and_export() is False
    assert page.status_message() == "那里已经有同名的文件了"
    assert len(list(dest.iterdir())) == 3


def test_export_cancelled_in_the_dialog_changes_nothing(make_page, full_home, monkeypatch):
    page, _calls, _opened = make_page(full_home)
    monkeypatch.setattr(privacy_center.QFileDialog, "getExistingDirectory", lambda *a, **k: "")
    assert page.choose_and_export() is False
    assert page.status_message() == "都在这台电脑上。"


def test_export_failure_is_reported_not_raised(make_page, full_home, tmp_path):
    page, _calls, _opened = make_page(full_home)
    blocker = tmp_path / "not-a-folder.txt"
    blocker.write_text("x", encoding="utf-8")
    assert page.export_to(blocker) is False
    assert page.status_message().startswith("没能导出：")


def test_open_buttons_use_the_platform(make_page, full_home, monkeypatch):
    page, _calls, opened = make_page(full_home)
    _button(page, "打开主目录").click()
    assert opened == [full_home]
    page.open_doc()
    assert opened[-1] == privacy.privacy_doc_path()
    # 打不开的时候只在状态条里说一声
    monkeypatch.setattr(privacy_center.platform, "open_file", lambda path: False)
    page.open_home()
    assert page.status_message() == "打不开主目录"


def test_page_retranslates(make_page, full_home):
    page, _calls, _opened = make_page(full_home)
    page.row("memory").delete_button.setText("占位")  # 换语言之前的旧文字
    i18n.set_language("en")
    page.retranslate()
    assert page.windowTitle() == "Privacy"
    row = page.row("memory")
    assert row.name.text() == "What it remembers" and row.delete_button.text() == "Delete"
    assert row.amount.text() == f"2 items · {privacy.human_size(page.item('memory').bytes)}"
    assert page.row("logs").amount.text() == "2 files · 400 B"
    assert page.status_message() == "All on this computer."
    assert str(full_home) in " ".join(_labels(page))


def test_the_page_follows_the_ui_text_size(make_page, full_home):
    """界面字号换一档，开着的隐私中心整页跟着换；之后状态条再说一句话，也不落回小的。"""
    from deskling.ui import fonts

    previous = fonts.set_text_size("m")
    try:
        page, _calls, _opened = make_page(full_home)
        small = fonts.scaled(12)
        before = fonts.set_text_size("l")
        fonts.refresh_text(page, before)
        big = fonts.scaled(12)
        assert big > small
        assert f"font-size: {big}px" in page.styleSheet(), "整页的样式表跟着换了档"
        assert f"font-size: {big}px" in page._status.styleSheet(), "状态条的小字跟着换了档"
        page._fail("占位的一句")  # 换档之后状态条又换了句话
        assert f"font-size: {big}px" in page._status.styleSheet()
        assert f"font-size: {small}px" not in page._status.styleSheet()
    finally:
        fonts.set_text_size(previous)


def test_english_units_are_singular_for_one(make_page, home):
    _write_json(
        home / paths.STATE_FILE,
        {"pet": "cat", "memory": {"items": [{"id": "m1", "kind": "fact", "content": "x"}]}},
    )
    page, _calls, _opened = make_page(home)
    i18n.set_language("en")
    page.retranslate()
    assert page.row("memory").amount.text().startswith("1 item · ")


def test_empty_categories_cannot_be_deleted_but_delete_all_still_tells_the_caller(
    make_page, home, boxes
):
    page, calls, _opened = make_page(home)
    assert all(not page.row(cat).delete_button.isEnabled() for cat in DELETABLE)
    page.row("memory").delete_button.click()  # 灰着的按钮点不动
    assert boxes.made == [] and calls == []
    _button(page, "全部删除…").click()
    assert calls == [DELETABLE] and page.status_message() == "没什么可删的。"
    assert not (home / paths.STATE_FILE).exists()


def test_page_fits_its_narrowest_width(make_page, full_home, qtbot):
    page, _calls, _opened = make_page(full_home)
    page.resize(page.minimumWidth(), 900)
    page.show()
    qtbot.waitUntil(lambda: page.isVisible())
    qtbot.wait(30)
    assert page.width() >= page.minimumWidth()
    # 一行都放不下的说明文字、被截掉字的按钮，都算出界
    for label in page.findChildren(QLabel):
        if label.text() and label.wordWrap():
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    for button in page.findChildren(QPushButton):
        assert button.width() >= button.minimumSizeHint().width(), button.text()
    assert not page.grab().isNull()  # 能出图


# ---------------------------------------------------------------- 词条齐不齐
def _catalog(code):
    raw = json.loads((paths.resource("i18n") / f"{code}.json").read_text(encoding="utf-8"))
    return {key: text for key, text in raw.items() if not key.startswith("_")}


def _placeholders(text):
    return sorted(re.findall(r"\{([a-z_]+)\}", text))


def _keys_the_page_uses(home):
    """页面会取的词条：源码里写出来的，加上按类别拼出来的那三类。"""
    source = Path(privacy_center.__file__).read_text(encoding="utf-8")
    keys = {
        key
        for key in re.findall(r"""["']((?:privacy_[a-z0-9_]+|open_home|cancel))["']""", source)
        if not key.endswith("_")
    }
    keys.update(privacy_center.REASONS.values())
    for category in privacy.CATEGORIES:
        keys.update({"privacy_name_" + category, "privacy_where_" + category})
    for item in privacy.inventory(home):
        if item.count is not None:
            keys.add("privacy_unit_" + item.id)
    return keys


def test_every_privacy_key_exists_once_merged(full_home):
    """隐私中心的词条合进 resources/i18n 之后就一直得齐：两种语言都有、占位符对得上。"""
    zh, en = _catalog("zh"), _catalog("en")
    if not any(key.startswith("privacy_") for key in zh):
        pytest.skip("privacy_ 词条还没合进 resources/i18n")
    for key in _keys_the_page_uses(full_home):
        assert key in zh, f"zh.json 缺 {key}"
        assert key in en, f"en.json 缺 {key}"
    in_zh = {key for key in zh if key.startswith("privacy_")}
    assert in_zh == {key for key in en if key.startswith("privacy_")}
    for key in in_zh:
        assert _placeholders(zh[key]) == _placeholders(en[key]), key


# ---------------------------------------------------------------- 它连着外面的什么
def test_the_page_ends_with_what_it_connects_to_right_now(make_page, full_home):
    # 应用交来的是「名字、开没开、它碰你什么的几个名字」。名字每次都现问现给：换了语言也跟着换
    titles = {permission.id: permission.title for permission in PERMISSIONS}
    rows = [("Git 同伴", True, (PERM_FILES,)), ("天气", False, (PERM_NETWORK, PERM_LOCATION))]

    def connections():
        return [(name, is_on, [titles[pid]() for pid in perms]) for name, is_on, perms in rows]

    first = [
        "Git 同伴：开着。它能读你指定的文件。",
        "天气：关着。打开的话，它能联网、知道你的大致位置。",
    ]
    page, _calls, _opened = make_page(full_home, connections=connections)
    # 开着的写它能碰什么；关着的也写——打开一个之前，先看的就是这一句
    assert page.connections() == tuple(first)
    sections = [label.text() for label in page.findChildren(QLabel, "sect")]
    assert sections[-2:] == ["关于 AI 和联网", "它连着外面的什么"]  # 排在最后一节
    assert "不存盘，也不导出。" in "".join(_labels(page))
    assert len(page.findChildren(QPushButton)) == len(DELETABLE) + 4  # 这一节没有按钮

    # 每次露面、每次盘点都现问：开关变了、名单空了、语言换了，都跟着变
    del rows[:]
    page.show()
    assert page.connections() == ("现在还没有能连的东西。",)
    rows.extend([("天气", True, (PERM_NETWORK, PERM_SYSTEM)), ("节拍器", False, ())])
    page.refresh()
    assert page.connections() == (
        "天气：开着。它能联网、问系统要信息。",
        "节拍器：关着。它不碰你的东西。",
    )
    page.hide()
    rows[:] = [("Git 同伴", True, (PERM_FILES,)), ("天气", False, (PERM_NETWORK, PERM_LOCATION))]
    i18n.set_language(i18n.EN)
    page.retranslate()
    assert page.connections() == (
        "Git 同伴: on. It can read files you pick.",
        "天气: off. If you turn it on, it can go online, know your rough location.",
    )


def test_a_page_nobody_asked_about_integrations_has_no_such_section(make_page, full_home):
    page, _calls, _opened = make_page(full_home)
    assert page.connections() == ()
    assert "它连着外面的什么" not in _labels(page)


def test_not_being_able_to_ask_is_shown_as_nothing_to_connect(make_page, full_home, caplog):
    def broken():
        raise RuntimeError("问不出来")

    page, _calls, _opened = make_page(full_home, connections=broken)
    assert page.connections() == ("现在还没有能连的东西。",)
    assert "问不到集成此刻的样子" in caplog.text
