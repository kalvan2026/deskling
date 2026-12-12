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
心情（behavior/mood.py）、陪伴统计（behavior/stats.py）、性格（behavior/personality.py）、
它叼回来的收藏（behavior/collection.py）、哪几件配饰到了手（behavior/unlocks.py），
放剧情时也由它执行每一步（behavior/story.py）。
这些都不需要窗口，也都能从存档恢复。

它什么时候说话由回应策略说了算（behavior/respond.py）：你找它永远回应；
它自己想说的有每小时上限、一天不重复、免打扰和专注时闭嘴。主人连续工作时
进入专注模式——走到屏幕下角看书，不出声；番茄钟的专注阶段也是同样的安静。
"""

from __future__ import annotations

import logging
import random
import time
from datetime import date
from typing import Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple, Union

from deskling.behavior.achievements import BY_ID as ACHIEVEMENT_BY_ID
from deskling.behavior.achievements import Got as AchievementGot
from deskling.behavior.achievements import due as achievements_due
from deskling.behavior.anniversary import due as anniversary_due
from deskling.behavior.anniversary import greeting as anniversary_greeting_line
from deskling.behavior.bond import BondTracker, pace_days
from deskling.behavior.collection import Collection
from deskling.behavior.festivals import Fool, Riddle, garbled
from deskling.behavior.foods import EMPTY_FOODS, FoodBook
from deskling.behavior.lines import LineBook, active_time_tags, shared_lines
from deskling.behavior.memory import MemoryStore
from deskling.behavior.mood import MoodTracker, mood_lines_for, prompt_hint
from deskling.behavior.particles import Breath, Confetti, Heart
from deskling.behavior.personality import Personality
from deskling.behavior.pomodoro import PomodoroEvent, PomodoroTimer
from deskling.behavior.report import take_weekly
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
from deskling.behavior.signals import WorldSignals
from deskling.behavior.stats import CompanionStats, day_key, is_night_time
from deskling.behavior.story import POSE_STEPS, Beat, StoryPlayer, days_since
from deskling.behavior.unlocks import Wardrobe, is_unlocked, newly_granted
from deskling.characters import accessories as registry
from deskling.characters import get as get_character
from deskling.characters import registered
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
# 雪天呼白汽的落点（窗口坐标：嘴边，身上那个点往下偏右一点）
MOUTH_SPOT = (BODY_SPOT[0] + 7, BODY_SPOT[1] + 28)
BREATH_CHANCE = 0.12  # 雪天的每一拍这么大的可能呼出一口气（约一秒一口，边飘边散）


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


def _food_book(value: object) -> FoodBook:
    """平时吃的东西：给了食物表就用它，给了字典就照字典搭；没给就只认节日的那几样。"""
    if isinstance(value, FoodBook):
        return value
    if isinstance(value, Mapping):
        return FoodBook(value)
    return EMPTY_FOODS


def _outfit(value: object) -> Dict[str, str]:
    """主人挑的配饰（``{位置: 配饰 id}``）：只留对得上的。

    存档里带回来的条目，位置不是配饰登记的那个位置、配饰已经不认识、或者那件是
    节日专属的（本来就轮不到主人挑），都丢掉，不让一件画不出来的东西卡在那儿。
    """
    if not isinstance(value, Mapping):
        return {}
    kept: Dict[str, str] = {}
    for slot, accessory_id in value.items():
        item = registry.find(accessory_id)
        if item is not None and slot == item.slot and not item.festival_only:
            kept[item.slot] = item.id
    return kept


class _Riddle:
    """它正等你猜的一条灯谜：站着不动、侧着耳朵，到了点没猜就作罢。"""

    __slots__ = ("festival_id", "riddle", "until", "answered")

    def __init__(self, festival_id: str, riddle: Riddle, until: float) -> None:
        self.festival_id = festival_id
        self.riddle = riddle
        self.until = until  # 什么时候不等了；答过之后是「回应说完」的时刻
        self.answered = False


class PetSim:
    ANIM_MS = ANIM_MS  # 动画帧间隔
    SLEEP_MS = 150  # 睡觉时降帧(~6.7FPS), 呼吸动画反而更自然
    ACTIVE_SEC = 2.0  # 键鼠空闲低于该值, 视为「主人回来了」
    SPEEDS = {"walk": 1, "idle": 3, "sleep": 5, "held": 2, "fall": 1, "dance": 1, "purr": 2}
    # 步行速度必须与步幅同步（见 layout.py）: 4 × 8.4 / 0.84 = 40px/s, 否则滑步
    WALK_SPEED = 40.0  # 步行速度 px/s
    PAUSE_CHANCE = 0.004  # 随机命中概率(每帧): 70ms/帧 → 平均约 18 秒停一次
    GROOVE_CHANCE = 0.3  # 放着音乐的时候，停下脚步有多大概率跟着晃一小段
    GROOVE_SEC = 2.4  # 跟着音乐晃的一小段有多久
    IDLE_RANGE = (2.0, 5.0)  # 发呆时长(秒)
    NAP_COOLDOWN = 180.0  # 小憩冷却: 睡醒后多久内不再判睡(秒)

    # ---- 走累了停下来，做什么（行为选择器）----
    # 停步后的行为按这张表从上往下问：轮到哪档、条件点头了，才掷那一档「做不做」的
    # 骰子；谁都摇头就落到兜底（原地发呆，不掷骰子）。骰子的消费顺序和表序一致，
    # 也和从前 if/elif 串着的时候一致——轨迹逐拍不变。
    # 以前加一档就得往 elif 链里塞一段；现在添一行 (轮到它的条件, 概率, 做什么)。
    #   nap    冷却过了才轮到，概率随心情/剧情动态变
    #   groove 音乐放着才轮到
    # 兜底是原地发呆（``_rest_in_place``），不在表里。
    _PAUSE_BEHAVIORS: Tuple[
        Tuple[Callable[[PetSim, float], bool], Callable[[PetSim], float], str], ...
    ] = (
        (lambda s, now: now - s._last_nap_end > s.NAP_COOLDOWN, lambda s: s._nap_chance, "nap"),
        (lambda s, now: s._music_on(), lambda s: s.GROOVE_CHANCE, "groove"),
    )

    def _pick_pause_behavior(self, now: float, bounds: Bounds, rng) -> None:
        """停步后的行为选择：按 ``_PAUSE_BEHAVIORS`` 的优先级问一遍，第一个肯的算数；
        表里没人肯就原地发呆。骰子只在轮到的档位上掷（条件和从前一样短路），
        消费顺序不变，轨迹逐拍一致。"""
        for ready, chance, name in self._PAUSE_BEHAVIORS:
            if not ready(self, now):
                continue
            if rng.random() < chance(self):
                self._start_pause_behavior(name, now, bounds)
                return
        self._rest_in_place(now)

    def _start_pause_behavior(self, name: str, now: float, bounds: Bounds) -> None:
        if name == "nap":
            self._turn_in("nap", now, bounds)
        elif name == "groove":
            self.set_state("dance", duration=self.GROOVE_SEC, now=now)

    def _rest_in_place(self, now: float) -> None:
        self.set_state("idle", now=now)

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
    HEALTH_PROBE_SEC = 60.0  # 多久看一次健康提醒到没到点
    HEALTH_SIT_EVERY_SEC = 3600.0  # 久坐提醒隔多久说一次：一小时一次
    HEALTH_WATER_EVERY_SEC = 5400.0  # 喝水提醒隔多久说一次
    HEALTH_EYES_EVERY_SEC = 3600.0  # 护眼提醒隔多久说一次（20-20-20 的意思，一小时至多提醒一次）
    HEALTH_POSE_SEC = 2.4  # 提醒时那个小动作摆多久
    MEMORY_RECALL_COOLDOWN = 3 * 3600.0  # 两次提起你说过的事，至少隔这么久
    CLOCK_BACK_SEC = 5.0  # 时针往回跳了这么多：各个倒计时跟着挪
    SCENE_MAX_GAP_SEC = 300.0  # 隔了这么久才有下一拍（电脑睡着了）：没放完的剧情先搁下
    SCENE_EDGE_MAX_SEC = 30.0  # 「走到屏幕边」最多走这么久；走不到也接着往下放
    CHOICE_WAIT_SEC = 45.0  # 剧情里的选项等你这么久；不选就接着往下放
    YAWN_CHANCE = 0.2  # 夜深了发呆时，每一秒有这么大概率打个哈欠（有冷却）
    REACTION_HOP_SEC = 6.0  # 节日小动效的第二下最多等到什么时候

    # ---- 性格、收藏、投喂、灯谜 ----
    TRAIT_LINE_CHANCE = 0.3  # 脾气偏向明显的时候，随口说的话里这么多是那个脾气的
    STAGE_LINE_CHANCE = 0.25  # 眼熟之后，随口说的话里这么多是「到了这个阶段才会说的」
    REPORT_PROBE_SEC = 60.0  # 每周的小报：隔这么久看一次这周出没出
    PERSONALITY_TICK_SEC = 60.0  # 多久看一次「性格今天结算了没有」
    ACHIEVEMENT_TICK_SEC = 30.0  # 多久看一眼有没有新的小徽章（到手的话一次说一条）
    ANNIV_PROBE_SEC = 20.0  # 月纪念日：隔这么久看一眼今天办了没有（运行中跨到那天用的）
    FETCH_PROBE_SEC = 12.0  # 它发着呆的时候，隔这么久看一次「要不要叼个东西回来」
    FETCH_CHANCE = 0.05  # 每次看的时候有这么大的概率（活泼的它更大）
    FETCH_FIRST_BOOST = 3.0  # 头一件来得早一些：让你早点知道它会叼东西
    FETCH_WARMUP_SEC = 240.0  # 刚露面先不叼，等你坐下干一会儿活
    FETCH_SEC = 3.6  # 叼着东西给你看的工夫
    FETCH_QUIET_SEC = 30.0  # 刚说过话（招呼、关心、剧情）先不叼：让那句话落定
    FEED_SEC = 2.4  # 吃一口（或者摇摇头）的工夫
    FEED_MAX_A_DAY = 6  # 一天最多吃几口：没有饥饿值，吃多了只是该吃饭了
    SIGNAL_CHANCE = 0.35  # 它有事没告诉你：每次看的时候这么大概率往屏幕那边听一听
    SIGNAL_SEC = 3.2
    SIGNAL_A_DAY = 3  # 一天最多这么多次，隔开半小时以上
    SIGNAL_GAP_SEC = 1800.0

    # ---- 节日闲话（behavior/festivals.py 的 chatter）----
    CHATTER_PROBE_SEC = 5.0  # 有话没说完的那天，隔这么久看一次要不要说下一句
    CHATTER_SETTLE_SEC = 8.0  # 别的话刚说完先等一等：不抢话
    DOZE_DELAY_SEC = 6.0  # 最后一句说完，隔这么久打个哈欠、眯一觉
    DOZE_WAIT_SEC = 30.0  # 到点了手头还有个小动作，最多等它这么久
    BREATH_DELAY_SEC = 6.0  # 最后一句说完，隔这么久开始深呼吸（和打盹同一个间隔）
    # 深呼吸的节拍在 render/poses.py（方形呼吸：吸四拍、屏四拍、呼四拍、停四拍，
    # 16 帧一轮 16 秒）。这个状态下一帧放一秒，做四轮，约一分钟。
    BREATH_MS = 1000
    BREATH_ROUNDS = 4
    BREATH_SEC = BREATH_ROUNDS * 16.0  # 一分钟上下一口呼吸做完

    # ---- 愚人节的小玩笑（behavior/festivals.py 的 fools）----
    FOOL_PROBE_SEC = 5.0  # 有玩笑没开的那天，隔这么久看一次要不要开
    FOOL_WARMUP_SEC = 180.0  # 露面后先等这么久：一打开就乱码，真像出了毛病
    FOOL_CHANCE = 0.05  # 每次看的时候有这么大的概率
    FOOL_GAP_SEC = 900.0  # 两个玩笑之间至少隔这么久
    FOOL_SETTLE_SEC = 20.0  # 别的话刚说完先等一等：玩笑要挑空档开，比闲话等得久
    FOOL_GARBLE_SEC = 3.0  # 「乱码」装这么久
    FOOL_FLIP_SEC = 1.2  # 翻个面的工夫
    FOOL_LAUGH_DELAY_SEC = 2.6  # 交代完那句，隔这么久笑出声
    FOOL_HEARTS = 3  # 笑的时候冒几颗爱心
    # ---- 小窝（屏幕角落里的垫子，位置由窗口层每一拍报过来）----
    HOME_ARRIVE_PX = 14  # 离垫子中心这么近就算到了（和「过来」停步的判定一样）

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
        world: Optional[WorldSignals] = None,
        personality: Optional[object] = None,
        collection: Optional[object] = None,
        foods: Optional[object] = None,
        outfit: Optional[Mapping[str, str]] = None,
        wardrobe: Optional[object] = None,
        achievements: Optional[object] = None,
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
        self.breaths: List[Breath] = []  # 雪天呼出的白汽（weather.condition 是 snow 才有）
        self.confetti: List[Confetti] = []  # 撒花的一把彩纸（待办清空那一下才有）
        self._fullscreen = False  # 前台是全屏应用（窗口每拍取一次看门线程的答案）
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
        self.achievements: AchievementGot = _restore(AchievementGot, achievements)
        self._achievement_queue: List[Tuple[str, str]] = []  # 到手了、还没来得及说的徽章
        self._achievement_probe = self._last  # 上一回看成就是什么时候
        self.adopted_at: Optional[str] = None  # 领养时间（存档里的字符串），剧情按它算日子
        self._anniv_probe = self._last  # 上一回看月纪念日办了没有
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
        self._scene_prologue: List[str] = []  # 开讲之前要先补的那几句前情

        # ---- 灯谜：不是剧情，但同样「站着等你点」 ----
        self._riddle: Optional[_Riddle] = None
        self._signal_day = ""  # 它往屏幕那边听过一回的日子
        self._signal_count = 0
        self._signal_at = 0.0

        # ---- 回应策略、专注、番茄钟、记忆、节日 ----
        self.policy = ResponsePolicy(config=ResponseConfig.from_app(cfg))
        if isinstance(respond, ResponsePolicy):
            self.policy = respond
        elif isinstance(respond, dict):
            self.policy.load_dict(respond)
        self._focus_enabled = cfg.behavior.focus_mode
        self._flag_guard = cfg.behavior.flag_guard
        self._return_ritual = cfg.behavior.return_ritual
        self._memory_enabled = cfg.behavior.memory_enabled
        self._achievements_enabled = bool(getattr(cfg.behavior, "achievements_enabled", True))
        self._weekly_report = bool(getattr(cfg.behavior, "weekly_report", True))
        self.pomodoro = PomodoroTimer(cfg.pomodoro.work_min, cfg.pomodoro.break_min)
        self.memory: MemoryStore = (
            memory if isinstance(memory, MemoryStore) else MemoryStore.from_dict(memory)
        )
        self.festivals = festivals
        # 外面的事实（在放音乐、外面在下雨）：你亲手打开的集成放进来的，见 behavior/signals.py
        self.world: WorldSignals = world if isinstance(world, WorldSignals) else WorldSignals()

        # ---- 性格、收藏、平时吃的东西：同样能从存档恢复 ----
        self.personality: Personality = _restore(Personality, personality)
        self.collection: Collection = _restore(Collection, collection)
        self.foods: FoodBook = _food_book(foods)
        self._outfit: Dict[str, str] = _outfit(outfit)  # 主人挑的配饰 {位置: 配饰 id}
        self.wardrobe: Wardrobe = _restore(Wardrobe, wardrobe)  # 有过、此刻推不出来的那几件
        self._frng = random.Random(0xF37C4)  # 叼东西、投喂用：自己的流，不碰主随机流
        self._last_trait_line: Optional[str] = None
        self._last_stage_line: Optional[str] = None
        self._personality_probe = 0.0
        self._ready_at = self._last  # 从这一刻起算「什么时候可以叼东西回来」
        self._fetch_probe = 0.0
        self._fed_day = ""
        self._fed_count = 0
        self._vrng = random.Random(0x5EED)  # 只给「可有可无的新话」和小动作用，不碰主随机流
        self._last_spoken: Optional[str] = None
        self._spoken_at = self._last  # 上一次说话是什么时候（还没说过就是刚露面那会儿）
        self._focus = False
        self._focus_read_until = 0.0
        self._away_since: Optional[float] = None  # 主人是什么时候走开的
        self._last_active = self._last
        self._come_purpose = "come"  # come | return_hearts | return_hug | home
        self._followups: List[_Follow] = []
        # ---- 小窝 ----
        # 垫子上脚底中点的屏幕坐标；None = 没有小窝
        self._home: Optional[Tuple[int, int]] = None
        # 正走着回去睡的那一觉：(睡法, 躺下时说不说话)
        self._trip: Optional[Tuple[str, bool]] = None
        self._return_summary: Tuple[str, Dict[str, int]] = ("", {})
        self._overlay: Optional[Tuple[str, float]] = None  # 画面层的小动作（名字, 到期）
        self._night_wake_until = 0.0
        self._last_yawn = 0.0
        self._bedtime_probe = 0.0
        self._health_sitting = cfg.health.sitting
        self._health_water = cfg.health.water
        self._health_eyes = cfg.health.eyes
        self._health_since = self._last  # 三种提醒都从露面这一刻起算
        self._health_next: Dict[str, float] = {}  # 每种健康提醒下一次到点的时刻
        self._health_probe = 0.0
        self._last_recall = 0.0
        self._chatter_probe = 0.0
        self._report_probe = self._last  # 露面后先待一分钟，再想小报的事
        self._doze_at: Optional[float] = None  # 闲话说完要打的那个盹什么时候开始（None 是不用打）
        self._dozing = False  # 哈欠打过了，下回该躺下了
        self._doze_since = 0.0  # 最后一句闲话是什么时候说的：这之后你摸了它，这一觉就不睡了
        self._breath_at: Optional[float] = None  # 闲话说完要做的深呼吸什么时候开始（None 是不做）
        self._breath_until = 0.0  # 正在做：做到这一刻收工
        self._breath_since = 0.0  # 最后一句闲话是什么时候说的：这之后你摸了它，这一口就不做了
        self._hops_left = 0  # 节日小动效：第一下落地之后还要蹦几下
        self._hops_until = 0.0
        self._fool_probe = 0.0
        self._fool: Optional[Tuple[Fool, float, float]] = (
            None  # 正开着的玩笑：(哪一个, 从何时, 到何时)
        )
        self._fool_at = float("-inf")  # 上一个玩笑是什么时候开的
        self._cursor: Optional[Callable[[], Optional[Tuple[int, int]]]] = None
        self._paused = False
        self._settle_wardrobe()  # 老存档里条件早就满了的，补记成「有过」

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
    def outfit(self) -> Dict[str, str]:
        """主人给它挑的配饰，``{位置: 配饰 id}``（比如 ``{"head": "santa_hat"}``）。

        给的是一份拷贝，改它没用：要穿要摘走 ``wear`` / ``take_off``。这儿记的
        只是主人的意思，过节那几天同一个位置由节日说了算（画面按
        ``characters.accessories.dress`` 合）。换角色、换形态都不动它。
        """
        return dict(self._outfit)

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
    def overlay_until(self) -> Optional[float]:
        """此刻盖着的小动作到什么时候为止（画面层据此在快结束时把它收回原样）。
        只给画面看：行为不读它。没有小动作就是 None。"""
        if self._overlay is not None and self._overlay[1] > self._now:
            return self._overlay[1]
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
        self._flag_guard = cfg.behavior.flag_guard
        if not self._flag_guard and self._overlay is not None and self._overlay[0] == "guard":
            self._overlay = None  # 守旗的开关关了：旗当下收了，接着看书
        self._return_ritual = cfg.behavior.return_ritual
        self._memory_enabled = cfg.behavior.memory_enabled
        self._achievements_enabled = bool(getattr(cfg.behavior, "achievements_enabled", True))
        self._weekly_report = bool(getattr(cfg.behavior, "weekly_report", True))
        self._health_sitting = cfg.health.sitting
        self._health_water = cfg.health.water
        self._health_eyes = cfg.health.eyes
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
        self._spoken_at = self._now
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
        if self._holds_back():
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
        它的脾气偏向明显的时候，闲逛那几句偶尔换成那个脾气才会说的（见 ``_with_trait``）。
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
            line = self._with_stage(self._with_trait(self._rng.choice(self.lines)))
        if len(pool) > 1 and line in pool and line == self._last_spoken:
            line = pool[(pool.index(line) + 1) % len(pool)]
        self._say(line, kind, now)

    def _holds_back(self) -> bool:
        """安静的它：这句话咽回去了。脾气不明显的时候不抽随机数。"""
        back = self.personality.hold_back()
        return back > 0 and self._vrng.random() < back

    def _trait_pool(self) -> Tuple[str, ...]:
        """它这个脾气的人会多说的那几句：角色自己的，加所有角色共用的。"""
        traits = self.personality.traits()
        if not traits:
            return ()
        local, shared = self._local.personality, shared_lines(self._lang).personality
        out: List[str] = []
        for trait in traits:
            out.extend(local.get(trait, ()))
            out.extend(shared.get(trait, ()))
        return tuple(dict.fromkeys(out))

    def _with_trait(self, line: str) -> str:
        """闲逛的一句，偶尔换成带它脾气的（``TRAIT_LINE_CHANCE``）。心情台词不换：
        心情是此刻的事，脾气是处出来的。池里不足两句、或者偏得不明显，就原句照说。"""
        pool = self._trait_pool()
        if len(pool) < 2 or self._vrng.random() >= self.TRAIT_LINE_CHANCE:
            return line
        self._last_trait_line = self._another(pool, self._last_trait_line)
        return self._last_trait_line

    def _stage_pool(self) -> Tuple[str, ...]:
        """到了这个关系阶段才会多说的那几句（``resources/lines/shared.json`` 的 stages）。"""
        return shared_lines(self._lang).stage_lines(self.bond.level.level)

    def _with_stage(self, line: str) -> str:
        """闲逛的一句，偶尔换成这个关系阶段才会说的（``STAGE_LINE_CHANCE``）。
        刚认识（初遇）没有阶段话：原句照说，也不抽随机数。"""
        pool = self._stage_pool()
        if len(pool) < 2 or self._vrng.random() >= self.STAGE_LINE_CHANCE:
            return line
        self._last_stage_line = self._another(pool, self._last_stage_line)
        return self._last_stage_line

    def _another(self, pool: Sequence[str], last: Optional[str]) -> str:
        """从池里挑一句，尽量不连着说同一句。调用方已经抽过「换不换」的骰子。"""
        picked = self._vrng.choice(pool)
        if picked == last:
            picked = pool[(pool.index(picked) + 1) % len(pool)]
        return picked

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
        self._settle_wardrobe()  # 熟到某一级才有的配饰，这时候到手
        level = self.bond.level
        if level.level == self._bond_level.level:
            return
        rose = level.level > self._bond_level.level
        self._bond_level = level
        if not rose:  # 点数只会涨；真掉下去了（存档被手改）就安安静静的
            return
        self.bond.note_level(level.level, now)  # 小报要写「那一周你到了第几级」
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

    def forget_data(self, categories: Sequence[str]) -> None:
        """隐私中心里删掉了哪几类，内存里的那一份跟着清掉——不然下一次写盘又把它写回去。

        类别 id 和隐私中心的一样（bond / mood / stats / story / respond / memory / festivals /
        personality / collection）。不认识的、不归它管的（对话记录、日志、缓存）直接跳过。"""
        cats = {str(cat) for cat in categories}
        if cats & {"bond", "festivals"}:
            self._settle_wardrobe()  # 清掉之前先把到手了的记牢：相处记录没了，配饰还在
        if "bond" in cats:
            self.bond = BondTracker()
            self._bond_level = self.bond.level
        if "mood" in cats:
            self.mood = MoodTracker()
        if "stats" in cats:
            self.stats = CompanionStats()
        if "story" in cats and self.story is not None:
            self.cancel_scene()  # 正在放的那段先停下，以后从头讲
            self.story.load_progress(None)
        if "respond" in cats:
            self.policy.forget_spoken()
        if "memory" in cats:
            self.memory.clear()
        if "festivals" in cats and self.festivals is not None:
            self.festivals.load_dict({})
        if "personality" in cats:
            self.personality = Personality()
        if "collection" in cats:
            self.collection = Collection()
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

    def note_festival(self, festival_ids: Sequence[str], now: Optional[float] = None) -> bool:
        """陪它过了一个节（在档的那几个，节日表 ``active`` 给的 id）。过过的节只往上走：
        配饰靠它到手（``behavior/unlocks.py``）。返回有没有新记下的。"""
        now = self._t(now)
        eng = self.festivals
        changed = eng.visit(festival_ids) if eng is not None else False
        if self._settle_wardrobe():
            changed = True
        if changed:
            self._touch_progress()
        return changed

    def anniversary_greeting(self, now: Optional[float] = None) -> str:
        """今天是月纪念日（``behavior/anniversary.py``：领养日起每个月的同一天）的话，
        走进来第一句换成的那句。问了就算办过了，记号落进存档，同一天重启不再问出
        第二遍；不是纪念日返回空串，见面话照旧。爱心现在就冒：等它走进来，正好落在
        它跟前。"""
        now = self._t(now)
        if not self.adopted_at:
            return ""
        months = anniversary_due(self.adopted_at, now, self.stats.celebrated_months)
        if not months:
            return ""
        self._mark_anniversary(months)
        self._burst_hearts()
        return anniversary_greeting_line(months, self._lang)

    def _mark_anniversary(self, months: int) -> None:
        """这个月的仪式办过了：记进陪伴统计（办到第几个月），只增不减。"""
        if months > self.stats.celebrated_months:
            self.stats.celebrated_months = months
            self._touch_progress()

    def _burst_hearts(self, count: int = 4) -> None:
        """冒几颗爱心。月纪念日的仪式用这个；剧情里的 ``hearts`` 动作是另一处。"""
        for _ in range(count):
            self.hearts.append(
                Heart(
                    BODY_SPOT[0] + self._rng.uniform(-16, 16),
                    BODY_SPOT[1] + self._rng.uniform(-4, 4),
                    self._rng,
                )
            )

    def _settle_wardrobe(self) -> bool:
        """条件已经满了的配饰记成「有过」。之后相处记录被清掉，它们也不退回去。"""
        eng = self.festivals
        fresh = newly_granted(
            registry.wardrobe(),
            level=self.bond.level.level,
            firsts=self.bond.firsts,
            visited=eng.visited if eng is not None else (),
            seen=self.story.seen if self.story is not None else (),
            granted=self.wardrobe.granted,
        )
        changed = False
        for accessory_id in fresh:
            changed |= self.wardrobe.grant(accessory_id)
        if changed:
            self._touch_progress()
        return changed

    def owned_accessories(self) -> Tuple[str, ...]:
        """此刻挑得了的配饰 id，按登记的先后（节日专属的不算在内）。"""
        eng = self.festivals
        state = dict(
            level=self.bond.level.level,
            firsts=self.bond.firsts,
            visited=eng.visited if eng is not None else (),
            seen=self.story.seen if self.story is not None else (),
        )
        return tuple(
            item.id
            for item in registry.wardrobe()
            if is_unlocked(item, granted=self.wardrobe.granted, **state)
        )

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

    def _companion_tick(
        self,
        now: float,
        idle_now: Callable[[], float],
        bounds: Optional[Bounds] = None,
    ) -> None:
        """每秒一次：主人在电脑前就累加陪伴时间。只用空闲检测已有的那个数字。

        ``bounds`` 是它脚下那块屏：这里面要是自己睡了，得知道小窝在不在同一块屏上。"""
        if now - self._last_companion_tick < self.COMPANION_TICK_SEC:
            return
        # 隔了很久才来一次（电脑睡着了）：中间那段不算陪伴，最多补 5 秒
        dt = min(5.0, max(0.0, now - self._last_companion_tick))
        self._last_companion_tick = now
        active = idle_now() < self._away_sec()
        if self.bond.tick_accompany(dt, now, active):
            self._touch_progress()
            self._level_up_check(now)
        if self.stats.record_accompany(dt, now, active, night=is_night_time(now)):
            self._touch_progress()
        # 升级那句话：等摸头的那句说完了、它也闲下来了再说。
        # 专注里、免打扰时段先留着不说（不丢），等能说了再补上
        if (
            self._level_line is not None
            and now >= self._level_line[0]
            and self.state in ("idle", "walk")
            and not self._in_scene
            and self._riddle is None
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
        self._night_tick(now, bounds)
        self._pomodoro_tick(now)
        self._care_tick(now, idle_now)
        self._health_tick(now, idle_now)
        self._chatter_tick(now, idle_now, bounds)
        self._fool_tick(now, idle_now)
        self._fetch_tick(now, idle_now)
        self._report_tick(now, idle_now)
        self._personality_tick(now)
        self._achievement_tick(now)
        self._anniversary_tick(now)

    def _anniversary_tick(self, now: float) -> None:
        """月纪念日：运行中跨到那天用的。见面话那条路在 ``app.py``
        （``PetSim.anniversary_greeting``），两条路共用一份记号，谁先办了另一条就
        闭嘴。仪式很小：说一句「今天满几个月了」，冒几颗爱心，不占说话的额度。
        说的时候要它闲着、没在演剧情；这一刻免打扰或专注，先不办，过一会儿再看——
        到了睡觉的点也没说上，这个月就不算了，下个月照常（错过不补）。"""
        if now - self._anniv_probe < self.ANNIV_PROBE_SEC:
            return
        self._anniv_probe = now
        if not self.adopted_at:
            return
        months = anniversary_due(self.adopted_at, now, self.stats.celebrated_months)
        if not months:
            return
        if (
            self._overlay is not None
            or self.state not in ("idle", "walk")
            or self._in_scene
            or self._riddle is not None
            or not self.policy.allows(KIND_EVENT, now).allow
        ):
            return
        if not self._say(anniversary_greeting_line(months, self._lang), KIND_EVENT, now):
            return
        self._mark_anniversary(months)
        self._burst_hearts()

    def _personality_tick(self, now: float) -> None:
        """隔一会儿看一眼性格要不要结算：一天一次，跨过零点以后的第一回。"""
        if now - self._personality_probe < self.PERSONALITY_TICK_SEC:
            return
        self._personality_probe = now
        self.personality.pace = pace_days(self.bond.points)  # 处得越久，脾气越站得住
        if self.personality.settle(self.stats, now):
            self._touch_progress()

    def _achievement_tick(self, now: float) -> None:
        """隔一会儿看一眼有没有新的小徽章。判定用已经记下的数据；到手的先记下
        （记号落进存档，重启不会重复给），那句「得了个小徽章」等它闲下来说——
        和升级那句一样不丢，专注里、免打扰时段先攒着。一次说一个，攒了几条
        就隔一会儿说一条，不像报菜名。"""
        if now - self._achievement_probe < self.ACHIEVEMENT_TICK_SEC:
            return
        self._achievement_probe = now
        if self._achievements_enabled and not self._achievement_queue:
            try:
                due = achievements_due(
                    self.achievements,
                    stats=self.stats,
                    bond_level=self.bond.level.level,
                    trinkets=self.collection.count,
                    memories=(item.to_dict() for item in self.memory.items),
                    festival_state=self.festivals,
                    story_progress=self.story.progress() if self.story is not None else {},
                    adopted_at=self.adopted_at,
                    today=date.fromisoformat(day_key(now)),
                )
            except Exception:  # 成就是锦上添花，判定出了任何问题都不能影响主循环
                log.warning("成就判定失败，已忽略", exc_info=True)
                due = ()
            for aid, day in due:
                if self.achievements.add(aid, day):
                    self._achievement_queue.append(aid)
                    self._touch_progress()
        # 冒泡：正忙着就等下一拍。说什么在 i18n 词条里（ach_bubble 带徽章名字）
        while self._achievement_queue:
            aid = self._achievement_queue[0]
            badge = ACHIEVEMENT_BY_ID.get(aid)
            if badge is None:
                self._achievement_queue.pop(0)
                continue
            if self._in_scene or self._riddle is not None or self._exiting:
                return
            if self.state not in ("idle", "walk"):
                return
            if not self.policy.allows(KIND_EVENT, now).allow:
                return
            self._achievement_queue.pop(0)
            self._say(i18n.tr("ach_bubble", name=badge.name(self._lang)), KIND_EVENT, now)
            return  # 一拍说一条：隔一个判定周期再坐下一条

    def _followup_tick(self, now: float) -> None:
        """等一句话说完再补上的那几句（年货、红包、「你不在的时候」）：到点了就说，
        走着路也说——不然它一溜达，摸完头那句红包要到十几秒后才冒出来。
        正被拎着、蹦着、睡着、放剧情的时候不说。说不了的（免打扰、专注里）就丢掉：
        都是顺手的小话，不值得攒着。"""
        if not self._followups or self._in_scene or self._exiting or self._riddle is not None:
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
            or self._riddle is not None
            or self._exiting
            or self.come_x is not None
            or self._entrance_target is not None
        ):
            return
        self._hops_left -= 1
        self.command("jump", now)

    def _night_tick(self, now: float, bounds: Optional[Bounds] = None) -> None:
        """凌晨两点以后它先睡（睡到早上七点，或者被你摸醒）；天亮了自己起来。"""
        if (
            self._in_scene
            or self._riddle is not None
            or self._exiting
            or self._entrance_target is not None
        ):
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
            self._turn_in("night", now, bounds, announce=False)

    def _care_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """隔一会儿看一次：夜深了要不要劝你睡，要不要提一句你说过的事，要不要往屏幕
        那边听一听、叼个小东西回来。你不在电脑前（键鼠闲了很久）就什么都不做——
        对着空椅子说话没有意义，叼东西给谁看。"""
        if now - self._bedtime_probe < self.BEDTIME_CARE_PROBE_SEC:
            return
        self._bedtime_probe = now
        if (
            self._in_scene
            or self._riddle is not None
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
                return  # 刚提了一件事，这一回不再做别的
        self._signal_tick(now)

    def _signal_tick(self, now: float) -> None:
        """它有事没告诉你（上一章留了个尾巴）：隔一会儿就朝屏幕那边侧着耳朵听一听。
        不说话，只是画面；故事里那句揭底的话还没到，不能在这儿说漏。
        一天最多几回，回回隔着半小时以上。"""
        story = self.story
        if story is None or not story.signal_due(now):
            return
        today = day_key(now)
        if self._signal_day != today:
            self._signal_day, self._signal_count = today, 0
        if self._signal_count >= self.SIGNAL_A_DAY or now - self._signal_at < self.SIGNAL_GAP_SEC:
            return
        if self._vrng.random() >= self.SIGNAL_CHANCE:
            return
        self._signal_count += 1
        self._signal_at = now
        self._hops_left = 0
        self.dir, self.flip = -1, True
        self._set_overlay("listen", now + self.SIGNAL_SEC, now)

    def _health_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """健康提醒：久坐、喝水、护眼，三种全部默认关。到点的那个用一个小动作
        加一句话说（伸个懒腰、低头抿一口、望向远处），不用系统通知。免打扰时段、
        开会（含全屏）、专注、夜深里都不说；每种一小时至多一次（policy 那边还有
        一道冷却），也不占它自己想说话的额度。三种都关着的时候这一拍什么都不做。

        你不在电脑前就不提醒——对着空椅子说「坐好久了」没有意义。
        """
        if not (self._health_sitting or self._health_water or self._health_eyes):
            return
        if now - self._health_probe < self.HEALTH_PROBE_SEC:
            return
        self._health_probe = now
        if (
            self._in_scene
            or self._riddle is not None
            or self._exiting
            or self._quiet_mode()
            or self.state not in ("idle", "walk")
            or self.come_x is not None
        ):
            return
        try:
            present = idle_now() < self._away_sec()
        except Exception:
            present = True
        if not present:
            return
        due = (
            ("sitting", self._health_sitting, self.HEALTH_SIT_EVERY_SEC, "health_sit", "stretch"),
            ("water", self._health_water, self.HEALTH_WATER_EVERY_SEC, "health_water", "eat"),
            ("eyes", self._health_eyes, self.HEALTH_EYES_EVERY_SEC, "health_eyes", "listen"),
        )
        for key, on, every, line_key, pose in due:
            if not on or now < self._health_next.get(key, self._health_since + every):
                continue
            if not self.policy.can_health(key, now):
                continue  # 这一刻不合适：推迟到下一拍再看，不排下一次
            if not self._care_line(line_key, now, kind=KIND_EVENT):
                self._health_next[key] = now + every  # 台词今天都说过了：这一轮跳过，不空转
                continue
            self.policy.note_health(key, now)
            self._set_overlay(pose, now + self.HEALTH_POSE_SEC, now)
            self._health_next[key] = now + every
            return  # 这一拍至多提醒一种

    def _report_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """每周一张的小报（behavior/report.py）：这一周里头一回「它发着呆、你在电脑前」
        的时候拿出来，说一句、发一个事件，卡片由界面去画。一周只出一次；上一周没怎么
        见面就不出，也不提。关掉了就什么都不做。"""
        if not self._weekly_report or now - self._report_probe < self.REPORT_PROBE_SEC:
            return
        self._report_probe = now
        if not self._free_for_chatter(now):
            return
        try:
            present = idle_now() < self._away_sec()
        except Exception:
            present = True
        if not present:
            return
        report = take_weekly(self.stats, self.bond, self.personality, now)
        if report is None:
            return
        self._touch_progress()
        if self._bus is not None:
            self._bus.emit("pet.weekly_report", now, report=report)
        self._line(shared_lines(self._lang).report, KIND_EVENT, now, rng=self._vrng)

    def _chatter_tick(
        self,
        now: float,
        idle_now: Callable[[], float],
        bounds: Optional[Bounds] = None,
    ) -> None:
        """节日闲话（圆周率日它背数字）：那天它发着呆、你在电脑前，就隔一会儿说下一句。
        整组一天只说一遍，说到第几句记在节日引擎里，中途退出回来接着往下说。
        标了打盹的（节日表的 ``doze``），最后一句说完打个哈欠、眯一觉；标了深呼吸的
        （``breath``，525「我爱我」），说完闭着眼做一分钟深呼吸。和平时散着步打个盹一样，
        摸一下就停，到点自己收工。它不算「自己想说的话」，不占那份额度。
        不抽随机数：哪一句、隔多久都是定好的。"""
        eng = self.festivals
        if eng is None:
            return
        if self.state == "breathe":
            self._breath_step(now)  # 正在做深呼吸：只管到点收工
            return
        if self._breath_at is not None:
            self._breath_tick(now)
            return
        if self._doze_at is not None:
            self._doze_tick(now, bounds)
            return
        if now - self._chatter_probe < self.CHATTER_PROBE_SEC:
            return
        self._chatter_probe = now
        if (
            self._overlay is not None
            or not self._free_for_chatter(now)
            or now - self._spoken_at < self.CHATTER_SETTLE_SEC
        ):
            return
        try:
            present = idle_now() < self._away_sec()
        except Exception:
            present = True
        if not present:
            return  # 你不在电脑前，不对着空椅子背
        taken = eng.take_chatter(now, self._lang)
        if taken is None:
            return
        text, tail = taken
        self._say(text, KIND_EVENT, now)
        self._touch_progress()  # 说到第几句要落盘，不然重启又从头背
        if tail == "doze":
            self._doze_at = now + self.DOZE_DELAY_SEC
            self._doze_since = now
            self._dozing = False
        elif tail == "breath":
            self._breath_at = now + self.BREATH_DELAY_SEC
            self._breath_since = now

    @property
    def fool(self) -> Optional[Tuple[str, str, float, float]]:
        """正开着的玩笑：(id, 花样 garble / flip, 从何时, 到何时)。没在开是 None。
        只给画面看：翻个面画到哪儿了、「乱码」那句要不要留在头顶，都从这儿算。"""
        if self._fool is None or self._now >= self._fool[2]:
            return None
        return (self._fool[0].id, self._fool[0].act, self._fool[1], self._fool[2])

    def _fool_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """愚人节的小玩笑（节日表的 ``fools``）：那天它发着呆、你在电脑前，隔一会儿开一个，
        按节日表里的先后，两个之间至少隔 ``FOOL_GAP_SEC``。刚露面先等一阵：一打开就乱码，
        真像出了毛病。也挑空档：别的话刚说完、手头有小动作、闲话说完要打盹的时候都不开，
        专注里、免打扰时段、夜深了更不开。
        每个一年只开一回，一开就记账落盘：中途退出也不重来。随机数走 ``_vrng``。"""
        eng = self.festivals
        if eng is None:
            return
        fool = self._fool
        if fool is not None:
            if now >= fool[2]:
                self._fool = None
                self._fool_laugh(fool[0], now)
            return
        if now - self._fool_probe < self.FOOL_PROBE_SEC:
            return
        self._fool_probe = now
        pending = eng.fools_pending(now)
        if (
            not pending
            or self._doze_at is not None
            or self._breath_at is not None
            or self.state == "breathe"
            or now - self._ready_at < self.FOOL_WARMUP_SEC
            or now - self._fool_at < self.FOOL_GAP_SEC
            or self.state != "idle"
            or self._overlay is not None
            or now - self._spoken_at < self.FOOL_SETTLE_SEC
            or not self._free_for_chatter(now)
        ):
            return
        try:
            present = idle_now() < self._away_sec()
        except Exception:
            present = True
        if not present or self._vrng.random() >= self.FOOL_CHANCE:
            return
        picked = pending[0]  # 按节日表里的先后
        how_long = self.FOOL_GARBLE_SEC if picked.act == "garble" else self.FOOL_FLIP_SEC
        fool = (picked, now, now + how_long)
        eng.note_fool(now, fool[0].id)
        self._fool_at = now
        self._fool = fool
        self._hops_left = 0
        self._touch_progress()  # 开过了就记下：中途退出也不再开第二回
        log.info("愚人节的小玩笑：%s", fool[0].id)
        if self._bus is not None:
            self._bus.emit("pet.fool", now, fool=fool[0].id, act=fool[0].act)
        if fool[0].act == "garble":
            self._say(garbled(fool[0], self._lang, self._vrng), KIND_EVENT, now)
        else:
            self.state_until = fool[2] + 0.6  # 这一下工夫它不走开
            self._set_overlay("flip", fool[2], now)

    def _fool_laugh(self, fool: Fool, now: float) -> None:
        """玩笑开完：交代一句，隔一下笑出声（节日表的 ``laugh``，再冒几颗爱心）。
        交代不出口（你开始专注了）就悄悄算了：对不想被打扰的人笑不合时宜。"""
        if not self._say(fool.reveal(self._lang), KIND_EVENT, now):
            return
        eng = self.festivals
        laugh = eng.laugh_for(now, self._lang) if eng is not None else ""
        if laugh:
            self._follow(laugh, KIND_EVENT, now, delay=self.FOOL_LAUGH_DELAY_SEC)
        for _ in range(self.FOOL_HEARTS):
            self.hearts.append(Heart(BODY_SPOT[0], BODY_SPOT[1], self._vrng))
        if self.mood.set("happy", now):
            self._touch_progress()

    def _free_for_chatter(self, now: float) -> bool:
        """此刻说不说得了节日闲话、打不打得了那个盹：发着呆或散着步，没在忙别的，
        也不在你不愿被打扰的时候（专注里、免打扰时段、夜深了）。画面上的小动作
        （伸懒腰、侧耳听）不归这儿管，由调用的地方自己看。"""
        return (
            self.state in ("idle", "walk")
            and self.come_x is None
            and self._entrance_target is None
            and not self.jump_pending
            and self._hops_left == 0
            and not self._in_scene
            and self._riddle is None
            and not self._exiting
            and not self._followups
            and self._fool is None
            and not self._quiet_mode()
            and not self.policy.is_past_bedtime(now)
            and self.policy.allows(KIND_EVENT, now).allow
        )

    def _doze_tick(self, now: float, bounds: Optional[Bounds] = None) -> None:
        """闲话说完之后的那觉：先打个哈欠，哈欠打完还闲着就躺下。最后一句之后你摸了它、
        按着它、叫了它，或者它自己插了一句别的话，这一觉就不睡了；你开始专注、到了
        免打扰的钟点也一样。手头正好有个小动作（侧耳听、伸懒腰）就等它做完，等太久就算了。"""
        if self._spoken_at > self._doze_since or self._purr_started > self._doze_since:
            self._doze_at = None
            return
        if now < self._doze_at:
            return
        if not self._free_for_chatter(now):
            self._doze_at = None
            return
        overlay = self._overlay
        mid_yawn = self._dozing and overlay is not None and overlay[0] == "yawn"
        if overlay is not None and not mid_yawn:
            if now < self._doze_at + self.DOZE_WAIT_SEC:
                return  # 等这个小动作做完
            self._doze_at = None
            return
        if not self._dozing:
            self._dozing = True
            self._doze_at = now + self.YAWN_SEC
            self._set_overlay("yawn", now + self.YAWN_SEC, now)
            return
        self._doze_at = None
        self._dozing = False
        self._hops_left = 0
        self._turn_in("nap", now, bounds, announce=False)

    def _cancel_breath(self, now: float) -> None:
        """被打断了：挂着的深呼吸不做，正在做的这一口直接收——不接着做完。
        呼吸是陪着做的事，不是要打卡的功课，互动永远优先。"""
        self._breath_at = None
        if self.state == "breathe":
            self._breath_until = 0.0
            self.set_state("idle", now=now)

    def _breath_tick(self, now: float) -> None:
        """闲话说完之后的一分钟深呼吸（节日表的 ``breath``，525「我爱我」）：闭着眼，
        跟着方形呼吸的节拍慢慢鼓、慢慢收（帧在 ``render/poses.py``，一帧一秒）。
        最后一句之后你摸了它、它自己插了别的话，这一口就不做了；到点了手头有
        小动作，最多等 ``DOZE_WAIT_SEC``。做上了被打断（你摸它、拎起它、你离开）
        就直接收，不接着做：呼吸是陪着做的事，不是要打卡的功课。"""
        if self._spoken_at > self._breath_since or self._purr_started > self._breath_since:
            self._breath_at = None
            return
        if now < self._breath_at:
            return
        if not self._free_for_chatter(now):
            self._breath_at = None
            return
        if self._overlay is not None:
            if now < self._breath_at + self.DOZE_WAIT_SEC:
                return  # 等这个小动作做完
            self._breath_at = None
            return
        self._breath_at = None
        self.set_state("breathe", duration=self.BREATH_SEC, now=now)
        self._breath_until = now + self.BREATH_SEC

    def _breath_step(self, now: float) -> None:
        """正在呼吸：到点收工回发呆。中途状态被换走（你摸它、拎起它、主人离开），
        账清掉就好——不打断重连。"""
        if self.state != "breathe":
            self._breath_until = 0.0
            return
        if now >= self._breath_until:
            self._breath_until = 0.0
            self.set_state("idle", now=now)

    def _fetch_tick(self, now: float, idle_now: Callable[[], float]) -> None:
        """隔一会儿看一次：要不要叼个小东西回来给你。只在它发着呆、你也在的时候，
        一天最多一件，没叼过的优先；都齐了就不再叼。头一件来得快一些。
        随机数走自己的流，不碰主随机流。"""
        if now - self._fetch_probe < self.FETCH_PROBE_SEC:
            return
        self._fetch_probe = now
        if self.collection.full or now - self._ready_at < self.FETCH_WARMUP_SEC:
            return
        if (
            self.state != "idle"
            or self._overlay is not None
            or self.come_x is not None
            or self._entrance_target is not None
            or self.jump_pending
            or self._in_scene
            or self._riddle is not None
            or self._exiting
            or self._quiet_mode()
        ):
            return
        try:
            present = idle_now() < self._away_sec()
        except Exception:
            present = True
        if not present:
            return
        today = day_key(now)
        if any(stamp.startswith(today) for stamp in self.collection.items.values()):
            return  # 今天已经叼回来一件了
        if self._followups or now - self._spoken_at < self.FETCH_QUIET_SEC:
            return  # 刚说过话，或者还有一句等着说（招呼、关心）：不抢话
        chance = self.FETCH_CHANCE * self.personality.boost()
        if not self.collection.items:
            chance *= self.FETCH_FIRST_BOOST
        if self._frng.random() >= chance:
            return
        item = self.collection.pick(self._frng)
        if item is None:
            return
        self.collection.add(item.id, now)
        self._touch_progress()
        self._hops_left = 0
        self._set_overlay("fetch", now + self.FETCH_SEC, now)
        if self._bus is not None:
            self._bus.emit(
                "pet.item_found", now, item=item.id, emoji=item.emoji, label=item.name(self._lang)
            )
        self._line(shared_lines(self._lang).found, KIND_AUTO, now, rng=self._frng)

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
        """不用再安静了：把手里的书放下、把旗收了，回到平时的节奏。"""
        if self._overlay is not None and self._overlay[0] in ("read", "guard"):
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

    def _keeps_flag(self) -> bool:
        """专注时守不守旗：「同行」剧情里说好了替你看着时间（守旗那段看过了），
        设置里也没关。看过的片段没几段，每一拍问一次问得起。"""
        return self._flag_guard and self.story is not None and "ch5_watch" in self.story.seen

    def _step_quiet(self, now: float, dt: float, bounds: Bounds) -> None:
        """专注的时候：走到屏幕下角，然后守旗（剧情里说好的）或者看书，和张望轮着来。
        不走动、不小憩、不出声。"""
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
        guarding = self._keeps_flag()
        if not guarding and self._overlay is not None and self._overlay[0] == "guard":
            self._overlay = None  # 设置里刚把守旗关掉：把旗收了，接着看书
        holding = self._overlay is not None and self._overlay[0] == "guard"
        reading = self._overlay is not None and self._overlay[0] == "read"
        if now >= self._focus_read_until:
            if guarding:
                if holding:
                    self._overlay = None  # 抬头张望一会儿
                    self._focus_read_until = now + self._vrng.uniform(*self.FOCUS_LOOK_SEC)
                else:
                    self._overlay = ("guard", FOREVER)  # 回去守旗
                    self._focus_read_until = now + self._vrng.uniform(*self.FOCUS_READ_SEC)
            elif reading:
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
            "_ready_at",
            "_fetch_probe",
            "_chatter_probe",
            "_fool_probe",
            "_fool_at",
            "_report_probe",
            "_personality_probe",
            "_signal_at",
            "_spoken_at",
        )
        for name in names:
            value = getattr(self, name, None)
            if isinstance(value, float) and value > 0.0:
                setattr(self, name, value + shift)
        if self._riddle is not None and self._riddle.until != FOREVER:
            self._riddle.until += shift
        if self._level_line is not None:
            self._level_line = (self._level_line[0] + shift, self._level_line[1])
        self._followups = [f.shifted(shift) for f in self._followups]
        if self._fool is not None:
            self._fool = (self._fool[0], self._fool[1] + shift, self._fool[2] + shift)
        if self._overlay is not None and self._overlay[1] != FOREVER:
            self._overlay = (self._overlay[0], self._overlay[1] + shift)
        self.policy.resync(shift)
        self.pomodoro.shift(shift)
        self._last = self._now
        self._bedtime_probe = self._now
        self._health_probe = self._now
        self._health_since += shift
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
        self._leave_trip(now, night_wake=True)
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
        self._leave_trip(now)
        self.set_state("sleep", kind="manual", now=now)

    # ---------------------------------------------------------------- 小窝
    def set_home(self, spot: Optional[Tuple[int, int]]) -> None:
        """告诉它小窝在哪：垫子上脚底中点的屏幕坐标；``None`` 是此刻没有小窝
        （没开、收起来了、桌宠藏着、屏幕锁着）。窗口层每一拍报一次。

        位置只是此刻摆在那儿的一个点，不存盘、不进任何记录。正走着回去睡的时候
        小窝挪了，就接着走向新的位置；小窝没了，这一趟下一拍就不走了。"""
        if spot == self._home:
            return
        self._home = spot
        if self._trip is not None and self._come_purpose == "home":
            self.come_x = None if spot is None else spot[0]

    @property
    def going_home(self) -> bool:
        """它正走回小窝去睡（还没有躺下）。"""
        return self._trip is not None

    def _home_reachable(self, bounds: Bounds, home: Tuple[int, int]) -> bool:
        """小窝是不是在它脚下这一块屏上。它不过屏：小窝在别的屏上就原地睡。"""
        return bounds.left <= home[0] <= bounds.right and home[1] == bounds.bottom + 1

    def _turn_in(
        self,
        kind: str,
        now: Optional[float],
        bounds: Optional[Bounds],
        announce: bool = True,
    ) -> None:
        """它自己要睡了：发呆睡去、夜深了、等你回来、闲话说完的那个盹，都从这里躺下。

        没有小窝就原地睡，和以前一模一样。有小窝、而且就在脚下这块屏上：先走回去，
        到了垫子上再躺下——这一觉睡多久、睡前说不说话都留到躺下那一刻再定，
        走的这一路不抽随机数。专注里不走动、小窝在别的屏上、或者它已经站在垫子上：
        都是原地睡。"""
        home = self._home
        if (
            home is None
            or self._quiet_mode()
            or bounds is None
            or not self._home_reachable(bounds, home)
            or abs(home[0] - self.x) < self.HOME_ARRIVE_PX
        ):
            self.set_state("sleep", kind=kind, now=now, announce=announce)
            return
        self._trip = (kind, announce)
        self.come_x = home[0]
        self._come_purpose = "home"
        if self.state != "walk":
            self.set_state("walk", now=now)

    def _arrive_home(self, now: float, bounds: Bounds) -> None:
        """到了垫子上：转身面朝屋里，躺下。"""
        trip, self._trip = self._trip, None
        if trip is None:
            return
        self.dir = 1 if self.x * 2 < bounds.left + bounds.right else -1
        self.set_state("sleep", kind=trip[0], now=now, announce=trip[1])

    def _leave_trip(self, now: float, nap_cooldown: bool = False, night_wake: bool = False) -> None:
        """这一趟不走了，它接着在附近散步：小窝没了、专注开始了、你叫它走开、
        把它拎起来、喂它吃的……``nap_cooldown``：这一觉算是被你打断的，短时间内不再
        自己睡（和摸醒睡着的它一样）；``night_wake``：夜里那一觉，这么久之内不再躺回去。"""
        trip, self._trip = self._trip, None
        if trip is None:
            return
        if self._come_purpose == "home":
            self.come_x = None
        if nap_cooldown:
            self._last_nap_end = now
        if night_wake and trip[0] == "night":
            self._night_wake_until = now + self.NIGHT_WAKE_SEC

    def _trip_alive(self, now: float, bounds: Bounds) -> bool:
        """还该不该接着往小窝走。不该了就地把这一趟收掉（只收这一趟：别的都不动）。"""
        if self._trip is None:
            return False
        home = self._home
        if (
            home is not None
            and self.state == "walk"
            and self.come_x is not None
            and self._come_purpose == "home"
            and not self._quiet_mode()
            and self._home_reachable(bounds, home)
        ):
            return True
        self._leave_trip(now)
        return False

    def _wake_waiting(self, now: float, bounds: Bounds, rng) -> None:
        """等你回来那一觉醒了：说一句、叫一声，再按你离开了多久迎上去。"""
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

    def celebrate(self) -> None:
        """为你高兴一下：冒一串爱心，不说话、不凑过来、不打断正在做的事。
        你提交了一次代码，它就这样恭喜你（Git 同伴递来的那一刻）。"""
        for _ in range(7):
            self.hearts.append(
                Heart(
                    PAD + SW // 2 + self._rng.uniform(-20, 20),
                    BUBBLE_AREA + 26,
                    self._rng,
                )
            )

    def on_new_track(self, now: Optional[float] = None) -> None:
        """一首没听过的歌响起来了（音乐伴侣递来的那一刻）：说一句。
        正忙着（专注、剧情、深夜）就不出声；歌名它自己知道就好，不带出来。"""
        now = self._t(now)
        if not self._free_for_chatter(now):
            return
        self._line(shared_lines(self._lang).music, KIND_EVENT, now, rng=self._vrng)

    def on_temperature_drop(self, now: Optional[float] = None) -> None:
        """外面忽然冷下来了（天气伴侣递来的那一刻）：说一句「添衣裳」。
        正忙着（专注、剧情、深夜）就不出声；睡着了更不出声。只说添衣裳，
        报温度就不必了——你自己会看天气预报。"""
        now = self._t(now)
        if not self._free_for_chatter(now):
            return
        self._line(shared_lines(self._lang).weather, KIND_EVENT, now, rng=self._vrng)

    def on_meeting_soon(self, now: Optional[float] = None) -> None:
        """快开会了（日历伴侣递来的那一刻，会前五分钟）：说一句，落地后再蹦一下，
        像是拍了拍你。正忙着（专注、剧情、深夜）就不出声也不蹦；会议不散它不催，
        就在会前说这一句。"""
        now = self._t(now)
        if not self._free_for_chatter(now):
            return
        if self.state == "idle" and not self.jump_pending and not self._in_scene:
            self._hops_left = 1  # 后半截由 _hop_tick 接：落地了、还闲着，再蹦那一下
            self._hops_until = now + self.REACTION_HOP_SEC
        self._line(shared_lines(self._lang).calendar, KIND_EVENT, now, rng=self._vrng)

    def on_tasks_clear(self, now: Optional[float] = None) -> None:
        """待办清空了（任务伴侣递来的那一刻）：撒一把彩纸，不忙的话再说一句。
        彩纸不用挑时候——高兴是它自己的事，不打断你也不占你的注意力；
        话就只在闲着的时候说。划掉其中一件的庆祝是冒一串爱心（celebrate）。"""
        now = self._t(now)
        for _ in range(26):
            self.confetti.append(
                Confetti(
                    PAD + SW // 2 + self._rng.uniform(-24, 24),
                    BUBBLE_AREA + 30,
                    self._rng,
                )
            )
        if not self._free_for_chatter(now):
            return
        self._line(shared_lines(self._lang).tasks, KIND_EVENT, now, rng=self._vrng)

    def on_clipboard(self, kind: str = "text", now: Optional[float] = None) -> None:
        """你复制了个新东西（剪贴板伙伴递来的那一刻，只带类型不带内容）：好奇地说一句。
        正忙着（专注、剧情、深夜）就不出声。是什么它不说，我们也不问——按类型
        说一句通用的话就够了。递进来之前那边已经限好了频率，这边不多嘴。"""
        now = self._t(now)
        if not self._free_for_chatter(now):
            return
        self._line(
            shared_lines(self._lang).clipboard_lines(str(kind or "text")),
            KIND_EVENT,
            now,
            rng=self._vrng,
        )

    def _music_on(self) -> bool:
        """你此刻在不在放音乐（音乐伴侣放进外面事实里的，见 behavior/signals.py）。"""
        return bool(self.world.get("music.playing"))

    def set_fullscreen(self, on: bool) -> None:
        """前台是/不是全屏应用（ui/fullscreen_watch 的看门线程算好的答案，窗口
        每拍替你取一下）。只开会免打扰这一件事，别的什么都不改。"""
        self._fullscreen = bool(on)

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
        if action != "walk":
            # 你叫了它：走回小窝的那一趟不走了（散步那条在 start_walk 里自己收）
            self._leave_trip(now, night_wake=action != "sleep")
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
            self.celebrate()
        elif action == "come":
            self.come_x = cursor_x
            self._come_purpose = "come"
            self.set_state("walk", now=now)
            self._say_from(self._local.come, KIND_REACT, now)

    # ---------------------------------------------------------------- 输入：摸 / 拎 / 长按
    def pet(self, x: float, y: float, *, speak: bool = True) -> None:
        """摸一下：爱心 + 一句话 + 叫一声。顺手记进羁绊、心情和陪伴统计。
        正在放剧情的话只冒爱心：故事不停，也不抢它的台词。
        ``speak`` 是 False 就只冒爱心和叫一声、不说那一句（摸醒它的时候，
        醒来那句要顶上，别让摸头那句白说一遍被盖掉）。"""
        now = self._now
        for _ in range(self._rng.randint(3, 5)):
            self.hearts.append(Heart(x, y, self._rng))
        self._cancel_breath(now)  # 摸它一下：呼吸先停下，互动优先
        if self.mood.on_pat(now):  # 摸一下，委屈立刻好
            self._touch_progress()
        self._record_pat(now)
        if self._in_scene or self._riddle is not None:
            return  # 等你猜灯谜的时候也是：只冒爱心，谜面还留在气泡里
        if speak:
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
        if (
            self.state in ("held", "fall", "purr", "sleep")
            or self._in_scene
            or self._riddle is not None
            or self._exiting
        ):
            return False
        text = eng.take_wish(now, self._lang) or eng.take_daily(now, self._lang)
        if not self._say(text, KIND_EVENT, now):
            return False
        self._touch_progress()  # 「今年（今天）说过了」要落盘，不然重启又说一遍
        return True

    def _free_to_eat(self) -> bool:
        """此刻接不接吃的。睡着、被拎着、蹦着跳着、被摸着打呼噜、放着剧情、等你猜灯谜，
        都不接；专注里在一旁看书，也不接。"""
        return not (
            self._quiet_mode()
            or self._exiting
            or self._riddle is not None
            or self._in_scene
            or self.state in ("held", "fall", "purr", "sleep", "dance")
        )

    def can_feed(self, now: Optional[float] = None) -> bool:
        """此刻喂它一口，它吃得下吗：菜单上的投喂项亮不亮。"""
        now = self._t(now)
        return self._free_to_eat() and self._fed_today(now) < self.FEED_MAX_A_DAY

    def _fed_today(self, now: float) -> int:
        """今天已经吃了几口（不存盘：重启以后从头数）。"""
        today = day_key(now)
        if self._fed_day != today:
            self._fed_day, self._fed_count = today, 0
        return self._fed_count

    def _feed_lines(self, taste: str, trait: str = "") -> Tuple[str, ...]:
        """这一口它说的话：角色自己的，加所有角色共用的。``taste`` 是这一口的口味
        （love / ok / no / full）。``trait`` 是把口味改了的那种脾气（傲娇 / 直率）——
        这种时候先说专门给这种脾气的话（``feed`` 一节里以脾气命名的栏目），没写就按口味说。"""
        local, shared = self._local.feed, shared_lines(self._lang).feed
        out: List[str] = []
        if trait:
            out.extend(local.get(trait, ()))
            out.extend(shared.get(trait, ()))
        if not out:
            out.extend(local.get(taste, ()))
            out.extend(shared.get(taste, ()))
        return tuple(dict.fromkeys(out))

    def feed(self, food: str, now: Optional[float] = None) -> bool:
        """喂它一口。过年那几样（鱼、汤圆、饺子）吃什么由节日表决定；平时看食物表
        （foods.json）：爱吃的冒一堆爱心，不爱的摇摇头。食物表上写「还行」的那几样，
        看它最近的脾气（``Personality.taste``）。算你对它做的事：不占额度。
        它睡着、被拎着、放着剧情、等你猜灯谜、专注里看书，就不接这一口。
        吃够了一天的份会摇头告诉你。返回它有没有理这一口（理了不一定说话：免打扰时段
        只冒爱心）。"""
        now = self._t(now)
        if not food or not self._free_to_eat():
            return False
        self._leave_trip(now)  # 吃的这一口要停下来吃，不接着往小窝走
        eng = self.festivals
        dinner = eng.feed_line(food, now, self._lang) if eng is not None else None
        if dinner is not None:
            return self._eat("love", dinner, 4, now)
        item = self.foods.find(self.character_id, food)
        if item is None:
            return False  # 不在它的菜单上
        taste, trait = self.personality.taste(item.like)
        if self._fed_today(now) >= self.FEED_MAX_A_DAY:
            return self._nibble(now)  # 今天吃不下了：摇摇头，不记
        return self._eat(taste, None, {"love": 5, "ok": 3, "no": 0}[taste], now, trait)

    def _eat(
        self, taste: str, text: Optional[str], hearts: int, now: float, trait: str = ""
    ) -> bool:
        """吃一口（``taste`` 是 love / ok / no）：记一笔，说一句这个口味的话。
        咬了一口才发现不爱吃的也算一口，只是不记羁绊——它没骗你。
        ``trait``：这一口的口味是脾气改出来的（见 ``_feed_lines``）。"""
        self._fed_today(now)
        self._fed_count += 1
        self._hops_left = 0
        self._set_overlay("shake" if taste == "no" else "eat", now + self.FEED_SEC, now)
        for _ in range(hearts):
            self.hearts.append(Heart(BODY_SPOT[0], BODY_SPOT[1], self._rng))
        if taste != "no":
            self.bond.award("feed", now)
            self._level_up_check(now)
        self.stats.record_feed(now)
        self._touch_progress()
        line = text or self._pick_line(
            self._feed_lines(taste, trait), KIND_REACT, now, rng=self._frng
        )
        if line is not None:
            self._say(line, KIND_REACT, now)  # 免打扰时段吃不说话，爱心照冒
        return True

    def _nibble(self, now: float) -> bool:
        """今天吃不下了：摇摇头告诉你。不记。"""
        self._hops_left = 0
        self._set_overlay("shake", now + self.FEED_SEC, now)
        line = self._pick_line(self._feed_lines("full"), KIND_REACT, now, rng=self._frng)
        self._say(line, KIND_REACT, now)  # 没词可说也摇过头了
        return True

    def _follow(self, text: str, kind: str, now: float, delay: float = 3.2) -> None:
        """排一句等一下再补的话。前面还有几句没说，就往后顺延，不挤在一起。"""
        at = now + delay * (1 + len(self._followups))
        self._followups.append(_Follow(at, text, kind))

    def pat(self, local_x: float, local_y: float, now: Optional[float] = None) -> bool:
        """点一下。点在气泡区（local_y < BUBBLE_AREA）不算；睡着时会摸醒——
        醒来那句顶替摸头那句，一句就是一句，气泡上不会一闪而过换两个字。
        正在放剧情的时候只冒爱心，故事接着放：手滑点到了，不该把故事点没了。
        想让剧情停下，开右键菜单、或者把它拎起来。"""
        now = self._t(now)
        if local_y < BUBBLE_AREA:
            return False
        if self._purring or self.state == "purr":
            self.stop_purr(now)
        self._leave_trip(now, nap_cooldown=True, night_wake=True)  # 还没走到就被摸了：这一觉不睡了
        woke = self.state == "sleep"  # 先记下要不要摸醒：pet 里不说被盖住的那句
        self.pet(local_x, local_y, speak=not woke)
        if woke:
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
        self._cancel_breath(self._t(now))  # 按住摸：呼吸先停下
        self._jump_at = 0.0
        self._leave_trip(now, nap_cooldown=True)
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
        self._leave_trip(now)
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
        self._trip = None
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
        """主人来搭话了（比如点了右键菜单）。正在放的剧情就此打住，算跳过；
        等你猜的灯谜也收起来。"""
        now = self._t(now)
        if self._in_scene:
            self._scene_end(now, skipped=True)
            return True
        return self._riddle_end(now)

    def _abort_scene(self) -> None:
        """正在放的剧情被主人的动作打断了：算跳过（跳过之后不再放，但可以回看）。
        灯谜也一样收起来。"""
        if self._in_scene:
            self._scene_end(self._now, skipped=True)
        if self._riddle is not None:
            self._riddle_end(self._now)

    def _cancel_scene(self) -> None:
        """这段先搁下，不算看过（以后还会排上）：要开始专注了，或者电脑睡了一觉回来。"""
        if self._riddle is not None:
            self._riddle_end(self._now)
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
        caught_up = not self._scene_prologue  # 开讲前的几句前情都说完了
        self._in_scene = False
        self._scene_walk_left = 0
        self._scene_edge = ""
        self._quiet_landing = False
        self._choice_pending = False
        self._scene_beat = None
        self._scene_replay = False
        self._scene_prologue = []
        if self.story is not None:
            if shelved:
                self.story.cancel()  # 先搁下：没看完的这段以后还排得上，前情也还得补
            else:
                if beat is not None:
                    if replay:
                        self.story.note_replayed(beat.id)  # 你自己回看过了，不用再补
                    else:
                        if caught_up:
                            self.story.note_recapped(beat)  # 它前面的旧账补过了，翻篇
                        if skipped:
                            self.story.note_skipped(beat.id)  # 下一段开讲前补一句它讲了什么
                self.story.finish(now)
        self._npc_exit()
        self.set_state("idle", now=now)
        if self.story is not None and self.story.changed:
            self.story.changed = False
            self._touch_progress()
        if not shelved:
            # 看完了：有的配饰等着的就是这一段（「一百天」带回来的徽章）。顺手看一眼
            self._settle_wardrobe()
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
        if self._scene_prologue:
            # 开讲之前，先把上一段你没看完的补一句（前情提要）
            text = self._scene_prologue.pop(0)
            self._switch("idle", now)
            self.frame_i = 0
            self._say(text, KIND_EVENT, now)
            self._scene_until = now + max(1.5, 0.16 * len(text) + 1.5)
            return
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
        """你在剧情（或者灯谜）的选项里点了一个。剧情：记下这个选择，说一句对应的回应，
        接着往下放；灯谜：猜对给小奖励，猜错告诉你答案。没有在等选择、或者没有这个选项，
        就什么都不做。"""
        now = self._t(now)
        if self._riddle is not None:
            return self._riddle_choose(choice_id, now)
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
        """没选（选项摆到点了自己收起来了）：不勉强，接着往下放。灯谜也是：不猜就不猜。"""
        if self._riddle is not None:
            return self._riddle_end(self._t(now))
        if not self._choice_pending:
            return False
        self._choice_pending = False
        self._scene_until = self._t(now)
        return True

    @property
    def choice_pending(self) -> bool:
        """剧情（或者一条灯谜）正停在选项上等你点。"""
        return self._choice_pending or self._riddle is not None

    @property
    def in_riddle(self) -> bool:
        """它正出一道灯谜等你猜。"""
        return self._riddle is not None

    def start_scene(self, beat: Beat, now: Optional[float] = None, replay: bool = False) -> bool:
        """开始放一段剧情。被拎着、在半空中、被摸着打呼噜的时候不开始；
        专注里也不开始（新放的）。回看是你自己点的，什么时候都行。"""
        now = self._t(now)
        if self.story is None or self._in_scene or self._exiting or self._riddle is not None:
            return False
        if self.state in ("held", "fall", "purr"):
            return False
        if not replay and self._quiet_mode():
            return False
        self._jump_at = 0.0
        self._entrance_target = None
        self.come_x = None
        self._trip = None  # 正走回小窝的那一趟：剧情放完也不再接着走
        self._overlay = None
        self._in_scene = True
        self._scene_beat = beat
        self._scene_replay = bool(replay)
        # 新放的一段，开讲前先补前情；回看是你自己点的，不用补
        self._scene_prologue = [] if replay else list(self.story.recap_for(beat))
        self.story.begin(beat, replay)
        if self._bus is not None:
            self._bus.emit("pet.story_started", now, beat=beat.id, replay=bool(replay))
        self._scene_next(now)
        return True

    def story_due(self, moment: str, now: Optional[float] = None) -> Optional[Beat]:
        """此刻（startup / return / rest）有没有一段该放的剧情。没有就返回 None。
        专注里、免打扰时段不放（放了也没法出声）。"""
        now = self._t(now)
        if self.story is None or self._in_scene or self._exiting or self._riddle is not None:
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
            level=self.bond.level.level,  # 有的片段要等你们熟一点才讲
            character=self._character.id,  # 有的片段只给某几只放
        )

    def story_note(self, flag: str, now: Optional[float] = None) -> None:
        """给剧情记一个里程碑（「主人离开又回来过」）。"""
        if self.story is not None and self.story.note(flag, self._t(now)):
            self._touch_progress()

    def replay_story(self, beat_id: str, now: Optional[float] = None) -> bool:
        """回看一段看过的剧情。只重放，不动进度。"""
        if self.story is None or self._in_scene or self._exiting or self._riddle is not None:
            return False
        beat = self.story.find(beat_id)
        return beat is not None and self.start_scene(beat, now, replay=True)

    # ---------------------------------------------------------------- 灯谜
    def start_riddle(self, now: Optional[float] = None) -> bool:
        """出一道灯谜（右键菜单「猜灯谜」）。它转过身朝着屏幕左边——慢慢来的那个方向——
        侧着耳朵，说出谜面，等你点。今天问过的不再问。"""
        now = self._t(now)
        eng = self.festivals
        if eng is None or self._riddle is not None or self._in_scene or self._exiting:
            return False
        if self.state in ("held", "fall", "purr", "sleep") or self._quiet_mode():
            return False
        if self.policy.is_quiet_hours(now):
            return False
        offered = eng.riddles(now)
        if not offered:
            return False
        festival_id, index, riddle = offered[0]
        eng.note_riddle(now, festival_id, index)
        self._touch_progress()  # 「问过了」要落盘，不然重启又问同一条
        self._jump_at = 0.0
        self._entrance_target = None
        self.come_x = None
        self._trip = None  # 正走回小窝的那一趟：猜完灯谜也不再接着走
        self._hops_left = 0
        self._riddle = _Riddle(festival_id, riddle, now + self.CHOICE_WAIT_SEC)
        self._switch("idle", now)
        self.frame_i = 0
        self.dir, self.flip = -1, True
        self._overlay = ("listen", now + self.CHOICE_WAIT_SEC)
        self._say(riddle.question(self._lang), KIND_USER, now)
        if self._bus is not None:
            self._bus.emit(
                "pet.choices",
                now,
                beat="riddle",
                options=[(str(i), riddle.option(i, self._lang)) for i in range(riddle.size)],
                timeout=self.CHOICE_WAIT_SEC,
            )
        return True

    def _riddle_choose(self, choice_id: str, now: float) -> bool:
        """你在灯谜里点了一个答案。猜对给小奖励，猜错把答案告诉你，都不催、不扣。"""
        riddle = self._riddle
        if riddle is None or riddle.answered:
            return False
        try:
            index = int(choice_id)
        except (TypeError, ValueError):
            return False
        if not 0 <= index < riddle.riddle.size:
            return False
        riddle.answered = True
        lang = self._lang
        right = index == riddle.riddle.answer
        text = ""
        if right:
            self.call(KIND_REACT, now)
            for _ in range(5):
                self.hearts.append(Heart(BODY_SPOT[0], BODY_SPOT[1], self._rng))
            good = None
            eng = self.festivals
            if eng is not None:
                good = eng.riddle_solved(now, riddle.festival_id)
            # 赢来的小东西自己带着一句要说的话；今天的已经拿过了，就只是夸夸你
            if good is not None:
                self._touch_progress()
                text = good.line(lang)
                if self._bus is not None:
                    self._bus.emit(
                        "pet.item_found",
                        now,
                        item=good.id,
                        emoji=good.emoji or "🎁",
                        label=good.label(lang),
                    )
        if not text:
            text = self._riddle_line("right" if right else "wrong")
            if not right:
                text = text.replace("{answer}", riddle.riddle.answer_text(lang))
        spoken = self._say(text, KIND_USER, now)
        # 等这一句说完再回到平时的样子；没说出来就站两秒。
        # 侧耳的姿势跟着改到同一个时刻：画面层靠它知道什么时候该把头回正
        riddle.until = now + (max(2.0, 0.16 * len(text) + 1.5) if spoken else 2.0)
        self._overlay = ("listen", riddle.until)
        return True

    def _riddle_line(self, key: str) -> str:
        """猜灯谜时说的那一句（共用台词本的 riddle 一节）；没写就什么都不说。"""
        pool = shared_lines(self._lang).riddle_lines(key)
        if not pool:
            return ""
        return pool[0] if len(pool) == 1 else self._frng.choice(pool)

    def _step_riddle(self, now: float) -> None:
        """等你猜的时候它站着不动。到了点（或者答完那句说完了）就回到平时。"""
        if self._riddle is not None and now >= self._riddle.until:
            self._riddle_end(now)

    def _riddle_end(self, now: float) -> bool:
        """灯谜到此为止（答完了、到点了、被别的事打断）。返回刚才是不是正等着你猜。"""
        if self._riddle is None:
            return False
        riddle, self._riddle = self._riddle, None
        self._overlay = None
        self.set_state("idle", now=now)
        if self._bus is not None:
            self._bus.emit(
                "pet.riddle_ended",
                now,
                festival=riddle.festival_id,
                answered=riddle.answered,
            )
        return True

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

    def settle_kid(self, little: bool, now: Optional[float] = None) -> bool:
        """儿童节的变回小时候 / 天过之后的换回来（``upkeep`` 每一轮对一次表）。

        ``little=True`` 且现在不是幼年版：变成当前角色的小时候（幼年版在登记表里
        写着 ``kid_of`` 是谁）。今天你手动变身成别的角色，下一轮也会跟着变成那只的
        小时候——反正今天大家都是小孩。
        ``little=False`` 且现在是幼年版：变回 ``kid_of`` 指的那只。存档落在幼年版上
        （昨天退程序时还是儿童节）也一样，一开机对表就换回来。
        变不了（没有对应的幼年版 / 原型不在了）就保持原样。返回动没动。
        """
        current = self._character
        if little:
            if current.kid_of:
                return False  # 已经是幼年版
            little_id = next((c.id for c in registered() if c.kid_of == current.id), "")
            if not little_id:
                return False  # 这只角色没有幼年版
            return self.set_character(little_id, now)
        if not current.kid_of:
            return False
        origin = get_character(current.kid_of)
        if origin.id == current.id:  # 原型不在了会落到默认角色；id 一样就别来回换
            return False
        return self.set_character(origin.id, now)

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

    # ---------------------------------------------------------------- 打扮
    # 这儿只记「主人想让它戴什么」，不碰状态机也不碰随机流：戴上什么样是画面的事。
    # 节日要它戴的那几件不进这本账（见 festivals.accessories()），节日专属的配饰
    # （小灯笼）主人也挑不了。哪件挑得了看 ``owned_accessories()``；摘永远摘得了。
    def wear(self, slot: str, accessory_id: str, now: Optional[float] = None) -> bool:
        """给某个位置挑一件配饰，原来那件换下来。挑不动就返回 False、什么都不变。

        配饰不认识、不是戴在这个位置的、节日专属的、还没到手的（见
        ``owned_accessories``），都挑不了；本来就戴着这件也算没变。换了发
        ``pet.outfit_changed``（``slot``、``accessory``）。
        """
        now = self._t(now)
        item = registry.find(accessory_id)
        if item is None or item.festival_only or item.slot != slot:
            return False
        if item.id not in self.owned_accessories():
            return False
        if self._outfit.get(slot) == item.id:
            return False
        self._outfit[slot] = item.id
        if self._bus is not None:
            self._bus.emit("pet.outfit_changed", now, slot=slot, accessory=item.id)
        return True

    def take_off(self, slot: str, now: Optional[float] = None) -> bool:
        """把这个位置上主人挑的那件摘下来。这个位置本来就什么都没挑，返回 False。
        摘了发 ``pet.outfit_changed``（``slot``、``accessory=None``）。"""
        now = self._t(now)
        if slot not in self._outfit:
            return False
        del self._outfit[slot]
        if self._bus is not None:
            self._bus.emit("pet.outfit_changed", now, slot=slot, accessory=None)
        return True

    # ---------------------------------------------------------------- 主循环
    def place_at(self, x: int, y: int) -> None:
        """把脚底中点放到屏幕坐标 (x, y)。"""
        self.x, self.y = int(x), int(y)

    def _sync_anim_rate(self) -> None:
        """按状态收敛动画帧率: 睡觉且无爱心粒子时降到 SLEEP_MS 省电，深呼吸一帧一秒
        （跟着方形呼吸的节拍走），其余状态用平常的帧率。
        状态可能从任意路径被改(set_state/拖拽/指令), 统一在每拍开头对齐。"""
        if self.state == "sleep" and not self.hearts:
            want = self.SLEEP_MS
        elif self.state == "breathe":
            want = self.BREATH_MS
        else:
            want = self.ANIM_MS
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
        # 开会免打扰：日历伴侣放进外面事实里的「在开会」，加上全屏应用这个信号
        # （set_fullscreen 存的）。只改「说不说」，不动状态机，一个随机数也不花
        busy = self._fullscreen or bool(self.world.get("calendar.busy"))
        self.policy.set_meeting(busy)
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
        elif self._riddle is not None:
            self._step_riddle(now)
        else:
            self._step_behavior(now, dt, bounds, rng, idle_now, scale)
            self._advance_frame(scale)
            if self.state in ("idle", "walk") and rng.random() < 0.006:
                self.blink_until = now + 0.18

            # 雪天冷，喘气都看得见白汽。条件先看、骰子后掷：没下雪的拍子一个随机数
            # 也不动，跟从前一个模子（trace 逐拍一致）
            if (
                self.world.get("weather.condition") == "snow"
                and self.state in ("idle", "walk")
                and self._vrng.random() < BREATH_CHANCE
            ):
                self.breaths.append(
                    Breath(MOUTH_SPOT[0] + self._vrng.uniform(-3.0, 3.0), MOUTH_SPOT[1], self._vrng)
                )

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

        self._companion_tick(now, idle_now, bounds)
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
        for c in self.confetti:
            c.tick(dt)
        self.confetti = [c for c in self.confetti if c.alpha() > 0]
        for b in self.breaths:
            b.tick(dt)
        self.breaths = [b for b in self.breaths if b.alpha() > 0]

    def _long_gap(self, now: float) -> None:
        """隔了很久才来一拍（电脑睡着了、主循环被卡住）：没放完的剧情先搁下，
        别的倒计时本来就有上限，到点自然过去。"""
        if self._in_scene:
            self._cancel_scene()
        self._riddle_end(now)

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
        """平时那一套：散步、发呆、睡觉、下落、跳舞，外加出场、打呼噜和走回小窝。"""
        entering = self._entrance_target is not None
        if entering and self.state != "walk":
            self._entrance_target = None  # 半路被摸醒或者被下了别的指令：出场到此为止
            entering = False
        # 正走回小窝的那一趟，被别的事改走了（剧情、专注、小窝没了……）就到此为止。
        # 没有小窝、或者没在往回走，这一行什么都不做
        self._trip_alive(now, bounds)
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
                    if self._come_purpose == "home":
                        self._arrive_home(now, bounds)  # 到垫子上了：躺下
                    elif self._come_purpose == "come":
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
                # 时间随机命中 → 问一遍停步行为表：小憩、跟着音乐晃，或原地发呆
                if rng.random() < self.PAUSE_CHANCE:
                    self._pick_pause_behavior(now, bounds, rng)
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
                self._wake_waiting(now, bounds, rng)
        elif self._trip is not None and self._trip[0] == "away":
            # 正走回去睡「等你回来」的那一觉，你先回来了：和睡下以后惊醒一样迎上去。
            # 也是每拍都看，你一碰键鼠它就回头，不一定要走到垫子上
            if idle_now() < self.ACTIVE_SEC:
                self._leave_trip(now)
                self._wake_waiting(now, bounds, rng)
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
                self._turn_in("away", now, bounds)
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
