"""回应策略（behavior/respond.py）：什么时候该说、什么时候闭嘴。

只测纯逻辑：预算、去重、免打扰、作息、专注，以及「你回来了」怎么分档。
时间全部用固定时间戳，基准是 2027-01-13（周三）正午——白天、工作日、不过节。
"""

from __future__ import annotations

import time

import pytest

from deskling.behavior.lines import shared_lines
from deskling.behavior.respond import (
    BEDTIME_CARE_COOLDOWN,
    BUDGET_WINDOW_SEC,
    FOCUS_GREET_COOLDOWN,
    FOCUS_GREET_MIN_SEC,
    KIND_AUTO,
    KIND_EVENT,
    KIND_REACT,
    KIND_TIMER,
    KIND_USER,
    ResponseConfig,
    ResponsePolicy,
    classify_return,
    in_time_window,
    return_summary_key,
)
from deskling.core.config import config_from_dict


def at(year, month, day, hour, minute=0, second=0):
    """本地时间的某个时刻。"""
    return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))


NOON = at(2027, 1, 13, 12)  # 周三正午
ALL_KINDS = (KIND_USER, KIND_REACT, KIND_EVENT, KIND_TIMER, KIND_AUTO)
CARE = shared_lines("zh").care  # 共用的那几句关心的话


# ---------------------------------------------------------------- 每小时的额度
class TestHourlyBudget:
    def test_default_budget_is_two_auto_lines_an_hour(self):
        policy = ResponsePolicy()
        assert policy.config.hourly_budget == 2, "默认每小时两句"
        for i in range(2):
            assert policy.allows(KIND_AUTO, NOON).allow, f"第 {i + 1} 句主动台词应该说得出口"
            policy.note_spoken(f"第{i}句", KIND_AUTO, NOON + i)
        blocked = policy.allows(KIND_AUTO, NOON + 2)
        assert not blocked.allow, "说了两句之后，主动台词应该被挡住"
        assert blocked.reason == "hourly_budget", f"期望原因是额度用完，实际 {blocked.reason}"
        assert policy.budget_left(NOON + 2) == 0

    def test_other_kinds_do_not_use_the_budget(self):
        policy = ResponsePolicy()
        for i in range(2):
            policy.note_spoken(f"第{i}句", KIND_AUTO, NOON)
        for kind in (KIND_USER, KIND_REACT, KIND_EVENT, KIND_TIMER):
            assert policy.allows(kind, NOON).allow, f"额度用完不该影响 {kind}"
        for i in range(5):
            policy.note_spoken(f"回礼{i}", KIND_REACT, NOON)
        assert policy.budget_left(NOON) == 0, "摸头、剧情这些话不占额度"

    def test_budget_comes_back_as_the_hour_rolls_forward(self):
        policy = ResponsePolicy()
        policy.note_spoken("一", KIND_AUTO, NOON)
        policy.note_spoken("二", KIND_AUTO, NOON + 600)
        assert not policy.allows(KIND_AUTO, NOON + 3000).allow, "50 分钟时第一句还在窗口里"
        assert policy.allows(KIND_AUTO, NOON + BUDGET_WINDOW_SEC + 1).allow, (
            f"第一句说过 {int(BUDGET_WINDOW_SEC) + 1} 秒之后应该空出一个名额"
        )
        assert policy.budget_left(NOON + BUDGET_WINDOW_SEC + 1) == 1
        assert policy.budget_left(NOON + BUDGET_WINDOW_SEC + 601) == 2, "两句都过期了"

    def test_budget_can_be_set_to_another_number(self):
        policy = ResponsePolicy(ResponseConfig(hourly_budget=1))
        policy.note_spoken("一", KIND_AUTO, NOON)
        assert policy.allows(KIND_AUTO, NOON + 1).reason == "hourly_budget", "上限 1：一句就用完"

    def test_budget_zero_means_no_limit(self):
        """设置面板写着「0 表示不限」。"""
        cfg = config_from_dict({"behavior": {"hourly_line_budget": 0}}, env={})
        policy = ResponsePolicy(ResponseConfig.from_app(cfg))
        assert policy.config.hourly_budget == 0
        for i in range(6):
            assert policy.allows(KIND_AUTO, NOON + i).allow, (
                f"不限额度时第 {i + 1} 句也该说得出口，实际被 {policy.allows(KIND_AUTO, NOON + i).reason} 挡住"
            )
            policy.note_spoken(f"第{i}句", KIND_AUTO, NOON + i)


# ---------------------------------------------------------------- 同一句话一天只说一次
class TestDedup:
    POOL = ("午后阳光照到边角了", "下午容易犯困，我陪着")

    def test_a_line_is_only_said_once_a_day(self):
        policy = ResponsePolicy()
        assert policy.fresh(self.POOL, self.POOL[0], NOON) == self.POOL[0]
        assert not policy.seen_today(self.POOL[0], NOON), "还没说出口的不算说过"
        policy.note_spoken(self.POOL[0], KIND_AUTO, NOON)
        assert policy.seen_today(self.POOL[0], NOON), "说过的那句要记住"
        assert policy.fresh(self.POOL, self.POOL[0], NOON + 1) == self.POOL[1], (
            "又抽到说过的那句：应该换成另一句"
        )
        policy.note_spoken(self.POOL[1], KIND_AUTO, NOON + 1)
        assert policy.fresh(self.POOL, self.POOL[0], NOON + 2) is None, "都说过了就没得说"
        assert policy.fresh(self.POOL, None, NOON + 2) is None

    def test_seen_lines_start_over_the_next_day(self):
        policy = ResponsePolicy()
        for line in self.POOL:
            policy.note_spoken(line, KIND_AUTO, NOON)
        assert policy.fresh(self.POOL, self.POOL[0], NOON + 3600) is None
        next_noon = at(2027, 1, 14, 12)
        assert not policy.seen_today(self.POOL[0], next_noon), "过了零点，昨天说过的可以再说"
        assert policy.fresh(self.POOL, self.POOL[0], next_noon) == self.POOL[0]

    def test_only_auto_lines_are_remembered(self):
        policy = ResponsePolicy()
        policy.note_spoken("摸头那一句", KIND_REACT, NOON)
        policy.note_spoken("剧情那一句", KIND_EVENT, NOON)
        assert not policy.seen_today("摸头那一句", NOON)
        assert policy.budget_left(NOON) == 2

    def test_dedup_can_be_turned_off(self):
        policy = ResponsePolicy(ResponseConfig(dedup=False))
        policy.note_spoken(self.POOL[0], KIND_AUTO, NOON)
        assert policy.fresh(self.POOL, self.POOL[0], NOON + 1) == self.POOL[0], (
            "去重关掉后，同一句可以再说"
        )

    def test_today_said_lines_survive_a_save_and_load(self):
        policy = ResponsePolicy()
        policy.note_spoken(self.POOL[0], KIND_AUTO, NOON)
        saved = policy.to_dict()
        restored = ResponsePolicy()
        restored.load_dict(None)  # 老存档没有这一段
        assert restored.to_dict() == {"seen_day": "", "seen_lines": []}
        restored.load_dict(saved)
        assert restored.seen_today(self.POOL[0], NOON + 60)
        assert not restored.seen_today(self.POOL[0], at(2027, 1, 14, 12)), "隔天照常重新来"


# ---------------------------------------------------------------- 免打扰时段
class TestQuietHours:
    def _policy(self):
        return ResponsePolicy(ResponseConfig(quiet_start="22:00", quiet_end="07:00"))

    @pytest.mark.parametrize(
        "hour,minute,quiet",
        [
            (21, 59, False),
            (22, 0, True),
            (23, 30, True),
            (0, 0, True),
            (3, 0, True),
            (6, 59, True),
            (7, 0, False),
            (12, 0, False),
        ],
    )
    def test_window_can_cross_midnight(self, hour, minute, quiet):
        policy = self._policy()
        now = at(2027, 1, 14, hour, minute)
        assert policy.is_quiet_hours(now) is quiet, f"{hour:02d}:{minute:02d} 期望免打扰={quiet}"

    def test_window_inside_one_day(self):
        assert in_time_window(at(2027, 1, 13, 12, 30), "12:00", "13:00")
        assert not in_time_window(at(2027, 1, 13, 13, 0), "12:00", "13:00"), "结束那一刻就不算了"
        assert not in_time_window(at(2027, 1, 13, 11, 59), "12:00", "13:00")

    def test_nothing_goes_out_in_quiet_hours(self):
        policy = self._policy()
        now = at(2027, 1, 13, 23)
        for kind in (KIND_AUTO, KIND_EVENT, KIND_REACT):
            decision = policy.allows(kind, now)
            assert not decision.allow, f"免打扰时段 {kind} 不该冒泡"
            assert decision.reason == "quiet_hours"
        for kind in ALL_KINDS:
            assert not policy.allows_sound(kind, now), f"免打扰时段 {kind} 不该出声（和音量无关）"

    def test_what_you_asked_for_still_happens(self):
        policy = self._policy()
        now = at(2027, 1, 13, 23)
        assert policy.allows(KIND_USER, now).allow, "你找它说话，永远允许"
        assert policy.allows(KIND_TIMER, now).allow, "你自己定的番茄钟到点，一定提醒"

    def test_outside_the_window_everything_is_allowed(self):
        policy = self._policy()
        now = at(2027, 1, 13, 12)
        for kind in ALL_KINDS:
            assert policy.allows(kind, now).allow, kind
            assert policy.allows_sound(kind, now), kind

    def test_no_quiet_hours_when_not_set(self):
        assert not ResponsePolicy().is_quiet_hours(at(2027, 1, 13, 23))
        same = ResponsePolicy(ResponseConfig(quiet_start="12:00", quiet_end="12:00"))
        assert not same.is_quiet_hours(at(2027, 1, 13, 12, 30)), "起止相同等于没开"
        broken = ResponsePolicy(ResponseConfig(quiet_start="晚上", quiet_end="07:00"))
        assert not broken.is_quiet_hours(at(2027, 1, 13, 23)), "写得不合法等于没开"


# ---------------------------------------------------------------- 设置接到策略上
class TestResponseConfig:
    RAW = {
        "behavior": {
            "hourly_line_budget": 1,
            "line_dedup_enabled": False,
            "quiet_hours_start": "21:30",
            "quiet_hours_end": "08:00",
            "bedtime_enabled": False,
            "bedtime_weekday": "22:00",
            "bedtime_weekend": "01:00",
        }
    }

    def test_defaults_come_from_default_settings(self):
        assert ResponseConfig.from_app(config_from_dict({}, env={})) == ResponseConfig()

    def test_every_setting_reaches_the_policy(self):
        config = ResponseConfig.from_app(config_from_dict(self.RAW, env={}))
        assert config == ResponseConfig(
            hourly_budget=1,
            dedup=False,
            quiet_start="21:30",
            quiet_end="08:00",
            bedtime_enabled=False,
            bedtime_weekday="22:00",
            bedtime_weekend="01:00",
        )

    def test_policy_follows_the_settings(self):
        policy = ResponsePolicy(ResponseConfig.from_app(config_from_dict(self.RAW, env={})))
        policy.note_spoken("一", KIND_AUTO, NOON)
        assert policy.allows(KIND_AUTO, NOON + 1).reason == "hourly_budget", "上限 1 生效"
        assert policy.fresh(("甲",), "甲", NOON + 1) == "甲", "去重关掉生效"
        assert policy.allows(KIND_EVENT, at(2027, 1, 13, 22)).reason == "quiet_hours", "免打扰生效"
        assert policy.is_quiet_hours(at(2027, 1, 14, 7, 59)), "免打扰跨午夜生效"
        assert not policy.is_past_bedtime(at(2027, 1, 13, 23)), "作息关掉生效"

    def test_without_a_behavior_section_the_defaults_are_used(self):
        assert ResponseConfig.from_app(object()) == ResponseConfig()


# ---------------------------------------------------------------- 你回来了：分档
class TestReturnTier:
    @pytest.mark.parametrize(
        "away_sec,tier",
        [
            (0, "short"),
            (30, "short"),
            (599, "short"),
            (600, "medium"),
            (1800, "medium"),
            (3599, "medium"),
            (3600, "long"),
            (7200, "long"),
            (86399, "long"),
            (86400, "day"),
            (7 * 86400, "day"),
        ],
    )
    def test_tiers_and_their_boundaries(self, away_sec, tier):
        assert classify_return(away_sec) == tier, f"离开 {away_sec} 秒应该是 {tier} 档"

    def test_bad_input_does_not_raise(self):
        assert classify_return(-1) == "short"
        assert classify_return(0) == "short"


# ---------------------------------------------------------------- 你回来了：说哪一句
class TestReturnSummary:
    def test_a_short_leave_is_not_summarized(self):
        for away in (30, 599):
            key, params = return_summary_key(away, NOON, NOON + away)
            assert key == "" and params == {}, "刚走开一下，不必汇报"

    def test_a_medium_leave_without_a_sunset_is_a_nap(self):
        start = at(2027, 1, 13, 14)
        key, _ = return_summary_key(1800, start, start + 1800)
        assert key == "return_nap", "半小时、没跨过日落：打了个小盹"
        assert any("打了个小盹" in line for line in CARE["return_nap"]), (
            "shared.json 的 care 一节里 return_nap 该有「打了个小盹」"
        )

    def test_each_sunset_crossed_is_counted(self):
        # 17:40 ~ 18:10：正好跨过一次 18:00
        start = at(2027, 1, 13, 17, 40)
        assert return_summary_key(1800, start, start + 1800)[0] == "return_sunset"
        # 17:00 ~ 19:00 的两小时
        start = at(2027, 1, 13, 17)
        assert return_summary_key(7200, start, start + 7200)[0] == "return_sunset"
        # 19:00 睡到第二天 10:00：一次日落都没看到
        start = at(2027, 1, 13, 19)
        assert return_summary_key(15 * 3600, start, start + 15 * 3600) == (
            "return_slept",
            {"h": 15},
        )

    @pytest.mark.parametrize("days", [1, 2, 3, 7])
    def test_days_away_are_counted_in_sunsets(self, days):
        start = at(2027, 1, 13, 12)
        away = days * 86400
        key, params = return_summary_key(away, start, start + away)
        assert key == "return_days", "一天以上：按日落次数说"
        assert params == {"n": days}, f"离开 {days} 天应该看了 {days} 次日落"

    def test_params_fill_the_line_template(self):
        start = at(2027, 1, 13, 12)
        cases = [
            return_summary_key(1800, start, start + 1800),
            return_summary_key(7200, at(2027, 1, 13, 9), at(2027, 1, 13, 11)),
            return_summary_key(3 * 86400, start, start + 3 * 86400),
        ]
        for key, params in cases:
            assert key, "离开久了总得有一句"
            for template in CARE[key]:
                text = template.format(**params)
                assert "{" not in text, f"{template} 按参数填完还留着花括号"
                assert len(text) <= 14, f"{text} 超过 14 个字"

    @pytest.mark.parametrize("key", ["return_nap", "return_sunset", "return_slept", "return_days"])
    def test_return_lines_do_not_guilt_trip_you(self, key):
        lines = CARE.get(key)
        assert lines, f"shared.json 的 care 一节里缺 {key}"
        for line in lines:
            for word in ("怎么", "也不", "丢下"):
                assert word not in line, f"「{line}」里有「{word}」：回来不该被质问"


# ---------------------------------------------------------------- 夜深
class TestBedtime:
    def test_weekday_bedtime_is_half_past_eleven(self):
        policy = ResponsePolicy()
        assert policy.config.bedtime_weekday == "23:30"
        assert not policy.is_past_bedtime(at(2027, 1, 13, 23, 29)), "23:29 还没到就寝时间"
        assert policy.is_past_bedtime(at(2027, 1, 13, 23, 30)), "23:30 起算夜深"

    def test_five_in_the_morning_is_no_longer_late(self):
        policy = ResponsePolicy()
        assert policy.is_past_bedtime(at(2027, 1, 14, 4, 59)), "凌晨还没睡：仍算夜深"
        assert not policy.is_past_bedtime(at(2027, 1, 14, 5, 0)), "5 点之后不算夜深"

    def test_friday_and_saturday_nights_use_the_weekend_bedtime(self):
        policy = ResponsePolicy()
        assert policy.config.bedtime_weekend == "00:30"
        assert time.localtime(at(2027, 1, 15, 12)).tm_wday == 4, "2027-01-15 是周五"
        assert time.localtime(at(2027, 1, 16, 12)).tm_wday == 5, "2027-01-16 是周六"
        for day in (15, 16):
            late = at(2027, 1, day, 23, 45)
            assert not policy.is_past_bedtime(late), (
                f"1 月 {day} 日 23:45：期望按周末就寝时间（00:30）算、还不算夜深，实际已经算夜深"
            )
        for day in (16, 17):  # 周六、周日的凌晨
            assert policy.is_past_bedtime(at(2027, 1, day, 0, 31)), "过了周末的就寝时间才算"

    def test_sunday_night_is_a_weekday_night(self):
        """周五、周六的晚上按周末算；周日晚上要上班，按工作日算。"""
        policy = ResponsePolicy()
        assert time.localtime(at(2027, 1, 17, 12)).tm_wday == 6, "2027-01-17 是周日"
        assert policy.is_past_bedtime(at(2027, 1, 17, 23, 45)), (
            "周日 23:45：期望按工作日就寝时间（23:30）算、已经夜深，实际还不算"
        )

    def test_custom_bedtimes_are_respected(self):
        policy = ResponsePolicy(ResponseConfig(bedtime_weekday="22:00", bedtime_weekend="02:00"))
        assert not policy.is_past_bedtime(at(2027, 1, 13, 21, 59))
        assert policy.is_past_bedtime(at(2027, 1, 13, 22))
        assert not policy.is_past_bedtime(at(2027, 1, 16, 1)), "周六凌晨属于周五晚上"
        assert policy.is_past_bedtime(at(2027, 1, 16, 2))

    def test_bedtime_can_be_turned_off(self):
        policy = ResponsePolicy(ResponseConfig(bedtime_enabled=False))
        for now in (at(2027, 1, 13, 23, 45), at(2027, 1, 14, 3)):
            assert policy.bedtime_minute(now) is None
            assert not policy.is_past_bedtime(now), "作息关掉：深夜的行为和白天一样"
            assert not policy.should_sleep_early(now)

    def test_it_sleeps_from_two_until_seven(self):
        policy = ResponsePolicy()
        assert not policy.should_sleep_early(at(2027, 1, 14, 1, 59))
        assert policy.should_sleep_early(at(2027, 1, 14, 2)), "凌晨两点以后它先睡"
        assert policy.should_sleep_early(at(2027, 1, 14, 6, 59))
        assert not policy.should_sleep_early(at(2027, 1, 14, 7)), "睡到早上七点"


class TestBedtimeCare:
    LATE = at(2027, 1, 13, 23, 40)

    def test_ordinary_lines_stay_quiet_after_bedtime(self):
        policy = ResponsePolicy()
        blocked = policy.allows(KIND_AUTO, self.LATE)
        assert not blocked.allow and blocked.reason == "past_bedtime", "夜深了不主动闲聊"
        assert policy.allows(KIND_AUTO, self.LATE, care=True).allow, "关心你的那句可以例外"
        assert policy.allows(KIND_AUTO, at(2027, 1, 13, 23, 20)).allow, "还没到就寝时间照常说"

    def test_the_reminder_comes_at_most_once_every_half_hour(self):
        policy = ResponsePolicy()
        assert policy.can_bedtime_care(self.LATE), "夜深了、还没提醒过"
        policy.note_bedtime_care(self.LATE)
        assert not policy.can_bedtime_care(self.LATE + BEDTIME_CARE_COOLDOWN - 1), "半小时内不重复"
        assert policy.can_bedtime_care(self.LATE + BEDTIME_CARE_COOLDOWN)

    def test_no_reminder_outside_late_hours_or_in_focus(self):
        policy = ResponsePolicy()
        assert not policy.can_bedtime_care(at(2027, 1, 13, 23, 20)), "还没夜深"
        assert not policy.can_bedtime_care(at(2027, 1, 14, 3)), "它自己都睡了"
        policy.update_context("focusing", self.LATE)
        assert not policy.can_bedtime_care(self.LATE), "你在专注，不打扰"

    def test_the_reminder_counts_toward_the_budget(self):
        policy = ResponsePolicy()
        policy.note_spoken("一", KIND_AUTO, self.LATE - 3599.5)
        policy.note_spoken("二", KIND_AUTO, self.LATE - 3599)
        assert not policy.can_bedtime_care(self.LATE), "这一小时的额度用完了，劝睡也等一等"
        assert policy.can_bedtime_care(self.LATE + 1), "第一句刚过一小时：空出一个名额"


# ---------------------------------------------------------------- 专注模式
class TestFocusPolicy:
    def test_focus_keeps_it_quiet(self):
        policy = ResponsePolicy()
        entered, left = policy.update_context("focusing", NOON)
        assert (entered, left) == (True, False) and policy.focus_mode
        for kind in (KIND_AUTO, KIND_EVENT):
            decision = policy.allows(kind, NOON)
            assert not decision.allow and decision.reason == "focus_mode", kind
        for kind in (KIND_USER, KIND_TIMER, KIND_REACT):
            assert policy.allows(kind, NOON).allow, f"专注里 {kind} 照常"
        assert not policy.allows_sound(KIND_AUTO, NOON), "它自己不叫了"
        assert policy.allows_sound(KIND_REACT, NOON), "你摸它，它还是应一声"
        entered, left = policy.update_context("active", NOON + 60)
        assert (entered, left) == (False, True) and not policy.focus_mode
        assert policy.allows(KIND_AUTO, NOON + 60).allow

    def test_manual_switch_wins_and_then_hands_back_to_auto(self):
        policy = ResponsePolicy()
        assert policy.set_manual_focus(True, NOON), "手动打开"
        assert policy.focus_mode
        policy.update_context("active", NOON + 1)
        assert policy.focus_mode, "自动判断说你在休息，手动开的照样专注"
        assert not policy.set_manual_focus(True, NOON + 2), "已经开着：状态没变"
        assert policy.set_manual_focus(False, NOON + 3), "这一次先不专注"
        policy.update_context("focusing", NOON + 4)
        assert not policy.focus_mode, "手动关着：你连续工作也不进去"
        entered, left = policy.update_context("active", NOON + 5)
        assert (entered, left) == (False, True), "你停下了：这一次「先不专注」到此为止"
        entered, _ = policy.update_context("focusing", NOON + 6)
        assert entered and policy.focus_mode, "之后再连续工作，照常进入专注"
        assert not policy.set_manual_focus(None, NOON + 7), "交还给自动判断：此刻仍在专注"
        assert policy.focus_mode
        _, left = policy.update_context("active", NOON + 8)
        assert left and not policy.focus_mode

    def test_auto_focus_can_be_disabled_in_settings(self):
        policy = ResponsePolicy()
        entered, _ = policy.update_context("focusing", NOON, auto=False)
        assert not entered and not policy.focus_mode, "设置里关了：不自动进入"
        assert policy.set_manual_focus(True, NOON), "托盘上手动打开还能用"
        assert policy.focus_mode

    def test_focus_greet_needs_ten_minutes_and_a_cooldown(self):
        policy = ResponsePolicy()
        policy.update_context("focusing", NOON)
        short = NOON + FOCUS_GREET_MIN_SEC - 1
        policy.update_context("active", short)
        assert not policy.can_focus_greet(short, FOCUS_GREET_MIN_SEC - 1), "差一秒也不问候"
        policy.update_context("focusing", short)
        long = NOON + FOCUS_GREET_MIN_SEC
        policy.update_context("active", long)
        assert policy.can_focus_greet(long, FOCUS_GREET_MIN_SEC)
        policy.note_focus_greet(long)
        policy.update_context("focusing", long)
        again = long + FOCUS_GREET_COOLDOWN - 1
        policy.update_context("active", again)
        assert not policy.can_focus_greet(again, 2000.0), "十分钟内不重复"
        policy.update_context("focusing", again)
        policy.update_context("active", again + 1)
        assert policy.can_focus_greet(again + 1, 2000.0), "隔满十分钟就可以再说一次"

    def test_focus_greet_needs_budget(self):
        policy = ResponsePolicy()
        policy.update_context("focusing", NOON)
        for i in range(2):
            policy.note_spoken("一", KIND_AUTO, NOON + i)
        assert not policy.can_focus_greet(NOON + 1200, 1200.0), "额度用完了就先不问候"


# ---------------------------------------------------------------- 时钟往回拨
class TestClockMovedBack:
    def test_spent_budget_moves_with_the_clock(self):
        policy = ResponsePolicy()
        policy.note_spoken("一", KIND_AUTO, NOON)
        policy.note_spoken("二", KIND_AUTO, NOON + 10)
        policy.resync(-600)
        now = NOON - 600
        assert policy.budget_left(now) == 0, "时针拨回去，额度不该凭空恢复"
        assert policy.budget_left(now + 3599) == 0, "拨回去之前还差一秒才空出的名额，现在还是差一秒"
        assert policy.budget_left(now + 3601) == 1, "「还剩多久」的意思保住了"
        assert policy.budget_left(now + 3611) == 2

    def test_care_cooldowns_move_with_the_clock(self):
        policy = ResponsePolicy()
        policy.note_bedtime_care(at(2027, 1, 13, 23, 40))
        policy.note_focus_greet(NOON + 700)
        policy.resync(-300)
        late = at(2027, 1, 13, 23, 40) - 300
        assert not policy.can_bedtime_care(late + BEDTIME_CARE_COOLDOWN - 1)
        assert policy.can_bedtime_care(late + BEDTIME_CARE_COOLDOWN)
        policy.update_context("focusing", NOON - 300)
        assert not policy.can_focus_greet(NOON + 700 - 300 + FOCUS_GREET_COOLDOWN - 1, 2000.0)
