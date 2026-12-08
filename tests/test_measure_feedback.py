"""scripts/measure_feedback.py 的纯逻辑：读数怎么算、参数怎么读、量谁、每种情况怎么摆、
量之前怎么确认、报告怎么写。脚本不在 src 布局里，按路径加载。最后一条是真的装配一只桌宠，
每种情况画几帧：确认脚本跟得上窗口现在的写法，五种情况都摆得出来。
"""

import dataclasses
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

from deskling.core import paths
from deskling.layout import PAD, SW
from deskling.ui import pet_window
from deskling.ui.pet_window import WIGGLE_TICKS

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "measure_feedback.py"
spec = importlib.util.spec_from_file_location("measure_feedback", SCRIPT)
measure_feedback = importlib.util.module_from_spec(spec)
sys.modules["measure_feedback"] = measure_feedback
spec.loader.exec_module(measure_feedback)

NOW = 1_000_000.0  # 假桌宠的时刻：一个平平常常的数字
CALM = ((0, 0), "idle", 0, (1.0, 1.0))  # 平时那一帧：眼珠居中、没摆姿势、没压扁


class Ticks:
    """受控的时钟：每问一次报一个数，问完了反复报最后一个。"""

    def __init__(self, *readings):
        self.readings = list(readings)
        self.asked = 0

    def __call__(self):
        value = self.readings[min(self.asked, len(self.readings) - 1)]
        self.asked += 1
        return value


# ---------------------------------------------------------------- 读数
def test_spread_is_the_median_and_where_the_slowest_five_percent_start():
    assert measure_feedback.spread([]) == (0.0, 0.0)
    assert measure_feedback.spread([0.004]) == (4.0, 4.0)
    # 一百帧，九十五帧 2 毫秒、五帧 3 毫秒：正中间是 2，最慢的 5% 从那五帧的第一帧算起
    assert measure_feedback.spread(sorted([0.002] * 95 + [0.003] * 5)) == (2.0, 3.0)
    # 最慢的只有四帧，不到 5%：不算它们，不往大了报
    assert measure_feedback.spread(sorted([0.002] * 96 + [0.003] * 4)) == (2.0, 2.0)


def test_a_handful_of_frames_still_counts_its_slowest_one():
    assert measure_feedback.spread([0.001 * i for i in range(1, 11)]) == (6.0, 10.0)
    # 五帧：最慢的只有半帧，也至少算一帧
    assert measure_feedback.spread([0.001, 0.002, 0.003, 0.004, 1.000]) == (3.0, 1000.0)


# ---------------------------------------------------------------- 参数、量谁
def test_args():
    args = measure_feedback.parse_args([])
    assert (args.frames, args.character) == (400, None)
    args = measure_feedback.parse_args(["--frames", "1000", "--character", "penguin"])
    assert (args.frames, args.character) == (1000, "penguin")


@pytest.mark.parametrize(
    "argv",
    [["--frames", "0"], ["--frames", "-3"], ["--frames", "nan"], ["--character", "fox"]],
)
def test_bad_args_are_rejected(argv):
    with pytest.raises(SystemExit) as excinfo:
        measure_feedback.parse_args(argv)
    assert excinfo.value.code == 2


def test_every_built_in_pet_in_every_shape_or_just_one_character():
    every = measure_feedback.who_to_measure(None)
    assert len(every) == 6 and len(set(every)) == 6
    assert {character for character, _variant in every} == {"cat", "duck", "penguin"}
    assert len({variant for character, variant in every if character == "cat"}) == 2
    assert set(measure_feedback.who_to_measure("duck")) == {("duck", "m"), ("duck", "f")}


# ---------------------------------------------------------------- 每一帧、只此一次
class Counting:
    """一个假窗口：每画一帧记一笔。"""

    def __init__(self):
        self.grabs = 0

    def grab(self):
        self.grabs += 1


def test_every_frame_is_timed_on_its_own_after_warming_up():
    window = Counting()
    dressed = []
    warm = measure_feedback.WARMUP_FRAMES
    ticks = Ticks(*[0.001 * i for i in range(4 * (warm + 5))])  # 每问一次走 1 毫秒
    spent = measure_feedback.paint_seconds(window, 5, dress=dressed.append, clock=ticks)
    assert window.grabs == warm + 5
    assert dressed == list(range(warm)) + list(range(5)), "每一帧之前都先摆一次，热身的也摆"
    assert spent == pytest.approx([0.001] * 5), "只记量的那五帧；时钟每问一次走 1 毫秒，一帧问两次"


def test_one_shot_is_the_median_of_a_few_tries():
    clock = types.SimpleNamespace(now=0.0)
    tries = iter([0.010, 0.004, 0.030, 0.006, 0.008])
    ran = []

    def action():
        ran.append(1)
        clock.now += next(tries, 0.007)  # 这一遍花多久由 action 自己决定

    assert measure_feedback.one_shot_ms(action, repeat=5, clock=lambda: clock.now) == 8.0
    assert len(ran) == 5
    # 一遍都不让做，也要做一遍：不然什么都没量到
    assert measure_feedback.one_shot_ms(action, repeat=0, clock=lambda: clock.now) == pytest.approx(
        7.0
    )


# ---------------------------------------------------------------- 把窗口摆成各种样子
class FakeWindow:
    """够用的假窗口：只有摆样子和确认用得到的那几样。画面是一组数（眼珠、姿势、压扁），
    「画面变没变」比的就是这组数。``broken`` 里写哪一样，就是哪一样坏了：

    ``follow``  这一只的眼珠不跟鼠标看
    ``ears``    这一只没有「动耳朵」这套帧
    ``press``   点了也不压扁
    ``blank``   什么都变了，画面却不变
    ``still``   减弱动态效果下三样照动
    ``tint``    减弱动态效果下眼珠、耳朵、压扁都停了，画面却还是和平时的不一样
    """

    def __init__(self, *broken):
        self.broken = broken
        self._reduced_motion = True
        self._gaze = (1, 0)
        self._wiggle = 3
        self._pose = "read"
        self._pose_ticks = 4
        self._pressed_at = 12.5
        self.looked = 0  # 窗口被问了几次「画面上该有什么」
        self.wiggled = 0

    def _feet_y(self):
        return 170

    def mapToGlobal(self, point):
        return point  # 窗口就在屏幕左上角

    def _update_look(self, now):
        self.looked += 1
        if self._reduced_motion and "still" not in self.broken:
            return  # 减弱动态效果：眼珠不跟
        if "follow" not in self.broken:
            self._gaze = (1, 0)  # 朝右看了一点

    def wiggle_ears(self):
        if self._reduced_motion and "still" not in self.broken:
            return  # 减弱动态效果：耳朵不动
        self.wiggled += 1
        self._pose, self._wiggle, self._pose_ticks = "ear_wiggle", WIGGLE_TICKS, 0

    def _visual_state(self, now):
        moving = self._pose == "ear_wiggle" and self._wiggle
        return "ear_wiggle" if moving and "ears" not in self.broken else "idle"

    def _body_scale(self, now):
        still = self._reduced_motion and "still" not in self.broken
        if not still and "press" not in self.broken and now - self._pressed_at < 0.5:
            return (1.1, 0.9)
        return (1.0, 1.0)

    def grab(self):
        ticks = self._pose_ticks if self._pose else 0  # 没摆姿势就没有「第几帧」
        picture = (self._gaze, self._visual_state(NOW), ticks, self._body_scale(NOW))
        if "blank" in self.broken:
            picture = ()
        if self._reduced_motion and "tint" in self.broken:
            picture = picture + ("tint",)
        return types.SimpleNamespace(toImage=lambda: picture)


def fake_pet(monkeypatch, *broken):
    monkeypatch.setattr(measure_feedback.StandInCursor, "at", (0, 0))  # 测完放回原处
    return types.SimpleNamespace(window=FakeWindow(*broken), clock=measure_feedback.Clock(NOW))


def test_plain_is_where_every_other_case_starts(monkeypatch):
    pet = fake_pet(monkeypatch)
    measure_feedback.plain(pet)
    win = pet.window
    assert win._reduced_motion is False
    assert (win._gaze, win._wiggle, win._pose, win._pressed_at) == ((0, 0), 0, None, float("-inf"))
    assert measure_feedback.picture(pet) == CALM


def test_look_asks_where_the_cursor_is_and_the_other_two_are_posed_by_hand(monkeypatch):
    pet = fake_pet(monkeypatch)
    win = pet.window
    measure_feedback.look(pet)
    assert win.looked == 1 and win._gaze == (1, 0)
    # 鼠标停在它眼睛右边 150 像素的地方；眼睛在哪，照窗口里的那套算
    assert measure_feedback.StandInCursor.at == (PAD + SW // 2 + 8 + 150, 170 - 46)

    measure_feedback.wiggle(pet, 3)
    assert (win._wiggle, win._pose, win._pose_ticks) == (WIGGLE_TICKS + 1, "ear_wiggle", 3)
    measure_feedback.wiggle(pet, WIGGLE_TICKS + 2)
    assert win._pose_ticks == 2, "六帧轮流着画"

    measure_feedback.press(pet)
    assert win._pressed_at == pet.clock() - measure_feedback.STEP_SEC
    assert win._pose is None and win._gaze == (0, 0), "都从平时出发"


def test_reduced_motion_goes_through_the_same_code_and_the_same_steps_do_nothing(monkeypatch):
    pet = fake_pet(monkeypatch)
    win = pet.window
    measure_feedback.still(pet)
    assert win._reduced_motion is True
    assert win.looked == 1, "鼠标的位置照常问，是眼珠自己不看"
    assert win._visual_state(NOW) == "idle", "耳朵那一着照常走，是它自己不动"
    assert win._gaze == (0, 0) and win._body_scale(NOW) == (1.0, 1.0)
    assert win._pressed_at == NOW - measure_feedback.STEP_SEC
    assert measure_feedback.picture(pet) == CALM, "画面和平时的同一张"


# ---------------------------------------------------------------- 量之前先确认
def problems_of(monkeypatch, *broken):
    """照脚本量之前的做法：先摆到平时，画一张留着当底，再一样一样确认。"""
    pet = fake_pet(monkeypatch, *broken)
    measure_feedback.plain(pet)
    problems = measure_feedback.check(pet, measure_feedback.picture(pet))
    assert pet.window._reduced_motion is False, "确认完摆回平时"
    return problems


def test_nothing_is_wrong_when_every_case_is_really_there(monkeypatch):
    assert problems_of(monkeypatch) == []


def test_a_case_that_is_not_there_is_named_and_so_is_one_that_changed_nothing(monkeypatch):
    """量的是「摆出来了要多花多少」。没摆出来还照量，量到的就是平时。"""
    for broken, problem in (
        (("follow",), "眼珠没有朝鼠标看"),
        (("ears",), "耳朵没有动"),
        (("press",), "点了一下没有压扁"),
    ):
        problems = problems_of(monkeypatch, *broken)
        assert any(problem in text for text in problems), (broken, problems)
    blank = problems_of(monkeypatch, "blank")
    assert sum("画面却没变" in text for text in blank) == 3, "眼珠、耳朵、压扁各报各的"


def test_reduced_motion_that_still_shows_something_moving_or_different_is_reported(monkeypatch):
    assert problems_of(monkeypatch, "still") == ["减弱动态效果下还有东西在动（眼珠、耳朵或者压扁）"]
    assert problems_of(monkeypatch, "tint") == ["减弱动态效果下画面和平时的不一样"]


# ---------------------------------------------------------------- 报告
def a_row(who, base, extra, slow, problems=()):
    """一行读数。``extra`` 是每种情况比平时多出来的：一个数是三种反应都一样，给了字典就各是各的。"""
    every = {
        name: (base + (extra.get(name, 0.0) if isinstance(extra, dict) else extra), slow)
        if name != "plain"
        else (base, slow)
        for name in measure_feedback.DRESS
    }
    return measure_feedback.Row(
        who=who,
        every=every,
        glance=0.5,
        ears=2.0,
        whole=80.0,
        tick=(0.005, 0.020),
        size=(186, 200),
        ratio=1.0,
        tick_ms=70,
        problems=list(problems),
    )


def test_report_puts_the_number_to_remember_in_the_last_line():
    cat = a_row("橘猫弟弟", 0.025, 0.005, 0.040)
    penguin = a_row("企鹅妹妹", 0.025, {"look": 0.020, "wiggle": 0.010, "press": 0.030}, 0.090)
    lines = measure_feedback.report([cat, penguin], 400).splitlines()
    assert (
        lines[0]
        == "每帧画多久：毫秒，中位数 / 最慢的 5%。每种情况画 400 帧。窗口 186×200，1 倍屏。"
    )
    assert lines[1] == "  橘猫弟弟" and lines[9] == "  企鹅妹妹"
    assert lines[2] == "    平时　　 0.025 / 0.040", "平时就是自己，不说比平时多多少"
    assert lines[3] == "    眼珠看　 0.030 / 0.040    比平时 +0.005"
    assert lines[4] == "    动耳朵　 0.030 / 0.040    比平时 +0.005"
    assert lines[5] == "    压扁　　 0.030 / 0.040    比平时 +0.005"
    assert lines[6] == "    减弱动态 0.030 / 0.040    比平时 +0.005"
    assert lines[7] == "    只此一次  换个方向现画一帧 0.5；动耳朵那六帧 2.0（它全部的画 80）"
    assert lines[8] == "    每一拍　　算一遍画面上该有什么 0.005 / 0.020"
    assert lines[11] == "    眼珠看　 0.045 / 0.090    比平时 +0.020"
    assert lines[13] == "    压扁　　 0.055 / 0.090    比平时 +0.030"
    assert lines[-2] == (
        "比平时多出来的，中位数最多的是「企鹅妹妹·压扁」，每帧 +0.030 毫秒；"
        "三种反应里最慢的 5% 最高是 0.09 毫秒（「企鹅妹妹·眼珠看」），"
        "占主循环 70 毫秒一拍的 0.13%。"
    )
    assert lines[-1] == "减弱动态效果下眼珠不跟、耳朵不动、不压扁，画面和平时的同一张。"


def test_report_says_so_when_every_case_was_there():
    lines = measure_feedback.report([a_row("橘猫弟弟", 0.025, 0.005, 0.040)], 10).splitlines()
    assert lines[0].endswith("每种情况画 10 帧。窗口 186×200，1 倍屏。")
    assert lines[-1] == "减弱动态效果下眼珠不跟、耳朵不动、不压扁，画面和平时的同一张。"


def test_report_lists_what_was_not_there():
    rows = [a_row("橘猫弟弟", 0.025, 0.005, 0.040, problems=["耳朵没有动：这一只没有这套帧"])]
    text = measure_feedback.report(rows, 400)
    assert text.splitlines()[-1] == "  <- 橘猫弟弟：耳朵没有动：这一只没有这套帧"
    assert "减弱动态效果下眼珠不跟" not in text, "有问题的时候不说这句"


# ---------------------------------------------------------------- 整个脚本
def test_main_measures_every_pet_and_exits_zero(capsys):
    home_before = os.environ.get(paths.ENV_HOME)
    assert measure_feedback.main(["--character", "cat"], frames=2) == 0
    out = capsys.readouterr().out
    assert "橘猫弟弟" in out and "奶油猫妹妹" in out and "企鹅" not in out
    assert out.rstrip().endswith("减弱动态效果下眼珠不跟、耳朵不动、不压扁，画面和平时的同一张。")
    assert "每种情况画 2 帧" in out
    assert pet_window.QCursor is not measure_feedback.StandInCursor, "替身光标用完放回去"
    assert os.environ.get(paths.ENV_HOME) == home_before, "临时主目录用完就还回去"


def test_main_says_why_and_exits_one_when_nothing_could_be_measured(monkeypatch, capsys):
    def boom(character_id, variant_id, frames):
        raise RuntimeError("窗口的写法变了")

    monkeypatch.setattr(measure_feedback, "measure", boom)
    home_before = os.environ.get(paths.ENV_HOME)
    assert measure_feedback.main(["--character", "cat"], frames=2) == 1
    assert "量到一半出错：RuntimeError: 窗口的写法变了" in capsys.readouterr().out
    assert os.environ.get(paths.ENV_HOME) == home_before, "出了错也把主目录还回去"


def test_main_exits_two_when_a_case_could_not_be_posed(monkeypatch, capsys):
    broken = dataclasses.replace(a_row("橘猫弟弟", 0.025, 0.005, 0.040), problems=["耳朵没有动"])
    monkeypatch.setattr(measure_feedback, "measure", lambda *args: broken)
    assert measure_feedback.main(["--character", "cat"], frames=2) == 2
    assert "<- 橘猫弟弟：耳朵没有动" in capsys.readouterr().out


def test_bad_args_stop_the_script():
    with pytest.raises(SystemExit) as excinfo:
        measure_feedback.main(["--frames", "0"])
    assert excinfo.value.code == 2


def test_the_real_window_shows_every_case(home):
    """真的装配一只桌宠，每种情况画三帧：脚本跟得上窗口现在的写法，五种情况都摆得出来。"""
    row = measure_feedback.measure("cat", "m", 3)
    assert row.problems == [], row.problems
    assert row.who == "橘猫弟弟" and row.size[0] == SW + 2 * PAD and row.ratio >= 1.0
    assert set(row.every) == set(measure_feedback.DRESS)
    assert all(mid > 0 for mid, _slow in row.every.values())
    assert row.glance > 0 and 0 < row.ears < row.whole, "一只的全部的画，比六帧多"
    assert row.tick[0] > 0 and row.tick[1] >= row.tick[0]
    assert pet_window.QCursor is not measure_feedback.StandInCursor, "替身光标用完放回去"
