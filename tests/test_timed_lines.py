"""台词分时段：早安、午后、傍晚、深夜、周一、周五、周末，假时钟测试。"""

from __future__ import annotations

import time

from deskling.behavior.lines import (
    LineBook,
    active_time_tags,
    filter_lines_for_time,
    shared_lines,
)
from deskling.characters import get as get_character


def _mktime(year: int, month: int, day: int, hour: int, minute: int = 0) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


def test_time_tags_for_each_period():
    assert "morning" in active_time_tags(_mktime(2026, 12, 7, 8))
    assert "monday" in active_time_tags(_mktime(2026, 12, 7, 8))
    assert "afternoon" in active_time_tags(_mktime(2026, 12, 8, 15))
    assert "evening" in active_time_tags(_mktime(2026, 12, 8, 20))
    assert "late_night" in active_time_tags(_mktime(2026, 12, 8, 3))

    friday_tags = active_time_tags(_mktime(2026, 12, 11, 16))
    assert "friday" in friday_tags and "afternoon" in friday_tags

    weekend_tags = active_time_tags(_mktime(2026, 12, 12, 10))
    assert "weekend" in weekend_tags and "morning" in weekend_tags


def test_late_night_never_says_good_morning():
    t_3am = _mktime(2026, 12, 8, 3, 0)
    tags = active_time_tags(t_3am)
    lines = shared_lines("zh").timed_lines(tags)
    assert lines
    assert all("早安" not in line for line in lines)


def test_tagged_and_untagged_lines_backward_compatible(tmp_path):
    lines_dir = tmp_path / "lines"
    lines_dir.mkdir()
    (lines_dir / "cat.txt").write_text(
        "普通台词一直说\n[morning] 早安喵\n[late_night] 深夜喵\n",
        encoding="utf-8",
    )
    book = LineBook(lines_dir)
    cat = get_character("cat")

    morning_pool = book.idle_lines(cat, now=_mktime(2026, 12, 8, 8))
    assert "普通台词一直说" in morning_pool
    assert "早安喵" in morning_pool
    assert "深夜喵" not in morning_pool

    night_pool = book.idle_lines(cat, now=_mktime(2026, 12, 8, 2))
    assert "普通台词一直说" in night_pool
    assert "深夜喵" in night_pool
    assert "早安喵" not in night_pool


def test_shared_timed_lines_under_14_chars():
    for tag, lines in shared_lines("zh").timed.items():
        for line in lines:
            assert len(line) <= 14, f"{tag} 台词超长: {line}"


def test_filter_lines_preserves_plain_lines():
    raw = ["纯文本一", "纯文本二", "[friday] 周五快乐"]
    res = filter_lines_for_time(raw, active_time_tags(_mktime(2026, 12, 8, 10)))
    assert res == ["纯文本一", "纯文本二"]
