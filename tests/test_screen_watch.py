"""锁屏、息屏的看护（ui/screen_watch.py）：什么时候问、什么时候报、不在了多久怎么算。"""

import pytest

from deskling.ui.screen_watch import DEFAULT_INTERVAL, ScreenWatch


class Probe:
    """假的「屏幕锁了没」。``answer`` 是 True / False，或者一个要抛的异常。"""

    def __init__(self, answer=False):
        self.answer = answer
        self.calls = 0

    def __call__(self):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def run_a_bit(watch, probe, start, beats, *, step=0.1):
    """主循环照常跑 ``beats`` 拍（每拍 step 秒），返回最后一拍的时刻。"""
    now = start
    for _ in range(beats):
        now += step
        watch.beat(now)
        watch.check(now)
    return now


def test_default_interval_is_a_few_seconds_and_never_below_half_a_second():
    assert DEFAULT_INTERVAL == 3.0
    assert ScreenWatch(Probe(), interval=0.01).interval == 0.5


def test_asks_right_away_then_only_once_per_interval():
    probe = Probe(False)
    watch = ScreenWatch(probe, interval=3.0)
    assert watch.check(100.0) is None  # 第一次立刻问，没锁就什么也不报
    assert not watch.locked
    assert watch.check(101.9) is None  # 还没到间隔：不问
    assert watch.check(102.9) is None
    assert probe.calls == 1
    assert watch.check(103.0) is None
    assert probe.calls == 2


def test_lock_and_unlock_are_each_reported_exactly_once():
    probe = Probe(False)
    watch = ScreenWatch(probe, interval=3.0)
    watch.check(10.0)
    probe.answer = True
    assert watch.check(13.0) is True  # 刚锁上
    assert watch.locked
    assert watch.check(16.0) is None  # 一直锁着：不再报
    assert watch.check(19.0) is None
    assert watch.locked
    probe.answer = False
    assert watch.check(22.0) is False  # 刚回来
    assert not watch.locked
    assert watch.check(25.0) is None


def test_away_time_is_measured_from_the_estimated_lock_moment():
    probe = Probe(False)
    watch = ScreenWatch(probe, interval=3.0)
    assert watch.away_sec(50.0) == 0.0  # 从来没锁过
    watch.check(10.0)
    probe.answer = True
    watch.check(13.0)
    # 锁上的时刻按「发现的时候往前让一个间隔」估：不把刚锁上那几秒算丢
    assert watch.away_sec(16.0) == pytest.approx(6.0)
    probe.answer = False
    watch.check(400.0)
    assert watch.away_sec(400.0) == pytest.approx(390.0)  # 回来之后还问得到这一趟的时长


def test_probe_failure_counts_as_a_bright_screen_and_never_freezes_the_pet():
    probe = Probe(False)
    watch = ScreenWatch(probe, interval=3.0)
    probe.answer = RuntimeError("这个系统上看不出来")
    assert watch.check(10.0) is None
    assert not watch.locked
    # 已经认为锁着，之后问不出来了：按「回来了」处理，不能把它一直冻着
    probe.answer = True
    watch.check(13.0)
    assert watch.locked
    probe.answer = OSError("醒了之后接口坏了")
    assert watch.check(16.0) is False
    assert not watch.locked


def test_a_sleep_that_ends_locked_counts_the_whole_night_as_away():
    probe = Probe(False)
    watch = ScreenWatch(probe, interval=3.0)
    now = run_a_bit(watch, probe, start=100.0, beats=5)  # 主循环照常跑到 100.5 秒
    # 电脑睡了两个小时，醒来是锁屏：醒来第一拍才发现
    now += 7200.0
    watch.beat(now)
    probe.answer = True
    assert watch.check(now) is True
    # 从「停下之前那一拍」再往后让一个间隔算起：差个几秒不要紧，整觉都在里面
    assert watch.away_sec(now) == pytest.approx(7200.0, abs=4.0)
    probe.answer = False
    assert watch.check(now + 30.0) is False
    assert watch.away_sec(now + 30.0) == pytest.approx(7230.0, abs=4.0)


def test_a_stall_that_ends_unlocked_is_not_held_against_a_later_lock():
    # 藏起来十分钟再显示（主循环停过一阵，但屏幕没锁）；之后才锁屏 5 分钟：只算 5 分钟
    probe = Probe(False)
    watch = ScreenWatch(probe, interval=3.0)
    now = run_a_bit(watch, probe, start=100.0, beats=5)
    now += 600.0
    watch.beat(now)
    assert watch.check(now) is None  # 那一停没锁屏：到此为止，不记着
    now = run_a_bit(watch, probe, start=now, beats=3000)  # 显示出来之后照常跑了 5 分钟
    probe.answer = True  # 这时候才锁屏
    now = run_a_bit(watch, probe, start=now, beats=40)  # 又过了 4 秒才发现锁上了
    assert watch.locked
    probe.answer = False
    assert watch.check(now + 300.0) is False
    # 整段 5 分钟都在，前面藏起来的那 10 分钟不算；估早的那几秒不要紧
    away = watch.away_sec(now + 300.0)
    assert 300.0 <= away <= 310.0


def test_first_ever_check_can_report_a_lock():
    probe = Probe(True)  # 开机自启，起来的时候屏幕就是锁着的
    watch = ScreenWatch(probe, interval=3.0)
    watch.beat(5.0)
    assert watch.check(5.0) is True
    assert watch.away_sec(5.0) == pytest.approx(0.0, abs=3.0)


def test_no_beats_yet_still_works():
    probe = Probe(True)
    watch = ScreenWatch(probe, interval=3.0)
    assert watch.check(1000.0) is True
    assert watch.away_sec(1000.0) == pytest.approx(0.0, abs=3.0)
