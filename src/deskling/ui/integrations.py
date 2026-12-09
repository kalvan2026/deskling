"""设置窗口「集成」页里的零件：每条内置集成一块，下面是它问你什么。

一块从上到下是：开关和名字、一句话说它干什么、它能碰你什么、现在怎么样；再往下缩进一点，
是它问你的那几样，一样一行。问什么由集成自己声明（``plugins/base.py`` 的 ``Setting``），
这里照着声明现做控件：一行字、一个文件、几个里挑一个、好几行（一行一条，末尾留着一行空的）。

这里只管画和收集你答的，不存盘、不过问合不合法：值交给 ``SettingsDialog.values()``，
按声明洗一遍再落盘、再递给宿主（``Integration.current_values``）。

页本身（小节、排序、登记进搜索）在 ``ui/settings.py``；这里只是零件。
"""

from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from deskling.core import i18n
from deskling.plugins.base import (
    CHOICE,
    FAILED,
    LINES,
    OFF,
    PATH,
    PERMISSIONS,
    PICK_FOLDER,
    Setting,
)

FIELD_WIDTH = 280  # 单行框的宽度：和 AI 页的文本框右缘一条线
BUTTON_WIDTH = 28  # 「选…」「去掉这一行」的按钮一样宽，右缘才对得齐
BUTTON_GAP = 6  # 框和它旁边的按钮之间
LINE_GAP = 4  # 好几行的时候行与行之间
_EDIT_WITH_BUTTON = FIELD_WIDTH - BUTTON_WIDTH - BUTTON_GAP  # 旁边还跟着一个按钮的单行框
_PERMISSION = {permission.id: permission for permission in PERMISSIONS}


class SettingField(QWidget):
    """它问你的一样东西的输入格。``value()`` 是你现在答的，``edited`` 在你改完一样东西时发。

    一行字、一个文件、一个文件夹，回车或者点到别处才算改完（打字打到一半不算）；挑一个是选了就算；
    好几行是一格一格的单行框，一行一条，末尾永远留着一行空的，往里打字就多出一条。
    """

    edited = Signal()

    def __init__(
        self, setting: Setting, plugin_id: str, value: Any = None, parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self._setting = setting
        self._plugin_id = plugin_id
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        if setting.kind == CHOICE:
            self._combo = QComboBox(self)
            self._combo.setFixedWidth(FIELD_WIDTH)
            for choice in setting.choices:
                self._combo.addItem("", userData=choice)
            wanted = (
                value if isinstance(value, str) and value in setting.choices else setting.default
            )
            self._combo.setCurrentIndex(max(0, self._combo.findData(wanted)))
            self._combo.currentIndexChanged.connect(lambda _index: self.edited.emit())
            box.addWidget(self._combo)
        elif setting.kind == LINES:
            self._lines = _LinesBox(
                [str(item) for item in value] if isinstance(value, (list, tuple)) else [], self
            )
            self._lines.edited.connect(self.edited)
            box.addWidget(self._lines)
        else:
            self._edit = QLineEdit("" if value is None else str(value), self)
            self._edit.setClearButtonEnabled(True)
            self._shown = self._edit.text()
            self._edit.editingFinished.connect(self._on_text_done)
            if setting.kind == PATH:
                self._edit.setFixedWidth(_EDIT_WITH_BUTTON)
                self._pick = QToolButton(self)
                self._pick.setFixedWidth(BUTTON_WIDTH)
                self._pick.clicked.connect(self._choose_file)
                box.setSpacing(BUTTON_GAP)
                box.addWidget(self._edit)
                box.addWidget(self._pick)
            else:
                self._edit.setFixedWidth(FIELD_WIDTH)
                box.addWidget(self._edit)

    def value(self) -> Any:
        if self._setting.kind == CHOICE:
            return self._combo.currentData()
        if self._setting.kind == LINES:
            return self._lines.value()
        return self._edit.text()

    def retranslate(self) -> None:
        """换了一种界面语言：选项的话、「选…」按钮上的字跟着换。"""
        if self._setting.kind == CHOICE:
            for index in range(self._combo.count()):
                self._combo.setItemText(
                    index, self._setting.option_name(self._plugin_id, self._combo.itemData(index))
                )
        elif self._setting.kind == PATH:
            self._pick.setText(i18n.tr("plugins_pick"))
            self._pick.setToolTip(i18n.tr("plugins_pick"))

    def _on_text_done(self) -> None:
        text = self._edit.text()
        if text == self._shown:
            return  # 点走了，可什么都没改
        self._shown = text
        self.edited.emit()

    def _choose_file(self) -> None:
        """旁边的「选…」：要的是文件就打开选文件的对话框，要的是文件夹就选文件夹。"""
        start = self._edit.text().strip() or ""
        if self._setting.pick == PICK_FOLDER:
            name = QFileDialog.getExistingDirectory(self, i18n.tr("plugins_pick_folder"), start)
        else:
            name, _chosen = QFileDialog.getOpenFileName(self, i18n.tr("plugins_pick_file"), start)
        if not name:
            return
        self._edit.setText(name)
        self._on_text_done()


class _LinesBox(QWidget):
    """好几行：一行一条。每行一个单行框和一个去掉它的按钮，末尾留着一行空的。
    行里不放清除按钮：框右边那个 ✕ 就是「这一行不要了」，两个叉并排容易点错。

    改完一样东西才说一声（回车、点到别处、去掉一行）：值和上次说出去的一样就不吵。
    """

    edited = Signal()

    def __init__(self, lines: Sequence[str], parent: Optional[QWidget]) -> None:
        super().__init__(parent)
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 0, 0, 0)
        self._box.setSpacing(LINE_GAP)
        self._edits: List[QLineEdit] = []
        self._removes: List[QToolButton] = []  # 和 _edits 一行一个，一一对应
        for text in lines:
            self._add_line(text)
        self._add_line("")
        self._sent = self.value()

    def value(self) -> List[str]:
        return [edit.text().strip() for edit in self._edits if edit.text().strip()]

    def _add_line(self, text: str) -> None:
        edit = QLineEdit(text, self)
        edit.setFixedWidth(_EDIT_WITH_BUTTON)
        remove = QToolButton(self)
        remove.setFixedWidth(BUTTON_WIDTH)
        remove.setText("✕")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(BUTTON_GAP)
        row.addWidget(edit)
        row.addWidget(remove)
        self._box.addLayout(row)
        self._edits.append(edit)
        self._removes.append(remove)
        edit.textChanged.connect(lambda _text: self._on_typed(edit))
        edit.editingFinished.connect(self._settle)
        remove.clicked.connect(lambda: self._remove_line(edit, remove))

    def _on_typed(self, edit: QLineEdit) -> None:
        if edit is self._edits[-1] and edit.text().strip():
            self._add_line("")  # 末尾那行有了字：再留一行空的

    def _settle(self) -> None:
        now = self.value()
        if now != self._sent:
            self._sent = now
            self.edited.emit()

    def _remove_line(self, edit: QLineEdit, remove: QToolButton) -> None:
        if edit is self._edits[-1]:
            edit.clear()  # 末尾那行空的去不掉，只把字清了
            return
        index = self._edits.index(edit)
        del self._edits[index]
        del self._removes[index]
        row = self._box.takeAt(index)
        if row is not None:
            row.setParent(None)
            row.deleteLater()
        edit.deleteLater()
        remove.deleteLater()
        self._settle()


def permissions_line(cls: Any, language: Optional[str] = None) -> str:
    """「它能碰你什么」那一行：几项能力的名字，中间用点隔开。"""
    return " · ".join(
        _PERMISSION[permission_id].title(language)
        for permission_id in cls.permissions
        if permission_id in _PERMISSION
    )


def state_line(host: Any, plugin_id: str, language: Optional[str] = None) -> Tuple[str, bool]:
    """「现在怎么样」：(那句话, 要不要标红)。关着的时候没什么可说的，给空串。"""
    try:
        status = host.status(plugin_id)
    except Exception:  # noqa: BLE001 - 状态只是锦上添花，问不出来就不写
        return "", False
    if status.level == OFF:
        return "", False
    return status.text(language), status.level == FAILED
