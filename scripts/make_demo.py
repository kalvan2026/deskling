#!/usr/bin/env python3
"""录一段演示 GIF：``docs/assets/demo.gif``。

录的是真实的程序。桌宠窗口、气泡、爱心、右键菜单、对话输入框都是运行中的程序
一帧一帧渲染出来的，交互走的也是真实的事件处理器和状态机。

它的一举一动里有随机数（摸头说哪一句、往哪边走），每一拍都会抽。所以录制不跟着
墙钟走：每一帧把它的钟拨到这一帧该在的时刻，中间的拍一拍一拍推过去。机器快一点
慢一点、哪天录，说哪句话、走哪一步都一样。它的钟钉在一个固定的下午（见 DEMO_MOMENT），
不然深夜录出来它一出场就睡下了，节日前后录出来还戴着帽子。

只有背景是画出来的：一块示意的桌面和一个示意的工作窗口。这样做是为了不去录
真实的屏幕，免得把桌面上的其它内容带进公开的仓库里。

对话那一段的回复是脚本预设的（录制时不联网），实际回复由你配置的模型生成。

用法::

    make demo            # 需要 ffmpeg（brew install ffmpeg）

流程：先一帧一帧抓成 PNG，再用 ffmpeg 压成 GIF。
"""

import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "1.5")  # 1.5 倍渲染：字迹清楚，文件又不会太大

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QColor,
    QImage,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskling.ai.chat import Conversation  # noqa: E402
from deskling.audio import SoundPlayer  # noqa: E402
from deskling.behavior.festivals import FestivalEngine  # noqa: E402
from deskling.behavior.lines import LineBook  # noqa: E402
from deskling.behavior.sim import PetSim  # noqa: E402
from deskling.core.config import config_from_dict  # noqa: E402
from deskling.ui.fonts import ui_font  # noqa: E402
from deskling.ui.menu import PetMenuBuilder  # noqa: E402
from deskling.ui.pet_window import PetWindow  # noqa: E402

OUT = ROOT / "docs" / "assets" / "demo.gif"
W, H = 640, 360  # 虚拟屏幕（逻辑像素）。乘 1.5 就是输出的 960 × 540
FPS = 15
FRAME_MS = 1000 // FPS  # 多久出下一帧。只管录多快，不管它走多快（它只认拍，见 Demo.frame）
DURATION = 12.7  # 录多少秒

# 它的钟钉在这一刻（本地时间）：一个平平无奇的星期三下午。它的作息和节日都看时钟。
DEMO_MOMENT = (2026, 7, 15, 15, 0, 0)

DESK_TOP = (47, 53, 68)
DESK_BOTTOM = (30, 35, 47)
WINDOW_BG = (42, 48, 64)
WINDOW_EDGE = (72, 80, 98)
CODE_COLORS = [(132, 154, 208), (140, 190, 140), (214, 168, 120), (150, 156, 170)]

# 演示用的几句台词。它从里面挑，挑中哪一句见下面 rng 一行的注释。
DEMO_LINES = [
    "键盘好暖和",
    "别停，继续摸！",
    "铲屎的，干得不错",
    "今天也要加油鸭",
    "摸鱼快乐~",
    "尾巴不是给你拽的！",
]
CHAT_TEXT = "跳累了吧？睡一会儿"
CHAT_REPLY = "那我睡啦，嘎~ 回来叫我"


# ---------------------------------------------------------------- 背景
def draw_background(p: QPainter) -> None:
    grad = QLinearGradient(0, 0, 0, H)
    grad.setColorAt(0, QColor(*DESK_TOP))
    grad.setColorAt(1, QColor(*DESK_BOTTOM))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRect(QRectF(0, 0, W, H))

    # 一个示意的工作窗口：只有标题栏和几行「代码」色条，没有可读的内容
    win = QRectF(28, 22, 392, 250)
    p.setBrush(QColor(*WINDOW_BG))
    p.setPen(QPen(QColor(*WINDOW_EDGE), 1))
    p.drawRoundedRect(win, 9, 9)
    for i, color in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(*color))
        p.drawEllipse(QPointF(44 + i * 15, 35), 4.5, 4.5)
    p.setPen(QPen(QColor(*WINDOW_EDGE), 1))
    p.drawLine(QPointF(28, 48), QPointF(420, 48))

    rng = random.Random(11)
    p.setPen(Qt.NoPen)
    y = 60
    while y < 258:
        indent = rng.choice((0, 0, 1, 1, 2, 3)) * 16
        x = 54 + indent
        p.setBrush(QColor(120, 126, 142, 110))
        p.drawRoundedRect(QRectF(34, y, 10, 4), 2, 2)  # 行号
        for _ in range(rng.randint(1, 4)):
            width = rng.uniform(22, 74)
            if x + width > 402:
                break
            c = rng.choice(CODE_COLORS)
            p.setBrush(QColor(c[0], c[1], c[2], rng.randint(130, 215)))
            p.drawRoundedRect(QRectF(x, y, width, 5), 2.5, 2.5)
            x += width + rng.uniform(6, 16)
        y += 17


def make_background() -> QImage:
    image = QImage(int(W * 1.5), int(H * 1.5), QImage.Format_ARGB32)
    image.setDevicePixelRatio(1.5)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing, True)
    draw_background(p)
    p.end()
    return image


CURSOR_SHAPE = [(0, 0), (0, 16.5), (4.2, 12.4), (7.2, 19), (9.6, 17.6), (6.7, 11.2), (12.2, 11.2)]


def draw_cursor(p: QPainter, x: float, y: float) -> None:
    """一只鼠标箭头：深色填充，白色描边，深浅背景上都看得清。"""
    poly = QPolygonF([QPointF(x + px * 1.25, y + py * 1.25) for px, py in CURSOR_SHAPE])
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor(255, 255, 255, 230), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPolygon(poly)
    p.setPen(QPen(QColor(28, 28, 32), 1.0))
    p.setBrush(QColor(28, 28, 32))
    p.drawPolygon(poly)


# ---------------------------------------------------------------- 录制
class Demo:
    def __init__(self, frames_dir: Path) -> None:
        self.app = QApplication.instance() or QApplication([])
        self.app.setFont(ui_font(13))  # 菜单跟着应用字体走，不然在无头环境里会很小
        self.frames_dir = frames_dir
        self.background = make_background()
        self.frame_no = 0
        self.frame_ms = FRAME_MS
        self.menu = None  # 打开着的右键菜单
        self.pressed = False
        self.drag = None  # (起点, 终点, 开始时刻, 时长)
        self.cursor = QPoint(560, 250)  # 虚拟的鼠标位置（逻辑像素）
        self.cursor_move = None
        self.click_at = -10.0
        self.click_spot = self.cursor  # 上一下点在哪
        self.typing = None
        self.steps = []  # 时间线上还没走到的事：(第几秒, 做什么)
        self.pending = []  # 做了一半的事：(第几秒该收尾, 收尾做什么)
        self.now_t = 0.0  # 时间线上的此刻（第几秒）
        self.beat_at = 0.0  # 它的下一拍该落在第几秒
        self.error = None

        # behavior 和窗口必须共用同一个钟，不然说的话和画的姿势对不上。
        # 这个钟只在 frame() 推进拍的时候走，不跟墙钟。
        self.demo_time = time.mktime(DEMO_MOMENT + (0, 0, -1))
        self.sim_time = self.demo_time
        clock = lambda: self.sim_time  # noqa: E731

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "duck.txt").write_text("\n".join(DEMO_LINES), encoding="utf-8")
            self.sim = PetSim(
                "duck",
                "f",
                config=config_from_dict({}, env={}),
                linebook=LineBook(Path(tmp)),
                # 种子决定它说哪一句：摸头、放下、被摸醒（录制是确定的，见文件开头）。
                # 现在这一版说的是：摸头「嘎！心情好得想转圈」、放下「扑通着陆~」、
                # 摸醒「嘎呜~睡饱了」。台词池或者行为改过就重录一遍，对一眼这三句还合不合适
                rng=random.Random(3),
                clock=clock,
                festivals=FestivalEngine(),  # 只读内置的节日表，不碰主目录
            )
        busy = self.sim.festivals.active(clock())
        if busy:  # 以后要是把这一天定成了节日，宁可录不出来，也不要录一只戴帽子的
            raise SystemExit(
                "演示选的日子正好是节日（{}），把 DEMO_MOMENT 换成别的日子".format(
                    "、".join(f.name for f in busy)
                )
            )
        self.sim.PAUSE_CHANCE = 0.0  # 录的时候别让它自己停下来
        self.window = PetWindow(
            self.sim,
            SoundPlayer(play=lambda path, volume=1.0: True),
            idle_fn=lambda: 3.0,
            clock=clock,
            conversation=Conversation(
                config_from_dict({}, env={}), role_name=lambda: "小黄鸭妹妹"
            ),  # 没配 Key，不会联网；回复由脚本在固定的时刻给出
        )
        # 虚拟屏幕：窗口按它决定活动范围，录出来就是 640 × 360 的桌面
        self.window.screen_rect = lambda: QRect(0, 0, W, H)
        self.sim.attach_sink(self.window)
        self.chat = self.window.chat
        self.chat.show()
        self.chat.end_send()
        self.chat.close()

        feet = (W - 10, H + 1)
        self.sim.place_at(*feet)
        self.window.move(*self.window._window_pos_for_feet(*feet))

    # ---- 坐标与事件
    def head(self) -> QPoint:
        """鸭鸭的脸，每次现算：它走着、被拎着，这一点都跟着它。横着跟脚对齐，竖着离脚底 48 像素
        （站着的时候那是眼睛的高度）。"""
        return QPoint(int(self.sim.x), int(self.sim.y) - 48)

    @staticmethod
    def _xy(target) -> tuple:
        """(x, y)、QPoint，或者一个每次现问的函数（比如 head），都换成 (x, y)。"""
        if callable(target):
            target = target()
        return (target.x(), target.y()) if isinstance(target, QPoint) else (target[0], target[1])

    def _event(self, kind, button, buttons, global_pos) -> QMouseEvent:
        gx, gy = (global_pos.x(), global_pos.y()) if isinstance(global_pos, QPoint) else global_pos
        g = self.window.geometry()
        local = QPointF(gx - g.x(), gy - g.y())
        return QMouseEvent(kind, local, QPointF(gx, gy), button, buttons, Qt.NoModifier)

    def click(self) -> None:
        pos = self.cursor
        self.window.mousePressEvent(
            self._event(QMouseEvent.Type.MouseButtonPress, Qt.LeftButton, Qt.LeftButton, pos)
        )
        self.later(
            0.07,
            lambda: self.window.mouseReleaseEvent(
                self._event(QMouseEvent.Type.MouseButtonRelease, Qt.LeftButton, Qt.NoButton, pos)
            ),
        )
        self.ripple()

    def ripple(self) -> None:
        """在光标这儿画一圈涟漪：点了一下。"""
        self.click_at, self.click_spot = self.now(), self.cursor

    def start_drag(self) -> None:
        pos = self.cursor
        self.window.mousePressEvent(
            self._event(QMouseEvent.Type.MouseButtonPress, Qt.LeftButton, Qt.LeftButton, pos)
        )
        # 拎到画面正中的上空再放手：它落在那儿，右边正好留给待会儿的菜单
        self.drag = (pos, QPoint(W // 2, pos.y() - 205), self.now(), 0.6)
        self.ripple()

    def _step_drag(self) -> None:
        if self.drag is None:
            return
        start, end, began, length = self.drag
        u = min(1.0, (self.now() - began) / length)
        eased = u * u * (3 - 2 * u)  # 先慢后快再慢
        pos = start + (end - start) * eased
        pos = QPoint(int(pos.x()), int(pos.y()))
        self.cursor = pos
        self.window.mouseMoveEvent(
            self._event(QMouseEvent.Type.MouseMove, Qt.NoButton, Qt.LeftButton, pos)
        )
        if u >= 1.0:
            self.window.mouseReleaseEvent(
                self._event(QMouseEvent.Type.MouseButtonRelease, Qt.LeftButton, Qt.NoButton, pos)
            )
            self.drag = None

    # ---- 菜单
    def open_menu(self) -> None:
        builder = PetMenuBuilder(
            set_character=lambda cid: None,
            set_variant=lambda vid: None,
            toggle_chat=lambda: None,
            chat_enabled=True,
            set_muted=lambda m: None,
            speak_random=lambda: None,
            sleep=lambda: None,
            walk=lambda: None,
            dance=lambda: None,
            quit_app=lambda: None,
        )
        menu = builder.build(self.window, self.sim.character, self.sim.variant, self.sim.muted)
        for action in menu.actions():  # 菜单项点了之后只是关掉，动作由脚本按时刻触发
            action.triggered.connect(menu.close)
        # 从它身边往右上弹：它站在屏幕最底下，菜单只能往上长。真实程序里菜单贴着右键点中的
        # 地方弹，可这块虚拟屏幕只有 360 高，那样弹整张菜单会压在它头上。
        size = menu.sizeHint()
        menu.popup(QPoint(int(self.sim.x) + 42, self.head().y() - size.height()))
        self.ripple()  # 右键那一下
        self.menu = menu

    def highlight(self, text: str) -> None:
        """光标停到菜单的某一项上。菜单项的文字不带表情符号（图标是单独一列画的）。"""
        if self.menu is None:
            return
        for action in self.menu.actions():
            if action.text() == text:
                self.menu.setActiveAction(action)
                item = self.menu.actionGeometry(action)
                self.move_cursor_to(self.menu.pos() + item.center(), 0.3)

    def pick_menu_item(self, run) -> None:
        if self.menu is not None:
            self.menu.close()
            self.menu = None
        run()

    # ---- 时间线
    def now(self) -> float:
        return self.now_t

    def later(self, delay: float, run) -> None:
        """过一会儿（时间线上的秒）再做一件事。"""
        self.pending.append((self.now() + delay, run))

    def fire(self) -> None:
        """时间线走到了此刻：到点的事按登记的先后做掉。"""
        while self.steps and self.steps[0][0] <= self.now_t:
            self.steps.pop(0)[1]()
        while self.pending and self.pending[0][0] <= self.now_t:
            self.pending.pop(0)[1]()

    def move_cursor_to(self, target, seconds: float) -> None:
        """光标花 ``seconds`` 秒移到 ``target``。它在走动的话传一个函数（见 _xy），光标跟着它。"""
        start = (float(self.cursor.x()), float(self.cursor.y()))
        self.cursor_move = (start, target, self.now(), seconds)

    def open_chat(self) -> None:
        self.window.toggle_chat()
        self.move_cursor_to(lambda: self.chat.pos() + self.chat.rect().center(), 0.3)

    def script(self) -> list:
        """演示的剧本：摸一摸、拎起来、右键让它跳舞、跟它说一句、看它睡着、把它摸醒。
        第二个数是第几秒。"""
        w, sim = self.window, self.sim
        return [
            (0.00, lambda: sim.set_state("walk")),
            (0.00, lambda: sim.speak(sim.character.lines.greeting)),
            (1.30, lambda: self.move_cursor_to(self.head, 0.9)),
            (2.35, self.click),
            (2.60, lambda: self.move_cursor_to(self.head, 0.5)),  # 它走开了，再追上去
            (3.15, self.start_drag),  # 0.6 秒后放手，再过半秒多摔到底；落地后它先发一会儿呆
            (4.50, lambda: self.move_cursor_to(self.head, 0.5)),
            (5.40, self.open_menu),
            (5.65, lambda: self.highlight("说一句话")),
            (6.15, lambda: self.highlight("跳个舞")),
            (6.50, lambda: self.pick_menu_item(lambda: sim.command("dance"))),
            (7.20, self.open_chat),
            (7.40, lambda: setattr(self, "typing", (CHAT_TEXT, self.now(), 0.6))),
            (8.15, lambda: w._on_reply(CHAT_REPLY, "sleep")),
            (8.40, w.toggle_chat),
            (9.90, lambda: self.move_cursor_to(self.head, 0.6)),
            (10.70, self.click),
            (11.60, lambda: self.move_cursor_to((590, 300), 0.8)),
        ]

    def run(self) -> None:
        self.steps = self.script()
        self.window.start()
        # 它的主循环停掉，改由 frame() 一拍一拍地推
        self.window.anim_timer.stop()

        def tick():
            # 录制脚本里出的异常会被事件循环吞掉，只会得到一个残缺的 GIF。所以出错就立刻停。
            try:
                self.frame()
            except Exception:
                self.error = traceback.format_exc()
                self.app.quit()

        timer = QTimer(timeout=tick)
        timer.start(self.frame_ms)
        self.app.exec()
        self.window.stop()
        if self.error:
            raise RuntimeError("录制过程中出错：\n" + self.error)

    def frame(self) -> None:
        """出一帧：先把时间线推进到这一帧，把路上该走的拍走完，再画。"""
        now = self.frame_no / FPS
        if now >= DURATION:
            self.app.quit()
            return
        self.now_t = now
        while self.beat_at <= now:
            self.now_t = self.beat_at
            self.fire()
            self.sim_time = self.demo_time + self.beat_at
            self.window.tick()
            self.beat_at = round(self.beat_at + self.sim.anim_ms / 1000.0, 6)
        self.now_t = now
        if self.cursor_move is not None:
            start, target, began, length = self.cursor_move
            tx, ty = self._xy(target)
            u = min(1.0, (now - began) / length)
            eased = 1 - (1 - u) ** 3
            self.cursor = QPoint(
                round(start[0] + (tx - start[0]) * eased),
                round(start[1] + (ty - start[1]) * eased),
            )
            if u >= 1.0:
                self.cursor_move = None
        self._step_drag()
        if self.typing is not None:
            text, began, length = self.typing
            self.chat.input.setText(
                text[: int(min(1.0, (now - began) / length) * len(text) + 0.001)]
            )

        canvas = QImage(self.background)
        p = QPainter(canvas)
        p.drawPixmap(self.window.pos(), self.window.grab())
        if self.chat.isVisible():
            p.drawPixmap(self.chat.pos(), self.chat.grab())
        if self.menu is not None and self.menu.isVisible():  # 菜单永远在最上面
            p.drawPixmap(self.menu.pos(), self.menu.grab())
        age = now - self.click_at
        if 0 <= age < 0.28:  # 点击时的一圈涟漪
            r = 6 + age * 40
            p.setPen(QPen(QColor(255, 255, 255, int(200 * (1 - age / 0.28))), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(self.click_spot), r, r)
        draw_cursor(p, self.cursor.x(), self.cursor.y())
        p.end()
        canvas.save(str(self.frames_dir / f"frame_{self.frame_no:04d}.png"))
        self.frame_no += 1


def encode(frames_dir: Path, out: Path) -> None:
    """用 ffmpeg 压成 GIF：先生成一张调色板，再用它量化，尽量控制体积。"""
    vf = (
        "split[s0][s1];[s0]palettegen=max_colors=160:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            str(FPS),
            "-i",
            str(frames_dir / "frame_%04d.png"),
            "-vf",
            vf,
            "-loop",
            "0",
            str(out),
        ],
        check=True,
    )


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if shutil.which("ffmpeg") is None:
        sys.exit("没装 ffmpeg。macOS: brew install ffmpeg")
    QApplication.instance() or QApplication([])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="deskling-demo-") as tmp:
        demo = Demo(Path(tmp))
        demo.run()
        if argv:  # 指定一个目录的话，把单帧也留下来，方便逐帧检查
            shutil.copytree(tmp, argv[0], dirs_exist_ok=True)
        encode(Path(tmp), OUT)
        frames = demo.frame_no
    print(f"已生成 {frames} 帧 → {OUT}（{OUT.stat().st_size / 1e6:.1f} MB）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
