"""scripts/check_release.py 的核对逻辑。

脚本不在 src 布局里，按路径加载。带 git 的用例在临时目录里现建一个小仓库，
不碰这个仓库自己的分支和 tag。
"""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import deskling

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_release.py"
spec = importlib.util.spec_from_file_location("check_release", SCRIPT)
check_release = importlib.util.module_from_spec(spec)
sys.modules["check_release"] = check_release
spec.loader.exec_module(check_release)

INIT = "src/deskling/__init__.py"
CHANGELOG = "CHANGELOG.md"


def changelog_with(*versions):
    """几个版本各一节的更新日志，按给出的顺序排，新版本写在前。"""
    text = "# 更新日志\n"
    for version in versions:
        text += f"\n## [{version}]\n\n### 修复\n\n- 占位的一条。\n"
    return text


def has_git():
    try:
        subprocess.run(["git", "--version"], capture_output=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """一个临时的小仓库，里面只有版本号文件和更新日志。git 不读这台机器的全局配置。"""
    if not has_git():
        pytest.skip("这台机器上没有 git")
    # 指到一个不存在的文件上，git 会跳过它（Windows 上没有 /dev/null 这样的路径）
    nowhere = str(tmp_path / "no-git-config")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", nowhere)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", nowhere)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(check_release, "ROOT", tmp_path)

    def run(*args):
        return subprocess.run(
            [
                "git",
                "-C",
                str(tmp_path),
                "-c",
                "user.name=deskling-tests",
                "-c",
                "user.email=deskling@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )

    def write(version, *versions):
        path = tmp_path / INIT
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'VERSION = "{version}"\n', encoding="utf-8")
        (tmp_path / CHANGELOG).write_text(changelog_with(*versions), encoding="utf-8")

    def commit(message):
        run("add", "-A")
        run("commit", "-q", "-m", message)
        return run("rev-parse", "HEAD").stdout.decode().strip()

    run("init", "-q")
    (tmp_path / ".gitattributes").write_text("* text=auto eol=lf\n", encoding="utf-8")
    return SimpleNamespace(root=tmp_path, write=write, commit=commit, run=run)


# ---------------------------------------------------------------- 读版本号


def test_version_is_read_from_its_own_line():
    assert check_release.version_in('VERSION = "0.3.1"\n') == "0.3.1"
    assert check_release.version_in("VERSION = '0.3.1'") == "0.3.1"
    assert check_release.version_in('USER_AGENT = "deskling/" + VERSION\nVERSION  =  "0.3.1"\n')
    assert check_release.version_in('VERSION = "0.3.1"  # 版本号\n') == "0.3.1"
    # 缩进的、名字更长的、拼出来的，都不算
    assert check_release.version_in('    VERSION = "0.3.1"\n') is None
    assert check_release.version_in('APP_VERSION = "0.3.1"\n') is None
    assert check_release.version_in('VERSION = "0.3." + "1"\n') is None
    assert check_release.version_in("") is None


def test_the_real_file_is_read_the_same_way_import_would():
    # 读文本和 import 读到的必须是同一个值，换了写法这里会先红
    source = (Path(__file__).resolve().parent.parent / INIT).read_text(encoding="utf-8")
    assert check_release.version_in(source) == deskling.VERSION


# ---------------------------------------------------------------- 三方核对


def test_when_all_three_agree_nothing_is_reported():
    assert check_release.problems_in("0.3.1", "v0.3.1", changelog_with("0.3.1", "0.3.0")) == []
    # tag 可以不带 v，也可以整个省略
    assert check_release.problems_in("0.3.1", "0.3.1", changelog_with("0.3.1")) == []
    assert check_release.problems_in("0.3.1", None, changelog_with("0.3.1")) == []


@pytest.mark.parametrize(
    "version, tag, changelog, named",
    [
        ("0.3.0.dev0", "v0.3.0", changelog_with("0.3.0"), "预发布后缀"),
        ("0.3.0.dev0", "v0.3.0", changelog_with("0.3.0"), "tag 是 v0.3.0"),
        ("0.3.1", "v0.3.0", changelog_with("0.3.1"), "tag 是 v0.3.0"),
        ("0.3.1", "v0.3.1", changelog_with("0.3.0"), "找不到 0.3.1"),
        (None, "v0.3.1", changelog_with("0.3.1"), "读不到 VERSION"),
    ],
)
def test_each_mismatch_says_what_is_wrong(version, tag, changelog, named):
    problems = check_release.problems_in(version, tag, changelog)
    assert any(named in problem for problem in problems)


def test_a_look_alike_entry_does_not_count():
    # 0.3.1 的条目不能拿来给 0.3.10 交差
    assert check_release.problems_in("0.3.10", "v0.3.10", changelog_with("0.3.1"))
    assert check_release.problems_in("0.3.1", "v0.3.1", changelog_with("0.3.10"))


# ---------------------------------------------------------------- 照着 tag 再对一遍


def test_tag_on_the_right_commit_passes(repo, capsys):
    repo.write("0.3.1", "0.3.1", "0.3.0")
    head = repo.commit("chore(release): v0.3.1")
    repo.run("tag", "v0.3.1")

    assert check_release.main(["v0.3.1"]) == 0
    assert f"指向 {head[:7]}" in capsys.readouterr().out


def test_before_the_tag_exists_only_the_working_files_are_checked(repo):
    repo.write("0.3.1", "0.3.1")
    assert check_release.tag_commit("v0.3.1") is None
    assert check_release.main(["v0.3.1"]) == 0


def test_tag_left_on_an_older_commit_is_caught(repo, capsys):
    repo.write("0.3.0", "0.3.0")
    repo.commit("chore(release): v0.3.0")
    repo.write("0.3.1", "0.3.1", "0.3.0")
    repo.commit("chore(release): v0.3.1")
    repo.run("tag", "v0.3.1", "HEAD~1")  # 版本号改了、也提交了，tag 却忘了挪

    # 手边的文件都对，所以只看工作区的那一遍是绿的
    assert (
        check_release.problems_in(
            check_release.version_in(check_release.read(INIT)),
            "v0.3.1",
            check_release.read(CHANGELOG),
        )
        == []
    )
    # 连 tag 指向的提交一起看，就露出来了
    assert check_release.main(["v0.3.1"]) == 1
    assert "指向的提交" in capsys.readouterr().err


def test_tag_left_before_the_release_commit_is_caught(repo, capsys):
    # 只修了 bug 就打了 tag：那个提交里版本号还是 0.3.0，更新日志也没有 0.3.1
    repo.write("0.3.0", "0.3.0")
    repo.commit("fix: 修一个 bug")
    repo.run("tag", "v0.3.1")
    repo.write("0.3.1", "0.3.1", "0.3.0")
    repo.commit("chore(release): v0.3.1")

    assert check_release.main(["v0.3.1"]) == 1
    err = capsys.readouterr().err
    assert "指向的提交" in err
    assert "tag 是 v0.3.1，代码里的版本号是 0.3.0" in err


def test_edits_made_after_tagging_are_caught(repo, capsys):
    repo.write("0.3.1", "0.3.1", "0.3.0")
    repo.commit("chore(release): v0.3.1")
    repo.run("tag", "v0.3.1")
    # 打完 tag 又往更新日志里添了一句，没提交
    with (repo.root / CHANGELOG).open("a", encoding="utf-8") as handle:
        handle.write("\n又补了一句。\n")

    assert check_release.main(["v0.3.1"]) == 1
    err = capsys.readouterr().err
    assert "CHANGELOG.md" in err
    assert "git tag -f v0.3.1" in err


def test_tagging_the_fix_before_bumping_the_version_is_caught(repo):
    # 和上一条反过来：先有修复的提交，版本号和更新日志改了却没提交就打了 tag
    repo.write("0.3.0", "0.3.0")
    repo.commit("fix: 修一个 bug")
    repo.run("tag", "v0.3.1")
    repo.write("0.3.1", "0.3.1", "0.3.0")

    assert check_release.main(["v0.3.1"]) == 1


def test_a_commit_without_the_files_says_so(repo):
    (repo.root / "README.md").write_text("占位。\n", encoding="utf-8")
    head = repo.commit("docs: 先有一个提交")
    repo.run("tag", "v0.3.1")

    assert check_release.in_commit(head, INIT) is None
    assert check_release.tag_problems("v0.3.1", head) == [
        f"tag v0.3.1 指向的提交 {head[:7]} 里对不上（推上去以后 CI 查的就是它）："
        f'{INIT} 里读不到 VERSION（要有一行 VERSION = "0.1.0"）。'
    ]


def test_without_git_the_tag_is_only_a_name(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("没有 git")

    monkeypatch.setattr(check_release.subprocess, "run", refuse)
    monkeypatch.setattr(check_release, "ROOT", tmp_path)
    path = tmp_path / INIT
    path.parent.mkdir(parents=True)
    path.write_text('VERSION = "0.3.1"\n', encoding="utf-8")
    (tmp_path / CHANGELOG).write_text(changelog_with("0.3.1"), encoding="utf-8")

    assert check_release.tag_commit("v0.3.1") is None
    assert check_release.main(["v0.3.1"]) == 0


def test_working_files_that_cannot_be_read_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(check_release, "ROOT", tmp_path / "not-there")

    problems = check_release.problems_in(
        check_release.version_in(check_release.read(INIT)), "v0.3.1", check_release.read(CHANGELOG)
    )
    assert problems == [f'{INIT} 里读不到 VERSION（要有一行 VERSION = "0.1.0"）。']
