#!/usr/bin/env python3
"""羁绊曲线：把「每天陪着四小时、不互动」这条线打出来，核对各级到达的日子。

    python scripts/bond_sim.py

behavior/bond.py 的文档串说：每 48 秒 1 点，四小时正好 300 点，所以第 2、7、25、
60、100 天刚好踩在各级的门槛上。这个脚本用真正的 BondTracker 一秒一秒地记，
列出每天收工时的累计点数和等级，再逐级核对那五个日子。全部对上退出码 0；
对不上就指出差在哪，退出码 1——这时该改的是门槛或者那句文档串，不是这个脚本。

纯计算：不读存档，不联网，不需要窗口。
"""

import sys
from pathlib import Path
from typing import Dict, Tuple

# Windows 控制台默认 ANSI 代码页，打不出中文；stdout 是管道时也一样。切成 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling.behavior.bond import ACCOMPANY_POINT_SEC, LEVELS, BondTracker  # noqa: E402

DAYS = 100  # 模拟多少天
HOURS_PER_DAY = 4.0
TICK_SEC = 1.0  # 程序里也是一秒记一次陪伴时间
BASE = 1796342400.0  # 2026-12-04 00:00:00 UTC。只是个起点，用来区分「今天」
# 文档串里的说法：等级 -> 第几天到达
EXPECTED_DAYS = {2: 2, 3: 7, 4: 25, 5: 60, 6: 100}

Curve = Dict[int, Tuple[int, int]]


def simulate(days: int) -> Curve:
    """一天一天记下去，返回 {第几天: (收工时的累计点数, 等级)}。"""
    tracker = BondTracker()
    curve: Curve = {}
    ticks_per_day = int(round(HOURS_PER_DAY * 3600.0 / TICK_SEC))
    for day in range(1, days + 1):
        start = BASE + (day - 1) * 86400.0
        for tick in range(ticks_per_day):
            tracker.tick_accompany(TICK_SEC, start + tick * TICK_SEC)
        curve[day] = (tracker.points, tracker.level.level)
    return curve


def level_name(level: int) -> str:
    """某一级的中文名。"""
    for target in LEVELS:
        if target.level == level:
            return target.name_zh
    return "?"


def threshold_of(level: int) -> int:
    """某一级的门槛（累计点数）。"""
    for target in LEVELS:
        if target.level == level:
            return target.threshold
    return -1


def first_day_of_each_level(curve: Curve) -> Dict[int, int]:
    """每一级是第几天到的：{等级: 第几天}。没到的等级不在表里。"""
    first: Dict[int, int] = {}
    for day in sorted(curve):
        level = curve[day][1]
        if level not in first:
            first[level] = day
    return first


def print_curve(curve: Curve) -> None:
    per_day = round(HOURS_PER_DAY * 3600.0 / ACCOMPANY_POINT_SEC)
    print(f"羁绊曲线：每天陪着 {HOURS_PER_DAY:g} 小时，不互动。")
    print(
        f"每 {ACCOMPANY_POINT_SEC:g} 秒 1 点，一天 {per_day} 点；「第一次」的一次性奖励不算在内。"
    )
    print()
    print("每天收工时的累计点数（第一天就从「初遇」算起）：")
    previous = None
    for day in sorted(curve):
        points, level = curve[day]
        name = level_name(level)
        mark = ""
        if previous is not None and level != previous:
            mark = f"  <- 第 {day} 天升到「{name}」（门槛 {threshold_of(level)} 点）"
        print(f"  第 {day:>3} 天  {points:>6} 点  {name}{mark}")
        previous = level


def check(curve: Curve) -> bool:
    """逐级核对文档串里的那五个日子。返回是不是全对上了。"""
    reached = first_day_of_each_level(curve)
    days = "、".join(str(day) for day in EXPECTED_DAYS.values())
    print()
    print(f"核对：文档串说第 {days} 天刚好踩在各级的门槛上。")
    ok = True
    for level in sorted(EXPECTED_DAYS):
        want_day = EXPECTED_DAYS[level]
        name = level_name(level)
        threshold = threshold_of(level)
        actual_day = reached.get(level)
        points = curve[want_day][0] if want_day in curve else None
        if actual_day == want_day and points == threshold:
            print(f"  「{name}」  门槛 {threshold:>6} 点  第 {want_day:>3} 天到达，正好踩线  对上")
            continue
        ok = False
        if actual_day is None:
            last_day = max(curve)
            print(
                f"  「{name}」  门槛 {threshold:>6} 点  "
                f"第 {last_day} 天收工才 {curve[last_day][0]} 点，还没到  对不上"
            )
        elif points != threshold:
            print(
                f"  「{name}」  门槛 {threshold:>6} 点  "
                f"第 {want_day} 天收工是 {points} 点，没有踩线  对不上"
            )
        else:
            print(
                f"  「{name}」  门槛 {threshold:>6} 点  "
                f"文档说第 {want_day} 天到，实际第 {actual_day} 天就到了  对不上"
            )
    return ok


def main() -> int:
    curve = simulate(DAYS)
    print_curve(curve)
    ok = check(curve)
    print()
    if ok:
        print("结论：五个日子都踩在门槛上，和 behavior/bond.py 的文档串一致。")
        return 0
    print("结论：对不上。看是门槛改了还是文档串过时了，改其中一样，再跑一遍。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
