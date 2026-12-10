# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包脚本。

平时不用直接跑它，用 ``python scripts/build.py``：会顺带生成 dmg / zip，
并对打出来的程序做一次启动冒烟测试。

环境变量：

    DP_TARGET   ``dir``（默认）出文件夹版：macOS 是 ``Deskling.app``，
                Windows 是一个文件夹（启动快）；``file`` 出单文件 exe（只用于 Windows，
                scripts/build.py 会把它和许可文件一起打成便携 zip）。

直接跑的话::

    DP_TARGET=dir  pyinstaller --noconfirm --clean packaging/Deskling.spec
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent          # SPECPATH 由 PyInstaller 注入：spec 所在目录
sys.path.insert(0, str(ROOT / "src"))

from deskling import APP_NAME, BUNDLE_ID, VERSION  # noqa: E402

# Info.plist 里的版本号只认「主.次.修订」这种形式，0.1.0.dev0 要取成 0.1.0
SHORT_VERSION = re.match(r"\d+(?:\.\d+){0,3}", VERSION).group(0)

TARGET = os.environ.get("DP_TARGET", "dir")
MAC = sys.platform == "darwin"
ICON = ROOT / "packaging" / "icons" / ("deskling.icns" if MAC else "deskling.ico")
EXE_NAME = APP_NAME if MAC else "Deskling"    # macOS 的可执行文件跟着 .app 的名字走

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    # 随程序发布的资源（叫声录音），运行时从 resources/ 下找
    datas=[(str(ROOT / "src" / "deskling" / "resources"), "resources")],
    hiddenimports=[
        # platform 包按名字动态导入后端，静态分析看不到。只带当前系统的那个就够了。
        "deskling.platform." + {"darwin": "macos", "win32": "windows"}.get(
            sys.platform, "linux"),
        # 集成也按名字动态导入（plugins/builtin.py 的名单），同样要一个个列上。
        "deskling.plugins.git_buddy",
        "deskling.plugins.music",
        "deskling.plugins.weather",
        "deskling.plugins.calendar",
        "deskling.plugins.tasks",
        "deskling.plugins.clipboard",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 用不到的大包，排掉能省不少体积
        "tkinter", "unittest", "test", "pydoc", "pydoc_data", "doctest", "pdb",
        "xmlrpc", "pip", "wheel", "numpy", "PIL", "matplotlib", "IPython",
        "jedi", "docutils",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

common = dict(
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                      # 不压缩：省事，也避免个别 Qt 插件被压坏
    console=False,                  # 桌宠不需要黑窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON),
)

if TARGET == "file":
    # 单文件版：启动时先解压，所以比文件夹版慢几秒，胜在只有一个 exe
    exe = EXE(pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [], name=EXE_NAME, **common)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=EXE_NAME, **common)
    coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, name=APP_NAME, strip=False, upx=False)

    if MAC:
        app = BUNDLE(
            coll,
            name=APP_NAME + ".app",
            bundle_identifier=BUNDLE_ID,
            version=SHORT_VERSION,
            icon=str(ICON),
            info_plist={
                "CFBundleName": APP_NAME,
                "CFBundleDisplayName": APP_NAME,
                "CFBundleVersion": VERSION,
                "LSMinimumSystemVersion": "13.0",
            },
        )
