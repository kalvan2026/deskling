"""它叼回来的小东西。"""

import random
import time

from deskling.behavior.collection import BY_ID, ITEMS, Collection, describe, find_trinket


def test_twelve_distinct_trinkets_with_names_and_notes():
    assert len(ITEMS) == 12
    assert len(BY_ID) == len(ITEMS)
    for item in ITEMS:
        assert item.emoji and item.zh and item.en
        assert item.note_zh and item.note_en
        assert item.name("zh") == item.zh and item.name("en") == item.en
        assert item.note("en") == item.note_en
        assert item.id == find_trinket(item.id).id
    assert find_trinket("nope") is None


def test_picks_only_what_is_missing_then_stops():
    c = Collection()
    rng = random.Random(3)
    seen = set()
    for _ in range(len(ITEMS)):
        assert c.full is False
        item = c.pick(rng)
        assert item is not None and item.id not in seen
        seen.add(item.id)
        assert c.add(item.id, 1_000_000.0) is True
    assert c.full and c.missing() == ()
    assert c.pick(rng) is None
    # 重复的不记两次，不认识的不要
    assert c.add(ITEMS[0].id, 1_000_001.0) is False
    assert c.add("nope", 1_000_001.0) is False
    assert c.count == len(ITEMS)
    assert c.items[ITEMS[0].id] == time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(1_000_000))


def test_trinkets_come_back_in_the_order_it_found_them():
    c = Collection()
    for item in (ITEMS[5], ITEMS[1], ITEMS[9]):
        c.add(item.id, 1_000_000.0)
    assert [t.id for t in c.trinkets()] == [ITEMS[5].id, ITEMS[1].id, ITEMS[9].id]
    assert describe(c.count, "zh") == "这些都是它叼回来给你的。没有进度，也不着急。"
    assert "No checklist" in describe(c.count, "en")


def test_round_trip_and_bad_data():
    c = Collection()
    c.add("bug", 1_000_000.0)
    data = c.to_dict()
    assert data == {"items": {"bug": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(1_000_000))}}
    assert Collection.from_dict(data).items == c.items
    assert Collection().to_dict() == {}
    # 坏数据：不是映射、条目不认识、时间不是字符串，都丢掉而不是报错
    assert Collection.from_dict(None).items == {}
    assert Collection.from_dict(
        {"items": {"bug": 12, "ghost": "x", "leaf": "2026-01-01"}}
    ).items == {"leaf": "2026-01-01"}
    assert Collection.from_dict({"bug": "2026-01-01"}).items == {"bug": "2026-01-01"}
