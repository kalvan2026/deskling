"""陪伴统计 + 年度陪伴卡：跨年零点触发一次且只一次、导出本地 PNG。"""

from __future__ import annotations

import time

from deskling.behavior.stats import CompanionStats
from deskling.ui.companion_card import save_companion_card


def _mktime(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


def test_new_year_card_triggers_once_and_only_once():
    st = CompanionStats()
    # 12-31 23:59 不触发
    assert not st.should_show_new_year_card(_mktime(2026, 12, 31, 23, 59))
    # 01-01 00:00 触发第一次
    t_ny = _mktime(2027, 1, 1, 0, 0)
    assert st.should_show_new_year_card(t_ny)
    # 同一天再次检查不再触发
    assert not st.should_show_new_year_card(_mktime(2027, 1, 1, 9, 0))
    # 序列化恢复后仍然不会重复触发
    restored = CompanionStats.from_dict(st.to_dict())
    assert not restored.should_show_new_year_card(_mktime(2027, 1, 1, 12, 0))


def test_stats_accumulate_and_export_png(qtbot, tmp_path):
    st = CompanionStats()
    t1 = _mktime(2026, 12, 24, 10, 0)
    st.record_accompany(3600.0, t1, active=True)
    st.record_pat(t1)
    st.record_chat(t1)
    assert st.hours() == 1.0
    assert st.days_together() == 1
    assert st.interactions() == 2

    out = tmp_path / "card.png"
    assert save_companion_card(out, "奶油猫", st, year="2026")
    assert out.is_file() and out.stat().st_size > 100
