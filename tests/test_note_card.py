"""心意卡：卡上的字一行不少地画在纸上，没写给谁、没落款就不写那一行；小屏幕上不出界。"""

from pathlib import Path

import pytest
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QFontMetricsF, QImage, QPainter
from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea

from deskling.behavior.cards import NoteCard
from deskling.core import i18n
from deskling.ui import fonts, note_card
from deskling.ui.fonts import ui_font
from deskling.ui.note_card import (
    NOTE_SCALE,
    NOTE_W,
    NoteCardDialog,
    card_text,
    draw_paw,
    full_text,
    paw_path,
    render_note_card,
    wrap,
)
from deskling.ui.screens import screen_of

FULL = NoteCard(
    "二月十四，写给你",
    "小陈",
    ("我们是 2026年12月24日 见的第一面", "一起熬过 2 个夜", "我还记得：喜欢喝拿铁"),
    "花就不送了，我在屏幕边上",
    "猫猫",
)
FULL_EN = NoteCard(
    "Feb 14, written to you",
    "Chen",
    (
        "We first met on Dec 24, 2026",
        "1 late night together",
        "I still remember: send the weekly report before Friday afternoon",
    ),
    "No flowers. I'm at the edge of your screen",
    "Mochi",
)
BARE = NoteCard("心意卡", "", ("先记一笔：你收到了这张卡", "", "   "), "花就不送了", "")


def _ink(image):
    """深色的像素有多少（字是深色的，纸是白的）。"""
    raw = bytes(image.constBits())
    return sum(
        1
        for i in range(0, len(raw), 4)
        if raw[i + 3] > 120 and raw[i + 2] < 150 and raw[i + 1] < 140 and raw[i] < 140
    )


def _paper(pixmap):
    """位图中间写着字的那一块（去掉纸边、描边和里面那圈细线）。"""
    image = pixmap.toImage()
    assert not pixmap.isNull(), "画得出位图"
    return image.copy(QRect(60, 60, image.width() - 120, image.height() - 120))


def _paper_shot(dialog):
    """窗口截下来，只留纸上写着字的那一块（窗口底、纸边、下面的按钮都不要）。"""
    shot = dialog.grab().toImage()
    paper = dialog.card_size()
    return shot.copy(QRect(paper.x() + 35, paper.y() + 35, paper.width() - 70, paper.height() - 70))


def _buttons(dialog):
    """窗口上真的显示出来的按钮（有的卡没有草稿，「复制」那个是藏着的）。"""
    return [button.text() for button in dialog.findChildren(QPushButton) if not button.isHidden()]


def _status(dialog):
    return next(label for label in dialog.findChildren(QLabel) if label.text()).text()


def _status_label(dialog):
    """写着「已保存到…」的那条小字。"""
    return next(label for label in dialog.findChildren(QLabel) if "font-size" in label.styleSheet())


# ---------------------------------------------------------------- 卡上的字
def test_card_text_is_title_lines_and_sign():
    title, lines, sign = card_text(FULL)
    assert title == "二月十四，写给你" and sign == "猫猫"
    assert lines == [
        "给 小陈",
        "我们是 2026年12月24日 见的第一面",
        "一起熬过 2 个夜",
        "我还记得：喜欢喝拿铁",
        "花就不送了，我在屏幕边上",
    ], "「给谁」在最前，收尾那句在最后"
    assert full_text(FULL).splitlines() == [title, *lines, sign]


def test_no_addressee_or_sign_means_no_such_line():
    title, lines, sign = card_text(BARE)
    assert title == "心意卡" and sign == ""
    assert lines == ["先记一笔：你收到了这张卡", "花就不送了"], "空的行不占位"
    assert "给" not in full_text(BARE), "没写给谁，就不写「给 」"
    assert "To " not in full_text(BARE)
    for broken in (NoteCard("", "", (), "", ""), NoteCard(None, None, None, None, None)):
        assert card_text(broken) == ("", [], ""), "什么都没写也不出错"


def test_the_addressee_follows_the_ui_language():
    _title, lines, _sign = card_text(FULL)
    assert lines[0] == "给 小陈"
    i18n.set_language("en")
    assert card_text(FULL)[1][0] == "To 小陈", "「给谁」是界面词条，跟着界面语言走"


# ---------------------------------------------------------------- 折行
def test_wrap_breaks_english_at_spaces_and_keeps_punctuation_off_line_starts(qapp):
    metrics = QFontMetricsF(ui_font(15))
    text = "I still remember: send the weekly report before Friday afternoon"
    lines = wrap(text, metrics, 220)
    assert len(lines) > 1
    assert all(metrics.horizontalAdvance(line) <= 220 for line in lines)
    assert " ".join(lines) == text, "一个词不少"
    assert all("  " not in line and line == line.strip() for line in lines)

    chinese = "我特别喜欢在下雨天喝一杯热热的拿铁然后看窗外发呆，慢慢地。"
    narrow = 130
    rows = wrap(chinese, metrics, narrow)
    assert len(rows) > 1 and "".join(rows) == chinese
    for row in rows:
        assert metrics.horizontalAdvance(row) <= narrow + metrics.horizontalAdvance("，")
    assert all(not row.startswith("，") for row in rows[1:]), "逗号不掉到行首"
    assert all(not row.endswith("（") for row in rows), "开括号不留在行尾"
    assert wrap("", metrics, 100) == [] and wrap("   ", metrics, 100) == []
    assert wrap("短的", metrics, 100) == ["短的"]
    assert wrap("一 个 字", metrics, 1000) == ["一 个 字"], "放得下就不折"


# ---------------------------------------------------------------- 爪印
def test_both_kinds_of_paw_are_small_closed_shapes(qapp):
    for kind in ("cat", "bird", "something-else"):
        box = paw_path(kind).boundingRect()
        assert not box.isEmpty() and 0.7 <= box.width() <= 1.0 and 0.6 <= box.height() <= 1.0
        assert box.contains(QPointF(0.0, 0.0)), "以脚掌中心为原点"
    assert paw_path("cat") == paw_path("cat"), "同一个样子算一次就够"
    assert paw_path("cat") != paw_path("bird")
    assert paw_path("unknown") == paw_path("cat"), "不认识的按猫算"

    for kind in ("cat", "bird"):
        image = QImage(30, 30, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_paw(p, 15.0, 15.0, 24.0, kind=kind)
        p.end()
        raw = bytes(image.constBits())
        lit = sum(1 for i in range(3, len(raw), 4) if raw[i])
        assert 60 < lit < 900, (kind, "画得出来，是一枚脚印而不是一整块")
        assert all(raw[i] == 0 for i in (3, 3 + 29 * 4, 3 + 29 * 30 * 4 + 29 * 4)), "不出图"


# ---------------------------------------------------------------- 画出来
@pytest.mark.parametrize("card", [FULL, FULL_EN, BARE], ids=["zh", "en", "bare"])
def test_the_whole_card_renders(qtbot, card):
    pixmap = render_note_card(card)
    assert pixmap.devicePixelRatio() == NOTE_SCALE
    assert pixmap.width() == NOTE_W * NOTE_SCALE and pixmap.height() > 200 * NOTE_SCALE
    assert _ink(_paper(pixmap)) > 400, "字画上去了"

    dialog = NoteCardDialog(card)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    assert dialog.grab().width() >= NOTE_W and dialog.grab().height() > 200
    assert _ink(_paper_shot(dialog)) > 400, "窗口里的那张纸也写着字"
    assert dialog.full_text() == full_text(card)


def test_long_lines_make_the_paper_taller_not_wider(qtbot):
    short = render_note_card(FULL)
    tall = render_note_card(FULL_EN)
    assert short.width() == tall.width() == NOTE_W * NOTE_SCALE
    assert tall.height() > short.height(), "英文折的行多，纸长高一点"
    assert _ink(_paper(tall)) > _ink(_paper(short)), "折出来的行一行不少地画了上去"


def test_a_small_screen_keeps_the_window_inside(qtbot):
    dialog = NoteCardDialog(FULL)
    qtbot.addWidget(dialog)
    assert dialog.size().width() <= 700 and dialog.size().height() <= 520, "本来就放得下"
    dialog.fit_screen(QRect(0, 0, 700, 900))
    assert dialog.findChild(QScrollArea).verticalScrollBar().maximum() == 0, "放得下不出滚动条"

    english = NoteCardDialog(FULL_EN)
    qtbot.addWidget(english)
    english.show()
    qtbot.waitExposed(english)
    english.fit_screen(QRect(0, 0, 700, 520))
    assert QRect(0, 0, 700, 520).contains(english.frameGeometry()), "窄屏上不出界"

    # 屏幕比卡片矮得多：卡片在窗口里滚动，窗口自己不出界
    english.fit_screen(QRect(0, 0, 700, 300))
    assert QRect(0, 0, 700, 300).contains(english.frameGeometry())
    assert english.findChild(QScrollArea).verticalScrollBar().maximum() > 0, "卡片改成在里面滚"
    assert _ink(_paper_shot(english)) > 400, "滚着的纸照样看得见字"

    # 摆到屏幕外面去的，拉回来
    english.move(9000, 9000)
    english.fit_screen(QRect(100, 50, 700, 520))
    assert QRect(100, 50, 700, 520).contains(english.frameGeometry())


def test_first_show_fits_the_screen_it_is_on(qtbot):
    dialog = NoteCardDialog(FULL_EN)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    assert screen_of(dialog).availableGeometry().contains(dialog.frameGeometry())


def test_dialog_texts_follow_the_ui_language(qtbot):
    dialog = NoteCardDialog(FULL)
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "心意卡"
    assert _buttons(dialog) == ["存成图片", "收好"]
    assert "给 小陈" in dialog.full_text()
    i18n.set_language("en")
    try:
        dialog.retranslate()
        assert dialog.windowTitle() == "A little note"
        assert _buttons(dialog) == ["Save as image", "Keep it"]
        assert "To 小陈" in dialog.full_text() and "给 " not in dialog.full_text()
        picture = dialog.findChild(QScrollArea).widget()
        assert picture.accessibleName() == "A little note"
        assert picture.accessibleDescription() == full_text(FULL)
    finally:
        i18n.set_language("zh")
    dialog.retranslate()
    assert _buttons(dialog) == ["存成图片", "收好"] and "给 小陈" in dialog.full_text()


# ---------------------------------------------------------------- 存图
def test_saving_writes_a_double_size_png(qtbot, tmp_path):
    dialog = NoteCardDialog(FULL, save_dir=tmp_path)
    qtbot.addWidget(dialog)
    target = tmp_path / "cards" / "note.png"
    assert dialog.save_image(target) == target
    saved = QImage(str(target))
    assert saved.width() == NOTE_W * NOTE_SCALE and saved.height() > 200 * NOTE_SCALE
    assert _ink(saved.copy(QRect(60, 60, saved.width() - 120, saved.height() - 120))) > 400
    assert _status(dialog) == f"已保存到 {target}"


def test_the_save_dialog_only_comes_up_when_no_target_is_given(qtbot, tmp_path, monkeypatch):
    asked = []

    def choose(parent, title, start, filter_):
        asked.append((title, start))
        return "", ""

    monkeypatch.setattr(note_card.QFileDialog, "getSaveFileName", choose)
    dialog = NoteCardDialog(FULL, save_dir=tmp_path)
    qtbot.addWidget(dialog)
    assert dialog.save_image() is None, "没选文件就不存"
    assert asked == [("存成图片", str(tmp_path / "deskling-note.png"))]
    assert list(tmp_path.iterdir()) == []
    assert all(not label.text() for label in dialog.findChildren(QLabel)), "没存就没话说"

    monkeypatch.setattr(
        note_card.QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "a.png"), "")
    )
    assert dialog.save_image() == tmp_path / "a.png"
    assert (tmp_path / "a.png").is_file()


def test_a_failed_save_says_so(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(note_card, "save_note_card", lambda *a, **k: False)
    dialog = NoteCardDialog(FULL)
    qtbot.addWidget(dialog)
    assert dialog.save_image(tmp_path / "note.png") is None
    assert not (tmp_path / "note.png").exists()
    assert _status(dialog).startswith("没能存下图片")
    assert "#b4433a" in _status_label(dialog).styleSheet(), "没存下来是红的"
    dialog.retranslate()
    assert not _status_label(dialog).text() and "#9a9188" in _status_label(dialog).styleSheet(), (
        "换了语言，话说清了，颜色也回到平时的"
    )


def test_the_status_text_follows_the_ui_text_size(qtbot):
    previous = fonts.set_text_size("l")
    try:
        dialog = NoteCardDialog(FULL)
        qtbot.addWidget(dialog)
        assert f"font-size: {fonts.scaled(12)}px" in _status_label(dialog).styleSheet(), (
            "界面字号放大了，状态条的小字也跟着放大"
        )
    finally:
        fonts.set_text_size(previous)


def test_save_note_card_reports_io_errors(qapp, tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "mkdir", refuse)
    assert note_card.save_note_card(tmp_path / "x.png", FULL) is False
