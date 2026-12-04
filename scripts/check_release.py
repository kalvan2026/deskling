#!/usr/bin/env python3
"""发布前检查：tag、代码里的版本号、CHANGELOG 三者对得上吗。

    python scripts/check_release.py v0.1.0

三项都一致时退出码为 0，否则逐条说明哪里不一致。发布流程
和 .github/workflows/release.yml 都会跑它。
"""

import argparse
import re
import sys
from pathlib import Path

# Windows 控制台默认 ANSI 代码页（cp1252/cp936），打不出 ✓ 和中文；CI 的
# stdout 是管道时同样如此。切成 UTF-8，让核对结果能正常打印。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling import VERSION  # noqa: E402

CHANGELOG = ROOT / "CHANGELOG.md"


def base_version(version: str) -> str:
    """去掉预发布后缀：0.1.0.dev0 -> 0.1.0。"""
    return re.match(r"\d+(?:\.\d+){0,3}", version).group(0)


def changelog_has(version: str) -> bool:
    if not CHANGELOG.is_file():
        return False
    pattern = re.compile(rf"^##\s+\[?v?{re.escape(version)}(?:\]|\s|$)", re.M)
    return pattern.search(CHANGELOG.read_text(encoding="utf-8")) is not None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="发布前检查")
    parser.add_argument(
        "tag", nargs="?", help="git tag，比如 v0.1.0；省略时只检查版本号和 CHANGELOG"
    )
    args = parser.parse_args(argv)

    problems = []
    if base_version(VERSION) != VERSION:
        problems.append(
            f"代码里的版本号 {VERSION} 带着预发布后缀，正式发布应该是 {base_version(VERSION)}。"
            "改 src/deskling/__init__.py 里的 VERSION（不要手动改 pyproject.toml，"
            "它跟着这个走）。"
        )
    release = base_version(VERSION)
    if args.tag is not None:
        tag_version = args.tag[1:] if args.tag.startswith("v") else args.tag
        if tag_version != VERSION:
            problems.append(f"tag 是 {args.tag}，代码里的版本号是 {VERSION}。两者应该一致。")
    if not changelog_has(release):
        problems.append(
            f"CHANGELOG.md 里找不到 {release} 的条目（要有一行「## [{release}] - 日期」）。"
        )

    for problem in problems:
        print("✗ " + problem, file=sys.stderr)
    if problems:
        return 1
    print(f"✓ 版本号 {VERSION}，tag {args.tag or '（未提供）'}，CHANGELOG 都对得上")
    return 0


if __name__ == "__main__":
    sys.exit(main())
