"""托盘图标和右键菜单：菜单跟着当前状态变，点菜单项能调到对应的动作。"""

from PySide6.QtWidgets import QMenu, QSystemTrayIcon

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
    calls = []

    def record(name):
        return lambda *args: calls.append((name,) + args)

    tray = TrayIcon(
        is_hidden=lambda: state["hidden"],
        set_hidden=record("hidden"),
        is_muted=lambda: state["muted"],
        set_muted=record("muted"),
        toggle_chat=record("chat") if state.get("chat", True) else None,
        open_settings=record("settings") if state.get("settings", True) else None,
        quit_app=record("quit"),
    )
    return tray, calls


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
