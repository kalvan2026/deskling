"""完整应用里新接的线：存档、节日开关、记忆和对话、开场剧情、换语言、屏幕上的节日小物、
菜单和托盘上的开关、锁屏、音量。

每个测试都用自己的临时主目录、不出声；时间是固定的（2027 年春节前后），
屏幕一律当「亮着、没锁」——测试结果不看出测试那天的日历，也不看这台机器锁没锁。
"""

import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import Clock
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QSystemTrayIcon

from deskling import VERSION, app
from deskling import platform as pet_platform
from deskling.core import paths
from deskling.core.config import config_from_dict
from deskling.core.update import AUTO_CHECK_FILE, UpdateInfo, read_last_attempt, write_last_attempt
from deskling.ui import pet_window

STEP = 0.07  # 动画帧间隔（秒）


def _at(month, day, hour=14, year=2027) -> float:
    """2027 年春节前后的某个时刻（本地时间）。"""
    return time.mktime((year, month, day, hour, 0, 0, 0, 0, -1))


SPRING = _at(1, 26)  # 年味期头一天：灯笼、红围巾、年货，「那边的信」也在档期里
EVE = _at(2, 5)  # 除夕：再加福字、红包、年夜饭，「守岁」在档期里
DAY_AFTER = _at(2, 8)  # 初二：年味期里，节日表里只剩灯笼
MARCH = _at(3, 1)  # 年味散了


@pytest.fixture
def make_app(home, monkeypatch):
    """build(now=EVE, cfg=None, state=None, tray=False, real_time=False, **kwargs) -> (应用, 时钟)。"""
    pets = []
    pet_window._GUARD_ERRORS.clear()

    def build(now=EVE, cfg=None, state=None, tray=False, real_time=False, **kwargs):
        clk = Clock(now)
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
    tick(pet, clk)  # 露面后的第一拍：今天的装扮、小物、当天该讲的节日篇就都来了
    assert win.decor.kind == "lantern" and win.fu.kind == "fu_sticker"
    assert win._accessory == "red_scarf" and win._extra_actions == ("sweep",)
    assert pet.sim.story.playing is not None and pet.sim.story.playing.id == "spring_eve"
    assert tray_actions(pet)["节日模式"].isChecked() is True

    assert pet.set_festivals(False) is True
    assert saved_config(home)["behavior"]["festivals_enabled"] is False, "下次启动还记得"
    assert pet.festivals.enabled is False and pet.config.behavior.festivals_enabled is False
    # 屏幕上什么都不留
    assert win.decor.kind is None and win.fu.kind is None
    assert not win.decor.isVisible() and not win.fu.isVisible()
    assert not win.decor.animating and not win.fu.animating
    assert win._accessory is None and win._extra_actions == ()
    assert win._effects == ()
    # 节日篇放了一半：先搁下，不算看过，再打开还会讲
    assert not pet.sim.in_scene and "spring_eve" not in pet.sim.story.seen
    assert pet.feed_items() == []  # 年夜饭也收了
    assert tray_actions(pet)["节日模式"].isChecked() is False

    assert pet.set_festivals(True) is True
    assert pet.festivals.enabled and pet.config.behavior.festivals_enabled
    assert saved_config(home)["behavior"]["festivals_enabled"] is True
    assert tray_actions(pet)["节日模式"].isChecked() is True
    assert win.decor.kind == "lantern" and win.fu.kind == "fu_sticker", "立刻摆回来"
    assert win._accessory == "red_scarf" and len(pet.feed_items()) == 3
    tick(pet, clk, seconds=21)  # 下一回日常检查（每 20 秒一次）：接着讲
    assert pet.sim.story.playing is not None and pet.sim.story.playing.id == "spring_eve"


def test_turning_festivals_off_takes_the_snail_off_the_stage_and_parks_the_letter(make_app, home):
    pet, clk = make_app(now=SPRING)
    win = pet.window
    win.show()
    tick_until(pet, clk, lambda: win.npc.on_stage, limit=5.0)  # 「那边的信」自己开讲，慢慢爬上台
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
def test_the_menu_and_tray_switches_drive_the_real_pet(make_app):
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

    assert [name for _id, name in hooks["feed_items"]()] == ["一条鱼", "一碗汤圆", "一盘饺子"]
    hooks["feed"]("fish")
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
