"""每日台词：每天用大模型给当前角色换一批闲逛台词，保持新鲜感。

- 每个角色一个台词文件 ``lines/<角色id>.txt``，生成成功后主循环会在
  约 20 秒内热加载（LineBook 盯着文件修改时间）。
- 状态记在 ``lines/.<角色id>.last``：成功写当天日期，失败写 ``FAIL:<时间戳>``，
  1 小时内不重试。
- 没配 API Key 时什么都不做，桌宠用内置台词。
- 在后台线程里跑，不卡界面；打包后的可执行文件里也能用。

手动跑一次（不调接口，验证链路）::

    python -m deskling.ai.daily_lines --demo
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

from deskling.ai.client import AIError, chat_completion
from deskling.behavior.lines import active_time_tags
from deskling.characters.base import Character
from deskling.core import paths
from deskling.core.config import AppConfig, load_config

log = logging.getLogger(__name__)

FAIL_BACKOFF_SEC = 3600  # 失败后这么久再试
MIN_LINES = 3  # 少于这么多条就当失败
MAX_LINE_LEN = 40
STATE_SUFFIX = ".last"

DEMO_LINES = [
    "这是演示模式的一句台词",
    "配置 API Key 后就能每天自动换新台词",
    "喵，AI 台词链路通了",
    "今天也要摸鱼愉快",
]


def lines_path(home: Path, character_id: str) -> Path:
    return Path(home) / paths.LINES_DIR / (character_id + ".txt")


def state_path(home: Path, character_id: str) -> Path:
    return Path(home) / paths.LINES_DIR / ("." + character_id + STATE_SUFFIX)


def build_prompt(character: Character, count: int, now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    lt = time.localtime(now)
    today = time.strftime("%Y-%m-%d %A", lt)
    tags = active_time_tags(now)
    # 和时段有关的句子前面带上时段标签，它就只在那个时段说——凌晨三点不会冒出一句「早安」
    examples = {
        "morning": "[morning] 早安，键帽还凉着",
        "afternoon": "[afternoon] 午后容易犯困",
        "evening": "[evening] 天黑了，灯亮啦",
        "late_night": "[late_night] 这么晚还没睡呀",
        "monday": "[monday] 周一慢慢来",
        "friday": "[friday] 周五啦，松口气",
        "weekend": "[weekend] 周末慢悠悠",
    }
    example = examples.get(tags[0], "")
    return (
        f"你是一只住在程序员电脑桌面上的桌宠：{character.name}，{character.persona}\n"
        f"请生成 {count} 句它平时闲逛时会说的话，要求：\n"
        "- 每句不超过 14 个字，第一人称视角\n"
        "- 风格多样：撒娇、傲娇吐槽、鼓励、摸鱼、程序员梗（改需求、bug、上线、发版、code review）\n"
        f"- 现在是 {today} {lt.tm_hour} 点，可以有一两句贴着这个时间说"
        f"（例如「{example}」）\n"
        "- 和时间有关的句子，前面必须加时段标签，格式 [标签] 台词；"
        "标签只能用 [morning] [afternoon] [evening] [late_night] [monday] [friday] [weekend] 之一；"
        "其它句子不要带方括号\n"
        f"- 语气可爱俏皮，可以带颜文字或波浪号，可以带它的口癖「{character.catchphrase}」\n"
        "- 只输出一个 JSON 字符串数组，不要输出任何其他内容\n"
    )


def parse_lines(text: str, count: int) -> List[str]:
    """从模型回复里取出台词数组：去掉空行和超长句，去重保序，最多 count 条。"""
    m = re.search(r"\[[\s\S]*\]", text)
    if not m:
        raise AIError("回复里没有 JSON 数组", kind="protocol")
    try:
        arr = json.loads(m.group(0))
    except ValueError as e:
        raise AIError(f"台词 JSON 解析失败: {e}", kind="protocol") from None
    if not isinstance(arr, list):
        raise AIError("台词不是一个数组", kind="protocol")
    lines = [
        str(x).strip().replace("\n", " ")[:MAX_LINE_LEN]
        for x in arr
        if x is not None and str(x).strip()
    ]  # null 不算台词
    seen, uniq = set(), []
    for line in lines:
        if line not in seen:
            seen.add(line)
            uniq.append(line)
    return uniq[:count]


def _read_state(path: Path) -> str:
    try:
        with open(str(path), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def is_due(home: Path, character: Character, now: Optional[float] = None) -> bool:
    """今天这个角色还没生成过台词吗？（上次失败不到 1 小时也算不用）"""
    now = time.time() if now is None else now
    last = _read_state(state_path(home, character.id))
    if last == time.strftime("%Y-%m-%d", time.localtime(now)):
        return False
    if last.startswith("FAIL:"):
        try:
            if now - float(last[5:]) < FAIL_BACKOFF_SEC:
                return False
        except ValueError:
            pass
    return True


def write_lines(
    home: Path, character: Character, lines: List[str], now: Optional[float] = None
) -> Path:
    """写入台词文件并记下「今天生成过了」。返回台词文件路径。"""
    now = time.time() if now is None else now
    target = lines_path(home, character.id)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    tmp.replace(target)  # 原子替换，主循环不会读到写了一半的文件
    state_path(home, character.id).write_text(
        time.strftime("%Y-%m-%d", time.localtime(now)), encoding="utf-8"
    )
    return target


def _mark_fail(home: Path, character: Character, now: float) -> None:
    path = state_path(home, character.id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)  # 首次运行时 lines/ 可能还没建
        path.write_text(f"FAIL:{now:.0f}", encoding="utf-8")
    except OSError:
        log.warning("台词状态文件写不进去: %s", path, exc_info=True)


def run(
    home: Path,
    config: AppConfig,
    character: Character,
    *,
    demo: bool = False,
    chat: Optional[Callable] = None,
    now: Optional[float] = None,
    force: bool = False,
) -> Optional[List[str]]:
    """需要的话生成今天的台词。返回写入的台词；今天已经做过就返回 None。

    demo=True 时不调接口，用演示台词走一遍链路。force=True 跳过「今天做过没有」。
    chat 可以换成一个假的接口实现（测试用）。
    """
    now = time.time() if now is None else now
    chat = chat if chat is not None else chat_completion  # 调用时再取，方便替换
    home = Path(home)
    if not demo and not config.ai.configured:
        return None  # 没配 key 就不打扰
    if not force and not is_due(home, character, now):
        return None
    count = config.ai.daily_lines_count
    if demo:
        lines = list(DEMO_LINES)
    else:
        try:
            lines = parse_lines(
                chat(
                    config.ai,
                    [{"role": "user", "content": build_prompt(character, count, now)}],
                    temperature=0.95,
                    max_tokens=1024,
                ),
                count,
            )
        except AIError as e:
            log.warning("每日台词生成失败（%s）: %s", character.id, e.message)
            lines = []
        except Exception:  # noqa: BLE001
            log.exception("每日台词生成出错")
            lines = []
    if len(lines) < MIN_LINES:
        log.warning("每日台词太少（%d 条），放弃", len(lines))
        if not demo:
            _mark_fail(home, character, now)
        return None
    target = write_lines(home, character, lines, now)
    log.info("已生成 %d 条台词 -> %s", len(lines), target)
    return lines


class DailyLinesService:
    """主循环的低频维护里调用 tick()，由它决定要不要在后台生成。"""

    def __init__(self, home: Path, config: AppConfig) -> None:
        self.home = Path(home)
        self.config = config
        self._thread: Optional[threading.Thread] = None

    @property
    def enabled(self) -> bool:
        return self.config.ai.daily_lines_enabled and self.config.ai.configured

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def tick(self, character: Character, now: Optional[float] = None) -> bool:
        """需要的话拉起一个后台线程。返回这次是否拉起了。"""
        if not self.enabled or self.busy():
            return False
        if not is_due(self.home, character, now):
            return False
        thread = threading.Thread(
            target=self._worker, args=(character,), name="daily-lines", daemon=True
        )
        self._thread = thread
        thread.start()
        return True

    def _worker(self, character: Character) -> None:
        try:
            run(self.home, self.config, character)
        except Exception:  # noqa: BLE001
            log.exception("每日台词后台任务出错")


def main(argv: Optional[List[str]] = None) -> int:
    """命令行：``python -m deskling.ai.daily_lines [--demo] [--character ID]``"""
    import argparse

    parser = argparse.ArgumentParser(description="手动生成一次每日台词")
    parser.add_argument("--demo", action="store_true", help="不调接口，用演示台词")
    parser.add_argument("--character", default="cat", help="角色 id（默认 cat）")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from deskling import packs
    from deskling.characters import find

    home = paths.app_home()
    config = load_config(home)
    packs.apply(home, config.packs.enabled)  # 包里的角色（随程序发布的、设置里启用的）也要认得
    character = find(args.character)
    if character is None:
        print(f"没有 {args.character!r} 这个角色（都有谁，见 --check 输出的「角色」一行）")
        return 1
    lines = run(home, config, character, demo=args.demo, force=True)
    if lines is None:
        print("没有生成台词（看上面的日志，或检查 API Key）")
        return 1
    print(f"已生成 {len(lines)} 条台词 -> {lines_path(home, args.character)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
