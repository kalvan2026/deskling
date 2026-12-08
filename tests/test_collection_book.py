"""收藏册：叼回来的都在，没叼回来的只留「?」，不说进度；东西多了在里头滚动，窗口不长个。"""

from datetime import date

import pytest
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtWidgets import QLabel, QProgressBar, QPushButton, QScrollArea, QWidget

from deskling.behavior.collection import ITEMS, describe
from deskling.core import i18n
from deskling.ui import collection_book
from deskling.ui.collection_book import (
    BOOK_H,
    BOOK_W,
    MIN_H,
    MIN_W,
    CollectionBookDialog,
    columns_for,
    format_when,
    parse_when,
)
from deskling.ui.screens import screen_of

# 还没合并进 resources/i18n 的词条（和 build/tmp/windows/i18n.json 一致）。
# 英文里月份和日子之间是不换行空格，「Mar 5」不会被拆成两行。
WORDS = {
    "collection_title": ("收藏册", "Collection"),
    "collection_title_named": ("{name}的收藏册", "{name}'s collection"),
    "collection_empty": ("它还没叼回来过东西。", "It hasn't brought anything back yet."),
    "collection_group_found": ("它叼回来的", "Brought back"),
    "collection_group_gifts": ("它送你的", "Given to you"),
    "collection_day": ("{m}月{d}日", "{mon}\u00a0{d}"),
    "collection_day_year": ("{y}年{m}月{d}日", "{mon}\u00a0{d}, {y}"),
    "collection_brought": ("{date} 叼回来的", "Brought back {date}"),
}

TODAY = date(2026, 12, 8)
GIFTS = [("🏮", "小灯笼", "灯谜赢来的"), ("🐾", "脚印", "它走过了整个冬天")]
LITTLE_LANTERN = ("🏮", "A little lantern", "Won at the lantern riddle")


@pytest.fixture(autouse=True)
def words(monkeypatch):
    """把收藏册的词条并进内置的中英目录，并把「今天」钉在 2026 年 12 月 8 日。

    合并以后目录里已经有了，就用目录里的（setdefault），这里不再顶替。
    """
    i18n._ensure_loaded()
    for code in (i18n.ZH, i18n.EN):
        merged = dict(i18n._catalogs.get(code, {}))
        for key, pair in WORDS.items():
            merged.setdefault(key, pair[int(code == i18n.EN)])
        monkeypatch.setitem(i18n._extra, code, merged)
    monkeypatch.setattr(collection_book, "_today", lambda: TODAY)


def _picked(indexes, lang="zh", when="2026-03-05T14:03:22", *, dated=True):
    """从名单里挑几件：叼回来的带时间，送你的不带。名字和说明照着要的语言给。"""
    out = []
    for index in indexes:
        item = ITEMS[index]
        entry = [item.emoji, item.name(lang), item.note(lang)]
        if dated:
            entry.append(when)
        out.append(tuple(entry))
    return out


def _labels(widget):
    return [label.text() for label in widget.findChildren(QLabel)]


def _visible_labels(widget):
    return [label.text() for label in widget.findChildren(QLabel) if not label.isHidden()]


def _buttons(widget):
    return [button.text() for button in widget.findChildren(QPushButton)]


def _unknowns(dialog):
    return [widget for widget in dialog.findChildren(QWidget) if widget.objectName() == "unknown"]


def _all_text(dialog):
    """窗口上写着的全部的字（标题、每一块说明、按钮）。"""
    return "\n".join([dialog.windowTitle(), *_labels(dialog), *_buttons(dialog)])


def _shown(qtbot, dialog):
    """offscreen 把窗口显示出来，等布局落定，截一张图。"""
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    qtbot.wait(50)
    return dialog.grab().toImage()


def _painted(image):
    """图里和左上角那个底色不一样的像素有多少（看的是窗口上画没画出东西）。"""
    raw = bytes(image.constBits())
    corner = raw[:4]
    return sum(1 for i in range(0, len(raw), 4) if raw[i : i + 4] != corner)


def _inside(book, tile):
    """这一格左右都在滚动区的内容范围里。"""
    holder = book.widget()
    left = tile.mapTo(holder, QPoint(0, 0)).x()
    return left >= 0 and left + tile.width() <= holder.width() + 1


# ---------------------------------------------------------------- 叼回来的东西
def test_everything_it_brought_back_is_there(qapp):
    found = _picked([0])
    found += _picked([1], when="2025-11-02T09:00:00")
    found += _picked([4], when="")
    dialog = CollectionBookDialog(found, pet_name="年糕")
    assert dialog.windowTitle() == "年糕的收藏册"
    tiles = dialog.tiles()
    assert len(tiles) == 3 and _unknowns(dialog) == [], "没说有几件没叼回来，就不摆「?」"
    bug, leaf, candy = ITEMS[0], ITEMS[1], ITEMS[4]
    assert _labels(tiles[0]) == [bug.emoji, bug.zh, bug.note_zh, "3月5日 叼回来的"]
    assert _labels(tiles[1]) == [leaf.emoji, leaf.zh, leaf.note_zh, "2025年11月2日 叼回来的"], (
        "不是今年的才带上年份"
    )
    assert _labels(tiles[2]) == [candy.emoji, candy.zh, candy.note_zh, ""], "没记时间就不写日期"
    assert tiles[2].findChildren(QLabel)[-1].isHidden()
    assert _visible_labels(dialog)[:3] == ["年糕的收藏册", describe(3, "zh"), "它叼回来的"]
    assert "它送你的" not in _visible_labels(dialog), "没有送你的东西，那个组标题不显示"
    assert _buttons(dialog) == ["关闭"]


def test_the_title_is_plain_without_a_name(qapp):
    assert CollectionBookDialog([]).windowTitle() == "收藏册"
    assert CollectionBookDialog([], pet_name="  ").windowTitle() == "收藏册"


def test_what_it_has_not_brought_back_stays_a_secret(qapp):
    dialog = CollectionBookDialog(_picked([0, 1, 2]), hidden=3)
    unknowns = _unknowns(dialog)
    assert len(unknowns) == 3, "没叼回来几件就摆几块「?」"
    assert all(_labels(unknown) == ["?"] for unknown in unknowns), "只写一个问号"
    text = _all_text(dialog)
    assert text.count("?") == 3
    for item in ITEMS[3:]:
        for word in (item.emoji, item.zh, item.en, item.note_zh, item.note_en):
            assert word not in text, (item.id, word, "没叼回来的东西，名字说明都不透露")
    assert describe(3, "zh") in text, "标题旁那句还是照常说"
    assert len(dialog.tiles()) == 6


def test_there_is_no_progress_to_read(qapp):
    dialog = CollectionBookDialog(_picked([0, 4, 7]), hidden=5, gifts=GIFTS[:1])
    text = _all_text(dialog)
    for word in ("/", "还差", "集齐", "件", "%"):
        assert word not in text, word
    assert dialog.findChildren(QProgressBar) == []
    assert _buttons(dialog) == ["关闭"], "没有兑换，没有奖励，只有关闭"
    assert len(dialog.tiles()) == 3 + 5 + 1


def test_an_empty_collection_says_one_calm_line(qtbot):
    dialog = CollectionBookDialog([], hidden=len(ITEMS), pet_name="年糕")
    assert _visible_labels(dialog) == ["年糕的收藏册", "它还没叼回来过东西。"]
    assert dialog.tiles() == () and _unknowns(dialog) == [], "一件都没叼回来过，连「?」也不摆"
    assert _buttons(dialog) == ["关闭"]
    image = _shown(qtbot, dialog)
    assert dialog.size() == QSize(BOOK_W, BOOK_H)
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0
    assert _painted(image) > 200, "标题和那一句说明画出来了"


# ---------------------------------------------------------------- 摆得下
def test_a_lot_of_things_scroll_instead_of_growing(qtbot):
    dialog = CollectionBookDialog(
        _picked(range(8)), hidden=4, gifts=_picked([9, 10, 11], dated=False)
    )
    image = _shown(qtbot, dialog)
    assert dialog.size() == QSize(BOOK_W, BOOK_H), "东西再多窗口也不长个"
    tiles = dialog.tiles()
    assert len(tiles) == 15 and len(_unknowns(dialog)) == 4
    assert _labels(tiles[0])[1] == ITEMS[0].zh
    book = dialog.findChild(QScrollArea)
    assert book.verticalScrollBar().maximum() > 0, "摆不下的在里头滚动"
    assert book.horizontalScrollBar().maximum() == 0, "左右不滚"
    assert len({tile.width() for tile in tiles}) == 1, "每一格一样宽"
    assert len({tile.x() for tile in tiles[:12]}) == 3, "默认窗口里排成三列"
    assert all(_inside(book, tile) for tile in tiles), "不出左右两边"
    assert _painted(image) > 1000

    # 屏幕小：连边框一起收进去，格子重排成更少的列，还是不出左右两边
    dialog.fit_screen(QRect(0, 0, 420, 300))
    qtbot.wait(50)
    assert QRect(0, 0, 420, 300).contains(dialog.frameGeometry())
    assert book.verticalScrollBar().maximum() > 0 and book.horizontalScrollBar().maximum() == 0
    assert len({tile.x() for tile in tiles[:12]}) == 2, "窄窗口里重排成两列"
    assert len({tile.width() for tile in tiles}) == 1
    assert all(_inside(book, tile) for tile in tiles)


def test_a_small_screen_shrinks_the_window_and_keeps_it_on_screen(qtbot):
    dialog = CollectionBookDialog(_picked([0, 1, 2]), hidden=2)
    qtbot.addWidget(dialog)
    dialog.fit_screen(QRect(0, 0, 480, 360))
    assert dialog.size() == QSize(480, 360)
    dialog.fit_screen(QRect(0, 0, 100, 100))
    assert dialog.size() == QSize(MIN_W, MIN_H), "再小也得摆得下一格"
    dialog.show()
    qtbot.waitExposed(dialog)
    assert screen_of(dialog).availableGeometry().contains(dialog.frameGeometry())
    dialog.move(9000, 9000)
    dialog.fit_screen(QRect(10, 20, 480, 360))
    assert dialog.frameGeometry() == QRect(10, 20, 480, 360), "摆到屏幕外面的挪回来"


def test_the_window_can_be_filled_again(qapp):
    dialog = CollectionBookDialog([], hidden=len(ITEMS))
    assert dialog.tiles() == ()
    dialog.set_items(_picked([5, 6]), hidden=1, gifts=GIFTS)
    assert len(dialog.tiles()) == 5, "2 件叼回来的、1 块「?」、2 件送的"
    assert len(_unknowns(dialog)) == 1
    assert _labels(dialog.tiles()[0])[1] == ITEMS[5].zh
    assert _visible_labels(dialog)[:3] == ["收藏册", describe(2, "zh"), "它叼回来的"]
    assert "它送你的" in _visible_labels(dialog), "有送你的东西才显示那个组标题"
    dialog.set_items([], hidden=3)
    assert dialog.tiles() == ()
    assert _visible_labels(dialog)[:2] == ["收藏册", "它还没叼回来过东西。"]
    assert all(
        "叼回来的" not in text and "送你的" not in text for text in _visible_labels(dialog)[2:]
    )


def test_changing_the_contents_while_it_is_open(qtbot):
    many = {"gifts": _picked([9, 10, 11], dated=False)}
    dialog = CollectionBookDialog(_picked(range(8)), hidden=4, **many)
    _shown(qtbot, dialog)
    book = dialog.findChild(QScrollArea)
    bar = book.verticalScrollBar()
    assert bar.maximum() > 0
    narrow = dialog.tiles()[0].width()

    # 东西变少了：滚动条收回去，格子按变宽了的 viewport 重排，右边不留一条空白
    dialog.set_items(_picked([0, 1]))
    qtbot.wait(50)
    assert not bar.isVisible() and bar.maximum() == 0
    tiles = dialog.tiles()
    assert len(tiles) == 2 and len({tile.width() for tile in tiles}) == 1
    assert tiles[0].width() > narrow, "滚动条让出来的地方给了格子"
    assert all(_inside(book, tile) for tile in tiles)

    # 东西又多起来：滚动条再出来，格子让出它的地方，还是不出左右两边
    dialog.set_items(_picked(range(8)), hidden=4, **many)
    qtbot.wait(50)
    assert bar.isVisible() and bar.maximum() > 0
    tiles = dialog.tiles()
    assert len(tiles) == 15 and len({tile.width() for tile in tiles}) == 1
    assert tiles[0].width() == narrow
    assert all(_inside(book, tile) for tile in tiles)
    assert dialog.size() == QSize(BOOK_W, BOOK_H), "窗口自己不变大"


# ---------------------------------------------------------------- 语言和日期
def test_english(qtbot):
    i18n.set_language("en")
    found = _picked([0], lang="en")
    found += _picked([3], lang="en", when="2025-11-02T09:00:00")
    found += _picked([4], lang="en", when="")
    dialog = CollectionBookDialog(found, hidden=2, gifts=[LITTLE_LANTERN], pet_name="Mochi")
    assert dialog.windowTitle() == "Mochi's collection"
    assert _visible_labels(dialog)[:3] == ["Mochi's collection", describe(3, "en"), "Brought back"]
    assert "Given to you" in _visible_labels(dialog)
    assert _buttons(dialog) == ["Close"]
    bug, clip, candy = ITEMS[0], ITEMS[3], ITEMS[4]
    tiles = dialog.tiles()
    assert _labels(tiles[0]) == [bug.emoji, bug.en, bug.note_en, "Brought back Mar\u00a05"]
    assert _labels(tiles[1]) == [clip.emoji, clip.en, clip.note_en, "Brought back Nov\u00a02, 2025"]
    assert _labels(tiles[2]) == [candy.emoji, candy.en, candy.note_en, ""]
    assert _labels(tiles[5]) == [*LITTLE_LANTERN, ""], "送你的那组不写日期"
    assert all(_labels(unknown) == ["?"] for unknown in _unknowns(dialog))
    image = _shown(qtbot, dialog)
    assert _painted(image) > 1000

    i18n.set_language("zh")
    dialog.retranslate()
    assert dialog.windowTitle() == "Mochi的收藏册"
    assert _visible_labels(dialog)[:3] == ["Mochi的收藏册", describe(3, "zh"), "它叼回来的"]
    assert "它送你的" in _visible_labels(dialog)
    assert _labels(dialog.tiles()[0])[3] == "3月5日 叼回来的"
    assert _buttons(dialog) == ["关闭"]


def test_dates_are_short_unless_they_are_from_another_year():
    assert parse_when("2026-03-05T14:03:22") == date(2026, 3, 5)
    assert parse_when("2026-03-05") == date(2026, 3, 5)
    for bad in ("", None, "yesterday", "2026-13-40", "0000"):
        assert parse_when(bad) is None
        assert format_when(bad) == "", "认不出来的时间就什么都不写"
    assert collection_book._today() == TODAY, "「今天」走的是模块里那一个函数"
    assert format_when("2026-03-05T14:03:22") == "3月5日"
    assert format_when("2025-11-02T09:00:00") == "2025年11月2日", "不是今年的带上年份"
    assert format_when("2026-03-05T14:03:22", today=date(2026, 3, 5)) == "3月5日"
    assert format_when("2026-03-05T14:03:22", today=date(2027, 1, 1)) == "2026年3月5日"
    i18n.set_language("en")
    assert format_when("2026-03-05T14:03:22") == "Mar\u00a05", "跟着界面语言走"
    assert format_when("2025-11-02T09:00:00") == "Nov\u00a02, 2025"
    assert format_when("2025-11-02T09:00:00", today=date(2025, 12, 31)) == "Nov\u00a02", (
        "英文里同年的也不带年份"
    )


def test_columns_follow_the_width():
    assert columns_for(520) == 3, "默认窗口里三列"
    assert columns_for(636) == 4 and columns_for(635) == 3
    assert columns_for(364) == 2 and columns_for(200) == 1
    assert columns_for(100) == 1 and columns_for(0) == 1 and columns_for(-5) == 1, "至少一列"
