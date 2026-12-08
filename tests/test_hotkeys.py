"""全局快捷键：组合键写法的解析、三个平台后端、门面、上层的 HotkeyManager。

在哪个系统上跑这套测试都行。系统调用都留了注入口：macOS 换成假的 Carbon，Windows 换成假的
user32，于是登记、冲突、注销、消息循环、线程退出的逻辑在任何系统上都测得到。

真的去登记系统快捷键的只有 macOS 上那两条（别的系统跳过），用的也是 Ctrl+Alt+Shift+F11
这种没人用的组合键，测完就注销。Windows 的真登记路径在 macOS / Linux 上验证不了：这里
只验证逻辑，user32 是假的，要等到 Windows 上才算真试过。
按键从来不按（没有辅助功能权限，也不合成按键）：「按下之后回调被调」只验到一半——macOS 上
自己造一条 kEventHotKeyPressed 事件送给应用的事件目标，看它能不能走到登记的回调。
"""

import ctypes
import gc
import importlib
import threading
import time
from collections import deque

import pytest

from deskling import platform
from deskling.core import paths
from deskling.ui.hotkeys import ALT, BAD, CMD, CTRL, DUPLICATE, SHIFT, HotkeyManager, parse_combo

macos = importlib.import_module("deskling.platform.macos")
windows = importlib.import_module("deskling.platform.windows")
linux = importlib.import_module("deskling.platform.linux")

# 这个文件测的就是平台后端：tests/conftest.py 那条「谁都不真的去登记快捷键」的兜底不管这里
pytestmark = pytest.mark.real_hotkey_backend

F11 = 311
HELD = CTRL | ALT | SHIFT  # Ctrl+Alt+Shift+F11：没人用这个组合键
D = ord("D")


def noop():
    pass


def remove_event_handler(ref) -> None:
    """真的把装在应用事件目标上的处理器摘掉（Carbon 的 RemoveEventHandler）。"""
    lib = ctypes.cdll.LoadLibrary(macos.CARBON)
    lib.RemoveEventHandler.restype = ctypes.c_int32
    lib.RemoveEventHandler.argtypes = [ctypes.c_void_p]
    assert lib.RemoveEventHandler(ref) == 0


@pytest.fixture(autouse=True)
def clean_backend_state():
    """macos / windows 后端的登记表和缓存是模块级的：测完收拾干净，不留给后面的测试，也不留在系统里。

    真装到系统上的那个事件处理器也要摘掉。只把模块里的引用改回原样是不够的：系统里那一个
    还留着，下一次再装会报「已经装过」（-9866），后面真机的测试就都登记不上了。"""
    saved_mac = (
        macos._carbon,
        macos._handler_ref,
        macos._handler,
        dict(macos._hotkeys),
        dict(macos._hotkey_ids),
        macos._next_hotkey_id,
    )
    saved_win_api = windows._api
    installed = []  # 这条测试里真装到系统上的事件处理器
    real_install = macos._install_handler

    def install_noting_the_real_ones(api):
        ok = real_install(api)
        # 已经装着的不会再装一遍，返回的还是同一个引用：别记重了（摘两次第二次会报错）
        if ok and isinstance(api, macos._HotKeyApi) and macos._handler_ref not in installed:
            installed.append(macos._handler_ref)
        return ok

    macos._install_handler = install_noting_the_real_ones
    try:
        yield
    finally:
        macos._install_handler = real_install
        windows._hotkey_shutdown()
        macos._release_all_hotkeys()
        for ref in installed:
            remove_event_handler(ref)
        (
            macos._carbon,
            macos._handler_ref,
            macos._handler,
            _,
            _,
            macos._next_hotkey_id,
        ) = saved_mac
        macos._hotkeys.clear()
        macos._hotkeys.update(saved_mac[3])
        macos._hotkey_ids.clear()
        macos._hotkey_ids.update(saved_mac[4])
        windows._api = saved_win_api


# ---------------------------------------------------------------- 组合键的写法


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Ctrl+Alt+D", (D, CTRL | ALT)),
        ("ctrl+alt+d", (D, CTRL | ALT)),
        ("Ctrl+Shift+F5", (305, CTRL | SHIFT)),
        ("Cmd+Alt+D", (D, CMD | ALT)),
        ("Super+D", (D, CMD)),
        ("Option+Alt+D", (D, ALT)),  # Option 就是 Alt，重复写不要紧
        ("Win+Ctrl+1", (ord("1"), CMD | CTRL)),
        ("Control+Command+Q", (ord("Q"), CTRL | CMD)),
        ("Meta+K", (ord("K"), CMD)),
        ("Ctrl+space", (32, CTRL)),
        ("cmd+f12", (312, CMD)),
        ("Ctrl+Alt+Shift+K", (ord("K"), CTRL | ALT | SHIFT)),
        (" ctrl + alt + d ", (D, CTRL | ALT)),  # 加号旁边多敲了空格
        ("Ctrl＋Alt＋Ｄ", (D, CTRL | ALT)),  # 中文输入法下敲成的全角
        ("Ctrl+Ｆ５", (305, CTRL)),
    ],
)
def test_parse_combo_accepts_the_ways_people_write_them(text, expected):
    assert parse_combo(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        None,
        68,
        b"Ctrl+D",
        "",
        "   ",
        "D",  # 没带修饰键：会把打字吞掉
        "Ctrl",  # 只有修饰键
        "Shift+D",  # 只带 Shift 也一样
        "Caps+D",  # 不认识的修饰键
        "D+Ctrl",  # 主键没写在最后
        "Ctrl+",  # 加号后面空了
        "+Ctrl+D",
        "Ctrl++D",
        "Ctrl+Tab",  # 主键只认字母、数字、F1 到 F12 和 Space
        "Ctrl+Alt+Enter",
        "Ctrl+Alt+Esc",
        "Ctrl+Alt+ArrowUp",
        "Ctrl+Alt+F13",
        "Ctrl+Alt+F0",
        "Ctrl+Alt+DD",
        "Ctrl+Alt+é",
    ],
)
def test_parse_combo_rejects_anything_that_would_swallow_typing(text):
    assert parse_combo(text) is None


# ---------------------------------------------------------------- macOS 后端


class FakeCarbon:
    """Carbon 里那几个函数的替身，接口形状和 macos._HotKeyApi 一样。

    真系统给回调的是一个事件指针，编号装在里面；这里事件直接用编号表示。
    """

    def __init__(self):
        self.calls = []  # ("register", 虚拟键码, 修饰键, 编号, 目标, 选项) / ("unregister", 引用)
        self.registered = {}  # 引用 → (虚拟键码, 修饰键, 编号)
        self.status = 0  # RegisterEventHotKey 的回答；不是 0 就是失败
        self.install_status = 0  # InstallEventHandler 的回答
        self.read_status = 0  # GetEventParameter 的回答
        self.installed = None  # 装处理器时收到的 (事件类, 事件种类, 认几种, 目标)
        self.callback = None  # 装上的那个 Python 回调
        self._next_ref = 0x5000

    def register(self, code, mods, hot_key_id, target, options, out_ref):
        self.calls.append(("register", code, mods, hot_key_id.id, target, options))
        if self.status != 0:
            return self.status
        ref = self._next_ref
        self._next_ref += 1
        self.registered[ref] = (code, mods, hot_key_id.id)
        out_ref[0] = ref
        return 0

    def unregister(self, ref):
        ref = getattr(ref, "value", ref)  # 真代码交来的是 c_void_p，里面才是登记时给的引用
        self.calls.append(("unregister", ref))
        self.registered.pop(ref, None)
        return 0

    def app_target(self):
        return 0xABC

    def install_handler(self, target, callback, count, types, user_data, out_ref):
        if self.install_status != 0:
            return self.install_status
        spec = types[0]
        self.installed = (spec.eventClass, spec.eventKind, count, target)
        self.callback = callback
        out_ref[0] = 0x77
        return 0

    def event_hot_key_id(self, event, name, desired, actual_type, size, actual_size, out_data):
        if self.read_status != 0:
            return self.read_status
        out_data[0].id = event
        return 0

    def press(self, ident):
        """系统派发一条 kEventHotKeyPressed，里面装的编号是 ident。"""
        return self.callback(None, ident, None)


@pytest.fixture
def fake_carbon():
    return FakeCarbon()


def test_mac_key_codes_match_events_h():
    """键码照 HIToolbox 的 Events.h 抄（kVK_ANSI_*、kVK_F1 到 kVK_F12、kVK_Space）。"""
    letters = {
        name: macos._mac_key_code(ord(name)) for name in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    }
    assert len(set(letters.values())) == 36  # 36 个键就是 36 个不同的码，抄错一行就会撞
    for key, expected in (("A", 0x00), ("B", 0x0B), ("M", 0x2E), ("U", 0x20), ("Z", 0x06)):
        assert letters[key] == expected, key
    for key, expected in (("0", 0x1D), ("5", 0x17), ("9", 0x19)):
        assert letters[key] == expected, key
    function_keys = [macos._mac_key_code(300 + n) for n in range(1, 13)]
    assert function_keys == [0x7A, 0x78, 0x63, 0x76, 0x60, 0x61, 0x62, 0x64, 0x65, 0x6D, 0x67, 0x6F]
    assert len(set(function_keys + list(letters.values()) + [macos._mac_key_code(32)])) == 49
    assert macos._mac_key_code(32) == 0x31
    for key in (313, 999, 0, 9, ord("a")):  # F13、乱写的、Tab、小写字母
        assert macos._mac_key_code(key) is None


def test_mac_modifier_flags_match_events_h():
    assert macos._mac_modifiers(CTRL) == 0x1000
    assert macos._mac_modifiers(ALT) == 0x800  # macOS 上 Alt 就是 Option
    assert macos._mac_modifiers(SHIFT) == 0x200
    assert macos._mac_modifiers(CMD) == 0x100
    assert macos._mac_modifiers(CTRL | ALT | SHIFT | CMD) == 0x1B00
    assert macos._mac_modifiers(0) == 0
    assert macos._mac_modifiers(0xF0) == 0  # 不认识的位丢掉


def test_mac_registers_and_unregisters_through_carbon(fake_carbon):
    hits = []
    assert macos.hotkey_register(F11, HELD, lambda: hits.append("F11"), api=fake_carbon) is None
    assert fake_carbon.calls == [("register", 0x67, 0x1A00, 1, fake_carbon.app_target(), 0)]
    assert fake_carbon.installed == (0x6B657962, 5, 1, fake_carbon.app_target())  # 只认一种事件
    assert sorted(macos._hotkey_ids) == [(F11, HELD)]

    # 系统派发一条事件：按编号找到回调。不认识的编号什么都不做
    assert fake_carbon.press(1) == 0
    assert fake_carbon.press(424242) == 0
    assert hits == ["F11"]

    macos.hotkey_unregister(F11, HELD, api=fake_carbon)
    assert fake_carbon.calls[-1] == ("unregister", 0x5000)
    assert macos._hotkey_ids == {}
    assert fake_carbon.registered == {}
    fake_carbon.press(1)  # 注销之后还在路上的一条旧事件
    assert hits == ["F11"]
    macos.hotkey_unregister(F11, HELD, api=fake_carbon)  # 没登记过的：静默
    assert len([call for call in fake_carbon.calls if call[0] == "unregister"]) == 1


def test_mac_reports_conflict_for_a_combo_it_already_registered(fake_carbon):
    assert macos.hotkey_register(F11, HELD, noop, api=fake_carbon) is None
    assert macos.hotkey_register(F11, HELD, noop, api=fake_carbon) == "conflict"
    assert len(fake_carbon.registered) == 1  # 第一次的那份原样留着
    assert macos._hotkey_ids[(F11, HELD)] == 1
    assert macos.hotkey_register(F11, CTRL, noop, api=fake_carbon) is None  # 换了修饰键是另一个


def test_mac_passes_on_what_carbon_says(fake_carbon):
    fake_carbon.status = macos.EVENT_HOT_KEY_EXISTS
    assert macos.hotkey_register(F11, HELD, noop, api=fake_carbon) == "conflict"
    fake_carbon.status = -50
    assert macos.hotkey_register(F11, HELD, noop, api=fake_carbon) == "error"
    assert macos._hotkey_ids == {}

    def broken(*args):
        raise OSError("Carbon 炸了")

    fake_carbon.register = broken
    assert macos.hotkey_register(F11, HELD, noop, api=fake_carbon) == "error"


def test_mac_refuses_keys_that_are_not_ours_to_take(fake_carbon):
    assert macos.hotkey_register(999, CTRL, noop, api=fake_carbon) == "error"  # 不认识的键
    assert macos.hotkey_register(D, 0, noop, api=fake_carbon) == "error"  # 裸键
    assert macos.hotkey_register(D, SHIFT, noop, api=fake_carbon) == "error"  # 只带 Shift
    assert fake_carbon.calls == []
    assert fake_carbon.installed is None  # 连事件处理器都不用装


def test_mac_without_carbon(monkeypatch):
    monkeypatch.setattr(macos, "_carbon", False)  # 加载不了 Carbon
    assert macos.hotkey_supported() is False
    assert macos.hotkey_register(F11, HELD, noop) == "unsupported"
    macos.hotkey_unregister(F11, HELD)  # 不抛


def test_mac_supported_with_a_fake_and_when_the_handler_will_not_install(fake_carbon, monkeypatch):
    monkeypatch.setattr(macos, "_carbon", fake_carbon)
    assert macos.hotkey_supported() is True
    fake_carbon.install_status = -999
    assert macos.hotkey_register(F11, HELD, noop) == "error"
    assert fake_carbon.calls == []
    assert macos._handler_ref is False  # 装不上就不反复试了


def test_mac_handler_errors_stay_inside_the_event_handler(fake_carbon):
    def broken():
        raise RuntimeError("boom")

    hits = []
    assert macos.hotkey_register(F11, HELD, broken, api=fake_carbon) is None
    assert macos.hotkey_register(D, CMD, lambda: hits.append("D"), api=fake_carbon) is None
    assert fake_carbon.press(1) == 0  # 回调出错，处理器照样回 noErr
    fake_carbon.read_status = -9874  # 事件里读不出编号
    assert fake_carbon.press(2) == 0
    assert hits == []
    fake_carbon.read_status = 0
    assert fake_carbon.press(2) == 0
    assert hits == ["D"]


def test_mac_releases_everything(fake_carbon):
    macos.hotkey_register(F11, HELD, noop, api=fake_carbon)
    macos.hotkey_register(D, CMD, noop, api=fake_carbon)
    macos._release_all_hotkeys()
    assert fake_carbon.registered == {}
    assert macos._hotkeys == {}
    assert macos._hotkey_ids == {}


needs_a_mac = pytest.mark.skipif(paths.system() != "mac", reason="真的去登记快捷键只在 macOS 上试")


def send_hotkey_event(ident):
    """自己造一条 kEventHotKeyPressed（装着编号 ident），送给应用的事件目标。不碰键盘。

    真的按键多走了「按下 → 系统生成事件 → 排队 → run loop 派发」那一段，这里验不到；
    验的是事件进来之后能不能走到登记的回调。"""
    lib = ctypes.cdll.LoadLibrary(macos.CARBON)
    pointer = ctypes.POINTER(ctypes.c_void_p)
    lib.CreateEvent.restype = ctypes.c_int32
    lib.CreateEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        pointer,
    ]
    lib.SetEventParameter.restype = ctypes.c_int32
    lib.SetEventParameter.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    lib.SendEventToEventTarget.restype = ctypes.c_int32
    lib.SendEventToEventTarget.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.ReleaseEvent.restype = None
    lib.ReleaseEvent.argtypes = [ctypes.c_void_p]

    event = ctypes.c_void_p()
    assert (
        lib.CreateEvent(
            None,
            macos.K_EVENT_CLASS_KEYBOARD,
            macos.K_EVENT_HOT_KEY_PRESSED,
            0,
            ctypes.pointer(event),
        )
        == 0
    )
    hot_key_id = macos._EventHotKeyID(macos.HOT_KEY_SIGNATURE, ident)
    assert (
        lib.SetEventParameter(
            event,
            macos.K_EVENT_PARAM_DIRECT_OBJECT,
            macos.TYPE_EVENT_HOT_KEY_ID,
            ctypes.sizeof(hot_key_id),
            ctypes.pointer(hot_key_id),
        )
        == 0
    )
    try:
        return lib.SendEventToEventTarget(event, macos._hotkey_api().app_target())
    finally:
        lib.ReleaseEvent(event)


@needs_a_mac
def test_mac_registers_a_real_hotkey():
    """真机：Ctrl+Alt+Shift+F11 登记得上，再登记同一个报 conflict，注销后能再登记，回调收得到事件。"""
    hits = []

    def hit():
        hits.append(threading.get_ident())

    first = macos.hotkey_register(F11, HELD, hit)
    if first is not None:
        pytest.skip(f"这台 Mac 上登记不了全局快捷键（{first}），可能没有图形会话")
    try:
        assert macos.hotkey_register(F11, HELD, hit) == "conflict"
        assert sorted(macos._hotkey_ids) == [(F11, HELD)]
        ident = macos._hotkey_ids[(F11, HELD)]
        assert send_hotkey_event(ident) == 0
        assert hits == [threading.get_ident()]  # 回调被调，而且是在派发事件的那条线程上
        assert send_hotkey_event(ident + 1000) == 0
        assert len(hits) == 1  # 不认识的编号不触发

        macos.hotkey_unregister(F11, HELD)
        assert macos._hotkey_ids == {}
        assert send_hotkey_event(ident) == 0
        assert len(hits) == 1  # 注销之后还在路上的旧事件也不触发
        assert macos.hotkey_register(F11, HELD, hit) is None  # 注销后能再登记
        assert macos._hotkey_ids[(F11, HELD)] != ident
        assert macos.hotkey_register(D, 0, hit) == "error"  # 裸键真的不去登记
        assert macos.hotkey_register(D, CMD, hit) is None  # 别的进程占不占得上系统不报
    finally:
        macos._release_all_hotkeys()
    assert macos._hotkey_ids == {}


# ---------------------------------------------------------------- Windows 后端


class FakeUser32:
    """user32 / kernel32 里快捷键用得上的几个函数的替身，接口形状和 windows._HotKeyApi 一样。

    GetMessageW 真的会一直睡到有消息；这里用一个带锁的队列照样能等。deliver_hotkey() 相当于
    系统往接收线程的队列里投了一条 WM_HOTKEY。组合键被占着时回 1409，和真 Windows 一样。
    """

    def __init__(self):
        self._cond = threading.Condition()
        self._queue = deque()
        self.taken = set()  # (修饰键, 键码)：被别的程序占着的
        self.registered = {}  # 编号 → (修饰键, 键码)
        self.calls = []  # 每次调用记 (函数名, 哪条线程, 参数……)
        self.error = 0  # last_error() 的回答
        self.fail_with = 0  # 不是 0 时 RegisterHotKey 一律失败，错误码回它
        self.drop_wakeups = False  # True 时把叫醒消息吞掉：接收线程装死

    def register(self, hwnd, ident, mods, vk):
        self.calls.append(("register", threading.get_ident(), ident, mods, vk))
        if (mods, vk) in self.taken or (mods, vk) in self.registered.values():
            self.error = windows.ERROR_HOTKEY_ALREADY_REGISTERED
            return 0
        if self.fail_with:
            self.error = self.fail_with
            return 0
        self.registered[ident] = (mods, vk)
        return 1

    def unregister(self, hwnd, ident):
        self.calls.append(("unregister", threading.get_ident(), ident))
        return 1 if self.registered.pop(ident, None) else 0

    def peek_message(self, *args):
        return 0

    def get_message(self, out, *args):
        with self._cond:
            while not self._queue:
                if not self._cond.wait(5.0):
                    return -1  # 一直没消息：当出错退出，别把测试挂死
            message, wparam, lparam = self._queue.popleft()
        out[0].message = message
        out[0].wParam = wparam
        out[0].lParam = lparam
        return 0 if message == windows.WM_QUIT else 1

    def post_thread_message(self, thread_id, message, wparam, lparam):
        self.calls.append(("post", threading.get_ident(), thread_id, message))
        if not (self.drop_wakeups and message == windows._WAKE_MESSAGE):
            self._put(message, wparam, lparam)
        return 1

    def current_thread_id(self):
        return threading.get_ident()

    def last_error(self):
        return self.error

    def _put(self, message, wparam=0, lparam=0):
        with self._cond:
            self._queue.append((message, wparam, lparam))
            self._cond.notify()

    def deliver_hotkey(self, ident):
        """系统往接收线程的队列里投了一条 WM_HOTKEY，wParam 是登记时给的编号。"""
        self._put(windows.WM_HOTKEY, ident, 0)

    @staticmethod
    def wait_until(predicate, timeout=5.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.005)
        return False


@pytest.fixture
def user32(monkeypatch):
    """把 Windows 后端指到假的 user32 上；哪个系统上都能用。"""
    fake = FakeUser32()
    monkeypatch.setattr(windows, "_api", fake)
    yield fake


def win_mods(mods):
    """统一修饰键位掩码 → RegisterHotKey 实际收到的标志（带 MOD_NOREPEAT）。"""
    return windows._win_modifiers(mods) | windows.MOD_NOREPEAT


def test_win_key_codes_match_winuser_h():
    """字母数字的虚拟键码就是大写 ASCII 码，F1 是 0x70。"""
    for key, expected in (("A", 0x41), ("Z", 0x5A), ("M", 0x4D), ("0", 0x30), ("9", 0x39)):
        assert windows._win_key_code(ord(key)) == expected, key
    assert windows._win_key_code(301) == 0x70
    assert windows._win_key_code(F11) == 0x7A
    assert windows._win_key_code(312) == 0x7B
    assert windows._win_key_code(32) == 0x20
    for key in (313, 999, 0, 9, ord("a")):  # F13、乱写的、Tab、小写字母
        assert windows._win_key_code(key) is None
    assert windows._win_modifiers(CTRL) == 0x0002
    assert windows._win_modifiers(ALT) == 0x0001
    assert windows._win_modifiers(SHIFT) == 0x0004
    assert windows._win_modifiers(CMD) == windows.MOD_WIN  # Cmd 位在 Windows 上是 Win 键
    assert windows._win_modifiers(CTRL | ALT | SHIFT | CMD) == 0x000F
    assert windows._win_modifiers(0xF0) == 0


def test_win_msg_struct_has_the_size_winuser_h_says():
    """MSG 的布局按指针宽度算：64 位 48 字节，32 位 28 字节。写错了 GetMessageW 会写坏内存。"""
    pointer = ctypes.sizeof(ctypes.c_void_p)
    assert ctypes.sizeof(windows._MSG) == (28 if pointer == 4 else 48)
    assert ctypes.sizeof(windows._POINT) == 8


def test_win_says_supported_only_on_windows(monkeypatch):
    monkeypatch.setattr(windows, "_api", None)  # 让它真去加载一次
    assert windows.hotkey_supported() is (paths.system() == "windows")


def test_win_builds_its_prototypes_even_where_there_is_no_windll(monkeypatch):
    """_HotKeyApi 只有 Windows 上才构造得出来。把 WinDLL 换成假的，在别的系统上也走一遍构造：
    拼错一个函数名、漏声明一个原型，不用等到 Windows 上才发现。"""
    made = {}

    class FakeFunction:
        __slots__ = ("restype", "argtypes")

        def __init__(self):
            self.restype, self.argtypes = None, None

    class FakeLibrary:
        def __init__(self, name):
            self.name, self.functions = name, {}

        def __getattr__(self, name):
            return self.functions.setdefault(name, FakeFunction())

    def fake_windll(name, **options):
        made[name] = FakeLibrary(name)
        return made[name]

    monkeypatch.setattr(ctypes, "WinDLL", fake_windll, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 0, raising=False)
    api = windows._HotKeyApi()
    assert sorted(made) == ["kernel32", "user32"]
    user32 = made["user32"].functions
    for name, count in (
        ("RegisterHotKey", 4),
        ("UnregisterHotKey", 2),
        ("PeekMessageW", 5),
        ("GetMessageW", 4),
        ("PostThreadMessageW", 4),
    ):
        assert len(user32[name].argtypes) == count, name
        assert user32[name].restype is not None, name
    assert made["kernel32"].functions["GetCurrentThreadId"].argtypes == []
    assert callable(api.last_error)


def test_win_hotkeys_are_unsupported_outside_windows(monkeypatch):
    monkeypatch.setattr(windows, "_api", False)  # user32 加载不了
    assert windows.hotkey_supported() is False
    assert windows.hotkey_register(F11, HELD, noop) == "unsupported"
    windows.hotkey_unregister(F11, HELD)  # 不抛


def test_win_registers_on_a_background_thread_and_fires_from_its_loop(user32):
    hits = []
    assert windows.hotkey_supported() is True
    assert windows.hotkey_register(F11, HELD, lambda: hits.append("F11")) is None
    assert windows.hotkey_register(D, CTRL | ALT, lambda: hits.append("D")) is None
    calls = [call for call in user32.calls if call[0] == "register"]
    assert [(call[2], call[3], call[4]) for call in calls] == [
        (1, win_mods(HELD), 0x7A),  # 编号从 1 起；按住不放只触发一次（MOD_NOREPEAT）
        (2, win_mods(CTRL | ALT), 0x44),
    ]
    receiver = windows._receiver
    assert {call[1] for call in calls} == {receiver._thread.ident}  # 都是在接收线程上登记的
    assert receiver._thread.ident != threading.get_ident()

    # 系统投 WM_HOTKEY：回调在接收线程上被调；不是我们登记的编号不看
    user32.deliver_hotkey(1)
    user32.deliver_hotkey(31337)
    user32.deliver_hotkey(2)
    user32.deliver_hotkey(1)
    assert user32.wait_until(lambda: hits == ["F11", "D", "F11"])

    windows.hotkey_unregister(F11, HELD)
    assert user32.wait_until(lambda: 1 not in user32.registered)
    assert [call for call in user32.calls if call[0] == "unregister"][-1][1:] == (
        receiver._thread.ident,
        1,
    )
    user32.deliver_hotkey(1)  # 注销之后还在路上的一条
    user32.deliver_hotkey(2)  # 用后面这条当栏杆：它到了，前面那条就处理完了
    assert user32.wait_until(lambda: hits == ["F11", "D", "F11", "D"])
    windows.hotkey_unregister(F11, HELD)  # 没登记过的：静默，照样有人回话
    assert sorted(user32.registered) == [2]


def test_win_reports_conflict(user32):
    assert windows.hotkey_register(F11, HELD, noop) is None
    assert windows.hotkey_register(F11, HELD, noop) == "conflict"  # 自己登记过的
    user32.taken.add((win_mods(CTRL), ord("Q")))
    assert windows.hotkey_register(ord("Q"), CTRL, noop) == "conflict"  # 别的程序占着：系统回 1409
    assert sorted(user32.registered) == [1]
    user32.taken.clear()
    user32.fail_with = 5  # 别的错误
    assert windows.hotkey_register(ord("Q"), CTRL, noop) == "error"
    assert windows.hotkey_register(999, CTRL, noop) == "error"  # 不认识的键
    assert windows.hotkey_register(D, 0, noop) == "error"  # 裸键
    assert windows.hotkey_register(D, SHIFT, noop) == "error"  # 只带 Shift
    assert sorted(user32.registered) == [1]


def test_win_refuses_bad_keys_before_starting_a_thread(user32):
    assert windows.hotkey_register(999, CTRL, noop) == "error"
    assert windows.hotkey_register(D, 0, noop) == "error"
    assert windows.hotkey_register(D, SHIFT, noop) == "error"
    assert windows._receiver is None
    assert user32.calls == []


def test_win_handler_errors_stay_inside_the_receiver_thread(user32):
    def broken():
        raise RuntimeError("boom")

    hits = []
    assert windows.hotkey_register(F11, HELD, broken) is None
    assert windows.hotkey_register(D, CTRL, lambda: hits.append("D")) is None
    user32.deliver_hotkey(1)
    user32.deliver_hotkey(2)
    assert user32.wait_until(lambda: hits == ["D"])  # 第一条的异常没有把消息循环带走
    assert not windows._receiver.dead.is_set()


def test_win_registering_from_inside_a_handler_does_not_deadlock(user32):
    """回调在接收线程上被调：里面又去登记快捷键，不能再干等接收线程回话。"""
    answers = []

    def handler():
        answers.append(windows.hotkey_register(D, CTRL, noop))

    assert windows.hotkey_register(F11, HELD, handler) is None
    user32.deliver_hotkey(1)
    assert user32.wait_until(lambda: len(answers) == 1)
    assert answers == [None]
    assert sorted(user32.registered) == [1, 2]


def test_win_shuts_the_receiver_down_cleanly(user32):
    windows.hotkey_register(F11, HELD, noop)
    windows.hotkey_register(D, CTRL, noop)
    receiver = windows._receiver
    windows._hotkey_shutdown()
    assert receiver.dead.is_set()
    assert not receiver._thread.is_alive()
    assert user32.registered == {}  # 退出之前全部注销
    assert windows._receiver is None
    windows.hotkey_unregister(F11, HELD)  # 停了之后注销：静默
    assert windows.hotkey_register(F11, HELD, noop) is None  # 再用的时候重新起一条
    assert windows._receiver is not receiver
    assert windows._receiver.thread_id


def test_win_replaces_a_receiver_that_has_died(user32):
    assert windows.hotkey_register(F11, HELD, noop) is None
    old = windows._receiver
    old.stop()  # 线程退了，模块却还指着它
    started = time.monotonic()
    windows.hotkey_unregister(F11, HELD)  # 不能白等一个 5 秒
    assert time.monotonic() - started < 1.0
    assert windows.hotkey_register(F11, HELD, noop) is None
    assert windows._receiver is not old


def test_win_a_silent_receiver_does_not_hang_the_caller(monkeypatch):
    """接收线程不回话（装死）：调用方等一小会儿就按没办成返回，之后也不留一个没人认领的快捷键。"""
    fake = FakeUser32()
    monkeypatch.setattr(windows, "_api", fake)
    assert windows.hotkey_register(D, CTRL, noop) is None  # 先让它正常起步
    monkeypatch.setattr(windows, "_HOTKEY_TIMEOUT", 0.05)  # 只影响等回话的时间
    fake.drop_wakeups = True
    started = time.monotonic()
    assert windows.hotkey_register(F11, HELD, noop) == "error"
    assert time.monotonic() - started < 1.0
    assert sorted(fake.registered) == [1]  # 装死的时候什么也没登记上
    fake.drop_wakeups = False
    fake._put(windows._WAKE_MESSAGE, 0, 0)  # 叫醒消息这才送到：那件没人等的事会被办掉
    assert windows.hotkey_register(F11, HELD, noop) is None  # 排在它后面
    assert sorted(fake.registered) == [1, 2]  # 作废的那件发现调用方已经走了，没登记也没占编号


def test_win_receiver_cycles_ids():
    receiver = windows._Receiver(FakeUser32())
    assert receiver._take_id() == 1
    receiver._next_id = windows.LAST_FREE_ID
    assert receiver._take_id() == windows.LAST_FREE_ID
    assert receiver._take_id() == 1  # 不带窗口的快捷键编号只能用到 0xBFFF


# ---------------------------------------------------------------- Linux 后端、三个后端的导入、门面


def test_every_backend_imports_on_any_system():
    """在哪个系统上跑都得能导入三个后端（tests/test_platform.py 也这么要求）。"""
    for name in ("macos", "windows", "linux"):
        backend = importlib.import_module("deskling.platform." + name)
        assert callable(backend.hotkey_supported)
        assert callable(backend.hotkey_register)
        assert callable(backend.hotkey_unregister)


def test_linux_does_not_do_hotkeys():
    assert linux.hotkey_supported() is False
    assert linux.hotkey_register(F11, HELD, noop) == "unsupported"
    linux.hotkey_unregister(F11, HELD)  # 不抛


def test_mac_says_supported_only_on_mac(monkeypatch):
    monkeypatch.setattr(macos, "_carbon", None)  # 让它真去加载一次
    assert macos.hotkey_supported() is (paths.system() == "mac")


class BrokenBackend:
    def hotkey_supported(self):
        raise OSError("后端炸了")

    def hotkey_register(self, key, mods, handler):
        raise OSError("后端炸了")

    def hotkey_unregister(self, key, mods):
        raise OSError("后端炸了")


class OddBackend:
    hotkey_supported = staticmethod(lambda: 1)
    hotkey_register = staticmethod(lambda key, mods, handler: "没听过的一种回答")
    hotkey_unregister = staticmethod(lambda key, mods: None)


def test_facade_never_raises(monkeypatch):
    monkeypatch.setattr(platform, "current", lambda: BrokenBackend())
    assert platform.hotkey_supported() is False
    assert platform.hotkey_register(F11, HELD, noop) == "error"
    platform.hotkey_unregister(F11, HELD)


def test_facade_normalizes_what_the_backend_answers(monkeypatch):
    assert platform.HOTKEY_REASONS == ("unsupported", "conflict", "error")
    monkeypatch.setattr(platform, "current", lambda: OddBackend())
    assert platform.hotkey_supported() is True
    assert platform.hotkey_register(F11, HELD, noop) == "error"


# ---------------------------------------------------------------- HotkeyManager


class FakeBackend:
    """平台层门面的替身：记下谁登记了什么；press() 模拟用户按下。"""

    def __init__(self):
        self.calls = []  # ("register" / "unregister", key, mods)
        self.handlers = {}  # (key, mods) → 回调
        self.taken = set()  # 回答 conflict 的组合键
        self.answer = None  # 不是 None 就一律这么回答
        self.broken = False  # True 就抛异常

    def hotkey_register(self, key, mods, handler):
        self.calls.append(("register", key, mods))
        if self.broken:
            raise OSError("平台层炸了")
        if self.answer is not None:
            return self.answer
        if (key, mods) in self.taken:
            return "conflict"
        self.handlers[(key, mods)] = handler
        return None

    def hotkey_unregister(self, key, mods):
        self.calls.append(("unregister", key, mods))
        self.handlers.pop((key, mods), None)

    def press(self, combo):
        self.handlers[combo]()


@pytest.fixture
def backend():
    return FakeBackend()


def test_manager_starts_out_quiet(backend):
    """构造的时候不碰平台层：没 apply 过就什么也不会登记，没有 QApplication 也构造得出。"""
    manager = HotkeyManager(backend=backend)
    assert manager.active == {}
    assert backend.calls == []
    manager.clear()  # 没登记过就是空操作
    assert backend.calls == []


def test_manager_applies_bindings(backend):
    manager = HotkeyManager(backend=backend)
    got = []
    manager.triggered.connect(got.append)
    assert manager.apply({"come": "Ctrl+Alt+D", "pat": "Ctrl+Alt+P", "chat": ""}) == {}
    assert manager.active == {"come": (D, CTRL | ALT), "pat": (ord("P"), CTRL | ALT)}
    assert backend.calls == [("register", D, CTRL | ALT), ("register", ord("P"), CTRL | ALT)]
    backend.press((D, CTRL | ALT))
    backend.press((ord("P"), CTRL | ALT))
    assert got == ["come", "pat"]
    # 留空、None、全是空格：这个动作不设快捷键
    assert manager.apply({"come": "  ", "pat": None, "chat": "\t"}) == {}
    assert manager.active == {}
    assert backend.calls[2:] == [
        ("unregister", D, CTRL | ALT),
        ("unregister", ord("P"), CTRL | ALT),
    ]
    assert backend.handlers == {}


def test_manager_explains_what_did_not_work(backend):
    manager = HotkeyManager(backend=backend)
    backend.taken.add((ord("K"), CTRL | ALT))
    failures = manager.apply(
        {
            "come": "Ctrl+Alt+D",  # 好
            "pat": "D",  # 没带修饰键
            "chat": "Ctrl+Alt+D",  # 和 come 写了同一个组合键
            "look": "Alt+Tab",  # 主键不认
            "feed": "Shift+K",  # 只带 Shift
            "nap": "Ctrl+Alt+K",  # 平台层说被占了
            "peek": "Ctrl+Alt+P",  # 好
        }
    )
    assert failures == {
        "pat": BAD,
        "chat": DUPLICATE,
        "look": BAD,
        "feed": BAD,
        "nap": "conflict",
    }
    assert manager.active == {"come": (D, CTRL | ALT), "peek": (ord("P"), CTRL | ALT)}


def test_manager_passes_platform_reasons_through(backend):
    for reason in ("unsupported", "conflict", "error"):
        backend.answer = reason
        assert HotkeyManager(backend=backend).apply({"come": "Ctrl+Alt+D"}) == {"come": reason}
    backend.answer = "没听过的一种回答"  # 平台层答了个约定之外的：按 error 算，界面只认那么几个词
    assert HotkeyManager(backend=backend).apply({"come": "Ctrl+Alt+D"}) == {"come": "error"}
    backend.answer = None
    backend.broken = True
    assert HotkeyManager(backend=backend).apply({"come": "Ctrl+Alt+D"}) == {"come": "error"}
    assert backend.handlers == {}


def test_manager_reapplies_the_same_settings(backend):
    """设置窗口每保存一次就 apply 一遍：同样的组合键不能报 conflict，旧的那份先注销。"""
    manager = HotkeyManager(backend=backend)
    assert manager.apply({"come": "Ctrl+Alt+D"}) == {}
    assert manager.apply({"come": "Ctrl+Alt+D"}) == {}
    assert backend.calls == [
        ("register", D, CTRL | ALT),
        ("unregister", D, CTRL | ALT),
        ("register", D, CTRL | ALT),
    ]


def test_manager_ignores_callbacks_from_before_a_clear(backend):
    manager = HotkeyManager(backend=backend)
    got = []
    manager.triggered.connect(got.append)
    manager.apply({"come": "Ctrl+Alt+D"})
    stale = backend.handlers[(D, CTRL | ALT)]
    manager.clear()
    assert backend.calls[-1] == ("unregister", D, CTRL | ALT)
    stale()  # 排在事件队列里的旧回调这时候才到
    assert got == []
    manager.apply({"come": "Ctrl+Alt+D"})  # 同一个组合键重新登记：旧凭据还是作废
    assert backend.handlers[(D, CTRL | ALT)] is not stale
    stale()
    assert got == []
    backend.press((D, CTRL | ALT))
    assert got == ["come"]


def test_manager_emits_on_the_main_thread(backend, qtbot, qapp):
    """平台层在别的工作线程上调回调时，triggered 还是回到主线程才发。"""
    manager = HotkeyManager(backend=backend)
    assert manager.apply({"come": "Ctrl+Alt+D"}) == {}
    seen = []
    manager.triggered.connect(lambda action: seen.append((action, threading.get_ident())))
    worker = threading.Thread(target=backend.press, args=((D, CTRL | ALT),))
    with qtbot.waitSignal(manager.triggered, timeout=5000):
        worker.start()
    worker.join(5)
    assert seen == [("come", threading.main_thread().ident)]
    assert seen[0][1] != worker.ident
    assert manager.thread() is qapp.thread()  # 管理器住在应用（主线程）所在的线程上
    assert threading.main_thread().ident == threading.get_ident()  # 这条测试自己也在主线程跑


def test_manager_unregisters_when_it_is_collected(backend):
    """忘了 clear() 也不能留着一个吞按键的快捷键：管理器被回收时顺手注销。"""
    manager = HotkeyManager(backend=backend)
    assert manager.apply({"come": "Ctrl+Alt+D"}) == {}
    del manager
    gc.collect()
    assert backend.calls[-1] == ("unregister", D, CTRL | ALT)
    assert backend.handlers == {}


@needs_a_mac
def test_manager_on_the_real_platform_mac():
    """真机：管理器通过门面真的登记上，clear() 之后系统里不留东西。"""
    reason = platform.hotkey_register(D, CMD, noop)
    if reason is not None:
        pytest.skip(f"这台 Mac 上登记不了全局快捷键（{reason}），可能没有图形会话")
    platform.hotkey_unregister(D, CMD)
    manager = HotkeyManager()
    try:
        assert manager.apply({"come": "Ctrl+Alt+Shift+F11", "pat": "", "chat": "Ctrl+Alt+D"}) == {}
        assert manager.active == {"come": (F11, HELD), "chat": (D, CTRL | ALT)}
        assert (
            platform.hotkey_register(F11, HELD, noop) == "conflict"
        )  # 管理器登记着的，平台层看得见
    finally:
        manager.clear()
    assert manager.active == {}
    assert platform.hotkey_register(F11, HELD, noop) is None  # 系统里确实没有了
    platform.hotkey_unregister(F11, HELD)
