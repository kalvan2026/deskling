"""回忆相册：条目从存档里聚合（不另起记录）；里程碑用快照固化，不跟着数据源漂；
删掉的不再出现；存档的 album 段能原样往返。窗口那头：空相册只平静地说一句。"""

import time
from datetime import date

from PySide6.QtWidgets import QPushButton

from deskling.behavior.album import AlbumEntry, AlbumShelf, collect, refresh
from deskling.behavior.collection import ITEMS
from deskling.behavior.story import Beat, Step, Story
from deskling.behavior.story import Item as StoryItem
from deskling.state import PetState, StateStore
from deskling.ui import album as album_ui
from deskling.ui.album import AlbumDialog, format_day

TRINKET = ITEMS[0].id  # 叼回来的东西用真实名单里的第一样
TS = time.mktime((2026, 3, 5, 12, 0, 0, 0, 0, -1))  # 本地 2026-03-05 中午：记忆条目的日子

MEDAL = StoryItem(id="medal", emoji="🏅", label_zh="小奖章", label_en="Medal")
STORIES = (
    Story(
        id="c1",
        title="一章",
        beats=(Beat(id="b1", title="一段", steps=(Step(do="idle", give="medal"),)),),
        items={"medal": MEDAL},
    ),
)
NAMES = {"lantern": ("元宵节", "Lantern Festival")}


def a_state():
    """一份带着全部原料的存档：领养、六个第一次、叼回的、记住的、纪念物、节日。"""
    return PetState(
        adopted_at="2026-01-01T09:00:00",
        stats={
            "days": {
                "2026-01-02": {"seconds": 600.0, "pats": 1},
                "2026-01-05": {"pats": 2, "chats": 1, "pomodoros": 1},
                "2026-02-20": {"night": 3600.0, "feeds": 1},
            }
        },
        collection={"items": {TRINKET: "2026-02-01T10:00:00"}},
        memory={
            "items": [
                {"id": "m1", "kind": "preference", "content": "喜欢下雨的声音", "created_at": TS}
            ]
        },
        story={"items": ["medal"], "seen_at": {"b1": "2026-03-08T10:00:00"}},
        festivals={"greeted": {"lantern": "2026-02-15"}},
    )


def ids_of(entries):
    return [e.id for e in entries]


# ------------------------------------------------------------ 聚合


def test_every_kind_of_memory_is_on_the_line():
    entries = collect(a_state(), stories=STORIES, festival_names=NAMES)
    found = ids_of(entries)
    for expected in (
        "adopt",
        "first:seconds",
        "first:pats",
        "first:chats",
        "first:pomodoros",
        "first:night",
        "first:feeds",
        f"trinket:{TRINKET}",
        "memory:m1",
        "story-item:medal",
        "fest:lantern",
    ):
        assert expected in found, f"时间线上缺 {expected}"
    assert found[0] == "adopt"  # 从相识那天开始
    adopt = entries[found.index("adopt")]
    assert adopt.day == "2026-01-01" and adopt.icon == "🐾"
    medal = entries[found.index("story-item:medal")]
    assert medal.day == "2026-03-08" and medal.title == "小奖章"


def test_firsts_take_the_earliest_day():
    state = a_state()
    state.stats["days"]["2025-12-31"] = {"pats": 1}  # 更早的那天也摸过
    entries = {e.id: e for e in collect(state)}
    assert entries["first:pats"].day == "2025-12-31"


def test_days_read_both_dict_and_object_forms():
    from deskling.behavior.stats import DayStat

    state = a_state()
    # 存档里是 dict（上面已覆盖）；这里换回运行时的 DayStat 对象，一样认
    state.stats["days"] = {"2026-01-02": DayStat(pats=1)}
    entries = {e.id: e for e in collect(state)}
    assert entries["first:pats"].day == "2026-01-02"


def test_story_item_needs_its_table():
    state = a_state()
    assert "story-item:medal" not in ids_of(collect(state))  # 没给表，不编日子也不空挂
    state.story["seen_at"] = {}  # 表在，可反查不到是哪一段送的
    entry = next(e for e in collect(state, stories=STORIES) if e.id == "story-item:medal")
    assert entry.day == ""  # 那就排到最后，不占一个假日期


def test_festival_names_fall_back_to_id():
    state = a_state()
    unnamed = next(e for e in collect(state) if e.id == "fest:lantern")
    assert unnamed.title == "一起过的lantern"
    named = next(e for e in collect(state, festival_names=NAMES) if e.id == "fest:lantern")
    assert named.title == "一起过的元宵节"


def test_memory_kinds_get_icons_and_details():
    state = a_state()
    state.memory = {
        "items": [
            {"id": "n", "kind": "name", "content": "小陈", "created_at": TS},
            {"id": "p", "kind": "preference", "content": "热可可", "created_at": TS},
            {"id": "t", "kind": "todo", "content": "周三交稿", "created_at": TS},
            {"id": "f", "kind": "fact", "content": "养了仙人掌", "created_at": TS},
        ]
    }
    found = {e.id: e for e in collect(state)}
    assert found["memory:n"].icon == "👤" and found["memory:n"].detail == "它记住了你的名字"
    assert found["memory:p"].icon == "⭐" and found["memory:p"].detail == "你说过喜欢的事"
    assert found["memory:t"].icon == "📌" and found["memory:t"].detail == "你叮嘱过的事"
    assert found["memory:f"].icon == "📝" and found["memory:f"].detail == "你告诉它的事"


def test_undated_entries_sort_last():
    state = a_state()
    state.memory["items"].append(
        {"id": "m9", "kind": "fact", "content": "没记下时间", "created_at": 0}
    )
    entries = collect(state)
    assert entries[-1].id == "memory:m9" and entries[-1].day == ""


def test_english_titles():
    entries = {e.id: e for e in collect(a_state(), stories=STORIES, lang="en")}
    assert entries["adopt"].title == "It arrived on your screen"
    assert entries["first:pats"].title == "First pat"
    assert entries["fest:lantern"].title == "lantern"  # 没给名字表就用 id
    named = {e.id: e for e in collect(a_state(), festival_names=NAMES, lang="en")}
    assert named["fest:lantern"].title == "Lantern Festival"


# ------------------------------------------------------------ 相册自己的那份：删除与快照


def test_hide_marks_and_roundtrips():
    shelf = AlbumShelf()
    assert shelf.hide("adopt") is True
    assert shelf.hide("adopt") is False  # 删过的再删一次，什么都不发生
    again = AlbumShelf.from_dict(shelf.to_dict())
    assert again.hidden == ["adopt"]


def test_bad_snapshot_entries_are_dropped():
    shelf = AlbumShelf.from_dict(
        {
            "snapshot": {
                "adopt": {"id": "adopt", "day": "2026-01-01", "title": "它来到你的屏幕"},
                "x": {"id": "", "title": "没有 id 的不要"},
            }
        }
    )
    assert list(shelf.snapshot) == ["adopt"]


def test_milestones_survive_when_their_source_drifts():
    state = a_state()
    _, shelf = refresh(state, stories=STORIES, festival_names=NAMES)
    state.album = shelf.to_dict()
    # 数据源漂走：陪伴统计只留几百天、节日问候一年一覆盖，其余的在别处被删掉
    state.stats = {}
    state.festivals = {}
    state.collection = {}
    state.story = {}
    state.memory = {}
    shown = {e.id: e for e in refresh(state, stories=STORIES, festival_names=NAMES)[0]}
    assert shown["adopt"].day == "2026-01-01"
    assert shown["first:night"].day == "2026-02-20"
    assert shown["fest:lantern"].day == "2026-02-15"
    for gone in (f"trinket:{TRINKET}", "memory:m1", "story-item:medal"):
        assert gone not in shown  # 跟着数据源走的：源头没了条目就消失


def test_snapshot_wins_over_a_moved_day():
    state = a_state()
    _, shelf = refresh(state)
    state.album = shelf.to_dict()
    state.stats["days"]["2026-01-02"] = {"seconds": 60.0}  # 秒数被裁小了，日子还在
    state.stats["days"]["2026-04-01"] = {"seconds": 1.0}
    shown = {e.id: e for e in refresh(state)[0]}
    assert shown["first:seconds"].day == "2026-01-02"  # 第一次是哪天就是哪天，不跟着挪


def test_hidden_entries_do_not_come_back():
    state = a_state()
    _, shelf = refresh(state)
    shelf.hide("adopt")
    state.album = shelf.to_dict()
    assert "adopt" not in ids_of(refresh(state)[0])


def test_refresh_is_stable_when_nothing_changed():
    state = a_state()
    first_entries, first_shelf = refresh(state, stories=STORIES, festival_names=NAMES)
    state.album = first_shelf.to_dict()
    entries, shelf = refresh(state, stories=STORIES, festival_names=NAMES)
    assert shelf.to_dict() == first_shelf.to_dict()
    assert ids_of(entries) == ids_of(first_entries)


# ------------------------------------------------------------ 存档往返


def test_album_section_roundtrips_through_the_save(tmp_path):
    store = StateStore(tmp_path / "pet.json")
    state = PetState(adopted_at="2026-01-01T09:00:00")
    _, shelf = refresh(state)
    shelf.hide("adopt")
    state.album = shelf.to_dict()
    store.save(state)
    loaded = store.load()
    assert loaded.album == state.album


# ------------------------------------------------------------ 窗口


def test_format_day_names_this_year_and_the_past(monkeypatch):
    monkeypatch.setattr(album_ui, "_today", lambda: date(2026, 3, 8))
    assert format_day("2026-03-05") == "3月5日"
    assert format_day("2025-03-05") == "2025年3月5日"
    assert format_day("写坏了") == ""
    assert format_day("") == ""


def test_an_empty_album_says_one_calm_line(qtbot):
    dialog = AlbumDialog()
    qtbot.addWidget(dialog)
    assert dialog.rows() == ()
    assert dialog._intro.text() == "还没有故事进来。不急。"
    assert dialog._title.text() == "回忆相册"
    dialog.close()


def test_rows_carry_titles_and_the_remove_button(qtbot, monkeypatch):
    monkeypatch.setattr(album_ui, "_today", lambda: date(2026, 3, 8))
    removed = []
    dialog = AlbumDialog("皮皮", on_remove=removed.append)
    qtbot.addWidget(dialog)
    dialog.set_entries(
        [
            AlbumEntry(id="adopt", day="2026-01-01", icon="🐾", title="它来到你的屏幕"),
            AlbumEntry(id="memory:m1", day="2026-03-05", icon="⭐", title="喜欢下雨的声音"),
        ]
    )
    assert dialog._title.text() == "皮皮的回忆相册"
    rows = dialog.rows()
    assert len(rows) == 2
    # 从后往前插：先给的是最早的那条，摆在最上面
    assert rows[0].entry_id() == "adopt"
    assert "它来到你的屏幕" in rows[0].text()
    assert "1月1日" in rows[0].text()
    (button,) = rows[0].findChildren(QPushButton)
    assert button.text() == "删掉"
    button.click()
    assert removed == ["adopt"]
    dialog.close()
