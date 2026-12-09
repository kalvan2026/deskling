"""Git 同伴：看一眼你手动填的仓库，只读提交记录。

你提交了一次，它开心一下（冒一串爱心）；问它「今天提交了几次」「连续提交几天」，
它答得上来。就这些：不看代码、不看提交信息说了什么（只数个数和日子）、不写仓库的
任何东西、也不自己去找仓库——路径你一行一行填，它才看。

和大仓库的相处方式：每一拍只问一句「HEAD 到哪儿了」（一瞬间的事），真的来了新
提交才去翻最近的那几十条。翻多久算多久是设了上限的，卡住就这一拍装没看见，
下一拍再来。

两个数字（今天几次、连续几天）在 ``poll``（它自己的线程）里算好攒着，
``answer``（界面线程）只报现成的——那边的规矩是必须立刻返回。
"""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from deskling.core import i18n
from deskling.plugins.base import (
    ACTIVE,
    LINES,
    PERM_FILES,
    SETUP,
    UNAVAILABLE,
    Integration,
    Setting,
)

ID = "git_buddy"

LOG_LIMIT = 50  # 一拍里翻最近这么多条，新提交都逃不出来；再多就翻不动大仓库了
STREAK_WINDOW = 90  # 连续天数最多往回数这么多天
STREAK_LIMIT = 2000  # 这个窗口里最多数这么多条（重度提交者到这儿也就数不清了）
READ_SEC = 10.0  # git 一条命令的耐心
FACT_TTL = 120.0  # 报上去的数字作数四拍：偶尔一拍慢了也不断档


class GitReadError(Exception):
    """git 没跑成：命令不在、目录不是仓库、卡住了。"""


# ---------------------------------------------------------------- 纯计算
def local_day(stamp: float) -> Tuple[int, int, int]:
    """一个时间戳落在哪一天（本地的日历日）。"""
    return time.localtime(stamp)[:3]


def count_today(stamps: List[float], now: float) -> int:
    """今天提交了几次：昨天的再晚也不算今天的。"""
    today = local_day(now)
    return sum(1 for s in stamps if local_day(s) == today)


def streak_days(stamps: List[float], now: float) -> int:
    """含今天在内、每天至少一次的连续天数。今天还没有，就是零——不拿昨天充数。"""
    days = {local_day(s) for s in stamps}
    day = local_day(now)
    streak = 0
    while day in days:
        streak += 1
        midnight = time.mktime(day + (0, 0, 0, 0, 0, -1))
        if midnight <= 0:
            break  # 再往前一天就超出 Windows 能算的范围了：数到这儿为止
        day = local_day(midnight - 1.0)
    return streak


# ---------------------------------------------------------------- 它自己
@dataclass
class _Repo:
    """一个仓库上一拍的样子。"""

    path: str
    head: str = ""  # 最近见到的 HEAD；空着是还没见过
    known: Tuple[str, ...] = ()  # 最近见过的那批提交
    recent: Tuple[float, ...] = ()  # 同一批的提交时刻（数今天用）
    days: Tuple[float, ...] = ()  # 连续天数窗口里的提交时刻


class GitBuddy(Integration):
    id = ID
    permissions = (PERM_FILES,)
    watches: Tuple[str, ...] = ()
    poll_interval = 30.0
    settings = (Setting("repos", kind=LINES, default=()),)

    def __init__(self, bridge=None, values=None) -> None:
        super().__init__(bridge, values)
        self._repos: Dict[str, _Repo] = {}
        # 下面两个数 poll 在它自己的线程里写、answer 在界面线程里读：
        # 都是整数，读写各一次，不需要锁
        self._today_count = 0
        self._streak = 0

    # ------------------------------------------------------------ 它的日子
    def start(self, now: float) -> None:
        if not self._check_ready():
            self.set_status(ACTIVE)

    def poll(self, now: float) -> None:
        if self._check_ready():
            return
        broken = 0
        for raw in self._paths():
            try:
                self._look_at(raw, now)
            except GitReadError:
                broken += 1  # 坏一个不拖累别的仓库，这一拍先装没看见它
        self._publish()
        if broken and broken == len(self._paths()):
            self.set_status(UNAVAILABLE)
        else:
            self.set_status(ACTIVE)

    def answer(self, question: str, now: float) -> Optional[str]:
        text = str(question or "")
        low = text.lower()
        if "连续" in text or "streak" in low:
            return (
                i18n.tr("plug_answer_git_buddy_streak", n=self._streak)
                if self._streak > 0
                else None
            )
        asked_today = (
            any(w in text for w in ("今天", "几", "多少")) or "today" in low or "how many" in low
        )
        if ("提交" in text or "commit" in low) and asked_today and self._today_count > 0:
            return i18n.tr("plug_answer_git_buddy_today", n=self._today_count)
        return None

    # ------------------------------------------------------------ 手上的活
    def _paths(self) -> List[str]:
        """你填的仓库路径：一行一个，空行和首尾空白不要。"""
        raw = self.values.get("repos") or ()
        if isinstance(raw, str):
            raw = (raw,)
        return [line.strip() for line in raw if isinstance(line, str) and line.strip()]

    def _check_ready(self) -> bool:
        """还没到能干活的时候（差仓库路径、机器上没 git）就说实话。返回是不是没准备好。"""
        if not self._paths():
            self.set_status(SETUP)
            return True
        if shutil.which("git") is None:
            self.set_status(UNAVAILABLE, "plug_note_git_buddy_no_git")
            return True
        return False

    def _run(self, repo: str, *args: str) -> str:
        exe = shutil.which("git")
        if exe is None:
            raise GitReadError("git 命令不在了")
        try:
            proc = subprocess.run(  # noqa: S603 - 参数清单是死的，只读命令
                [exe, "-C", repo, *args],
                capture_output=True,
                text=True,
                timeout=READ_SEC,
            )
        except subprocess.TimeoutExpired as err:
            raise GitReadError("git 卡住了") from err
        except OSError as err:
            raise GitReadError("git 起不来") from err
        if proc.returncode != 0:
            raise GitReadError("git 不高兴：" + proc.stderr.strip()[:120])
        return proc.stdout

    def _look_at(self, repo: str, now: float) -> None:
        """看一个仓库。HEAD 没动就什么都不翻——大仓库的每一拍只是一瞬间的问话。"""
        key = str(Path(repo).resolve()).lower() if Path(repo).exists() else repo
        name = Path(repo).name or repo
        try:
            head = self._run(repo, "rev-parse", "HEAD").strip()
        except GitReadError:
            # 这会儿看不了（挪走了、git 抽风了）：上一拍的读数先留着，到作数期自己散
            raise
        state = self._repos.get(key)
        if state is not None and state.head == head:
            return
        rows = self._recent_commits(repo)
        hashes = tuple(h for h, _ in rows)
        stamps = tuple(s for _, s in rows)
        if state is not None:
            fresh = [h for h in hashes if h not in state.known]
            if fresh:
                self.moment("new_commit", repo=name[:60], n=len(fresh))
        window = self._window_stamps(repo)
        self._repos[key] = _Repo(path=repo, head=head, known=hashes, recent=stamps, days=window)

    def _recent_commits(self, repo: str) -> List[Tuple[str, float]]:
        out = self._run(repo, "log", f"--max-count={LOG_LIMIT}", "--format=%H:%ct")
        return self._parse_pairs(out)

    def _window_stamps(self, repo: str) -> Tuple[float, ...]:
        out = self._run(
            repo,
            "log",
            f"--since={STREAK_WINDOW}.days.ago",
            f"--max-count={STREAK_LIMIT}",
            "--format=%ct",
        )
        stamps = []
        for line in out.split():
            try:
                stamps.append(float(line))
            except ValueError:
                continue
        return tuple(stamps)

    @staticmethod
    def _parse_pairs(out: str) -> List[Tuple[str, float]]:
        rows = []
        for line in out.splitlines():
            head, _, stamp = line.partition(":")
            try:
                rows.append((head.strip(), float(stamp)))
            except ValueError:
                continue
        return rows

    def _publish(self) -> None:
        """把攒着的数报上去：今天几次、连续几天。也是过午夜自己归零的地方。

        「今天」用真实挂钟算，不用宿主递来的拍子——提交的时刻是 git 记的挂钟时间，
        拍子在测试和别的机器上可能是另一种起点，对不到同一天去。
        """
        now = time.time()
        recent: List[float] = []
        days: List[float] = []
        for state in self._repos.values():
            recent.extend(state.recent)
            days.extend(state.days)
        self._today_count = count_today(recent, now)
        self._streak = streak_days(days, now)
        self.fact("today", self._today_count, ttl=FACT_TTL)
        self.fact("streak", self._streak, ttl=FACT_TTL)


INTEGRATION = GitBuddy
