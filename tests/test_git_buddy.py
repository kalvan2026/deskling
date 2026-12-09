"""Git 同伴：只读看提交记录——你提交一次它开心一下，问它今天几次它答得上来。

纯计算（今天几次、连续几天）单独测；和 git 谈话的那部分用 tmp_path 里的真仓库测
（机器上没有 git 命令就跳过）。仓库都是现造的：不碰真实的项目，也不联网。
"""

import shutil
import subprocess
import time

import pytest

from deskling.plugins.base import (
    ACTIVE,
    LINES,
    PERM_FILES,
    SETUP,
    UNAVAILABLE,
)
from deskling.plugins.git_buddy import (
    GitBuddy,
    GitReadError,
    count_today,
    streak_days,
)


# ---------------------------------------------------------------- 小工具
class FakeBridge:
    """把递进来的都记下来，不进宿主。"""

    def __init__(self) -> None:
        self.facts = {}
        self.moments = []

    def fact(self, plugin_id, name, value, ttl=None):
        self.facts[name] = value

    def moment(self, plugin_id, kind, data=None):
        self.moments.append((kind, dict(data or {})))


def _buddy(values):
    bridge = FakeBridge()
    integration = GitBuddy(bridge=bridge, values=GitBuddy.current_values(values))
    return integration, bridge


def _git_or_skip():
    exe = shutil.which("git")
    if exe is None:
        pytest.skip("这台机器上没有 git 命令")
    return exe


def _git(repo, *args):
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _make_repo(tmp_path, commits=1):
    """现造一个小仓库：commits 个提交，一个不多。"""
    _git_or_skip()
    repo = tmp_path / "proj"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@t.local")
    for i in range(commits):
        (repo / "f.txt").write_text(f"{i}\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "wip")
    return repo


def _noon(year, month, day):
    """本地某天的正午：哪个时区都算白天、都算那一天。"""
    return time.mktime((year, month, day, 12, 0, 0, 0, 0, -1))


def _minus_days(day, n):
    """本地日期 (y, m, d) 往前推 n 天。正午起算，落在夏令时边界上也还是同一天附近。"""
    stamp = time.mktime(day + (12, 0, 0, 0, 0, -1)) - n * 86400
    return time.localtime(stamp)[:3]


# ---------------------------------------------------------------- 声明
def test_the_declaration_only_asks_for_what_it_needs():
    from deskling.plugins.base import problems_of

    assert problems_of(GitBuddy) == ()
    assert GitBuddy.permissions == (PERM_FILES,)
    assert GitBuddy.watches == ()
    (repos,) = GitBuddy.settings
    assert repos.key == "repos" and repos.kind == LINES


# ---------------------------------------------------------------- 纯计算
def test_count_today_only_counts_this_local_day():
    local = time.localtime()
    day = (local.tm_year, local.tm_mon, local.tm_mday)
    yesterday = _minus_days(day, 1)
    now = _noon(*day)
    stamps = [now, now + 3600.0, _noon(*yesterday), _noon(*_minus_days(day, 3))]
    assert count_today(stamps, now) == 2
    assert count_today([], now) == 0


def test_streak_needs_today_and_counts_back_from_it():
    local = time.localtime()
    day = (local.tm_year, local.tm_mon, local.tm_mday)
    now = _noon(*day)
    four_days = [
        _noon(*_minus_days(day, n)) + n * 60.0
        for n in range(4)  # 今天、昨天、前天、大前天
    ]
    assert streak_days(four_days, now) == 4
    # 今天还没有提交：连续断在这儿，不拿昨天充数
    assert streak_days(four_days[1:], now) == 0
    # 中间隔了一天：只数到断的那儿
    assert streak_days([four_days[0], *four_days[2:]], now) == 1


def test_streak_survives_month_and_year_edges():
    # 岁末年初跨月跨年：本地日期推着走，不写死哪一天
    local = time.localtime()
    day = (local.tm_year, local.tm_mon, local.tm_mday)
    now = _noon(*day)
    stamps = [_noon(*_minus_days(day, n)) for n in range(200)]
    assert streak_days(stamps, now) == 200
    # 一年的第一天往前推，落进上一年也照数
    assert streak_days(list(reversed(stamps)), now) == 200


def test_streak_stops_before_the_epoch_to_not_crash_windows():
    # 1970 年元旦再往前一天就超出 Windows mktime 的下限了：数到这儿就停
    assert streak_days([0.0], 0.0) <= 1


# ---------------------------------------------------------------- 和 git 谈话
def test_first_look_remembers_and_does_not_celebrate_history(tmp_path):
    repo = _make_repo(tmp_path, commits=1)
    it, bridge = _buddy({"repos": [str(repo)]})
    it.start(1000.0)
    assert it.status.level == ACTIVE
    it.poll(1000.0)
    # 头一回见面：已经有的历史不算「你刚提交了」，但今天的计数照报
    assert bridge.moments == []
    assert bridge.facts["today"] == 1


def test_a_new_commit_gets_one_cheer_and_fresh_numbers(tmp_path):
    repo = _make_repo(tmp_path, commits=1)
    it, bridge = _buddy({"repos": [str(repo)]})
    it.start(1000.0)
    it.poll(1000.0)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "again")
    it.poll(2000.0)
    assert bridge.moments == [("new_commit", {"repo": "proj", "n": 1})]
    assert bridge.facts["today"] == 2
    # 没有新提交的那几拍：不再庆祝，计数还在
    it.poll(3000.0)
    assert len(bridge.moments) == 1
    assert bridge.facts["today"] == 2


def test_answer_tells_today_and_streak(tmp_path):
    repo = _make_repo(tmp_path, commits=2)
    it, bridge = _buddy({"repos": [str(repo)]})
    it.start(1000.0)
    it.poll(1000.0)
    said = it.answer("今天提交了几次", 1000.0)
    assert said is not None and "2" in said
    assert it.answer("连续提交几天", 1000.0) is None or "1" in it.answer("连续提交几天", 1000.0)
    assert it.answer("随便聊聊天气", 1000.0) is None


def test_answer_stays_quiet_when_there_is_nothing_today(tmp_path):
    repo = _make_repo(tmp_path, commits=1)
    it, _ = _buddy({"repos": [str(repo)]})
    it.start(1000.0)
    it.poll(1000.0)
    it._today_count = 0  # 过了午夜、今天还没有提交的样子
    assert it.answer("今天提交了几次", 1000.0) is None


def test_no_repos_waits_for_you_to_fill_them_in():
    it, bridge = _buddy({"repos": []})
    it.start(1000.0)
    assert it.status.level == SETUP
    it.poll(1000.0)
    assert it.status.level == SETUP


def test_a_missing_or_plain_folder_is_unavailable(tmp_path):
    gone = tmp_path / "nowhere"
    plain = tmp_path / "plain"
    plain.mkdir()
    it, bridge = _buddy({"repos": [str(gone), str(plain)]})
    it.start(1000.0)
    it.poll(1000.0)
    assert it.status.level == UNAVAILABLE
    assert bridge.moments == []


def test_without_the_git_command_it_says_so(monkeypatch):
    monkeypatch.setattr("deskling.plugins.git_buddy.shutil.which", lambda name: None)
    it, bridge = _buddy({"repos": ["/somewhere"]})
    it.start(1000.0)
    assert it.status.level == UNAVAILABLE
    it.poll(1000.0)
    assert it.status.level == UNAVAILABLE


def test_one_broken_repo_does_not_break_the_others(tmp_path):
    good = _make_repo(tmp_path, commits=1)
    it, bridge = _buddy({"repos": [str(tmp_path / "gone"), str(good)]})
    it.start(1000.0)
    it.poll(1000.0)
    assert it.status.level == ACTIVE  # 好的那个照常看着
    assert bridge.facts["today"] == 1


def test_new_commits_in_a_burst_are_counted_in_one_cheer(tmp_path):
    repo = _make_repo(tmp_path, commits=1)
    it, bridge = _buddy({"repos": [str(repo)]})
    it.start(1000.0)
    it.poll(1000.0)
    for _ in range(3):
        _git(repo, "commit", "-q", "--allow-empty", "-m", "again")
    it.poll(2000.0)
    ((kind, data),) = bridge.moments
    assert kind == "new_commit" and data["n"] == 3
    assert bridge.facts["today"] == 4


def test_a_garbled_repo_is_handled_not_crashed(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path, commits=1)
    it, bridge = _buddy({"repos": [str(repo)]})
    it.start(1000.0)
    it.poll(1000.0)

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="git", timeout=1)

    monkeypatch.setattr("deskling.plugins.git_buddy.subprocess.run", boom)
    it.poll(2000.0)  # git 卡住了：这一拍什么都别递，状态说实话
    assert it.status.level == UNAVAILABLE
    assert bridge.facts.get("today") == 1  # 上一拍攒下的计数还在


# ---------------------------------------------------------------- 全链路
def test_a_commit_reaches_the_bus_as_a_moment(tmp_path, monkeypatch):
    from deskling.behavior.signals import WorldSignals
    from deskling.core.events import EventBus
    from deskling.plugins.host import PluginHost

    monkeypatch.setattr(GitBuddy, "poll_interval", 0.02)
    repo = _make_repo(tmp_path, commits=1)
    bus = EventBus()
    seen = []
    bus.subscribe_all(lambda event: seen.append(event.type))
    host = PluginHost(
        [GitBuddy],
        bus=bus,
        world=WorldSignals(),
        enabled=["git_buddy"],
        settings={"git_buddy": {"repos": [str(repo)]}},
    )
    host.start()
    try:
        assert _settle(lambda: host.world.get("git_buddy.today") == 1, host)
        _git(repo, "commit", "-q", "--allow-empty", "-m", "again")
        assert _settle(lambda: "plugin.git_buddy.new_commit" in seen, host)
    finally:
        host.stop()


def _settle(predicate, host, timeout=5.0):
    """一边等一边替界面线程拍。"""
    import time as _time

    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        host.pump()
        if predicate():
            return True
        _time.sleep(0.005)
    host.pump()
    return bool(predicate())


# ---------------------------------------------------------------- 别炸
def test_the_error_is_a_plain_exception():
    # 供外面 except 用的那一个，不是什么古怪的东西
    assert issubclass(GitReadError, Exception)
