"""PetSim：桌宠的行为仿真（状态机 + 物理 + 作息 + 羁绊 + 心情）。不需要 QApplication。

窗口层（ui.pet_window）只做三件事：定时调用 step()、把鼠标输入翻译成
pat() / start_purr() / stop_purr() / pick_up() / drag_to() / drop()、按 sim 的
当前状态画画。

sim 想说话、想叫出声时通过 sink 告诉外面；身上发生的事会广播到事件总线
（core/events.py）。需要当前时间的方法都由调用方传入 ``now``，这样测试里
可以用受控时钟把每一拍都复现出来。

状态一览::

    idle   发呆          walk   散步        sleep  睡觉（nap / away / manual / night）
    held   被拎着        fall   下落 / 跳   dance  跳舞
    purr   被摸着打呼噜（按住不放）

``sleep`` 的四种醒法：nap 睡够自然醒；away 主人离开时睡下、一碰键鼠就醒；
manual 手动长睡；night 凌晨两点以后它自己先睡、天亮再醒。

除了状态机，sim 还替几样「慢慢积累的东西」记账：羁绊（behavior/bond.py）、
心情（behavior/mood.py）、陪伴统计（behavior/stats.py），放剧情时也由它
执行每一步（behavior/story.py）。这些都不需要窗口，也都能从存档恢复。

它什么时候说话由回应策略说了算（behavior/respond.py）：你找它永远回应；
它自己想说的有每小时上限、一天不重复、免打扰和专注时闭嘴。主人连续工作时
进入专注模式——走到屏幕下角看书，不出声；番茄钟的专注阶段也是同样的安静。
"""

from __future__ import annotations

import logging
import random
import time
from typing import Callable, Dict, List, Optional, Protocol, Sequence, Tuple, Union

from deskling.behavior.bond import BondTracker
from deskling.behavior.lines import LineBook, active_time_tags, shared_lines
from deskling.behavior.memory import MemoryStore
from deskling.behavior.mood import MoodTracker, mood_lines_for, prompt_hint
from deskling.behavior.particles import Heart
from deskling.behavior.pomodoro import PomodoroEvent, PomodoroTimer
from deskling.behavior.respond import (
    KIND_AUTO,
    KIND_EVENT,
    KIND_REACT,
    KIND_TIMER,
    KIND_USER,
    ResponseConfig,
    ResponsePolicy,
    classify_return,
    return_summary_key,
)
from deskling.behavior.stats import CompanionStats
from deskling.behavior.story import POSE_STEPS, Beat, StoryPlayer, days_since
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


class _Follow:
    """一句等一下再补上的话（年货、红包、「你不在的时候」）：到点了、它闲着才说。
    ``care`` 为真时 ``text`` 是 shared.json 里 care 一节的键，``params`` 是填空的参数。"""

    __slots__ = ("at", "text", "kind", "params", "care")

    def __init__(
        self,
        at: float,
        text: str,
        kind: str,
        params: Optional[Dict[str, int]] = None,
        care: bool = False,
    ) -> None:
        self.at = at
        self.text = text
        self.kind = kind
        self.params = params or {}
        self.care = care

    def shifted(self, sec: float) -> "_Follow":  # noqa: UP037
        return _Follow(self.at + sec, self.text, self.kind, self.params, self.care)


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

    # ---- 回应、专注、回来、深夜 ----
    FOCUS_CORNER_MARGIN = 56  # 专注时停在离屏幕下角这么远的地方
    FOCUS_READ_SEC = (35.0, 75.0)  # 看一阵子书
    FOCUS_LOOK_SEC = (5.0, 9.0)  # 抬头张望一会儿
    RETURN_NOTICE_SEC = 20.0  # 键鼠静止这么久就算「你走开了」
    RETURN_LINE_GAP = 3.4  # 回来的问候说完，隔这么久再补一句「你不在的时候」
    RETURN_BESIDE_PX = 46  # 迎接时停在鼠标旁边这么远，不挡着指针
    NOD_SEC = 1.0
    HUG_SEC = 2.2
    YAWN_SEC = 1.4
    YAWN_EVERY_SEC = 40.0  # 夜深了，至少隔这么久才再打一个哈欠
    NIGHT_SPEED = 0.6  # 夜深了步速放慢
    NIGHT_WAKE_SEC = 300.0  # 深夜里被摸醒之后，这么久之内不再躺回去
    BEDTIME_CARE_PROBE_SEC = 20.0  # 多久看一次「要不要劝你睡」
    MEMORY_RECALL_COOLDOWN = 3 * 3600.0  # 两次提起你说过的事，至少隔这么久
    CLOCK_BACK_SEC = 5.0  # 时针往回跳了这么多：各个倒计时跟着挪
    SCENE_MAX_GAP_SEC = 300.0  # 隔了这么久才有下一拍（电脑睡着了）：没放完的剧情先搁下
    SCENE_EDGE_MAX_SEC = 30.0  # 「走到屏幕边」最多走这么久；走不到也接着往下放
    CHOICE_WAIT_SEC = 45.0  # 剧情里的选项等你这么久；不选就接着往下放
    YAWN_CHANCE = 0.2  # 夜深了发呆时，每一秒有这么大概率打个哈欠（有冷却）
    REACTION_HOP_SEC = 6.0  # 节日小动效的第二下最多等到什么时候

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
        respond: Optional[object] = None,
        memory: Optional[object] = None,
        festivals: Optional[object] = None,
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
        self._scene_edge = ""  # go_edge：正在往哪一边的屏幕边走
        self._scene_edge_until = 0.0
        self._choice_pending = False  # 剧情停在选项上，等你点
        self._npc_on_stage = ""  # 还在台上的配角（段落结束时让它退场）
        self._scene_beat: Optional[Beat] = None
        self._scene_replay = False

        # ---- 回应策略、专注、番茄钟、记忆、节日 ----
        self.policy = ResponsePolicy(config=ResponseConfig.from_app(cfg))
        if isinstance(respond, ResponsePolicy):
            self.policy = respond
        elif isinstance(respond, dict):
            self.policy.load_dict(respond)
        self._focus_enabled = cfg.behavior.focus_mode
        self._return_ritual = cfg.behavior.return_ritual
        self._memory_enabled = cfg.behavior.memory_enabled
        self.pomodoro = PomodoroTimer(cfg.pomodoro.work_min, cfg.pomodoro.break_min)
        self.memory: MemoryStore = (
            memory if isinstance(memory, MemoryStore) else MemoryStore.from_dict(memory)
        )
        self.festivals = festivals
        self._vrng = random.Random(0x5EED)  # 只给「可有可无的新话」和小动作用，不碰主随机流
        self._last_spoken: Optional[str] = None
        self._focus = False
        self._focus_read_until = 0.0
        self._away_since: Optional[float] = None  # 主人是什么时候走开的
        self._last_active = self._last
        self._come_purpose = "come"  # come | return_hearts | return_hug
        self._followups: List[_Follow] = []
        self._return_summary: Tuple[str, Dict[str, int]] = ("", {})
        self._overlay: Optional[Tuple[str, float]] = None  # 画面层的小动作（名字, 到期）
        self._night_wake_until = 0.0
        self._last_yawn = 0.0
        self._bedtime_probe = 0.0
        self._last_recall = 0.0
        self._hops_left = 0  # 节日小动效：第一下落地之后还要蹦几下
        self._hops_until = 0.0
        self._cursor: Optional[Callable[[], Optional[Tuple[int, int]]]] = None
        self._paused = False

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
    def focus_mode(self) -> bool:
        """专注模式：它在一旁安静陪着，不冒泡、不叫、不小憩。"""
        return self._focus

    @property
    def is_quiet(self) -> bool:
        """此刻它是不是在「安静陪着」：专注模式，或者番茄钟正在计专注的那一段。
        画面层据此收起小动作、停掉装饰的摆动。"""
        return self._quiet_mode()

    @property
    def reading(self) -> bool:
        """它正捧着书看（专注的时候）。"""
        return self._overlay is not None and self._overlay[0] == "read"

    @property
    def overlay(self) -> Optional[str]:
        """此刻画面上盖着的小动作（看书、点头、拥抱、打哈欠……），没有就返回 None。"""
        if self._overlay is not None and self._overlay[1] > self._now:
            return self._overlay[0]
        return None

    @property
    def pomodoro_left(self) -> int:
        """番茄钟还剩几秒（向上取整）；没在计时是 0。"""
        return int(-(-self.pomodoro.remaining(self._now) // 1)) if self.pomodoro.active else 0

    @property
    def owner_name(self) -> str:
        return self.memory.owner_name if self._memory_enabled else ""

    @property
    def is_paused(self) -> bool:
        return self._paused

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
        self.policy.config = ResponseConfig.from_app(cfg)
        self.pomodoro.set_durations(cfg.pomodoro.work_min, cfg.pomodoro.break_min)
        self._focus_enabled = cfg.behavior.focus_mode
        self._return_ritual = cfg.behavior.return_ritual
        self._memory_enabled = cfg.behavior.memory_enabled
        if not self._focus_enabled and self.policy.focus_mode:
            # 把专注模式整个关掉了：托盘上强制的也好、自动判断也好，都现在就安静地退出来
            self.policy.set_manual_focus(None, self._now)
            _entered, left = self.policy.update_context("", self._now, auto=False)
            if left:
                self._leave_focus(self._now, greet=False)

    def set_reduced_motion(self, enabled: bool) -> None:
        """系统开了「减弱动态效果」：起跳前的预备也一并去掉。"""
        self.reduced_motion = bool(enabled)
        if self.reduced_motion and self._jump_at > 0.0:
            self._launch_jump(self._now)

    # ---------------------------------------------------------------- 说话 / 出声
    def speak(self, text: str) -> None:
        """把一句话原样交给表现层。要不要说由调用方按回应策略决定（见 _say）。"""
        self._last_spoken = text
        self._sink.say(text)
        if self._bus is not None:
            self._bus.emit("pet.said", self._now, text=text)

    def _say(
        self,
        text: Optional[str],
        kind: str,
        now: Optional[float] = None,
        *,
        care: bool = False,
        key: Optional[str] = None,
    ) -> bool:
        """按回应策略决定这句话说不说得出口（behavior/respond.py 的四类话）。
        说得出口才交给表现层。返回有没有说。``key`` 是「同一句话一天只说一次」认的那句：
        填过数字的关怀台词（睡了 2 小时）按它填数字之前的样子算。"""
        if not text:
            return False
        now = self._t(now)
        if not self.policy.allows(kind, now, care=care).allow:
            return False
        self.policy.note_spoken(key or text, kind, now)
        self.speak(text)
        return True

    def _say_auto(self, pool: Sequence[str], chosen: Optional[str], now: float) -> Optional[str]:
        """它自己想说的一句。随机数已经抽好了（所以不管说不说，随机流的消耗都一样），
        这里只决定说不说：今天说过的换一句，没得换、或者额度用完了就不说。"""
        if not pool or chosen is None:
            return None
        line = self.policy.fresh(tuple(pool), chosen, now)
        if line is None or not self.policy.allows(KIND_AUTO, now).allow:
            return None
        return line if self._say(line, KIND_AUTO, now) else None

    def _line(
        self,
        pool: Sequence[str],
        kind: str,
        now: Optional[float] = None,
        *,
        rng: Optional[random.Random] = None,
        care: bool = False,
    ) -> Optional[str]:
        """从台词池里抽一句，再说。池是空的就不说话，也不抽随机数。"""
        line = self._pick_line(pool, kind, now, rng=rng, care=care)
        return line if line is not None and self._say(line, kind, now, care=care) else None

    def _pick_line(
        self,
        pool: Sequence[str],
        kind: str,
        now: Optional[float] = None,
        *,
        rng: Optional[random.Random] = None,
        care: bool = False,
    ) -> Optional[str]:
        """从台词池里挑一句（只挑，不说；说出口由调用方决定）。

        只有一条时不抽随机数：直说。不然一句写死的台词也会消耗随机流，
        把之后随机的台词选择、爱心数、眨眼相位统统推移。
        """
        now = self._t(now)
        pool = tuple(pool)
        if not pool:
            return None
        picker = self._rng if rng is None else rng
        chosen = pool[0] if len(pool) == 1 else picker.choice(pool)
        if kind == KIND_AUTO:
            picked = self.policy.fresh(pool, chosen, now)
            if picked is None or not self.policy.allows(kind, now, care=care).allow:
                return None
            chosen = picked
        return chosen

    def _care_line(
        self,
        key: str,
        now: float,
        *,
        care: bool = False,
        kind: str = KIND_AUTO,
        **params: int,
    ) -> Optional[str]:
        """说一句关心你的话（resources/lines/shared.json 的 care 一节）。
        ``kind`` 默认算它自己想说的（占额度）；你是刚回来，那句话算 ``react``。"""
        pool = shared_lines(self._lang).care_lines(key)
        if not pool or not self.policy.allows(kind, now, care=care).allow:
            return None
        line = self._pick_line(pool, kind, now, rng=self._vrng, care=care)
        if line is None:
            return None
        text = line.format(**params) if params else line  # 数字填好再说，只说这一遍
        return text if self._say(text, kind, now, care=care, key=line) else None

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

    def speak_random(self, kind: str = KIND_REACT, now: Optional[float] = None) -> None:
        """随口说一句。此刻有心情的话，有四成概率说的是带情绪的那句。

        抽法的随机数消耗和以前一模一样；只是不连着说同一句（池里不止一句时）。
        ``kind`` 默认是对你动作的反应（摸头、过来）；菜单里的「说句话」传 user。
        """
        mood = self.mood.current(self._now)
        line: Optional[str] = None
        pool: Sequence[str] = self.lines
        if (
            mood != "calm"
            and self.MOOD_LINE_CHANCE > 0
            and self._rng.random() < self.MOOD_LINE_CHANCE
        ):
            line = self._pick_mood_line(mood)
            pool = self._mood_lines(mood)
        if line is None:
            if not self.lines:
                return
            line = self._rng.choice(self.lines)
        if len(pool) > 1 and line == self._last_spoken:
            line = pool[(pool.index(line) + 1) % len(pool)]
        self._say(line, kind, now)

    def _say_from(
        self, pool: Sequence[str], kind: str = KIND_USER, now: Optional[float] = None
    ) -> None:
        """从台词池里挑一句说。池是空的（角色没配这段台词）就不说话。

        只有一条时不抽随机数：直说。不然一句写死的台词也会消耗随机流，
        把之后随机的台词选择、爱心数、眨眼相位统统推移。
        """
        self._line(pool, kind, now)

    def call(self, kind: str = KIND_REACT, now: Optional[float] = None) -> None:
        """按当前角色叫一声；静音、免打扰时段是空操作。它自己想叫的那一声
        （``kind`` 传 auto）在专注模式和夜深之后也不叫。"""
        if self.muted:
            return
        now = self._now if now is None else now
        if self.policy.allows_sound(kind, now):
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
        eng = self.festivals
        if eng is not None:
            text = eng.collect_spring_good(now, self._lang)
            if text:  # 等 AI 的回话说完再补这一句
                self._follow(text, KIND_EVENT, now, delay=6.0)
                self._touch_progress()

    def remember(self, text: str, now: Optional[float] = None) -> List[str]:
        """从你刚对它说的一句话里记下几件事（名字、要做的事、偏好）。只存本地。
        记忆关着、或者提取过程出了任何问题，都安静地返回空列表，不影响对话。"""
        if not self._memory_enabled or not str(text or "").strip():
            return []
        now = self._t(now)
        try:
            added = self.memory.extract_and_add(str(text)[:500], now=now)
        except Exception:  # 记住一件事是锦上添花，不能因为它让对话出错
            log.warning("记忆提取失败，已忽略", exc_info=True)
            return []
        if added:
            self._touch_progress()
        return [item.content for item in added]

    def forget(self, memory_id: str) -> bool:
        """忘掉一件事。忘了之后不再提起，也不再告诉 AI。"""
        if self.memory.remove(memory_id):
            self._touch_progress()
            return True
        return False

    def forget_all(self) -> None:
        if self.memory.items:
            self.memory.clear()
            self._touch_progress()

    def memory_prompt(self) -> str:
        """给 AI 的提示词里带上它记得的事；没有记忆、或者记忆关着就是空串。"""
        if not self._memory_enabled:
            return ""
        return self.memory.prompt_context(self._lang)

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
        """主人状态的信号来了（behavior/signals.py）：深夜它会发困；你连续工作时
        进入专注模式，停下来时退出。返回心情有没有变。"""
        now = self._t(now)
        self._late_night = bool(getattr(context, "late_night", False))
        changed = self.mood.on_late_night(self._late_night, now)
        if changed:
            self._touch_progress()
        entered, left = self.policy.update_context(
            str(getattr(context, "state", "") or ""), now, auto=self._focus_enabled
        )
        if entered:
            self._enter_focus(now)
        elif left:
            self._leave_focus(now)
        return changed

    def _enter_focus(self, now: float) -> None:
        """进入专注模式（你连续工作，或者托盘上手动打开，或者番茄钟开始）：
        小憩中的它会醒过来，走到屏幕下角看书；剧情、闲话、随机叫都停。"""
        self._focus = True
        self._focus_read_until = 0.0
        self._settle_down(now)
        if self._bus is not None:
            self._bus.emit("pet.focus_changed", now, on=True)

    def _leave_focus(self, now: float, greet: bool = True) -> None:
        """退出专注模式。专注了十分钟以上的话，轻轻问候一句（十分钟内不重复）。
        ``greet=False``（设置里把专注模式关掉了）：什么都不说，只是不再看书。"""
        session = self.policy.focus_session_sec(now)
        self._focus = False
        self._wake_from_quiet(now)
        if self._bus is not None:
            self._bus.emit("pet.focus_changed", now, on=False)
        if not greet:
            return
        if session and self.policy.can_focus_greet(now, session):
            self.policy.note_focus_greet(now)  # 这一下过去了就过去了：说没说出口都不补
            self._care_line("focus_end", now)

    def set_focus_manual(self, enabled: Optional[bool], now: Optional[float] = None) -> bool:
        """托盘上手动开关专注模式：True 打开，False 这一次先不专注（等你停下手里
        的活，自动判断就恢复），None 交还给自动判断。返回现在是不是专注模式。"""
        now = self._t(now)
        was = self.policy.focus_mode
        self.policy.set_manual_focus(enabled, now)
        if self.policy.focus_mode and not was:
            self._enter_focus(now)
        elif was and not self.policy.focus_mode:
            self._leave_focus(now)
        return self.focus_mode

    def toggle_focus(self, now: Optional[float] = None) -> bool:
        """切换专注模式，返回切换之后的状态。"""
        return self.set_focus_manual(not self.focus_mode, now)

    def _quiet_mode(self) -> bool:
        """该安静下来的时候：专注模式，或者番茄钟正在计专注的那一段。"""
        return self._focus or self.pomodoro.working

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
        # 升级那句话：等摸头的那句说完了、它也闲下来了再说。
        # 专注里、免打扰时段先留着不说（不丢），等能说了再补上
        if (
            self._level_line is not None
            and now >= self._level_line[0]
            and self.state in ("idle", "walk")
            and not self._in_scene
            and self.policy.allows(KIND_EVENT, now).allow
        ):
            if self._say(self._level_line[1], KIND_EVENT, now):
                for _ in range(5):
                    self.hearts.append(Heart(BODY_SPOT[0], BODY_SPOT[1], self._rng))
            self._level_line = None
        # 夜里本来困着，被摸开心了：那份开心过去以后接着困
        if self._late_night and self.mood.current(now) == "calm" and self.mood.set("sleepy", now):
            self._touch_progress()
        self._followup_tick(now)
        self._reaction_tick(now)
        self._night_tick(now)
        self._pomodoro_tick(now)
        self._care_tick(now, idle_now)

    def _followup_tick(self, now: float) -> None:
        """等一句话说完再补上的那几句（年货、红包、「你不在的时候」）：到点了就说，
        走着路也说——不然它一溜达，摸完头那句红包要到十几秒后才冒出来。
        正被拎着、蹦着、睡着、放剧情的时候不说。说不了的（免打扰、专注里）就丢掉：
        都是顺手的小话，不值得攒着。"""
        if not self._followups or self._in_scene or self._exiting:
            return
        if self.state not in ("idle", "walk"):
            return
        due = [f for f in self._followups if f.at <= now]
        if not due:
            return
        item = min(due, key=lambda f: f.at)
        self._followups.remove(item)
        if item.care:
            self._care_line(item.text, now, kind=item.kind, **item.params)
        else:
            self._say(item.text, item.kind, now)

    def _reaction_tick(self, now: float) -> None:
        """节日小动效的后半截：第一下落地了、它还闲着，再蹦一下。
        中途你去摸它、拎它、让它睡觉，这一下就作废（隔了 REACTION_HOP_SEC 也作废）。"""
        if self._hops_left <= 0:
            return
        if now > self._hops_until:
            self._hops_left = 0
            return
        if (
            self.state != "idle"
            or self.jump_pending
            or self._in_scene
            or self._exiting
            or self.come_x is not None
            or self._entrance_target is not None
        ):
            return
        self._hops_left -= 1
        self.command("jump", now)

    def _night_tick(self, now: float) -> None:
        """凌晨两点以后它先睡（睡到早上七点，或者被你摸醒）；天亮了自己起来。"""
        if self._in_scene or self._exiting or self._entrance_target is not None:
            return
        sleeping = self.state == "sleep" and self._sleep_kind == "night"
        if not self.policy.should_sleep_early(now):
            if sleeping:
                self.set_state("idle", now=now)  # 天亮了自己起来
                self._woke_up()
                return
            # 还没到两点但已经夜深了：发呆的时候偶尔打个哈欠（只是画面，不说话）。
            # 专注里在角落看书，不打哈欠
            if (
                self.state == "idle"
                and self._overlay is None
                and self.come_x is None
                and not self._quiet_mode()
                and self.policy.is_past_bedtime(now)
                and now - self._last_yawn >= self.YAWN_EVERY_SEC
                and self._vrng.random() < self.YAWN_CHANCE
            ):
                self._last_yawn = now
                self._set_overlay("yawn", now + self.YAWN_SEC, now)
            return
        if sleeping or now < self._night_wake_until:
            return
        if self.state in ("idle", "walk") and self.come_x is None:
            self.set_state("sleep", kind="night", now=now, announce=False)

    def _care_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """隔一会儿看一次：夜深了要不要劝你睡，要不要提一句你说过的事。
        你不在电脑前（键鼠闲了很久）就什么都不说——对着空椅子说话没有意义。"""
        if now - self._bedtime_probe < self.BEDTIME_CARE_PROBE_SEC:
            return
        self._bedtime_probe = now
        if (
            self._in_scene
            or self._exiting
            or self._quiet_mode()
            or self.state not in ("idle", "walk")
        ):
            return  # 专注里（含番茄钟的专注阶段）什么都不说
        try:
            present = idle_now() < self._away_sec()
        except Exception:
            present = True
        if not present:
            return
        if self.policy.can_bedtime_care(now):
            if self._care_line("bedtime", now, care=True):
                self.policy.note_bedtime_care(now)
            return
        if (
            self._memory_enabled
            and self.memory.items
            and not self.policy.is_past_bedtime(now)
            and now - self._last_recall >= self.MEMORY_RECALL_COOLDOWN
            and self.policy.allows(KIND_AUTO, now).allow
        ):
            line = self.memory.pick_recall_line(now, self._lang)
            if line and self._say(line, KIND_AUTO, now):
                self._last_recall = now
                self._touch_progress()

    # ---------------------------------------------------------------- 番茄钟
    def start_pomodoro(self, now: Optional[float] = None) -> bool:
        """开始一个番茄钟（托盘、右键菜单）。已经在计时就不重复开始。"""
        now = self._t(now)
        if self.pomodoro.active or self._exiting:
            return False
        self._on_pomodoro(self.pomodoro.start(now), now)
        return True

    def stop_pomodoro(self, now: Optional[float] = None) -> bool:
        """中途停下：计时清零，没有任何惩罚，也不嘀咕。"""
        now = self._t(now)
        if not self.pomodoro.active:
            return False
        self._on_pomodoro(self.pomodoro.stop(), now)
        return True

    def toggle_pomodoro(self, now: Optional[float] = None) -> bool:
        """开始 / 停止，返回现在是不是在计时。"""
        if self.pomodoro.active:
            self.stop_pomodoro(now)
            return False
        return self.start_pomodoro(now)

    def _pomodoro_tick(self, now: float) -> None:
        event = self.pomodoro.tick(now)
        if event is not None:
            self._on_pomodoro(event, now)

    def _on_pomodoro(self, event: PomodoroEvent, now: float) -> None:
        kind = event.kind
        away = self.state == "sleep" and self._sleep_kind in ("away", "night")
        if kind == "started":
            self._settle_down(now)
        elif kind in ("work_done", "break_done"):
            if kind == "work_done":
                self.stats.record_pomodoro(now)
                self._touch_progress()
                self._set_overlay("stretch", now + 2.4)  # 休息时伸个懒腰
            self._wake_from_quiet(now)
        elif kind == "stopped":
            self._wake_from_quiet(now)
        line = event.line(self._lang)
        if line and not away and kind != "stopped":
            # 一个番茄钟结束只说这一句（你自己定的闹钟，免打扰时段也提醒）
            if self._overlay is not None and self._overlay[0] == "stretch":
                self._follow(line, KIND_TIMER, now, delay=0.9)
            else:
                self._say(line, KIND_TIMER, now)
        if self._bus is not None:
            self._bus.emit(
                "pet.pomodoro",
                now,
                kind=kind,
                remaining=int(self.pomodoro.remaining(now)),
                completed=self.pomodoro.completed_session,
            )

    # ---------------------------------------------------------------- 小动作 / 安静下来
    def _set_overlay(self, name: str, until: float, now: Optional[float] = None) -> None:
        """画面上盖一个小动作（点头、拥抱、打哈欠、伸懒腰）。只是画面：
        状态机不动，所以行为轨迹不受影响。闲逛着的时候先停下。"""
        now = self._t(now)
        if self.state == "walk" and self.come_x is None and not self._in_scene:
            self._switch("idle", now)
            self.state_until = until + 0.3
            self.frame_i = 0
        self._overlay = (name, until)

    def _settle_down(self, now: float) -> None:
        """该安静下来了：小憩中的它会醒过来，剧情和还没说的闲话都放下。"""
        self._cancel_scene()
        self._followups = [f for f in self._followups if f.kind == KIND_EVENT]
        if self.state == "sleep" and self._sleep_kind in ("nap", "night"):
            self.set_state("idle", now=now)
            self._woke_up()

    def _wake_from_quiet(self, now: float) -> None:
        """不用再安静了：把手里的书放下，回到平时的节奏。"""
        if self._overlay is not None and self._overlay[0] == "read":
            self._overlay = None
        if (
            not self._quiet_mode()
            and self.state in ("idle", "walk")
            and self.come_x is None
            and not self._in_scene
        ):
            self.set_state("idle", now=now)

    def _corner(self, bounds: Bounds) -> int:
        """离它最近的屏幕下角。"""
        left = bounds.left + self.FOCUS_CORNER_MARGIN
        right = bounds.right - self.FOCUS_CORNER_MARGIN
        return left if self.x - left <= right - self.x else right

    def _step_quiet(self, now: float, dt: float, bounds: Bounds) -> None:
        """专注的时候：走到屏幕下角，然后看书和张望轮着来。不走动、不小憩、不出声。"""
        target = self._corner(bounds)
        if abs(self.x - target) > 8:
            if self.state != "walk":
                self._switch("walk", now)
                self.frame_i = 0
            self.dir = 1 if target > self.x else -1
            self.flip = self.dir < 0
            self._step_x(dt)
            return
        if self.state == "walk":
            self._switch("idle", now)
            self.state_until = FOREVER
            self.frame_i = 0
            self.dir = 1 if target - bounds.left <= bounds.right - target else -1
            self.flip = self.dir < 0  # 到了角落，转过身面朝屏幕里
        reading = self._overlay is not None and self._overlay[0] == "read"
        if now >= self._focus_read_until:
            if reading:
                self._overlay = None
                self._focus_read_until = now + self._vrng.uniform(*self.FOCUS_LOOK_SEC)
            else:
                self._overlay = ("read", FOREVER)
                self._focus_read_until = now + self._vrng.uniform(*self.FOCUS_READ_SEC)

    def set_cursor_provider(
        self, provider: Optional[Callable[[], Optional[Tuple[int, int]]]]
    ) -> None:
        """告诉它怎么查鼠标在哪（只在主人回来的那一刻读一次，不记录轨迹）。"""
        self._cursor = provider

    def pause(self) -> None:
        """锁屏、合盖的时候：主循环停下来，它什么都不做。没放完的那段剧情先搁下
        （不算看过，回来以后重新讲）——回来的时候隔了这么久，接着放也对不上。"""
        self._paused = True
        self._cancel_scene()

    def resume(self, now: Optional[float] = None, away_sec: Optional[float] = None) -> None:
        """回来了：中间隔掉的时间不算，从这一拍接着来。

        ``away_sec`` 是「刚才不在多久」（锁屏、息屏了这么久）。暂停的时候主循环没在跑，
        它没机会自己发觉你走开；这里替它补记一笔，你一回来，迎接的那一下照常不丢。
        它本来就在等你回来（已经睡着或者记下了你走开的时刻）就不用补。"""
        now = self._t(now)
        self._paused = False
        self._cancel_scene()  # 隔了这么久，没放完的那段以后重新讲
        if away_sec is not None and self._away_since is None and away_sec >= self.RETURN_NOTICE_SEC:
            self._away_since = now - away_sec
        self._last = now
        self._last_companion_tick = now
        self._last_idle_probe = now
        self._bedtime_probe = now

    def _resync_clock(self, gap: float) -> None:
        """时针被拨回去了（改系统时间、跨时区）：所有「到某个时刻为止」的倒计时
        原样保留剩下的时长，免得它卡在发呆、剧情或者打呼噜里出不来。gap 是负数。"""
        shift = gap  # 负数：所有「到某个时刻为止」跟着时针一起往回挪，剩下的时长不变
        names = (
            "state_until",
            "blink_until",
            "crouch_at",
            "_jump_at",
            "_purr_stopping_until",
            "_purr_next_heart",
            "_purr_started",
            "_purr_last_end",
            "_scene_until",
            "_scene_edge_until",
            "_exit_until",
            "_exit_deadline",
            "_night_wake_until",
            "_last_yawn",
            "_bedtime_probe",
            "_last_recall",
            "_last_nap_end",
            "_last_call",
            "_last_idle_probe",
            "_last_companion_tick",
            "_focus_read_until",
            "_last_active",
            "_away_since",
            "state_changed_at",
            "last_landed_at",
        )
        for name in names:
            value = getattr(self, name, None)
            if isinstance(value, float) and value > 0.0:
                setattr(self, name, value + shift)
        if self._level_line is not None:
            self._level_line = (self._level_line[0] + shift, self._level_line[1])
        self._followups = [f.shifted(shift) for f in self._followups]
        if self._overlay is not None and self._overlay[1] != FOREVER:
            self._overlay = (self._overlay[0], self._overlay[1] + shift)
        self.policy.resync(shift)
        self.pomodoro.shift(shift)
        self._last = self._now
        self._bedtime_probe = self._now
        if self._bus is not None:
            self._bus.emit("pet.clock_shifted", self._now, seconds=round(gap, 1))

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
            line = self._rng.choice(self._local.sleep)
            self._say_auto(self._local.sleep, line, now)  # 额度用完了就安静地睡

    def start_walk(self, now: Optional[float] = None, announce: bool = True) -> None:
        """开始散步：沿当前方向走，到屏幕头自动折返。睡着会先醒。"""
        now = self._t(now)
        if self._exiting:
            return
        self._abort_scene()
        if self.state == "sleep" and announce:
            self._say(self._rng.choice(self._local.wake), KIND_REACT, now)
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
            if self._sleep_kind == "night":
                self._night_wake_until = now + self.NIGHT_WAKE_SEC  # 半小时内不再躺回去
            self._switch("idle", now)  # 静默唤醒，不再播台词
            self.state_until = now + 3
            self._woke_up()
        if action == "walk":
            self.start_walk(now, announce=announce)
        elif action == "sleep":
            self.set_state("sleep", kind="manual", now=now, announce=announce)
        elif action == "wake":
            self._woke_up()
            self._say(self._rng.choice(self._local.wake), KIND_REACT, now)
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
            self._come_purpose = "come"
            self.set_state("walk", now=now)
            self._say_from(self._local.come, KIND_REACT, now)

    # ---------------------------------------------------------------- 输入：摸 / 拎 / 长按
    def pet(self, x: float, y: float) -> None:
        """摸一下：爱心 + 一句话 + 叫一声。顺手记进羁绊、心情和陪伴统计。
        正在放剧情的话只冒爱心：故事不停，也不抢它的台词。"""
        now = self._now
        for _ in range(self._rng.randint(3, 5)):
            self.hearts.append(Heart(x, y, self._rng))
        if self.mood.on_pat(now):  # 摸一下，委屈立刻好
            self._touch_progress()
        self._record_pat(now)
        if self._in_scene:
            return
        self.speak_random(KIND_REACT, now)
        self.call(KIND_REACT, now)
        self._festival_pat(now)

    def _festival_pat(self, now: float) -> None:
        """过节的时候摸一下，顺手拆个红包、置办一样年货。说什么由节日表决定；
        等摸头那句说完再补上，两句不抢同一个气泡。"""
        eng = self.festivals
        if eng is None:
            return
        for text in (
            eng.open_red_packet(now, self._lang),
            eng.collect_spring_good(now, self._lang),
        ):
            if text:
                self._follow(text, KIND_EVENT, now)
                self._touch_progress()

    def festival_reaction(self, now: Optional[float] = None) -> bool:
        """过节的小动效（初五迎财神蹦两下之类）。每个节日一天只做一次，做过的机会
        不会丢：它正忙（睡着、被拎着、放剧情、专注里、免打扰时段）就先留着，下一回再补。
        返回这次有没有做。"""
        now = self._t(now)
        eng = self.festivals
        if eng is None or self._quiet_mode() or self.policy.is_quiet_hours(now):
            return False
        if (
            self.state not in ("idle", "walk")
            or self.jump_pending
            or self._in_scene
            or self._exiting
            or self.come_x is not None
            or self._entrance_target is not None
        ):
            return False
        reaction = eng.take_reaction(now)
        if not reaction:
            return False
        self._hops_left = 0
        if reaction == "hop":
            self._hops_left = 1  # 落地后再蹦一下
            self._hops_until = now + self.REACTION_HOP_SEC
            reaction = "jump"
        self.command(reaction, now)
        self._touch_progress()  # 「今天做过了」要落盘，不然重启以后又来一遍
        return True

    def festival_lines(self, now: Optional[float] = None) -> bool:
        """到点的节日话：跨年那一刻的「新年快乐」，和初一到初七每天一句拜年。
        一年（一天）只说一次，所以先确定此刻说得出囗，才去把它「取」走；
        专注里、免打扰时段、它睡着的时候先留着，下一回再说，不白白用掉。"""
        now = self._t(now)
        eng = self.festivals
        if eng is None or not self.policy.allows(KIND_EVENT, now).allow:
            return False
        if self.state in ("held", "fall", "purr", "sleep") or self._in_scene or self._exiting:
            return False
        text = eng.take_wish(now, self._lang) or eng.take_daily(now, self._lang)
        if not self._say(text, KIND_EVENT, now):
            return False
        self._touch_progress()  # 「今年（今天）说过了」要落盘，不然重启又说一遍
        return True

    def feed(self, food: str, now: Optional[float] = None) -> bool:
        """喂它一口年夜饭（鱼 / 汤圆 / 饺子）。说什么由节日表决定，不在饭点就什么都不做。
        算你对它做的事：不占额度；它在专注里看书，就不接这一口。"""
        now = self._t(now)
        eng = self.festivals
        if eng is None or not food or self._quiet_mode() or self._exiting:
            return False
        if self.state in ("held", "fall", "purr", "sleep") or self._in_scene:
            return False
        text = eng.feed_line(food, now, self._lang)
        if not text:
            return False
        for _ in range(4):
            self.hearts.append(Heart(BODY_SPOT[0], BODY_SPOT[1], self._rng))
        return self._say(text, KIND_REACT, now)

    def _follow(self, text: str, kind: str, now: float, delay: float = 3.2) -> None:
        """排一句等一下再补的话。前面还有几句没说，就往后顺延，不挤在一起。"""
        at = now + delay * (1 + len(self._followups))
        self._followups.append(_Follow(at, text, kind))

    def pat(self, local_x: float, local_y: float, now: Optional[float] = None) -> bool:
        """点一下。点在气泡区（local_y < BUBBLE_AREA）不算；睡着时会摸醒。
        正在放剧情的时候只冒爱心，故事接着放：手滑点到了，不该把故事点没了。
        想让剧情停下，开右键菜单、或者把它拎起来。"""
        now = self._t(now)
        if local_y < BUBBLE_AREA:
            return False
        if self._purring or self.state == "purr":
            self.stop_purr(now)
        self.pet(local_x, local_y)
        if self.state == "sleep":
            self._last_nap_end = now  # 摸醒后短时间内不再自己睡
            if self._sleep_kind == "night":
                self._night_wake_until = now + self.NIGHT_WAKE_SEC
            self.set_state("idle", now=now)
            self._woke_up()
            self._say(self._rng.choice(self._local.wake), KIND_REACT, now)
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

    def _cancel_scene(self) -> None:
        """这段先搁下，不算看过（以后还会排上）：要开始专注了，或者电脑睡了一觉回来。"""
        if not self._in_scene:
            return
        beat = self._scene_beat
        now = self._now
        self._scene_end(now, shelved=True)
        if beat is not None and self._bus is not None:
            self._bus.emit("pet.story_cancelled", now, beat=beat.id)

    def cancel_scene(self, now: Optional[float] = None) -> bool:
        """把正在放的那段先搁下：不算看过，以后还会排上。用在「不是你打断的」场合，
        比如节日模式被关掉了。返回有没有真的搁下一段。"""
        if not self._in_scene:
            return False
        self._t(now)
        self._cancel_scene()
        return True

    def _npc_call(self, method: str, *args):
        """配角的上场、说话、退场都交给表现层（sink 的可选方法）。老的表现层没有也不碍事。"""
        fn = getattr(self._sink, method, None)
        if fn is None:
            return None
        try:
            return fn(*args)
        except Exception:  # 表现层出的问题不该把剧情卡死
            log.warning("配角表演出错（%s）", method, exc_info=True)
            return None

    def _npc_enter(self, npc: str) -> None:
        if not npc or self._npc_on_stage == npc:
            return
        self._npc_exit()
        self._npc_on_stage = npc
        pos = self._npc_call("npc_enter", npc)
        if isinstance(pos, (int, float)):
            self.dir = 1 if pos >= self.x else -1
            self.flip = self.dir < 0  # 转过身，看着配角来的方向
        if self._bus is not None:
            self._bus.emit("pet.npc", self._now, npc=npc, on=True)

    def _npc_say(self, npc: str, text: str) -> None:
        if self._npc_on_stage != npc:
            self._npc_enter(npc)
        if text:
            self._npc_call("npc_say", npc, text)

    def _npc_exit(self, npc: str = "") -> None:
        if not self._npc_on_stage:
            return
        if npc and self._npc_on_stage != npc:
            return
        leaving, self._npc_on_stage = self._npc_on_stage, ""
        self._npc_call("npc_exit", leaving)
        if self._bus is not None:
            self._bus.emit("pet.npc", self._now, npc=leaving, on=False)

    def _scene_end(self, now: float, skipped: bool = False, shelved: bool = False) -> None:
        """这一段到此为止。放完了、或者被打断（``skipped``，算跳过）都记成看过、不会再放；
        ``shelved`` 是「先搁下」：不算看过，以后还会排上。"""
        beat, replay = self._scene_beat, self._scene_replay
        self._in_scene = False
        self._scene_walk_left = 0
        self._scene_edge = ""
        self._quiet_landing = False
        self._choice_pending = False
        self._scene_beat = None
        self._scene_replay = False
        if self.story is not None:
            if shelved:
                self.story.cancel()
            else:
                self.story.finish(now)
        self._npc_exit()
        self.set_state("idle", now=now)
        if self.story is not None and self.story.changed:
            self.story.changed = False
            self._touch_progress()
        if self._bus is not None and beat is not None:
            self._bus.emit(
                "pet.story_ended", now, beat=beat.id, replay=bool(replay), skipped=bool(skipped)
            )

    def _step_applies(self, step) -> bool:
        """这一步的条件（if_flag / if_not_flag）满足没有。回看的时候也按真实的标记走。"""
        flags = self.story.flags if self.story is not None else {}
        wanted = getattr(step, "if_flag", ())
        banned = getattr(step, "if_not_flag", ())
        if wanted and not any(flag in flags for flag in wanted):
            return False
        return not (banned and any(flag in flags for flag in banned))

    def _scene_next(self, now: float) -> None:
        """放下一步。条件不满足的步骤直接略过；放完了就收尾。
        一步至少停到台词说完：气泡显示一句要 1.6 ~ 3.4 秒。"""
        step = self.story.next_step()
        while step is not None and not self._step_applies(step):
            step = self.story.next_step()
        if step is None:
            self._scene_end(now)  # 放完了：算看过，不是被打断的
            return
        self._apply_scene_step(step, now)
        hold = step.hold
        if step.say:
            hold = max(hold, 0.16 * len(step.say) + 1.5)
        if step.do == "go_edge":
            hold = max(hold, self.SCENE_EDGE_MAX_SEC)  # 走到边就走下一步；走不到就等这么久
        if step.choices and not self._scene_replay:
            # 停下来等你选。等这么久没选，就当没问过，接着往下放
            self._choice_pending = True
            hold = self.CHOICE_WAIT_SEC
            if self._bus is not None and self._scene_beat is not None:
                self._bus.emit(
                    "pet.choices",
                    now,
                    beat=self._scene_beat.id,
                    options=[(c.id, c.label) for c in step.choices],
                    timeout=self.CHOICE_WAIT_SEC,
                )
        self._scene_until = now + hold

    def _apply_scene_step(self, step, now: float) -> None:
        kind = step.do
        npc = getattr(step, "npc", "") or "snail"
        if kind == "npc_enter":
            self._npc_enter(npc)
            self._switch("idle", now)
            self.frame_i = 0
        elif kind == "npc_exit":
            self._npc_exit(npc)
            self._switch("idle", now)
        elif kind in POSE_STEPS:
            self._switch("idle", now)  # 小动作只是画面层盖上去的姿势，状态还是站着
            self.frame_i = 0
            self._overlay = (kind, now + max(1.2, step.hold))
        elif kind == "go_edge":
            left = getattr(step, "edge", "right") == "left"
            self.dir = -1 if left else 1
            self.flip = left
            self._switch("walk", now)
            self.frame_i = 0
            self._scene_edge = "left" if left else "right"
            self._scene_edge_until = now + self.SCENE_EDGE_MAX_SEC
        elif kind in ("look_left", "look_right"):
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
        item = getattr(step, "give", "")
        if (
            item
            and self.story is not None
            and self.story.grant_item(item)
            and self._bus is not None
        ):
            self._bus.emit("pet.item_given", now, item=item)
        if step.say:
            # 剧情里的话算事件；回看是你自己点开的，想什么时候看都行
            speak_kind = KIND_USER if self._scene_replay else KIND_EVENT
            if getattr(step, "who", "pet") == "snail":
                self._npc_say(npc, step.say)
            else:
                self._say(step.say, speak_kind, now)

    def choose(self, choice_id: str, now: Optional[float] = None) -> bool:
        """你在剧情的选项里点了一个。记下这个选择，说一句对应的回应，接着往下放。
        没有在等选择、或者没有这个选项，就什么都不做。"""
        now = self._t(now)
        if not self._in_scene or not self._choice_pending or self.story is None:
            return False
        choice = self.story.choose(choice_id, now)
        if choice is None:
            return False
        self._choice_pending = False
        text = choice.reply
        said = self._say(text, KIND_USER, now) if text else False
        # 等这一句说完再往下走；说不出来（极少见）就站两秒
        hold = max(2.0, 0.16 * len(text) + 1.5) if said else 2.0
        self._scene_until = now + hold
        if self._bus is not None and self._scene_beat is not None:
            self._bus.emit(
                "pet.choice_made",
                now,
                beat=self._scene_beat.id,
                choice=choice.id,
                flag=choice.flag,
            )
        return True

    def skip_choice(self, now: Optional[float] = None) -> bool:
        """没选（选项摆到点了自己收起来了）：不勉强，接着往下放。"""
        if not self._choice_pending:
            return False
        self._choice_pending = False
        self._scene_until = self._t(now)
        return True

    @property
    def choice_pending(self) -> bool:
        """剧情正停在选项上等你点。"""
        return self._choice_pending

    def start_scene(self, beat: Beat, now: Optional[float] = None, replay: bool = False) -> bool:
        """开始放一段剧情。被拎着、在半空中、被摸着打呼噜的时候不开始；
        专注里也不开始（新放的）。回看是你自己点的，什么时候都行。"""
        now = self._t(now)
        if self.story is None or self._in_scene or self._exiting:
            return False
        if self.state in ("held", "fall", "purr"):
            return False
        if not replay and self._quiet_mode():
            return False
        self._jump_at = 0.0
        self._entrance_target = None
        self.come_x = None
        self._overlay = None
        self._in_scene = True
        self._scene_beat = beat
        self._scene_replay = bool(replay)
        self.story.begin(beat, replay)
        if self._bus is not None:
            self._bus.emit("pet.story_started", now, beat=beat.id, replay=bool(replay))
        self._scene_next(now)
        return True

    def story_due(self, moment: str, now: Optional[float] = None) -> Optional[Beat]:
        """此刻（startup / return / rest）有没有一段该放的剧情。没有就返回 None。
        专注里、免打扰时段不放（放了也没法出声）。"""
        now = self._t(now)
        if self.story is None or self._in_scene or self._exiting:
            return None
        if self.state in ("held", "fall", "purr", "sleep"):
            return None
        if self._quiet_mode() or self.policy.is_quiet_hours(now):
            return None
        eng = self.festivals
        active = tuple(ev.id for ev in eng.active(now)) if eng is not None else ()
        return self.story.due(
            moment,
            minutes=self.stats.seconds() / 60.0,
            days=days_since(self.adopted_at or "", now),
            active_festivals=active,
            now=now,
        )

    def story_note(self, flag: str, now: Optional[float] = None) -> None:
        """给剧情记一个里程碑（「主人离开又回来过」）。"""
        if self.story is not None and self.story.note(flag, self._t(now)):
            self._touch_progress()

    def replay_story(self, beat_id: str, now: Optional[float] = None) -> bool:
        """回看一段看过的剧情。只重放，不动进度。"""
        if self.story is None or self._in_scene or self._exiting:
            return False
        beat = self.story.find(beat_id)
        return beat is not None and self.start_scene(beat, now, replay=True)

    def _scene_to_edge(self, now: float, dt: float, bounds: Bounds) -> None:
        """go_edge：走到屏幕边（去接配角、送配角）。到了就走下一步。"""
        left = self._scene_edge == "left"
        reached = self.x <= bounds.left + 10 if left else self.x >= bounds.right - 10
        if reached:
            self._scene_edge = ""
            self._switch("idle", now)
            self.frame_i = 0
            self._scene_until = min(self._scene_until, now + 0.6)
        elif now >= self._scene_edge_until:
            self._scene_edge = ""  # 走了这么久还没到（半路被拖走了）：不干等，接着往下放
            self._switch("idle", now)
            self._scene_until = now
        else:
            self._move(dt, self.dir, self.WALK_SPEED)

    def _step_scene(self, now: float, dt: float, bounds: Bounds) -> None:
        """放剧情的时候，桌宠只做剧情里写的事（外加小跳的物理）。"""
        if self.state == "fall":
            self._fall(now, dt, bounds)
        elif self.state == "walk" and self._scene_edge:
            self._scene_to_edge(now, dt, bounds)
        elif self.state == "walk" and self._scene_walk_left > 0:
            self._scene_walk_left -= self._move(dt, self.dir, self.WALK_SPEED)
            if self._scene_walk_left <= 0:
                self._switch("idle", now)
        if self._choice_pending:
            if now >= self._scene_until:
                self.skip_choice(now)
        elif now >= self._scene_until and self.state != "fall":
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
            line = self._rng.choice(self._local.land)
            self._say(line, KIND_REACT, now)
            self.call(KIND_REACT, now)  # 摔得嗷嗷叫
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

    def step(
        self,
        now: float,
        bounds: Bounds,
        idle: IdleProbe = 0.0,
        cursor: Optional[object] = None,
    ) -> None:
        """推进一拍。now 是当前时间（time.time()），bounds 是屏幕可用范围。

        idle 是用户键鼠空闲秒数：可以传数值，也可以传一个返回数值的函数。
        传函数时只在需要判断的那一刻才调用它（问系统键鼠状态有成本），
        不传视为主人在场。

        cursor 是鼠标的位置（``(x, y)``，或者一个返回它的函数）：只在主人回来的
        那一刻读一次，用来决定走到鼠标旁边的哪里迎接。不传就在原地迎接。
        位置不保存，也不写进任何记录。

        暂停中（``pause`` 之后）什么都不做：主循环本来就不该跑，万一有人推了一拍也不动。
        """
        if self._paused:
            return
        self._sync_anim_rate()
        gap = now - self._last
        if gap < -self.CLOCK_BACK_SEC:
            self._resync_clock(gap)
        elif gap > self.SCENE_MAX_GAP_SEC:
            self._long_gap(now)
        dt = min(0.18, max(0.0, now - self._last))
        self._last = now
        self._now = now
        if cursor is not None:
            self._cursor = cursor if callable(cursor) else (lambda: cursor)
        rng = self._rng
        idle_now = (lambda: idle) if not callable(idle) else idle
        scale = self.mood.walk_speed_scale(now)
        night = self.policy.is_past_bedtime(now)
        if night and not self._quiet_mode():
            scale *= self.NIGHT_SPEED  # 夜深了，走路也放轻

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
                if (
                    not night
                    and not self._quiet_mode()
                    and self.policy.allows_sound(KIND_AUTO, now)
                ):
                    self._sink.call()  # 专注里、夜深了不叫（随机数照抽，免得推移别的随机)

        self._companion_tick(now, idle_now)
        if self._overlay is not None and now >= self._overlay[1]:
            self._overlay = None

        # 呼噜声只该在「被摸着」的时候响：状态被别的路径改走了，就把声音收掉
        if self._purring and self.state != "purr" and not self._in_scene:
            self._purring = False
            self._purr_last_end = now
            self._purr_sink(0.0)

        for h in self.hearts:
            h.tick(dt)
        self.hearts = [h for h in self.hearts if h.alpha() > 0]

    def _long_gap(self, now: float) -> None:
        """隔了很久才来一拍（电脑睡着了、主循环被卡住）：没放完的剧情先搁下，
        别的倒计时本来就有上限，到点自然过去。"""
        if self._in_scene:
            self._cancel_scene()

    def _owner_returned(self, now: float, bounds: Bounds) -> None:
        """你回来了。离开多久，就用多大的劲儿迎接：10 分钟内点个头；10 分钟到 1 小时
        说一句「你不在的时候」；1 小时以上跑到鼠标旁边比心；1 天以上给一个拥抱。
        只用「走了多久」这一个数字算，不记你去了哪儿、干了什么。"""
        away_start = self._away_since
        self._away_since = None
        if away_start is None or away_start > now:
            away_start = now
        away_sec = now - away_start
        self._last_active = now
        tier = classify_return(away_sec)
        key, params = return_summary_key(away_sec, away_start, now)
        self._return_summary = (key, params)
        if self._bus is not None:
            self._bus.emit("pet.owner_returned", now, away_sec=round(away_sec, 1), tier=tier)
        if not self._return_ritual:
            return
        if tier == "short":
            self._set_overlay("nod", now + self.NOD_SEC, now)
            return
        if key:
            self._followups.append(
                _Follow(now + self.RETURN_LINE_GAP, key, KIND_REACT, params, True)
            )
        if tier == "medium":
            return  # 刚才那句问候就够了，隔一句再补一句「你不在的时候」
        purpose = "return_hug" if tier == "day" else "return_hearts"
        if self._quiet_mode() or self._cursor is None:
            self._arrive_return(purpose, now)  # 专注里不走动：原地比心 / 拥抱
            return
        try:
            pos = self._cursor()
        except Exception:
            pos = None
        if not pos:
            self._arrive_return(purpose, now)
            return
        # 停在鼠标旁边一点，不压着指针；鼠标在别的屏幕上，就走到这一侧的屏幕边
        target = int(pos[0]) + (
            -self.RETURN_BESIDE_PX if pos[0] >= self.x else self.RETURN_BESIDE_PX
        )
        target = max(bounds.left + 14, min(bounds.right - 14, target))
        if abs(target - self.x) < 14:
            self._arrive_return(purpose, now)
            return
        self.come_x = target
        self._come_purpose = purpose
        self.set_state("walk", now=now)

    def _arrive_return(self, purpose: str, now: float) -> None:
        """迎接做到位：比心，或者张开手给一个拥抱。"""
        hug = purpose == "return_hug"
        for _ in range(8 if hug else 6):
            self.hearts.append(
                Heart(
                    BODY_SPOT[0] + self._vrng.uniform(-20, 20),
                    BODY_SPOT[1] + self._vrng.uniform(-8, 8),
                    self._vrng,
                )
            )
        self.set_state("idle", duration=self.HUG_SEC + 1.4 if hug else 1.6, now=now)
        if hug:
            self._overlay = ("hug", now + self.HUG_SEC)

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
        elif self._quiet_mode() and self.state in ("idle", "walk") and self.come_x is None:
            self._step_quiet(now, dt, bounds)  # 专注：走到屏幕下角，看书 / 张望
        elif self.state == "walk":
            if self.come_x is not None:  # 「过来」: 走向鼠标
                diff = self.come_x - self.x
                if abs(diff) < 14:
                    self.come_x = None
                    if self._come_purpose == "come":
                        for _ in range(4):
                            self.hearts.append(Heart(PAD + SW // 2, BUBBLE_AREA + 30, rng))
                        self.set_state("idle", duration=1.2, now=now)
                        self.speak_random(KIND_REACT, now)
                    else:
                        self._arrive_return(self._come_purpose, now)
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
            line = rng.choice(self._local.wake)
            self._say_auto(self._local.wake, line, now)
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
                if not self.muted and self.policy.allows_sound(KIND_REACT, now):
                    self._purr_sink(intensity)  # 免打扰时段：照样眯眼冒爱心，只是不出声
            elif now >= self._purr_stopping_until:
                self._end_purr(now)  # 松手了：慢慢停下来，回到发呆

        if self.state == "sleep" and self._sleep_kind == "away":
            # 主人离开睡下 → 一碰键鼠(空闲<2s)就惊醒打招呼
            if idle_now() < self.ACTIVE_SEC:
                self._last_nap_end = now  # 惊醒打招呼, 短时间内不再自己睡
                self.set_state("idle", now=now)
                self._woke_up()
                line = rng.choice(self._local.owner_back)
                self._say(line, KIND_REACT, now)
                self.call(KIND_REACT, now)
                if self.mood.on_owner_back(now):
                    self._touch_progress()
                self.story_note("first_return", now)
                self._owner_returned(now, bounds)
                if self._bus is not None:
                    self._bus.emit("pet.owner_back", now)
        elif (
            self.state in ("idle", "walk")
            and self._entrance_target is None  # 还在往里走：先走进来再说
            and (self._idle_sleep_sec > 0 or self._return_ritual)  # 关掉离开睡就只看「你走开了没」
            and now - self._last_idle_probe > 1.0
        ):
            self._last_idle_probe = now
            idle_val = idle_now()
            if self._idle_sleep_sec > 0 and idle_val >= self._idle_sleep_sec:
                # 主人长时间没动(键鼠空闲≥idle_sleep_sec) → 自己睡下等主人回来
                self._away_since = now - idle_val  # 记下你大概是什么时候走开的
                self.set_state("sleep", kind="away", now=now)
            elif idle_val < self.ACTIVE_SEC:
                # 你在动：刚才是走开过一会儿（没到睡着那一步），回来也迎一下
                if self._away_since is not None:
                    self._owner_returned(now, bounds)
                self._last_active = now
            elif (
                self._return_ritual
                and self._away_since is None
                and idle_val >= self.RETURN_NOTICE_SEC
            ):
                self._away_since = now - idle_val
