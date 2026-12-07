"""心情系统 v1：六种心情、委屈两分钟自动恢复且摸一下就好、动作与台词差别、存档兼容。"""

from __future__ import annotations

from deskling.behavior.lines import shared_lines
from deskling.behavior.mood import MOODS, SULK_MAX_SEC, WALK_SPEED_SCALE, MoodTracker
from deskling.state.store import PetState, StateStore


def test_sulking_recovers_in_2_minutes_and_leaves_no_record():
    m = MoodTracker()
    t0 = 1000.0
    m.on_fall_land(t0)
    assert m.current(t0) == "sulking"
    assert m.to_dict(t0)["name"] == "calm"  # 不留负面记录

    # 2 分钟后自动恢复
    assert m.current(t0 + SULK_MAX_SEC) == "calm"


def test_sulking_healed_immediately_by_pat():
    m = MoodTracker()
    m.on_fall_land(1000.0)
    assert m.current(1005.0) == "sulking"
    m.on_pat(1006.0)
    assert m.current(1006.0) == "happy"


def test_every_mood_has_two_lines_and_speed_scale():
    zh = shared_lines("zh").mood
    en = shared_lines("en").mood
    for mood in MOODS:
        assert len(zh[mood]) >= 2
        assert len(en[mood]) >= 2
        assert mood in WALK_SPEED_SCALE
        for line in zh[mood]:
            assert len(line) <= 14


def test_mood_save_and_old_save_compatibility(tmp_path):
    store = StateStore(tmp_path / "pet.json")
    st = PetState.from_dict({"pet": {"character": "cat", "variant": "f"}})
    assert MoodTracker.from_dict(st.mood).name == "calm"

    m = MoodTracker()
    m.set("happy", 9_999_999_999.0, duration=300.0)
    st.mood = m.to_dict(9_999_999_999.0)
    assert store.save(st, now=1000.0)
    reloaded = store.load()
    assert MoodTracker.from_dict(reloaded.mood).name == "happy"
