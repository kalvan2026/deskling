"""问屏幕：某个窗口在哪块屏幕上。

项目里要「这个窗口所在的那块屏幕」，一律走这里的 :func:`screen_of`，不调用
``widget.screen()``。

PySide6 6.10 的 ``QWidget.screen()`` 会顺手把屏幕的包装对象登记成这个窗口的「孩子」，
跟着窗口一起回收。收藏册、心意卡、衣柜这些小窗都带引用环，要等循环回收才清掉这层
登记；屏幕的包装对象比小窗先诞生的时候（先被桌宠窗口收养过，或者被上一个还没回收的
小窗收养过），回收的先后顺序就对不上，屏幕对象会被当成小窗自己的内存一起释放，
之后随便建个窗口都会段错误。按位置查（``QApplication.screens()``、``screenAt()``）
没有这层登记。
"""

from typing import List, Optional

from PySide6.QtGui import QScreen
from PySide6.QtWidgets import QApplication, QWidget

from deskling.core import i18n


def screens() -> List[QScreen]:
    """现在接着的每一块屏幕。菜单要列屏幕的时候走这里，测试里好换成假的。"""
    return QApplication.screens()


def screen_label(screen: Optional[QScreen], index: int) -> str:
    """菜单里一块屏幕叫什么：系统报了名字就用名字，前面带上序号；没名字、或者名字是
    设备路径（Windows 上是 ``\\\\.\\DISPLAY1`` 这样的）就是「屏幕 2」。"""
    name = str(getattr(screen, "name", None) or "").strip()
    if not name or "\\" in name or len(name) > 40:
        return i18n.tr("menu_screen_n", n=index)
    return f"{index}. {name}"


def screen_of(widget: Optional[QWidget] = None) -> Optional[QScreen]:
    """窗口在哪块屏幕上；没有窗口、或者窗口不在任何屏幕上，就是主屏幕。

    跨在两块屏幕上时取和它重叠最多的那块（比只看中心点稳：窗口比屏幕还高的时候，
    中心点可能落在所有屏幕之外）。一块屏幕都没有时返回 ``None``。
    """
    if widget is not None:
        frame = widget.frameGeometry()
        if not widget.isWindow():  # 子控件的几何是相对父控件的，先换成屏幕坐标
            frame.moveTopLeft(widget.mapToGlobal(frame.topLeft()))
        best, best_area = None, 0
        for screen in QApplication.screens():
            overlap = frame & screen.geometry()  # 不相交时是空的 QRect，面积算 0
            area = overlap.width() * overlap.height()
            if area > best_area:
                best, best_area = screen, area
        if best is not None:
            return best
    return QApplication.primaryScreen()
