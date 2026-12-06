#!/usr/bin/env python3
"""敏感信息检查：密钥、个人邮箱、本地路径。纯标准库，无第三方依赖。

三种用法：

    python scripts/check_secrets.py            # 扫 git 暂存区的新增内容（pre-commit 用）
    python scripts/check_secrets.py --all      # 扫全部跟踪文件（CI 和 make lint 用）
    python scripts/check_secrets.py a.py b.md  # 扫指定文件

发现疑似敏感信息时退出码为 1，提交会被 pre-commit 拦下。

刻意不做的：通用高熵字符串检测。误报会把人训练得见红就绕过检查，
比漏报更危险。规则保持保守，宁可少报，报出来的都值得看一眼。

白名单的价值观和 core/config.py 的占位符检测一致：长得很假的假值直接放行。
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

# 脚本自身满纸都是密钥样例，--all 模式必须跳过，不然自报家门。
SELF = Path(__file__).resolve()

# (规则名, 正则)。正则保持保守：有明确结构的才写进来，模糊特征交给人来判断。
RULES: List[Tuple[str, str]] = [
    ("私钥文件", r"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----"),
    ("AWS访问密钥", r"AKIA[0-9A-Z]{16}"),
    ("GitHub令牌", r"gh[pousr]_[A-Za-z0-9]{36,}"),
    ("GitHub细粒度令牌", r"github_pat_[A-Za-z0-9_]{22,}"),
    ("sk-风格API密钥", r"sk-[A-Za-z0-9_-]{16,}"),
    ("Slack令牌", r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    ("GitLab令牌", r"glpat-[A-Za-z0-9_-]{20,}"),
    ("GoogleAPI密钥", r"AIza[0-9A-Za-z_-]{35}"),
    ("HuggingFace令牌", r"hf_[A-Za-z0-9]{34}"),
    ("JWT", r"eyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}"),
    ("Bearer令牌", r"[Bb]earer\s+[A-Za-z0-9_\-.=~]{24,}"),
    (
        "个人邮箱",
        r"[A-Za-z0-9._%+-]+@"
        r"(qq|163|126|gmail|googlemail|outlook|hotmail|live|foxmail|icloud|me)\.(com|net|cn)",
    ),
    (
        "本地用户路径",
        r"/Users/[A-Za-z0-9_.\-]{2,}|/home/[A-Za-z0-9_.\-]{2,}|[A-Za-z]:\\+Users\\+[A-Za-z0-9_.\-]{2,}",
    ),
    (
        "赋值疑似密钥",
        r"(?i)(api[_-]?key|secret|token|password|passwd|credential)[\"']?\s*[:=]\s*[\"'][^\"']{12,}[\"']",
    ),
]

# 命中内容满足任一特征就放行。只放「明显是假值」的，不放「可能没关系」的。
ALLOW_PATTERNS = [
    # 测试与文档里的假密钥、占位符：abcdef1234567890、sk-super-secret-key、在这里填……
    r"(?i)(abcdef|1234567890|super[-_]?secret|placeholder|dummy|fake|for[-_]?test|"
    r"在这里填|your[-_ ]?key|xxx+|<[^>]+>)",
]

_COMPILED = [(name, re.compile(pattern)) for name, pattern in RULES]
_ALLOW = [re.compile(p) for p in ALLOW_PATTERNS]
# 全大写蛇形（DESKLING_API_KEY）是环境变量名常量，不是密钥
_ENV_NAME = re.compile(r"[\"']([A-Z][A-Z0-9_]+)[\"']")


def _allowed(match_text: str) -> bool:
    if any(p.search(match_text) for p in _ALLOW):
        return True
    # 命中串里引号包的是环境变量名（全大写蛇形，如 ENV_API_KEY = "DESKLING_API_KEY"），不是密钥
    return _ENV_NAME.search(match_text) is not None


def scan_text(text: str) -> List[Tuple[str, int, str, str]]:
    """扫一段文本，返回 (规则名, 行号, 命中内容) 列表。"""
    findings: List[Tuple[str, int, str, str]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for name, pattern in _COMPILED:
            for m in pattern.finditer(line):
                if _allowed(m.group(0)):
                    continue
                shown = m.group(0)[:60]
                findings.append((name, line_no, shown, line.strip()[:100]))
    return findings


def _git(*args: str) -> str:
    out = subprocess.run(
        ["git", *args], capture_output=True, check=True, encoding="utf-8", errors="replace"
    )
    return out.stdout


def scan_staged() -> List[Tuple[str, int, str, str]]:
    """只看暂存区新增的行。部分暂存（git add -p）时也只查真正要提交的那部分。"""
    diff = _git("diff", "--cached", "-U0", "--no-color")
    findings: List[Tuple[str, int, str, str]] = []
    path = ""
    new_line = 0
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            continue
        if line.startswith("@@"):
            # @@ -a,b +c,d @@：新文件这边的起始行号
            after = line.split("+")[1].split(" ")[0] if "+" in line else "1"
            new_line = int(after.split(",")[0])
            continue
        if line.startswith("+") and not line.startswith("+++"):
            for name, line_no, shown, _raw in scan_text(line[1:]):
                findings.append((f"{path}:{new_line + line_no - 1}", 0, name, shown))
            new_line += 1
    return findings


def scan_files(paths: List[Path]) -> List[Tuple[str, int, str, str]]:
    findings: List[Tuple[str, int, str, str]] = []
    for path in paths:
        if path.resolve() == SELF:
            continue
        text = path.read_bytes().decode("utf-8", errors="replace")
        for name, line_no, shown, _raw in scan_text(text):
            findings.append((str(path), line_no, name, shown))
    return findings


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="扫描密钥、个人邮箱、本地路径等敏感信息")
    parser.add_argument("files", nargs="*", help="要扫描的文件（默认扫暂存区新增内容）")
    parser.add_argument("--all", action="store_true", help="扫描全部 git 跟踪的文件")
    args = parser.parse_args(argv)

    if args.all:
        tracked = _git("ls-files", "-z").split("\0")
        paths = [Path(p) for p in tracked if p]
        findings = scan_files(paths)
    elif args.files:
        findings = scan_files([Path(p) for p in args.files])
    else:
        findings = scan_staged()

    if not findings:
        print("敏感信息检查通过。")
        return 0

    print(f"发现 {len(findings)} 处疑似敏感信息：\n")
    for where, line_no, name, shown in findings:
        # 文件模式行号单独存在 line_no；暂存模式的行号已并进 where
        loc = f"{where}:{line_no}" if line_no else where
        print(f"  {loc}  [{name}]  {shown}")
    print(
        "\n处理办法：真实密钥立即在服务商处撤销，改用环境变量（DESKLING_API_KEY）；"
        "个人邮箱换成 GitHub 匿名邮箱；确认是假值的，把它改得更明显（或加进本脚本的 ALLOW_PATTERNS）。"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
