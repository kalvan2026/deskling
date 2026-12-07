"""主人状态感知 v1：只用空闲秒数识别四种状态，隐私红线（不导入窗口/按键模块）。"""

from __future__ import annotations

import ast
import time
from pathlib import Path

from deskling.behavior.signals import (
    STATE_ACTIVE,
    STATE_AWAY,
    STATE_FOCUSING,
    STATE_UNKNOWN,
    OwnerSignals,
)


def _mktime(year: int, month: int, day: int, hour: int, minute: int = 0) -> float:
    return time.mktime((year, month, day, hour, minute, 0, 0, 0, -1))


def test_signals_detects_four_states():
    sig = OwnerSignals(away_sec=300.0)
    t = _mktime(2026, 12, 8, 14, 0)

    # 1. 刚启动，少量在场样本 → active
    ctx = sig.update(t, 1.0)
    assert ctx is not None and ctx.state == STATE_ACTIVE and ctx.slot == "afternoon"

    # 2. 连续输入超过 10 秒 → focusing
    got_focus = False
    for i in range(1, 15):
        c = sig.update(t + i, 0.5)
        if c is not None and c.state == STATE_FOCUSING:
            got_focus = True
    assert got_focus

    # 3. 长时间离开 → away
    c_away = sig.update(t + 20, 350.0)
    assert c_away is not None and c_away.state == STATE_AWAY

    # 4. 深夜识别
    t_night = _mktime(2026, 12, 8, 23, 30)
    c_night = sig.update(t_night, 1.0)
    assert c_night is not None and c_night.late_night is True and c_night.slot == "late_night"

    # 5. 连续精确 0.0 超过 12 秒 → unknown（系统读不到空闲）
    sig2 = OwnerSignals()
    got_unknown = False
    for i in range(15):
        c = sig2.update(t + i, 0.0)
        if c is not None and c.state == STATE_UNKNOWN:
            got_unknown = True
    assert got_unknown


def test_signals_privacy_imports_only_pure_modules():
    """隐私红线：signals.py 不能导入任何读取按键、窗口或网络的模块。"""
    src = Path("src/deskling/behavior/signals.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    allowed = {
        "__future__",
        "time",
        "collections",
        "dataclasses",
        "typing",
        "deskling.behavior.lines",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name in allowed, alias.name
        elif isinstance(node, ast.ImportFrom):
            assert node.module in allowed, node.module
