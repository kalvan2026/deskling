"""PetSim：桌宠的行为仿真（状态机 + 物理 + 作息）。不需要 QApplication。

窗口层（ui.pet_window）只做三件事：定时调用 step()、把鼠标输入翻译成
pat() / pick_up() / drag_to() / drop()、按 sim 的当前状态画画。

sim 想说话、想叫出声时通过 sink 告诉外面；身上发生的事会广播到事件总线
（core/events.py）。需要当前时间的方法都由调用方传入 ``now``，这样测试里
可以用受控时钟把每一拍都复现出来。

状态一览::

    idle   发呆          walk   散步        sleep  睡觉（nap / away / manual 三种醒法）
    held   被拎着        fall   下落 / 跳   dance  跳舞
"""

from __future__ import annotations

import logging
import random
import time
from typing import Callable, List, Optional, Protocol, Tuple, Union

from deskling.behavior.lines import LineBook
from deskling.behavior.particles import Heart
from deskling.characters import get as get_character
from deskling.characters.base import Character, Lines, localized_lines
from deskling.core import i18n
from deskling.core.config import AppConfig
from deskling.core.events import EventBus
from deskling.layout import ANIM_MS, BUBBLE_AREA, PAD, SW
from deskling.render.poses import POSES

log = logging.getLogger(__name__)

# AI / 菜单可以下的指令
ACTIONS = ("idle", "walk", "sleep", "wake", "jump", "dance", "hearts", "come", "none")


class Bounds:
    """脚底中点可以活动的屏幕范围。"""

    __slots__ = ("left", "right", "bottom")

    def __init__(self, left: int, right: int, bottom: int) -> None:
        self.left, self.right, self.bottom = left, right, bottom

    @classmethod
    def from_rect(cls, rect) -> Bounds:
        """从 QRect（屏幕可用区域）构造。"""
        return cls(rect.left(), rect.right(), rect.bottom())

    def __repr__(self) -> str:
        return f"Bounds(left={self.left}, right={self.right}, bottom={self.bottom})"


class PetSink(Protocol):
    """sim 对外说话的出口，由窗口层实现。"""

    def say(self, text: str) -> None: ...

    def call(self) -> None: ...  # 播放当前角色的叫声


class _NullSink:
    def say(self, text: str) -> None:
        pass

    def call(self) -> None:
        pass


IdleProbe = Union[float, Callable[[], float]]


class PetSim:
    ANIM_MS = ANIM_MS  # 动画帧间隔
    SLEEP_MS = 150  # 睡觉时降帧(~6.7FPS), 呼吸动画反而更自然
    ACTIVE_SEC = 2.0  # 键鼠空闲低于该值, 视为「主人回来了」
    SPEEDS = {"walk": 1, "idle": 3, "sleep": 5, "held": 2, "fall": 1, "dance": 1}
    # 步行速度必须与步幅同步（见 layout.py）: 4 × 8.4 / 0.84 = 40px/s, 否则滑步
    WALK_SPEED = 40.0  # 步行速度 px/s
    PAUSE_CHANCE = 0.004  # 随机命中概率(每帧): 70ms/帧 → 平均约 18 秒停一次
    IDLE_RANGE = (2.0, 5.0)  # 发呆时长(秒)
    NAP_COOLDOWN = 180.0  # 小憩冷却: 睡醒后多久内不再判睡(秒)

    def __init__(
        self,
        character: Optional[str] = None,
        variant: Optional[str] = None,
        muted: bool = False,
        *,
        config: Optional[AppConfig] = None,
        linebook: Optional[LineBook] = None,
        sink: Optional[PetSink] = None,
        bus: Optional[EventBus] = None,
        rng=random,
        clock: Callable[[], float] = time.time,
    ) -> None:
        cfg = config or AppConfig()
        self._rng = rng
        self._clock = clock  # 当前时间来源（time.time()），测试里可替换
        self._sink: PetSink = sink or _NullSink()
        self._bus = bus
        self._linebook = linebook
        self._character = get_character(character)
        self._variant = self._character.variant(variant).id
        self.muted = bool(muted)  # 叫声开关(菜单可切换, 记住选择)
        self._lang = ""  # 台词语言，set_language() 里会真正解析并取词
        self._local = self._character.lines
        self.set_language(i18n.language(), force=True)
        self.lines: List[str] = self._idle_lines()

        self.state = "idle"
        self.dir = -1  # -1 朝左, 1 朝右
        self.frame_i = 0
        self.flip = True  # 是否画镜像帧（朝左）
        self.blink_until = 0.0
        self.state_until = clock() + rng.uniform(2, 5)
        self.anim_ms = self.ANIM_MS  # 当前动画帧间隔（_sync_anim_rate 维护）
        self._walk_acc = 0.0  # 步行位移小数累加(取整前), 保证 40px/s 不滑步
        self._last_call = 0.0  # 上次随机叫声时刻(随机叫节流)
        self.vy = 0.0
        self.x, self.y = 0, 0  # 屏幕坐标（脚底中点）
        self.come_x: Optional[int] = None  # 「过来」目标屏幕 x
        self.jumped = False
        self._last = clock()
        self._now = self._last  # 最近一次已知时间（事件时间戳用）
        self._last_nap_end = 0.0  # 上次小憩醒来时刻(冷却用)
        self._sleep_kind = "nap"  # nap=小憩 away=主人离开 manual=手动长睡
        self._last_idle_probe = 0.0  # 离开检测节流
        self._anim_counter = 0
        self.hearts: List[Heart] = []
        self._sleep_lo = cfg.sleep.auto_min
        self._sleep_hi = cfg.sleep.auto_max
        self._idle_sleep_sec = cfg.sleep.idle_sleep_sec
        self._nap_chance = cfg.behavior.nap_chance
        self._call_interval = cfg.behavior.random_call_interval

    def _t(self, now: Optional[float]) -> float:
        """省略 now 时用当前时间，并记住它给事件盖时间戳。"""
        self._now = self._clock() if now is None else now
        return self._now

    # ---------------------------------------------------------------- 只读属性
    @property
    def character(self) -> Character:
        return self._character

    @property
    def character_id(self) -> str:
        return self._character.id

    @property
    def variant(self) -> str:
        return self._variant

    @property
    def voice(self) -> Lines:
        """当前语言的台词集（greeting / sleep / wake / land / owner_back / come / morph …）。"""
        return self._local

    @property
    def sleep_kind(self) -> str:
        return self._sleep_kind

    @property
    def is_sleeping(self) -> bool:
        return self.state == "sleep"

    def frame_count(self, state: Optional[str] = None) -> int:
        """某个状态有几帧。没画帧的状态按 idle 算，主循环不会崩。"""
        return len(POSES.get(state or self.state) or POSES["idle"])

    def _idle_lines(self) -> List[str]:
        if self._linebook is None:
            return list(self._local.idle)
        return self._linebook.idle_lines(self._character, self._local)

    def refresh_lines(self) -> None:
        """台词文件变了之后重新取闲逛台词池。"""
        self.lines = self._idle_lines()

    def set_language(self, lang: str, force: bool = False) -> None:
        """换成目标语言的台词（设置保存后调用）。语言没变就什么都不做。"""
        lang = i18n.resolve(lang)
        if not force and lang == self._lang:
            return
        self._lang = lang
        self._local = localized_lines(self._character, lang)
        self.refresh_lines()

    def attach_sink(self, sink: PetSink) -> None:
        """接到一个表现层上（窗口、录音器……），之后说话和叫声都从它出去。"""
        self._sink = sink

    def apply_config(self, cfg: AppConfig) -> None:
        """作息和行为的参数变了（设置面板保存之后调用）。正在进行的这一觉不受影响。"""
        self._sleep_lo = cfg.sleep.auto_min
        self._sleep_hi = cfg.sleep.auto_max
        self._idle_sleep_sec = cfg.sleep.idle_sleep_sec
        self._nap_chance = cfg.behavior.nap_chance
        self._call_interval = cfg.behavior.random_call_interval

    # ---------------------------------------------------------------- 说话 / 出声
    def speak(self, text: str) -> None:
        self._sink.say(text)
        if self._bus is not None:
            self._bus.emit("pet.said", self._now, text=text)

    def speak_random(self) -> None:
        self.speak(self._rng.choice(self.lines))

    def _say_from(self, pool: Tuple[str, ...]) -> None:
        """从台词池里挑一句说。池是空的（角色没配这段台词）就不说话。

        只有一条时不抽随机数：直说。不然一句写死的台词也会消耗随机流，
        把之后随机的台词选择、爱心数、眨眼相位统统推移。
        """
        if len(pool) == 1:
            self.speak(pool[0])
        elif pool:
            self.speak(self._rng.choice(pool))

    def call(self) -> None:
        """按当前角色叫一声；静音时空操作。"""
        if not self.muted:
            self._sink.call()

    def pet(self, x: float, y: float) -> None:
        """摸一下：爱心 + 一句话 + 叫一声。(x, y) 是点击位置的窗口坐标。"""
        for _ in range(self._rng.randint(3, 5)):
            self.hearts.append(Heart(x, y, self._rng))
        self.speak_random()
        self.call()

    # ---------------------------------------------------------------- 状态机
    def _switch(self, state: str, now: float) -> None:
        """只改状态并广播；不动帧序号和计时。"""
        old = self.state
        self.state = state
        if self._bus is not None and old != state:
            extra = {"kind": self._sleep_kind} if state == "sleep" else {}
            self._bus.emit("pet.state_changed", now, old=old, new=state, **extra)

    def set_state(
        self,
        state: str,
        duration: Optional[float] = None,
        kind: str = "nap",
        now: Optional[float] = None,
        announce: bool = True,
    ) -> None:
        """切换状态并从头播动画。

        idle   随机发呆 2~5 秒
        walk   一直走，到屏幕边折返
        sleep  nap 定时自然醒；away / manual 不会自己醒
        dance  跳 4.2 秒
        duration 给了就以它为准
        announce 为 False 时入睡不说话（外面已经有话要说，比如 AI 的回复）
        """
        now = self._t(now)
        state_until = self.state_until
        if state == "idle":
            state_until = now + self._rng.uniform(*self.IDLE_RANGE)
        elif state == "sleep":
            self._sleep_kind = kind
            if kind == "nap":
                state_until = now + self._rng.uniform(self._sleep_lo, self._sleep_hi)
            else:
                state_until = float("inf")
        elif state == "dance":
            state_until = now + 4.2
        self._switch(state, now)
        self.frame_i = 0
        self.state_until = now + duration if duration else state_until
        if state == "sleep" and announce:
            self.speak(self._rng.choice(self._local.sleep))

    def start_walk(self, now: Optional[float] = None, announce: bool = True) -> None:
        """开始散步：沿当前方向走，到屏幕头自动折返。睡着会先醒。"""
        now = self._t(now)
        if self.state == "sleep" and announce:
            self.speak(self._rng.choice(self._local.wake))
        self.set_state("walk", now=now)

    def manual_sleep(self, now: Optional[float] = None) -> None:
        """手动长睡：只能摸醒或拎起来。"""
        self.set_state("sleep", kind="manual", now=now)

    def command(
        self,
        action: Optional[str],
        now: Optional[float] = None,
        cursor_x: Optional[int] = None,
        announce: bool = True,
    ) -> None:
        """执行一条指令（来自 AI 或菜单）。action 取值见 ACTIONS。

        cursor_x 是「come」指令的目标位置（鼠标所在屏幕 x），其它指令不用传。
        不认识的指令什么都不做。
        announce 为 False 时，睡觉和散步不再叠一句内置台词：AI 的回复本身就是台词，
        再说一句会把它盖掉。
        """
        now = self._t(now)
        if self._bus is not None:
            self._bus.emit("pet.commanded", now, action=action)
        if action in ("none", "idle") or not action:
            return
        if self.state == "sleep" and action != "sleep":
            self._switch("idle", now)  # 静默唤醒，不再播台词
            self.state_until = now + 3
        if action == "walk":
            self.start_walk(now, announce=announce)
        elif action == "sleep":
            self.set_state("sleep", kind="manual", now=now, announce=announce)
        elif action == "wake":
            self.speak(self._rng.choice(self._local.wake))
        elif action == "jump":
            self.jumped = True
            self.vy = -380
            self._switch("fall", now)
            self.frame_i = 0
        elif action == "dance":
            self.set_state("dance", now=now)
        elif action == "hearts":
            for _ in range(7):
                self.hearts.append(
                    Heart(
                        PAD + SW // 2 + self._rng.uniform(-20, 20),
                        BUBBLE_AREA + 26,
                        self._rng,
                    )
                )
        elif action == "come":
            self.come_x = cursor_x
            self.set_state("walk", now=now)
            self._say_from(self._local.come)

    # ---------------------------------------------------------------- 输入：摸 / 拎
    def pat(self, local_x: float, local_y: float, now: Optional[float] = None) -> bool:
        """点一下。点在气泡区（local_y < BUBBLE_AREA）不算；睡着时会摸醒。"""
        now = self._t(now)
        if local_y < BUBBLE_AREA:
            return False
        self.pet(local_x, local_y)
        if self.state == "sleep":
            self._last_nap_end = now  # 摸醒后短时间内不再自己睡
            self.set_state("idle", now=now)
            self.speak(self._rng.choice(self._local.wake))
        if self._bus is not None:
            self._bus.emit("pet.patted", now, x=local_x, y=local_y)
        return True

    def pick_up(self, now: Optional[float] = None) -> None:
        """被拎起来（腿乱蹬，抗议地叫一声）。"""
        now = self._t(now)
        if self.state != "held":
            self.set_state("held", now=now)
            self.call()
        if self._bus is not None:
            self._bus.emit("pet.picked_up", now)

    def drag_to(self, x: int, y: int) -> None:
        """被拎着移到屏幕坐标 (x, y)（脚底中点）。"""
        self.x, self.y = int(x), int(y)

    def drop(self, now: Optional[float] = None) -> None:
        """松手：自由落体。动画不从头播，接着当前的帧往下走。"""
        now = self._t(now)
        self.vy = 0
        self.jumped = False
        self._switch("fall", now)
        if self._bus is not None:
            self._bus.emit("pet.dropped", now)

    # ---------------------------------------------------------------- 角色 / 形态 / 静音
    def set_character(self, character_id: Optional[str], now: Optional[float] = None) -> bool:
        """变身成另一个角色。不认识的 id 会变成默认角色（猫猫）。"""
        now = self._t(now)
        target = get_character(character_id)
        if target.id == self._character.id:
            return False
        keep_variant = self._variant if target.has_variant(self._variant) else None
        self._character = target
        self._variant = target.variant(keep_variant).id
        # 事件台词（睡醒、落地这些）也换成新角色的，变身那句话用新角色的口吻说
        self._local = localized_lines(target, self._lang)
        self.refresh_lines()  # 台词池跟着角色刷新
        self._say_from(self._local.morph)
        self.call()
        if self._bus is not None:
            self._bus.emit("pet.character_changed", now, character=target.id)
        return True

    def set_variant(self, variant_id: Optional[str], now: Optional[float] = None) -> bool:
        """换形态（公仔 / 姑娘）。没有这个形态就什么都不做。"""
        now = self._t(now)
        if not self._character.has_variant(variant_id) or variant_id == self._variant:
            return False
        self._variant = variant_id
        self._say_from(self._local.morph_variant)
        self.call()
        if self._bus is not None:
            self._bus.emit("pet.variant_changed", now, variant=variant_id)
        return True

    def set_muted(self, muted: bool, now: Optional[float] = None) -> bool:
        """静音 / 取消静音。取消时叫一声让你听听。"""
        now = self._t(now)
        self.muted = bool(muted)
        if not self.muted:
            self.call()
        if self._bus is not None:
            self._bus.emit("pet.mute_changed", now, muted=self.muted)
        return self.muted

    # ---------------------------------------------------------------- 主循环
    def place_at(self, x: int, y: int) -> None:
        """把脚底中点放到屏幕坐标 (x, y)。"""
        self.x, self.y = int(x), int(y)

    def _sync_anim_rate(self) -> None:
        """按状态收敛动画帧率: 睡觉且无爱心粒子时降到 SLEEP_MS 省电。
        状态可能从任意路径被改(set_state/拖拽/指令), 统一在每拍开头对齐。"""
        want = self.SLEEP_MS if (self.state == "sleep" and not self.hearts) else self.ANIM_MS
        self.anim_ms = want

    def _step_x(self, dt: float) -> None:
        """按 WALK_SPEED 水平移动。浮点累加后再取整, 真实速度与步态周期严格同步(不滑步)"""
        self._walk_acc += self.dir * self.WALK_SPEED * dt
        step = int(self._walk_acc)
        if step:
            self._walk_acc -= step
            self.x += step

    def step(self, now: float, bounds: Bounds, idle: IdleProbe = 0.0) -> None:
        """推进一拍。now 是当前时间（time.time()），bounds 是屏幕可用范围。

        idle 是用户键鼠空闲秒数：可以传数值，也可以传一个返回数值的函数。
        传函数时只在需要判断的那一刻才调用它（问系统键鼠状态有成本），
        不传视为主人在场。
        """
        self._sync_anim_rate()
        dt = min(0.18, now - self._last)
        self._last = now
        self._now = now
        rng = self._rng
        idle_now = (lambda: idle) if not callable(idle) else idle

        # ================= 散步: 一直走, 随机停, 到头折返 =================
        if self.state == "walk":
            if self.come_x is not None:  # 「过来」: 走向鼠标
                diff = self.come_x - self.x
                if abs(diff) < 14:
                    self.come_x = None
                    for _ in range(4):
                        self.hearts.append(Heart(PAD + SW // 2, BUBBLE_AREA + 30, rng))
                    self.set_state("idle", duration=1.2, now=now)
                    self.speak_random()
                else:
                    self.dir = 1 if diff > 0 else -1
                    self._step_x(dt)
            else:
                # 到屏幕头 → 掉头往回走(判定后当帧即朝新方向迈步, 不会卡在边上)
                if self.x <= bounds.left + 10:
                    self.dir = 1
                elif self.x >= bounds.right - 10:
                    self.dir = -1
                # 时间随机命中 → 原地发呆或眯一觉, 起来接着走
                if rng.random() < self.PAUSE_CHANCE:
                    if (
                        now - self._last_nap_end > self.NAP_COOLDOWN
                        and rng.random() < self._nap_chance
                    ):
                        self.set_state("sleep", kind="nap", now=now)
                    else:
                        self.set_state("idle", now=now)
                else:
                    self._step_x(dt)
            self.flip = self.dir < 0
        elif self.state == "idle" and now > self.state_until:
            self.set_state("walk", now=now)  # 发呆完 → 接着走
        elif self.state == "sleep" and self._sleep_kind == "nap" and now > self.state_until:
            self._last_nap_end = now  # 睡够自然醒 → 接着走
            self.set_state("walk", now=now)
            self.speak(rng.choice(self._local.wake))
        elif self.state == "fall":
            self.vy = min(700, self.vy + 1500 * dt)
            self.y += int(self.vy * dt)
            floor = bounds.bottom + 1
            if self.y >= floor:
                self.y = floor
                self.vy = 0
                self.set_state("idle", duration=1.2, now=now)
                self.speak(rng.choice(self._local.land))
                self.call()  # 摔得嗷嗷叫
                self.jumped = False
                if self._bus is not None:
                    self._bus.emit("pet.landed", now, x=self.x)
        elif self.state == "dance" and now > self.state_until:
            self.set_state("idle", now=now)

        if self.state == "sleep" and self._sleep_kind == "away":
            # 主人离开睡下 → 一碰键鼠(空闲<2s)就惊醒打招呼
            if idle_now() < self.ACTIVE_SEC:
                self._last_nap_end = now  # 惊醒打招呼, 短时间内不再自己睡
                self.set_state("idle", now=now)
                self.speak(rng.choice(self._local.owner_back))
                self.call()
        elif (
            self.state in ("idle", "walk")
            and self._idle_sleep_sec > 0
            and now - self._last_idle_probe > 1.0
        ):
            # 主人长时间没动(键鼠空闲≥idle_sleep_sec) → 自己睡下等主人回来
            self._last_idle_probe = now
            if idle_now() >= self._idle_sleep_sec:
                self.set_state("sleep", kind="away", now=now)

        # 动画帧推进
        self._anim_counter += 1
        if self._anim_counter % self.SPEEDS.get(self.state, 2) == 0:
            self.frame_i = (self.frame_i + 1) % self.frame_count()

        # 偶尔眨眼
        if self.state in ("idle", "walk") and rng.random() < 0.006:
            self.blink_until = now + 0.18

        # 偶尔自言自语叫一声(间隔 behavior.random_call_interval, 不吵)
        if (
            self.state in ("idle", "walk")
            and not self.muted
            and now - self._last_call > self._call_interval
            and rng.random() < 0.0015
        ):
            self._last_call = now
            self._sink.call()

        for h in self.hearts:
            h.tick(dt)
        self.hearts = [h for h in self.hearts if h.alpha() > 0]
