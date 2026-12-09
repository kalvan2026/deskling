"""隐私中心：它知道我什么，一目了然，想删就删。

逻辑都在 :mod:`deskling.core.privacy`（盘点、导出、删除，不依赖 Qt），这里只管
摆出来、删之前问一句、把结果写在状态条上。

:class:`PrivacyCenter` 是个普通 QWidget：嵌进设置窗口当一页，或者自己开一个窗口
都行。它不动内存里的状态——删完之后 ``on_deleted`` 会被调用，调用方要在里面
把 sim 里对应的那一份也清掉，不然下一次写盘又把它写回去。

删除是不可逆的，所以每一处删除都先弹确认框，取消是默认按钮；「全部删除」的
确认框把哪些会没、哪些留着说清楚。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from deskling import platform
from deskling.core import i18n, privacy
from deskling.ui.fonts import set_scaled_style, ui_font

log = logging.getLogger(__name__)

MIN_WIDTH = 520  # 最窄这么宽，再窄右边的「多少」一列就该挤到名字上了
BUTTON_WIDTH = 72  # 「删除」按钮至少这么宽（词长了能自己撑开），右边的两列才对得齐
STATUS_FLASH_MS = 2500  # 成功的提示停这么久，再回到默认那句话

# 配色和设置窗口是同一套（docs/design/DESIGN.md），各写一份是为了互不牵连
SURFACE = "#fbf6f0"
SIDE_EDGE = "#efe6da"
CONTENT = "#ffffff"
ROW_EDGE = "#f1ebe2"
FIELD_EDGE = "#e9d8c3"
ACCENT = "#f5a35c"
INK = "#463a34"
HINT = "#9a9188"
SECT = "#96897c"
ERROR = "#b4433a"
OK = "#3e6b46"

# 表格怎么分组、每组里谁在前：先「它记得的」，再「陪伴记录」，再「日志和缓存」，配置收尾。
# 所有类别都要在这张表里，一个只能出现一次
GROUPS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "privacy_group_mind",
        ("memory", "chat", "story", "collection", "festivals", "personality"),
    ),
    ("privacy_group_records", ("bond", "stats", "mood", "respond")),
    ("privacy_group_cache", ("logs", "cache")),
    ("privacy_group_settings", ("config",)),
)

# 没删成的原因代码 -> 一句给人看的解释
REASONS = {
    "corrupt": "privacy_reason_corrupt",
    "io": "privacy_reason_io",
    "link": "privacy_reason_link",
}

STYLE = f"""
QWidget#privacy {{ background-color: {CONTENT}; }}
QLabel {{ color: {INK}; background: transparent; font-size: 13px; }}
QLabel#hint {{ color: {HINT}; font-size: 12px; }}
QLabel#sect {{
    color: {SECT};
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.3px;
}}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QFrame#row {{ border-bottom: 1px solid {ROW_EDGE}; }}
QFrame#row:hover {{ background-color: #fbf7f1; }}
QFrame#statusbar {{
    background-color: {SURFACE};
    border-top: 1px solid {SIDE_EDGE};
}}
QPushButton {{
    font-size: 13px;
    background-color: #ffffff;
    color: {INK};
    border: 1px solid {FIELD_EDGE};
    border-radius: 8px;
    padding: 5px 14px;
    min-height: 20px;
}}
QPushButton:hover {{ background-color: #fff3e2; border-color: {ACCENT}; }}
QPushButton:pressed {{ background-color: #ffe8cb; }}
/* 空着的类别：按钮灰掉，一眼看得出这儿没什么可删的 */
QPushButton:disabled {{ color: {HINT}; background-color: #fbf8f4; border-color: #f0e8dd; }}
QPushButton#small {{ padding: 3px 10px; min-height: 18px; }}
"""


def _confirm(parent: QWidget, title: str, text: str, confirm_key: str) -> bool:
    """两颗按钮的确认框：一颗「取消」，一颗是那件要确认的事。回车和 Esc 都算取消。

    按钮的文字走 i18n 而不用 Qt 自带的 Yes/No：那两颗不会跟着界面语言换。
    """
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setText(text)
    cancel = box.addButton(i18n.tr("cancel"), QMessageBox.ButtonRole.RejectRole)
    confirm = box.addButton(i18n.tr(confirm_key), QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is confirm


def _note(text: str = "") -> QLabel:
    """一句说明小字：暖灰、12px、会自动换行。"""
    label = QLabel(text)
    label.setObjectName("hint")
    label.setWordWrap(True)
    return label


def _join(parts: Sequence[str], zh: str = "、") -> str:
    """把几段名字连成一句。中文用顿号（或者 ``zh`` 给的别的），英文用逗号分号。"""
    return (
        ("; " if zh == "；" else ", ").join(parts) if i18n.language() == i18n.EN else zh.join(parts)
    )


def _unit(category: str, count: int) -> str:
    unit = i18n.tr("privacy_unit_" + category)
    # 英文的单位词都是规则复数，正好一条的时候把结尾的 s 去掉
    if count == 1 and i18n.language() == i18n.EN and unit.endswith("s"):
        unit = unit[:-1]
    return unit


def _amount_text(item: privacy.DataItem) -> str:
    """右边那一格：「23 条 · 4 KB」；什么都没有就直说。"""
    if item.empty:
        return i18n.tr("privacy_empty")
    parts = []
    if item.count is not None:
        parts.append(i18n.tr("privacy_count", n=item.count, unit=_unit(item.id, item.count)))
    parts.append(privacy.human_size(item.bytes))
    return " · ".join(parts)


def _names(categories: Sequence[str]) -> str:
    return _join([i18n.tr("privacy_name_" + cat) for cat in categories])


class _Status(QLabel):
    """状态条：一行放不下就从中间省略——路径再长也不会把窗口撑宽。全文在工具提示里。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._message = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def message(self) -> str:
        """没省略过的全文。"""
        return self._message

    def setMessage(self, text: str) -> None:
        self._message = text
        self.setToolTip(text)
        self._refit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refit()

    def _refit(self) -> None:
        room = max(0, self.width() - 4)
        text = self.fontMetrics().elidedText(self._message, Qt.TextElideMode.ElideMiddle, room)
        if text != self.text():
            self.setText(text)


class PrivacyRow(QFrame):
    """表格里的一行：左边名字和位置，右边「多少」和「删除」（不可删的没有按钮）。"""

    def __init__(
        self,
        category: str,
        deletable: bool,
        on_delete: Callable[[], None],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.category = category
        self.setObjectName("row")
        box = QHBoxLayout(self)
        box.setContentsMargins(4, 8, 8, 8)
        box.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(1)
        self.name = QLabel()
        self.where = _note("")
        text.addWidget(self.name)
        text.addWidget(self.where)
        box.addLayout(text, 1)
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        self.amount = QLabel()
        self.amount.setAlignment(right)
        box.addWidget(self.amount, 0, right)
        self.delete_button: Optional[QPushButton] = None
        if deletable:
            self.delete_button = QPushButton()
            self.delete_button.setObjectName("small")
            self.delete_button.setMinimumWidth(BUTTON_WIDTH)
            self.delete_button.clicked.connect(lambda _checked=False: on_delete())
            box.addWidget(self.delete_button, 0)
        else:
            # 没有按钮的行留出一样宽的地方，上面几行的「多少」才对得齐
            box.addSpacing(BUTTON_WIDTH)

    def show_item(self, item: Optional[privacy.DataItem]) -> None:
        """按盘点结果更新这一行。没有东西可删的，按钮灰掉。"""
        self.amount.setText(_amount_text(item) if item is not None else "")
        if self.delete_button is not None:
            self.delete_button.setEnabled(item is not None and not item.empty)


class PrivacyCenter(QWidget):
    """「它知道我什么，一目了然，想删就删」的一页。

    ``on_deleted(ids)``：每次删除（确认之后）都会调，``ids`` 是用户要删的那几类。
    调用方要在这里把内存里对应的状态清掉——注意 ``ids`` 里包括盘上本来就没有的
    类别，那是还没写盘的那一份也得清的意思。
    ``before_delete(ids)``：动手之前调，用来把占着文件的句柄放开（比如日志），
    Windows 上文件被占用着是删不掉的。
    ``connections()``：问一句集成此刻的样子，回一个「名字、开没开、它能碰你什么」的
    清单；写了就在页面末尾多一节「它连着外面的什么」，每次露面都现问。
    """

    def __init__(
        self,
        home: Path,
        on_deleted: Optional[Callable[[Sequence[str]], None]] = None,
        parent=None,
        *,
        before_delete: Optional[Callable[[Sequence[str]], None]] = None,
        connections: Optional[Callable[[], Sequence[Tuple[str, bool, Sequence[str]]]]] = None,
    ) -> None:
        super().__init__(parent)
        self._home = Path(home)
        self._on_deleted = on_deleted
        self._before_delete = before_delete
        # 问一句「集成此刻什么样」：每一行是名字、开没开、它能碰你什么（权限的名字）。
        # 每次摆这一节都现问，所以开着关着、换了语言都是对的
        self._connections = connections
        self._links: Optional[QVBoxLayout] = None
        self._link_labels: List[QLabel] = []
        self._tr: List[Tuple[Callable[[str], None], str, dict]] = []
        self._rows: Dict[str, PrivacyRow] = {}
        self._items: Dict[str, privacy.DataItem] = {}
        self.setObjectName("privacy")
        self.setWindowTitle(i18n.tr("privacy_title"))
        self.setFont(ui_font(13))
        set_scaled_style(self, STYLE)
        self.setMinimumWidth(MIN_WIDTH)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body = QWidget()
        scroll.setWidget(self._body)
        outer.addWidget(scroll, 1)
        outer.addWidget(self._status_bar())

        self._build(self._body)
        self.refresh()

    # ------------------------------------------------------------ 搭页面
    def _put(self, setter: Callable[[str], None], key: str, **kw) -> None:
        """登记一句会随界面语言变化的文案，现在就设上。"""
        setter(i18n.tr(key, **kw))
        self._tr.append((setter, key, kw))

    def _sect(self, box: QVBoxLayout, key: str, *, first: bool = False) -> None:
        """小节标题。非第一个节头前面留出呼吸空间。"""
        if not first:
            box.addSpacing(14)
        label = QLabel()
        label.setObjectName("sect")
        box.addWidget(label)
        self._put(label.setText, key)
        box.addSpacing(4)

    def _note_key(self, box: QVBoxLayout, key: str, *, gap: int = 4) -> QLabel:
        note = _note()
        box.addSpacing(gap)
        box.addWidget(note)
        self._put(note.setText, key)
        return note

    def _status_bar(self) -> QFrame:
        """底部一条细状态条：删了什么、哪儿没删成、导出到哪儿了。"""
        bar = QFrame(objectName="statusbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 6, 20, 6)
        self._status = _Status()
        row.addWidget(self._status, 1)
        # 成功的提示停一会儿要回到默认那句话；定时器挂在自己身上，页面没了它也没了
        self._flash = QTimer(self)
        self._flash.setSingleShot(True)
        self._flash.timeout.connect(self._settle_status)
        self._settle_status()
        return bar

    def _build(self, body: QWidget) -> None:
        box = QVBoxLayout(body)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(0)

        # 顶部：一句话、主目录在哪、一共多大、打开主目录
        head = QHBoxLayout()
        head.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(4)
        intro = QLabel()
        intro.setWordWrap(True)
        text.addWidget(intro)
        self._home_label = _note()
        self._home_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addWidget(self._home_label)
        self._total_label = _note()
        text.addWidget(self._total_label)
        head.addLayout(text, 1)
        open_home = QPushButton()
        open_home.clicked.connect(self.open_home)
        head.addWidget(open_home, 0, Qt.AlignmentFlag.AlignTop)
        self._put(intro.setText, "privacy_intro")
        self._put(open_home.setText, "open_home")
        box.addLayout(head)
        box.addSpacing(12)

        # 表格：分组 → 行
        first = True
        for key, categories in GROUPS:
            self._sect(box, key, first=first)
            first = False
            for category in categories:
                row = PrivacyRow(
                    category,
                    category not in privacy.KEEP,
                    lambda c=category: self.delete([c]),
                )
                box.addWidget(row)
                self._rows[category] = row
                self._put(row.name.setText, "privacy_name_" + category)
                self._put(row.where.setText, "privacy_where_" + category)
                if row.delete_button is not None:
                    self._put(row.delete_button.setText, "privacy_delete")

        # 表格下面：导出、全部删除
        box.addSpacing(14)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self._export_button = QPushButton()
        self._export_button.clicked.connect(lambda _checked=False: self.choose_and_export())
        self._delete_all_button = QPushButton()
        self._delete_all_button.clicked.connect(
            lambda _checked=False: self.delete(list(privacy.CATEGORIES))
        )
        actions.addWidget(self._export_button)
        actions.addWidget(self._delete_all_button)
        actions.addStretch(1)
        self._put(self._export_button.setText, "privacy_export")
        self._put(self._delete_all_button.setText, "privacy_delete_all")
        box.addLayout(actions)
        self._note_key(box, "privacy_export_hint", gap=6)

        # 关于 AI 和联网
        self._sect(box, "privacy_group_ai")
        first_note = True
        for key in ("privacy_ai_offline", "privacy_ai_sends", "privacy_ai_update"):
            self._note_key(box, key, gap=0 if first_note else 6)
            first_note = False
        self._doc_path = privacy.privacy_doc_path()
        doc_row = QHBoxLayout()
        doc_row.setContentsMargins(0, 8, 0, 0)
        self._doc_button = QPushButton()
        self._doc_button.clicked.connect(lambda _checked=False: self.open_doc())
        doc_row.addWidget(self._doc_button)
        doc_row.addStretch(1)
        self._put(self._doc_button.setText, "privacy_doc")
        box.addLayout(doc_row)
        if self._doc_path is None:
            self._doc_button.hide()  # 打包版没带这份文档：按钮就不摆了
        # 它连着外面的什么：每条集成一行。不登记文案，摆的时候现问、现拼
        if self._connections is not None:
            self._sect(box, "privacy_group_integrations")
            self._note_key(box, "privacy_integrations_rule", gap=0)
            self._links = QVBoxLayout()
            self._links.setSpacing(4)
            box.addSpacing(8)
            box.addLayout(self._links)
        box.addStretch(1)

    # ------------------------------------------------------------ 看到的样子
    def categories(self) -> Tuple[str, ...]:
        """表格里从上到下的类别 id。"""
        return tuple(self._rows)

    def row(self, category: str) -> Optional[PrivacyRow]:
        return self._rows.get(category)

    def item(self, category: str) -> Optional[privacy.DataItem]:
        """最近一次盘点里这个类别的结果。"""
        return self._items.get(category)

    def status_message(self) -> str:
        return self._status.message()

    def refresh(self) -> None:
        """重新盘点一遍并更新表格。删除、导出之后都会调它。"""
        self._items = {item.id: item for item in privacy.inventory(self._home)}
        self._render()

    def _render(self) -> None:
        for category, row in self._rows.items():
            row.show_item(self._items.get(category))
        total = sum(item.bytes for item in self._items.values())
        self._home_label.setText(i18n.tr("privacy_home", path=str(self._home)))
        self._total_label.setText(i18n.tr("privacy_total", size=privacy.human_size(total)))
        self._render_connections()

    def connections(self) -> Tuple[str, ...]:
        """「它连着外面的什么」那一节此刻的几行，从上到下。"""
        return tuple(label.text() for label in self._link_labels)

    def _render_connections(self) -> None:
        """照着此刻的样子重摆那一节。每次露面、每次盘点、换语言都会走到这儿。"""
        if self._links is None:
            return
        for label in self._link_labels:
            self._links.removeWidget(label)
            label.hide()
            label.setParent(None)
            label.deleteLater()
        del self._link_labels[:]
        rows: List[Tuple[str, bool, Sequence[str]]] = []
        if self._connections is not None:
            try:
                rows = list(self._connections() or [])
            except Exception:  # noqa: BLE001 - 问不出来就当没有，这一页照常
                log.exception("问不到集成此刻的样子")
        if not rows:
            self._add_link(i18n.tr("privacy_integrations_none"))
            return
        for name, is_on, permission_titles in rows:
            # 关着的也写它能碰什么：打开一个之前，先看的就是这一句
            key = "privacy_integration_" + ("on" if is_on else "off")
            titles = [str(title) for title in permission_titles]
            if titles:
                self._add_link(i18n.tr(key, name=name, perms=_join(titles)))
            else:
                self._add_link(i18n.tr(key + "_quiet", name=name))

    def _add_link(self, text: str) -> None:
        label = _note(text)
        self._link_labels.append(label)
        self._links.addWidget(label)

    def retranslate(self) -> None:
        """界面语言变了：把登记过的文案全部重放一遍，状态条回到默认那句话。"""
        for setter, key, kw in self._tr:
            setter(i18n.tr(key, **kw))
        self.setWindowTitle(i18n.tr("privacy_title"))
        self._render()
        self._settle_status()

    def showEvent(self, event) -> None:
        # 每次露面都重新盘点：设置窗口开着的时候它还在陪着，数字是会变的
        super().showEvent(event)
        self.refresh()
        self._settle_status()

    # ------------------------------------------------------------ 状态条
    def _show(self, message: str, color: str) -> None:
        self._flash.stop()
        set_scaled_style(
            self._status, f"color: {color}; font-size: 12px;"
        )  # 从这儿走，换档时才找得到
        self._status.setMessage(message)

    def _settle_status(self) -> None:
        self._show(i18n.tr("privacy_status_idle"), HINT)

    def _ok(self, message: str) -> None:
        """办成了：绿色，停一会儿回到默认那句话。"""
        self._show(message, OK)
        self._flash.start(STATUS_FLASH_MS)

    def _fail(self, message: str) -> None:
        """没办成：红色，一直留着，直到下一次操作。"""
        self._show(message, ERROR)

    # ------------------------------------------------------------ 动作
    def open_home(self) -> None:
        if not platform.open_file(self._home):
            self._fail(i18n.tr("privacy_status_open_failed"))

    def open_doc(self) -> None:
        """打开完整的隐私说明。文档不在、打不开，都不出声。"""
        if self._doc_path is not None:
            platform.open_file(self._doc_path)

    def choose_and_export(self) -> bool:
        """弹选文件夹的对话框，选好了就导出到那儿。"""
        chosen = QFileDialog.getExistingDirectory(
            self, i18n.tr("privacy_export_dialog_title"), str(Path.home())
        )
        if not chosen:
            return False
        return self.export_to(Path(chosen))

    def export_to(self, dest: Path) -> bool:
        """导出到指定的文件夹，不弹对话框。"""
        try:
            summary = privacy.export_data(self._home, Path(dest))
        except FileExistsError:
            self._fail(i18n.tr("privacy_status_export_exists"))
            return False
        except OSError as e:
            self._fail(i18n.tr("privacy_status_export_failed", reason=e.strerror or str(e)))
            return False
        except Exception:  # noqa: BLE001 - 导不出只在状态条里说一声，不能把设置窗口带崩
            log.exception("导出失败")
            self._fail(i18n.tr("privacy_status_export_failed", reason=""))
            return False
        self.refresh()
        self._ok(i18n.tr("privacy_status_exported", path=str(summary)))
        return True

    def delete(self, category_ids: Sequence[str]) -> List[str]:
        """删掉这几类（先弹确认框）。返回真的删掉了东西的类别；点了取消返回空的。"""
        wanted = set(category_ids)
        ids = [cat for cat in privacy.CATEGORIES if cat in wanted and cat not in privacy.KEEP]
        if not ids or not self._confirm_delete(ids):
            return []
        broken = not self._call(self._before_delete, ids)
        deleted: List[str] = []
        failed: Dict[str, str] = {}
        try:
            deleted = privacy.delete_data(self._home, ids)
        except privacy.DeleteError as e:
            deleted, failed = e.deleted, e.failed
        broken = not self._call(self._on_deleted, ids) or broken
        self.refresh()
        self._report(ids, deleted, failed, broken)
        return deleted

    def _call(self, hook: Optional[Callable[[Sequence[str]], None]], ids: List[str]) -> bool:
        """调调用方给的钩子。它出错了不能拦着后面的步骤——盘上该删的还得删完。"""
        if hook is None:
            return True
        try:
            hook(ids)
        except Exception:  # noqa: BLE001 - 调用方的错只记日志，删照删，状态条里说一声
            log.exception("隐私中心的回调出错")
            return False
        return True

    def _confirm_delete(self, ids: List[str]) -> bool:
        if len(ids) == 1:
            title = i18n.tr("privacy_confirm_delete_title", name=i18n.tr("privacy_name_" + ids[0]))
            return _confirm(self, title, i18n.tr("privacy_confirm_delete_text"), "privacy_delete")
        return _confirm(
            self,
            i18n.tr("privacy_confirm_all_title"),
            i18n.tr("privacy_confirm_all_text"),
            "privacy_confirm_all",
        )

    def _report(
        self, ids: List[str], deleted: List[str], failed: Dict[str, str], callback_failed: bool
    ) -> None:
        """把结果写在状态条上：删掉了什么、什么没删成、为什么；调用方没跟上也要说。"""
        done = [cat for cat in ids if cat in deleted]
        note = i18n.tr("privacy_status_deleted", names=_names(done)) if done else ""
        if failed:
            why = _join(
                [
                    "{}：{}".format(
                        i18n.tr("privacy_name_" + cat),
                        i18n.tr(REASONS.get(code, "privacy_reason_io")),
                    )
                    for cat, code in failed.items()
                ],
                "；",
            )
            color, note = ERROR, f"{note} {i18n.tr('privacy_status_failed', reasons=why)}".strip()
        elif done:
            color = OK
        else:
            color, note = HINT, i18n.tr("privacy_status_nothing")
        if callback_failed:
            # 盘上删了、内存里那份却没清掉：光看表格看不出来，必须说
            color = ERROR
            note = f"{note} {i18n.tr('privacy_status_callback')}".strip()
        if color == OK:
            self._ok(note)
        else:
            self._show(note, color)
