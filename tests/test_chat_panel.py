"""聊天输入面板：按回车把原文递给回调（清空归窗口层，答完才清），Esc 关掉；
替 AI 想的那阵子输入框只读、提示语换成等待中的。忙时不重复发是 ``Conversation.ask``
的职责（tests/test_ai.py 锁着），面板只管把话递过去。

（QTest.keyClicks 只敲得动 ASCII，塞中文用 ``insert``，效果一样：文本进了输入框。）
"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from deskling.ui import fonts
from deskling.ui.chat_panel import ChatPanel


@pytest.fixture
def sent():
    return []


@pytest.fixture
def panel(qapp, sent):
    p = ChatPanel(sent.append)
    yield p
    p.close()


def test_enter_hands_the_text_to_the_callback(qapp, panel, sent):
    panel.input.insert("在吗")
    QTest.keyClick(panel.input, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
    assert sent == ["在吗"]
    assert panel.text() == "在吗"  # 面板不清空：等 AI 答完，窗口层才 clear


def test_begin_and_end_send_switch_read_only_and_placeholder(qapp, panel):
    panel.begin_send()
    assert panel.input.isReadOnly()
    assert panel.input.placeholderText() == fonts.chat_thinking_placeholder()
    panel.end_send()
    assert not panel.input.isReadOnly()
    assert panel.input.placeholderText() == fonts.chat_placeholder()


def test_escape_closes_the_panel(qapp, panel, sent):
    panel.show()
    panel.input.insert("还没发出去的话")
    QTest.keyClick(panel, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    assert not panel.isVisible()
    assert sent == []  # Esc 是关掉，不是发送


def test_clear_resets_the_input(qapp, panel, sent):
    panel.input.insert("一段话")
    panel.clear()
    assert panel.text() == ""
