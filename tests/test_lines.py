"""台词：默认台词、自定义台词文件、热加载。"""

import os

from deskling.behavior.lines import LineBook, read_line_file
from deskling.characters import get

CAT, DUCK = get("cat"), get("duck")


def make_book(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    return LineBook(tmp_path / "lines", shared_file=tmp_path / "lines.txt")


def write(path, text, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(str(path), (mtime, mtime))


def test_default_lines_when_no_custom_files(tmp_path):
    book = make_book(tmp_path)
    assert book.idle_lines(CAT) == list(CAT.lines.idle)
    assert book.idle_lines(DUCK) == list(DUCK.lines.idle)
    assert book.reload_if_changed() is False


def test_shared_file_overrides_idle_lines_for_every_character(tmp_path):
    book = make_book(tmp_path)
    write(tmp_path / "lines.txt", "\n".join(["第一句", "第二句"]))
    assert book.idle_lines(CAT) == ["第一句", "第二句"]
    assert book.idle_lines(DUCK) == ["第一句", "第二句"]
    assert CAT.lines.land  # 其它事件的台词不受影响


def test_character_file_beats_the_shared_file(tmp_path):
    book = make_book(tmp_path)
    write(tmp_path / "lines.txt", "共用的")
    write(book.path_for("cat"), "猫专用的")
    assert book.idle_lines(CAT) == ["猫专用的"]
    assert book.idle_lines(DUCK) == ["共用的"]


def test_file_is_reloaded_after_it_changes(tmp_path):
    book = make_book(tmp_path)
    path = book.path_for("cat")
    write(path, "旧台词", mtime=1000)
    assert book.idle_lines(CAT) == ["旧台词"]
    write(path, "新台词\n再来一句", mtime=2000)  # 修改时间必须变，否则不算改动
    assert book.reload_if_changed() is True
    assert book.idle_lines(CAT) == ["新台词", "再来一句"]
    assert book.reload_if_changed() is False


def test_creating_the_file_later_is_detected(tmp_path):
    book = make_book(tmp_path)
    assert book.idle_lines(CAT) == list(CAT.lines.idle)
    write(book.path_for("cat"), "刚建的", mtime=5000)
    assert book.reload_if_changed() is True
    assert book.idle_lines(CAT) == ["刚建的"]


def test_emptying_the_file_falls_back_to_defaults(tmp_path):
    book = make_book(tmp_path)
    path = book.path_for("cat")
    write(path, "有内容", mtime=100)
    write(path, "\n\n   \n", mtime=200)  # 只剩空白行等于没有内容
    book.reload_if_changed()
    assert book.idle_lines(CAT) == list(CAT.lines.idle)


def test_blank_lines_are_skipped_and_stripped(tmp_path):
    path = tmp_path / "lines.txt"
    write(path, "  前后有空格  \n\n\t\n第二句\n")
    assert read_line_file(path) == ["前后有空格", "第二句"]


def test_missing_or_unreadable_file_is_empty(tmp_path):
    assert read_line_file(tmp_path / "nope.txt") == []
    hole = tmp_path / "dir"
    hole.mkdir()
    assert read_line_file(hole) == []


def test_cache_is_per_file_not_per_character(tmp_path):
    """两个角色共用一个 book，互不串台。"""
    book = make_book(tmp_path)
    write(book.path_for("cat"), "猫的", mtime=10)
    write(book.path_for("duck"), "鸭的", mtime=20)
    assert book.idle_lines(CAT) == ["猫的"]
    assert book.idle_lines(DUCK) == ["鸭的"]
