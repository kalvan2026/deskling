#!/usr/bin/env python3
"""发布前检查：tag、代码里的版本号、CHANGELOG 三者对得上吗。

    python scripts/check_release.py v0.1.0

三项都一致时退出码为 0，否则逐条说明哪里不一致。发布流程
和 .github/workflows/release.yml 都会跑它。

这个 tag 已经打在本地的话，会连它指向的那个提交一起核对：推上去以后
CI 查的是那个提交，不是手边的工作区。所以打完 tag 再跑一遍。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Windows 控制台默认 ANSI 代码页（cp1252/cp936），打不出 ✓ 和中文；CI 的
# stdout 是管道时同样如此。切成 UTF-8，让核对结果能正常打印。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = "src/deskling/__init__.py"
CHANGELOG = "CHANGELOG.md"

# 只认 __init__.py 里顶格的 VERSION = "..." 这一行：等号右边是单独一个字符串，后面顶多跟一句
# 注释。不 import：那要执行一遍代码，同一秒里把文件改回同样长度的内容时，
# 还会读到旧的字节码。
VERSION_LINE = re.compile(r'^VERSION\s*=\s*["\']([^"\'\s]+)["\']\s*(?:#.*)?$', re.M)


def base_version(version: str) -> str:
    """去掉预发布后缀：0.1.0.dev0 -> 0.1.0。"""
    return re.match(r"\d+(?:\.\d+){0,3}", version).group(0)


def version_in(source: str) -> str | None:
    """从 __init__.py 的源码里读 VERSION，读不到返回 None。"""
    found = VERSION_LINE.search(source)
    return found.group(1) if found else None


def changelog_has(changelog: str, version: str) -> bool:
    pattern = re.compile(rf"^##\s+\[?v?{re.escape(version)}(?:\]|\s|$)", re.M)
    return pattern.search(changelog) is not None


def problems_in(version: str | None, tag: str | None, changelog: str) -> list[str]:
    """给一个版本号、一个 tag 名和一份 CHANGELOG 全文，哪里对不上，一条一句。"""
    if version is None:
        return [f'{VERSION_FILE} 里读不到 VERSION（要有一行 VERSION = "0.1.0"）。']

    found = []
    if base_version(version) != version:
        found.append(
            f"代码里的版本号 {version} 带着预发布后缀，正式发布应该是 {base_version(version)}。"
            f"改 {VERSION_FILE} 里的 VERSION（不要手动改 pyproject.toml，"
            "它跟着这个走）。"
        )
    if tag is not None:
        tag_version = tag[1:] if tag.startswith("v") else tag
        if tag_version != version:
            found.append(f"tag 是 {tag}，代码里的版本号是 {version}。两者应该一致。")
    if not changelog_has(changelog, base_version(version)):
        found.append(
            f"CHANGELOG.md 里找不到 {base_version(version)} 的条目"
            f"（要有一行「## [{base_version(version)}] - 日期」）。"
        )
    return found


def read(path: str) -> str:
    """工作区里的一个文本文件；读不到当作空的。"""
    try:
        return (ROOT / path).read_text(encoding="utf-8")
    except OSError:
        return ""


def git(*args: str) -> str | None:
    """跑一条只读的 git 命令，返回它的输出；没有 git、出错、超时都返回 None。"""
    try:
        done = subprocess.run(
            ["git", "-C", str(ROOT), *args],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", errors="replace")


def tag_commit(tag: str) -> str | None:
    """这个 tag 指向哪个提交；本地没打这个 tag，或者拿不到，返回 None。

    带上 refs/tags/ 前缀去查，tag 名就不会被 git 当成选项。
    """
    commit = git("rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}")
    return commit.strip() if commit else None


def in_commit(commit: str, path: str) -> str | None:
    """提交里的一个文件；这个提交里没有它，返回 None。"""
    return git("show", f"{commit}:{path}")


def differs_from(commit: str, path: str) -> bool | None:
    """手边这个文件和提交里的不一样吗；git 出错时说不准，返回 None。"""
    try:
        done = subprocess.run(
            ["git", "-C", str(ROOT), "diff", "--quiet", commit, "--", path],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode not in (0, 1):
        return None
    return done.returncode == 1


def tag_problems(tag: str, commit: str | None) -> list[str]:
    """照着 tag 指向的那个提交再对一遍。

    CI 跑在这个提交上，所以手边的文件都对还不够：提交里的版本号和更新日志也得对，
    手边也不能留着没进 tag 的改动。没打这个 tag 就只对了手边的文件，这里不说话。
    """
    if commit is None:
        return []

    pointed = problems_in(
        version_in(in_commit(commit, VERSION_FILE) or ""),
        tag,
        in_commit(commit, CHANGELOG) or "",
    )
    if pointed:
        return [
            f"tag {tag} 指向的提交 {commit[:7]} 里对不上（推上去以后 CI 查的就是它）：{problem}"
            for problem in pointed
        ]

    stray = [path for path in (VERSION_FILE, CHANGELOG) if differs_from(commit, path)]
    if stray:
        return [
            f"{' 和 '.join(stray)} 跟 tag {tag} 指向的提交里的不一样："
            f"手边的改动还没提交，或者不在那个提交上。先提交，再 git tag -f {tag}。"
        ]
    return []


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="发布前检查")
    parser.add_argument(
        "tag", nargs="?", help="git tag，比如 v0.1.0；省略时只检查版本号和 CHANGELOG"
    )
    args = parser.parse_args(argv)

    version = version_in(read(VERSION_FILE))
    problems = problems_in(version, args.tag, read(CHANGELOG))
    commit = None
    if args.tag is not None and not problems:
        # 手边的都对。tag 已经打了的话，照着它指向的那个提交再对一遍。
        commit = tag_commit(args.tag)
        problems = tag_problems(args.tag, commit)

    for problem in problems:
        print("✗ " + problem, file=sys.stderr)
    if problems:
        return 1
    where = f"（指向 {commit[:7]}）" if commit else ""
    print(f"✓ 版本号 {version}，tag {args.tag or '（未提供）'}{where}，CHANGELOG 都对得上")
    return 0


if __name__ == "__main__":
    sys.exit(main())
