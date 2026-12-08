#!/usr/bin/env python3
"""对话回复评测：50 条样例，离线过一遍解析器，或者联机问真的模型。

    python scripts/chat_eval.py                      # 离线（默认）：不联网
    python scripts/chat_eval.py --verbose            # 离线，50 条逐条列出来
    python scripts/chat_eval.py --online             # 联机：50 句话发给配置里的模型（花钱）
    python scripts/chat_eval.py --online --limit 10 --lang en
    python scripts/chat_eval.py --online --json build/chat-eval.json

样例在 tests/fixtures/chat_cases.json：每句主人可能说的话，配一条模型可能回的原文和期望的
say / action，中英都有。

离线验证的是解析器：把样例的原文喂给 parse_ai_reply，结果要和期望逐条一致（目标 100%）。
tests/test_chat_cases.py 平时跑的就是这个，改了解析器可以先在这里看一眼是哪一条变了。

联机验证的是模型和提示词：把那 50 句话逐条发给真的模型（只带系统提示词，不带历史、
不写对话记录），看它回得怎么样——是不是规范的 JSON、动作和期望一不一样、
中文问是不是中文答、平均多久。换了服务商、改了 SYSTEM_PROMPT 之后跑一次。
联机时「和期望一字不差」不作为及格线：模型回的话不会和样例相同，看的是格式、动作和语言。

联机读桌宠主目录里的配置（config.json 和环境变量，和桌宠用的是同一个 Key），也可以用
--home / --base / --model 临时指定。请求和对话走同一个客户端（deskling.ai.client），
所以服务商的地址、模型、「测试连接」看到的报错在这里都是同一套。

退出码：离线有解析不对的、联机有没拿到回复的，是 1；没配 Key、参数不对是 2。

**联机模式没有用真实 Key 验证过**：只在测试里（tests/test_chat_cases.py）用不联网的假接口
走通过。
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Callable, List, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling.ai.chat import build_system_prompt, parse_reply  # noqa: E402
from deskling.ai.client import AIError, chat_completion, where_label  # noqa: E402
from deskling.core.config import AIConfig, load_config  # noqa: E402

log = logging.getLogger(__name__)

CASES_PATH = ROOT / "tests" / "fixtures" / "chat_cases.json"
REPLY_CHARS = 100  # 离线样例的期望值是按默认的字数上限写的


def load_cases(path: Path = CASES_PATH) -> List[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["cases"]


def language_of(text: str) -> Optional[str]:
    """这句话是中文还是英文：只看有没有汉字、拉丁字母，标点不算。都没有返回 None。"""
    if any("㐀" <= ch <= "鿿" for ch in text):
        return "zh"
    return "en" if any(ch.isascii() and ch.isalpha() for ch in text) else None


@dataclasses.dataclass
class Result:
    """一条样例跑出来的结果。``error`` 空串表示拿到了回复。"""

    case: dict
    say: str = ""
    action: str = "none"
    how: str = ""  # json / salvage / plain / empty，见 deskling.ai.chat.parse_reply
    ms: int = 0
    error: str = ""

    @property
    def failed(self) -> bool:
        return bool(self.error)

    @property
    def well_formed(self) -> bool:
        """模型照格式回了：一个带 say 的 JSON 对象，不是靠容错救回来的。"""
        return not self.failed and self.how == "json"

    @property
    def action_matches(self) -> bool:
        return not self.failed and self.action == self.case["action"]

    @property
    def language_matches(self) -> bool:
        """中文问中文答、英文问英文答。"""
        asked = language_of(self.case["user"])
        return not self.failed and language_of(self.say) in (None, asked)

    @property
    def matches(self) -> bool:
        """和样例的期望一字不差：离线模式的及格线。"""
        return not self.failed and (self.say, self.action) == (
            self.case["say"],
            self.case["action"],
        )

    def as_dict(self) -> dict:
        return {
            "id": self.case["id"],
            "user": self.case["user"],
            "say": self.say,
            "action": self.action,
            "expected_say": self.case["say"],
            "expected_action": self.case["action"],
            "how": self.how,
            "ms": self.ms,
            "error": self.error,
            "well_formed": self.well_formed,
            "action_matches": self.action_matches,
            "language_matches": self.language_matches,
            "matches": self.matches,
        }


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def run_offline(cases: Sequence[dict]) -> List[Result]:
    """样例原文 → 解析器。不发任何请求。"""
    results = []
    for case in cases:
        say, action, how = parse_reply(case["raw_reply"], REPLY_CHARS)
        results.append(Result(case, say, action, how))
    return results


def run_online(
    cases: Sequence[dict],
    ai: AIConfig,
    role: str,
    persona: str,
    *,
    opener: Callable = urllib.request.urlopen,
) -> List[Result]:
    """把样例里的话逐条发给模型（一句一轮，不带历史），解析它的回复。"""
    system = build_system_prompt(role, persona, ai.reply_max_chars)
    results = []
    for case in cases:
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": case["user"]},
        ]
        started = time.perf_counter()
        try:
            text = chat_completion(
                ai,
                messages,
                temperature=0.8,
                max_tokens=ai.effective_max_tokens,
                opener=opener,
            )
        except AIError as e:  # 对话里会显示的那句提示，原样带出来
            status = f" HTTP {e.status}" if e.status else ""
            results.append(
                Result(case, ms=_elapsed_ms(started), error=f"{e.kind}{status}：{e.message}")
            )
            continue
        except Exception as e:  # noqa: BLE001 - 评测要把每一条的结果都列出来
            results.append(Result(case, ms=_elapsed_ms(started), error=f"崩了：{e!r}"))
            log.exception("评测第 %s 条出错", case["id"])
            continue
        say, action, how = parse_reply(text, ai.reply_max_chars)
        results.append(Result(case, say, action, how, _elapsed_ms(started)))
    return results


def summarize(results: Sequence[Result], *, online: bool) -> List[str]:
    """几行汇总：各占多少、错在哪。"""
    total = len(results)
    failed = [r for r in results if r.failed]
    lines = [f"一共 {total} 条"]
    if failed:
        reasons = "；".join(
            f"{why} ×{count}" for why, count in Counter(r.error for r in failed).items()
        )
        lines.append(f"没拿到回复 {len(failed)} 条：{reasons}")

    def share(flag: Callable[[Result], bool]) -> str:
        ok = sum(1 for r in results if flag(r))
        return f"{ok}/{total}（{ok * 100 / total:.0f}%）" if total else "0/0"

    if online:
        lines.append(f"格式规范（回的是 JSON）        {share(lambda r: r.well_formed)}")
        lines.append(f"动作和期望一致                {share(lambda r: r.action_matches)}")
        lines.append(f"中文问中文答、英文问英文答      {share(lambda r: r.language_matches)}")
        times = [r.ms for r in results if not r.failed]
        if times:
            lines.append(f"耗时  平均 {sum(times) // len(times)} 毫秒，最慢 {max(times)} 毫秒")
    else:
        lines.append(f"解析结果和期望一致            {share(lambda r: r.matches)}")
        kinds = Counter(r.how for r in results)
        lines.append(
            f"其中回得规范的 {kinds['json']} 条，靠容错救回来的 {kinds['salvage']} 条，"
            f"退化成原文的 {kinds['plain']} 条，没话的 {kinds['empty']} 条"
        )
    return lines


def row(result: Result) -> str:
    """一行一条。"""
    if result.failed:
        return f"{result.case['id']:<24}失败  {result.error}"
    action = (
        f"{result.action}"
        if result.action_matches
        else f"{result.action}（期望 {result.case['action']}）"
    )
    asked = language_of(result.case["user"])
    answered = language_of(result.say) or "-"
    language = answered if answered in ("-", asked) else f"{answered}（问的是 {asked}）"
    return (
        f"{result.case['id']:<24}{result.ms:>6} 毫秒  {result.how:<8}"
        f"{action:<18}{language:<10}{result.say.replace(chr(10), ' ')}"
    )


def main(argv: Optional[Sequence[str]] = None, *, opener=urllib.request.urlopen) -> int:
    """命令行入口。``opener`` 只给测试换假的用，和 deskling.ai.client.chat_completion 的同一个参数。"""
    parser = argparse.ArgumentParser(
        description="对话回复评测：50 条样例，离线过解析器（默认），或者联机问真的模型"
    )
    parser.add_argument(
        "--online", action="store_true", help="联机：发给配置里的模型（要 Key，花钱）"
    )
    parser.add_argument("--cases", type=Path, default=CASES_PATH, help="样例文件")
    parser.add_argument("--lang", choices=("zh", "en"), help="只跑中文或英文的样例")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0 是全部）")
    parser.add_argument("--character", default="cat", help="联机时用它的人设（默认 cat）")
    parser.add_argument("--home", type=Path, help="配置所在的主目录（默认和桌宠同一个）")
    parser.add_argument("--base", help="临时换接口地址")
    parser.add_argument("--model", help="临时换模型")
    parser.add_argument("--json", type=Path, help="把每一条的结果写到这个文件")
    parser.add_argument("--verbose", action="store_true", help="每一条都列出来")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    try:
        cases = load_cases(args.cases)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"样例读不出来：{args.cases}：{e}")
        return 2
    if args.lang:
        cases = [case for case in cases if language_of(case["user"]) == args.lang]
    if args.limit > 0:
        cases = cases[: args.limit]
    if not cases:
        print("没有可跑的样例")
        return 2

    dump = {"mode": "online" if args.online else "offline", "results": None}
    if not args.online:
        results = run_offline(cases)
        print("离线评测（样例原文过解析器）")
    else:
        config = load_config(args.home)
        ai = config.ai
        if args.base or args.model:
            ai = dataclasses.replace(
                ai, api_base=args.base or ai.api_base, model=args.model or ai.model
            )
        if not ai.configured:
            print("还没配 AI：设置里选一家服务商、填好 Key 再来（本地模型不用 Key）")
            return 2
        from deskling.characters import get

        character = get(args.character)
        print(f"联机评测：{ai.model}（{where_label(ai)}），人设 {character.id}")
        results = run_online(cases, ai, character.name, character.persona, opener=opener)
        dump.update(model=ai.model, where=where_label(ai))

    for line in summarize(results, online=args.online):
        print(line)
    print()
    shown = results if args.verbose else [r for r in results if r.failed or not r.matches]
    if shown:
        print("\n".join(row(r) for r in shown))
    else:
        print("没有不对的。")

    if args.json:
        dump["results"] = [r.as_dict() for r in results]
        args.json.parent.mkdir(parents=True, exist_ok=True)
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(dump, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"\n结果写到了 {args.json}")
    if args.online:
        return 1 if any(r.failed for r in results) else 0
    return 0 if all(r.matches for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
