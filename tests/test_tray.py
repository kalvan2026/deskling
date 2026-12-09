"""托盘图标和右键菜单：菜单跟着当前状态变，点菜单项能调到对应的动作。"""

from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from deskling import APP_NAME
from deskling.ui import tray as tray_module
from deskling.ui.menu import PetMenuBuilder
from deskling.ui.tray import SCALE, SIZES, TrayIcon, make_icon


def opaque(image):
    return sum(
        1
        for y in range(0, image.height(), 2)
        for x in range(0, image.width(), 2)
        if (image.pixel(x, y) >> 24) != 0
    )


# ---------------------------------------------------------------- 图标
def test_icon_comes_in_every_size_we_need(qapp):
    icon = make_icon(True)
    # 位图是 2 倍大小（高分屏用），所以 availableSizes 报的高度是标称尺寸的两倍；
    # 头像比宽略高，宽度会小一点，按高度看
    assert {size.height() for size in icon.availableSizes()} == {s * SCALE for s in SIZES}
    assert all(size.width() <= size.height() for size in icon.availableSizes())


def test_icon_is_the_pets_own_face(qapp):
    image = make_icon(True).pixmap(44).toImage()
    total = (image.height() // 2) * (image.width() // 2)
    assert opaque(image) > total * 0.25  # 不是一张空图，也不是一根细线
    assert opaque(image) < total * 0.95  # 四周该是透明的


def test_icon_closes_its_eyes_when_the_pet_sleeps(qapp):
    assert make_icon(True).pixmap(22).toImage() != make_icon(False).pixmap(22).toImage()


def test_awake_icon_only_rebuilt_when_the_state_changes(qapp, monkeypatch):
    built = []
    real = tray_module.make_icon
    monkeypatch.setattr(
        tray_module,
        "make_icon",
        lambda awake, character=None, variant=None: built.append(awake) or real(awake),
    )
    tray = TrayIcon(
        is_hidden=lambda: False,
        set_hidden=lambda hidden: None,
        is_muted=lambda: False,
        set_muted=lambda muted: None,
        quit_app=lambda: None,
    )
    built.clear()  # 构造时画过一次，从这之后开始数
    tray.set_awake(True)  # 本来就醒着
    assert built == []
    tray.set_awake(False)
    tray.set_awake(False)
    assert built == [False]
    tray.set_awake(True)
    assert built == [False, True]


def test_icon_follows_the_character_and_variant(qapp, monkeypatch):
    made = []
    real = tray_module.make_icon

    def record(awake, character=None, variant=None):
        made.append((character, variant))
        return real(awake, character, variant)

    monkeypatch.setattr(tray_module, "make_icon", record)
    tray = TrayIcon(
        is_hidden=lambda: False,
        set_hidden=lambda hidden: None,
        is_muted=lambda: False,
        set_muted=lambda muted: None,
        quit_app=lambda: None,
        character="duck",
        variant="f",
    )
    tray.set_character("duck")  # 没变的不重画
    tray.set_variant("f")
    tray.set_variant("m")  # 换形态要重画
    tray.set_variant("m")
    tray.set_character("cat")  # 换角色要重画
    tray.set_character(None)  # 空的不当真
    assert made == [("duck", "f"), ("duck", "m"), ("cat", "m")]


# ---------------------------------------------------------------- 菜单
def build_tray(state):
    """按 ``state`` 里有的键接线：只写了 hidden / muted 就是最朴素的托盘；
    写了 focus / pomodoro / festivals，对应的菜单项才出现。"""
    calls = []

    def record(name):
        return lambda *args: calls.append((name,) + args)

    extra = {}
    if "character" in state:
        extra.update(character=state["character"], variant=state.get("variant"))
    if "focus" in state:
        extra.update(toggle_focus=record("focus"), is_focus=lambda: state["focus"])
    if "pomodoro" in state:
        extra.update(
            toggle_pomodoro=record("pomodoro"),
            pomodoro_active=lambda: state["pomodoro"],
            pomodoro_remaining=lambda: state.get("remaining", 0),
        )
    if "festivals" in state:
        extra.update(
            toggle_festivals=record("festivals"), festivals_enabled=lambda: state["festivals"]
        )
    if "foods" in state:
        extra.update(feed_items=lambda: list(state["foods"]), feed=record("feed"))
    if "extras" in state:
        extra["extras"] = lambda: [
            (emoji, text, record(name)) for emoji, text, name in state["extras"]
        ]
    if "pet_name" in state:
        extra["pet_name"] = lambda: state["pet_name"]
    tray = TrayIcon(
        is_hidden=lambda: state["hidden"],
        set_hidden=record("hidden"),
        is_muted=lambda: state["muted"],
        set_muted=record("muted"),
        toggle_chat=record("chat") if state.get("chat", True) else None,
        open_settings=record("settings") if state.get("settings", True) else None,
        quit_app=record("quit"),
        **extra,
    )
    return tray, calls


def full_state(**overrides):
    """专注模式、番茄钟、节日模式都接上的状态。"""
    state = dict(
        hidden=False, muted=False, focus=False, pomodoro=False, remaining=0, festivals=True
    )
    state.update(overrides)
    return state


def items(tray):
    return {action.text(): action for action in tray._menu.actions() if action.text()}


def test_menu_reflects_the_current_state(qapp):
    state = dict(hidden=False, muted=False)
    tray, _calls = build_tray(state)
    tray._rebuild_menu()
    menu = items(tray)
    assert list(menu) == ["先藏一会儿", "和它说话", "叫声", "设置…", "退出"]
    assert menu["叫声"].isChecked()

    state.update(hidden=True, muted=True)
    tray._rebuild_menu()
    menu = items(tray)
    assert list(menu) == ["显示桌宠", "和它说话", "叫声", "设置…", "退出"]
    assert not menu["叫声"].isChecked()


def test_every_menu_item_reaches_its_callback(qapp):
    state = dict(hidden=False, muted=False)
    tray, calls = build_tray(state)
    tray._rebuild_menu()
    menu = items(tray)
    menu["先藏一会儿"].trigger()
    menu["和它说话"].trigger()
    menu["叫声"].trigger()  # 取消勾选 → 静音
    menu["设置…"].trigger()
    menu["退出"].trigger()
    assert calls == [("hidden", True), ("chat",), ("muted", True), ("settings",), ("quit",)]


def test_chat_and_settings_are_left_out_when_they_do_not_exist(qapp):
    tray, _calls = build_tray(dict(hidden=False, muted=False, chat=False, settings=False))
    tray._rebuild_menu()
    assert list(items(tray)) == ["先藏一会儿", "叫声", "退出"]


def test_a_single_click_pops_up_the_menu(qapp, monkeypatch):
    tray, _calls = build_tray(dict(hidden=False, muted=False))
    popped = []
    monkeypatch.setattr(tray._menu, "popup", lambda pos: popped.append(pos))
    tray.activated.emit(QSystemTrayIcon.Trigger)
    assert len(popped) == 1
    tray.activated.emit(QSystemTrayIcon.Context)  # 右键由系统自己处理，不归我们管
    assert len(popped) == 1


# ---------------------------------------------------------------- 托盘里的专注 / 番茄钟 / 节日
def test_tray_offers_the_modes_once_they_are_wired(qapp):
    tray, _calls = build_tray(full_state(remaining=1505))
    tray._rebuild_menu()
    menu = items(tray)
    assert list(menu) == [
        "先藏一会儿",
        "和它说话",
        "叫声",
        "专注模式",
        "开始番茄钟",
        "节日模式",
        "设置…",
        "退出",
    ]
    assert menu["专注模式"].isCheckable() and not menu["专注模式"].isChecked()
    assert menu["节日模式"].isCheckable() and menu["节日模式"].isChecked()
    assert not menu["开始番茄钟"].isCheckable()  # 没开始：文案里不带剩余时间


def test_tray_modes_follow_the_current_state_and_reach_their_callbacks(qapp):
    state = full_state(remaining=1505)
    tray, calls = build_tray(state)
    tray._rebuild_menu()
    state.update(focus=True, pomodoro=True)
    tray._rebuild_menu()  # 每次弹出前现搭：勾和文案都是此刻的
    menu = items(tray)
    assert menu["专注模式"].isChecked()
    assert "停止番茄钟（还剩 25:05）" in menu
    menu["专注模式"].trigger()  # 勾着的被点一下 → 关
    menu["停止番茄钟（还剩 25:05）"].trigger()
    menu["节日模式"].trigger()  # 勾着的被点一下 → 关
    assert calls == [("focus", False), ("pomodoro",), ("festivals", False)]


def test_the_tray_menu_can_also_start_things(qapp):
    state = full_state(focus=True, festivals=False)
    tray, calls = build_tray(state)
    tray._rebuild_menu()
    menu = items(tray)
    menu["专注模式"].trigger()  # 勾着的被点一下 → 关
    menu["节日模式"].trigger()  # 没勾的被点一下 → 开
    menu["开始番茄钟"].trigger()
    assert calls == [("focus", False), ("festivals", True), ("pomodoro",)]


# ---------------------------------------------------------------- 托盘里的喂它吃点东西 / 此刻才有的几样
def test_the_tray_offers_food_and_whatever_the_moment_brings(qapp):
    """桌宠藏着的时候右键不了它：想喂它一口、看它的收藏册，只能从托盘走。"""
    state = full_state(
        foods=[("fish", "一条鱼", "🐟"), ("dumpling", "一盘饺子")],
        extras=[("🏮", "猜灯谜", "riddle"), ("📖", "它的收藏册", "book")],
    )
    tray, calls = build_tray(state)
    tray._rebuild_menu()
    assert list(items(tray)) == [
        "先藏一会儿",
        "和它说话",
        "叫声",
        "专注模式",
        "开始番茄钟",
        "节日模式",
        "喂它吃点东西",
        "猜灯谜",
        "它的收藏册",
        "设置…",
        "退出",
    ]
    dinner = next(sub for sub in tray._menu.findChildren(QMenu) if sub.title() == "喂它吃点东西")
    assert [action.text() for action in dinner.actions()] == ["一条鱼", "一盘饺子"]
    assert not dinner.actions()[0].icon().isNull()
    dinner.actions()[0].trigger()
    items(tray)["它的收藏册"].trigger()
    assert calls == [("feed", "fish", "🐟"), ("book",)]


def test_the_tray_asks_again_every_time_the_menu_opens(qapp):
    """吃的和此刻才有的几样都是弹出那一刻现问的：饭点过了、节过完了，就都不出了。"""
    state = full_state(foods=[("fish", "一条鱼")], extras=[("🏮", "猜灯谜", "riddle")])
    tray, _calls = build_tray(state)
    tray._rebuild_menu()
    assert "喂它吃点东西" in items(tray) and "猜灯谜" in items(tray)
    state.update(foods=[], extras=[])
    tray._rebuild_menu()
    assert list(items(tray)) == [
        "先藏一会儿",
        "和它说话",
        "叫声",
        "专注模式",
        "开始番茄钟",
        "节日模式",
        "设置…",
        "退出",
    ]


def test_tray_setters_are_harmless_when_nothing_is_wired(qapp):
    tray, _calls = build_tray(dict(hidden=False, muted=False))
    tray.set_focus(True)
    tray.set_pomodoro(True, 90)
    tray.set_festivals(True)
    tray.refresh_menu()
    assert list(items(tray)) == ["先藏一会儿", "和它说话", "叫声", "设置…", "退出"]
    tray.set_focus(False)
    tray.set_pomodoro(False)
    tray.set_festivals(False)


def test_set_pomodoro_and_set_festivals_refresh_the_menu(qapp):
    """只接了开关回调、没有「现在是什么状态」的回调：状态靠 set_* 推过来。"""
    calls = []
    tray = TrayIcon(
        is_hidden=lambda: False,
        set_hidden=lambda hidden: None,
        is_muted=lambda: False,
        set_muted=lambda muted: None,
        quit_app=lambda: None,
        toggle_pomodoro=lambda: calls.append("pomodoro"),
        toggle_festivals=lambda on: calls.append(on),
    )
    tray.refresh_menu()
    assert "开始番茄钟" in items(tray) and not items(tray)["节日模式"].isChecked()
    tray.set_pomodoro(True, 1505)
    assert "停止番茄钟（还剩 25:05）" in items(tray)
    tray.set_pomodoro(True, -3)  # 负数当 0
    assert "停止番茄钟（还剩 00:00）" in items(tray)
    tray.set_pomodoro(False, 1505)  # 停了：剩余时间没意义了
    assert "开始番茄钟" in items(tray)
    tray.set_festivals(True)
    assert items(tray)["节日模式"].isChecked()
    items(tray)["开始番茄钟"].trigger()
    assert calls == ["pomodoro"]


def test_set_focus_swaps_the_icon_and_explains_itself_in_the_tooltip(qapp, monkeypatch):
    made = []
    real = tray_module.make_icon

    def record(awake, character=None, variant=None, focus=False):
        made.append(focus)
        return real(awake, character, variant, focus)

    monkeypatch.setattr(tray_module, "make_icon", record)
    tray, _calls = build_tray(dict(hidden=False, muted=False))
    plain = tray.icon()
    assert tray.toolTip() == "Deskling"
    made.clear()

    tray.set_focus(True)
    assert made == [True]
    assert tray.icon().pixmap(44).toImage() != plain.pixmap(44).toImage()  # 角上多了一枚小书
    assert tray.toolTip() == "Deskling · 专注模式：它在一旁安静陪着"
    tray.set_focus(True)
    assert made == [True]  # 状态没变就不重画
    tray.set_focus(False)
    assert made == [True, False]
    assert tray.icon().pixmap(44).toImage() == plain.pixmap(44).toImage()
    assert tray.toolTip() == "Deskling"


def test_the_focus_callback_wins_over_a_pushed_state(qapp, monkeypatch):
    """接了 is_focus：以它为准。推过来的值只当「变了，去问一下」的提醒，
    头像、提示语、菜单里的勾不会各说各的。"""
    made = []
    real = tray_module.make_icon
    monkeypatch.setattr(
        tray_module,
        "make_icon",
        lambda awake, character=None, variant=None, focus=False: (
            made.append(focus) or real(awake, character, variant, focus)
        ),
    )
    state = full_state(focus=False)
    tray, _calls = build_tray(state)
    assert made == [False]  # 一上来就问过一遍
    made.clear()

    tray.set_focus(True)  # 推过来「开了」，回调说没在专注：不算
    assert made == [] and tray.toolTip() == "Deskling"
    state["focus"] = True
    tray._rebuild_menu()  # 弹出之前现问：这才对上
    assert made == [True]
    assert items(tray)["专注模式"].isChecked()
    assert tray.toolTip().endswith("安静陪着")
    tray.set_focus(False)  # 推过来「关了」，回调说还在专注：也不算
    assert made == [True]
    state["focus"] = False
    tray._rebuild_menu()
    assert made == [True, False]
    assert tray.toolTip() == "Deskling" and not items(tray)["专注模式"].isChecked()


def test_a_tray_born_in_focus_mode_says_so_from_the_start(qapp):
    """开着的时候就已经在专注模式里：头像和提示语从构造那一刻起就是对的。"""
    tray, _calls = build_tray(full_state(focus=True))
    assert tray.toolTip() == "Deskling · 专注模式：它在一旁安静陪着"
    assert tray.icon().pixmap(44).toImage() == make_icon(True, focus=True).pixmap(44).toImage()
    tray._rebuild_menu()
    assert items(tray)["专注模式"].isChecked()


def test_focus_survives_sleep_and_character_changes(qapp):
    tray, _calls = build_tray(full_state(focus=True, character="duck"))
    tray._rebuild_menu()
    focused_duck = tray.icon().pixmap(44).toImage()
    tray.set_awake(False)
    assert tray._focus is True  # 睡着了也还在专注模式里
    tray.set_awake(True)
    assert tray.icon().pixmap(44).toImage() == focused_duck
    tray.set_character("cat")
    assert (
        tray.icon().pixmap(44).toImage()
        == make_icon(True, "cat", None, focus=True).pixmap(44).toImage()
    )


def test_tray_modes_speak_english(qapp):
    from deskling.core import i18n

    tray, _calls = build_tray(full_state(focus=True, pomodoro=True, remaining=65))
    i18n.set_language("en")
    try:
        tray._rebuild_menu()
        assert list(items(tray)) == [
            "Hide for a while",
            "Talk to it",
            "Sounds",
            "Focus mode",
            "Stop Pomodoro (01:05 left)",
            "Seasonal touches",
            "Settings…",
            "Quit",
        ]
        assert items(tray)["Focus mode"].isChecked()
        assert tray.toolTip() == "Deskling · Focus mode: it's keeping you quiet company"
    finally:
        i18n.set_language("zh")


# ---------------------------------------------------------------- 专注角标
def test_focus_icon_differs_from_the_plain_one_in_every_size(qapp):
    plain, focused = make_icon(True), make_icon(True, focus=True)
    assert {size.height() for size in focused.availableSizes()} == {s * SCALE for s in SIZES}
    for size in SIZES:
        assert plain.pixmap(size).toImage() != focused.pixmap(size).toImage()
        image = focused.pixmap(size).toImage()
        assert image == focused.pixmap(size).toImage()  # 同一个尺寸每次画得一样


def test_focus_badge_sits_in_the_bottom_left_corner(qapp):
    """角标压在头像左下角：那一小块被改动了，其余三个角的原样没动。

    左下角是看了内置角色定的：右上角有耳朵，右下角压着鸭子的嘴，左上是蝴蝶结。
    """
    for character in ("cat", "duck", "penguin"):
        plain = make_icon(True, character, "f").pixmap(44).toImage()
        focused = make_icon(True, character, "f", focus=True).pixmap(44).toImage()
        assert plain.size() == focused.size()
        width, height = plain.width(), plain.height()
        side = max(width, height)
        third = side // 3
        for box in (  # 左上、右上、右下
            (0, 0, third, third),
            (width - third, 0, third, third),
            (width - third, height - third, third, third),
        ):
            assert plain.copy(*box) == focused.copy(*box), (character, box)
        badge_box = (0, height - int(side * 0.5), int(side * 0.5), int(side * 0.5))
        assert plain.copy(*badge_box) != focused.copy(*badge_box)


def test_focus_badge_has_an_outline_and_a_book_in_contrasting_ink(qapp):
    """角标是一枚奶油色的小圆牌加一本深色的小书：菜单栏的底色是深是浅都看得见。"""
    from PySide6.QtCore import QSize

    image = make_icon(True, focus=True).pixmap(QSize(44 * SCALE, 44 * SCALE)).toImage()
    opaque = [
        (image.pixel(x, y) & 0xFFFFFF)
        for y in range(image.height())
        for x in range(image.width())
        if (image.pixel(x, y) >> 24) == 255
    ]
    assert tray_module.BADGE_FILL.lstrip("#") in {f"{c:06x}" for c in opaque}  # 圆牌的底
    assert tray_module.BADGE_INK.lstrip("#") in {f"{c:06x}" for c in opaque}  # 小书的颜色
    assert tray_module.BADGE_EDGE.lstrip("#") in {f"{c:06x}" for c in opaque}  # 那圈暖褐的边


# ---------------------------------------------------------------- 右键菜单里的设置入口
def noop(*args, **kwargs):
    return None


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


def menu_texts(menu):
    return [action.text() for action in menu.actions() if action.text()]


def test_context_menu_offers_settings_right_before_quit(qapp, monkeypatch):
    from deskling.characters import get

    opened = []
    menu = builder(open_settings=lambda: opened.append(1)).build(None, get("cat"), "f", False)
    texts = menu_texts(menu)
    assert texts[-2:] == ["设置…", "退出"]
    texts.index("设置…")
    [action for action in menu.actions() if action.text() == "设置…"][0].trigger()
    assert opened == [1]


def test_context_menu_without_a_settings_callback(qapp):
    from deskling.characters import get

    menu = builder().build(None, get("duck"), "m", False)
    assert "设置…" not in menu_texts(menu)
    assert menu_texts(menu)[-1] == "退出"


def test_context_menu_lists_every_character_and_variant(qapp):
    from deskling.characters import get, registered

    menu = builder().build(None, get("cat"), "m", True)
    # 不用 menu.actions()[0].menu()：那个临时的包装对象被回收后，子菜单的包装也会跟着作废
    role_menu = menu.findChildren(QMenu)[0]
    assert [action.text() for action in role_menu.actions()] == [ch.name for ch in registered()]
    checked = [action.text() for action in role_menu.actions() if action.isChecked()]
    assert checked == ["猫猫"]


def test_menu_speaks_the_current_language(qapp):
    from deskling.core import i18n

    state = dict(hidden=False, muted=False)
    tray, _calls = build_tray(state)
    i18n.set_language("en")
    try:
        tray._rebuild_menu()
        assert list(items(tray)) == [
            "Hide for a while",
            "Talk to it",
            "Sounds",
            "Settings…",
            "Quit",
        ]
    finally:
        i18n.set_language("zh")


def test_every_menu_item_carries_an_icon(qapp):
    """emoji 画进图标列（ui/icons.py），文字列才对得齐；这里拦住「忘了挂图标」。

    形态列表是纯勾选列表（勾选标记已占住图标列的位置），不挂图标。
    """
    from deskling.characters import get

    menu = builder().build(None, get("duck"), "m", False)
    for action in menu.actions():
        if action.text():  # 分隔线没有文字，也没有图标
            assert not action.icon().isNull(), f"菜单项缺图标: {action.text()}"
    role_menu = menu.findChildren(QMenu)[0]
    for sub in role_menu.actions():
        assert not sub.icon().isNull(), f"角色子菜单项缺图标: {sub.text()}"


# ---------------------------------------------------------------- 到这块屏幕来
def test_come_to_this_screen_is_a_plain_item_on_a_single_screen(qapp):
    """只有一块屏：点了它就到鼠标的正下方，用不着挑。菜单调用它的时候不带参数。"""
    from deskling.characters import get

    got = []
    menu = builder(come_here=lambda *args: got.append(args)).build(None, get("cat"), "f", False)
    assert "到这块屏幕来" not in [sub.title() for sub in menu.findChildren(QMenu)]
    menu_texts(menu).index("到这块屏幕来")
    [action for action in menu.actions() if action.text() == "到这块屏幕来"][0].trigger()
    assert got == [()]


def test_come_to_this_screen_names_each_screen_when_there_are_several(qapp, monkeypatch):
    """点菜单项的时候鼠标只能在本屏，「去鼠标那块屏」在另一块屏上点不到。所以两块屏以上
    它是个子菜单，每块屏各一项，点名去哪一块。菜单是每次右键现搭的：拔了显示器再右键，
    列出来的就是现在接着的。"""
    from deskling.characters import get
    from deskling.ui import screens as screens_module

    primary = QApplication.primaryScreen()
    external = SimpleNamespace(name="DELL U2723QE")
    plugged = [primary, external]
    monkeypatch.setattr(screens_module, "screens", lambda: list(plugged))
    got = []
    named = []
    menu = builder(come_here=lambda *args: got.append(args), go_to_screen=named.append).build(
        None, get("cat"), "f", False
    )
    come = next(sub for sub in menu.findChildren(QMenu) if sub.title() == "到这块屏幕来")
    items = come.actions()
    # 离屏平台这块屏没有名字，所以是「屏幕 1」
    assert [action.text() for action in items] == ["屏幕 1", "2. DELL U2723QE"]
    assert all(not action.icon().isNull() for action in items), "子菜单项也要有图标"
    items[1].trigger()
    items[0].trigger()
    assert named == [external, primary], "点名去哪块屏，交给 go_to_screen"
    assert got == [], "子菜单里的项不走「到鼠标旁边」"

    plugged.pop()
    menu = builder(come_here=lambda *args: got.append(args), go_to_screen=named.append).build(
        None, get("cat"), "f", False
    )
    assert "到这块屏幕来" not in [sub.title() for sub in menu.findChildren(QMenu)]
    menu_texts(menu).index("到这块屏幕来")
    [action for action in menu.actions() if action.text() == "到这块屏幕来"][0].trigger()
    assert got == [()], "只剩一块屏了，回到普通的一项"


def test_no_screen_submenu_when_nobody_can_take_a_named_screen(qapp, monkeypatch):
    """接了两块屏，但接菜单的人只会「到鼠标旁边」、没给 ``go_to_screen``：那还是普通的
    一项。不摆一个点了没人接的子菜单。"""
    from deskling.characters import get
    from deskling.ui import screens as screens_module

    plugged = [QApplication.primaryScreen(), SimpleNamespace(name="DELL U2723QE")]
    monkeypatch.setattr(screens_module, "screens", lambda: list(plugged))
    got = []
    menu = builder(come_here=lambda *args: got.append(args)).build(None, get("cat"), "f", False)
    assert "到这块屏幕来" not in [sub.title() for sub in menu.findChildren(QMenu)]
    menu_texts(menu).index("到这块屏幕来")
    [action for action in menu.actions() if action.text() == "到这块屏幕来"][0].trigger()
    assert got == [()]


# ---------------------------------------------------------------- 读屏软件
def every_item(menu) -> list:
    """菜单里的每一项，连子菜单里的也算；分隔线不要（读屏软件不念它们）。"""
    out = []
    for action in menu.actions():
        if action.isSeparator():
            continue
        out.append(action)
        if action.menu() is not None:
            out.extend(every_item(action.menu()))
    return out


def test_every_tray_item_is_named_for_a_screen_reader(qapp):
    """托盘是只靠图标的：桌宠藏着的时候，能做的事全在这个菜单里。
    读屏软件念的是菜单项的文字，所以图标再明白也不算数——只有 emoji 没有字的菜单项，它念不出来。"""
    tray, _calls = build_tray(
        full_state(
            hidden=True,
            muted=True,
            focus=True,
            pomodoro=True,
            remaining=1505,
            festivals=False,
            foods=[("fish", "一条鱼", "🐟"), ("dumpling", "一盘饺子")],
            extras=[("🏮", "猜灯谜", "riddle"), ("📖", "它的收藏册", "book")],
        )
    )
    tray.set_update_available("9.9.9", "https://example.invalid/v9.9.9")
    tray._rebuild_menu()
    named = [action.text() for action in every_item(tray._menu)]
    assert all(text.strip() for text in named), f"有的菜单项没有文字: {named}"
    assert "一条鱼" in named and "一盘饺子" in named and "9.9.9" in "".join(named), (
        "子菜单里的和新版本那一行也要有字"
    )
    # 能勾的三项：勾没勾，读屏软件也说得出
    for text in ("叫声", "专注模式", "节日模式"):
        assert items(tray)[text].isCheckable(), f"「{text}」该是个能勾的"


def test_the_tray_icon_itself_has_a_name(qapp):
    """图标自己：读屏软件走到菜单栏上的它，念的是提示语。"""
    state = dict(hidden=False, muted=False)
    tray, _calls = build_tray(state)
    assert tray.toolTip() == APP_NAME
    tray.set_update_available("9.9.9", "https://example.invalid/v9.9.9")  # 提示语别被别的挤掉
    tray._rebuild_menu()
    assert tray.toolTip() == APP_NAME


def test_the_tooltip_carries_the_name_you_gave_it(qapp, monkeypatch):
    """起了名，停在托盘图标上看到的就是「应用名 · 它的名字」；没起名、清空了，就只剩应用名。
    名字每次现问：改了名说一声（``refresh_tooltip``）就换过来，头像不用重画。"""
    made = []
    real = tray_module.make_icon
    monkeypatch.setattr(
        tray_module,
        "make_icon",
        lambda *args, **kwargs: made.append(1) or real(*args, **kwargs),
    )
    state = dict(hidden=False, muted=False, pet_name=None)
    tray, _calls = build_tray(state)
    made.clear()  # 构造时画过一次
    assert tray.toolTip() == APP_NAME and tray.pet_name() == ""
    state["pet_name"] = "皮皮"
    assert tray.pet_name() == "皮皮"
    assert tray.toolTip() == APP_NAME  # 没人说一声，先不换
    tray.refresh_tooltip()
    assert tray.toolTip() == f"{APP_NAME} · 皮皮"
    state["pet_name"] = "  "  # 清空了（只剩空白也就是没起）
    tray.refresh_tooltip()
    assert tray.toolTip() == APP_NAME and tray.pet_name() == ""
    assert made == []  # 改名只换字，不重画头像


def test_the_tooltip_puts_the_name_before_the_focus_note(qapp):
    state = full_state(focus=True, pet_name="皮皮")
    tray, _calls = build_tray(state)
    assert tray.toolTip() == f"{APP_NAME} · 皮皮 · 专注模式：它在一旁安静陪着"
    state["focus"] = False
    tray._rebuild_menu()  # 弹出之前现问专注状态，提示语跟着改，名字还在
    assert tray.toolTip() == f"{APP_NAME} · 皮皮"


def test_a_tray_without_a_name_callback_is_not_troubled(qapp):
    tray, _calls = build_tray(dict(hidden=False, muted=False))
    tray.refresh_tooltip()
    assert tray.pet_name() == "" and tray.toolTip() == APP_NAME


def test_the_tray_menu_reads_english_too(qapp):
    from deskling.core import i18n

    state = full_state(foods=[("fish", "一条鱼")], extras=[("🏮", "猜灯谜", "riddle")])
    tray, _calls = build_tray(state)
    i18n.set_language("en")
    try:
        tray._rebuild_menu()
        named = [action.text() for action in every_item(tray._menu)]
        assert all(text.strip() for text in named), f"换了语言，有的菜单项没有文字: {named}"
    finally:
        i18n.set_language("zh")
