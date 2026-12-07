"""PetSim：桌宠的行为仿真（状态机 + 物理 + 作息 + 羁绊 + 心情）。不需要 QApplication。

窗口层（ui.pet_window）只做三件事：定时调用 step()、把鼠标输入翻译成
pat() / start_purr() / stop_purr() / pick_up() / drag_to() / drop()、按 sim 的
当前状态画画。

sim 想说话、想叫出声时通过 sink 告诉外面；身上发生的事会广播到事件总线
（core/events.py）。需要当前时间的方法都由调用方传入 ``now``，这样测试里
可以用受控时钟把每一拍都复现出来。

状态一览::

    idle   发呆          walk   散步        sleep  睡觉（nap / away / manual 三种醒法）
    held   被拎着        fall   下落 / 跳   dance  跳舞
    purr   被摸着打呼噜（按住不放）

除了状态机，sim 还替几样「慢慢积累的东西」记账：羁绊（behavior/bond.py）、
心情（behavior/mood.py）、陪伴统计（behavior/stats.py），放剧情时也由它
执行每一步（behavior/story.py）。这些都不需要窗口，也都能从存档恢复。
"""

from __future__ import annotations

import logging
import random
import time
from typing import Callable, List, Optional, Protocol, Tuple, Union

from deskling.behavior.bond import BondTracker
from deskling.behavior.lines import LineBook, active_time_tags, shared_lines
from deskling.behavior.mood import MoodTracker, mood_lines_for, prompt_hint
from deskling.behavior.particles import Heart
from deskling.behavior.stats import CompanionStats
from deskling.behavior.story import Beat, StoryPlayer, days_since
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

# 摸头时爱心落点的兜底位置（窗口坐标：身上）
BODY_SPOT = (PAD + SW // 2, BUBBLE_AREA + 30)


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


def clamp_to_bounds(x: int, y: int, bounds: Bounds, margin: int = 10) -> Tuple[int, int]:
    """把脚底位置夹回屏幕范围里。换了分辨率、拔掉了显示器之后，它可能站在所有
    屏幕之外——不能就这么找不到了。已经在范围内就原样返回。"""
    cx = max(bounds.left + margin, min(bounds.right - margin, int(x)))
    cy = int(y)
    if cy > bounds.bottom + 1:
        cy = bounds.bottom + 1
    return cx, cy


def pick_screen_rect(rects, x: int, y: int):
    """多显示器：挑出 (x, y) 落在哪一块屏幕上；哪块都不在（屏幕之间有空隙）就挑
    水平方向最近的那一块。一块屏幕都没有返回 None。

    ``rects`` 是任意带 left() / right() / top() / bottom() 的东西（QRect 就行）。
    这里只做算术，不碰 Qt——所以多屏的几何可以在没有显示器的地方测。"""
    rects = list(rects)
    if not rects:
        return None

    def inside(rect) -> bool:
        return rect.left() <= x <= rect.right() and rect.top() <= y <= rect.bottom()

    for rect in rects:
        if inside(rect):
            return rect

    def distance(rect) -> int:
        if x < rect.left():
            return rect.left() - x
        if x > rect.right():
            return x - rect.right()
        return 0

    return min(rects, key=distance)


class PetSink(Protocol):
    """sim 对外说话的出口，由窗口层实现。"""

    def say(self, text: str) -> None: ...

    def call(self) -> None: ...  # 播放当前角色的叫声

    def purr(self, level: float) -> None: ...  # 呼噜声：level 0 ~ 1，0 是停


class _NullSink:
    def say(self, text: str) -> None:
        pass

    def call(self) -> None:
        pass

    def purr(self, level: float) -> None:
        pass


IdleProbe = Union[float, Callable[[], float]]

FOREVER = float("inf")


def _restore(cls, value):
    """从存档里带来的那一段恢复一个记账的对象：没给就从头开始，给了字典就按字典读。"""
    if value is None:
        return cls()
    if isinstance(value, cls):
        return value
    return cls.from_dict(value)


class PetSim:
    ANIM_MS = ANIM_MS  # 动画帧间隔
    SLEEP_MS = 150  # 睡觉时降帧(~6.7FPS), 呼吸动画反而更自然
    ACTIVE_SEC = 2.0  # 键鼠空闲低于该值, 视为「主人回来了」
    SPEEDS = {"walk": 1, "idle": 3, "sleep": 5, "held": 2, "fall": 1, "dance": 1, "purr": 2}
    # 步行速度必须与步幅同步（见 layout.py）: 4 × 8.4 / 0.84 = 40px/s, 否则滑步
    WALK_SPEED = 40.0  # 步行速度 px/s
    PAUSE_CHANCE = 0.004  # 随机命中概率(每帧): 70ms/帧 → 平均约 18 秒停一次
    IDLE_RANGE = (2.0, 5.0)  # 发呆时长(秒)
    NAP_COOLDOWN = 180.0  # 小憩冷却: 睡醒后多久内不再判睡(秒)

    # ---- 长按摸头（打呼噜）----
    PURR_FADE_SEC = 0.6  # 松手以后慢慢停下来的时间（要求 1 秒内停下）
    PURR_STREAK_WINDOW = 60.0  # 松手后这么久内再按住，算同一次「连着摸」
    PURR_STREAK_MAX = 6
    FALL_SULK_MIN_PX = 60  # 被摔下来的高度不到这么多，不算摔（不委屈）

    # ---- 心情 ----
    MOOD_LINE_CHANCE = 0.4  # 有心情的时候，随机说话有多大概率说心情台词

    # ---- 起跳前的预备 ----
    JUMP_CROUCH_SEC = 0.12  # 先蹲一下再跳（系统开了「减弱动态效果」就省掉）

    # ---- 陪伴的记账 ----
    COMPANION_TICK_SEC = 1.0  # 每秒记一次陪伴时间
    AWAY_SEC = 300.0  # 「主人离开了」的门槛；用户关掉离开睡时的兜底值
    LEVEL_LINE_DELAY_SEC = 1.6  # 升级那句话等摸头的那句说完再说

    # ---- 出场与谢幕 ----
    ENTRANCE_SPEED = 2.0  # 出场是平时走路速度的多少倍
    ENTRANCE_MARGIN = 88  # 进场后停在离屏幕右边这么远的地方
    EXIT_SPEED = 2.5  # 谢幕时快步走
    EXIT_TIME_BUDGET = 1.8  # 谢幕总时长上限（要求不超过 2 秒）
    EXIT_GO_SEC = 0.95  # 其中走到屏幕边最多用这么久
    EXIT_BYE_SEC = 0.55  # 在边上回头道别停这么久
    EXIT_OUT_PX = 130  # 走出画面要走出去这么远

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
        bond: Optional[object] = None,
        mood: Optional[object] = None,
        stats: Optional[object] = None,
        story: Optional[StoryPlayer] = None,
        reduced_motion: bool = False,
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
        self._line_tags: Tuple[str, ...] = ()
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

        # ---- 羁绊、心情、陪伴统计、剧情：可以从存档恢复，缺了就从头开始 ----
        self.bond: BondTracker = _restore(BondTracker, bond)
        self.mood: MoodTracker = _restore(MoodTracker, mood)
        self.stats: CompanionStats = _restore(CompanionStats, stats)
        self._bond_level = self.bond.level
        self.story: Optional[StoryPlayer] = story
        self.adopted_at: Optional[str] = None  # 领养时间（存档里的字符串），剧情按它算日子
        self.progress_dirty = False  # 羁绊 / 心情 / 统计 / 剧情进度变了，该存盘了
        self.reduced_motion = bool(reduced_motion)
        self._last_mood_line: Optional[str] = None
        self._level_line: Optional[Tuple[float, str]] = None
        self._late_night = False
        self._last_companion_tick = self._last
        self._walk_anim_acc = 0.0

        # ---- 长按摸头 ----
        self._purring = False
        self._purr_pos: Tuple[float, float] = BODY_SPOT
        self._purr_started = 0.0
        self._purr_last_end = -1e9
        self._purr_streak = 0
        self._purr_next_heart = 0.0
        self._purr_stopping_until = 0.0

        # ---- 起跳预备、落地回弹（窗口层按这些时间点画）----
        self._jump_at = 0.0
        self.crouch_at = 0.0
        self.last_landed_at = 0.0
        self._drop_y = 0.0
        self._quiet_landing = False  # 剧情里的小跳：落地不叫也不委屈

        # ---- 状态切换的时刻（窗口层据此做一点缓冲动画）----
        self.state_changed_at = 0.0
        self.state_changed_from = "idle"

        # ---- 出场与谢幕 ----
        self._entrance_target: Optional[int] = None
        self._exiting = False
        self._exit_phase = ""
        self._exit_until = 0.0
        self._exit_deadline = 0.0
        self._exit_edge = 0
        self._exit_dir = 1
        self._exit_speed = 0.0
        self._exit_floor = 0
        self._on_exit_done: Optional[Callable[[], None]] = None

        # ---- 剧情 ----
        self._in_scene = False
        self._scene_until = 0.0
        self._scene_walk_left = 0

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

    @property
    def is_entering(self) -> bool:
        return self._entrance_target is not None

    @property
    def is_exiting(self) -> bool:
        return self._exiting

    @property
    def in_scene(self) -> bool:
        return self._in_scene

    @property
    def is_purring(self) -> bool:
        return self.state == "purr" and self._purring

    @property
    def jump_pending(self) -> bool:
        return self._jump_at > 0.0

    def frame_count(self, state: Optional[str] = None) -> int:
        """某个状态有几帧。没画帧的状态按 idle 算，主循环不会崩。"""
        return len(POSES.get(state or self.state) or POSES["idle"])

    # ---------------------------------------------------------------- 台词池
    def _idle_lines(self) -> List[str]:
        if self._linebook is None:
            return list(self._local.idle)
        return self._linebook.idle_lines(
            self._character, self._local, now=self._clock(), lang=self._lang
        )

    def refresh_lines(self) -> None:
        """台词文件变了之后重新取闲逛台词池。"""
        self.lines = self._idle_lines()
        self._line_tags = active_time_tags(self._clock())

    def refresh_lines_if_due(self, now: float) -> bool:
        """时段变了（比如到了深夜、到了周五）就重新取一遍台词池。返回有没有变。"""
        tags = active_time_tags(now)
        if tags == self._line_tags and self.lines:
            return False
        before = self.lines
        self.lines = self._idle_lines()
        self._line_tags = tags
        return self.lines != before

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

    def set_reduced_motion(self, enabled: bool) -> None:
        """系统开了「减弱动态效果」：起跳前的预备也一并去掉。"""
        self.reduced_motion = bool(enabled)
        if self.reduced_motion and self._jump_at > 0.0:
            self._launch_jump(self._now)

    # ---------------------------------------------------------------- 说话 / 出声
    def speak(self, text: str) -> None:
        self._sink.say(text)
        if self._bus is not None:
            self._bus.emit("pet.said", self._now, text=text)

    def _mood_lines(self, mood: str) -> Tuple[str, ...]:
        return mood_lines_for(mood, self._local.mood, shared_lines(self._lang).mood)

    def _pick_mood_line(self, mood: str) -> Optional[str]:
        """从心情台词里挑一句，尽量不连续说同一句。"""
        pool = list(self._mood_lines(mood))
        if not pool:
            return None
        if len(pool) > 1 and self._last_mood_line in pool:
            pool.remove(self._last_mood_line)
        self._last_mood_line = self._rng.choice(pool)
        return self._last_mood_line

    def speak_random(self) -> None:
        """闲逛时随口说一句。此刻有心情的话，有四成概率说的是带情绪的那句。"""
        mood = self.mood.current(self._now)
        if (
            mood != "calm"
            and self.MOOD_LINE_CHANCE > 0
            and self._rng.random() < self.MOOD_LINE_CHANCE
        ):
            line = self._pick_mood_line(mood)
            if line is not None:
                self.speak(line)
                return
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

    def _purr_sink(self, level: float) -> None:
        """把呼噜声的强度交给表现层。老的 sink 没有 purr 也不要紧。"""
        purr = getattr(self._sink, "purr", None)
        if purr is not None:
            purr(level)

    # ---------------------------------------------------------------- 记账：羁绊 / 心情 / 统计
    def _level_up_check(self, now: float) -> None:
        """羁绊点数变了之后看一眼：升级了就安排一句「我们更熟了」。"""
        level = self.bond.level
        if level.level == self._bond_level.level:
            return
        rose = level.level > self._bond_level.level
        self._bond_level = level
        if not rose:  # 点数只会涨；真掉下去了（存档被手改）就安安静静的
            return
        lines = shared_lines(self._lang).bond_lines(level.level)
        if lines:
            self._level_line = (now + self.LEVEL_LINE_DELAY_SEC, self._rng.choice(lines))
        if self._bus is not None:
            self._bus.emit("pet.bond_level_up", now, level=level.level, name=level.name_zh)

    def _touch_progress(self) -> None:
        self.progress_dirty = True

    def _record_pat(self, now: float) -> None:
        self.bond.award("pat", now)
        self.bond.award_first("first_pat")
        self.stats.record_pat(now)
        self._touch_progress()
        self._level_up_check(now)

    def note_chat(self, now: Optional[float] = None) -> None:
        """跟它聊完了一轮：羁绊和陪伴统计各记一笔。"""
        now = self._t(now)
        self.bond.award("chat", now)
        self.bond.award_first("first_chat")
        self.stats.record_chat(now)
        self._touch_progress()
        self._level_up_check(now)

    def note_milestone(self, milestone: str, now: Optional[float] = None) -> None:
        """记一个「第一次」：第一次过午夜、第一次过节……（每个只奖励一次）。"""
        now = self._t(now)
        if self.bond.award_first(milestone):
            self._touch_progress()
            self._level_up_check(now)

    def mood_prompt(self) -> str:
        """给 AI 的提示词里带上它此刻的心情。"""
        return prompt_hint(self.mood.current(self._clock()), self._lang)

    def apply_context(self, context, now: Optional[float] = None) -> bool:
        """主人状态的信号来了（behavior/signals.py）。这一版只用到「深夜」：
        深夜它会发困；天亮了就不困了。返回心情有没有变。"""
        now = self._t(now)
        self._late_night = bool(getattr(context, "late_night", False))
        changed = self.mood.on_late_night(self._late_night, now)
        if changed:
            self._touch_progress()
        return changed

    def on_idle_action(self, action: Optional[str], now: Optional[float] = None) -> bool:
        """发呆时做了个小动作。追蝴蝶的时候它会好奇。"""
        if action == "chase":
            changed = self.mood.set("curious", self._t(now))
            if changed:
                self._touch_progress()
            return changed
        return False

    def _away_sec(self) -> float:
        return self._idle_sleep_sec if self._idle_sleep_sec > 0 else self.AWAY_SEC

    def _companion_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """每秒一次：主人在电脑前就累加陪伴时间。只用空闲检测已有的那个数字。"""
        if now - self._last_companion_tick < self.COMPANION_TICK_SEC:
            return
        # 隔了很久才来一次（电脑睡着了）：中间那段不算陪伴，最多补 5 秒
        dt = min(5.0, max(0.0, now - self._last_companion_tick))
        self._last_companion_tick = now
        active = idle_now() < self._away_sec()
        if self.bond.tick_accompany(dt, now, active):
            self._touch_progress()
            self._level_up_check(now)
        if self.stats.record_accompany(dt, now, active):
            self._touch_progress()
        # 升级那句话：等摸头的那句说完了、它也闲下来了再说
        if (
            self._level_line is not None
            and now >= self._level_line[0]
            and self.state in ("idle", "walk")
            and not self._in_scene
        ):
            self.speak(self._level_line[1])
            for _ in range(5):
                self.hearts.append(Heart(BODY_SPOT[0], BODY_SPOT[1], self._rng))
            self._level_line = None
        # 夜里本来困着，被摸开心了：那份开心过去以后接着困
        if self._late_night and self.mood.current(now) == "calm" and self.mood.set("sleepy", now):
            self._touch_progress()

    # ---------------------------------------------------------------- 状态机
    def _switch(self, state: str, now: float) -> None:
        """只改状态并广播；不动帧序号和计时。"""
        old = self.state
        self.state = state
        if old != state:
            self.state_changed_at = now
            self.state_changed_from = old
            if self._bus is not None:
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
                state_until = FOREVER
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
        if self._exiting:
            return
        self._abort_scene()
        if self.state == "sleep" and announce:
            self.speak(self._rng.choice(self._local.wake))
        self._woke_up()
        self.set_state("walk", now=now)

    def manual_sleep(self, now: Optional[float] = None) -> None:
        """手动长睡：只能摸醒或拎起来。"""
        now = self._t(now)
        if self._exiting:
            return
        self._abort_scene()
        self.set_state("sleep", kind="manual", now=now)

    def _woke_up(self) -> None:
        """这一觉睡完了：精神了，不困了。"""
        if self.mood.on_woke_up():
            self._touch_progress()

    def _launch_jump(self, now: float) -> None:
        self._jump_at = 0.0
        self.jumped = True
        self.vy = -380
        self._switch("fall", now)
        self.frame_i = 0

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
        if self._exiting:
            return  # 都在谢幕了，不再接新指令
        self._abort_scene()
        if self.state == "sleep" and action != "sleep":
            self._switch("idle", now)  # 静默唤醒，不再播台词
            self.state_until = now + 3
            self._woke_up()
        if action == "walk":
            self.start_walk(now, announce=announce)
        elif action == "sleep":
            self.set_state("sleep", kind="manual", now=now, announce=announce)
        elif action == "wake":
            self._woke_up()
            self.speak(self._rng.choice(self._local.wake))
        elif action == "jump":
            if self._jump_at > 0.0:
                return  # 已经在蹲了
            if self.reduced_motion or self.JUMP_CROUCH_SEC <= 0:
                self._launch_jump(now)
            else:
                # 先蹲一下（预备），到点再起跳。下落途中接到的跳跃也走这条：落地前不发动
                self._jump_at = now + self.JUMP_CROUCH_SEC
                self.crouch_at = now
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

    # ---------------------------------------------------------------- 输入：摸 / 拎 / 长按
    def pet(self, x: float, y: float) -> None:
        """摸一下：爱心 + 一句话 + 叫一声。顺手记进羁绊、心情和陪伴统计。"""
        now = self._now
        for _ in range(self._rng.randint(3, 5)):
            self.hearts.append(Heart(x, y, self._rng))
        if self.mood.on_pat(now):  # 摸一下，委屈立刻好
            self._touch_progress()
        self._record_pat(now)
        self.speak_random()
        self.call()

    def pat(self, local_x: float, local_y: float, now: Optional[float] = None) -> bool:
        """点一下。点在气泡区（local_y < BUBBLE_AREA）不算；睡着时会摸醒。"""
        now = self._t(now)
        if local_y < BUBBLE_AREA:
            return False
        self._abort_scene()  # 你来摸它了：正在放的剧情就此打住
        if self._purring or self.state == "purr":
            self.stop_purr(now)
        self.pet(local_x, local_y)
        if self.state == "sleep":
            self._last_nap_end = now  # 摸醒后短时间内不再自己睡
            self.set_state("idle", now=now)
            self._woke_up()
            self.speak(self._rng.choice(self._local.wake))
        if self._bus is not None:
            self._bus.emit("pet.patted", now, x=local_x, y=local_y)
        return True

    @property
    def purr_intensity(self) -> float:
        """此刻被摸得多享受（0 ~ 1）：连着摸的次数越多、这次按得越久，越享受。"""
        if not self.is_purring:
            return 0.0
        held = max(0.0, self._now - self._purr_started)
        base = 0.35 + 0.12 * max(0, self._purr_streak - 1)
        return min(1.0, base + held * 0.1)

    def start_purr(self, local_x: float, local_y: float, now: Optional[float] = None) -> bool:
        """按住超过一下的工夫：进入「被摸着」的状态。闭眼、打呼噜，不说摸头的台词。"""
        now = self._t(now)
        if local_y < BUBBLE_AREA or self._exiting or self.state == "held":
            return False
        self._abort_scene()
        self._jump_at = 0.0
        if self.state == "sleep":
            self._last_nap_end = now  # 摸着睡觉的它，算是摸醒了
            self._woke_up()
        if now - self._purr_last_end <= self.PURR_STREAK_WINDOW:
            self._purr_streak = min(self.PURR_STREAK_MAX, self._purr_streak + 1)
        else:
            self._purr_streak = 1
        self._purring = True
        self._purr_pos = (float(local_x), float(local_y))
        self._purr_started = now
        self._purr_next_heart = now
        self._purr_stopping_until = 0.0
        self._switch("purr", now)
        self.frame_i = 0
        if self.mood.set("happy", now):
            self._touch_progress()
        if self._bus is not None:
            self._bus.emit("pet.purr_started", now, streak=self._purr_streak)
        return True

    def move_purr(self, local_x: float, local_y: float) -> None:
        """按着不放的时候手挪了：爱心跟着手冒。"""
        if self._purring:
            self._purr_pos = (float(local_x), float(local_y))

    def stop_purr(self, now: Optional[float] = None) -> None:
        """松手或者鼠标移开：呼噜声慢慢停下，1 秒内回到发呆。"""
        now = self._t(now)
        if not self._purring:
            return
        self._purring = False
        self._purr_last_end = now
        self._purr_stopping_until = now + self.PURR_FADE_SEC
        self._purr_sink(0.0)
        if self._bus is not None:
            self._bus.emit("pet.purr_stopped", now)

    def _end_purr(self, now: float) -> None:
        """从打呼噜回到发呆。"""
        if self._purring:
            self._purring = False
            self._purr_last_end = now
            self._purr_sink(0.0)
        self._purr_stopping_until = 0.0
        self.set_state("idle", now=now)

    def pick_up(self, now: Optional[float] = None) -> None:
        """被拎起来（腿乱蹬，抗议地叫一声）。"""
        now = self._t(now)
        self._abort_scene()
        self._jump_at = 0.0  # 蹲下准备跳的时候被拎起来：不跳了
        self._entrance_target = None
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
        self._drop_y = self.y
        self._switch("fall", now)
        if self._bus is not None:
            self._bus.emit("pet.dropped", now)

    # ---------------------------------------------------------------- 出场与谢幕
    def begin_entrance(
        self, bounds: Bounds, now: Optional[float] = None, greeting: Optional[str] = None
    ) -> None:
        """出场：从屏幕右边走进来，边走边打招呼。走完发 ``pet.entered``。

        不到两秒就能走完（平时步速的两倍）。``greeting`` 不传就说它自己的见面话；
        过节的日子由外面换成节日那句。
        """
        now = self._t(now)
        self.x = bounds.right + 16
        self.y = bounds.bottom + 1
        self.dir, self.flip = -1, True
        self._exiting = False
        self._walk_acc = 0.0
        self._entrance_target = max(bounds.left + 40, bounds.right - self.ENTRANCE_MARGIN)
        self.set_state("walk", duration=FOREVER, now=now)
        self.speak(greeting or self._local.greeting)

    def begin_exit(
        self,
        bounds: Bounds,
        on_done: Optional[Callable[[], None]] = None,
        now: Optional[float] = None,
    ) -> bool:
        """谢幕：走到最近的屏幕边、回头道别、走出画面，然后调 ``on_done``。

        屏幕的四条边都是门，所以去近的那一个侧边。全程不超过 ``EXIT_TIME_BUDGET``
        秒（距离太远就走得快一点）。谢幕途中再调一次：不演了，立刻结束——
        所以返回 False，并且 ``on_done`` 已经被调用过了。
        """
        now = self._t(now)
        if self._exiting:
            # 不演了，现在就结束。只调一次：新给的回调优先，没有就用上一次给的
            stored, self._on_exit_done = self._on_exit_done, None
            self._finish_exit(now)
            done = on_done if on_done is not None else stored
            if done is not None:
                done()
            return False
        self._abort_scene()
        if self._purring or self.state == "purr":
            self._purring = False
            self._purr_sink(0.0)
        self._jump_at = 0.0
        self._entrance_target = None
        self.come_x = None
        self._exiting = True
        self._on_exit_done = on_done
        self._exit_deadline = now + self.EXIT_TIME_BUDGET
        self._exit_floor = bounds.bottom + 1
        self._exit_edge = (
            bounds.right if (bounds.right - self.x) <= (self.x - bounds.left) else bounds.left
        )
        self._exit_dir = 1 if self._exit_edge == bounds.right else -1
        distance = abs(self._exit_edge - self.x)
        # 按平时的步速走，除非那样来不及——那就把速度提到刚好够
        base = self.WALK_SPEED * self.mood.walk_speed_scale(now)
        self._exit_speed = max(base, distance / self.EXIT_GO_SEC)
        self._exit_phase = "go"
        self._walk_acc = 0.0
        self.dir, self.flip = self._exit_dir, self._exit_dir < 0
        self.set_state("walk", duration=FOREVER, now=now)
        return True

    def _finish_exit(self, now: float) -> None:
        self._exiting = False
        done, self._on_exit_done = self._on_exit_done, None
        if self._bus is not None:
            self._bus.emit("pet.exited", now)
        if done is not None:
            done()

    def _step_exit(self, now: float, dt: float) -> None:
        """谢幕的三步：快步走到屏幕边 → 回头说一句再见 → 走出画面。"""
        go_deadline = self._exit_deadline - self.EXIT_BYE_SEC - 0.25
        if self._exit_phase == "go":
            self._move(dt, self._exit_dir, self._exit_speed)
            if self.y < self._exit_floor:  # 被拎在半空中点了退出：边走边落地
                self.y = min(self._exit_floor, self.y + max(4, int(900 * dt)))
            reached = (
                self.x >= self._exit_edge - 6
                if self._exit_dir > 0
                else self.x <= self._exit_edge + 6
            )
            if reached or now >= go_deadline:
                self._exit_phase = "bye"
                self._exit_until = now + self.EXIT_BYE_SEC
                self.dir, self.flip = -self._exit_dir, self._exit_dir > 0  # 回头看向屏幕里
                self.set_state("idle", duration=self.EXIT_BYE_SEC + 0.1, now=now)
                bye = self._local.bye or shared_lines(self._lang).bye
                self._say_from(bye)
        elif self._exit_phase == "bye":
            if now >= self._exit_until:
                self._exit_phase = "out"
                self.dir, self.flip = self._exit_dir, self._exit_dir < 0
                self._switch("walk", now)
        else:
            self._move(dt, self._exit_dir, max(self._exit_speed, 520.0))
            outside = (
                self.x >= self._exit_edge + self.EXIT_OUT_PX
                if self._exit_dir > 0
                else self.x <= self._exit_edge - self.EXIT_OUT_PX
            )
            if outside or now >= self._exit_deadline:
                self._finish_exit(now)

    def _move(self, dt: float, direction: int, speed: float) -> int:
        """朝一个方向走，返回这一拍实际走了几个像素。"""
        self._walk_acc += direction * speed * dt
        step = int(self._walk_acc)
        if step:
            self._walk_acc -= step
            self.x += step
        return abs(step)

    # ---------------------------------------------------------------- 剧情
    def interrupt(self, now: Optional[float] = None) -> bool:
        """主人来搭话了（比如点了右键菜单）。正在放的剧情就此打住，算跳过。"""
        if not self._in_scene:
            return False
        self._scene_end(self._t(now), skipped=True)
        return True

    def _abort_scene(self) -> None:
        """正在放的剧情被主人的动作打断了：算跳过（跳过之后不再放，但可以回看）。"""
        if self._in_scene:
            self._scene_end(self._now, skipped=True)

    def _scene_end(self, now: float, skipped: bool = False) -> None:
        self._in_scene = False
        self._scene_walk_left = 0
        self._quiet_landing = False
        if skipped:
            self.story.finish()
        self.set_state("idle", now=now)
        if self.story.changed:
            self.story.changed = False
            self._touch_progress()

    def _scene_next(self, now: float) -> None:
        step = self.story.next_step()
        if step is None:
            self._scene_end(now)
            return
        # 一步至少停到台词说完：气泡显示一句要 1.6 ~ 3.4 秒
        hold = step.hold
        if step.say:
            hold = max(hold, 0.16 * len(step.say) + 1.5)
        self._scene_until = now + hold
        self._apply_scene_step(step, now)

    def _apply_scene_step(self, step, now: float) -> None:
        kind = step.do
        if kind in ("look_left", "look_right"):
            self.dir = -1 if kind == "look_left" else 1
            self.flip = self.dir < 0
            self._switch("idle", now)
            self.frame_i = 0
        elif kind in ("walk_left", "walk_right"):
            self.dir = -1 if kind == "walk_left" else 1
            self.flip = self.dir < 0
            self._switch("walk", now)
            self.frame_i = 0
            self._scene_walk_left = max(0, int(step.distance))
        elif kind == "hop":
            self._quiet_landing = True  # 剧情里的小跳：落地不叫、不委屈、不说落地台词
            self.jumped = True
            self.vy = -230
            self._switch("fall", now)
            self.frame_i = 0
        elif kind == "hearts":
            for _ in range(5):
                self.hearts.append(
                    Heart(
                        BODY_SPOT[0] + self._rng.uniform(-16, 16),
                        BODY_SPOT[1] + self._rng.uniform(-4, 4),
                        self._rng,
                    )
                )
            self._switch("idle", now)
        else:  # idle：站着，朝向不变
            self._switch("idle", now)
        if step.say:
            self.speak(step.say)

    def start_scene(self, beat: Beat, now: Optional[float] = None, replay: bool = False) -> bool:
        """开始放一段剧情。被拎着、在半空中、被摸着打呼噜的时候不开始。"""
        now = self._t(now)
        if self.story is None or self._in_scene or self._exiting:
            return False
        if self.state in ("held", "fall", "purr"):
            return False
        self._jump_at = 0.0
        self._entrance_target = None
        self._in_scene = True
        self.story.begin(beat, replay)
        if self._bus is not None:
            self._bus.emit("pet.story_started", now, beat=beat.id, replay=bool(replay))
        self._scene_next(now)
        return True

    def story_due(self, moment: str, now: Optional[float] = None) -> Optional[Beat]:
        """此刻（startup / return / rest）有没有一段该放的剧情。没有就返回 None。"""
        now = self._t(now)
        if self.story is None or self._in_scene or self._exiting:
            return None
        if self.state in ("held", "fall", "purr", "sleep"):
            return None
        return self.story.due(
            moment,
            minutes=self.stats.seconds() / 60.0,
            days=days_since(self.adopted_at or "", now),
        )

    def story_note(self, flag: str, now: Optional[float] = None) -> None:
        """给剧情记一个里程碑（「主人离开又回来过」）。"""
        if self.story is not None and self.story.note(flag, self._t(now)):
            self._touch_progress()

    def replay_story(self, beat_id: str, now: Optional[float] = None) -> bool:
        """回看一段看过的剧情。只重放，不动进度。"""
        if self.story is None:
            return False
        beat = self.story.find(beat_id)
        return beat is not None and self.start_scene(beat, now, replay=True)

    def _step_scene(self, now: float, dt: float, bounds: Bounds) -> None:
        """放剧情的时候，桌宠只做剧情里写的事（外加小跳的物理）。"""
        if self.state == "fall":
            self._fall(now, dt, bounds)
        elif self.state == "walk" and self._scene_walk_left > 0:
            self._scene_walk_left -= self._move(dt, self.dir, self.WALK_SPEED)
            if self._scene_walk_left <= 0:
                self._switch("idle", now)
        if now >= self._scene_until and self.state != "fall":
            self._scene_next(now)

    # ---------------------------------------------------------------- 角色 / 形态 / 静音
    def set_character(self, character_id: Optional[str], now: Optional[float] = None) -> bool:
        """变身成另一个角色。不认识的 id 会变成默认角色（猫猫）。"""
        now = self._t(now)
        target = get_character(character_id)
        if target.id == self._character.id:
            return False
        self._abort_scene()
        keep_variant = self._variant if target.has_variant(self._variant) else None
        self._character = target
        self._variant = target.variant(keep_variant).id
        # 事件台词（睡醒、落地这些）也换成新角色的，变身那句话用新角色的口吻说
        self._local = localized_lines(target, self._lang)
        self.refresh_lines()  # 台词池跟着角色刷新
        self._say_from(self._local.morph)
        self.call()
        if character_id and self.bond.award_first("first_morph"):
            self._touch_progress()
            self._level_up_check(now)
        if self._bus is not None:
            self._bus.emit("pet.character_changed", now, character=target.id)
        return True

    def set_variant(self, variant_id: Optional[str], now: Optional[float] = None) -> bool:
        """换形态（公仔 / 姑娘）。没有这个形态就什么都不做。"""
        now = self._t(now)
        if not self._character.has_variant(variant_id) or variant_id == self._variant:
            return False
        self._abort_scene()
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
        if self.muted and (self._purring or self.state == "purr"):
            self._purring = False  # 静音就别再打呼噜了；手一松照常收尾
            self._purr_sink(0.0)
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

    def _step_x(self, dt: float, speed: float = 1.0) -> None:
        """按 WALK_SPEED × speed 水平移动。浮点累加后再取整, 真实速度与步态周期严格同步(不滑步)"""
        self._walk_acc += self.dir * self.WALK_SPEED * speed * dt
        step = int(self._walk_acc)
        if step:
            self._walk_acc -= step
            self.x += step

    def _fall(self, now: float, dt: float, bounds: Bounds) -> None:
        """下落的物理，以及落地那一刻要做的事。"""
        self.vy = min(700, self.vy + 1500 * dt)
        self.y += int(self.vy * dt)
        floor = bounds.bottom + 1
        if self.y < floor:
            return
        self.y = floor
        self.vy = 0
        self.set_state("idle", duration=1.2, now=now)
        self.last_landed_at = now
        dropped = not self.jumped  # 不是自己跳的，是被松手摔下来的
        self.jumped = False
        if self._quiet_landing:
            self._quiet_landing = False
        else:
            self.speak(self._rng.choice(self._local.land))
            self.call()  # 摔得嗷嗷叫
            if (
                dropped
                and floor - self._drop_y >= self.FALL_SULK_MIN_PX
                and self.mood.on_fall_land(now)
            ):  # 摔得有点疼：委屈一小会儿，摸一下就好
                self._touch_progress()
        if self._bus is not None:
            self._bus.emit("pet.landed", now, x=self.x)

    def _advance_frame(self, scale: float) -> None:
        """推进动画帧。走路的时候帧率跟着步速变：走得慢腿也摆得慢，才不会滑步。"""
        self._anim_counter += 1
        if self.state == "walk" and scale != 1.0:
            self._walk_anim_acc += scale
            while self._walk_anim_acc >= 1.0:
                self._walk_anim_acc -= 1.0
                self.frame_i = (self.frame_i + 1) % self.frame_count()
            return
        self._walk_anim_acc = 0.0
        if self._anim_counter % self.SPEEDS.get(self.state, 2) == 0:
            self.frame_i = (self.frame_i + 1) % self.frame_count()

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
        scale = self.mood.walk_speed_scale(now)

        if self._in_scene:
            self._step_scene(now, dt, bounds)
        elif self._exiting:
            self._step_exit(now, dt)
        else:
            self._step_behavior(now, dt, bounds, rng, idle_now, scale)
            self._advance_frame(scale)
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

        self._companion_tick(now, idle_now)

        # 呼噜声只该在「被摸着」的时候响：状态被别的路径改走了，就把声音收掉
        if self._purring and self.state != "purr" and not self._in_scene:
            self._purring = False
            self._purr_last_end = now
            self._purr_sink(0.0)

        for h in self.hearts:
            h.tick(dt)
        self.hearts = [h for h in self.hearts if h.alpha() > 0]

    def _step_behavior(
        self,
        now: float,
        dt: float,
        bounds: Bounds,
        rng,
        idle_now: Callable[[], float],
        scale: float,
    ) -> None:
        """平时那一套：散步、发呆、睡觉、下落、跳舞，外加出场和打呼噜。"""
        entering = self._entrance_target is not None
        if entering and self.state != "walk":
            self._entrance_target = None  # 半路被摸醒或者被下了别的指令：出场到此为止
            entering = False
        if self._jump_at > 0.0 and now >= self._jump_at and self.state != "held":
            self._launch_jump(now)  # 蹲够了，起跳

        if entering:
            # 出场：从屏幕右边快步走进来，走到老地方停下
            self.dir, self.flip = -1, True
            self._step_x(dt, self.ENTRANCE_SPEED)
            if self.x <= self._entrance_target:
                self.x = self._entrance_target
                self._entrance_target = None
                self.set_state("idle", now=now)
                if self._bus is not None:
                    self._bus.emit("pet.entered", now)
        elif self.state == "walk":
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
                    self._step_x(dt, scale)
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
                    self._step_x(dt, scale)
            self.flip = self.dir < 0
        elif self.state == "idle" and now > self.state_until:
            self.set_state("walk", now=now)  # 发呆完 → 接着走
        elif self.state == "sleep" and self._sleep_kind == "nap" and now > self.state_until:
            self._last_nap_end = now  # 睡够自然醒 → 接着走
            self.set_state("walk", now=now)
            self._woke_up()
            self.speak(rng.choice(self._local.wake))
        elif self.state == "fall":
            self._fall(now, dt, bounds)
        elif self.state == "dance" and now > self.state_until:
            self.set_state("idle", now=now)
        elif self.state == "purr":
            if self._purring:
                # 连着摸的次数越多、按得越久越享受：爱心越密、呼噜越响
                intensity = self.purr_intensity
                if now >= self._purr_next_heart:
                    self._purr_next_heart = now + max(0.2, 0.55 - intensity * 0.35)
                    self.hearts.append(Heart(self._purr_pos[0], self._purr_pos[1], rng))
                if not self.muted:
                    self._purr_sink(intensity)
            elif now >= self._purr_stopping_until:
                self._end_purr(now)  # 松手了：慢慢停下来，回到发呆

        if self.state == "sleep" and self._sleep_kind == "away":
            # 主人离开睡下 → 一碰键鼠(空闲<2s)就惊醒打招呼
            if idle_now() < self.ACTIVE_SEC:
                self._last_nap_end = now  # 惊醒打招呼, 短时间内不再自己睡
                self.set_state("idle", now=now)
                self._woke_up()
                self.speak(rng.choice(self._local.owner_back))
                self.call()
                if self.mood.on_owner_back(now):
                    self._touch_progress()
                self.story_note("first_return", now)
                if self._bus is not None:
                    self._bus.emit("pet.owner_back", now)
        elif (
            self.state in ("idle", "walk")
            and self._entrance_target is None  # 还在往里走：先走进来再说
            and self._idle_sleep_sec > 0
            and now - self._last_idle_probe > 1.0
        ):
            # 主人长时间没动(键鼠空闲≥idle_sleep_sec) → 自己睡下等主人回来
            self._last_idle_probe = now
            if idle_now() >= self._idle_sleep_sec:
                self.set_state("sleep", kind="away", now=now)
