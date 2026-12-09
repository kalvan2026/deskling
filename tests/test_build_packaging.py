"""scripts/build.py 里跟打包有关的部分：找 Inno Setup、拼签名命令、收许可文件、便携版。

不打真正的包（那是 make build 的事），只测能单独拿出来跑的函数。Windows 和 macOS
两条打包流程在这里用假的 PyInstaller 产物和假的命令执行各走一遍。
"""

import contextlib
import importlib.metadata
import importlib.util
import os
import plistlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

IDENTITY = "Developer ID Application: Somebody (EXAMP1)"
PROFILE = "deskling-notary"
# 64 位 Mach-O 文件开头的魔数，后面随便补一点内容
MACH_O = b"\xcf\xfa\xed\xfe" + b"\0" * 60
# 签名命令开头固定的那几个参数
SIGN_PREFIX = ["codesign", "--force", "--sign", IDENTITY, "--options", "runtime", "--timestamp"]
# 随打包环境走的两个许可文件：打包环境里找不到就不带，所以不断言它们在
ENV_DEPENDENT = {"Python-LICENSE.txt", "PyInstaller-COPYING.txt"}
SHIPPED_ALWAYS = {"Deskling-LICENSE.txt", "GPL-3.0.txt", "LGPL-3.0.txt", "NOTICE.md"}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def build():
    return _load("deskling_build_for_packaging_test", ROOT / "scripts" / "build.py")


def _binary(path: Path, executable: bool = True) -> Path:
    """一个内容像 Mach-O 的文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(MACH_O)
    path.chmod(0o755 if executable else 0o644)
    return path


def _link(target: Path, source: Path) -> None:
    """能建符号链接就建一个；建不了（Windows 上要管理员权限）就算了。"""
    with contextlib.suppress(OSError, NotImplementedError):
        target.symlink_to(source)


def _zip_names(zip_path: Path) -> list:
    with zipfile.ZipFile(zip_path) as zf:
        return zf.namelist()


def _zip_text(zip_path: Path, name: str) -> str:
    with zipfile.ZipFile(zip_path) as zf:
        return zf.read(name).decode("utf-8")


def _fake_app(folder: Path) -> dict:
    """一个假的 .app，把打包后的 .app 里会遇到的几种文件各放一样进去。"""
    contents = folder / "Deskling.app" / "Contents"
    main = _binary(contents / "MacOS" / "Deskling")
    framework = contents / "Frameworks" / "QtCore" / "QtCore.framework"
    _binary(framework / "Versions" / "A" / "QtCore")
    (framework / "Versions" / "A" / "Resources").mkdir(parents=True)
    (framework / "Versions" / "A" / "Resources" / "Info.plist").write_text("<plist/>")
    _link(framework / "Versions" / "Current", Path("A"))
    _link(framework / "QtCore", Path("Versions/Current/QtCore"))
    shiboken = _binary(contents / "Frameworks" / "libshiboken6.abi3.6.10.dylib")
    plugin = _binary(
        contents / "Frameworks" / "PySide6" / "Qt" / "plugins" / "platforms" / "libqcocoa.dylib"
    )
    # 扩展模块不一定带执行位，靠 .so 的后缀认出来
    module = _binary(
        contents / "Resources" / "python3.9" / "lib-dynload" / "_ssl.cpython-39-darwin.so",
        executable=False,
    )
    data = _binary(contents / "Resources" / "PySide6" / "data.bin", executable=False)
    script = contents / "Resources" / "helper.sh"
    script.write_text("#!/bin/sh\n")
    script.chmod(0o755)  # 有执行位，但不是 Mach-O
    (contents / "Resources" / "base_library.zip").write_bytes(b"PK")
    return {
        "app": folder / "Deskling.app",
        "main": main,
        "framework": framework,
        "shiboken": shiboken,
        "plugin": plugin,
        "module": module,
        "data": data,
        "script": script,
    }


def _iscc(path: Path) -> Path:
    """一个假的 ISCC.exe：找得到、有执行位就行，内容无所谓。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"MZ")
    path.chmod(0o755)
    return path


def _windows_env(tmp_path: Path, **extra) -> dict:
    """一份假的 Windows 环境变量：找 ISCC.exe 的四个地方都指到临时目录下。"""
    env = {
        "PATH": str(tmp_path / "on-path"),
        "LOCALAPPDATA": str(tmp_path / "local"),
        "ProgramFiles(x86)": str(tmp_path / "pf86"),
        "ProgramFiles": str(tmp_path / "pf"),
    }
    env.update(extra)
    return env


def _fake_dist(site: Path, name: str, version: str, recorded: list) -> object:
    """一份假的包元数据：照 wheel 装好之后的样子摆一个 dist-info，RECORD 里登记 recorded。"""
    info = site / f"{name}-{version}.dist-info"
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8"
    )
    (info / "RECORD").write_text("".join(f"{path}\n" for path in recorded), encoding="utf-8")
    return importlib.metadata.PathDistribution(info)


def _fake_run(ran: list):
    """替身 subprocess.run：记下命令行；命令最后一个参数是输出文件的话，就把它建出来。"""

    def run(command, check=False, **kwargs):
        assert check is True, command  # 打包里的外部命令，失败了就得让打包失败
        ran.append(list(command))
        out = Path(command[-1])
        if out.suffix in (".dmg", ".exe", ".zip"):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"built")
        return subprocess.CompletedProcess(command, 0)

    return run


def _fake_pyi_app(work: Path):
    """假的 PyInstaller（macOS，文件夹版）：打出一个只有主程序的 .app。"""

    def run_pyi(target: str) -> Path:
        dist = work / target / "dist"
        _binary(dist / "Deskling.app" / "Contents" / "MacOS" / "Deskling")
        return dist

    return run_pyi


def _prepare(build, monkeypatch, tmp_path: Path) -> None:
    """把 build.py 的根目录和中间目录指到临时目录下，别往仓库里写东西。"""
    (tmp_path / "LICENSE").write_bytes((ROOT / "LICENSE").read_bytes())
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "WORK", tmp_path / "work")


def _always_shipped(names: list, top) -> set:
    """zip 里的文件名单：确认最外层只有 top 这几样，再去掉随打包环境走的许可文件
    （Python / PyInstaller 的两个；Qt 的 wheel 带哪些许可见打包环境，
    ``licenses/Qt/`` 整个目录都是它说了算）。"""
    assert all(Path(name).parts[0] in top for name in names), names
    return {
        name
        for name in names
        if Path(name).name not in ENV_DEPENDENT and "Qt" not in Path(name).parts
    }


# ---------------------------------------------------------------- 找 Inno Setup


def test_find_inno_setup_is_skipped_outside_windows(build, monkeypatch, tmp_path):
    iscc = _iscc(tmp_path / "Inno Setup 6" / "ISCC.exe")
    monkeypatch.setattr(build, "system_name", lambda: "macos")
    monkeypatch.setenv(build.INNO_SETUP_DIR_ENV, str(iscc))
    assert build.find_inno_setup() is None  # 不是 Windows 就不找，哪怕 ISCC.exe 明明在


def test_find_inno_setup_gives_up_when_it_is_nowhere(build):
    assert build.find_inno_setup({}, system="win") is None


def test_find_inno_setup_takes_the_env_var_over_everything_else(build, tmp_path):
    told = _iscc(tmp_path / "anywhere" / "ISCC.exe")
    on_path = _iscc(tmp_path / "on-path" / "ISCC.exe")
    _iscc(tmp_path / "pf" / "Inno Setup 6" / "ISCC.exe")
    env = _windows_env(tmp_path, **{build.INNO_SETUP_DIR_ENV: str(told.parent)})
    assert build.find_inno_setup(env, system="win") == told  # 指到安装目录
    env[build.INNO_SETUP_DIR_ENV] = str(told)
    assert build.find_inno_setup(env, system="win") == told  # 直接指到 ISCC.exe 也行
    env[build.INNO_SETUP_DIR_ENV] = "   "
    assert build.find_inno_setup(env, system="win") == on_path  # 空白等于没给


def test_find_inno_setup_moves_on_when_the_env_var_points_nowhere(build, tmp_path):
    env = _windows_env(tmp_path, **{build.INNO_SETUP_DIR_ENV: str(tmp_path / "nope")})
    real = _iscc(tmp_path / "pf86" / "Inno Setup 6" / "ISCC.exe")
    assert build.find_inno_setup(env, system="win") == real


def test_find_inno_setup_looks_in_path_then_the_default_places(build, tmp_path):
    env = _windows_env(tmp_path)
    assert build.find_inno_setup(env, system="win") is None

    on_path = _iscc(tmp_path / "on-path" / "ISCC.exe")
    assert build.find_inno_setup(env, system="win") == on_path

    local = _iscc(tmp_path / "local" / "Programs" / "Inno Setup 6" / "ISCC.exe")
    _iscc(tmp_path / "pf86" / "Inno Setup 6" / "ISCC.exe")
    _iscc(tmp_path / "pf" / "Inno Setup 7" / "ISCC.exe")
    env.pop("PATH")
    assert build.find_inno_setup(env, system="win") == local
    env.pop("LOCALAPPDATA")
    assert (
        build.find_inno_setup(env, system="win") == tmp_path / "pf86" / "Inno Setup 6" / "ISCC.exe"
    )
    env.pop("ProgramFiles(x86)")
    assert build.find_inno_setup(env, system="win") == tmp_path / "pf" / "Inno Setup 7" / "ISCC.exe"


def test_find_inno_setup_prefers_the_newest_major_version(build, tmp_path):
    env = _windows_env(tmp_path)
    _iscc(tmp_path / "local" / "Programs" / "Inno Setup 6" / "ISCC.exe")
    newest = _iscc(tmp_path / "local" / "Programs" / "Inno Setup 7" / "ISCC.exe")
    assert build.find_inno_setup(env, system="win") == newest
    # 名字不是「Inno Setup <数字>」的目录不看
    _iscc(tmp_path / "local" / "Programs" / "Inno Setup 99 Backup" / "ISCC.exe")
    assert build.find_inno_setup(env, system="win") == newest


def test_inno_command(build):
    iscc = Path("/Tools/Inno Setup 6/ISCC.exe")
    command = build.inno_command(iscc, "1.2.3.dev0", Path("stage dir"), Path("out dir"))
    assert command == [
        str(iscc),
        "/DMyAppVersion=1.2.3.dev0",
        "/DMyAppVerNum=1.2.3",
        "/DStageDir=stage dir",
        "/DOutDir=out dir",
        str(build.INSTALLER_SCRIPT),
    ]
    assert Path(command[-1]) == PACKAGING / "installer" / "Deskling.iss"


@pytest.mark.parametrize(
    "version, expected",
    [("0.4.0", "0.4.0"), ("0.4.0.dev0", "0.4.0"), ("1.2.3.4", "1.2.3.4"), ("0.10.0rc1", "0.10.0")],
)
def test_numeric_version(build, version, expected):
    assert build.numeric_version(version) == expected


def test_build_installer_is_skipped_without_inno_setup(build, monkeypatch, tmp_path, capsys):
    _prepare(build, monkeypatch, tmp_path)
    monkeypatch.setattr(build, "find_inno_setup", lambda: None)
    monkeypatch.setattr(build.subprocess, "run", lambda *a, **k: pytest.fail("不该调用编译器"))
    assert build.build_installer(tmp_path / "stage", tmp_path / "dist") is None
    (line,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("[build]")]
    assert "ISCC.exe" in line and "跳过安装程序" in line


def test_build_installer_runs_the_compiler_and_reports_the_setup_exe(build, monkeypatch, tmp_path):
    _prepare(build, monkeypatch, tmp_path)
    iscc = Path("/Tools/Inno Setup 6/ISCC.exe")
    monkeypatch.setattr(build, "find_inno_setup", lambda: iscc)
    ran = []
    monkeypatch.setattr(
        build.subprocess, "run", lambda command, check: ran.append((command, check))
    )
    monkeypatch.setattr(build, "system_name", lambda: "win")
    monkeypatch.setattr(build, "arch_name", lambda: "x64")
    stage, out_dir = tmp_path / "work" / "stage", tmp_path / "dist" / build.VERSION
    setup = build.build_installer(stage, out_dir)
    assert setup == out_dir / f"Deskling-{build.VERSION}-win-x64-setup.exe"
    assert setup.parent.is_dir()  # 编译器不会替我们建输出目录
    assert ran == [(build.inno_command(iscc, build.VERSION, stage, out_dir), True)]


# ---------------------------------------------------------------- Windows 的两条流程


def test_windows_folder_build_zips_the_stage_and_hands_it_to_the_installer(
    build, monkeypatch, tmp_path
):
    _prepare(build, monkeypatch, tmp_path)
    monkeypatch.setattr(build, "system_name", lambda: "win")
    monkeypatch.setattr(build, "arch_name", lambda: "x64")
    monkeypatch.setattr(build, "find_inno_setup", lambda: Path("/Tools/Inno Setup 6/ISCC.exe"))

    def fake_pyi(target: str) -> Path:
        stage = build.folder_stage()
        (stage / "_internal").mkdir(parents=True)
        (stage / "Deskling.exe").write_bytes(b"MZ")
        (stage / "_internal" / "base_library.zip").write_bytes(b"PK")
        return stage.parent

    monkeypatch.setattr(build, "run_pyi", fake_pyi)
    ran = []
    monkeypatch.setattr(build.subprocess, "run", _fake_run(ran))
    made = build.build("dir", smoke=False)

    out_dir = tmp_path / "dist" / build.VERSION
    folder_zip = out_dir / f"Deskling-{build.VERSION}-win-x64.zip"
    setup = out_dir / f"Deskling-{build.VERSION}-win-x64-setup.exe"
    assert made == [folder_zip, setup]

    names = _zip_names(folder_zip)
    assert _always_shipped(names, {"Deskling"}) == {
        "Deskling/Deskling.exe",
        "Deskling/_internal/base_library.zip",
    } | {"Deskling/licenses/" + name for name in SHIPPED_ALWAYS}
    assert not any("PORTABLE" in name.upper() for name in names)  # 文件夹版不带便携版的标记

    (command,) = ran  # 只调了编译器
    assert command[0] == str(Path("/Tools/Inno Setup 6/ISCC.exe"))
    assert command[3] == "/DStageDir=" + str(build.folder_stage())  # 装的就是刚压进 zip 的那一堆
    assert command[4] == "/DOutDir=" + str(out_dir)
    assert command[-1] == str(build.INSTALLER_SCRIPT)


def test_windows_single_file_build_makes_the_portable_zip(build, monkeypatch, tmp_path):
    _prepare(build, monkeypatch, tmp_path)
    monkeypatch.setattr(build, "system_name", lambda: "win")
    monkeypatch.setattr(build, "arch_name", lambda: "x64")

    def fake_pyi(target: str) -> Path:
        dist = build.WORK / target / "dist"
        dist.mkdir(parents=True)
        (dist / "Deskling.exe").write_bytes(b"MZ")
        return dist

    monkeypatch.setattr(build, "run_pyi", fake_pyi)
    made = build.build("file", smoke=False)

    portable = tmp_path / "dist" / build.VERSION / f"Deskling-{build.VERSION}-win-x64-portable.zip"
    assert made == [portable]
    names = _zip_names(portable)
    assert _always_shipped(names, {"Deskling.exe", "PORTABLE.txt", "licenses"}) == {
        "Deskling.exe",
        "PORTABLE.txt",
    } | {"licenses/" + name for name in SHIPPED_ALWAYS}
    assert _zip_text(portable, "PORTABLE.txt") == build.PORTABLE_TEXT


def test_portable_text(build):
    """标记文件的名字只有一处定义：打包脚本和程序（core/paths.py）用的是同一个。"""
    from deskling.core import paths

    assert build.PORTABLE_FILE == paths.PORTABLE_FILE == "PORTABLE.txt"
    lines = build.PORTABLE_TEXT.strip().splitlines()
    assert len(lines) == 3
    assert paths.PORTABLE_DIR in build.PORTABLE_TEXT


def test_make_portable_starts_from_a_clean_staging(build, tmp_path):
    staging = tmp_path / "staging"
    (staging / "licenses").mkdir(parents=True)
    (staging / "PORTABLE.txt").write_text("上一回留下的", encoding="utf-8")
    (staging / "leftover.dll").write_bytes(b"x")
    exe = tmp_path / "source" / "Deskling.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    out = tmp_path / "out" / "portable.zip"
    out.parent.mkdir()  # 正式流程里输出目录由 product() 先建好
    build.make_portable(exe, out, staging=staging)
    names = _zip_names(out)
    assert "leftover.dll" not in names
    assert "PORTABLE.txt" in names and "Deskling.exe" in names


# ---------------------------------------------------------------- macOS：签名、公证


def test_is_mach_o_reads_the_magic_number(build, tmp_path):
    assert b"\xfe\xed\xfa\xce" in build.MACH_O_MAGIC  # 32 位
    assert b"\xcf\xfa\xed\xfe" in build.MACH_O_MAGIC  # 64 位
    assert b"\xca\xfe\xba\xbe" in build.MACH_O_MAGIC  # 多架构通用二进制
    sample = tmp_path / "sample"
    for magic in build.MACH_O_MAGIC:
        sample.write_bytes(magic + b"\0" * 20)
        assert build.is_mach_o(sample)
    sample.write_bytes(b"MZ" + b"\0" * 20)
    assert not build.is_mach_o(sample)
    assert not build.is_mach_o(tmp_path / "missing")


def test_sign_commands_go_inside_out_and_cover_every_mach_o(build, tmp_path):
    app = _fake_app(tmp_path)
    commands = build.sign_commands(app["app"], IDENTITY)
    signed = [Path(command[-1]) for command in commands]

    for command in commands:
        assert command[:7] == SIGN_PREFIX  # 每一条都开加固运行时、带安全时间戳
    assert commands[-1] == SIGN_PREFIX + [
        "--entitlements",
        str(build.ENTITLEMENTS),
        str(app["app"]),
    ]
    assert [c for c in commands if "--entitlements" in c] == [commands[-1]]  # 只给最外层的 .app
    assert signed.count(app["app"]) == 1

    targets = set(signed)
    assert {app["main"], app["shiboken"], app["plugin"], app["module"], app["framework"]} <= targets
    assert app["framework"] / "Versions" / "A" / "QtCore" not in targets  # 框架整个签一次
    assert app["script"] not in targets  # 有执行位但不是 Mach-O
    if os.name != "nt":  # Windows 上看不出执行位，这条筛不掉
        assert app["data"] not in targets  # 没有执行位的数据文件，内容像 Mach-O 也不签
    assert not any(path.is_symlink() for path in signed)
    # 由内向外：框架、主程序都在最外层的 .app 之前
    assert signed.index(app["framework"]) < signed.index(app["main"]) < signed.index(app["app"])


def test_nested_frameworks_are_signed_before_the_outer_one(build, tmp_path):
    frameworks = tmp_path / "Frameworks"
    nested = frameworks / "QtGui.framework" / "Versions" / "A" / "Frameworks" / "QtPdf.framework"
    _binary(nested / "Versions" / "A" / "QtPdf")
    _binary(frameworks / "QtGui.framework" / "Versions" / "A" / "QtGui")
    _binary(frameworks / "QtCore.framework" / "Versions" / "A" / "QtCore")
    order = build.framework_bundles(frameworks)
    assert set(order) == {nested, frameworks / "QtGui.framework", frameworks / "QtCore.framework"}
    assert order.index(nested) < order.index(frameworks / "QtGui.framework")
    assert build.mach_o_files(frameworks) == []  # 框架里的 Mach-O 不散签


def test_signing_config_needs_both_variables(build, monkeypatch, tmp_path):
    monkeypatch.delenv(build.SIGN_IDENTITY_ENV, raising=False)
    monkeypatch.delenv(build.NOTARY_PROFILE_ENV, raising=False)
    assert build.signing_config() == (None, None)
    assert build.signing_steps(tmp_path / "Deskling.app") == []
    both = {build.SIGN_IDENTITY_ENV: IDENTITY, build.NOTARY_PROFILE_ENV: PROFILE}
    for env in (
        {},
        {build.SIGN_IDENTITY_ENV: IDENTITY},
        {build.NOTARY_PROFILE_ENV: PROFILE},
        dict(both, **{build.NOTARY_PROFILE_ENV: "  "}),  # 只有空白等于没给
    ):
        assert build.signing_config(env) == (None, None)
        assert build.signing_steps(tmp_path / "Deskling.app", env=env) == []
    assert build.signing_config(both) == (IDENTITY, PROFILE)
    assert build.signing_config(dict(both, **{build.SIGN_IDENTITY_ENV: f"  {IDENTITY}\n"})) == (
        IDENTITY,
        PROFILE,
    )


def test_signing_steps_sign_inside_out_then_notarize_and_staple(build, tmp_path):
    app = _fake_app(tmp_path)
    dmg = tmp_path / "out" / "Deskling.dmg"
    env = {build.SIGN_IDENTITY_ENV: IDENTITY, build.NOTARY_PROFILE_ENV: PROFILE}
    steps = build.signing_steps(app["app"], env=env, dmg=dmg)

    kinds = [kind for kind, _ in steps]
    assert set(kinds) == {build.SIGN, build.NOTARIZE}
    last_sign = len(kinds) - 1 - kinds[::-1].index(build.SIGN)
    assert kinds.index(build.NOTARIZE) > last_sign  # 公证排在全部签名之后
    signing = [command for kind, command in steps if kind == build.SIGN]
    assert signing[-1] == ["codesign", "--verify", "--deep", "--strict", str(app["app"])]
    assert signing[:-1] == build.sign_commands(app["app"], IDENTITY)
    notarizing = [command for kind, command in steps if kind == build.NOTARIZE]
    assert notarizing == build.notary_commands(dmg, app["app"], PROFILE)
    assert notarizing[0] == [
        "xcrun",
        "notarytool",
        "submit",
        str(dmg),
        "--keychain-profile",
        PROFILE,
        "--wait",
    ]
    assert [command[-1] for command in notarizing[1:]] == [str(dmg), str(app["app"])]  # 两样都装订


def test_entitlements_ask_for_the_bare_minimum(build):
    assert build.ENTITLEMENTS == PACKAGING / "entitlements.plist"
    with open(build.ENTITLEMENTS, "rb") as f:
        keys = set(plistlib.load(f))
    # Python 要在运行时申请可执行的内存；其余几项都会放宽沙盒和库校验，不去申请
    assert keys == {"com.apple.security.cs.allow-unsigned-executable-memory"}


@pytest.mark.skipif(sys.platform == "win32", reason="做 dmg 要用到符号链接")
def test_macos_build_without_credentials_keeps_the_ad_hoc_flow(build, monkeypatch, tmp_path):
    _prepare(build, monkeypatch, tmp_path)
    monkeypatch.delenv(build.SIGN_IDENTITY_ENV, raising=False)
    monkeypatch.delenv(build.NOTARY_PROFILE_ENV, raising=False)
    monkeypatch.setattr(build, "system_name", lambda: "macos")
    monkeypatch.setattr(build, "arch_name", lambda: "arm64")
    monkeypatch.setattr(build, "run_pyi", _fake_pyi_app(build.WORK))
    ad_hoc = []
    monkeypatch.setattr(build, "sign_ad_hoc", lambda app: ad_hoc.append(app))
    ran = []
    monkeypatch.setattr(build.subprocess, "run", _fake_run(ran))

    made = build.build("dir", smoke=False)

    dmg = tmp_path / "dist" / build.VERSION / f"Deskling-{build.VERSION}-macos-arm64.dmg"
    app = build.WORK / "dir" / "dist" / "Deskling.app"
    assert made == [dmg]
    assert ad_hoc == [app]  # 只做临时签名
    assert [command[0] for command in ran] == ["hdiutil"]  # 没有 codesign、公证的命令
    assert (app / "Contents" / "Resources" / "licenses" / "NOTICE.md").is_file()
    assert app.is_dir()  # 做完 dmg，.app 还在原处


@pytest.mark.skipif(sys.platform == "win32", reason="做 dmg 要用到符号链接")
def test_macos_build_with_credentials_signs_then_notarizes(build, monkeypatch, tmp_path):
    _prepare(build, monkeypatch, tmp_path)
    monkeypatch.setenv(build.SIGN_IDENTITY_ENV, IDENTITY)
    monkeypatch.setenv(build.NOTARY_PROFILE_ENV, PROFILE)
    monkeypatch.setattr(build, "system_name", lambda: "macos")
    monkeypatch.setattr(build, "arch_name", lambda: "arm64")
    dist = build.WORK / "dir" / "dist"
    app = _fake_app(dist)["app"]
    monkeypatch.setattr(build, "run_pyi", lambda target: dist)
    ad_hoc = []
    monkeypatch.setattr(build, "sign_ad_hoc", lambda app: ad_hoc.append(app))
    ran = []
    monkeypatch.setattr(build.subprocess, "run", _fake_run(ran))

    made = build.build("dir", smoke=False)

    assert made == [tmp_path / "dist" / build.VERSION / f"Deskling-{build.VERSION}-macos-arm64.dmg"]
    assert ad_hoc == []  # 配了正式签名就不再做临时签名
    programs = [command[0] for command in ran]
    assert programs.count("hdiutil") == 1
    hdiutil = programs.index("hdiutil")
    assert programs[:hdiutil] == ["codesign"] * hdiutil
    assert ran[: hdiutil - 1] == build.sign_commands(app, IDENTITY)
    assert ran[hdiutil - 1] == ["codesign", "--verify", "--deep", "--strict", str(app)]
    # dmg 里装的得是签好的 .app，所以公证和装订排在生成 dmg 之后
    assert ran[hdiutil + 1 :] == build.notary_commands(made[0], app, PROFILE)
    assert app.is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="做 dmg 要用到符号链接")
def test_make_dmg_puts_the_app_back_even_if_hdiutil_fails(build, monkeypatch, tmp_path):
    app = _fake_app(tmp_path)["app"]
    out = tmp_path / "out" / "Deskling.dmg"

    def failing(command, check, **kwargs):
        assert check is True
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(build.subprocess, "run", failing)
    with pytest.raises(subprocess.CalledProcessError):
        build.make_dmg(app, out)
    assert (app / "Contents" / "MacOS" / "Deskling").is_file()
    assert not list(tmp_path.glob("deskling-dmg-*"))  # 临时目录也清掉了


# ---------------------------------------------------------------- 许可文件


def test_qt_license_files_follow_what_the_wheels_record(build, tmp_path):
    site = tmp_path / "site-packages"

    def put(relative: str) -> str:
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("license of " + relative, encoding="utf-8")
        return relative

    dists = [
        _fake_dist(
            site,
            "PySide6_Essentials",
            "6.8.1",
            [
                put("pyside6_essentials-6.8.1.dist-info/licenses/LICENSES/LGPL-3.0-only.txt"),
                put("PySide6/QtCore.abi3.so"),  # 不是许可文件
                "../../bin/pyside6-assistant.exe",  # RECORD 里指到包外面去的条目
            ],
        ),
        _fake_dist(
            site,
            "shiboken6",
            "6.8.1",
            [
                put("shiboken6-6.8.1.dist-info/LICENSE"),  # 旧式放法：直接放在 dist-info 里
                put("shiboken6/Shiboken.abi3.so"),
            ],
        ),
        _fake_dist(
            site,
            "PySide6_Addons",
            "6.8.1",
            [put("PySide6_Addons/LICENSES/GPL-3.0-only.txt")],
        ),
        _fake_dist(
            site,
            "PySide6",
            "6.8.1",
            ["pyside6-6.8.1.dist-info/licenses/vanished.txt"],  # 登记了、盘上没有
        ),
        _fake_dist(site, "requests", "2.32.0", [put("requests-2.32.0.dist-info/LICENSE")]),
    ]
    found = build.qt_license_files(dists)
    # 放到 licenses/ 下的位置：Qt/<包名-版本>/ 加上它在包里的路径，去掉最外层的 xxx.dist-info/
    assert [(Path(source).relative_to(site).as_posix(), target) for source, target in found] == [
        (
            "PySide6_Addons/LICENSES/GPL-3.0-only.txt",
            "Qt/PySide6_Addons-6.8.1/PySide6_Addons/LICENSES/GPL-3.0-only.txt",
        ),
        (
            "pyside6_essentials-6.8.1.dist-info/licenses/LICENSES/LGPL-3.0-only.txt",
            "Qt/PySide6_Essentials-6.8.1/licenses/LICENSES/LGPL-3.0-only.txt",
        ),
        ("shiboken6-6.8.1.dist-info/LICENSE", "Qt/shiboken6-6.8.1/LICENSE"),
    ]


def test_collect_licenses_ships_everything_the_notice_points_at(build, tmp_path):
    site = tmp_path / "site-packages"
    (site / "pyinstaller-6.6.0.dist-info").mkdir(parents=True)
    (site / "pyinstaller-6.6.0.dist-info" / "COPYING.txt").write_text(
        "PyInstaller licensing", encoding="utf-8"
    )
    copying = _fake_dist(site, "pyinstaller", "6.6.0", ["pyinstaller-6.6.0.dist-info/COPYING.txt"])
    dest = tmp_path / "licenses"
    build.collect_licenses(dest, distributions=[copying])

    for name in ("LGPL-3.0.txt", "GPL-3.0.txt", "NOTICE.md"):
        assert (dest / name).read_bytes() == (PACKAGING / "licenses" / name).read_bytes()
    assert (dest / "Deskling-LICENSE.txt").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert (dest / "PyInstaller-COPYING.txt").read_text(encoding="utf-8") == (
        "PyInstaller licensing"
    )
    assert not (dest / "Qt").exists()  # 假的包里没有 Qt 的许可文件，就不建这一层

    # NOTICE.md 里点名的文件，就是产物 licenses/ 里该有的那几个
    notice = (PACKAGING / "licenses" / "NOTICE.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`([A-Za-z0-9._-]+\.(?:txt|md))`", notice))
    named.discard("requirements.txt")  # 仓库里的文件，只是让人去查版本号，不随包分发
    named.add("NOTICE.md")  # 这份须知自己也在 licenses/ 里
    shipped = {path.name for path in dest.iterdir()}
    assert named == SHIPPED_ALWAYS | ENV_DEPENDENT
    assert not (shipped - named), shipped - named  # 产物里有的，NOTICE 里都点到了
    assert named - shipped <= {"Python-LICENSE.txt"}  # 有的解释器不带许可文件，收集时会警告


def test_collect_licenses_warns_about_what_it_could_not_find(build, tmp_path, capsys):
    dest = tmp_path / "licenses"
    build.collect_licenses(dest, distributions=[])
    assert "PyInstaller-COPYING.txt" in capsys.readouterr().out  # 一行警告，不算失败
    assert not (dest / "PyInstaller-COPYING.txt").exists()
    assert (dest / "NOTICE.md").is_file()


def test_release_workflow_passes_the_signing_variables_build_expects(build):
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert f"{build.SIGN_IDENTITY_ENV}: ${{{{ secrets.MACOS_SIGN_IDENTITY }}}}" in workflow
    assert f"{build.NOTARY_PROFILE_ENV}: ${{{{ secrets.MACOS_NOTARY_PROFILE }}}}" in workflow
    assert "security create-keychain" in workflow
    assert "xcrun notarytool store-credentials" in workflow
    # 临时钥匙串在 job 结束时删掉，打包失败也照删
    (cleanup,) = [line for line in workflow.splitlines() if "security delete-keychain" in line]
    above = workflow[: workflow.index(cleanup)]
    assert above.rsplit("- name:", 1)[1].startswith(" 删掉临时钥匙串")
    assert "if: always() && runner.os == 'macOS'" in above.rsplit("- name:", 1)[1]
