#!/usr/bin/env python3
"""剧情校验器：写错的片段，发布之前就指出来。

    python scripts/story_check.py                     # 查内置的全部章节（严格模式）
    python scripts/story_check.py 路径/章节.json ...    # 查指定的文件
    python scripts/story_check.py --no-strict ...     # 不管叙事红线（句子长短照样查）

每个文件先用剧情引擎自己的校验（behavior/story.py 的 validate_story），再查几样
只有把几份文件放在一起才看得出来的问题：

- 引用了没人设置的标记（needs_flag / forbids_flag / if_flag / if_not_flag）
- 引用了节日表里没有的节日（trigger.festival）
- 配角还没上场就说话、退场了还在说话
- 一个片段里的选项 id 重复；选项没有记标记（选过之后它就记不住了）

严格模式（默认）多管叙事红线：让人愧疚的词、一段说太多句、不认识的字段和配角。
句子长短、引用对不对、配角在不在场上，两种模式都查。有任何问题退出码是 1，
全对是 0，找不到文件是 2。

纯检查：不读存档、不联网、不需要窗口。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterable, List, Mapping, Sequence, Set, Tuple

# Windows 控制台默认 ANSI 代码页，打不出中文；stdout 是管道时也一样。切成 UTF-8。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling.behavior.festivals import FestivalEngine  # noqa: E402
from deskling.behavior.story import (  # noqa: E402
    BUILT_IN_FLAGS,
    NPCS,
    validate_story,
)

DEFAULT_DIR = ROOT / "src" / "deskling" / "resources" / "stories"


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


def festival_ids() -> Tuple[str, ...]:
    """内置节日表里的全部节日 id（只定档期、没有台词的条目也算）。"""
    engine = FestivalEngine(events=())
    engine.reload(None)
    return tuple(ev.id for ev in engine._events)  # noqa: SLF001 - 校验器要看全表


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
    return problems


def check_stories(
    files: Iterable[Path], *, strict: bool = True, festivals: Sequence[str] = ()
) -> List[str]:
    """校验几份章节文件，返回全部问题（空列表 = 全对）。

    ``festivals`` 是节日表里有的节日 id；不传就用内置的节日表。标记可以跨文件引用
    （上一章的选择，下一章拿来判断），所以几份文件要一起查。
    """
    datas: List[Tuple[str, object]] = []
    problems: List[str] = []
    for path in files:
        try:
            with open(str(path), encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            problems.append(f"{path}: 文件不存在")
            continue
        except (OSError, ValueError) as e:
            problems.append(f"{path}: 读不出来（{e}）")
            continue
        datas.append((Path(path).name, data))
    if not datas:
        return problems or ["没有可检查的剧情文件"]
    known = tuple(festivals) or festival_ids()
    flags = defined_flags(datas)
    for name, data in datas:
        problems.extend(check_data(name, data, strict=strict, festivals=known, flags=flags))
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验剧情文件（章节 JSON）")
    parser.add_argument("paths", nargs="*", help="要查的章节文件；不写就是内置的全部章节")
    parser.add_argument(
        "--no-strict",
        action="store_true",
        help="不管叙事红线（愧疚的词、一段说太多句、不认识的字段）；句子长短照样查",
    )
    args = parser.parse_args(argv)
    strict = not args.no_strict
    if args.paths:
        files: List[Path] = [Path(p).expanduser() for p in args.paths]
    else:
        files = sorted(DEFAULT_DIR.glob("*.json"))
    problems = check_stories(files, strict=strict)
    if problems:
        print(f"剧情有 {len(problems)} 处问题：")
        for issue in problems:
            print("  -", issue)
        # 文件都读到了、只是写得不对，才是「剧情有问题」；连文件都读不到是另一回事
        unreadable = any(("文件不存在" in p) or ("读不出来" in p) for p in problems)
        return 2 if unreadable or not files else 1
    beats = 0
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        beats += len(data.get("beats") or ()) if isinstance(data, Mapping) else 0
    mode = "严格模式" if strict else "不查叙事红线"
    print(f"剧情检查通过：{len(files)} 个文件，{beats} 个片段（{mode}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
