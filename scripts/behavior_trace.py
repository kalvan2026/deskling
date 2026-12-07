#!/usr/bin/env python3
"""行为轨迹：用受控时钟和固定随机种子把 PetSim 的每一拍录下来，供前后比对。

什么时候用：要动 behavior/sim.py 里的逻辑时（改手感、重构状态机、加新行为）。

    make trace                                                   # 改之前录一份
    python scripts/behavior_trace.py record build/after.json     # 改之后
    python scripts/behavior_trace.py compare build/behavior-trace.json build/after.json

compare 逐拍比对九个场景（走路、发呆、睡觉、被拎、指令、剧情、专注……），打印每一处不同。
行为一点没变就全部一致，退出码 0。如果你是有意改手感，对着差异确认它就是
你想要的效果，然后重新 record 一份当作新的基准。

纯计算，不需要窗口和显示器，一两秒跑完。

录制时时区固定成 UTC：轨迹里的时钟起点换算过来是 1970-01-12（周一）下午，
按日期、按星期、按作息走的行为在这里都不会被触发，换一台别的时区的机器
录出来的轨迹也一样。

有些功能按设计就会改变行为轨迹（心情让它走得快慢不同、起跳前先蹲一下）。
你改的东西不该碰这些的时候，用 ``--plain`` 录一份：它把这两样的影响关掉，
录出来的轨迹就可以和心情、预备动作上线之前的老基准逐拍对比::

    python scripts/behavior_trace.py record build/after.json --plain
"""

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling.behavior.sim import Bounds, PetSim  # noqa: E402
from deskling.behavior.story import StoryPlayer, load_stories  # noqa: E402
from deskling.core.config import config_from_dict  # noqa: E402

SEED = 20261204  # 换了种子，轨迹就全变了。要和旧轨迹比就别动它。
TICK = 0.07  # 动画帧间隔（秒）
SCREEN = Bounds(0, 1919, 1079)
CURSOR_X = 333  # 「过来」指令里鼠标的位置
BODY_X, BODY_Y = 66, 98  # 身上的一个点（气泡区以下）
FLOOR = SCREEN.bottom + 1

FIELDS = [
    "拍",
    "状态",
    "x",
    "y",
    "朝向",
    "镜像",
    "帧",
    "帧间隔",
    "眨眼",
    "爱心数",
    "首颗爱心x",
    "事件",
]


class Clock:
    """受控时钟。"""

    def __init__(self, start=1_000_000.0):
        self.now = start

    def __call__(self):
        return self.now


class Recorder:
    """接住 sim 的说话和叫声。"""

    def __init__(self):
        self.events = []

    def say(self, text):
        self.events.append("说:" + text)

    def call(self):
        self.events.append("叫")

    def npc_enter(self, npc):
        self.events.append("上场:" + npc)
        return 40  # 站在屏幕左边

    def npc_say(self, npc, text):
        self.events.append(f"{npc}说:" + text)

    def npc_exit(self, npc):
        self.events.append("退场:" + npc)


def segments(*pieces):
    """把若干 (拍数, 空闲秒数) 段拼成一个 idle 函数。"""
    bounds, start = [], 0
    for ticks, idle in pieces:
        bounds.append((start, start + ticks, idle))
        start += ticks

    def idle_at(tick):
        for lo, hi, value in bounds:
            if lo <= tick < hi:
                return value
        return bounds[-1][2]

    return idle_at


def always(value):
    return lambda tick: value


COMMANDS = [
    "jump",
    "dance",
    "hearts",
    "come",
    "sleep",
    "wake",
    "walk",
    "idle",
    "none",
    "hearts",
]


def command_script(step=150, ticks=2600):
    """每隔 step 拍下一条指令，每四条之后摸一下。"""
    out = {}
    for i, tick in enumerate(range(step, ticks, step)):
        out[tick] = [["command", COMMANDS[i % len(COMMANDS)]]]
        if i % 4 == 3:
            out[tick + 60] = [["pat", BODY_X, BODY_Y]]
    return out


MENU_SCRIPT = {
    120: [["pat", BODY_X, BODY_Y]],
    300: [["character", "duck"]],
    301: [["pat", BODY_X, BODY_Y]],
    420: [["variant", "m"]],
    421: [["pat", BODY_X, BODY_Y]],
    600: [["mute"]],
    601: [["pat", BODY_X, BODY_Y]],
    602: [["unmute"]],
    640: [["speak"]],
    700: [["sleep"]],
    701: [["pat", BODY_X, BODY_Y]],
    760: [["character", "cat"]],
    900: [["drag", [(0, -120), (40, -200), (-150, -260), (200, -300)]]],
    1300: [["pat", BODY_X, BODY_Y]],
    1500: [["variant", "f"]],
    1600: [["drag", [(10, -30)]]],
    1900: [["sleep"]],
    2200: [["walk"]],
    2600: [["pat", 10, 10]],  # 点在气泡区，不算摸到
    2800: [["pat", BODY_X, BODY_Y]],
}

SCENARIOS = [
    dict(
        name="猫猫·默认散步",
        character="cat",
        variant="f",
        muted=False,
        ticks=4000,
        idle=always(5.0),
        script={},
        cfg=None,
    ),
    dict(
        name="鸭鸭·静音·主人离开又回来",
        character="duck",
        variant="m",
        muted=True,
        ticks=4000,
        idle=segments((900, 5.0), (400, 1.0), (900, 60.0), (900, 5.0)),
        script={},
        cfg=None,
    ),
    dict(
        name="橘猫·离开自动睡与惊醒",
        character="cat",
        variant="m",
        muted=False,
        ticks=2600,
        idle=segments((600, 400.0), (300, 1.0), (200, 400.0), (300, 0.5), (900, 5.0), (900, 900.0)),
        script={},
        cfg=None,
    ),
    dict(
        name="菜单与拖拽",
        character="cat",
        variant="f",
        muted=False,
        ticks=3000,
        idle=always(5.0),
        script=MENU_SCRIPT,
        cfg=None,
    ),
    dict(
        name="AI 指令",
        character="duck",
        variant="f",
        muted=False,
        ticks=2600,
        idle=segments((1300, 5.0), (1300, 120.0)),
        script=command_script(),
        cfg=None,
    ),
    dict(
        name="话痨·关掉离开睡",
        character="cat",
        variant="f",
        muted=False,
        ticks=5000,
        idle=always(5.0),
        script={},
        cfg={
            "sleep": {"auto_min": 3, "auto_max": 6, "idle_sleep_sec": 0},
            "behavior": {"nap_chance": 0.9, "random_call_interval": 0},
        },
    ),
    dict(
        name="慢性子·爱小憩",
        character="duck",
        variant="m",
        muted=False,
        ticks=5000,
        idle=always(3.0),
        script={
            400: [["drag", [(0, -200), (300, -100)]]],
            1200: [["command", "come"]],
            2000: [["sleep"]],
            2400: [["pat", BODY_X, BODY_Y]],
            3000: [["command", "jump"]],
            3300: [["pat", BODY_X, BODY_Y]],
        },
        cfg={
            "sleep": {"auto_min": 40, "auto_max": 90, "idle_sleep_sec": 300},
            "behavior": {"nap_chance": 0.5, "random_call_interval": 10},
        },
    ),
    # 剧情：三封来信按顺序放（选项一出来就替玩家点一个）、回看、放到一半被打断。
    # choose 写的是「问到的时候替玩家选哪个」；不写的片段就一直不选，等到超时。
    dict(
        name="剧情·来信与选项",
        character="cat",
        variant="f",
        muted=False,
        ticks=3700,
        idle=always(5.0),
        script={
            100: [["story", "ch2_blank"]],
            1000: [["story", "ch2_report"]],
            1900: [["story", "ch2_edge"]],
            2700: [["replay", "ch2_blank"]],
            3400: [["story", "spring_letter"]],
            3500: [["interrupt"]],
        },
        cfg=None,
        story=True,
        choose={"ch2_blank": "write", "ch2_report": "great", "spring_letter": "visit"},
    ),
    # 专注：托盘上手动打开（它去角落看书，摸它也不接话）→ 关掉 → 回到平常。
    dict(
        name="专注·托盘手动开关",
        character="cat",
        variant="f",
        muted=False,
        ticks=2000,
        idle=always(5.0),
        script={
            100: [["focus", True]],
            700: [["pat", BODY_X, BODY_Y]],
            1100: [["focus", False]],
            1500: [["pat", BODY_X, BODY_Y]],
        },
        cfg=None,
    ),
]


def make_plain(sim):
    """关掉会按设计改变行为的那两样：心情带来的快慢和台词、起跳前的预备。"""
    from deskling.behavior import mood

    for name in mood.MOODS:
        mood.WALK_SPEED_SCALE[name] = 1.0  # 心情不再改变步速
    sim.MOOD_LINE_CHANCE = 0.0  # 也不再说心情台词
    sim.JUMP_CROUCH_SEC = 0.0  # 起跳不再先蹲


def perform(sim, action, now):
    """执行脚本里的一个动作。"""
    kind = action[0]
    if kind == "pat":
        sim.pat(action[1], action[2], now=now)
    elif kind == "drag":
        x, y = sim.x, sim.y
        for dx, dy in action[1]:
            sim.pick_up(now)
            sim.drag_to(x + dx, y + dy)
        sim.drop(now)
    elif kind == "command":
        sim.command(action[1], now, cursor_x=CURSOR_X)
    elif kind == "character":
        sim.set_character(action[1], now)
    elif kind == "variant":
        sim.set_variant(action[1], now)
    elif kind == "mute":
        sim.set_muted(True, now)
    elif kind == "unmute":
        sim.set_muted(False, now)
    elif kind == "speak":
        sim.speak_random()
    elif kind == "sleep":
        sim.manual_sleep(now)
    elif kind == "walk":
        sim.start_walk(now)
    elif kind == "story":
        beat = sim.story.find(action[1]) if sim.story is not None else None
        if beat is None or not sim.start_scene(beat, now):
            raise ValueError(f"剧情 {action[1]!r} 没能开始")
    elif kind == "replay":
        if not sim.replay_story(action[1], now):
            raise ValueError(f"剧情 {action[1]!r} 没法回看")
    elif kind == "interrupt":
        sim.interrupt(now)
    elif kind == "focus":
        sim.set_focus_manual(action[1], now)  # 托盘上开 / 关专注模式
    else:
        raise ValueError(f"不认识的脚本动作: {kind!r}")


def record(plain=False):
    """跑完所有场景。返回 {场景名: [每拍的记录, ...]}，外加一份 _meta。

    ``plain=True`` 把心情（走路快慢、心情台词）和起跳前的预备关掉，
    用来验证别的改动没有碰原有的手感。
    """
    os.environ["TZ"] = "UTC"  # 固定时区，见模块说明
    if hasattr(time, "tzset"):
        time.tzset()
    out = {
        "_meta": {
            "seed": SEED,
            "tick": TICK,
            "screen": [SCREEN.left, SCREEN.right, SCREEN.bottom],
            "plain": bool(plain),
        }
    }
    for sc in SCENARIOS:
        clock, rec = Clock(), Recorder()
        sim = PetSim(
            sc["character"],
            sc["variant"],
            sc["muted"],
            config=config_from_dict(sc["cfg"] or {}, env={}),
            sink=rec,
            rng=random.Random(SEED),
            clock=clock,
            story=StoryPlayer(load_stories(lang="zh")) if sc.get("story") else None,
        )
        if plain:
            make_plain(sim)
        picks = sc.get("choose") or {}
        sim.place_at(SCREEN.right - 10, FLOOR)
        sim.set_state("walk", now=clock())
        sim.speak(sim.character.lines.greeting)
        sim.call()
        rows = []
        for tick in range(sc["ticks"]):
            clock.now += TICK
            for action in sc["script"].get(tick, []):
                perform(sim, action, clock())
            playing = sim.story.playing if sim.story is not None else None
            if sim.choice_pending and playing is not None and playing.id in picks:
                sim.choose(picks[playing.id], clock())
            sim.step(clock(), SCREEN, sc["idle"](tick))
            events, rec.events = rec.events, []
            rows.append(
                [
                    tick,
                    sim.state,
                    sim.x,
                    sim.y,
                    sim.dir,
                    sim.flip,
                    sim.frame_i,
                    sim.anim_ms,
                    round(sim.blink_until - clock(), 3),
                    len(sim.hearts),
                    round(sim.hearts[0].x, 6) if sim.hearts else None,
                    events,
                ]
            )
        out[sc["name"]] = rows
    return out


def compare(old, new, verbose=True):
    """逐场景逐拍比对。完全一致返回 True。每个场景只报第一处差异。"""
    same = True
    for name, rows in new.items():
        if name.startswith("_"):
            continue
        base = old.get(name)
        if base is None:
            print(f"  缺场景  {name}：旧轨迹里没有")
            same = False
            continue
        if len(base) != len(rows):
            print(f"  拍数不同 {name}：{len(base)} → {len(rows)}")
            same = False
            continue
        diff = next(((a, b) for a, b in zip(base, rows) if a != b), None)
        if diff is None:
            if verbose:
                print(f"  一致    {name}（{len(rows)} 拍）")
            continue
        same = False
        a, b = diff
        changes = "；".join(f"{field} {x!r} → {y!r}" for field, x, y in zip(FIELDS, a, b) if x != y)
        print(f"  差异    {name}：{changes}")
    return same


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    parser = argparse.ArgumentParser(description="记录和比对桌宠的行为轨迹")
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="录一份轨迹")
    rec.add_argument("out", nargs="?", default="build/behavior-trace.json")
    rec.add_argument(
        "--plain",
        action="store_true",
        help="关掉心情和起跳预备对行为的影响（用来和更早的基准对比）",
    )
    cmp_ = commands.add_parser("compare", help="比对两份轨迹")
    cmp_.add_argument("old")
    cmp_.add_argument("new")
    args = parser.parse_args(argv)

    if args.command == "record":
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = record(plain=args.plain)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        ticks = sum(len(rows) for name, rows in data.items() if not name.startswith("_"))
        print(f"已记录 {len(SCENARIOS)} 个场景、{ticks} 拍 → {path}")
        return 0

    same = compare(load(args.old), load(args.new))
    print("行为完全一致" if same else "行为有差异，见上面的每一处")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
