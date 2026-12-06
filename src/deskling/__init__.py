"""Deskling：养在屏幕边缘的桌宠伴侣。

包内分层（依赖只能向内）：

    ui ─→ behavior ─→ characters ─→ render ─→ core
    ai / audio / platform 只被 ui 和 app 使用

core 不依赖 Qt；behavior 不需要 QApplication，所以行为逻辑可以脱离窗口做测试。
"""

APP_NAME = "Deskling"
APP_ID = "deskling"  # 目录名、存档标识
BUNDLE_ID = "io.github.kalvan2026.deskling"  # macOS / Windows 应用唯一标识
VERSION = "0.3.0.dev0"
USER_AGENT = "deskling/" + VERSION

__version__ = VERSION
