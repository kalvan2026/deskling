#!/usr/bin/env python3
"""打包桌面版：调 PyInstaller，整理产物，签名，做启动冒烟测试。

    python scripts/build.py                 # 当前平台能出的都出
    python scripts/build.py --target dir    # 只出文件夹版（macOS: .app + .dmg；Windows: zip + 安装程序）
    python scripts/build.py --target file   # 只出便携版（Windows: 单文件 exe + 许可文件的 zip）
    python scripts/build.py --no-smoke      # 跳过启动冒烟测试

产物放在 dist/<版本>/：

    macOS     Deskling-<版本>-macos-<架构>.dmg
    Windows   Deskling-<版本>-win-x64.zip           文件夹版，启动快，推荐
              Deskling-<版本>-win-x64-setup.exe     安装程序，装了 Inno Setup 才出，找不到就跳过
              Deskling-<版本>-win-x64-portable.zip  便携版：单文件 exe + licenses/ + PORTABLE.txt
    SHA256SUMS.txt

PyInstaller 不能交叉打包：Windows 包要在 Windows 上打。本机不是 Windows 时
--target file 和 Windows 相关步骤会直接跳过；正式发布由 .github/workflows/release.yml
在三种系统上各打各的。架构跟着跑它的机器走：Apple Silicon 的 Mac 出 arm64，
Intel 的 Mac 出 x64，不用改任何东西。

签名和公证（macOS）：环境变量 DESKLING_SIGN_IDENTITY（Developer ID Application: …）
和 DESKLING_NOTARY_PROFILE（xcrun notarytool 用的 keychain profile 名）都给了，才做
正式签名、公证和装订；否则只做临时签名（ad-hoc），和以前一样。

Windows 安装程序：先找 Inno Setup 的编译器 ISCC.exe（环境变量 INNO_SETUP_DIR、PATH、
几个常见的安装位置），找得到就编，找不到打一行说明跳过，不算失败。
"""

import argparse
import hashlib
import importlib.metadata
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple

# Windows 控制台/管道默认 ANSI 代码页（cp1252/cp936），打不出 ✓ 和中文。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling import APP_NAME, VERSION  # noqa: E402
from deskling.core.paths import PORTABLE_FILE  # noqa: E402

SPEC = ROOT / "packaging" / "Deskling.spec"
LICENSES = ROOT / "packaging" / "licenses"
INSTALLER_SCRIPT = ROOT / "packaging" / "installer" / "Deskling.iss"
ENTITLEMENTS = ROOT / "packaging" / "entitlements.plist"
WORK = ROOT / "build" / "pyi"
SMOKE_MS = 6000  # 冒烟测试跑多久（毫秒）

SIGN_IDENTITY_ENV = "DESKLING_SIGN_IDENTITY"
NOTARY_PROFILE_ENV = "DESKLING_NOTARY_PROFILE"
INNO_SETUP_DIR_ENV = "INNO_SETUP_DIR"

# 便携版的标记文件 PORTABLE_FILE 和它的名字从 core/paths.py 拿（程序启动时找的就是它）。
# 程序看到它和 Deskling.exe 放在一起，就把配置和存档放在本文件夹的 data 目录里。
# 只有便携版带它：安装程序和文件夹版都不带。
PORTABLE_TEXT = (
    "这是便携版。有这个文件在，Deskling 的配置和存档就都放在本文件夹的 data 目录里，"
    "不写系统默认的位置。\n"
    "删掉这个文件，下次启动就回到系统默认的位置（一般是 %APPDATA%\\deskling）。\n"
    "这个文件夹不可写时，会自动退回默认位置。\n"
)

# PySide6 的 wheel 在 PyPI 上的几个包名（归一化之后的写法）
QT_DISTRIBUTIONS = ("pyside6", "pyside6-essentials", "pyside6-addons", "shiboken6")
_LICENSE_DIR_NAMES = ("licenses", "license")
_LICENSE_FILE_PREFIXES = ("license", "licence", "copying", "notice", "authors")

# Mach-O 文件开头的魔数：32 位、64 位，各自两种字节序，外加多架构的通用二进制
MACH_O_MAGIC = (
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"\xbe\xba\xfe\xca",
)
SIGN, NOTARIZE = "sign", "notarize"  # 签名公证的两个阶段，中间隔着生成 dmg


def system_name() -> str:
    if sys.platform == "darwin":
        return "macos"
    if sys.platform == "win32":
        return "win"
    return "linux"


def arch_name() -> str:
    machine = platform.machine().lower()
    return {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(
        machine, machine
    )


def default_targets() -> list:
    if system_name() == "win":
        return ["dir", "file"]
    return ["dir"]


def product(ext: str, suffix: str = "") -> Path:
    out = ROOT / "dist" / VERSION
    out.mkdir(parents=True, exist_ok=True)
    return out / f"Deskling-{VERSION}-{system_name()}-{arch_name()}{suffix}.{ext}"


def log(message: str) -> None:
    print(f"[build] {message}", flush=True)


def require_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit(
            "没装 PyInstaller。先装开发依赖：\n  python -m pip install -r requirements-dev.txt"
        )


def numeric_version(version: str) -> str:
    """版本号里「主.次.修订」那一段，比如 0.3.0.dev0 取成 0.3.0。
    Windows 的版本信息只认这种纯数字的形式。"""
    match = re.match(r"\d+(?:\.\d+){0,3}", version)
    return match.group(0) if match else "0.0.0"


def run_pyi(target: str) -> Path:
    """跑一遍 PyInstaller，返回它的输出目录。"""
    env = dict(os.environ, DP_TARGET=target)
    dist = WORK / target / "dist"
    work = WORK / target / "work"
    log(f"PyInstaller 开始：target={target}")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--log-level",
            "WARN",
            "--distpath",
            str(dist),
            "--workpath",
            str(work),
            str(SPEC),
        ],
        env=env,
        cwd=str(ROOT),
    )
    if result.returncode != 0:
        sys.exit(f"PyInstaller 失败（退出码 {result.returncode}）")
    return dist


def executable_of(dist: Path, target: str) -> Path:
    """打出来的东西里，启动冒烟测试该运行哪个文件。"""
    system = system_name()
    if system == "macos":
        return dist / f"{APP_NAME}.app" / "Contents" / "MacOS" / APP_NAME
    if system == "win":
        return dist / ("Deskling.exe" if target == "file" else f"{APP_NAME}/Deskling.exe")
    return dist / ("Deskling" if target == "file" else f"{APP_NAME}/{APP_NAME}")


def dump_smoke_home(home: str, keep: Path) -> None:
    """冒烟失败时把临时主目录里的日志打出来（stdout 直通 CI 日志），并在 build/ 下留一份。"""
    log_dir = Path(home) / "logs"
    if log_dir.is_dir():
        for f in sorted(log_dir.glob("*.log")):
            log(f"--- {f.name} ---")
            try:
                print(f.read_text(encoding="utf-8", errors="replace"), flush=True)
            except OSError as e:
                log(f"{f.name} 读不出来：{e}")
    try:
        if keep.exists():
            shutil.rmtree(keep)
        shutil.copytree(home, keep)
        log("主目录已留档：" + str(keep))
    except OSError as e:
        log(f"主目录留档失败：{e}")


def smoke_test(exe: Path, env: dict) -> None:
    """启动打好的程序，让它自己跑完一串互动后退出。退出码非 0 就是失败。"""
    keep = ROOT / "build" / "smoke-failed"
    with tempfile.TemporaryDirectory(prefix="deskling-smoke-") as home:
        cmd = [str(exe), "--smoke-test", str(SMOKE_MS), "--home", home]
        log("冒烟测试：" + " ".join(cmd))
        try:
            result = subprocess.run(cmd, env=env, timeout=SMOKE_MS / 1000 + 120)
        except subprocess.TimeoutExpired:
            dump_smoke_home(home, keep)
            sys.exit("冒烟测试超时：程序启动后没有按时退出")
        if result.returncode != 0:
            dump_smoke_home(home, keep)
            sys.exit(f"冒烟测试失败（退出码 {result.returncode}），日志在上面，主目录留档在 {keep}")
    log("冒烟测试通过")


# ---------------------------------------------------------------- 许可文件


def _normalized(name: str) -> str:
    """包名归一化（PEP 503）：不分大小写，- _ . 看成同一个字符。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def _record_path(dist, entry) -> Optional[str]:
    """entry 在包的 RECORD 里登记的路径：相对于 site-packages 那一层，统一成正斜杠。

    importlib.metadata 给出的路径前面带着整个 site-packages 目录，不能直接当相对路径用。
    去不掉前缀，或者去掉以后还有 ..（指到外面去了）的，返回 None。
    """
    try:
        root = Path(dist.locate_file(""))
        relative = Path(dist.locate_file(entry)).relative_to(root)
    except ValueError:
        return None
    if ".." in relative.parts:
        return None
    return relative.as_posix()


def _is_license_file(relative: str) -> bool:
    """RECORD 里登记的一个路径是不是许可文件。

    两种放法都认：在 licenses/（或 LICENSES/）目录下；或者旧式的，直接放在
    xxx.dist-info 里、名字以 LICENSE / COPYING 这类开头。
    """
    parts = relative.lower().split("/")
    if any(part in _LICENSE_DIR_NAMES for part in parts[:-1]):
        return True
    return (
        len(parts) == 2
        and parts[0].endswith(".dist-info")
        and parts[1].startswith(_LICENSE_FILE_PREFIXES)
    )


def _license_destination(title: str, version: str, relative: str) -> str:
    """许可文件放进产物 licenses/ 下的位置：Qt/<包名-版本>/ 加上它在包里的路径
    （去掉最外层的 xxx.dist-info/）。"""
    parts = relative.split("/")
    if parts[0].lower().endswith(".dist-info"):
        parts = parts[1:]
    folder = re.sub(r"[^A-Za-z0-9._-]", "_", f"{title}-{version}")
    # zip 里的路径按规范一律正斜杠；Windows 上 str(Path) 会给出反斜杠
    return (Path("Qt") / folder / Path(*parts)).as_posix()


def qt_license_files(distributions=None) -> List[Tuple[str, str]]:
    """PySide6、shiboken6 的 wheel 里随带的许可文件：(源文件, 放到 licenses/ 下的相对路径)。

    Qt 运行库里编进了别的开源代码，它们的声明 Qt 本该随 wheel 一起带；带没带因版本而异。
    这里只收找得到的，找不到就返回空列表，由 NOTICE.md 里的链接兜底。
    distributions 可以换成一份假的（测试用），默认扫当前解释器的环境。
    """
    if distributions is None:
        distributions = importlib.metadata.distributions()
    found = []
    for dist in distributions:
        title = dist.metadata["Name"]
        if not title or _normalized(title) not in QT_DISTRIBUTIONS:
            continue
        for entry in dist.files or []:
            relative = _record_path(dist, entry)
            # RECORD 里登记了、盘上却没有的，不收，免得后面复制时整个打包跟着失败
            if relative and _is_license_file(relative):
                source = Path(dist.locate_file(entry))
                if source.is_file():
                    found.append((str(source), _license_destination(title, dist.version, relative)))
    return sorted(found)


def _dist_file(name: str, file_names: Tuple[str, ...], distributions=None) -> Optional[str]:
    """某个包随带的一个文件（按文件名找，不分大小写）。找不到返回 None。"""
    if distributions is None:
        distributions = importlib.metadata.distributions()
    wanted = tuple(n.lower() for n in file_names)
    for dist in distributions:
        title = dist.metadata["Name"]
        if title and _normalized(title) == name:
            for entry in dist.files or []:
                if entry.name.lower() in wanted:
                    return str(dist.locate_file(entry))
    return None


def collect_licenses(dest: Path, distributions=None) -> None:
    """把许可文件放进产物的 licenses/ 目录。

    Qt 是 LGPL，分发时必须随包附上许可全文，所以这一步不能省。
    """
    import sysconfig

    dest.mkdir(parents=True, exist_ok=True)
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt", "NOTICE.md"):
        shutil.copy2(LICENSES / name, dest / name)
    shutil.copy2(ROOT / "LICENSE", dest / "Deskling-LICENSE.txt")
    prefix = Path(sys.base_prefix)
    for candidate in (
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        prefix / "LICENSE.txt",
        prefix / "LICENSE",
    ):
        if candidate.is_file():
            shutil.copy2(candidate, dest / "Python-LICENSE.txt")
            break
    else:
        log("警告：没找到 Python 的许可文件，产物里缺 Python-LICENSE.txt")
    if distributions is None:
        distributions = list(importlib.metadata.distributions())
    # 引导程序随包分发，PyInstaller 的许可全文（GPLv2 + 引导程序例外、Apache 2.0）也得跟着
    copying = _dist_file("pyinstaller", ("COPYING.txt",), distributions)
    if copying and Path(copying).is_file():
        shutil.copy2(copying, dest / "PyInstaller-COPYING.txt")
    else:
        log("警告：没找到 PyInstaller 的 COPYING.txt，产物里缺 PyInstaller-COPYING.txt")
    # Qt 的 wheel 带了许可文件就一并收进来
    qt = qt_license_files(distributions)
    if not qt:
        log("PySide6 / shiboken6 的 wheel 里没有随带许可文件，licenses/Qt/ 没有东西可收")
        return
    for source, relative in qt:
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    log(f"收进 {len(qt)} 个 Qt 的许可文件 -> licenses/Qt/")


# ---------------------------------------------------------------- macOS：签名、公证


def signing_config(env=None) -> Tuple[Optional[str], Optional[str]]:
    """正式签名公证要的两个值：(签名身份, 公证用的 keychain profile 名)。

    两个环境变量都给了才做；缺任何一个都返回 (None, None)，调用方保持临时签名。
    """
    environ = os.environ if env is None else env
    identity = environ.get(SIGN_IDENTITY_ENV, "").strip()
    profile = environ.get(NOTARY_PROFILE_ENV, "").strip()
    if identity and profile:
        return identity, profile
    return None, None


def is_mach_o(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) in MACH_O_MAGIC
    except OSError:
        return False


def mach_o_files(folder: Path) -> List[Path]:
    """folder 下的 Mach-O 文件：dylib、Python 扩展模块、Qt 插件。

    不收 .framework 里的（框架整个目录单独签），也不收符号链接（指向的是同一份文件）。
    数据文件没有执行位，靠这一条先把它们筛掉，省得一个个打开看魔数。
    """
    found = []
    for path in folder.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        parts = path.relative_to(folder).parts
        if any(part.endswith(".framework") for part in parts):
            continue
        # Python 的扩展模块（.so）不一定带执行位，但也是要签的 Mach-O
        if not (os.access(path, os.X_OK) or path.suffix in (".dylib", ".so")):
            continue
        if is_mach_o(path):
            found.append(path)
    return sorted(found)


def framework_bundles(folder: Path) -> List[Path]:
    """folder 里的 .framework 目录。嵌在别的框架里的排前面，由内向外签。"""
    found = [
        path for path in folder.rglob("*.framework") if path.is_dir() and not path.is_symlink()
    ]
    return sorted(found, key=lambda path: (-len(path.parts), str(path)))


def sign_commands(app: Path, identity: str, entitlements: Path = ENTITLEMENTS) -> List[list]:
    """正式签名的命令行，按执行的先后排：由内向外。

    先签散装的 Mach-O，再签框架，再签 Contents/MacOS 里的可执行文件，最后签最外层的
    .app。每一个都带加固运行时和安全时间戳，这两样是公证的硬性要求。
    权限清单（entitlements）只给最外层的 .app。不用 --deep：它签不到 Contents/Resources
    里的二进制，Apple 也不推荐。
    """
    contents = app / "Contents"
    sign = ["codesign", "--force", "--sign", identity, "--options", "runtime", "--timestamp"]
    commands = []
    for name in ("Frameworks", "PlugIns", "Resources"):
        for path in mach_o_files(contents / name):
            commands.append(sign + [str(path)])
        # 框架里的 Mach-O 不散签，整个框架签一次（里面的和资源清单一起封进去）
        for path in framework_bundles(contents / name):
            commands.append(sign + [str(path)])
    for path in sorted((contents / "MacOS").iterdir()):
        if path.is_file() and not path.is_symlink() and is_mach_o(path):
            commands.append(sign + [str(path)])
    commands.append(sign + ["--entitlements", str(entitlements), str(app)])
    return commands


def notary_commands(dmg: Path, app: Path, profile: str) -> List[list]:
    """公证和装订的命令行：把 dmg 交给 Apple 审，通过后给 dmg 和 .app 各钉一张票据。"""
    return [
        ["xcrun", "notarytool", "submit", str(dmg), "--keychain-profile", profile, "--wait"],
        ["xcrun", "stapler", "staple", str(dmg)],
        ["xcrun", "stapler", "staple", str(app)],
    ]


def signing_steps(app: Path, env=None, dmg: Path = None) -> List[Tuple[str, list]]:
    """正式签名公证要跑的全部命令行，按先后顺序：(阶段, 命令行)。

    阶段是 sign 或 notarize，两者之间隔着生成 dmg：dmg 里装的得是签好名的 .app，
    而交给 Apple 公证的是 dmg。环境变量没配齐时返回空列表，一个签名步骤都不做。
    """
    identity, profile = signing_config(env)
    if identity is None:
        return []
    steps = [(SIGN, command) for command in sign_commands(app, identity)]
    steps.append((SIGN, ["codesign", "--verify", "--deep", "--strict", str(app)]))
    steps.extend((NOTARIZE, command) for command in notary_commands(dmg, app, profile))
    return steps


def sign_ad_hoc(app: Path) -> None:
    """给 .app 做一次临时签名（ad-hoc）。没配 Apple 开发者证书时用它，系统才肯运行。"""
    if shutil.which("codesign") is None:
        return
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=False)


def make_dmg(app: Path, out: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="deskling-dmg-") as tmp:
        staging = Path(tmp) / "staging"
        staging.mkdir()
        shutil.move(str(app), str(staging / app.name))
        try:
            os.symlink("/Applications", str(staging / "Applications"))
            log(f"生成 {out.name}")
            subprocess.run(
                [
                    "hdiutil",
                    "create",
                    "-volname",
                    APP_NAME,
                    "-srcfolder",
                    str(staging),
                    "-ov",
                    "-format",
                    "UDZO",
                    "-imagekey",
                    "zlib-level=9",
                    str(out),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        finally:
            # .app 挪回原处：做公证时装订票据（stapler staple）还要用它
            shutil.move(str(staging / app.name), str(app))


# ---------------------------------------------------------------- Windows：zip、安装程序


def write_portable_marker(folder: Path) -> None:
    # newline 锁死：Windows 的文本模式会把 \n 悄悄改成 \r\n，写进 zip 的东西要和
    # PORTABLE_TEXT 一个字不差
    with open(folder / PORTABLE_FILE, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(PORTABLE_TEXT)


def folder_stage() -> Path:
    """文件夹版整理好之后待命的位置。压成 zip、装进安装程序的都是它。"""
    return WORK / "dir" / "dist" / APP_NAME


def make_folder_zip(stage: Path, out: Path) -> None:
    """文件夹版 zip：顶层是一个 Deskling 文件夹，里面有 Deskling.exe、_internal/、licenses/。"""
    collect_licenses(stage / "licenses")
    make_zip(stage.parent, out)


def make_portable(exe: Path, out: Path, staging: Path = None) -> None:
    """便携版 zip：Deskling.exe、PORTABLE.txt 和 licenses/ 并排放在顶层。"""
    staging = WORK / "file" / "staging" if staging is None else staging
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    shutil.copy2(exe, staging / "Deskling.exe")
    write_portable_marker(staging)
    collect_licenses(staging / "licenses")
    make_zip(staging, out)


def _inno_setup_installations(base: Path) -> List[Path]:
    """base 下面「Inno Setup 6」「Inno Setup 7」这类安装目录里的 ISCC.exe，大版本靠前的排前面。"""
    found = []
    if base.is_dir():
        for folder in base.glob("Inno Setup *"):
            match = re.fullmatch(r"Inno Setup (\d+)", folder.name)
            if match:
                found.append((int(match.group(1)), folder))
    found.sort(key=lambda item: item[0], reverse=True)
    return [folder / "ISCC.exe" for _, folder in found]


def find_inno_setup(env=None, system: str = None) -> Optional[Path]:
    """找 Inno Setup 的编译器 ISCC.exe，依次看：

    环境变量 INNO_SETUP_DIR（安装目录，或者直接指到 ISCC.exe）、PATH、
    %LOCALAPPDATA%\\Programs\\Inno Setup <大版本>、%ProgramFiles(x86)%\\Inno Setup <大版本>、
    %ProgramFiles%\\Inno Setup <大版本>。

    同一处装了几个大版本时取最新的。不是 Windows，或者这几处都没有，返回 None。
    """
    if (system or system_name()) != "win":
        return None
    environ = os.environ if env is None else env
    candidates = []
    told = environ.get(INNO_SETUP_DIR_ENV, "").strip()
    if told:
        told_path = Path(told)
        # 指到安装目录、直接指到 ISCC.exe 都行
        candidates.append(
            told_path if told_path.name.lower() == "iscc.exe" else told_path / "ISCC.exe"
        )
    # PATH 也从传进来的环境变量里取，不直接看当前进程的，测试和实际调用走同一条路
    search_path = environ.get("PATH", "").strip()
    if search_path:
        for name in ("ISCC.exe", "ISCC"):
            candidates.append(shutil.which(name, path=search_path))
    bases = []
    if environ.get("LOCALAPPDATA"):
        bases.append(Path(environ["LOCALAPPDATA"]) / "Programs")
    # 64 位 Windows 上两个 Program Files 都看：Inno Setup 的 64 位版本装在 Program Files 下，
    # 32 位的和旧的 6.x 装在 Program Files (x86) 下
    for name in ("ProgramFiles(x86)", "ProgramFiles"):
        if environ.get(name) and Path(environ[name]) not in bases:
            bases.append(Path(environ[name]))
    for base in bases:
        candidates.extend(_inno_setup_installations(base))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def inno_command(iscc: Path, version: str, stage: Path, out_dir: Path) -> list:
    """ISCC.exe 的命令行。版本号和两个目录用 /D 传给脚本，脚本里不再写死。"""
    return [
        str(iscc),
        f"/DMyAppVersion={version}",
        f"/DMyAppVerNum={numeric_version(version)}",
        f"/DStageDir={stage}",
        f"/DOutDir={out_dir}",
        str(INSTALLER_SCRIPT),
    ]


def build_installer(stage: Path, out_dir: Path) -> Optional[Path]:
    """用 Inno Setup 把文件夹版编成安装程序。找不到编译器就说一声，返回 None。"""
    iscc = find_inno_setup()
    if iscc is None:
        log(
            "没找到 Inno Setup 的编译器 ISCC.exe，跳过安装程序"
            "（装了 Inno Setup 6.7 或更新的版本，或者把环境变量 INNO_SETUP_DIR 指向它的安装目录，就会出）"
        )
        return None
    log(f"编译安装程序：{iscc}")
    subprocess.run(inno_command(iscc, VERSION, stage, out_dir), check=True)
    return product("exe", "-setup")


def make_zip(folder: Path, out: Path) -> None:
    """把 folder 的内容打成 zip，folder 里的东西就是 zip 的顶层。"""
    log(f"生成 {out.name}")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(folder))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_checksums(out_dir: Path) -> None:
    files = sorted(p for p in out_dir.iterdir() if p.is_file() and p.name != "SHA256SUMS.txt")
    (out_dir / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256(p)}  {p.name}\n" for p in files), encoding="utf-8"
    )


def build(target: str, smoke: bool) -> list:
    dist = run_pyi(target)
    made = []
    smoke_env = dict(os.environ)
    if smoke and os.environ.get("DISPLAY") is None and system_name() != "macos":
        smoke_env.setdefault("QT_QPA_PLATFORM", "offscreen")  # 没有显示服务器时

    if system_name() == "macos":
        app = dist / f"{APP_NAME}.app"
        exe = executable_of(dist, target)
        if smoke:
            smoke_test(exe, smoke_env)
        collect_licenses(app / "Contents" / "Resources" / "licenses")
        dmg = product("dmg")
        steps = signing_steps(app, env=os.environ, dmg=dmg)
        if not steps:
            log(
                f"没有同时给出 {SIGN_IDENTITY_ENV} 和 {NOTARY_PROFILE_ENV}，只做临时签名（ad-hoc），不公证"
            )
            sign_ad_hoc(app)  # 签名放在最后，要把 licenses/ 一起盖进去
            make_dmg(app, dmg)
        else:
            log("正式签名：" + signing_config()[0])
            for phase, command in steps:
                if phase == SIGN:
                    subprocess.run(command, check=True)
            make_dmg(app, dmg)
            log("提交公证，要等 Apple 审完，通常几分钟")
            for phase, command in steps:
                if phase == NOTARIZE:
                    subprocess.run(command, check=True)
        made.append(dmg)
    elif system_name() == "win":
        if target == "dir":
            stage = folder_stage()
            exe = stage / "Deskling.exe"
            if smoke:
                smoke_test(exe, smoke_env)
            out = product("zip")
            make_folder_zip(stage, out)
            made.append(out)
            setup = build_installer(stage, out.parent)
            if setup is not None:
                made.append(setup)
        else:
            # 便携版：单文件 exe 里塞不下 licenses/，单独发它就违背了
            # 「许可全文见各安装包的 licenses/ 目录」的承诺，所以和许可文件一起打 zip。
            exe = dist / "Deskling.exe"
            if smoke:
                smoke_test(exe, smoke_env)
            out = product("zip", "-portable")
            make_portable(exe, out)
            made.append(out)
    else:
        log("Linux 暂不出正式包；PyInstaller 的产物在 " + str(dist))
    return made


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="打包桌面版")
    parser.add_argument("--target", choices=["dir", "file", "all"], default="all")
    parser.add_argument("--no-smoke", action="store_true", help="跳过启动冒烟测试")
    args = parser.parse_args(argv)

    require_pyinstaller()
    targets = default_targets() if args.target == "all" else [args.target]
    for target in targets:
        if target == "file" and system_name() != "win":
            log("单文件版只在 Windows 上出，跳过")
            continue
        made = build(target, smoke=not args.no_smoke)
        for path in made:
            log(f"完成 {path.relative_to(ROOT)}  ({path.stat().st_size / 1e6:.1f} MB)")
    out_dir = ROOT / "dist" / VERSION
    if out_dir.is_dir() and any(out_dir.glob("Deskling-*")):
        write_checksums(out_dir)
        log(f"校验和 -> dist/{VERSION}/SHA256SUMS.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
