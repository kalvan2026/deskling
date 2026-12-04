# 第三方组件许可须知 / Third-Party Notices

Deskling 本身以 MIT 许可发布，全文见同目录的 `Deskling-LICENSE.txt`。
安装包里还带着下面这些第三方组件，它们各自的许可如下。

## Qt for Python（PySide6 / shiboken6）与 Qt 运行库

- 版权：© The Qt Company Ltd. 及其贡献者。
- 许可：GNU Lesser General Public License v3。全文见同目录的 `LGPL-3.0.txt`，
  以及它所补充的 `GPL-3.0.txt`。
- 分发形式：动态链接库，位于安装包的 Qt 目录下
  （macOS 是 `PySide6/*.dylib` 和 `Qt*.framework`，Windows 是 `Qt6*.dll`、`pyside6.*.pyd`、`shiboken6.*.pyd`）。
- 按 LGPL 的要求说明：这些库可以被替换或重新链接。版本号见项目的 `requirements.txt`；
  同一版本的库可以从 PyPI 上的 PySide6 包或 Qt 官方（https://www.qt.io/download-open-source）取得，
  替换安装包里的对应文件即可。
- Qt 运行库里还编入了其它开源组件（比如 HarfBuzz、FreeType、libpng、zlib、PCRE2、
  double-conversion、SQLite），它们各自的许可见 Qt 官方的清单：
  https://doc.qt.io/qt-6/licensesusedinqt.html
- 源代码：https://code.qt.io/cgit/pyside/pyside-setup.git/ 和 https://code.qt.io/cgit/qt/

## Python

- 版权：© 2001–Present Python Software Foundation。
- 许可：PSF License Agreement 等若干许可，全文见同目录的 `Python-LICENSE.txt`。
- 源代码：https://www.python.org/downloads/source/

## Deskling

- 源代码：https://github.com/kalvan2026/deskling
- MIT License，可自由使用、修改、分发。
