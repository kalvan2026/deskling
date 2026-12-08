#!/usr/bin/env python3
"""从 CHANGELOG.md 抽出一个版本的说明，作为 GitHub Release 的正文。

    python scripts/release_notes.py v0.1.0

把该版本的段落写到 stdout；发布流程（.github/workflows/release.yml）用
body_path 把它交给 Release。找不到对应条目时报错退出，退出码为 1。

段落里的相对链接（比如 docs/EXTENSION.md）会补全成锚定该 tag 的
GitHub 链接——Release 页面上相对链接指不到仓库文件。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Windows 控制台默认 ANSI 代码页（cp1252/cp936），打不出中文；理由同
# scripts/check_release.py。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"


def tag_version(tag: str) -> str:
    """v0.1.0 -> 0.1.0。"""
    return tag[1:] if tag.startswith("v") else tag


def extract(changelog: str, version: str) -> str | None:
    """抽出「## [版本]」到下一个二级标题之间的段落。"""
    head = re.compile(rf"^##\s+\[?v?{re.escape(version)}(?:\]|\s|$).*", re.M)
    found = head.search(changelog)
    if found is None:
        return None
    rest = changelog[found.end() :]
    nxt = re.search(r"^##\s", rest, re.M)
    section = rest[: nxt.start()] if nxt else rest
    return section.strip()


def absolutize_links(text: str, tag: str, repo: str | None) -> str:
    """把指向仓库文件的相对链接补全成 blob 链接。

    repo 是「owner/name」；拿不到（比如没有 git remote）就原样返回。
    """
    if not repo:
        return text
    base = f"https://github.com/{repo}/blob/{tag}/"

    def repl(match: re.Match) -> str:
        target = match.group(1)
        if re.match(r"^(?:[a-z]+:|//|#)", target, re.I):
            return match.group(0)
        return f"]({base}{target})"

    return re.sub(r"\]\(([^)]+)\)", repl, text)


GITHUB_ORIGIN = re.compile(
    r"^(?:git@github\.com:|ssh://git@github\.com/|https?://(?:[^@/]+@)?github\.com/)"
    r"([^/]+/[^/]+?)(?:\.git)?/?$"
)


def repo_slug(url: str | None) -> str | None:
    """从 git remote origin 的 URL 里拿 GitHub 的「owner/name」，拿不到返回 None。

    https、带令牌的、ssh 的写法都认。不是 github.com 的地址（本地路径、
    别的托管平台）不硬拼：拼出来的链接指不到东西，不如留着相对路径。
    """
    match = GITHUB_ORIGIN.search(url or "")
    return match.group(1) if match else None


def origin_url() -> str | None:
    """git remote origin 的 URL；没有 git、没配远端都返回 None。"""
    import subprocess

    try:
        url = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            cwd=ROOT,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return url or None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="抽一个版本的 Release 说明")
    parser.add_argument("tag", help="git tag，比如 v0.1.0")
    args = parser.parse_args(argv)

    version = tag_version(args.tag)
    if not CHANGELOG.is_file():
        print("✗ 找不到 CHANGELOG.md。", file=sys.stderr)
        return 1
    notes = extract(CHANGELOG.read_text(encoding="utf-8"), version)
    if notes is None:
        print(
            f"✗ CHANGELOG.md 里找不到 {version} 的条目（要有一行「## [{version}]」）。",
            file=sys.stderr,
        )
        return 1
    print(absolutize_links(notes, args.tag, repo_slug(origin_url())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
