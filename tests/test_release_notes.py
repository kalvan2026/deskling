"""scripts/release_notes.py 的抽取和链接补全逻辑。

脚本不在 src 布局里，按路径加载。
"""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(spec)
sys.modules["release_notes"] = release_notes
spec.loader.exec_module(release_notes)

CHANGELOG = """\

# 更新日志

## [0.2.0] - 未发布

### 新增

- 资源包。

## [0.1.0]

第一个公开版本。

### 新增

- 两只角色：橘猫和小黄鸭妹妹。见 [扩展说明](docs/EXTENSION.md)。
- 外部链接 [Keep a Changelog](https://keepachangelog.com) 保持原样。

[0.1.0]: https://github.com/kalvan2026/deskling/releases/tag/v0.1.0
"""


def test_extract_takes_only_the_version_section():
    notes = release_notes.extract(CHANGELOG, "0.1.0")
    assert notes.startswith("第一个公开版本。")
    assert "两只角色" in notes
    assert "资源包" not in notes
    # 下一个二级标题（0.2.0 段落）没有混进来；段落自己的 ### 小标题保留
    assert "0.2.0" not in notes
    assert "### 新增" in notes


def test_extract_handles_tag_prefix_and_bare_heading():
    assert release_notes.extract("## v0.1.0\n\n正文\n", "0.1.0") == "正文"
    assert release_notes.extract("## [0.1.0]\n\n正文\n", "0.1.0") == "正文"


def test_extract_missing_version_returns_none():
    assert release_notes.extract(CHANGELOG, "9.9.9") is None


def test_relative_links_get_pinned_to_the_tag():
    notes = release_notes.extract(CHANGELOG, "0.1.0")
    fixed = release_notes.absolutize_links(notes, "v0.1.0", "kalvan2026/deskling")
    assert "https://github.com/kalvan2026/deskling/blob/v0.1.0/docs/EXTENSION.md" in fixed
    # 外部链接和锚点不动
    assert "](https://keepachangelog.com)" in fixed


def test_without_repo_links_stay_relative():
    fixed = release_notes.absolutize_links("](docs/X.md)", "v0.1.0", None)
    assert fixed == "](docs/X.md)"


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/kalvan2026/deskling",
        "https://github.com/kalvan2026/deskling.git",
        "https://github.com/kalvan2026/deskling/",
        "https://x-access-token:placeholder@github.com/kalvan2026/deskling",
        "git@github.com:kalvan2026/deskling.git",
        "ssh://git@github.com/kalvan2026/deskling.git",
    ],
)
def test_github_origins_in_every_spelling(url):
    assert release_notes.repo_slug(url) == "kalvan2026/deskling"


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "/srv/git/deskling.git",
        "../deskling/.",
        "file:///srv/git/deskling.git",
        "https://gitlab.com/someone/deskling.git",
        "https://notgithub.com/someone/deskling.git",
    ],
)
def test_anything_else_is_not_a_github_repo(url):
    # 以前本地路径也会被硬拼成 https://github.com/<上一级目录>/<目录名>/…，指不到东西
    assert release_notes.repo_slug(url) is None


def test_a_cloned_repo_keeps_its_relative_links(tmp_path, monkeypatch):
    # origin 是个本地路径（git clone 一个本地目录就是这样），不硬拼成 GitHub 的链接
    monkeypatch.setattr(release_notes, "ROOT", tmp_path)
    # 指到一个不存在的文件上，git 会跳过它（Windows 上没有 /dev/null 这样的路径）
    nowhere = str(tmp_path / "no-git-config")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", nowhere)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", nowhere)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    try:
        subprocess.run(["git", "--version"], capture_output=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pytest.skip("这台机器上没有 git")
    subprocess.run(
        ["git", "init", "-q", str(tmp_path)], check=True, capture_output=True, timeout=60
    )
    subprocess.run(
        ["git", "-C", str(tmp_path), "remote", "add", "origin", str(tmp_path / "..")],
        check=True,
        capture_output=True,
        timeout=60,
    )

    assert release_notes.repo_slug(release_notes.origin_url()) is None
