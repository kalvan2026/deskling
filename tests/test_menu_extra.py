"""右键菜单里陪伴卡后面那一组：专注模式、番茄钟、节日模式、年夜饭、它的小口袋。

哪一项的回调没接，哪一项就不出；接了的，勾和文案都是右键那一刻现问的。
"""

from PySide6.QtWidgets import QMenu

from deskling.characters import get
from deskling.core import i18n
from deskling.ui.menu import PetMenuBuilder, mmss, pomodoro_text

POCKET = [("🍂", "一片落叶"), ("🐚", "小贝壳")]
DINNER = [("fish", "一条鱼"), ("tangyuan", "一碗汤圆"), ("dumpling", "一盘饺子")]
PLAIN_MENU = [
    "角色",
    "性别",
    "AI 问答",
    "叫声",
    "说一句话",
    "睡一觉（摸摸唤醒）",
    "去散步",
    "跳个舞",
    "退出",
]


def noop(*args, **kwargs):
    return None


def record(calls, name):
    return lambda *args: calls.append((name,) + args)


def builder(**extra):
    base = dict(
        set_character=noop,
        set_variant=noop,
        toggle_chat=noop,
        chat_enabled=True,
        set_muted=noop,
        speak_random=noop,
        sleep=noop,
        walk=noop,
        dance=noop,
        quit_app=noop,
    )
    base.update(extra)
    return PetMenuBuilder(**base)


def full(calls, **overrides):
    """陪伴卡和后面四个都接上。默认：没在专注、番茄钟没开始、节日开着、口袋里有两样、
    不在饭点（``foods`` 给了吃的才出年夜饭）。
    ``state`` 里的键可以被 ``overrides`` 改（focus / pomodoro / remaining / festivals /
    pocket / foods / show_card）。"""
    state = dict(
        focus=False, pomodoro=False, remaining=0, festivals=True, pocket=list(POCKET), foods=None
    )
    state.update(overrides)
    extra = dict(
        show_companion_card=noop,
        toggle_focus=record(calls, "focus"),
        is_focus=lambda: state["focus"],
        toggle_pomodoro=record(calls, "pomodoro"),
        pomodoro_active=lambda: state["pomodoro"],
        pomodoro_remaining=lambda: state["remaining"],
        toggle_festivals=record(calls, "festivals"),
        festivals_enabled=lambda: state["festivals"],
        pocket_items=lambda: list(state["pocket"]),
    )
    if state.get("foods") is not None:
        extra["feed_items"] = lambda: list(state["foods"])
        extra["feed"] = record(calls, "feed")
    if not state.get("show_card", True):
        del extra["show_companion_card"]
    extra.update(state.get("extra", {}))
    return builder(**extra)


def texts(menu):
    return [action.text() for action in menu.actions() if action.text()]


def action_named(menu, title):
    return next(action for action in menu.actions() if action.text() == title)


def submenu_named(menu, title):
    # 不用 action.menu()：那个临时的包装对象被回收后，子菜单的包装也会跟着作废
    return next(sub for sub in menu.findChildren(QMenu) if sub.title() == title)


# ---------------------------------------------------------------- 没接回调时菜单不变
def test_menu_is_unchanged_when_nothing_new_is_wired(qapp):
    assert texts(builder().build(None, get("cat"), "f", False)) == PLAIN_MENU


def test_each_mode_needs_its_own_callback(qapp):
    """只接哪个就只多哪一项，别的不会跟着冒出来。"""
    base = set(PLAIN_MENU)
    only = {
        "专注模式": dict(toggle_focus=noop),
        "开始番茄钟": dict(toggle_pomodoro=noop),
        "节日模式": dict(toggle_festivals=noop),
        "它的小口袋": dict(pocket_items=lambda: list(POCKET)),
        "喂它吃年夜饭": dict(feed_items=lambda: list(DINNER), feed=noop),
    }
    for title, extra in only.items():
        shown = set(texts(builder(**extra).build(None, get("cat"), "f", False))) - base
        assert shown == {title}, title


# ---------------------------------------------------------------- 接满之后
def test_the_new_group_sits_after_the_companion_card(qapp):
    menu = full([]).build(None, get("cat"), "f", False)
    assert texts(menu)[-6:] == [
        "陪伴卡",
        "专注模式",
        "开始番茄钟",
        "节日模式",
        "它的小口袋",
        "退出",
    ]
    # 陪伴卡和这一组之间隔一道细线：上面是逗它，这里是一组模式和工具
    actions = menu.actions()
    after_card = actions[actions.index(action_named(menu, "陪伴卡")) + 1]
    assert after_card.isSeparator()


def test_settings_stay_right_before_quit(qapp):
    menu = full([], extra={"open_settings": noop}).build(None, get("cat"), "f", False)
    assert texts(menu)[-7:] == [
        "陪伴卡",
        "专注模式",
        "开始番茄钟",
        "节日模式",
        "它的小口袋",
        "设置…",
        "退出",
    ]


def test_the_group_needs_no_companion_card_callback(qapp):
    menu = full([], show_card=False).build(None, get("cat"), "f", False)
    shown = texts(menu)
    assert "陪伴卡" not in shown
    assert shown[-5:] == ["专注模式", "开始番茄钟", "节日模式", "它的小口袋", "退出"]


def test_focus_mode_is_checkable_and_toggles_through_the_callback(qapp):
    calls = []
    menu = full(calls).build(None, get("cat"), "f", False)
    focus = action_named(menu, "专注模式")
    assert focus.isCheckable() and not focus.isChecked()  # 勾选取自 is_focus()
    focus.trigger()
    assert calls == [("focus", True)]  # 没勾的被点一下 → 开

    menu = full(calls, focus=True).build(None, get("cat"), "f", False)
    focus = action_named(menu, "专注模式")
    assert focus.isChecked()
    focus.trigger()
    assert calls == [("focus", True), ("focus", False)]  # 勾着的被点一下 → 关


def test_focus_without_a_state_callback_starts_unchecked(qapp):
    calls = []
    menu = builder(toggle_focus=record(calls, "focus")).build(None, get("cat"), "f", False)
    assert not action_named(menu, "专注模式").isChecked()


def test_festivals_mode_is_checkable_and_toggles_through_the_callback(qapp):
    calls = []
    menu = full(calls).build(None, get("cat"), "f", False)
    festivals = action_named(menu, "节日模式")
    assert festivals.isCheckable() and festivals.isChecked()  # 勾选取自 festivals_enabled()
    festivals.trigger()
    assert calls == [("festivals", False)]  # 勾着的被点一下 → 关

    menu = full(calls, festivals=False).build(None, get("cat"), "f", False)
    assert not action_named(menu, "节日模式").isChecked()
    action_named(menu, "节日模式").trigger()
    assert calls == [("festivals", False), ("festivals", True)]


def test_pomodoro_shows_the_time_left_while_it_runs(qapp):
    calls = []
    menu = full(calls).build(None, get("cat"), "f", False)
    start = action_named(menu, "开始番茄钟")
    assert not start.isCheckable()
    start.trigger()
    assert calls == [("pomodoro",)]

    menu = full(calls, pomodoro=True, remaining=1505).build(None, get("cat"), "f", False)
    stop = action_named(menu, "停止番茄钟（还剩 25:05）")
    assert not stop.isCheckable()
    stop.trigger()
    assert calls == [("pomodoro",), ("pomodoro",)]


def test_pomodoro_without_a_remaining_callback_says_zero(qapp):
    menu = builder(toggle_pomodoro=noop, pomodoro_active=lambda: True).build(
        None, get("cat"), "f", False
    )
    assert "停止番茄钟（还剩 00:00）" in texts(menu)


def test_pomodoro_text_helpers():
    assert mmss(1505) == "25:05"
    assert mmss(0) == "00:00" and mmss(-7) == "00:00"
    assert mmss(5405) == "90:05"  # 超过一小时分钟数照实变长，不折算成小时
    assert mmss("1505") == "25:05"  # 配置里读出来的可能是字符串
    assert pomodoro_text("menu", True, 65) == "停止番茄钟（还剩 01:05）"
    assert pomodoro_text("tray", False, 0) == "开始番茄钟"
    i18n.set_language("en")
    try:
        assert pomodoro_text("menu", True, 65) == "Stop Pomodoro (01:05 left)"
        assert pomodoro_text("tray", False, 0) == "Start Pomodoro"
    finally:
        i18n.set_language("zh")


def test_the_pocket_lists_what_it_collected_but_cannot_be_clicked(qapp):
    menu = full([]).build(None, get("cat"), "f", False)
    pocket = submenu_named(menu, "它的小口袋")
    assert [action.text() for action in pocket.actions()] == ["一片落叶", "小贝壳"]
    for action in pocket.actions():
        assert not action.isEnabled()  # 纯展示：不能点
        assert not action.icon().isNull()  # 它捡到的东西摆在图标列
    assert action_named(menu, "它的小口袋").menu() is not None


def test_an_empty_pocket_does_not_show_a_submenu(qapp):
    for items in ([], None):
        menu = builder(pocket_items=lambda items=items: items).build(None, get("cat"), "f", False)
        assert "它的小口袋" not in texts(menu)
    assert "它的小口袋" in texts(full([]).build(None, get("cat"), "f", False))


# ---------------------------------------------------------------- 年夜饭
def test_the_dinner_sits_between_festivals_and_the_pocket(qapp):
    menu = full([], foods=DINNER).build(None, get("cat"), "f", False)
    assert texts(menu)[-7:] == [
        "陪伴卡",
        "专注模式",
        "开始番茄钟",
        "节日模式",
        "喂它吃年夜饭",
        "它的小口袋",
        "退出",
    ]


def test_picking_a_dish_feeds_it_through_the_callback(qapp):
    calls = []
    menu = full(calls, foods=DINNER).build(None, get("cat"), "f", False)
    dinner = submenu_named(menu, "喂它吃年夜饭")
    assert [action.text() for action in dinner.actions()] == ["一条鱼", "一碗汤圆", "一盘饺子"]
    dinner.actions()[1].trigger()  # 点哪一样，就把那一样的 id 交给 feed
    dinner.actions()[0].trigger()
    assert calls == [("feed", "tangyuan"), ("feed", "fish")]


def test_no_dinner_unless_both_callbacks_are_wired_and_it_is_the_season(qapp):
    """不在饭点 feed_items() 给空列表；只接一半也没法喂：这些情况都不出这一项。"""
    for extra in ({"feed_items": lambda: list(DINNER)}, {"feed": noop}):
        menu = builder(**extra).build(None, get("cat"), "f", False)
        assert "喂它吃年夜饭" not in texts(menu)
    for foods in ([], None):
        menu = builder(feed_items=lambda foods=foods: foods, feed=noop).build(
            None, get("cat"), "f", False
        )
        assert "喂它吃年夜饭" not in texts(menu)
    menu = builder(feed_items=lambda: list(DINNER), feed=noop).build(None, get("cat"), "f", False)
    assert "喂它吃年夜饭" in texts(menu)


# ---------------------------------------------------------------- 回看故事
def test_replay_submenu_lists_seen_stories_and_replays_the_one_you_pick(qapp):
    """回归：看过的剧情传进来了却没存下，接了回看回调的菜单一搭就出错。"""
    calls = []
    menu = builder(
        replay_story=record(calls, "replay"),
        story_beats=[("ch2_blank", "一张白纸"), ("ch2_report", "回信")],
    ).build(None, get("cat"), "f", False)
    shown = texts(menu)
    title = i18n.tr("menu_replay_story")
    assert shown.index(title) == shown.index("跳个舞") + 1  # 紧跟在几个指令后面
    replay = submenu_named(menu, title)
    assert [action.text() for action in replay.actions()] == ["一张白纸", "回信"]
    replay.actions()[1].trigger()
    assert calls == [("replay", "ch2_report")]  # 点哪一段，就把哪一段的 id 交出去

    # 没接回看回调、或者一段都没看过：不出这一项
    seen_only = builder(story_beats=[("a", "甲")]).build(None, get("cat"), "f", False)
    callback_only = builder(replay_story=noop).build(None, get("cat"), "f", False)
    assert title not in texts(seen_only)
    assert title not in texts(callback_only)


def test_every_new_item_carries_its_own_icon(qapp):
    menu = full([], foods=DINNER).build(None, get("cat"), "f", False)
    keys = set()
    for title in ("专注模式", "开始番茄钟", "节日模式", "喂它吃年夜饭", "它的小口袋"):
        icon = action_named(menu, title).icon()
        assert not icon.isNull(), f"菜单项缺图标: {title}"
        keys.add(icon.cacheKey())
    assert len(keys) == 5


def test_the_new_group_speaks_english(qapp):
    i18n.set_language("en")
    try:
        menu = full([], foods=DINNER, pomodoro=True, remaining=65).build(
            None, get("cat"), "f", False
        )
        assert texts(menu)[-7:] == [
            "Companion Card",
            "Focus mode",
            "Stop Pomodoro (01:05 left)",
            "Seasonal touches",
            "Feed it New Year's dinner",
            "Its little pocket",
            "Quit",
        ]
        pocket = submenu_named(menu, "Its little pocket")
        assert [action.text() for action in pocket.actions()] == [
            "一片落叶",
            "小贝壳",
        ]  # 包里自己的数据不翻
    finally:
        i18n.set_language("zh")
