# 第三方组件许可须知 / Third-Party Notices

Deskling 本身以 MIT 许可发布，版权：Copyright (c) kalvan2026，全文见同目录的 `Deskling-LICENSE.txt`。
安装包里还带着下面这些第三方组件，它们各自的许可如下。

## Qt for Python（PySide6 / shiboken6）与 Qt 运行库

- 版权：© The Qt Company Ltd. 及其贡献者。
- 许可：GNU Lesser General Public License v3（也可以选 GPLv2 或 GPLv3，这里按 LGPLv3 分发）。
  全文见同目录的 `LGPL-3.0.txt`，以及它所补充的 `GPL-3.0.txt`。PySide6、shiboken6 的绑定模块
  和 Qt 运行库用的是同一组许可。
- 位置：动态链接库，随包分发。macOS 上都在 `Deskling.app/Contents/Frameworks/` 下：
  Qt 运行库的框架各自在一个同名目录里（`QtCore/QtCore.framework` 这样），
  `libpyside6`、`libshiboken6` 两个动态库在第一层，绑定模块（`QtCore.abi3.so` 这类）
  和 Qt 插件（`Qt/plugins/`）在 `PySide6/` 下。Windows 文件夹版上按包原来的目录结构，
  放在 `_internal\PySide6\` 和 `_internal\shiboken6\` 下（Qt 的 DLL、绑定模块、Qt 插件）。
- 按 LGPL 的要求说明：这些库是动态链接的，可以被替换。版本号见项目的 `requirements.txt`；
  同一版本的库可以从 PyPI 上的 PySide6_Essentials、shiboken6 包或 Qt 官方
  （https://www.qt.io/download-open-source）取得，替换安装包里的对应文件即可，不用重新编译 Deskling。
- 源代码：https://code.qt.io/cgit/pyside/pyside-setup.git/ 和 https://code.qt.io/cgit/qt/
- PySide6、shiboken6 的 wheel 里目前没有随带许可文件，所以本目录没有 `Qt/` 这一层。
  以后 wheel 带了，打包时会把它们原样收进 `Qt/` 下。
- Qt 运行库里还编入了其它开源组件（比如 HarfBuzz、FreeType、libpng、zlib、PCRE2、
  double-conversion），它们各自的许可见 Qt 官方的清单：
  https://doc.qt.io/qt-6/licensesusedinqt.html

## Python

- 版权：© 2001–Present Python Software Foundation。
- 许可：PSF License Agreement 等若干许可，全文见同目录的 `Python-LICENSE.txt`。
- 位置：解释器（macOS 是 `Contents/Frameworks` 下的 `Python3.framework`，Windows 是
  `python3xx.dll`）和标准库（`base_library.zip` 与 `python3.x/lib-dynload` 里的扩展模块）。
- 解释器和扩展模块里还编进了一些第三方组件，比如 `_ssl`、`_hashlib` 用的 OpenSSL，
  `_ctypes` 用的 libffi，`pyexpat` 用的 expat，`_decimal` 用的 libmpdec，以及 zlib、bzip2、liblzma；
  随平台不同，带进来的不完全一样。它们各自的许可见 Python 官方文档的
  「License files and copyrights」一节：https://docs.python.org/3/license.html
- 源代码：https://www.python.org/downloads/source/

## PyInstaller

- 版权：© PyInstaller Development Team。
- 位置和许可分三块：
  - 引导程序（bootloader，`run` 和 `runw` 那两个小可执行文件）：Deskling 的主程序
    `Deskling` / `Deskling.exe` 就是由它改出来的，随包分发。许可是 GNU General Public
    License v2 或更新版本，外加 PyInstaller 的 Bootloader Exception：把编译好的引导程序
    和别的程序链接、嵌到一起分发，不受 GPL 约束。所以 Deskling 的源码不需要跟着按 GPL 开放。
  - 运行时钩子（run-time hooks）和随包的几个运行时模块（`pyi_splash`、`_pyi_rth_utils`）：
    编在可执行文件的归档里，许可是 Apache License 2.0。
  - PyInstaller 的其余部分：只在打包时用，不进入产物，许可是 GPL v2 或更新版本。
- 全文见同目录的 `PyInstaller-COPYING.txt`（从打包环境里的 PyInstaller 复制来的，
  里面依次是上述说明、GPL v2、Apache 2.0 和 MIT 的原文）。打包环境里找不到这个文件时，
  这里指的文件会缺失，打包输出里会有一行警告。
- 源代码：https://github.com/pyinstaller/pyinstaller

## Deskling

- 源代码：https://github.com/kalvan2026/deskling
- MIT License，可自由使用、修改、分发。
