#!/usr/bin/env python3
"""打包桌面版：调 PyInstaller，整理产物，做启动冒烟测试。

    python scripts/build.py                 # 当前平台能出的都出
    python scripts/build.py --target dir    # 只出文件夹版（macOS: .app + .dmg）
    python scripts/build.py --target file   # 只出便携版（Windows: 单文件 exe + 许可文件的 zip）
    python scripts/build.py --no-smoke      # 跳过启动冒烟测试

产物放在 dist/<版本>/：

    macOS     Deskling-<版本>-macos-<架构>.dmg
    Windows   Deskling-<版本>-win-x64.zip           文件夹版，启动快，推荐
              Deskling-<版本>-win-x64-portable.zip  便携版：单文件 exe + licenses/
    SHA256SUMS.txt

PyInstaller 不能交叉打包：Windows 包要在 Windows 上打。本机不是 Windows 时
--target file 和 Windows 相关步骤会直接跳过；正式发布由 .github/workflows/release.yml
在三种系统上各打各的。
"""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# Windows 控制台/管道默认 ANSI 代码页（cp1252/cp936），打不出 ✓ 和中文。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deskling import APP_NAME, VERSION  # noqa: E402

SPEC = ROOT / "packaging" / "Deskling.spec"
LICENSES = ROOT / "packaging" / "licenses"
WORK = ROOT / "build" / "pyi"
SMOKE_MS = 6000  # 冒烟测试跑多久（毫秒）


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


def collect_licenses(dest: Path) -> None:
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
        sign_ad_hoc(app)  # 签名放在最后，要把 licenses/ 一起盖进去
        dmg = product("dmg")
        make_dmg(app, dmg)
        made.append(dmg)
    elif system_name() == "win":
        if target == "dir":
            folder = dist / APP_NAME
            exe = folder / "Deskling.exe"
            if smoke:
                smoke_test(exe, smoke_env)
            folder.rename(dist / "Deskling")
            collect_licenses(dist / "Deskling" / "licenses")
            out = product("zip")
            make_zip(dist, out)
            made.append(out)
        else:
            # 便携版：单文件 exe 里塞不下 licenses/，单独发它就违背了
            # 「许可全文见各安装包的 licenses/ 目录」的承诺，所以和许可文件一起打 zip。
            exe = dist / "Deskling.exe"
            if smoke:
                smoke_test(exe, smoke_env)
            staging = WORK / "file" / "staging"
            if staging.exists():
                shutil.rmtree(staging)
            staging.mkdir(parents=True)
            shutil.copy2(exe, staging / "Deskling.exe")
            collect_licenses(staging / "licenses")
            out = product("zip", "-portable")
            make_zip(staging, out)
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
