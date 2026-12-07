"""养成系统 v1：羁绊等级、每日上限、只增不减、旧存档兼容、模拟校准。"""

from __future__ import annotations

from deskling.behavior.bond import LEVELS, BondTracker, level_for, simulate_days
from deskling.state.store import StateStore


def test_bond_never_decays_after_week_away():
    t = BondTracker()
    day1 = 1796342400.0
    t.award("pat", day1, units=5)
    pts = t.points
    assert pts == 10
    # 一周后回来，点数没有任何下降
    day8 = day1 + 7 * 86400.0
    t.tick_accompany(0.0, day8, active=False)
    assert t.points == pts


def test_bond_daily_cap_prevents_spam():
    t = BondTracker()
    now = 1796342400.0
    for _ in range(100):
        t.award("pat", now)
    assert t.points == 40
    assert t.level.level == 1

    # 次日上限重置
    t.award("pat", now + 86400.0)
    assert t.points == 42


def test_bond_simulation_curve_matches_milestones():
    # 每天 4 小时陪伴（每 48 秒 1 点 = 300 点/天）
    curve = simulate_days(100, hours_per_day=4.0)
    assert curve[2][1] == 2
    assert curve[7][1] == 3
    assert curve[25][1] == 4
    assert curve[60][1] == 5
    assert curve[100][1] == 6
    assert level_for(30000).name_zh == "家人"
    assert len(LEVELS) == 6


def test_bond_address_changes_with_level():
    lv1 = level_for(0)
    lv4 = level_for(7500)
    lv6 = level_for(30000)
    assert lv1.address("zh") != lv4.address("zh")
    assert lv4.address("zh") != lv6.address("zh")


def test_old_save_without_bond_loads_cleanly(tmp_path):
    path = tmp_path / "pet.json"
    path.write_text(
        '{"schema_version": 2, "pet": {"character": "cat", "variant": "m"}, "sound": {"muted": false}}',
        encoding="utf-8",
    )
    store = StateStore(path)
    state = store.load()
    assert state.character == "cat"
    assert state.bond == {}
    tracker = BondTracker.from_dict(state.bond)
    assert tracker.points == 0
    assert tracker.level.level == 1

    # 写入后原子保存并可读回
    tracker.award("pat", 1796342400.0)
    state.bond = tracker.to_dict()
    assert store.save(state, now=1796342400.0)
    reloaded = store.load()
    assert BondTracker.from_dict(reloaded.bond).points == 2
