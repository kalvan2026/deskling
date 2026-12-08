"""纯代码合成叫声（16bit 单声道 PCM），不需要任何录音素材。

合成方式模仿发声：一串谐波当「声带」，两三个随时间移动的共振峰当「口腔」。
一段叫声用几个关键帧描述（音高、响度、共振峰位置），中间线性过渡。
猫猫和鸭鸭的关键帧是从真实叫声里分析出来的（音高曲线、响度包络、频谱峰），
所以听起来接近真的，但声音完全由代码生成，没有任何版权问题。
企鹅的叫声没有录音可参照，是照着「短促、带点金属感」的说法直接调出来的。

两种登记方式：

- ``register_voice(id, Voice(...))``：用关键帧描述一声，推荐。见下面的猫、鸭和企鹅。
- ``register_recipe(id, fn)``：自己往采样列表里写样本，留给想要完全自定义的角色。

合成结果会缓存在应用主目录里。改了已有的配方，把 ``SYNTH_VERSION`` 加一，
旧的缓存才会失效重建。
"""

from __future__ import annotations

import array
import math
import random
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

SR = 22050  # 采样率
SYNTH_VERSION = 4  # 合成参数版本: 调参后 +1, 缓存文件名带版本自动失效重建
PEAK = 0.72  # 合成后归一化到的峰值（满幅的多少）

Recipe = Callable[[array.array, random.Random], None]
_VOICES: Dict[str, Tuple[Voice, Tuple[Tuple[float, float], ...]]] = {}
_RECIPES: Dict[str, Recipe] = {}
# 每个角色的缓存版本标签（资源包的配方用文件内容 hash），优先于全局 SYNTH_VERSION
_EXTRA_VERSIONS: Dict[str, str] = {}


# ---------------------------------------------------------------- 关键帧
@dataclass(frozen=True)
class Key:
    """一个关键帧：某一时刻的声音长什么样。相邻关键帧之间线性过渡。"""

    t: float  # 距这一声开始多少秒
    f0: float  # 基频，Hz。决定音高
    amp: float  # 响度，0 到 1
    f1: float  # 第一共振峰，Hz。最响的那个频段
    f2: float  # 第二共振峰，Hz
    f3: float = 0.0  # 第三共振峰，Hz；0 表示不用


@dataclass(frozen=True)
class Voice:
    """一声叫声的配方。"""

    keys: Sequence[Key]  # 按时间递增；第一帧从 t=0 开始
    tilt: float = 1.0  # 谐波衰减：第 n 次谐波的幅度是 1/n^tilt。越小越「亮」
    breath: float = 0.04  # 气声（噪声）的比例
    jitter: float = 0.008  # 基频的随机抖动，让声音不那么「电子」
    q: float = 8.0  # 共振峰的尖锐程度
    gains: Tuple[float, float, float] = (1.0, 0.7, 0.3)  # 三个共振峰各自的音量


def _interp(keys: Sequence[Key], t: float):
    """某一时刻的参数。"""
    if t <= keys[0].t:
        k = keys[0]
        return k.f0, k.amp, k.f1, k.f2, k.f3
    for a, b in zip(keys, keys[1:]):
        if t <= b.t:
            u = (t - a.t) / (b.t - a.t) if b.t > a.t else 1.0
            return (
                a.f0 + (b.f0 - a.f0) * u,
                a.amp + (b.amp - a.amp) * u,
                a.f1 + (b.f1 - a.f1) * u,
                a.f2 + (b.f2 - a.f2) * u,
                a.f3 + (b.f3 - a.f3) * u,
            )
    k = keys[-1]
    return k.f0, k.amp, k.f1, k.f2, k.f3


class _Bandpass:
    """二阶带通滤波器（峰值增益恒定）。系数按块更新，块内不变。"""

    __slots__ = ("b0", "b1", "b2", "a1", "a2", "z1", "z2")

    def __init__(self) -> None:
        self.b0 = self.b1 = self.b2 = self.a1 = self.a2 = 0.0
        self.z1 = self.z2 = 0.0

    def tune(self, freq: float, q: float) -> None:
        if freq <= 20.0 or freq >= SR / 2 - 200:
            self.b0 = self.b1 = self.b2 = 0.0
            self.a1 = self.a2 = 0.0
            self.z1 = self.z2 = 0.0
            return
        w = 2.0 * math.pi * freq / SR
        alpha = math.sin(w) / (2.0 * q)
        a0 = 1.0 + alpha
        self.b0, self.b1, self.b2 = alpha / a0, 0.0, -alpha / a0
        self.a1, self.a2 = -2.0 * math.cos(w) / a0, (1.0 - alpha) / a0

    def feed(self, x: float) -> float:
        y = self.b0 * x - self.a1 * self.z1 - self.a2 * self.z2
        self.z2, self.z1 = self.z1, y
        return y


BLOCK = 48  # 每这么多采样点重算一次滤波器系数


FADE = 40  # 首尾各这么多采样点做淡化，去掉爆音


def render_voice(voice: Voice, rng: random.Random = random) -> array.array:
    """按配方合成一声，返回 int16 采样。纯 Python，一秒钟的声音大约要半秒。"""
    tau = math.tau
    samples: List[float] = []
    append = samples.append
    total = int(voice.keys[-1].t * SR)
    harmonics = max(1, min(16, int((SR / 2 - 300) / 200)))
    amps = [1.0 / (n**voice.tilt) for n in range(1, harmonics + 1)]
    filters = [_Bandpass(), _Bandpass(), _Bandpass()]
    gains = voice.gains
    q = voice.q
    phase = 0.0
    last_f = [0.0, 0.0, 0.0]  # 每个共振峰上一次用的频率，变了才重算系数
    norm = 2.2 / sum(amps)
    jitter = voice.jitter
    breath = voice.breath
    feed0, feed1, feed2 = filters[0].feed, filters[1].feed, filters[2].feed

    for i in range(total):
        if i % BLOCK == 0:
            f0, amp, f1, f2, f3 = _interp(voice.keys, i / SR)
            for k, freq in enumerate((f1, f2, f3)):
                if abs(freq - last_f[k]) > 8.0:
                    filters[k].tune(freq, q if freq > 0 else 0.001)
                    last_f[k] = freq
        # 基频相位：夹一点随机抖动，听上去更像活物
        phase += tau * f0 * (1.0 + jitter * (rng.random() - 0.5)) / SR
        if phase > tau:
            phase -= tau
        s, c = math.sin(phase), math.cos(phase)
        # 用旋转递推算各次谐波的正弦，避免每个谐波调一次 sin
        sn, cn = s, c
        source = 0.0
        for a in amps:
            source += a * sn
            sn, cn = sn * c + cn * s, cn * c - sn * s
        voiced = gains[0] * feed0(source) + gains[1] * feed1(source) + gains[2] * feed2(source)
        append(amp * (voiced * norm + breath * (rng.random() * 2.0 - 1.0)))
    return _to_int16(samples)


def _to_int16(samples: List[float]) -> array.array:
    """归一化到固定的峰值，首尾各做一小段淡化，转成 int16。"""
    peak = max((abs(v) for v in samples), default=0.0)
    scale = PEAK * 32767 / peak if peak > 0 else 0.0
    out: array.array = array.array("h")
    n = len(samples)
    for i, v in enumerate(samples):
        gain = 1.0
        if i < FADE:
            gain = i / FADE
        elif i >= n - FADE:
            gain = (n - 1 - i) / FADE
        out.append(int(v * scale * gain))
    return out


def _voice_recipe(voice: Voice, syllables: Tuple[Tuple[float, float], ...]) -> Recipe:
    def recipe(out: array.array, rng: random.Random) -> None:
        cursor = 0
        for start, gain in syllables:
            begin = int(start * SR)
            if begin > cursor:
                out.extend(array.array("h", bytes((begin - cursor) * 2)))
                cursor = begin
            sound = render_voice(voice, rng)
            for v in sound:
                out.append(int(max(-32767, min(32767, v * gain))))
            cursor += len(sound)

    return recipe


# ---------------------------------------------------------------- 内置配方
# 关键帧是从真实叫声里量出来的：音高用自相关测，共振峰取频谱上最强的几个峰。
# 想微调音色，改这里的关键帧就行；改完 SYNTH_VERSION 加一。

# 猫叫「咪—噢」：约 0.95 秒。音高一直在 600 Hz 上下，起音略高，结尾滑落。
# 起音很亮（共振峰 2500 Hz），中段是「噢」（1200 + 1800 Hz），最后只剩低鸣（600 Hz）。
CAT_MEOW = Voice(
    keys=(
        Key(0.00, 690, 0.04, 2500, 3300),
        Key(0.05, 650, 0.40, 2500, 2000),
        Key(0.12, 630, 0.70, 2500, 1900),
        Key(0.17, 620, 0.88, 2100, 1500),
        Key(0.22, 605, 0.96, 1830, 1206),
        Key(0.28, 600, 0.78, 1500, 1180),
        Key(0.34, 594, 0.70, 1180, 1770),
        Key(0.40, 590, 0.76, 1163, 1787),
        Key(0.46, 583, 0.88, 1163, 1766),
        Key(0.51, 600, 0.40, 1200, 1000),
        Key(0.56, 626, 0.13, 700, 1230),
        Key(0.63, 634, 0.10, 650, 1500),
        Key(0.70, 632, 0.08, 605, 1200),
        Key(0.78, 608, 0.06, 585, 900),
        Key(0.86, 570, 0.04, 560, 800),
        Key(0.93, 520, 0.02, 520, 700),
        Key(0.96, 480, 0.0, 500, 600),
    ),
    tilt=0.55,
    breath=0.10,
    jitter=0.010,
    q=7.0,
    gains=(1.0, 0.75, 0.20),
)

# 鸭叫：三声「嘎嘎嘎」，每声约 0.27 秒，第三声短一些。
# 每声的音高从 1360 Hz 升到 1575 Hz，又高又亮；2.3~3.3 kHz 的鼻音到后段更明显。
_DUCK_QUACK = (
    Key(0.00, 1360, 0.05, 1420, 2300, 3100),
    Key(0.035, 1390, 0.80, 1420, 2300, 3000),
    Key(0.08, 1480, 1.00, 1500, 2300, 3000),
    Key(0.13, 1500, 1.00, 1440, 2400, 3100),
    Key(0.18, 1540, 0.98, 1440, 2500, 3300),
    Key(0.22, 1575, 0.92, 1560, 2350, 3000),
    Key(0.255, 1575, 0.55, 1620, 2250, 2800),
    Key(0.27, 1560, 0.0, 1600, 2200, 2600),
)
DUCK_QUACK = Voice(
    keys=_DUCK_QUACK,
    tilt=0.35,
    breath=0.14,
    jitter=0.014,
    q=3.5,
    gains=(1.0, 0.45, 0.35),
)

# 企鹅叫「嘎—唧」：约 0.31 秒，一声里前后两段，中间凹一下。
# 前半声「嘎」短促、偏低：音高 880→1060 Hz，共振峰在 1.5 / 2.6 / 3.6 kHz；
# 后半声「唧」音高猛地滑上去（1290→1720 Hz），共振峰挪到 3 / 5.2 / 6.4 kHz，又高又尖，
# 像小玩具上发条——从桌外来的见习生，叫声里带一点金属感。
# 这一版的参数不是从真实叫声里量的（没找到可以参照的录音），是按上面的说法调出来的：
# 谐波衰减慢、气声和抖动都给得少，声音才「亮」、才干净。
PENGUIN_SQUINK = Voice(
    keys=(
        Key(0.000, 880, 0.04, 1500, 2600, 3600),
        Key(0.018, 930, 0.85, 1500, 2600, 3500),
        Key(0.055, 1010, 1.00, 1450, 2700, 3700),
        Key(0.095, 1060, 0.80, 1400, 2700, 3600),
        Key(0.120, 1120, 0.38, 1700, 2900, 3900),  # 两段之间凹一下
        Key(0.145, 1290, 0.90, 2900, 4900, 6200),
        Key(0.195, 1480, 1.00, 3000, 5200, 6400),
        Key(0.245, 1630, 0.86, 3100, 5400, 6500),
        Key(0.285, 1720, 0.50, 3000, 5200, 6300),
        Key(0.310, 1760, 0.0, 2900, 5000, 6000),
    ),
    tilt=0.3,
    breath=0.05,
    jitter=0.004,
    q=5.5,
    gains=(0.6, 0.8, 0.9),
)


def register_voice(
    character_id: str, voice: Voice, syllables: Tuple[Tuple[float, float], ...] = ((0.0, 1.0),)
) -> None:
    """登记一个角色的叫声。syllables 是 (第几秒开始, 音量) 的列表，用来叫好几声。"""
    _VOICES[character_id] = (voice, syllables)
    _RECIPES.pop(character_id, None)


def unregister(character_id: str) -> None:
    """撤销一个角色的叫声配方（资源包禁用时用）。没有也无所谓。"""
    _VOICES.pop(character_id, None)
    _RECIPES.pop(character_id, None)
    _EXTRA_VERSIONS.pop(character_id, None)


def set_voice_version(character_id: str, tag: str) -> None:
    """给单个角色的缓存名加专属版本标签（资源包配方用文件内容的 hash），
    配方一改缓存自动失效。内置角色不受影响，走 SYNTH_VERSION。"""
    _EXTRA_VERSIONS[character_id] = str(tag)


def register_recipe(character_id: str, recipe: Recipe) -> None:
    """登记一个自己写采样的配方（往 int16 列表里追加样本）。"""
    _RECIPES[character_id] = recipe
    _VOICES.pop(character_id, None)


def has_recipe(character_id: str) -> bool:
    return character_id in _RECIPES or character_id in _VOICES


def cache_name(character_id: str) -> str:
    """合成叫声的缓存文件名（带版本号；资源包角色用它的专属标签）。"""
    tag = _EXTRA_VERSIONS.get(character_id) or SYNTH_VERSION
    return f"{character_id}-v{tag}.wav"


def recipe_for(character_id: str) -> Optional[Recipe]:
    voice = _VOICES.get(character_id)
    if voice is not None:
        return _voice_recipe(*voice)
    return _RECIPES.get(character_id)


def synth_wav(path, character_id: str, rng: random.Random = None) -> bool:
    """把合成的叫声写成 wav。这个角色没有配方时返回 False。"""
    recipe = recipe_for(character_id)
    if recipe is None:
        return False
    out: array.array = array.array("h")
    recipe(out, rng or random.Random(20261204))  # 固定种子：每次合成的结果都一样
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(out.tobytes())
    return True


# 呼噜声：不是「叫」，是猫被摸舒服了以后喉咙里持续的低频颤动——每秒二十多次。
# 做法分两层：先用关键帧合成一段低沉的喉音（一个呼吸周期 0.8 秒，呼气响、吸气轻），
# 再给整段乘上 25 Hz 的颤动包络。0.8 秒正好是 25 Hz 的 20 个周期，所以首尾接得上，
# 可以无缝循环。同一个周期重复够 60 秒就是按住期间循环播放的那一段。
PURR_VERSION = 1  # 改了呼噜声的参数就加一，缓存自动失效
PURR_CYCLE_SEC = 0.8
PURR_SECONDS = 60.0  # 循环播放的那一段有多长（非 Windows 平台靠它撑住一次长按）
PURR_HZ = 25.0  # 每秒颤动多少次
_PURR_CYCLE: Optional[array.array] = None

# 喉音：基频很低，三个共振峰都挤在 600 Hz 以下，气声多一点，听着才像喉咙里的声音
PURR_BREATH = Voice(
    keys=(
        Key(0.00, 50, 0.35, 130, 300, 480),
        Key(0.08, 50, 0.85, 140, 330, 520),
        Key(0.30, 49, 1.00, 145, 340, 540),  # 呼气：最响
        Key(0.40, 48, 0.55, 125, 290, 460),  # 换气
        Key(0.50, 48, 0.80, 135, 315, 500),  # 吸气：轻一点、低一点
        Key(0.72, 49, 0.70, 130, 300, 480),
        Key(0.80, 50, 0.40, 130, 300, 480),
    ),
    tilt=0.6,
    breath=0.12,
    jitter=0.02,
    q=2.0,
    gains=(1.0, 0.6, 0.3),
)

# 一个呼吸周期里的四次颤动，响度略有出入：完全一样的话听起来像马达
_PURR_PHRASE = (1.0, 0.93, 1.0, 0.88)


def _purr_cycle() -> array.array:
    """合成一个呼吸周期的呼噜声（固定种子，每次都一样）。只在第一次用到时合成。"""
    global _PURR_CYCLE
    if _PURR_CYCLE is None:
        voice = render_voice(PURR_BREATH, random.Random(20261221))
        cycle = array.array("h")
        tau = math.tau
        for i, v in enumerate(voice):
            t = i / SR
            pulse = 0.5 - 0.5 * math.cos(tau * PURR_HZ * t)  # 0~1，每秒 PURR_HZ 次
            flutter = 0.45 + 0.55 * pulse**0.8
            cycle.append(int(v * flutter))
        _PURR_CYCLE = cycle
    return _PURR_CYCLE


def _purr_recipe(gain: float, *, fade: bool = False) -> Recipe:
    """呼噜声的一段：``fade`` 为真是松手时那半秒越来越轻的尾音，
    否则是可以循环的 60 秒。"""

    def recipe(out: array.array, rng: random.Random) -> None:
        cycle = _purr_cycle()
        if fade:
            n = len(cycle)
            out.extend(int(v * gain * (1.0 - i / n) ** 1.6) for i, v in enumerate(cycle))
            return
        block = array.array("h")
        for g in _PURR_PHRASE:
            block.extend(int(v * gain * g) for v in cycle)
        repeats = max(1, int(PURR_SECONDS / (PURR_CYCLE_SEC * len(_PURR_PHRASE))))
        out.extend(block * repeats)

    return recipe


register_voice("cat", CAT_MEOW, ((0.02, 1.0),))
register_voice("duck", DUCK_QUACK, ((0.0, 1.0), (0.39, 1.0), (0.84, 0.9)))
# 企鹅叫两声「嘎—唧」，第二声轻一点。整段 0.73 秒，短于播放的节流窗口（0.9 秒），
# 前后两次叫叠不到一起
register_voice("penguin", PENGUIN_SQUINK, ((0.0, 1.0), (0.42, 0.85)))

# 呼噜声三档响度 + 一段尾音。它们不是哪个角色的叫声，是独立的几个「音色」，
# 走同一套查找顺序和缓存。想换成自己录的，往主目录 sounds/ 里按音色 id 放：
# purr.wav、purr_mid.wav、purr_loud.wav（只放 purr.wav 的话，中档和响档还是合成的）。
PURR_LEVELS = {"purr": 0.55, "purr_mid": 0.8, "purr_loud": 1.0}  # id -> 响度
PURR_FADE_ID = "purr_fade"  # 松手以后那半秒越来越轻的尾音
for _purr_id, _purr_gain in PURR_LEVELS.items():
    set_voice_version(_purr_id, PURR_VERSION)
    register_recipe(_purr_id, _purr_recipe(_purr_gain))
set_voice_version(PURR_FADE_ID, PURR_VERSION)
register_recipe(PURR_FADE_ID, _purr_recipe(0.8, fade=True))
