"""任务伴侣：只数待办文件里的复选框——划掉一件它高兴一下，清空了撒花。

纯计算（数格子）单独测；文件变化到「它说什么」的那条线用 tmp_path 里的真文件测。
内容从头到尾只数个数：测试里顺手核对文件一个字都没被它改过。
"""

import os
import time

from deskling.plugins.base import ACTIVE, PATH, PICK_FILE, SETUP, UNAVAILABLE
from deskling.plugins.tasks import TasksBuddy, count_boxes


# ---------------------------------------------------------------- 小工具
class FakeBridge:
    """把递进来的都记下来，不进宿主。"""

    def __init__(self) -> None:
        self.facts = {}
        self.cleared = []
        self.moments = []

    def fact(self, plugin_id, name, value, ttl=None):
        self.facts[name] = value

    def clear_fact(self, plugin_id, name):
        self.cleared.append(name)

    def moment(self, plugin_id, kind, data=None):
        self.moments.append((kind, dict(data or {})))


def _buddy(tmp_path, body=None):
    bridge = FakeBridge()
    path = tmp_path / "todo.md"
    if body is not None:
        path.write_text(body, encoding="utf-8")
    values = TasksBuddy.current_values({"file": str(path)})
    assert values["file"] == str(path)
    return TasksBuddy(bridge=bridge, values=values), bridge, path


def _tick(path, body):
    """改一下文件，并把改动时间推后几秒（同一秒里 mtime 不动，数不出来）。"""
    path.write_text(body, encoding="utf-8")
    future = time.time() + 30.0
    os.utime(path, (future, future))


# ---------------------------------------------------------------- 数格子
def test_count_boxes_basic():
    body = "- [ ] 买牛奶\n- [x] 交房租\n- [X] 已办\n"
    assert count_boxes(body) == (2, 1)


def test_count_boxes_other_bullets_and_indent():
    body = "* [ ] 星号\n  + [x] 加号带缩进\n  - [ ] 空格缩进\n"
    assert count_boxes(body) == (1, 2)


def test_count_boxes_ignores_prose_and_unclosed():
    body = "- 普通列表不算\n[ ] 单独一行不算\n- [x ] 括号里多了空格不算\n文字 [x] 也不算\n"
    assert count_boxes(body) == (0, 0)


def test_count_boxes_empty():
    assert count_boxes("") == (0, 0)
    assert count_boxes("没有复选框的文件\n第二行\n") == (0, 0)


# ---------------------------------------------------------------- 文件到「它说什么」
def test_first_poll_only_records_baseline(tmp_path):
    buddy, bridge, _ = _buddy(tmp_path, "- [ ] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    assert bridge.moments == []  # 第一拍只记基线，不庆祝
    assert bridge.facts["remaining"] == 2
    assert buddy.status.level == ACTIVE


def test_checking_one_off_celebrates(tmp_path):
    buddy, bridge, path = _buddy(tmp_path, "- [ ] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    _tick(path, "- [x] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    assert ("done", {"n": 1}) in bridge.moments
    assert bridge.facts["remaining"] == 1


def test_empty_list_throws_confetti(tmp_path):
    buddy, bridge, path = _buddy(tmp_path, "- [ ] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    _tick(path, "- [x] 一\n- [x] 二\n")
    buddy.poll(time.time())
    assert ("all_done", {}) in bridge.moments
    assert ("done", {"n": 2}) not in bridge.moments  # 清空那一下只撒花，不另报完成的账
    assert bridge.facts["remaining"] == 0


def test_adding_items_is_silent(tmp_path):
    buddy, bridge, path = _buddy(tmp_path, "- [x] 一\n")
    buddy.poll(time.time())
    _tick(path, "- [x] 一\n- [ ] 二\n- [ ] 三\n")
    buddy.poll(time.time())
    assert bridge.moments == []  # 新添了几件不说话——它不催


def test_same_file_is_not_reread(tmp_path, monkeypatch):
    buddy, _, path = _buddy(tmp_path, "- [ ] 一\n")
    buddy.poll(time.time())
    calls = []
    real = TasksBuddy._read

    def counting(path_, size):
        calls.append(1)
        return real(path_, size)

    monkeypatch.setattr(TasksBuddy, "_read", staticmethod(counting))
    buddy.poll(time.time())
    assert calls == []  # 文件没变就不读


def test_missing_file_resets_and_waits(tmp_path):
    buddy, bridge, path = _buddy(tmp_path, "- [ ] 一\n")
    buddy.poll(time.time())
    path.unlink()
    buddy.poll(time.time())
    assert buddy.status.level == SETUP
    assert "remaining" in bridge.cleared  # 报出去的数字散掉
    _tick(path, "- [ ] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    assert buddy.status.level == ACTIVE
    assert bridge.moments == []  # 回来了从这一拍重新记基线，不补庆祝


def test_huge_file_is_not_read(tmp_path):
    path = tmp_path / "todo.md"
    path.write_bytes(b"- [ ] todo\n" * (2 * 1024 * 1024 // 9 + 1))
    buddy, _, _ = _buddy(tmp_path)
    buddy.poll(time.time())
    assert buddy.status.level == UNAVAILABLE


def test_long_list_counts_fast():
    body = "\n".join(f"- [x] 第 {i} 件" if i % 2 else f"- [ ] 第 {i} 件" for i in range(20000))
    started = time.perf_counter()
    assert count_boxes(body) == (10000, 10000)
    assert time.perf_counter() - started < 0.5


# ---------------------------------------------------------------- 问它一句
def test_answer_reports_remaining(tmp_path):
    buddy, _, path = _buddy(tmp_path, "- [ ] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    assert "2" in (buddy.answer("还剩几件", time.time()) or "")
    _tick(path, "- [x] 一\n- [x] 二\n")
    buddy.poll(time.time())
    answer = buddy.answer("还剩几件", time.time())
    assert answer is not None and "剩" not in answer  # 都做完了，报的是「都做完啦」


def test_answer_ignores_unrelated_questions(tmp_path):
    buddy, _, _ = _buddy(tmp_path, "- [ ] 一\n")
    buddy.poll(time.time())
    assert buddy.answer("今天提交了几次", time.time()) is None
    assert buddy.answer("", time.time()) is None


# ---------------------------------------------------------------- 声明
def test_declaration_is_read_only_single_file():
    assert TasksBuddy.permissions == ("files",)
    assert [s.key for s in TasksBuddy.settings] == ["file"]
    setting = TasksBuddy.settings[0]
    assert setting.kind == PATH and setting.pick == PICK_FILE


def test_file_is_never_written(tmp_path):
    buddy, bridge, path = _buddy(tmp_path, "- [ ] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    _tick(path, "- [x] 一\n- [ ] 二\n")
    buddy.poll(time.time())
    assert ("done", {"n": 1}) in bridge.moments
    assert path.read_text(encoding="utf-8") == "- [x] 一\n- [ ] 二\n"  # 它一个字都没添
