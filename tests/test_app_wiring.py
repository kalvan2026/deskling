"""完整应用里新接的线：存档、节日开关、记忆和对话、开场剧情、换语言、屏幕上的节日小物、
菜单和托盘上的开关、锁屏、音量；喂它吃的东西、此刻才有的几样、梦、心意卡、收藏册、
隐私中心、全局快捷键、给它打扮；头一回见面那场小小的领养，和以后给它改名。

每个测试都用自己的临时主目录、不出声；时间是固定的（2027 年春节前后），
屏幕一律当「亮着、没锁」——测试结果不看出测试那天的日历，也不看这台机器锁没锁。
"""

import json
import random
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import Clock
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QPushButton, QSystemTrayIcon
from test_hotkeys import FakeBackend

from deskling import APP_NAME, VERSION, app
from deskling import platform as pet_platform
from deskling.ai.chat import build_system_prompt
from deskling.behavior.personality import START_OFFSET
from deskling.core import i18n, paths
from deskling.core.config import config_from_dict
from deskling.core.update import AUTO_CHECK_FILE, UpdateInfo, read_last_attempt, write_last_attempt
from deskling.render.dream import Dream
from deskling.ui import fonts, pet_window
from deskling.ui.hotkeys import parse_combo

STEP = 0.07  # 动画帧间隔（秒）


def _at(month, day, hour=14, year=2027) -> float:
    """2027 年春节前后的某个时刻（本地时间）。"""
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


SPRING = _at(1, 26)  # 年味期头一天：灯笼、红围巾、年货，「那边的信」也在档期里
EVE = _at(2, 5)  # 除夕：再加福字、红包、年夜饭，「守岁」在档期里
DAY_AFTER = _at(2, 8)  # 初二：年味期里，节日表里只剩灯笼
MARCH = _at(3, 1)  # 年味散了
VALENTINE = _at(2, 14)  # 情人节：一天一次的心意卡
LANTERN = _at(2, 20)  # 元宵：汤圆、灯谜
MAY_DAY = _at(5, 1)  # 劳动节：奖章、躺平、奖章卡片


@pytest.fixture
def make_app(home, monkeypatch):
    """build(now=EVE, cfg=None, state=None, tray=False, real_time=False, **kwargs) -> (应用, 时钟)。"""
    pets = []
    pet_window._GUARD_ERRORS.clear()

    def build(now=EVE, cfg=None, state=None, tray=False, real_time=False, **kwargs):
        clk = Clock(now)
        # 界面语言固定中文：默认 auto 会猜系统语言，CI 的机器猜出来是英文，
        # 断言都是按中文写的（想测切换的测试自己传 language）
        cfg = dict(cfg or {})
        cfg.setdefault("ui", {})
        cfg["ui"].setdefault("language", "zh")
        if state is not None:
            (home / paths.STATE_FILE).write_text(
                json.dumps(state, ensure_ascii=False), encoding="utf-8"
            )
        # 屏幕亮着、你一直在动键鼠：这两样问的是真系统，测试里不看这台机器当时的状态
        monkeypatch.setattr(pet_platform, "screen_locked", lambda: False)
        monkeypatch.setattr(pet_platform, "screen_off", lambda: False)
        monkeypatch.setattr(pet_platform, "idle_seconds", lambda: 0.0)
        if tray:
            monkeypatch.setattr(
                QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True)
            )
        if not real_time:
            # app 里问「现在几点」的几处走这个时钟；sim 和窗口的时钟建成之后换上
            monkeypatch.setattr(app, "time", SimpleNamespace(time=clk))
        pet = app.PetApp(home, config_from_dict(cfg or {}, env={}), silent=True, **kwargs)
        if not real_time:
            pet.sim._clock = clk
            pet.window._clock = clk
            # 领养时间也按这个时钟算：不然按日子排的剧情全乱了
            pet.sim.adopted_at = time.strftime("%Y-%m-%dT12:00:00", time.localtime(now))
        pets.append(pet)
        return pet, clk

    yield build

    for pet in pets:
        pet.conversation.shutdown()
        if pet.settings is not None:
            pet.settings.reject()
        pet.window.stop()
        for widget in (pet.window.choice, pet.window.npc, pet.window.decor, pet.window.fu):
            widget.hide()
            widget.deleteLater()
        pet.window.hide()
        pet.window.deleteLater()
        for (
            widget
        ) in pet._side_windows():  # 陪伴卡、收藏册、心意卡、隐私中心、衣柜：关掉，别留给下一个测试
            widget.hide()
            widget.deleteLater()
        if pet.tray is not None:
            pet.tray.hide()
            pet.tray.deleteLater()
    assert pet_window.guard_errors() == []


def tick(pet, clk, seconds=STEP) -> None:
    """主循环走 ``seconds`` 秒（配角自己的定时器也替它走）。"""
    for _ in range(int(round(seconds / STEP))):
        clk.advance(STEP)
        pet.window.tick()
        if pet.window.npc.animating:
            pet.window.npc.advance_for_test(0)


def tick_until(pet, clk, condition, limit=60.0) -> None:
    for _ in range(int(limit / STEP)):
        if condition():
            return
        tick(pet, clk)
    raise AssertionError(f"跑了 {limit:g} 秒还没等到")


def said(pet) -> list:
    """它在测试期间说过的每一句话。"""
    lines = []
    pet.bus.subscribe("pet.said", lambda event: lines.append(event.data["text"]))
    return lines


def saved_state(home) -> dict:
    """存档文件里的原始内容。"""
    return json.loads((home / paths.STATE_FILE).read_text(encoding="utf-8"))


def saved_config(home) -> dict:
    return json.loads((home / paths.CONFIG_FILE).read_text(encoding="utf-8"))


def tray_actions(pet) -> dict:
    """托盘菜单此刻的样子：{文字: 菜单项}。"""
    pet.tray._rebuild_menu()
    return {action.text(): action for action in pet.tray._menu.actions()}


def tray_pomodoro_line(pet) -> str:
    """托盘菜单上番茄钟那一行此刻的文字。"""
    return next(text for text in tray_actions(pet) if "番茄钟" in text)


def contents(pet) -> list:
    return [content for _id, _kind, content in pet.memories()]


# ---------------------------------------------------------------- 存档
def test_your_name_what_it_remembers_and_the_new_year_pocket_survive_a_restart(make_app, home):
    pet, clk = make_app()
    pet._on_ask("我叫小林，明天要交周报")
    assert pet.festivals.collect_spring_good(clk())  # 除夕置办一样年货
    assert pet.festivals.open_red_packet(clk())  # 拆一个红包
    pet._persist()

    saved = saved_state(home)
    assert {"memory", "festivals", "respond"} <= set(saved), "存档里多了这三段"
    assert [it["content"] for it in saved["memory"]["items"]] == ["小林", "明天要交周报"]
    assert saved["festivals"]["spring_goods"] and saved["festivals"]["red_packets"]

    again, later = make_app(now=EVE + 3600)
    assert again.sim.owner_name == "小林"
    assert [it.content for it in again.sim.memory.items] == ["小林", "明天要交周报"]
    assert len(again.festivals.pocket()) == 2, "年货和红包里的小玩意都还在口袋里"
    # 同一天只置办一次、只拆一个：重启之后也算数
    assert again.festivals.collect_spring_good(later()) is None
    assert again.festivals.open_red_packet(later()) is None
    later.advance(86400)  # 初一
    assert again.festivals.open_red_packet(later()), "第二天又能拆"


def test_nothing_extra_is_saved_when_there_is_nothing_to_remember(make_app, home):
    _pet, _clk = make_app()
    assert (home / paths.STATE_FILE).is_file()  # 领养时间是启动时就记下的
    assert not {"memory", "festivals", "respond"} & set(saved_state(home))


# ---------------------------------------------------------------- 节日开关
def test_turning_festivals_off_from_the_menu_clears_the_screen_and_is_remembered(make_app, home):
    pet, clk = make_app(tray=True)
    win = pet.window
    win.show()
    tick(pet, clk)  # 露面后的第一拍：今天的装扮、小物就都来了
    assert win.decor.kind == "lantern" and win.fu.kind == "fu_sticker"
    assert win._accessories == ("red_scarf",) and win._extra_actions == ("sweep",)
    assert pet.sim.story.playing is None, "故事不抢在头一拍：等它站稳、招呼打完"
    # 下一轮日常检查就讲；它要是正巧打了个盹（睡着不讲），就等它醒来之后的那一轮
    tick_until(pet, clk, lambda: pet.sim.story.playing is not None, limit=90.0)
    assert pet.sim.story.playing.id == "spring_eve"
    assert tray_actions(pet)["节日模式"].isChecked() is True

    assert pet.set_festivals(False) is True
    assert saved_config(home)["behavior"]["festivals_enabled"] is False, "下次启动还记得"
    assert pet.festivals.enabled is False and pet.config.behavior.festivals_enabled is False
    # 屏幕上什么都不留
    assert win.decor.kind is None and win.fu.kind is None
    assert not win.decor.isVisible() and not win.fu.isVisible()
    assert not win.decor.animating and not win.fu.animating
    assert win._accessories == () and win._extra_actions == ()
    assert win._effects == ()
    # 节日篇放了一半：先搁下，不算看过，再打开还会讲
    assert not pet.sim.in_scene and "spring_eve" not in pet.sim.story.seen
    foods = [name for _id, name, _icon in pet.feed_items()]
    assert foods and not {"一条鱼", "一碗汤圆", "一盘饺子"} & set(foods), "年夜饭收了，平时的还在"
    assert tray_actions(pet)["节日模式"].isChecked() is False

    assert pet.set_festivals(True) is True
    assert pet.festivals.enabled and pet.config.behavior.festivals_enabled
    assert saved_config(home)["behavior"]["festivals_enabled"] is True
    assert tray_actions(pet)["节日模式"].isChecked() is True
    assert win.decor.kind == "lantern" and win.fu.kind == "fu_sticker", "立刻摆回来"
    assert win._accessories == ("red_scarf",)
    festive = [name for _id, name, _icon in pet.feed_items()][:3]
    assert festive == ["一条鱼", "一碗汤圆", "一盘饺子"], "年夜饭摆回来，排在最前面"
    tick_until(
        pet, clk, lambda: pet.sim.story.playing is not None, limit=90.0
    )  # 下一轮日常检查：接着讲
    assert pet.sim.story.playing.id == "spring_eve"


def test_turning_festivals_off_takes_the_snail_off_the_stage_and_parks_the_letter(make_app, home):
    pet, clk = make_app(now=SPRING)
    win = pet.window
    win.show()
    tick_until(
        pet, clk, lambda: win.npc.on_stage, limit=90.0
    )  # 过一会儿「那边的信」自己开讲，慢慢爬上台
    assert pet.sim.story.playing is not None and pet.sim.story.playing.id == "spring_letter"
    assert win.npc.isVisible() and win.decor.kind == "lantern"

    assert pet.set_festivals(False)
    assert not win.npc.on_stage and not win.npc.isVisible()
    assert not pet.sim.in_scene and "spring_letter" not in pet.sim.story.seen
    assert win.decor.kind is None
    assert saved_config(home)["behavior"]["festivals_enabled"] is False


def test_the_tray_menu_switch_is_the_same_switch(make_app, home):
    pet, _clk = make_app(tray=True)
    action = tray_actions(pet)["节日模式"]
    action.trigger()  # 勾上的一下：取消
    off = saved_config(home)["behavior"]["festivals_enabled"]
    assert pet.festivals.enabled is False and off is False
    tray_actions(pet)["节日模式"].trigger()  # 再点一下：又打开
    assert pet.festivals.enabled and saved_config(home)["behavior"]["festivals_enabled"] is True


def test_a_tray_switch_does_not_drag_running_settings_back_to_the_file(make_app, home):
    """盘上的配置文件还缺着的那几段（首次运行、老版本留下的），不把运行中的设置
    顶回默认：语言是这一回启动时定下的，点一下托盘的开关，界面不该当场换字。"""
    (home / paths.CONFIG_FILE).write_text(
        json.dumps({"ui": {"language": "en"}}, ensure_ascii=False), encoding="utf-8"
    )
    pet, _clk = make_app(tray=True)
    try:
        tray_actions(pet)["节日模式"].trigger()
        assert i18n.language() == "zh"
    finally:
        i18n.set_language("zh")  # 别把全局语言留给下一个测试
    assert saved_config(home)["behavior"]["festivals_enabled"] is False


def test_turning_festivals_off_leaves_the_main_story_alone(make_app):
    pet, clk = make_app()
    assert pet.sim.start_scene(pet.sim.story.find("ch1_first_hour"), clk())
    assert pet.set_festivals(False)
    assert pet.sim.in_scene and pet.sim.story.playing.id == "ch1_first_hour"


def test_turning_festivals_off_does_not_touch_a_scene_you_are_rewatching(make_app):
    pet, clk = make_app()
    beat = pet.sim.story.find("spring_letter")
    pet.sim.story.seen.append(beat.id)
    assert pet.sim.start_scene(beat, clk(), replay=True)
    assert pet.set_festivals(False)
    assert pet.sim.in_scene and pet.sim.story.is_replay


def test_if_the_config_file_cannot_be_written_the_switch_still_works_this_run(
    make_app, home, monkeypatch
):
    monkeypatch.setattr(app, "write_config", lambda path, patch: False)
    pet, _clk = make_app()
    assert pet.set_festivals(False) is False
    assert pet.festivals.enabled is False and pet.config.behavior.festivals_enabled is False
    assert not (home / paths.CONFIG_FILE).exists()
    assert pet.set_festivals(True) is False, "还是写不进去"
    assert pet.festivals.enabled and pet.config.behavior.festivals_enabled

    # 不认识的设置项：什么都不改，也不出错
    assert pet._patch_config("behavior", "no_such_setting", 1) is False
    assert pet.config.behavior.festivals_enabled


# ---------------------------------------------------------------- 记忆、对话
def test_what_you_tell_it_is_kept_locally_and_the_ai_is_told_who_you_are(make_app, home):
    pet, _clk = make_app()
    assert pet.conversation.on_ask == pet._on_ask, "你说的每句话都先给它看一眼"
    pet._on_ask("我叫小林，明天要交周报")
    assert {content: kind for _id, kind, content in pet.memories()} == {
        "小林": "name",
        "明天要交周报": "todo",
    }
    context = pet._chat_context()
    assert "称呼用户为「小林」。" in context, "你说过的名字，比羁绊等级的称呼优先"
    assert "明天要交周报" in context
    assert pet.sim.mood_prompt() in context

    name_id = next(mid for mid, kind, _ in pet.memories() if kind == "name")
    pet.forget_memory(name_id)
    assert contents(pet) == ["明天要交周报"]
    stored = [it["content"] for it in saved_state(home)["memory"]["items"]]
    assert stored == ["明天要交周报"], "马上落盘：重启之后也不会又想起来"
    context = pet._chat_context()
    assert "小林" not in context and "称呼用户为「" in context, "没说过名字：按羁绊等级称呼"
    assert "明天要交周报" in context

    pet.forget_all_memories()
    assert pet.memories() == [] and saved_state(home)["memory"]["items"] == []
    assert "明天要交周报" not in pet._chat_context()

    # 诊断报告是会贴给别人的：里面不带它记得的事
    report = app.describe(home, pet.config)
    assert "明天要交周报" not in report and "小林" not in report


def test_in_english_the_ai_is_asked_to_call_you_by_your_name(make_app):
    pet, _clk = make_app()
    pet._on_ask("My name is Alice")
    pet.apply_settings(replace(pet.config, ui=replace(pet.config.ui, language="en")), pet.sim.muted)
    assert "Call the user 'Alice'." in pet._chat_context()


def test_nothing_is_remembered_while_memory_is_switched_off(make_app):
    pet, _clk = make_app(cfg={"behavior": {"memory_enabled": False}})
    pet._on_ask("我叫小林")
    assert pet.memories() == [] and pet.sim.owner_name == ""
    assert "小林" not in pet._chat_context()
    # 在设置里打开：之后说的话才开始记
    pet.apply_settings(
        replace(pet.config, behavior=replace(pet.config.behavior, memory_enabled=True)),
        pet.sim.muted,
    )
    pet._on_ask("我叫小林")
    assert pet.sim.owner_name == "小林"


def test_the_memory_page_in_settings_reads_and_forgets_through_the_app(make_app, monkeypatch):
    pet, _clk = make_app()
    pet._on_ask("我叫小林")
    pet.open_settings()
    dialog = pet.settings
    assert [item[2] for item in dialog._memory_items] == ["小林"]

    pet._on_ask("明天要交周报")  # 设置窗口开着的时候聊出新的
    dialog._load_memories()  # 翻回这一页就重新读
    assert [item[2] for item in dialog._memory_items] == ["小林", "明天要交周报"]

    name_id = dialog._memory_items[0][0]
    dialog._on_forget(name_id)
    assert [item[2] for item in dialog._memory_items] == ["明天要交周报"]
    assert pet.sim.owner_name == "" and contents(pet) == ["明天要交周报"]

    asked = []
    monkeypatch.setattr("deskling.ui.settings._confirm", lambda *args: asked.append(args) or True)
    dialog._on_forget_all()
    assert len(asked) == 1, "全部忘掉之前先问一句"
    assert pet.memories() == [] and dialog._memory_items == []


# ---------------------------------------------------------------- 剧情什么时候开讲
def _an_hour_of_company(now: float) -> dict:
    """陪着满一个小时的存档（开场的剧情要陪着满一小时才讲）。"""
    yesterday = time.strftime("%Y-%m-%d", time.localtime(now - 86400))
    return {
        "pet": {"character": "duck", "variant": "f"},
        "stats": {"days": {yesterday: {"seconds": 3700}}},
    }


def _capture_timers(monkeypatch) -> list:
    """把「过一会儿再做」的定时器都记下来，由测试决定什么时候到点。
    记下的每一条是 (过多少毫秒, 到点做什么)。"""
    timers = []
    monkeypatch.setattr(QTimer, "singleShot", staticmethod(lambda ms, fn: timers.append((ms, fn))))
    return timers


def _arrival_timer(timers: list):
    """「走进来三秒之后」的那一个（最近一次排的）。"""
    return next(fn for ms, fn in reversed(timers) if ms == 3000)


def test_the_opening_story_starts_three_seconds_after_it_walks_in(make_app, monkeypatch):
    timers = _capture_timers(monkeypatch)
    pet, clk = make_app(now=DAY_AFTER, state=_an_hour_of_company(DAY_AFTER))
    pet.window.show()
    assert not pet.sim.in_scene

    pet.bus.emit("pet.entered", clk())
    delays = [ms for ms, _fn in timers if ms < 10_000]
    assert delays == [3000], "先喘口气，隔三秒再开讲"
    assert not pet.sim.in_scene
    _arrival_timer(timers)()
    assert pet.sim.in_scene and pet.sim.story.playing.id == "ch1_first_hour"


def test_nothing_is_told_while_the_pet_is_hidden_or_paused(make_app, monkeypatch):
    timers = _capture_timers(monkeypatch)
    pet, clk = make_app(now=DAY_AFTER, state=_an_hour_of_company(DAY_AFTER))

    pet.window.hide()  # 你刚点了托盘的「藏起来」
    pet.bus.emit("pet.entered", clk())
    _arrival_timer(timers)()
    assert not pet.sim.in_scene, "藏着的时候不讲，留着"

    pet.window.show()
    pet.sim.pause()
    pet.bus.emit("pet.entered", clk())
    _arrival_timer(timers)()
    assert not pet.sim.in_scene
    assert "ch1_first_hour" not in pet.sim.story.seen


def test_coming_back_to_the_desk_can_start_a_story_too(make_app):
    pet, clk = make_app(now=DAY_AFTER, state=_an_hour_of_company(DAY_AFTER))
    assert pet.sim.story_due("return", clk()) is not None
    pet.bus.emit("pet.owner_back", clk())
    assert pet.sim.in_scene and pet.sim.story.playing.id == "ch1_first_hour"


def test_on_a_festival_day_it_hops_once_when_it_arrives(make_app):
    pet, clk = make_app(now=EVE)
    pet.window.show()
    pet._after_arrival()
    assert pet.festivals.take_reaction(clk()) is None, "见面那一下已经用掉了"


def test_the_festival_hello_is_saved_so_a_restart_does_not_repeat_it(make_app, home):
    """见面那句节日话一天只说一次：说过就记着落盘，同一天重启不再说第二遍。"""
    pet, clk = make_app(now=EVE)
    pet.sim.progress_dirty = False
    pet._walk_in(clk())
    assert pet.sim.progress_dirty, "说过了就得存下来"
    assert pet.festivals.take_greeting(clk()) is None, "同一天不再说"
    pet._persist()
    assert saved_state(home)["festivals"]["greeted"], "存档里记着「今天说过了」"


def test_on_a_month_anniversary_the_hello_names_the_month(make_app, home):
    """月纪念日（领养日起每个月的同一天）：见面第一句换成那句，办过了记进存档。"""
    pet, clk = make_app(now=MARCH)
    pet.sim.adopted_at = "2027-02-01T08:00:00"
    pet._walk_in(clk())
    assert pet.sim.stats.celebrated_months == 1, "问了就算办过了"
    assert pet.sim.anniversary_greeting(clk()) == "", "同一天再问没有第二遍"
    pet._persist()
    assert saved_state(home)["stats"]["celebrated_months"] == 1


def test_a_festival_day_takes_priority_over_a_month_anniversary(make_app):
    """节日优先：既是节日又是月纪念日，见面话是节日那句，纪念日不挤这一天。"""
    pet, clk = make_app(now=EVE)
    pet.sim.adopted_at = "2027-01-05T08:00:00"  # 2 月 5 日满一个月，也是除夕
    pet._walk_in(clk())
    assert pet.festivals.take_greeting(clk()) is None, "节日的话被见面那句用掉了"
    assert pet.sim.stats.celebrated_months == 0, "纪念日没被问起：节日优先"


def test_switching_the_language_swaps_the_story_text_and_keeps_your_progress(make_app):
    pet, clk = make_app()
    story = pet.sim.story
    story.grant_item("blank_paper")
    story.note("ch2_star", clk())
    assert pet.sim.start_scene(story.find("ch2_blank"), clk())
    assert pet.sim.in_scene

    pet.apply_settings(replace(pet.config, ui=replace(pet.config.ui, language="en")), pet.sim.muted)
    assert not pet.sim.in_scene, "正在放的那段先搁下，以后用新语言从头讲"
    assert pet.sim.story is not story
    assert "ch2_blank" not in pet.sim.story.seen
    assert pet.sim.story.find("ch2_blank").steps[0].say == "Something on the left…"
    assert story.find("ch2_blank").steps[0].say == "左边有动静…"
    assert "blank_paper" in pet.sim.story.items and "ch2_star" in pet.sim.story.flags
    assert pet.state.story["items"] == ["blank_paper"]
    assert pet.pocket_items()[0] == ("✉️", "A blank letter")


# ---------------------------------------------------------------- 屏幕上的节日小物
def test_the_fu_sticker_it_gave_you_stays_up_until_the_new_year_mood_is_over(make_app):
    pet, clk = make_app(now=DAY_AFTER)
    assert pet._effects(clk()) == ("lantern",), "初二：节日表里只剩灯笼"
    pet.sim.story.grant_item("fu_sticker")
    assert pet._effects(clk()) == ("lantern", "fu_sticker")
    pet.window.show()
    tick(pet, clk)
    assert pet.window.fu.kind == "fu_sticker" and pet.window.fu.isVisible()

    assert pet.set_festivals(False) and pet.window.fu.kind is None, "节日关了就不贴"
    assert pet.set_festivals(True) and pet.window.fu.kind == "fu_sticker", "再打开还在"

    clk.now = MARCH
    assert pet._effects(clk()) == ()


# ---------------------------------------------------------------- 菜单、托盘上的开关
def test_the_menu_and_tray_switches_drive_the_real_pet(make_app, qtbot):
    pet, clk = make_app(tray=True)
    lines = said(pet)
    hooks = pet._menu_hooks()

    assert hooks["toggle_focus"](True) is True
    assert pet.sim.focus_mode and hooks["is_focus"]()
    assert tray_actions(pet)["专注模式"].isChecked() is True
    assert hooks["toggle_focus"](False) is False, "返回的是现在专注不专注"
    assert not pet.sim.focus_mode and pet.tray._focus is False

    assert hooks["toggle_pomodoro"]() is True
    assert pet.sim.pomodoro.active and hooks["pomodoro_active"]()
    assert 0 < hooks["pomodoro_remaining"]() <= 25 * 60
    assert "25:00" in tray_pomodoro_line(pet), "还剩多少，菜单上现问"
    assert hooks["toggle_pomodoro"]() is False
    assert not pet.sim.pomodoro.active
    assert tray_pomodoro_line(pet) == "开始番茄钟"

    assert hooks["pocket_items"]() == [], "还什么都没有"
    pet.sim.story.grant_item("blank_paper")
    assert pet.festivals.collect_spring_good(clk())
    pocket = hooks["pocket_items"]()
    assert pocket[0] == ("✉️", "空白信纸") and len(pocket) == 2, "纪念物在前，年货在后"

    foods = hooks["feed_items"]()
    assert [(food_id, name) for food_id, name, _icon in foods][:3] == [
        ("fish", "一条鱼"),
        ("tangyuan", "一碗汤圆"),
        ("dumpling", "一盘饺子"),
    ], "过节那几样排在最前面"
    assert all(icon for _id, _name, icon in foods), "每一样都有图标：菜单上是看得见的"
    hooks["feed"]("fish")  # 藏着的它也被请了出来；吃的从光标那儿飞过去，到了嘴边才开口
    assert pet.window.isVisible()
    qtbot.waitUntil(lambda: "年年有余，真香" in lines, timeout=4000)
    assert lines[-1] == "年年有余，真香", lines


def test_the_tray_follows_what_happens_to_the_pet(make_app):
    pet, clk = make_app(tray=True)
    pet.sim.set_focus_manual(True, clk())
    assert tray_actions(pet)["专注模式"].isChecked() is True
    pet.sim.toggle_pomodoro(clk())
    assert tray_pomodoro_line(pet).startswith("停止番茄钟")
    pet.sim.toggle_pomodoro(clk())
    assert tray_pomodoro_line(pet) == "开始番茄钟"
    pet.sim.set_focus_manual(False, clk())
    assert tray_actions(pet)["专注模式"].isChecked() is False


# ---------------------------------------------------------------- 锁屏、音量
def test_the_screen_is_asked_through_the_platform_layer_and_no_answer_means_still_on(
    make_app, monkeypatch
):
    pet, _clk = make_app()
    watch = pet.window._watch
    assert watch is not None and watch.interval == 3.0
    assert pet.window._lock_timer.interval() == 3000
    assert watch._probe == pet._screen_is_off

    def no_answer():
        raise OSError("问不出来")

    monkeypatch.setattr(pet_platform, "screen_locked", no_answer)
    monkeypatch.setattr(pet_platform, "screen_off", lambda: False)
    assert pet._screen_is_off() is False, "答不上来就当屏幕亮着，不能把桌宠冻住"
    monkeypatch.setattr(pet_platform, "screen_locked", lambda: False)
    monkeypatch.setattr(pet_platform, "screen_off", lambda: True)
    assert pet._screen_is_off() is True, "屏幕黑着也算不在"


def test_a_locked_screen_stops_the_whole_app_and_unlocking_lets_it_go_on(
    make_app, monkeypatch, qtbot
):
    locked = [True]
    pet, _clk = make_app(real_time=True)
    monkeypatch.setattr(pet_platform, "screen_locked", lambda: locked[0])
    pet.window.start()
    qtbot.waitUntil(lambda: pet.window._watch.locked, timeout=5000)
    assert not pet.window.anim_timer.isActive() and pet.window._lock_timer.isActive()
    assert pet.sim.is_paused

    pet.window._lock_timer.setInterval(40)  # 别真等三秒
    locked[0] = False
    qtbot.waitUntil(lambda: not pet.sim.is_paused, timeout=5000)
    assert pet.window.anim_timer.isActive() and not pet.window._lock_timer.isActive()


def test_the_volume_setting_reaches_the_sound_player(make_app):
    pet, _clk = make_app(cfg={"sound": {"volume": 0.25}})
    assert pet.player.volume == 0.25
    pet.apply_settings(
        replace(pet.config, sound=replace(pet.config.sound, volume=0.6)), pet.sim.muted
    )
    assert pet.player.volume == 0.6


# ---------------------------------------------------------------- 自动检查新版本
class Hook:
    """够用的假信号：只认 connect 和 emit。"""

    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *args):
        for slot in list(self._slots):
            slot(*args)


@pytest.fixture
def fake_update_worker(monkeypatch):
    """代替 UpdateWorker：不起线程、不联网，只把造出来的每一个记下来。"""
    from deskling.ui import update as update_ui

    made = []

    class Worker:
        def __init__(self, parent=None):
            self.done, self.finished = Hook(), Hook()
            made.append(self)

        def start(self):
            pass

        def deleteLater(self):
            pass

        def wait(self, _ms=None):
            return True

    monkeypatch.setattr(update_ui, "UpdateWorker", Worker)
    return made


def asked_in(pet):
    """排着的那次自动检查还要等多久（毫秒）；没排就是 None。"""
    timer = pet._update_timer
    return None if timer is None else timer.interval()


def stamped(home, when):
    """在主目录里记下「上一次自动检查是 when」。"""
    write_last_attempt(home / paths.CACHE_DIR / AUTO_CHECK_FILE, when)


RELEASE_PAGE = "https://github.com/kalvan2026/deskling/releases/latest"


def test_auto_update_waits_two_minutes_then_asks_once_a_day(make_app, fake_update_worker, home):
    pet, clk = make_app(cfg={"update": {"auto_check": True}})
    assert fake_update_worker == [] and asked_in(pet) == 120_000, "先等两分钟，这会儿还没联网"
    stamp_file = home / paths.CACHE_DIR / AUTO_CHECK_FILE

    clk.advance(120)
    pet._auto_update_check()  # 定时器到点了
    assert len(fake_update_worker) == 1, "到点了，问一次"
    assert read_last_attempt(stamp_file) == clk(), "联网之前先记下「今天问过了」"
    assert asked_in(pet) is None, "还在问：这会儿不排别的"

    fake_update_worker[-1].done.emit(UpdateInfo(VERSION, "99.0.0", True, RELEASE_PAGE), True)
    assert asked_in(pet) == 86_400_000, "问完了才排下一次：明天这个时候"


def test_restarting_several_times_a_day_still_asks_only_once(make_app, fake_update_worker, home):
    stamped(home, EVE - 3600)  # 一小时前问过一次
    for _ in range(3):  # 这一小时里重启了三次
        pet, _clk = make_app(cfg={"update": {"auto_check": True}})
        assert asked_in(pet) == 23 * 3600 * 1000, "等到离上次够 24 小时，不从现在起再数一天"
        pet._auto_update_check()  # 就算排着的定时器被什么东西提前触发了
        assert fake_update_worker == [], "还没到点：重启也不问"
        assert asked_in(pet) == 23 * 3600 * 1000


def test_a_failed_ask_still_counts_for_the_day(make_app, fake_update_worker, home):
    pet, clk = make_app(cfg={"update": {"auto_check": True}}, tray=True)
    clk.advance(120)
    pet._auto_update_check()
    assert asked_in(pet) is None
    fake_update_worker[-1].done.emit("网络不通", False)
    assert pet.tray._update is None, "问失败了：托盘里什么都不多出来"
    assert asked_in(pet) == 86_400_000

    clk.advance(3600)
    pet._auto_update_check()
    assert len(fake_update_worker) == 1, "断网、GitHub 忙，都不该让它一天里反复去问"
    assert asked_in(pet) == 23 * 3600 * 1000


def test_only_a_new_version_shows_up_in_the_tray(make_app, fake_update_worker):
    pet, clk = make_app(cfg={"update": {"auto_check": True}}, tray=True)
    clk.advance(120)
    pet._auto_update_check()
    fake_update_worker[-1].done.emit(UpdateInfo(VERSION, VERSION, False, RELEASE_PAGE), True)
    assert pet.tray._update is None, "已经是最新：安安静静，什么都不提示"

    clk.advance(24 * 3600)
    pet._auto_update_check()
    fake_update_worker[-1].done.emit(UpdateInfo(VERSION, "99.0.0", True, RELEASE_PAGE), True)
    assert pet.tray._update == ("99.0.0", RELEASE_PAGE), "有新版本：托盘菜单里多一行"


def test_switching_it_off_within_the_first_two_minutes_means_it_never_asks(
    make_app, fake_update_worker
):
    pet, _clk = make_app(cfg={"update": {"auto_check": True}})
    timer = pet._update_timer
    assert timer is not None and timer.isActive() and timer.isSingleShot()

    pet.apply_settings(
        replace(pet.config, update=replace(pet.config.update, auto_check=False)), pet.sim.muted
    )
    assert pet._update_timer is None and not timer.isActive(), "排着的那一次取消了"
    pet._auto_update_check()  # 万一还有谁调它
    assert fake_update_worker == [], "关了开关之后一次都不联网"


def test_the_switch_off_by_default_and_on_from_the_settings(make_app, fake_update_worker):
    pet, _clk = make_app()
    assert asked_in(pet) is None, "默认关着：什么都不排"
    pet.apply_settings(
        replace(pet.config, update=replace(pet.config.update, auto_check=True)), pet.sim.muted
    )
    assert asked_in(pet) == 120_000, "打开开关：两分钟后问第一次"
    pet.apply_settings(pet.config, pet.sim.muted)  # 别的设置保存了一次，开关没动
    assert asked_in(pet) == 120_000


def test_the_timer_really_reaches_the_check(make_app, fake_update_worker, qtbot):
    pet, clk = make_app(cfg={"update": {"auto_check": True}})
    clk.advance(120)  # 假时钟先走到点，定时器只是个闹钟
    pet._update_timer.start(20)  # 别真等两分钟
    qtbot.waitUntil(lambda: len(fake_update_worker) > 0, timeout=3000)
    assert len(fake_update_worker) == 1, "闹钟一响就去问"
    fake_update_worker[-1].done.emit(UpdateInfo(VERSION, VERSION, False, RELEASE_PAGE), True)
    assert asked_in(pet) == 86_400_000, "问完又排了下一次"


def test_quitting_cancels_the_next_ask_and_waits_for_one_still_running(
    make_app, fake_update_worker
):
    pet, clk = make_app(cfg={"update": {"auto_check": True}})
    clk.advance(120)
    pet._auto_update_check()
    waits = []
    fake_update_worker[-1].wait = lambda ms: waits.append(ms) or True
    pet._on_quit()
    assert len(waits) == 1 and 8_000 < waits[0] <= 12_000, "问一次最多 8 秒：等它问完再退"
    assert pet._update_timer is None and asked_in(pet) is None


# ---------------------------------------------------------------- 启动的时候，什么都不抢在走进来前面
def test_a_story_that_was_due_waits_for_it_to_walk_in_and_say_hello_first(make_app, monkeypatch):
    """启动那一下正巧有一段早就该讲的：也要等它从屏幕边上走进来、招呼说完。
    半道上被拦下来的话，它就停在屏幕边上，站定之后的事也全没了。"""
    timers = _capture_timers(monkeypatch)
    pet, clk = make_app(now=DAY_AFTER, state=_an_hour_of_company(DAY_AFTER))
    lines = said(pet)
    entered = []
    pet.bus.subscribe("pet.entered", entered.append)
    assert pet.sim.story_due("rest", clk()) is not None, "今天确实有一段该讲的"

    pet._walk_in()
    pet.window.start()
    tick(pet, clk, seconds=0.5)  # 启动后的第一拍：维护检查只记下时间
    tick_until(pet, clk, lambda: entered, limit=5.0)
    tick(pet, clk, seconds=2.0)
    assert pet.sim.story.playing is None and len(lines) == 1, "招呼说完了，没有别的话来顶它"
    assert [ms for ms, _fn in timers if ms < 10_000] == [3000]

    _arrival_timer(timers)()
    assert pet.sim.in_scene and pet.sim.story.playing.id == "ch1_first_hour"


def test_on_a_festival_day_the_festival_hello_gets_said_in_full_too(make_app, monkeypatch):
    timers = _capture_timers(monkeypatch)
    pet, clk = make_app(now=EVE)
    lines = said(pet)
    entered = []
    pet.bus.subscribe("pet.entered", entered.append)

    pet._walk_in()
    pet.window.start()
    tick_until(pet, clk, lambda: entered, limit=5.0)
    tick(pet, clk, seconds=2.0)
    assert len(lines) == 1 and pet.sim.story.playing is None, "见面那句节日话说完整了"

    _arrival_timer(timers)()
    assert pet.sim.in_scene, "站定了、喘匀了，过节的那一段才开讲"


# ---------------------------------------------------------------- 梦
def _known_for_a_while(pet) -> None:
    """把羁绊直接提到「眼熟」：要熟到这一步，睡着才有的可梦。"""
    pet.sim.bond.points = 600


def test_it_dreams_of_what_you_two_did_that_day_each_thing_once_it_knows_you(make_app):
    pet, clk = make_app(now=MARCH)
    pet.sim.stats.record_chat(clk())
    assert pet._dream_for(()) is None, "刚认识：还不到有什么可梦的时候"

    _known_for_a_while(pet)
    assert pet._dream_for(()) == Dream("chat")
    assert pet._dream_for(("chat",)) is None, "一件事只梦一遍；都梦过了就踏实睡"

    pet.sim.stats.record_pomodoro(clk())
    pet.sim.stats.record_pat(clk())
    assert pet._dream_for(("chat",)) == Dream("pomodoro", 1), "一起专注过的番茄钟排在最前头"
    for _ in range(4):
        pet.sim.stats.record_pat(clk())
    assert pet._dream_for(("chat", "pomodoro")) == Dream("pat"), "这天被摸够五下，才梦得到摸头"
    assert pet._dream_for(("chat", "pomodoro", "pat")) is None


def test_after_midnight_it_dreams_of_the_day_that_just_ended(make_app):
    pet, clk = make_app(now=_at(3, 1, 23))
    _known_for_a_while(pet)
    pet.sim.stats.record_chat(clk())
    clk.now = _at(3, 2, 2)
    assert pet._dream_for(()) == Dream("chat"), "后半夜：梦的是刚过去的那一天"

    pet.sim.stats.record_feed(clk())
    assert pet._dream_for(()) == Dream("feed"), "新的一天有了自己的事，就梦新的事"
    assert pet._dream_for(("feed",)) is None, "不回头去翻前一天的旧账"


def test_what_it_brought_you_is_dreamed_that_night_only(make_app):
    pet, clk = make_app(now=MARCH)
    _known_for_a_while(pet)
    assert pet.sim.collection.add("bug", clk())
    assert pet._dream_for(()) == Dream("fetch")
    clk.now += 86400
    assert pet._dream_for(()) is None, "叼回来那件事，只当天梦"


def test_while_it_sits_on_a_secret_it_sometimes_dreams_of_that_silhouette(make_app):
    pet, clk = make_app(
        now=MARCH, state={"story": {"seen": ["ch3_left", "ch3_name", "ch3_secret"]}}
    )
    _known_for_a_while(pet)
    assert pet.sim.story.waiting(), "第三章讲完、第四章还没来：它有事没告诉你"
    assert pet._dream_for(()) is None, "当天一件可梦的事都没有：不为了那个剪影硬造一个梦"

    for _ in range(5):
        pet.sim.stats.record_pat(clk())
    pet._dream_rng = random.Random(1)  # 掷出来的是「梦见它」
    assert pet._dream_for(()) == Dream("echo")
    assert pet._dream_for(("echo",)) == Dream("pat"), "一晚只出现一次"
    pet._dream_rng = random.Random(0)  # 掷出来的是「照旧」
    assert pet._dream_for(()) == Dream("pat")


# ---------------------------------------------------------------- 喂它吃的
def test_feeding_wakes_it_up_and_clears_a_riddle_out_of_the_way(make_app, qtbot):
    pet, clk = make_app(now=LANTERN)
    lines = said(pet)
    pet.window.set_hidden(False)
    pet.sim.manual_sleep(clk())
    assert pet.sim.state == "sleep"
    pet.feed("tangyuan", "🍡")
    assert pet.window.isVisible() and pet.sim.state != "sleep", "睡着的话，叫醒它吃"
    qtbot.waitUntil(lambda: "甜甜的，团团圆圆" in lines, timeout=4000)

    assert pet.start_riddle() is True and pet.sim.in_riddle
    pet.feed("tangyuan", "🍡")
    assert not pet.sim.in_riddle, "吃的来了，灯谜先收起"


def test_the_food_menu_is_its_own_and_puts_the_festival_dishes_on_top(make_app):
    pet, clk = make_app(now=MARCH)
    pet.window.show()

    def ids() -> list:
        return [food_id for food_id, _name, _icon in pet.feed_items()]

    assert ids() == ["crumbs", "worm", "corn", "rice_ball", "chili"], "鸭哥哥自己那几样"
    pet.sim.set_character("cat")
    assert ids() == ["dried_fish", "treat", "freeze_dried", "catnip", "lemon"], "换了角色，菜单也换"
    pet.sim.set_character("penguin")
    everyday = ids()
    assert everyday == ["fish", "krill", "ice_cube", "cookie", "squid"]
    assert all(name and icon for _f, name, icon in pet.feed_items()), "每一样都有名字、有图标"

    clk.now = EVE
    assert ids() == ["fish", "tangyuan", "dumpling"] + everyday[1:], (
        "过年那几样排在前头；和平时重样的（企鹅的小鱼）不列两遍"
    )
    clk.now = LANTERN
    assert ids() == ["tangyuan"] + everyday, "元宵只多一碗汤圆"

    assert pet.set_focus(True) and pet.feed_items() == [], "它专心陪着你的时候，不列吃的"
    assert not pet.set_focus(False) and pet.feed_items(), "不专注了，菜单就回来"


def test_in_quiet_hours_it_does_not_start_a_riddle(make_app):
    """免打扰时段里它不主动开口：灯谜不列、也开不了。吃的照旧列着——那是你要喂它。"""
    pet, clk = make_app(
        now=LANTERN, cfg={"behavior": {"quiet_hours_start": "00:00", "quiet_hours_end": "23:59"}}
    )
    pet.window.show()
    assert pet.extra_items() == [] and pet.feed_items()
    assert pet.start_riddle() is False and not pet.sim.in_riddle


# ---------------------------------------------------------------- 此刻才有的几样
def test_the_extra_menu_entries_come_with_the_day_and_stay_while_there_is_something_to_show(
    make_app,
):
    pet, clk = make_app(now=MARCH)

    def names() -> list:
        return [text for _icon, text, _do in pet.extra_items()]

    assert names() == [], "平平常常的一天：没有多出来的东西"

    clk.now = LANTERN
    assert names() == ["猜灯谜"]
    assert pet.sim.collection.add("bug", clk())
    assert names() == ["猜灯谜", "它的收藏册"], "叼回来过东西，收藏册才出现"
    assert pet.extra_items()[1][2] == pet.show_collection

    clk.now = MARCH
    assert names() == ["它的收藏册"], "过了那一天灯谜就没了；收藏册是攒起来的，一直在"


# ---------------------------------------------------------------- 心意卡
def test_on_valentines_day_it_writes_you_a_note_once_and_you_can_read_it_again(make_app, home):
    pet, clk = make_app(now=VALENTINE)
    lines = said(pet)
    assert pet._hand_note_card(clk()) is False and pet._note_card is None, "藏着的时候不递"

    pet.window.show()
    assert pet._hand_note_card(clk()) is True
    assert lines == ["写了一张给你，收好"]
    note = pet._note_card
    assert note is not None and note.isVisible()
    assert pet._hand_note_card(clk()) is False and pet._note_card is note, "一天只给一次"
    assert [text for _i, text, _do in pet.extra_items()] == ["今天的心意卡"]
    pet._persist()
    assert saved_state(home)["festivals"]["card_days"] == ["2027-02-14"], "「今年给过了」记下来"

    again, clk2 = make_app(now=VALENTINE)  # 同一天你重启了程序
    again.window.show()
    assert again._hand_note_card(clk2()) is False and again._note_card is None, (
        "它还认得：今天已经给过了"
    )
    assert [text for _i, text, _do in again.extra_items()] == ["今天的心意卡"]
    again.extra_items()[0][2]()
    assert again._note_card is not None and again._note_card.isVisible(), "想回看还看得到"


def test_the_note_waits_for_a_moment_when_it_does_not_get_in_the_way(make_app, home):
    """免打扰时段、你把它藏着、它暂停了、正在讲故事：都先不递，等下一回。"""
    pet, clk = make_app(
        now=VALENTINE, cfg={"behavior": {"quiet_hours_start": "13:00", "quiet_hours_end": "15:00"}}
    )
    pet.window.show()
    assert pet._hand_note_card(clk()) is False, "免打扰时段里不打扰"

    clk.now = _at(2, 14, 16)
    pet.window.hide()
    assert pet._hand_note_card(clk()) is False
    pet.window.show()
    pet.sim.pause()
    assert pet._hand_note_card(clk()) is False
    pet.sim.resume(clk())
    assert pet.sim.start_scene(pet.sim.story.find("ch2_blank"), clk())
    assert pet._hand_note_card(clk()) is False, "正在讲故事：这一张等故事讲完"
    assert pet.festivals.to_dict()["card_days"] == [], "没递出去就不算给过"

    pet.sim.cancel_scene()
    assert pet._hand_note_card(clk()) is True and pet._note_card is not None


def test_left_running_over_night_it_still_gets_its_note_on_the_day(make_app):
    pet, clk = make_app(now=_at(2, 13, 23))
    pet.window.show()
    tick(pet, clk, seconds=3)
    assert pet._note_card is None, "前一天晚上：什么都还没有"

    clk.now = VALENTINE
    tick(pet, clk, seconds=21)  # 日常检查的下一轮
    assert pet._note_card is not None and pet._note_card.isVisible()


# ---------------------------------------------------------------- 劳动节
def test_on_may_day_it_awards_the_medal_then_hands_you_the_card(make_app, home):
    """05-01：先发奖章（一句它的话），下一回再递那张可以存的卡片。都在当天。"""
    pet, clk = make_app(now=MAY_DAY)
    lines = said(pet)

    pet.window.show()
    assert pet._hand_note_card(clk()) is True
    assert lines == ["勤劳奖章，给你的"], "先发奖章：一句它的话，卡不抢同一个气泡"
    assert pet._note_card is None
    pet._persist()
    assert saved_state(home)["festivals"]["rewards"] == ["diligence_medal"], "奖章记下来"
    assert saved_state(home)["festivals"]["card_days"] == [], "卡还没递出去"

    assert pet._hand_note_card(clk()) is True
    assert lines == ["勤劳奖章，给你的", "写了一张给你，收好"]
    note = pet._note_card
    assert note is not None and note.isVisible()
    assert note._card.title == "五月一日", "今天递的是奖章卡片，不是情人节那张"
    pet._persist()
    assert saved_state(home)["festivals"]["card_days"] == ["2027-05-01"]

    # 奖章在收藏册「它送你的」那一组里
    pet.show_collection()
    labels = [
        label.text() for tile in pet._collection.tiles() for label in tile.findChildren(QLabel)
    ]
    assert "勤劳奖章" in labels and "🏅" in labels

    again, clk2 = make_app(
        now=MAY_DAY, state=json.loads((home / paths.STATE_FILE).read_text(encoding="utf-8"))
    )
    again.window.show()
    assert again._hand_note_card(clk2()) is False, "都给过了：奖章一生一枚，卡一天一张"


def test_the_medal_waits_for_a_moment_like_the_card_does(make_app):
    """藏着的时候奖章也不发：挑的是同一个不打扰的时候。"""
    pet, clk = make_app(now=MAY_DAY)
    lines = said(pet)
    assert pet._hand_note_card(clk()) is False and lines == [], "藏着的时候不发"

    pet.window.show()
    assert pet._hand_note_card(clk()) is True and lines == ["勤劳奖章，给你的"]


def test_no_medal_the_day_before_or_after(make_app, home):
    """只在 05-01 当天：假日期测试。"""
    for day in (_at(4, 30), _at(5, 2)):
        pet, clk = make_app(now=day)
        pet.window.show()
        lines = said(pet)
        assert pet._hand_note_card(clk()) is False
        assert lines == []
        pet._persist()
        assert saved_state(home)["festivals"].get("rewards", []) == []
        assert saved_state(home)["festivals"].get("card_days", []) == []


# ---------------------------------------------------------------- 小窗不挡事
def test_the_collection_and_the_note_are_small_windows_that_do_not_block_anything(make_app):
    pet, clk = make_app(now=VALENTINE)
    pet.window.show()
    pet.sim.collection.add("bug", clk())
    assert pet._hand_note_card(clk())
    note = pet._note_card
    assert note.windowModality() == Qt.WindowModality.NonModal

    pet.show_collection()
    book = pet._collection
    pet.sim.collection.add("leaf", clk())  # 开着的时候它又叼回来一件
    pet.show_collection()
    assert pet._collection is book and book.isVisible(), "已经开着：换成此刻的样子"
    assert note.isVisible(), "两个小窗各开各的"

    book.close()
    assert pet._collection is None
    pet.show_collection()
    assert pet._collection is not book, "关掉再开：重新搭一个，内容永远是此刻的"
    note.close()
    assert pet._note_card is None


# ---------------------------------------------------------------- 给它打扮
def test_what_you_pick_in_the_wardrobe_is_worn_at_once_and_still_there_next_time(make_app, home):
    pet, clk = make_app()
    win = pet.window
    win.show()
    tick(pet, clk)
    assert win._accessories == ("red_scarf",), "过年这几天围巾是它自己戴的"
    assert "outfit" not in saved_state(home), "还没挑过：存档里不多这一段"

    assert pet._menu_hooks()["open_wardrobe"] == pet.show_wardrobe, "右键菜单那一项通到衣柜"
    pet.show_wardrobe()
    closet = pet._wardrobe
    assert closet is not None and closet.isVisible()
    assert closet.windowModality() == Qt.WindowModality.NonModal

    assert pet.sim.wear("head", "santa_hat", clk())
    assert win._accessories == ("red_scarf", "santa_hat"), "戴上什么马上换，不用等下一轮检查"
    assert saved_state(home)["outfit"] == {"head": "santa_hat"}, "挑了就落盘"
    assert not pet.sim.wear("head", "lantern", clk()), "小灯笼是节日的：挑不了"
    assert win._accessories == ("red_scarf", "santa_hat")

    assert pet.set_festivals(False)
    assert win._accessories == ("santa_hat",), "节日的小物收了，你挑的那件还在"
    assert pet.set_festivals(True)

    pet.show_wardrobe()
    assert pet._wardrobe is closet, "已经开着：不重开一个"
    closet.close()
    assert pet._wardrobe is None
    pet.show_wardrobe()
    assert pet._wardrobe is not closet
    assert pet._wardrobe.isVisible()


def test_the_album_aggregates_the_save_and_a_removal_sticks(make_app, home):
    """回忆相册从存档里聚合（领养那天是第一条）；在相册里删掉一条，
    记号落进存档，重开一个相册它也不再出现。"""
    pet, clk = make_app()
    pet.window.show()
    tick(pet, clk)

    assert pet._menu_hooks()["show_album"] == pet.show_album, "右键菜单那一项通到相册"
    pet.state.adopted_at = "2026-01-01T09:00:00"
    pet.show_album()
    album = pet._album
    assert album is not None and album.isVisible()
    assert album.windowModality() == Qt.WindowModality.NonModal
    assert album.rows()[0].entry_id() == "adopt"

    (button,) = album.rows()[0].findChildren(QPushButton)
    button.click()
    pet._persist()
    assert saved_state(home)["album"]["hidden"] == ["adopt"], "删除同步进了存档"
    assert all(row.entry_id() != "adopt" for row in album.rows()), "开着的相册立刻少这一行"

    album.close()
    assert pet._album is None
    pet.show_album()
    fresh = pet._album
    assert all(row.entry_id() != "adopt" for row in fresh.rows()), "删掉的不回来"
    fresh.close()


def test_the_achievements_page_shows_what_the_save_says(make_app, home):
    """小徽章页只摆存档里已得的（不提示进度）；记号落在存档的 achievements 段。"""
    pet, clk = make_app()
    pet.window.show()
    tick(pet, clk)

    assert pet._menu_hooks()["show_achievements"] == pet.show_achievements, (
        "右键菜单那一项通到成就页"
    )
    pet.sim.achievements.add("night_owl", "2026-01-05")
    pet.show_achievements()
    page = pet._achievements_page
    assert page is not None and page.isVisible()
    assert page.windowModality() == Qt.WindowModality.NonModal
    assert "夜猫子同伴" in page.badges()[0].text()

    pet._persist()
    assert saved_state(home)["achievements"]["got"]["night_owl"] == "2026-01-05"
    page.close()
    assert pet._achievements_page is None


def test_the_portrait_dialog_draws_from_the_stats_it_already_keeps(make_app, home):
    """「它眼里的你」从陪伴统计现算（不新采集）；窗口非模态，关了字段清掉。"""
    pet, clk = make_app()
    pet.window.show()
    tick(pet, clk)

    assert pet._menu_hooks()["show_portrait"] == pet.show_portrait, "右键菜单那一项通到画像"
    pet.show_portrait()
    page = pet._portrait
    assert page is not None and page.isVisible()
    assert page.windowModality() == Qt.WindowModality.NonModal
    assert "眼里的你" in page._title.text()
    page.close()
    assert pet._portrait is None


# ---------------------------------------------------------------- 备份与迁移
def test_backup_and_queue_import_through_the_app(make_app, tmp_path):
    """设置里那两个按钮背后的路：备份写成带密码的文件；导入解开排进队，现在的留底。"""
    pet, clk = make_app()
    pet.window.show()
    tick(pet, clk)
    path = tmp_path / "带走.desklingbak"
    assert pet.backup_to_file(str(path), "pw") is None
    assert path.is_file()

    before = json.loads((pet.home / paths.STATE_FILE).read_text(encoding="utf-8"))
    assert pet.import_from_file(str(path), "pw") is None
    assert (pet.home / "pet.import.json").is_file(), "排进队：下次启动吃掉"
    kept = pet.home / "backups" / "before-import.json"
    assert kept.is_file(), "现在的存档先留了一份"
    assert json.loads(kept.read_text(encoding="utf-8")) == before
    assert pet.import_from_file(str(path), "错的密码") == "import_failed_wrong_pw"
    assert pet.import_from_file(str(tmp_path / "没有.desklingbak"), "pw") == "import_failed_io"


def test_a_queued_import_takes_effect_on_next_launch(make_app, home):
    """上次退出前排下的导入（pet.import.json），这次启动读到的就是它。"""
    incoming = {
        "schema_version": 2,
        "adopted_at": "2026-01-01T09:00:00",
        "pet": {"character": "duck", "name": "新来的"},
        "sound": {"muted": False},
    }
    (home / "pet.import.json").write_text(
        json.dumps(incoming, ensure_ascii=False), encoding="utf-8"
    )
    pet, clk = make_app()
    assert pet.state.name == "新来的" and pet.state.character == "duck"
    assert not (home / "pet.import.json").exists(), "吃掉就删掉"
    assert pet.state.app_version, "启动记下自己的版本"


def test_on_a_festival_day_the_festival_wins_the_spot_and_your_pick_comes_back_after(
    make_app, home
):
    pet, clk = make_app()
    assert pet.sim.wear("head", "santa_hat", clk())
    assert pet.sim.wear("neck", "red_scarf", clk())  # 和它自己戴的是同一条：记下了，这几天看不出来

    # 元宵：头上是它的小灯笼，脖子上还是那条围巾。重启之后你挑的都还在
    lantern_day, clock = make_app(now=LANTERN)
    lantern_day.window.show()
    tick(lantern_day, clock)
    assert lantern_day.sim.outfit == {"head": "santa_hat", "neck": "red_scarf"}
    assert lantern_day.window._accessories == ("red_scarf", "lantern")
    assert saved_state(home)["outfit"] == {"head": "santa_hat", "neck": "red_scarf"}

    # 年味散了：节日的都摘了，换回你挑的
    march, later = make_app(now=MARCH)
    march.window.show()
    tick(march, later)
    assert march.window._accessories == ("red_scarf", "santa_hat")

    assert march.sim.take_off("head", later()) and march.sim.take_off("neck", later())
    assert march.window._accessories == ()
    assert "outfit" not in saved_state(home), "摘光了：存档里不留这一段"
    assert not march.sim.take_off("head", later()), "本来就什么都没挑"


# ---------------------------------------------------------------- 隐私中心删了之后
def test_what_you_delete_in_the_privacy_center_is_gone_from_its_head_and_the_save_file(
    make_app, home, monkeypatch
):
    pet, clk = make_app(now=VALENTINE)
    pet.window.show()
    pet._on_ask("我叫小林，明天要交周报")
    assert pet.sim.collection.add("bug", clk())
    assert pet._hand_note_card(clk()), "过节的记录里有它的份"
    assert pet.sim.start_scene(pet.sim.story.find("ch2_blank"), clk()) and pet.sim.in_scene
    pet.sim.bond.points = 900

    released = []
    monkeypatch.setattr(app.logging_setup, "release_log_files", lambda: released.append(True))
    pet._on_before_delete(["story", "memory"])
    assert released == [], "不删日志，就不用让出日志文件"
    pet._on_before_delete(["cache", "logs"])
    assert released == [True], "正要删日志：先让出日志文件，不然前脚删、后脚又写出一个"

    pet._on_data_deleted(["story", "memory", "collection", "bond", "chat"])
    assert not pet.sim.in_scene and not pet.sim.story.has_progress(), "正讲的那段停下，从头再来"
    assert pet.memories() == [] and pet.sim.owner_name == ""
    assert pet.sim.collection.count == 0 and pet.sim.bond.points == 0
    assert not (home / paths.CHAT_HISTORY_FILE).exists()
    pet._persist()  # 下一回存盘不会把删掉的又写回去
    saved = saved_state(home)
    assert "story" not in saved and "collection" not in saved and saved["bond"]["points"] == 0
    assert saved["memory"]["items"] == []

    pet._on_data_deleted(["festivals"])
    assert pet.festivals.to_dict()["card_days"] == [] and not pet._card_day_today(clk()), (
        "过节的记录也清了"
    )


# ---------------------------------------------------------------- 全局快捷键
def _palette_labels(pet) -> set:
    """此刻命令面板里列着的名字。"""
    palette = pet._palette
    assert palette is not None and palette.isVisible()
    return {palette.list.item(i).text() for i in range(palette.list.count())}


def test_global_hotkeys_stay_off_until_you_turn_them_on_and_then_do_what_you_asked(
    make_app, monkeypatch
):
    backend = FakeBackend()
    monkeypatch.setattr(app.PetApp, "hotkey_backend", backend)
    pet, clk = make_app()
    patted = []
    pet.bus.subscribe("pet.patted", patted.append)
    assert backend.calls == [] and pet.hotkeys.active == {}, "默认关着：一个组合键也不向系统要"

    pet._apply_hotkeys(
        replace(
            pet.config.hotkeys,
            enabled=True,
            come="Ctrl+Alt+D",
            pat="Ctrl+Alt+P",
            chat="Ctrl+Alt+C",
        )
    )
    assert set(pet.hotkeys.active) == {"come", "pat", "chat", "mute", "palette"} and (
        pet._hotkey_failures == {}
    )
    assert [what for what, _key, _mods in backend.calls] == ["register"] * 5

    pet.window.set_hidden(True)  # 你把它藏在托盘里
    backend.press(parse_combo("Ctrl+Alt+P"))  # 「摸一下」
    assert pet.window.isVisible() and len(patted) == 1, "藏着的时候先请它出来，再摸"
    chat = pet.window.chat
    backend.press(parse_combo("Ctrl+Alt+C"))  # 「和它聊天」
    assert chat.isVisible()
    backend.press(parse_combo("Ctrl+Alt+C"))
    assert not chat.isVisible(), "再按一次收起来"
    assert pet.sim.muted is False
    backend.press(parse_combo("Ctrl+Alt+Shift+M"))  # 「静音」
    assert pet.sim.muted is True, "静音的快捷键：按一下它就安静，再按一下才出声"
    backend.press(parse_combo("Ctrl+Alt+Shift+M"))
    assert pet.sim.muted is False

    # 游戏全屏、勾了「全屏时不触发」的时候：快捷键一个都不响应
    monkeypatch.setattr(
        type(pet._fullscreen_watch), "active", property(lambda _self: True), raising=False
    )
    backend.press(parse_combo("Ctrl+Alt+P"))
    assert len(patted) == 1, "全屏里不摸"
    pet.config = replace(pet.config, hotkeys=replace(pet.config.hotkeys, ignore_fullscreen=False))
    backend.press(parse_combo("Ctrl+Alt+P"))
    assert len(patted) == 2, "不勾「全屏时不触发」：全屏里照常响应"
    pet.config = replace(pet.config, hotkeys=replace(pet.config.hotkeys, ignore_fullscreen=True))
    monkeypatch.setattr(
        type(pet._fullscreen_watch), "active", property(lambda _self: False), raising=False
    )

    # 命令面板：递进去的是右键菜单里就有的那些事，静音那一项的写法跟着此刻的状态走
    monkeypatch.setattr(type(pet), "_palette_spot", lambda self: (10, 10))
    pet._on_hotkey("palette")
    labels = _palette_labels(pet)
    assert "叫它过来" in labels and "不出声" in labels and "藏一会儿" in labels, labels
    pet.sim.set_muted(True)
    pet._on_hotkey("palette")
    labels = _palette_labels(pet)
    assert "出声" in labels and "不出声" not in labels, "静音着的时候，那一项写的是「出声」"
    pet.sim.set_muted(False)

    monkeypatch.setattr(pet, "_cursor_pos", lambda: None)
    pet._on_hotkey("come")
    assert pet.sim.come_x is None, "问不到鼠标在哪儿：它不乱走"
    monkeypatch.setattr(pet, "_cursor_pos", lambda: (300, 500))
    pet._on_hotkey("come")
    assert pet.sim.come_x == 300, "「叫它过来」：朝鼠标所在的屏幕那一边走"

    # 设不上的（写法认不出、被别的程序占着、和别的动作重了）记下来告诉设置窗口，别的不受影响
    shown = []
    pet.settings = SimpleNamespace(show_hotkey_failures=shown.append)
    try:
        backend.taken.add(parse_combo("Ctrl+Alt+P"))
        pet._apply_hotkeys(
            replace(pet.config.hotkeys, enabled=True, come="D", pat="Ctrl+Alt+P", chat="Ctrl+Alt+P")
        )
        assert pet._hotkey_failures == {"come": "bad", "pat": "conflict", "chat": "duplicate"}
        assert shown == [pet._hotkey_failures], "设置窗口开着：没设上的马上告诉它"
        assert set(pet.hotkeys.active) == {"mute", "palette"}, (
            "没设上的那三个不在了；没参与这件事的静音和面板照常登记着"
        )
        assert {combo for combo, _e in backend.handlers.items()} == {
            parse_combo("Ctrl+Alt+Shift+M"),
            parse_combo("Ctrl+Alt+Shift+K"),
        }
    finally:
        pet.settings = None

    pet._apply_hotkeys(replace(pet.config.hotkeys, enabled=False))
    assert pet._hotkey_failures == {} and pet.hotkeys.active == {}, "关掉开关：全部还回去"
    on = replace(pet.config.hotkeys, enabled=True, come="", pat="Ctrl+Alt+Shift+P", chat="")
    pet._apply_hotkeys(on)
    assert set(pet.hotkeys.active) == {"pat", "mute", "palette"}, (
        "没写组合键的动作不登记；写了的照常"
    )
    pet._on_quit()
    assert pet.hotkeys.active == {} and backend.handlers == {}, "走之前把借来的组合键都还回去"


def test_hotkeys_that_failed_to_register_say_why_under_their_rows_in_the_real_settings_window(
    make_app, monkeypatch
):
    """应用层告诉的是真的设置窗口：哪一行没设上、为什么，就写在哪一行下面；
    后来都设上了，那几句收回去，不留一句过期的。"""
    backend = FakeBackend()
    monkeypatch.setattr(app.PetApp, "hotkey_backend", backend)
    # 行内的提示只有这个系统支持全局快捷键时才说；Linux 上整个功能都没有。
    # 这里测的是「登记失败要说清原因」这条链，与平台无关，按支持的垫
    monkeypatch.setattr(pet_platform, "hotkey_supported", lambda: True)
    pet, _clk = make_app()
    pet.open_settings()
    dialog = pet.settings
    dialog.hotkeys_on.blockSignals(True)  # 只翻开关，不排保存：登记是这里手动做的
    dialog.hotkeys_on.setChecked(True)
    dialog.hotkeys_on.blockSignals(False)
    dialog._sync_hotkey_rows()
    notes = dialog._hotkey_notes
    assert all(note.isHidden() for note in notes.values()), "还没登记过，谁也别先说"

    backend.taken.add(parse_combo("Ctrl+Alt+P"))
    pet._apply_hotkeys(
        replace(pet.config.hotkeys, enabled=True, come="D", pat="Ctrl+Alt+P", chat="Ctrl+Alt+P")
    )
    assert "写法认不出来" in notes["come"].text() and not notes["come"].isHidden()
    assert "已经被占用了" in notes["pat"].text() and not notes["pat"].isHidden()
    assert "同一个组合键" in notes["chat"].text() and not notes["chat"].isHidden()

    backend.taken.clear()  # 那个组合键腾出来了，三行也都改对了
    pet._apply_hotkeys(
        replace(
            pet.config.hotkeys,
            enabled=True,
            come="Ctrl+Alt+D",
            pat="Ctrl+Alt+Shift+P",
            chat="Ctrl+Alt+C",
        )
    )
    assert pet._hotkey_failures == {} and set(pet.hotkeys.active) == {
        "come",
        "pat",
        "chat",
        "mute",
        "palette",
    }
    assert all(note.isHidden() for note in notes.values()), "都设上了：那几句收回去"


# ---------------------------------------------------------------- 字号、高对比、诊断报告
def test_a_bigger_text_and_high_contrast_reach_the_pet_and_the_windows_that_are_open(make_app):
    pet, clk = make_app(now=VALENTINE)
    pet.window.show()
    pet.sim.collection.add("bug", clk())
    assert pet._hand_note_card(clk())
    pet.show_collection()
    pet.show_wardrobe()
    book, note, closet = pet._collection, pet._note_card, pet._wardrobe
    assert pet.window._bubble_extra == 0 and not pet.window._high_contrast

    try:
        pet.apply_settings(
            replace(pet.config, ui=replace(pet.config.ui, text_size="l", high_contrast=True)),
            pet.sim.muted,
        )
        assert pet.window._bubble_extra == 17 and pet.window._high_contrast
        assert pet._collection is book and pet._note_card is note and pet._wardrobe is closet, (
            "开着的小窗不关，跟着换"
        )
        assert fonts.text_factor() == pytest.approx(1.17)

        pet.apply_settings(
            replace(
                pet.config,
                ui=replace(pet.config.ui, language="en", text_size="l", high_contrast=True),
            ),
            pet.sim.muted,
        )
        assert note.windowTitle() == "A little note", "换了语言，开着的小窗也跟着换"
        assert closet.windowTitle() == "Dress it up"
        assert book.windowTitle() == "Pudding's collection" or "collection" in book.windowTitle()
    finally:
        fonts.set_text_size("m")  # 字号是全局的：别留给下一个测试


def test_the_check_report_tells_how_the_interface_is_set_up(make_app, home):
    pet, _clk = make_app()
    report = app.describe(home, pet.config)
    assert "界面: 语言 zh；字号 中；高对比 关；全局快捷键 关" in report

    hotkeys = replace(pet.config.hotkeys, enabled=True, come="Ctrl+Alt+D", pat=" ", chat="")
    ui = replace(pet.config.ui, text_size="l", high_contrast=True)
    report = app.describe(home, replace(pet.config, ui=ui, hotkeys=hotkeys))
    assert "界面: 语言 zh；字号 大；高对比 开；全局快捷键 开（叫它过来 Ctrl+Alt+D）" in report

    # 报告贴进 issue 之后，读的人要能在自己设置的「快捷键」页上找到是哪一栏：
    # 动作名和那一页的标签是同一份，照着翻译表核对，别各写各的
    catalog = json.loads((paths.resource("i18n") / "zh.json").read_text(encoding="utf-8"))
    hotkeys = replace(hotkeys, pat="Ctrl+Alt+P", chat="Ctrl+Alt+C")
    report = app.describe(home, replace(pet.config, hotkeys=hotkeys))
    assert (
        "全局快捷键 开（{} Ctrl+Alt+D，{} Ctrl+Alt+P，{} Ctrl+Alt+C）".format(
            catalog["set_hotkey_come"], catalog["set_hotkey_pat"], catalog["set_hotkey_chat"]
        )
        in report
    )


def test_flipping_the_systems_reduce_motion_switch_is_followed_without_a_restart(
    make_app, monkeypatch
):
    switch = [False]  # 系统设置里「减弱动态效果」现在开着没有
    monkeypatch.setattr(pet_window.platform, "reduce_motion_enabled", lambda: switch[0])
    pet, clk = make_app()
    assert not pet.window._reduced_motion and not pet.sim.reduced_motion

    switch[0] = True  # 你去了系统设置，把它打开
    tick(pet, clk, 19.0)
    assert not pet.window._reduced_motion, "还没到下一轮日常检查"
    tick(pet, clk, 2.0)
    assert pet.window._reduced_motion and pet.sim.reduced_motion, "二十秒内跟上，不用重启"

    switch[0] = False  # 又关了
    tick_until(pet, clk, lambda: not pet.window._reduced_motion, limit=30.0)
    assert not pet.sim.reduced_motion


# ---------------------------------------------------------------- 领养、改名
def _finish_with(pet, dialog, name, plus=None):
    """在领养的小窗里起了名、（要的话）挑一头性子。"""
    dialog._name._edit.setText(name)  # noqa: SLF001
    if plus is not None:
        dialog._temper.rows()[0]._plus.setChecked(plus)  # noqa: SLF001


def test_the_first_time_it_opens_the_adoption_once_it_has_walked_in(make_app, home, monkeypatch):
    timers = _capture_timers(monkeypatch)
    pet, clk = make_app()
    lines = said(pet)
    assert pet.state.introduced is False
    assert saved_state(home)["pet"]["introduced"] is False, "没办过领养：存档里先记上一笔"

    pet.window.show()
    assert pet._adoption is None, "还没走到老地方：先不开"
    pet.bus.emit("pet.entered", clk())
    dialog = pet._adoption
    assert dialog is not None and dialog.isVisible()
    assert dialog.windowModality() == Qt.WindowModality.NonModal, "开着也不挡着逗它"
    delays = [ms for ms, _fn in timers if ms < 10_000]
    assert delays == [3000], "开领养的小窗不另排定时器：开场剧情照旧三秒后"

    penguin = next(
        tile for tile in dialog.tiles() if (tile.character_id, tile.variant_id) == ("penguin", "f")
    )
    penguin.click()
    assert (pet.sim.character_id, pet.sim.variant) == ("penguin", "f"), "点哪一格，屏幕上就是哪只"
    assert saved_state(home)["pet"]["character"] == "penguin"
    lines.clear()
    _finish_with(pet, dialog, "  皮皮  ", plus=True)
    dialog.accept()  # 三页走完，「就是它了」
    assert pet._adoption is None and pet.state.introduced
    assert saved_state(home)["pet"] == {"character": "penguin", "variant": "f", "name": "皮皮"}
    assert saved_state(home)["personality"] == {"clingy": START_OFFSET}, "挑的性子落进存档"
    assert lines == ["皮皮，请多指教"], "它开口就这么叫自己"
    role = pet.sim.character.role_name(pet.sim.variant)
    prompt = build_system_prompt(pet.conversation._role_name())
    assert f"名叫「皮皮」的{role}" in prompt, "AI 那边也按这个名字认它"
    pet.show_companion_card()
    assert pet._card_dialog._pet_name == "皮皮", "陪伴卡上也是这个名"  # noqa: SLF001

    pet.bus.emit("pet.entered", clk())  # 再走进来一回：不再来
    assert pet._adoption is None
    again, clk2 = make_app()  # 重启：也不再来，名字还在
    assert again.state.introduced and again.state.name == "皮皮"
    assert again.sim.character_id == "penguin"
    assert again.sim.personality.value("clingy") == START_OFFSET, "挑的性子重启后还在"
    again.window.show()
    again.bus.emit("pet.entered", clk2())
    assert again._adoption is None


def test_skipping_the_adoption_leaves_a_pet_that_works_and_never_comes_back(make_app, home):
    pet, clk = make_app()
    lines = said(pet)
    pet.window.show()
    pet.show_adoption()
    pet._adoption.reject()  # 「先这样」
    assert pet._adoption is None and pet.state.introduced
    assert saved_state(home)["pet"] == {"character": "duck", "variant": "f"}, "默认那只，没起名"
    assert "personality" not in saved_state(home), "没挑性子：什么都不多存"
    assert lines == ["那我先住下啦"]
    pet.show_adoption()
    assert pet._adoption is None, "办过一回就不再来"
    again, _clk = make_app()
    again.window.show()
    again.show_adoption()
    assert again._adoption is None and again.state.introduced


def test_what_you_picked_before_skipping_still_counts(make_app, home):
    """哪一页上点「先这样」都行：跳之前换了谁、起了名、挑了性子，都算数。"""
    pet, clk = make_app()
    lines = said(pet)
    pet.window.show()
    pet.show_adoption()
    dialog = pet._adoption
    dialog.tiles()[0].click()  # 换成第一格那只
    who = (dialog.tiles()[0].character_id, dialog.tiles()[0].variant_id)
    dialog._temper.rows()[1]._minus.setChecked(True)  # noqa: SLF001
    assert pet.state.introduced is False, "还没收尾：先不动存档里的记号"
    assert lines == ["变身！", "变身完成~"], "换一只和右键菜单里走同一条路：它照旧喊那两声"
    lines.clear()
    dialog.skip()
    assert (pet.sim.character_id, pet.sim.variant) == who
    assert saved_state(home)["pet"]["character"] == who[0] and saved_state(home)["pet"]["variant"]
    assert saved_state(home)["personality"] == {"lively": -START_OFFSET}
    assert lines == ["那我先住下啦"], "没起名：换一句"


def test_while_it_is_hidden_or_paused_the_adoption_waits(make_app, home):
    pet, clk = make_app()
    pet.window.hide()  # 你刚点了托盘的「藏起来」
    pet.show_adoption()
    assert pet._adoption is None and pet.state.introduced is False, "记号留着，下回见面再开"
    pet.window.show()
    pet.sim.pause()
    pet.show_adoption()
    assert pet._adoption is None
    pet.sim.resume()
    pet.show_adoption()
    assert pet._adoption is not None and pet._adoption.isVisible()
    pet._adoption.close()  # 直接关掉也算办过
    assert pet._adoption is None and "introduced" not in saved_state(home)["pet"]


def test_a_save_from_an_older_version_never_sees_the_adoption(make_app):
    old = {"schema_version": 2, "pet": {"character": "cat", "variant": "m"}, "sound": {}}
    pet, clk = make_app(state=old)
    assert pet.state.introduced and pet.state.name == ""
    pet.window.show()
    pet.bus.emit("pet.entered", clk())
    assert pet._adoption is None


def test_a_save_that_still_says_the_ceremony_is_due_opens_it_next_time(make_app, home):
    pet, clk = make_app()
    pet.window.show()
    pet.show_adoption()
    assert pet._adoption is not None
    assert saved_state(home)["pet"]["introduced"] is False, "开着没办完：记号还在"
    again, clk2 = make_app()
    again.window.show()
    again.bus.emit("pet.entered", clk2())
    assert again._adoption is not None


def test_quitting_while_the_adoption_is_open_counts_as_done(make_app, home):
    pet, clk = make_app()
    lines = said(pet)
    pet.window.show()
    pet.show_adoption()
    dialog = pet._adoption
    _finish_with(pet, dialog, "皮皮")
    pet._on_quit()
    assert pet._adoption is None and not dialog.isVisible()
    assert pet.state.introduced and "introduced" not in saved_state(home)["pet"]
    assert pet.state.name == "", "没办完的不算：名字没落下"
    assert lines == [], "退出的时候不用再打招呼"


def test_renaming_from_the_menu_takes_effect_at_once(make_app, home):
    pet, clk = make_app(tray=True)
    lines = said(pet)
    pet.window.show()
    assert pet._menu_hooks()["rename_pet"] == pet.show_rename
    assert pet.tray.toolTip() == APP_NAME, "没起名：提示语里就只有应用名"

    pet.show_rename()
    dialog = pet._rename
    assert dialog.isVisible() and dialog.windowModality() == Qt.WindowModality.NonModal
    assert dialog.name() == ""
    dialog._page._edit.setText("  皮皮 ")  # noqa: SLF001
    dialog.accept()  # 「就叫这个」
    assert pet._rename is None and pet.state.name == "皮皮"
    assert saved_state(home)["pet"]["name"] == "皮皮"
    assert lines == ["以后叫皮皮了"]
    assert pet.tray.toolTip() == f"{APP_NAME} · 皮皮"
    assert "名叫「皮皮」的" in build_system_prompt(pet.conversation._role_name())

    pet.show_rename()
    pet._rename._page._edit.setText("毛毛")  # noqa: SLF001
    pet._rename.reject()  # 「取消」
    assert pet.state.name == "皮皮"
    pet.show_rename()
    pet._rename.close()  # 直接关掉
    assert pet._rename is None and pet.state.name == "皮皮"
    pet.show_rename()
    pet._rename.accept()  # 名字没变：它不用再说一声
    assert lines == ["以后叫皮皮了"]

    pet.show_rename()
    pet._rename._page._edit.setText("")  # noqa: SLF001
    pet._rename.accept()  # 清空：还按形态叫
    assert pet.state.name == "" and "name" not in saved_state(home)["pet"]
    assert lines[-1] == "那就还叫小黄鸭妹妹"
    assert pet.tray.toolTip() == APP_NAME
    assert "名叫" not in build_system_prompt(pet.conversation._role_name())

    pet.show_rename()
    pet._rename._page._edit.setText("皮皮")  # noqa: SLF001
    pet._rename.accept()
    again, _clk = make_app(tray=True)  # 重启：名字还在
    assert again.state.name == "皮皮" and again.tray.toolTip() == f"{APP_NAME} · 皮皮"


def test_in_english_it_greets_with_the_name_too(make_app):
    pet, clk = make_app(cfg={"ui": {"language": "en"}})
    lines = said(pet)
    pet.window.show()
    pet.show_adoption()
    dialog = pet._adoption
    assert dialog.windowTitle() == "Bring it home"
    _finish_with(pet, dialog, "Pip")
    dialog.skip()
    assert lines == ["Pip, nice to meet you"]
    pet.show_rename()
    pet._rename._page._edit.setText("")  # noqa: SLF001
    pet._rename.accept()
    assert lines[-1].startswith("Back to ") and lines[-1].endswith(", then")


def test_the_open_adoption_and_rename_windows_follow_a_new_text_size_and_language(make_app):
    pet, clk = make_app()
    pet.window.show()
    pet.show_adoption()
    pet.show_rename()
    adopt, rename = pet._adoption, pet._rename
    assert pet._side_windows()[-2:] == [adopt, rename], "换字号、换语言时要带上这两个"
    try:
        pet.apply_settings(
            replace(pet.config, ui=replace(pet.config.ui, text_size="l")), pet.sim.muted
        )
        assert pet._adoption is adopt and pet._rename is rename, "开着的小窗不关，跟着换"
        assert fonts.text_factor() == pytest.approx(1.17)
        pet.apply_settings(
            replace(pet.config, ui=replace(pet.config.ui, language="en", text_size="l")),
            pet.sim.muted,
        )
        assert adopt.windowTitle() == "Bring it home", "换了语言，开着的小窗也跟着换"
        assert rename.windowTitle() == "Rename it"
    finally:
        fonts.set_text_size("m")  # 字号是全局的：别留给下一个测试


# ---------------------------------------------------------------- 网盘同步的接线
def _drive_save(drive, minute: int, marker: str) -> str:
    """在网盘那边放一份存档（结构跟真的一样，名字可分辨）和记号，返回盖的章。"""
    stamp = time.strftime(
        "%Y-%m-%dT%H:%M:%S", time.localtime(time.mktime((2027, 5, 1, 14, minute, 0, 0, 0, -1)))
    )
    (drive / "deskling").mkdir(parents=True)
    (drive / "deskling" / "pet.json").write_text(
        json.dumps({"schema_version": 2, "updated_at": stamp, "pet": {"name": marker}}),
        encoding="utf-8",
    )
    (drive / "deskling" / "sync.json").write_text(
        json.dumps({"updated_at": stamp}), encoding="utf-8"
    )
    return stamp


def test_the_newer_save_from_the_drive_is_read_on_boot(make_app, home, tmp_path):
    """换电脑开机：网盘里那份新，启动对完账读到的就是它——还是那一只。"""
    drive = tmp_path / "drive"
    _drive_save(drive, 30, "对面")
    pet, clk = make_app(cfg={"sync": {"enabled": True, "folder": str(drive)}})
    assert pet.state.name == "对面"
    assert saved_state(home)["pet"]["name"] == "对面", "落盘的也是这一只"


def test_every_save_is_mirrored_into_the_drive(make_app, home, tmp_path):
    """开了同步：每存一次档，网盘里就是同一份——下次开机两边一致，什么都不用挪。"""
    drive = tmp_path / "drive"
    pet, clk = make_app(cfg={"sync": {"enabled": True, "folder": str(drive)}})
    assert not (drive / "deskling").exists(), "还没存过档，网盘那边不该有东西"
    pet._persist()
    copied = drive / "deskling" / "pet.json"
    assert copied.is_file()
    assert saved_state(home) == json.loads(copied.read_text(encoding="utf-8")), (
        "网盘里那份和本地一模一样"
    )
