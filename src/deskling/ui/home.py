"""它的小窝：屏幕角上的一块小垫子，旁边是食盆和玩具。

独立的小窗：无边框、透明、不抢焦点，垫在别的窗口底下（见 ``platform.sink_window``），
所以不挡手头的活；从桌宠的右键菜单里能整个收起来。困了自己走回垫子上睡是 sim 的事，
这里只管三样：垫子在哪（``footing()``）、把它画出来、食盆和玩具点得动。

默认没有小窝。关着、收起来、或者这块系统上垫不到别的窗口底下的时候，窗口不显示，
``footing()`` 回 None，它的日子和没有小窝时一模一样。

垫子此刻摆在哪儿只放在内存里，不存盘；存盘的只有「有没有、藏没藏、哪块屏、哪个角」
四项配置。所有跑进 Qt 的回调都包了防护：出错只记日志，不带崩主程序。
"""

from __future__ import annotations

import functools
import logging
import time
import traceback
from typing import Callable, Optional, Sequence, Tuple

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from deskling import platform
from deskling.core import i18n
from deskling.core.config import HOME_CORNERS, HomeConfig
from deskling.render.primitives import ell, no_pen, outline_ell, pen
from deskling.ui import icons
from deskling.ui import screens as screen_tools
from deskling.ui.menu import feed_menu

log = logging.getLogger(__name__)

W, H = 292, 46  # 小窝窗口的大小（逻辑像素）。做得很扁：透明的地方也会拦下点击，越薄越不挡事
# 下面这些坐标都按「贴着屏幕右下角」写的，左下角左右翻过来（HomeWindow._mx）
MAT = (182.0, 34.0, 66.0, 11.0)  # 垫子：(中心 x, 中心 y, 半宽, 半高)
BOWL = (270.0, 33.0)  # 食盆的中心
BALL = (74.0, 35.0, 11.0)  # 毛线球：(中心 x, 中心 y, 半径)
TRINKETS = ((7.0, 32.0), (29.0, 32.0), (51.0, 32.0))  # 摆件的中心，排在离屏幕角最远的那头
TRINKET_SIZE = 22  # 摆件画多大
# 点了算「点食盆」「点玩具」的范围（x, y, 宽, 高）：比画出来的大一圈，好点中
FEED_ZONE = (252, 16, 40, 30)
TOY_ZONE = (54, 16, 38, 30)
POLL_MS = 1000  # 养着小窝的时候多久对一次位置（拔了显示器、改了分辨率、桌宠藏起来了……）
CLICK_SLOP = 6  # 按下到松开挪了这么远，就不算点了一下
COMPLAIN_EVERY_SEC = 300.0  # 「垫不到底下」这句话最多五分钟记一次

# 配色和节日小物（render/decor.py）是一路的：纸色、暖褐色的描边
_MAT_TOP = (246, 228, 202)
_MAT_BOT = (220, 190, 152)
_MAT_IN_TOP = (252, 244, 230)
_MAT_IN_BOT = (240, 224, 200)
_LINE = (146, 116, 90)
_STITCH = (176, 142, 106)
_BOWL_TOP = (250, 238, 222)
_BOWL_BOT = (226, 186, 158)
_BOWL_IN = (198, 152, 122)
_FOOD = (146, 104, 74)
_BALL_TOP = (246, 202, 96)
_BALL_BOT = (222, 162, 66)
_BALL_LINE = (170, 112, 56)
_SHADOW = (60, 44, 30, 40)
_GLOW = (255, 236, 170, 120)

_HOME_ICON = "🏠"  # 右键菜单里的「小窝」
_HIDE_ICON = "🙈"
_SHOW_ICON = "👀"
_CORNER_ICON = "🧭"
_SCREEN_ICON = "🖥"

_GUARD_ERRORS = []  # 被接住的异常


def guard_errors() -> list:
    return list(_GUARD_ERRORS)


def _guarded(min_interval: float = 60.0):
    """包住每个 Qt 回调：出错只记日志（限频），不让异常穿到 C++ 层。"""

    def decorator(fn):
        last = [None]  # 上一次记日志的时刻；None = 还没记过

        @functools.wraps(fn)
        def wrapper(self, *args, **kwargs):
            try:
                return fn(self, *args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                _GUARD_ERRORS.append((fn.__name__, repr(exc)))
                now = time.monotonic()
                if last[0] is None or now - last[0] >= min_interval:
                    last[0] = now
                    # 只记格式化好的文字：攥着异常对象会把栈帧（连带里面的画笔）留到以后才释放
                    log.error(
                        "%s 出错，已忽略（%s 秒内不再重复记录）\n%s",
                        fn.__name__,
                        min_interval,
                        traceback.format_exc(),
                    )
            return None

        return wrapper

    return decorator


def _screen_name(screen) -> str:
    """系统给这块屏幕起的名字。屏幕对象上 ``name`` 是个方法，假的可能是个属性，都认。"""
    name = getattr(screen, "name", "")
    if callable(name):
        name = name()
    return str(name or "").strip()


class HomeActions:
    """小窝菜单上的几件事，点下去做什么。每次右键时由外面现给。"""

    __slots__ = ("set_enabled", "set_hidden", "set_corner", "set_screen")

    def __init__(
        self,
        *,
        set_enabled: Callable[[bool], object],
        set_hidden: Callable[[bool], object],
        set_corner: Callable[[str], object],
        set_screen: Callable[[str], object],
    ) -> None:
        self.set_enabled = set_enabled
        self.set_hidden = set_hidden
        self.set_corner = set_corner
        self.set_screen = set_screen


def fill_home_menu(
    menu: QMenu,
    home: HomeConfig,
    actions: HomeActions,
    screens: Optional[Callable[[], Sequence[object]]] = None,
) -> QMenu:
    """把「小窝」的几项填进 ``menu``（桌宠右键菜单的子菜单和小窝自己的右键菜单共用）：
    有没有小窝（可勾选）、暂时收起来 / 摆回来、放在哪个角、放在哪块屏幕。

    勾选状态按 ``home`` 现画；点下去只调 ``actions`` 上的那几件事，改设置是外面的事。
    接了两块以上屏幕才出「放在哪块屏幕」。返回 ``menu`` 本身。
    """
    show = QAction(icons.emoji_icon(_HOME_ICON), i18n.tr("menu_home_show"), menu)
    show.setCheckable(True)
    show.setChecked(home.enabled)
    show.triggered.connect(lambda on: actions.set_enabled(bool(on)))
    menu.addAction(show)

    hide = QAction(
        icons.emoji_icon(_SHOW_ICON if home.hidden else _HIDE_ICON),
        i18n.tr("menu_home_unhide") if home.hidden else i18n.tr("menu_home_hide"),
        menu,
    )
    hide.setEnabled(home.enabled)  # 都没有小窝，谈不上收起来
    hide.triggered.connect(lambda _checked=False: actions.set_hidden(not home.hidden))
    menu.addAction(hide)

    menu.addSeparator()

    corner = menu.addMenu(icons.emoji_icon(_CORNER_ICON), i18n.tr("menu_home_corner"))
    group = QActionGroup(corner)
    names = {
        "left": i18n.tr("menu_home_corner_left"),
        "right": i18n.tr("menu_home_corner_right"),
    }
    for cid in HOME_CORNERS:
        act = QAction(names[cid], corner, checkable=True)
        act.setChecked(home.corner == cid)
        act.triggered.connect(lambda _checked=False, picked=cid: actions.set_corner(picked))
        group.addAction(act)
        corner.addAction(act)

    found = list((screens if screens is not None else screen_tools.screens)())
    if len(found) > 1:
        where = menu.addMenu(icons.emoji_icon(_SCREEN_ICON), i18n.tr("menu_home_screen"))
        group = QActionGroup(where)
        for index, screen in enumerate(found, 1):
            act = QAction(screen_tools.screen_label(screen, index), where, checkable=True)
            # 回调里只带屏幕的名字，不攥着屏幕对象
            act.setChecked(home.screen == _screen_name(screen))
            act.triggered.connect(
                lambda _checked=False, picked=_screen_name(screen): actions.set_screen(picked)
            )
            group.addAction(act)
            where.addAction(act)
    return menu


# ---------------------------------------------------------------- 画
def _draw_mat(p: QPainter, cx: float, cy: float, rx: float, ry: float) -> None:
    no_pen(p)
    p.setBrush(QColor(*_SHADOW))
    ell(p, cx, cy + 3, rx + 2, ry)
    outline_ell(p, cx, cy, rx, ry, _MAT_TOP, _MAT_BOT, _LINE, 2.0)
    outline_ell(p, cx, cy, rx - 9, ry - 4.5, _MAT_IN_TOP, _MAT_IN_BOT, (206, 178, 142), 1.2)
    # 一圈缝线
    p.setPen(QPen(QColor(*_STITCH), 1.2, Qt.DashLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    ell(p, cx, cy, rx - 4.5, ry - 2.2)


def _draw_bowl(p: QPainter, cx: float, cy: float) -> None:
    no_pen(p)
    p.setBrush(QColor(*_SHADOW))
    ell(p, cx, cy + 7.5, 16, 3.5)
    outline_ell(p, cx, cy, 15.5, 7.5, _BOWL_TOP, _BOWL_BOT, _LINE, 2.0)
    no_pen(p)
    p.setBrush(QColor(*_BOWL_IN))
    ell(p, cx, cy - 1.5, 11.5, 3.6)
    p.setBrush(QColor(*_FOOD))  # 碗里总有几粒
    for dx, dy, r in ((-4.5, -1.6, 2.1), (0.3, -2.3, 2.3), (4.8, -1.4, 2.0)):
        ell(p, cx + dx, cy + dy, r, r * 0.8)


def _draw_ball(p: QPainter, cx: float, cy: float, r: float) -> None:
    no_pen(p)
    p.setBrush(QColor(*_SHADOW))
    ell(p, cx, cy + r * 0.7, r + 2, 3.2)
    outline_ell(p, cx, cy, r, r, _BALL_TOP, _BALL_BOT, _BALL_LINE, 2.0)
    pen(p, _BALL_LINE, 1.3)
    # 几道绕线：都收在球里面，露不出头
    for dx, dy, rw, rh in (
        (-0.45, -0.1, 0.5, 0.85),
        (0.0, 0.0, 0.7, 0.62),
        (0.45, 0.15, 0.5, 0.75),
    ):
        x, y = cx + dx * r - rw * r, cy + dy * r - rh * r
        p.drawArc(QRectF(x, y, 2 * rw * r, 2 * rh * r), 30 * 16, 160 * 16)
    # 线头：从球边上甩出去一小截
    path = QPainterPath()
    path.moveTo(cx + r * 0.72, cy + r * 0.55)
    path.cubicTo(
        cx + r * 1.1, cy + r * 0.95, cx + r * 1.5, cy + r * 0.5, cx + r * 1.9, cy + r * 0.8
    )
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


class HomeWindow(QWidget):
    """屏幕角上的小窝。同一时间只摆一个。"""

    def __init__(
        self,
        parent=None,
        *,
        is_clear: Optional[Callable[[], bool]] = None,
        sink: Optional[Callable[[QWidget], bool]] = None,
        on_play: Optional[Callable[[], None]] = None,
        menu_actions: Optional[Callable[[], HomeActions]] = None,
        feed_items: Optional[Callable[[], Sequence[Sequence[str]]]] = None,
        feed: Optional[Callable[..., None]] = None,
        screens: Optional[Callable[[], Sequence[object]]] = None,
        poll_ms: int = POLL_MS,
    ) -> None:
        """
        ``is_clear``        现在适不适合把小窝摆出来（桌宠露着、屏幕没锁）。不传就当作可以
        ``sink``            把窗口垫到别的窗口底下的办法，垫不了返回 False。不传就问平台层；
                            测试里换成假的（离屏平台上真的办法一律回答「垫不了」）
        ``on_play``         点了玩具：它玩一小下
        ``menu_actions``    右键菜单上那几件事（见 ``HomeActions``），每次右键现问
        ``feed_items`` / ``feed``  能喂的东西和怎么喂，和桌宠右键菜单「喂它吃点东西」是同一份
        ``screens``         现在接着哪些屏幕；不传就问 Qt
        """
        super().__init__(None, platform.home_window_flags())
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)  # 指到食盆、玩具上提亮一下
        self.setFixedSize(W, H)
        self._clear_fn = is_clear
        self._sink_fn = sink if sink is not None else platform.sink_window
        self._on_play = on_play
        self._menu_actions = menu_actions
        self._feed_items = feed_items
        self._feed = feed
        self._screens = screens if screens is not None else screen_tools.screens
        self._home = HomeConfig()
        self._screen_rect = QRect()
        self._trinkets: Tuple[str, ...] = ()
        self._icons: Tuple[object, ...] = ()
        self._hover: Optional[str] = None  # 鼠标正指在 "feed"（食盆）还是 "toy"（玩具）上
        self._press_at: Optional[QPoint] = None
        self._complained_at: Optional[float] = None  # 上一次说「垫不到底下」是什么时候
        self._timer = QTimer(self, interval=max(50, int(poll_ms)), timeout=self.sync)
        app = QApplication.instance()
        if app is not None:  # 拔了显示器、接上了一块：马上对一遍位置，不等下一拍
            app.screenAdded.connect(self._screens_changed)
            app.screenRemoved.connect(self._screens_changed)
        self.retranslate()

    # ------------------------------------------------------------ 外面问的
    @property
    def config(self) -> HomeConfig:
        return self._home

    @property
    def trinkets(self) -> Tuple[str, ...]:
        """垫子边上此刻摆着的那几件（图标），最近叼回来的排在最后。"""
        return self._trinkets

    def footing(self) -> Optional[Tuple[int, int]]:
        """垫子此刻在哪：屏幕坐标的 (垫子中心 x, 地面 y)，和桌宠的脚底是同一个说法。
        小窝没摆出来（关着、收起来、垫不到底下）就是 None——它就不用回来睡。"""
        if not self.isVisible():
            return None
        return self.x() + int(round(self._mx(MAT[0]))), self.y() + H

    def screen_rect(self) -> QRect:
        """小窝所在那块屏幕的可用区域。没摆过就是空矩形。"""
        return QRect(self._screen_rect)

    def retranslate(self) -> None:
        text = i18n.tr("a11y_home")
        self.setAccessibleName(text)
        self.setAccessibleDescription(text)

    # ------------------------------------------------------------ 外面调的
    @_guarded()
    def apply(self, home: HomeConfig) -> None:
        """按配置摆、收、挪位置。设置一改就走这里。"""
        self._home = HomeConfig(
            enabled=bool(home.enabled),
            hidden=bool(home.hidden),
            screen=str(home.screen),
            corner=home.corner if home.corner in HOME_CORNERS else "right",
        )
        self._sync()

    @_guarded()
    def set_trinkets(self, emojis: Sequence[str]) -> None:
        """摆在垫子边上的几样小东西（收藏册里最近叼回来的那几件的图标），最多三件。"""
        wanted = tuple(str(one).strip() for one in emojis if str(one).strip())
        wanted = wanted[-len(TRINKETS) :]
        if wanted == self._trinkets:
            return
        self._trinkets = wanted
        self._icons = tuple(icons.emoji_icon(one) for one in wanted)
        self.update()

    def build_menu(self) -> QMenu:
        """小窝自己的右键菜单：小窝那几项，加上「喂它吃点东西」（这会儿有得喂才出）。"""
        menu = QMenu(self)
        if self._menu_actions is not None:
            fill_home_menu(menu, self._home, self._menu_actions(), screens=self._screens)
        if self._feed_items is not None and self._feed is not None:
            line = menu.addSeparator()
            if feed_menu(menu, self._feed_items(), self._feed) is None:
                menu.removeAction(line)
        return menu

    def sync(self) -> None:
        """对一遍：该不该摆出来、位置还对不对。定时器和外面都走这里。"""
        self._sync()

    def _screens_changed(self, _screen=None) -> None:
        self._sync()

    # ------------------------------------------------------------ 内部
    def _mx(self, x: float) -> float:
        """右下角照原样画；左下角左右翻过来（屏幕角在哪一头，食盆就挨着哪一头）。"""
        return W - x if self._home.corner == "left" else x

    def _zones(self) -> dict:
        """食盆、玩具点得着的范围（窗口坐标）。"""
        out = {}
        for name, (x, y, w, h) in (("feed", FEED_ZONE), ("toy", TOY_ZONE)):
            left = int(round(self._mx(x + w / 2.0) - w / 2.0))
            out[name] = QRect(left, y, w, h)
        return out

    def _clear(self) -> bool:
        if self._clear_fn is None:
            return True
        try:
            return bool(self._clear_fn())
        except Exception:  # noqa: BLE001 - 问不出来就先不摆，免得挡事
            log.debug("问不出小窝此刻适不适合摆出来", exc_info=True)
            return False

    def _pick_screen(self):
        """小窝该放在哪块屏幕：配置里点名的那块；没点名、或者那块已经不在了，就是主屏幕。
        屏幕对象只在这里用一下，不留在手上。"""
        wanted = self._home.screen
        if wanted:
            for screen in self._screens():
                try:
                    if _screen_name(screen) == wanted:
                        return screen
                except Exception:  # noqa: BLE001 - 刚被拔掉的屏幕，再问就抛：换下一块
                    continue
        return QApplication.primaryScreen()

    @staticmethod
    def _rect_of(screen) -> Optional[QRect]:
        """这块屏幕的可用区域。刚被拔掉的那一块再问就抛，当作问不到。"""
        if screen is None:
            return None
        try:
            rect = QRect(screen.availableGeometry())
        except Exception:  # noqa: BLE001
            log.debug("问不到小窝所在屏幕的范围", exc_info=True)
            return None
        return rect if rect.isValid() else None

    def _place(self) -> bool:
        screen = self._pick_screen()
        rect = self._rect_of(screen)
        if rect is None and screen is not QApplication.primaryScreen():
            # 点名的那块刚被拔了，手上的对象已经作废：回到主屏幕里，别悬在屏幕外头
            rect = self._rect_of(QApplication.primaryScreen())
        if rect is None:
            return False
        left = rect.left() if self._home.corner == "left" else rect.right() + 1 - W
        top = rect.bottom() + 1 - H  # 窗口的底边就是它的地面
        self._screen_rect = rect
        if (left, top) != (self.x(), self.y()):
            self.move(left, top)
        return True

    @_guarded()
    def _sync(self) -> None:
        home = self._home
        if not home.enabled or home.hidden:
            self._timer.stop()
            self._withdraw()
            return
        if not self._clear() or not self._place():
            self._withdraw()
        elif not self.isVisible():
            self._reveal()
        if not self._timer.isActive():
            self._timer.start()

    def _withdraw(self) -> None:
        self._hover = None
        self._press_at = None
        if self.isVisible():
            self.hide()

    def _reveal(self) -> None:
        """摆出来：先垫到底下，再露面，最后再压一次。

        第一回「垫」在露面之前，是为了别让它先闪现在你手头的窗口前面；露面之后再压一次，
        是因为有的系统要等窗口上了屏才认「垫到底下」。垫不了就不摆：一块挡事的小垫子不如没有。
        """
        self.winId()  # 先把平台窗口建出来（还没上屏），才谈得上先垫再露面
        if not self._sink():
            self._refuse()
            return
        self.show()
        self._sink()
        self.update()

    def _sink(self) -> bool:
        try:
            return bool(self._sink_fn(self))
        except Exception:  # noqa: BLE001
            log.debug("小窝窗口贴底出错", exc_info=True)
            return False

    def _refuse(self) -> None:
        now = time.monotonic()
        if self._complained_at is None or now - self._complained_at >= COMPLAIN_EVERY_SEC:
            self._complained_at = now
            log.warning("小窝垫不到别的窗口底下，这会儿先不摆出来（免得挡事）")

    # ------------------------------------------------------------ 鼠标
    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton:
            self._open_menu(e.globalPosition().toPoint())
        elif e.button() == Qt.LeftButton:
            self._press_at = e.globalPosition().toPoint()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton or self._press_at is None:
            return
        start, self._press_at = self._press_at, None
        if (e.globalPosition().toPoint() - start).manhattanLength() > CLICK_SLOP:
            return  # 是拖了一下，不是点
        self._click(e.position().toPoint(), e.globalPosition().toPoint())

    def mouseMoveEvent(self, e) -> None:
        if self._press_at is not None:
            return  # 按着的时候不算指上来
        local = e.position().toPoint()
        zone = self._zones()
        hover = None
        for name, area in zone.items():
            if area.contains(local):
                hover = name
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.PointingHandCursor if hover else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, _e) -> None:
        if self._hover is not None:
            self._hover = None
            self.update()

    @_guarded()
    def _click(self, local: QPoint, global_pos: QPoint) -> None:
        zone = self._zones()
        if zone["feed"].contains(local):
            self._popup_dinner(global_pos)  # 单子就地点开：点在哪儿弹在哪儿
        elif zone["toy"].contains(local) and self._on_play is not None:
            self._on_play()

    @_guarded()
    def _popup_dinner(self, global_pos: QPoint) -> None:
        """点食盆：能喂的东西就地列出来，和右键菜单里「喂它吃点东西」是同一张单子。
        这会儿不能喂（它在专心陪你、正往外走）就不弹。"""
        if self._feed_items is None or self._feed is None:
            return
        tray = QMenu(self)
        try:
            dinner = feed_menu(tray, self._feed_items(), self._feed)
            if dinner is not None:
                self._popup(dinner, global_pos)
        finally:
            tray.deleteLater()

    @_guarded()
    def _open_menu(self, global_pos: QPoint) -> None:
        menu = self.build_menu()
        try:
            self._popup(menu, global_pos)
        finally:
            menu.deleteLater()

    def _popup(self, menu: QMenu, global_pos: QPoint) -> None:
        """把 ``menu`` 弹在 ``global_pos``，等人点完才回来。测试里换成只记账的。"""
        menu.exec(global_pos)

    # ------------------------------------------------------------ 画
    @_guarded()
    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            mx = self._mx
            if self._hover == "feed":  # 指上来才提亮：平时不闪不动，不抢眼睛
                no_pen(p)
                p.setBrush(QColor(*_GLOW))
                ell(p, mx(BOWL[0]), BOWL[1] - 1, 22, 15)
            elif self._hover == "toy":
                no_pen(p)
                p.setBrush(QColor(*_GLOW))
                ell(p, mx(BALL[0]), BALL[1] - 1, 19, 16)
            _draw_mat(p, mx(MAT[0]), MAT[1], MAT[2], MAT[3])
            _draw_ball(p, mx(BALL[0]), BALL[1], BALL[2])
            _draw_bowl(p, mx(BOWL[0]), BOWL[1])
            half = TRINKET_SIZE // 2
            for (x, y), icon in zip(TRINKETS, self._icons):
                left = int(round(mx(x))) - half
                icon.paint(p, QRect(left, int(y) - half, TRINKET_SIZE, TRINKET_SIZE))
        finally:
            # 画到一半出错也要把画笔收掉：留着一个没收的 QPainter 迟早出事
            p.end()
