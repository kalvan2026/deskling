#!/usr/bin/env python3
"""剧情工具：校验剧情文件、列出每个片段什么时候讲、离屏预览一段剧情。

    python scripts/story_check.py                       # 查内置的全部章节（严格模式）
    python scripts/story_check.py 路径/章节.json ...      # 查指定的文件
    python scripts/story_check.py --no-strict ...       # 不管叙事红线（句子长短照样查）
    python scripts/story_check.py list [路径 ...]        # 每个片段什么时候讲、讲什么
    python scripts/story_check.py preview 片段id [路径 ...]   # 不开程序，把一段放一遍

不带子命令就是校验（``make lint`` 里跑的就是它）。每个子命令有自己的说明，例如
``python scripts/story_check.py preview -h``。写剧情的步骤见 ``docs/MAKE_STORY.md``，
每个字段是什么意思见 ``docs/EXTENSION.md`` 的「剧情」一节。

校验（``check``）：每个文件先用剧情引擎自己的校验（``behavior/story.py`` 的
``validate_story``），再查几样只有把几份文件放在一起才看得出来的问题：

- 引用了没人设置的标记（needs_flag / forbids_flag / if_flag / if_not_flag）
- 引用了节日表里没有的节日（trigger.festival）
- characters / except_characters 里写了没登记的角色 id（那样哪只桌宠都看不到这一段）
- 片段 id 在两份文件里重复（进度记的是 id，所有章节里不能重复）
- after_beat 指向了不存在的片段，或者指向本章后面的一段（永远轮不到）
- 配角还没上场就说话、退场了还在说话
- 一个片段里的选项 id 重复；选项没有记标记（选过之后它就记不住了）

严格模式（默认）多管叙事红线：让人愧疚的词、一段说太多句、不认识的字段和配角，
还有选项的字放不进药丸（真机上会被省略成「…」）。
句子长短、引用对不对、配角在不在场上，两种模式都查。有任何问题退出码是 1，
全对是 0，找不到文件是 2。

列出（``list``）：按章、按顺序打印每个片段的触发条件、分支用到的标记、句数、
选项会记下什么，外加章末悬念。只是把数据念一遍，不猜哪一段「会先放」。

预览（``preview``）：用剧情引擎和真的桌宠窗口把一段剧情离屏放一遍，终端里按时间线
打印「动作 + 台词 + 旁白/选项」，需要的话每一帧存成 PNG。不读存档、不联网、不出声。

校验和列出不需要窗口；预览要用 PySide6（程序本来就带着），所以到用的时候才加载它。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

# Windows 控制台默认 ANSI 代码页，打不出中文；stdout 是管道时也一样。切成 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling.behavior.festivals import Festival, FestivalEngine  # noqa: E402
from deskling.behavior.story import (  # noqa: E402
    BUILT_IN_FLAGS,
    NPCS,
    Beat,
    Story,
    _text,  # 选项的文字「要的语言没写就回退」，和引擎同一个规矩
    parse_story,
    validate_story,
)
from deskling.characters import ids as character_ids  # noqa: E402

DEFAULT_DIR = ROOT / "src" / "deskling" / "resources" / "stories"
SUBCOMMANDS = ("check", "list", "preview")
MOMENT_NAMES = {"startup": "刚开机走进来", "return": "你刚回来", "rest": "你歇下来的时候"}

# 选项写在脚边的小药丸里（ui/choice_bubble.py）：药丸最宽多少、字两边各留多少、字是几号，
# 都写在那边。这里抄一份——校验不开窗口、不加载 Qt，import 不了它；两处要一致，
# tests/test_story_preview.py 拿真字体对过。药丸里放不下的字，真机上会被省略成「你早就是这儿…」。
PILL_MAX_W = 150
PILL_PAD_X = 18
PILL_FONT_PT = 13
PILL_ROOM = (PILL_MAX_W - 2 * PILL_PAD_X - 2) / (PILL_FONT_PT * 96 / 72)  # ≈ 6.46 个汉字宽

# 一个拉丁字母大概多宽（一个汉字宽的几成）。是按 macOS 的界面字体一个一个字符量出来、再往上取的，
# 所以在它上头估出来只宽不窄：说放不下的，多半真放不下。别的平台字体宽窄不一，比它还宽的字体
# （很少见）下拉丁字母会估少几个百分点。拿不准就用 preview 在那台机器上量：它量的是真字体。
_PILL_WIDTHS = (
    ("W%", 1.0),
    ("mM@", 0.9),
    ("wGOQ&", 0.78),
    ("cehksxJ", 0.57),
    ("vyz", 0.5),
    ("jfrt !()[]{}", 0.38),
    ("ilI.,:;'", 0.27),
)
_PILL_UPPER = 0.74  # 其余大写字母
_PILL_REST = 0.61  # 其余：小写字母、数字、别的符号


def pill_ems(text: str) -> float:
    """这句选项的字大概几个汉字宽。汉字（还有全角标点、emoji）在哪种界面字体里都正好一个
    字宽，这部分是准的；拉丁字母是估的，只宽不窄——估出来放不下的多半真放不下。拿不准就用
    preview 看一眼：对照图里药丸上的字，就是真机上的样子。"""
    total = 0.0
    for ch in text:
        if unicodedata.east_asian_width(ch) in "WFA":
            total += 1.0
            continue
        for chars, width in _PILL_WIDTHS:
            if ch in chars:
                total += width
                break
        else:
            total += _PILL_UPPER if ch.isupper() else _PILL_REST
    return total


# ---------------------------------------------------------------- 读文件
def story_files(paths: Sequence[str] = ()) -> List[Path]:
    """要处理的章节文件：给的是文件就是它，给的是目录就是里面全部 ``*.json``；
    什么都没给就是内置的全部章节。"""
    if not paths:
        return sorted(DEFAULT_DIR.glob("*.json"))
    files: List[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            files.extend(sorted(path.glob("*.json")))
        else:
            files.append(path)
    return files


def load_datas(
    files: Iterable[Path],
) -> Tuple[List[Tuple[str, object]], List[Tuple[str, str]]]:
    """读几份章节 JSON：``([(文件名, 数据), ...], [(路径, 读不了的原因), ...])``。

    几份文件的文件名重了（两个目录里各有一个同名的）就用整个路径：报问题的时候
    才分得清是哪一份，「是不是同一章」也才判得对。读不了的文件带着你给它的那个路径
    （找文件要照着它敲），名字单独放一处，不从报错的那句话里往回抠——Windows 的
    路径里本来就有冒号。"""
    files = list(files)
    names = [path.name for path in files]

    def name_of(path: Path) -> str:
        return path.name if names.count(path.name) == 1 else str(path)

    loaded: List[Tuple[str, object]] = []
    problems: List[Tuple[str, str]] = []
    for path in files:
        try:
            with open(str(path), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            problems.append((str(path), "文件不存在"))
            continue
        except ValueError as e:
            # JSON 写坏了：只说第几行第几列（Python 报的原话末尾还跟着一个字符数，多余）
            if isinstance(e, json.JSONDecodeError):
                reason = f"{e.msg}: line {e.lineno} column {e.colno}"
            else:
                reason = str(e)
            problems.append((str(path), f"读不出来（{reason}）"))
            continue
        except OSError as e:
            problems.append((str(path), f"读不出来（{e}）"))
            continue
        loaded.append((name_of(path), data))
    return loaded, problems


def open_stories(files: Iterable[Path], lang: str = "zh") -> Tuple[List[Story], List[str]]:
    """把几份章节文件解析成引擎用的 ``Story``（和程序开机时读的是同一个函数）。
    读不出来、解析不出片段的文件，名字放在第二项里。"""
    stories: List[Story] = []
    skipped: List[str] = []
    datas, problems = load_datas(files)
    skipped.extend(name for name, _reason in problems)
    for name, data in datas:
        story = parse_story(data, lang)
        if story is None:
            skipped.append(name)
        else:
            stories.append(story)
    return stories, skipped


# ---------------------------------------------------------------- 校验
def _flags(value: object) -> List[str]:
    """标记字段写成字符串或字符串数组都行。"""
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if isinstance(v, str) and v.strip()]
    return []


def _steps(data: object) -> Iterable[Tuple[str, Mapping]]:
    """(位置, 这一步)。位置写成人能找到的样子：``beats[1] ch2_edge.scene[3]``。"""
    beats = data.get("beats") if isinstance(data, Mapping) else None
    for bi, raw in enumerate(beats if isinstance(beats, list) else ()):
        if not isinstance(raw, Mapping):
            continue
        prefix = f"beats[{bi}] {raw.get('id', '')}".rstrip()
        scene = raw.get("scene")
        for si, step in enumerate(scene if isinstance(scene, list) else ()):
            if isinstance(step, Mapping):
                yield f"{prefix}.scene[{si}]", step


def festival_table() -> Tuple[Festival, ...]:
    """内置节日表里的全部节日（只定档期、没有台词的条目也算）。只读内置的表，不碰主目录。"""
    engine = FestivalEngine(events=())
    engine.reload(None)
    return tuple(engine._events)  # noqa: SLF001 - 校验器要看全表


def festival_ids() -> Tuple[str, ...]:
    """内置节日表里的全部节日 id。"""
    return tuple(ev.id for ev in festival_table())


def defined_flags(datas: Sequence[Tuple[str, object]]) -> Set[str]:
    """这几份文件里的选项会记下的标记，加上引擎自己会记的里程碑。"""
    out: Set[str] = set(BUILT_IN_FLAGS)
    for _name, data in datas:
        for _where, step in _steps(data):
            for choice in step.get("choices") or ():
                if isinstance(choice, Mapping):
                    out.update(_flags(choice.get("flag")))
    return out


def check_data(
    name: str, data: object, *, strict: bool, festivals: Sequence[str], flags: Set[str]
) -> List[str]:
    """校验一份章节 JSON，返回全部问题（空列表 = 全对）。"""
    problems: List[str] = [f"{name}: {issue}" for issue in validate_story(data, strict=strict)]
    if not isinstance(data, Mapping):
        return problems
    beats = data.get("beats")
    trigger_flags: List[Tuple[str, str]] = []
    for bi, raw in enumerate(beats if isinstance(beats, list) else ()):
        if not isinstance(raw, Mapping):
            continue
        where = f"{name}: beats[{bi}] {raw.get('id', '')}".rstrip()
        trigger = raw.get("trigger")
        if isinstance(trigger, Mapping):
            festival = str(trigger.get("festival") or "").strip()
            if festival and festival not in festivals:
                problems.append(f"{where}.trigger.festival: 节日表里没有 '{festival}'")
            # 角色 id 写错了，这一段就没有哪只桌宠看得到：写错了要报出来
            known_characters = character_ids()
            for key in ("characters", "except_characters"):
                for cid in _flags(trigger.get(key)):
                    if cid not in known_characters:
                        problems.append(
                            f"{where}.trigger.{key}: 不认识的角色 '{cid}'"
                            f"（有的是：{'、'.join(known_characters)}）"
                        )
            trigger_flags.extend((where, flag) for flag in _flags(trigger.get("needs_flag")))
            trigger_flags.extend((where, flag) for flag in _flags(trigger.get("forbids_flag")))
    for where, flag in trigger_flags:
        if flag not in flags:
            problems.append(f"{where}.trigger: 没有哪一步会记下标记 '{flag}'")

    on_stage: Set[str] = set()  # 这一刻在台上的配角
    seen_choices: Set[str] = set()  # 一个片段里的选项 id
    current_beat = ""
    for where, step in _steps(data):
        name_text = where.split(".scene")[0]
        if name_text != current_beat:
            current_beat, seen_choices, on_stage = name_text, set(), set()
        kind = str(step.get("do") or "idle")
        npc = str(step.get("npc") or "").strip()
        if not npc and (kind in ("npc_enter", "npc_exit") or step.get("who") == "snail"):
            npc = "snail"
        if kind == "npc_enter":
            on_stage.add(npc)
        elif kind == "npc_exit":
            on_stage.discard(npc)
        if step.get("who") == "snail" and "snail" not in on_stage:
            problems.append(f"{name}: {where}: 配角还没上场（或者已经退场）就在说话")
        for key in ("if_flag", "if_not_flag"):
            if key not in step:
                continue
            for flag in _flags(step.get(key)):
                if flag not in flags:
                    problems.append(f"{name}: {where}.{key}: 没有哪一步会记下标记 '{flag}'")
        for ci, choice in enumerate(step.get("choices") or ()):
            if not isinstance(choice, Mapping):
                continue
            cid = str(choice.get("id") or "").strip()
            if cid in seen_choices:
                problems.append(f"{name}: {where}.choices[{ci}]: 这个片段里选项 id '{cid}' 重复了")
            seen_choices.add(cid)
            if not _flags(choice.get("flag")):
                problems.append(f"{name}: {where}.choices[{ci}]: 没写 flag，选过之后它记不住")
        if not strict:
            continue
        if npc and npc not in NPCS:
            problems.append(f"{name}: {where}.npc: 不认识的配角 '{npc}'")
        for ci, choice in enumerate(step.get("choices") or ()):
            if not isinstance(choice, Mapping):
                continue
            # 中文界面、英文界面各看到哪一句（要的语言没写就回退）。同一句两种界面都在放，只报一次
            shown: Dict[str, List[str]] = {}
            for lang in ("zh", "en"):
                label = _text(choice.get("label"), lang)
                if label:
                    shown.setdefault(label, []).append(lang)
            for label, langs in shown.items():
                if pill_ems(label) <= PILL_ROOM:
                    continue
                part = {("zh",): ".zh", ("en",): ".en"}.get(tuple(langs), "")
                problems.append(
                    f"{name}: {where}.choices[{ci}].label{part}: 「{label}」太长了，选项的药丸里"
                    "放不下，真机上会被省略成「…」（汉字最多 6 个，英文十个字母上下）"
                )
    return problems


def check_order(name: str, data: object, where_of: Mapping[str, Tuple[str, int]]) -> List[str]:
    """``after_beat`` 指得到吗：指向的片段要在（这几份文件里的任何一份），而且不能是
    本章排在它后面的一段——那样两段互相等，谁也放不了。``where_of`` 是片段 id 到
    (所在文件, 是文件里的第几个片段)。"""
    out: List[str] = []
    beats = data.get("beats") if isinstance(data, Mapping) else None
    for bi, raw in enumerate(beats if isinstance(beats, list) else ()):
        if not isinstance(raw, Mapping):
            continue
        trigger = raw.get("trigger")
        if not isinstance(trigger, Mapping):
            continue
        where = f"{name}: beats[{bi}] {raw.get('id', '')}".rstrip()
        for target in _flags(trigger.get("after_beat")):
            at = where_of.get(target)
            if at is None:
                out.append(f"{where}.trigger.after_beat: 没有哪一段叫 '{target}'")
            elif at[0] == name and at[1] >= bi:
                out.append(
                    f"{where}.trigger.after_beat: '{target}' 排在本片段后面（或者就是它自己），"
                    "永远轮不到"
                )
    return out


def check_stories(
    files: Iterable[Path], *, strict: bool = True, festivals: Sequence[str] = ()
) -> List[str]:
    """校验几份章节文件，返回全部问题（空列表 = 全对）。

    ``festivals`` 是节日表里有的节日 id；不传就用内置的节日表。标记和 ``after_beat``
    可以跨文件引用（上一章的选择，下一章拿来判断），所以几份文件要一起查：引用了
    没带来查的那一章里的东西，会报「没有」；片段 id 在这几份文件里也要都不一样。
    接在内置章节后面写的，把内置的几章一起带上。
    """
    datas, unreadable = load_datas(files)
    problems: List[str] = [f"{path}: {reason}" for path, reason in unreadable]
    if not datas:
        return problems or ["没有可检查的剧情文件"]
    known = tuple(festivals) or festival_ids()
    flags = defined_flags(datas)
    where_of: Dict[str, Tuple[str, int]] = {}
    for name, data in datas:
        beats = data.get("beats") if isinstance(data, Mapping) else None
        for bi, raw in enumerate(beats if isinstance(beats, list) else ()):
            bid = str(raw.get("id") or "").strip() if isinstance(raw, Mapping) else ""
            if not bid:
                continue
            first = where_of.setdefault(bid, (name, bi))
            if first[0] != name:
                # 同一份文件里重复的，validate_story 已经报过
                problems.append(
                    f"{name}: beats[{bi}] {bid}: 片段 id 和 {first[0]} 里的重复了"
                    "（所有章节里不能重复：进度记的是它）"
                )
    for name, data in datas:
        problems.extend(check_data(name, data, strict=strict, festivals=known, flags=flags))
        problems.extend(check_order(name, data, where_of))
    return problems


def run_check(args: argparse.Namespace) -> int:
    strict = not args.no_strict
    files = story_files(args.paths)
    problems = check_stories(files, strict=strict)
    if problems:
        print(f"剧情有 {len(problems)} 处问题：")
        for issue in problems:
            print("  -", issue)
        # 文件都读到了、只是写得不对，才是「剧情有问题」；连文件都读不到是另一回事
        unreadable = any(("文件不存在" in p) or ("读不出来" in p) for p in problems)
        return 2 if unreadable or not files else 1
    beats = 0
    datas, _unreadable = load_datas(files)
    for _name, data in datas:
        beats += len(data.get("beats") or ()) if isinstance(data, Mapping) else 0
    mode = "严格模式" if strict else "不查叙事红线"
    print(f"剧情检查通过：{len(files)} 个文件，{beats} 个片段（{mode}）")
    return 0


# ---------------------------------------------------------------- 列出
def _num(value: float) -> str:
    return f"{value:g}"


def named_beat(stories: Sequence[Story], beat_id: str) -> str:
    """``「标题」（id）``；这几份文件里找不到这一段，就只有 id。"""
    for story in stories:
        for beat in story.beats:
            if beat.id == beat_id:
                return f"「{beat.title}」（{beat.id}）"
    return f"「{beat_id}」"


def trigger_conditions(
    beat: Beat,
    stories: Sequence[Story],
    festivals: Sequence[Festival] = (),
    *,
    first: bool = False,
) -> List[str]:
    """把这个片段的触发条件念成人话，一条一件。``first``：它是本章的第一段
    （那样 ``gap_days`` 不起作用）。"""
    out: List[str] = []
    if beat.after_minutes:
        out.append(f"陪着满 {_num(beat.after_minutes)} 分钟")
    if beat.after_days:
        out.append(f"领养满 {beat.after_days} 天")
    if beat.after_beat:
        names = "、".join(named_beat(stories, target) for target in beat.after_beat)
        later = f"，再隔 {beat.gap_days} 天" if beat.gap_days else ""
        out.append(f"看过{names}之后{later}")
    elif beat.gap_days and not first:
        out.append(f"离上一段隔 {beat.gap_days} 天")
    if beat.needs_flag:
        out.append(f"要有标记 {beat.needs_flag}")
    if beat.forbids_flag:
        out.append(f"有标记 {beat.forbids_flag} 就不放")
    if beat.festival:
        event = next((ev for ev in festivals if ev.id == beat.festival), None)
        if event is None:
            out.append(f"只在节日 {beat.festival} 那几天（节日表里没有这个节）")
        else:
            out.append(f"只在「{event.name}」那几天（{event.start} ~ {event.end}）")
    if beat.avoid_festival:
        out.append("有节日在档的那几天不排，让节日的话先说")
    if beat.hours:
        out.append(f"只在 {beat.hours}")
    if beat.min_level:
        out.append(f"羁绊到第 {beat.min_level} 级才讲")
    if beat.characters:
        out.append("只给这几只放：" + "、".join(beat.characters))
    if beat.except_characters:
        out.append("这几只不放：" + "、".join(beat.except_characters))
    return out


def _spoken_steps(beat: Beat) -> int:
    """这一段一共写了多少句（分岔的都算上；带选项的那一步算一句：选了它会回一句）。"""
    return sum(1 for step in beat.steps if step.say or step.choices)


def _step_gates(step) -> str:
    """这一步凭什么标记才放 / 不放，念成一句话；没有条件就是空串。"""
    parts: List[str] = []
    if step.if_flag:
        parts.append("有 " + "、".join(step.if_flag) + " 才放")
    if step.if_not_flag:
        parts.append("有 " + "、".join(step.if_not_flag) + " 就跳过")
    return "；".join(parts)


def format_listing(
    stories: Sequence[Story],
    festivals: Sequence[Festival] = (),
    *,
    lines: bool = False,
    lang: str = "zh",
) -> str:
    """``list`` 打印的全部内容。单独成一个函数，方便测试和别处复用。"""
    total = sum(len(story.beats) for story in stories)
    out: List[str] = [f"{len(stories)} 章，{total} 个片段。", ""]
    out.append("哪一段都一样：它睡着、被拎着、专注里、免打扰时段的时候不放；")
    out.append("正放着一段的时候不开新的。下面只列每一段自己另外要满足的条件。")
    for story in stories:
        out.append("")
        out.append(f"{story.id}  {story.title}（{len(story.beats)} 段）")
        if story.signal is not None:
            sig = story.signal
            out.append(
                f"  章末悬念：看过{named_beat(stories, sig.after)}之后、"
                f"下一章（{sig.until} 开头的片段）开讲之前，"
                f"只在 {sig.hours} 它偶尔朝那边听一听（只是画面，不说话）"
            )
        for index, beat in enumerate(story.beats):
            out.append(f"  {beat.id}  {beat.title}")
            moments = "、".join(MOMENT_NAMES.get(m, m) for m in beat.moments)
            out.append(f"    时刻：{moments}")
            conditions = trigger_conditions(beat, stories, festivals, first=index == 0)
            if conditions:
                out.append("    还要：" + "；".join(conditions))
            flags: List[str] = []
            for step in beat.steps:
                flags.extend(step.if_flag)
                flags.extend(step.if_not_flag)
            gates = f"；按标记走的步骤 {len(set(flags))} 处" if flags else ""
            out.append(f"    内容：{len(beat.steps)} 步，写了 {_spoken_steps(beat)} 句{gates}")
            if beat.recap:
                out.append(f"    跳过它的话，下一段开讲前先补一句：「{beat.recap}」")
            for step in beat.steps:
                if step.give:
                    item = story.items.get(step.give)
                    label = f"{item.emoji} {item.label(lang)}".strip() if item else ""
                    out.append(f"    送你：{step.give}" + (f"（{label}）" if label else ""))
                for choice in step.choices:
                    flag = f" → 记下标记 {choice.flag}" if choice.flag else "（不记标记）"
                    reply = f"，它回「{choice.reply}」" if choice.reply else ""
                    out.append(f"    选项：{choice.id}「{choice.label}」{flag}{reply}")
            if lines:
                for si, step in enumerate(beat.steps):
                    who = "它" if step.who != "snail" else "蜗牛"
                    text = f"{who}：「{step.say}」" if step.say else "（不说话）"
                    gate = _step_gates(step)
                    out.append(
                        f"      {si}. {step.do:<10} {text}" + (f"    {gate}" if gate else "")
                    )
    out.append("")
    return "\n".join(out)


def run_list(args: argparse.Namespace) -> int:
    files = story_files(args.paths)
    stories, skipped = open_stories(files, args.lang)
    if not stories:
        print("没有可列的剧情文件：" + ("、".join(skipped) if skipped else "没给路径"))
        return 2
    text = format_listing(stories, festival_table(), lines=args.lines, lang=args.lang)
    print(text.rstrip())
    if skipped:
        print()
        print("这几份读不出片段（先跑一遍校验）：" + "、".join(skipped))
        return 1
    return 0


# ---------------------------------------------------------------- 预览
def load_preview():
    """预览器在 ``scripts/story_preview.py``，要用到窗口（PySide6）：到这里才加载它。
    一次进程里只加载一份（测试里会一趟跑好几次预览）。"""
    name = "story_preview"
    module = sys.modules.get(name)
    if module is not None:
        return module
    path = ROOT / "scripts" / "story_preview.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - 文件在的话到不了这里
        raise RuntimeError(f"找不到预览器：{path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run_preview(args: argparse.Namespace) -> int:
    files = story_files(args.paths)
    problems = check_stories(files, strict=True)
    if problems:
        print(f"先说一句：这几份文件校验有 {len(problems)} 处问题，预览可能和想的不一样")
        for issue in problems:
            print("  -", issue)
    preview = load_preview()
    return preview.main(
        beat_id=args.beat,
        files=files,
        lang=args.lang,
        character=args.character,
        variant=args.variant,
        flags=_flags(args.flags.split(",") if args.flags else []),
        recap=args.recap,
        replay=args.replay,
        pick=_flags(args.pick.split(",") if args.pick else []),
        think=args.think,
        at=args.at,
        date=args.date,
        frames_dir=Path(args.frames).expanduser() if args.frames else None,
        sheet=Path(args.sheet).expanduser() if args.sheet else None,
        fps=args.fps,
        width=args.width,
        height=args.height,
        scale=args.scale,
    )


# ---------------------------------------------------------------- 入口
def build_parser() -> argparse.ArgumentParser:
    """命令行的样子。说明里的例子要一行一行原样打出来，所以不让 argparse 替我们折行。"""
    formatter = argparse.RawDescriptionHelpFormatter
    parser = argparse.ArgumentParser(
        prog="story_check.py",
        formatter_class=formatter,
        description="剧情工具：校验剧情文件、列出每个片段什么时候讲、离屏预览一段剧情。",
        epilog=(
            "不带子命令就是校验（make lint 和 CI 里就是这么调的）。\n"
            "写剧情的步骤看 docs/MAKE_STORY.md，每个字段的意思看 docs/EXTENSION.md 的「剧情」一节。"
        ),
    )
    sub = parser.add_subparsers(title="能做的事", dest="command")

    check = sub.add_parser(
        "check",
        formatter_class=formatter,
        help="校验剧情文件（默认：不带子命令就是它）",
        description=CHECK_HELP,
    )
    check.add_argument(
        "paths", nargs="*", help="章节文件或者放着它们的目录；不写就是内置的全部章节"
    )
    check.add_argument(
        "--no-strict",
        action="store_true",
        help="不管叙事红线（愧疚的词、一段说太多句、不认识的字段、选项的字太长）；句子长短照样查",
    )

    listing = sub.add_parser(
        "list",
        formatter_class=formatter,
        help="列出每个片段什么时候讲、讲什么",
        description=LIST_HELP,
    )
    listing.add_argument("paths", nargs="*", help="章节文件或者目录；不写就是内置的全部章节")
    listing.add_argument("--lang", choices=("zh", "en"), default="zh", help="标题和台词用哪种语言")
    listing.add_argument(
        "--lines", action="store_true", help="连每一步的动作和台词也列出来（按标记走的会标出来）"
    )

    preview = sub.add_parser(
        "preview",
        formatter_class=formatter,
        help="不开程序，把一段剧情离屏放一遍",
        description=PREVIEW_HELP,
    )
    preview.add_argument("beat", help="片段 id（list 里看得到），例如 ch4_stay")
    preview.add_argument("paths", nargs="*", help="章节文件或者目录；不写就是内置的全部章节")
    preview.add_argument("--lang", choices=("zh", "en"), default="zh", help="台词用哪种语言")
    preview.add_argument(
        "--character", default="", help="哪只桌宠来演（角色 id）；不写就是程序默认的那只"
    )
    preview.add_argument("--variant", default="", help="形态（m / f）；不写就用这只的第一个形态")
    preview.add_argument(
        "--flags", default="", help="它已有的标记，逗号隔开（春节篇、上一章的选择记下的）"
    )
    preview.add_argument(
        "--recap", action="store_true", help="当作本章前面的片段你都跳过了：开讲前先补前情"
    )
    preview.add_argument("--replay", action="store_true", help="当作从菜单里回看：不显示选项")
    preview.add_argument(
        "--pick",
        default="",
        help="每一组选项点哪个（选项 id，按出现的先后，逗号隔开）；不写都点第一个；"
        "写 none 就一直不点",
    )
    preview.add_argument(
        "--think",
        type=float,
        default=3.0,
        help="选项冒出来之后想几秒再点（默认 3；想太久就是到点没选）",
    )
    preview.add_argument("--at", default="18:00", help="它的钟几点（HH:MM，默认傍晚六点）")
    preview.add_argument(
        "--date",
        default="",
        help="哪一天，写成「月-日」（MM-DD）；不写就是一个不过节的平常日子。看节日篇的时候用",
    )
    preview.add_argument(
        "--frames", default="", help="把每一帧存成 PNG 到这个目录（一段一个子目录，外加时间线）"
    )
    preview.add_argument("--sheet", default="", help="每一步截一帧，拼成一张对照图存成这个 PNG")
    preview.add_argument("--fps", type=int, default=8, help="每秒几帧（默认 8）")
    preview.add_argument("--width", type=int, default=640, help="虚拟屏幕多宽（默认 640）")
    preview.add_argument("--height", type=int, default=360, help="虚拟屏幕多高（默认 360）")
    preview.add_argument(
        "--scale", type=float, default=2.0, help="帧放大几倍存，字才清楚（默认 2）"
    )
    # main() 把参数交给子命令自己解析（原因写在那里），所以把三个子解析器带出去
    parser.commands = {"check": check, "list": listing, "preview": preview}
    return parser


CHECK_HELP = """\
校验剧情文件（章节 JSON）。退出码：全对 0，写得不对 1，文件读不到 2。

  python scripts/story_check.py                        内置的全部章节，严格模式
  python scripts/story_check.py 路径/章节.json ...       查指定的文件（可以给目录）
  python scripts/story_check.py --no-strict 路径 ...    不管叙事红线，其余照样查

接在内置章节后面写的，把内置的几章一起带上：标记和 after_beat 只在带来的文件里找，
片段 id 也要和它们的都不一样。

严格模式多管几样：让人愧疚的词、一段说太多句、不认识的字段和配角，还有选项的字放不进
脚边的小药丸（真机上会被省略成「…」）。句子长短、引用对不对、配角在不在场上，两种模式都查。
"""

LIST_HELP = """\
按章、按顺序列出每个片段：什么时候讲、还要满足什么、几步几句、选项记什么标记、
章末悬念是什么。只是把数据念一遍。

  python scripts/story_check.py list                   内置的全部章节
  python scripts/story_check.py list --lines 路径.json   连每一步的动作和台词也列出来
"""

PREVIEW_HELP = """\
用剧情引擎和真的桌宠窗口，把一段剧情离屏放一遍：终端里按时间线打印「动作 + 台词 +
旁白 / 选项」，要的话每一帧存成 PNG、或者每一步截一帧拼成对照图。
不读存档、不联网、不出声、不弹窗口。同一段每次预览一模一样。

  python scripts/story_check.py preview ch4_stay
  python scripts/story_check.py preview ch4_stay --flags spring_visit --pick home
  python scripts/story_check.py preview ch2_report --recap --sheet build/sheet.png
  python scripts/story_check.py preview ch1_first_hour --frames build/frames

开头几行先说这一段在真机上什么时候放。「放不放」的规矩这里不管：你点了名，它就放。
钟点、日子、角色、已有的标记、点哪个选项都能换（见下面的选项）。
"""


def main(argv: Optional[Sequence[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 不带子命令就是校验：make lint 和 CI 里就是这么调的
    if not argv or (argv[0] not in SUBCOMMANDS and argv[0] not in ("-h", "--help")):
        argv.insert(0, "check")
    parser = build_parser()
    if argv[0] not in SUBCOMMANDS:
        parser.parse_args(argv)  # 只剩 -h / --help：打印总说明就退出了
        return 0
    # 交给子命令自己解析，而且用 parse_intermixed_args：位置参数（文件、片段 id）
    # 写在选项后面也认。argparse 平时的解析认不出——`list a.json --lang en b.json`
    # 里的 b.json 会被当成「不认识的参数」。
    args = parser.commands[argv[0]].parse_intermixed_args(argv[1:])
    if argv[0] == "list":
        return run_list(args)
    if argv[0] == "preview":
        return run_preview(args)
    return run_check(args)


if __name__ == "__main__":
    sys.exit(main())
