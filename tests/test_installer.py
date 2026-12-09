"""Windows 安装程序的脚本 packaging/installer/Deskling.iss 的静态检查。

Inno Setup 只能在 Windows 上跑，这里不编译它，只检查它和 scripts/build.py、程序自己
对得上：AppId 固定不变、输出文件名和来源目录跟 build.py 一致、引用到的图标和许可文件
都在、开机自启的写法和程序自己写的一样、卸载时清启动项、默认保留用户数据。
脚本能不能编译、装出来的程序表现如何，要到 Windows 上才算数。
"""

import importlib
import importlib.util
import inspect
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "packaging" / "installer" / "Deskling.iss"
LICENSE = ROOT / "LICENSE"
WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

# 脚本里写死的 AppId。当初是按包标识算的 uuid5，但它的用处是「永远不变」，所以这里
# 直接钉住这个值：发过一次版之后再改，老用户升级时就会并排装出第二份。
APP_ID = "{{C4EB98BA-6AA9-51C7-933D-5BF93325D0D3}"

# Inno Setup 自带的英文消息名（它安装目录下 Default.isl 的 [Messages] 一节）。
# [Messages] 里只能覆盖这些名字，写错了编译就过不去。
DEFAULT_ISL_MESSAGES = frozenset(
    [
        "SetupAppTitle",
        "SetupWindowTitle",
        "UninstallAppTitle",
        "UninstallAppFullTitle",
        "InformationTitle",
        "ConfirmTitle",
        "ErrorTitle",
        "SetupLdrStartupMessage",
        "LdrCannotCreateTemp",
        "LdrCannotExecTemp",
        "HelpTextNote",
        "LastErrorMessage",
        "SetupFileMissing",
        "SetupFileCorrupt",
        "SetupFileCorruptOrWrongVer",
        "InvalidParameter",
        "SetupAlreadyRunning",
        "WindowsVersionNotSupported",
        "WindowsServicePackRequired",
        "NotOnThisPlatform",
        "OnlyOnThisPlatform",
        "OnlyOnTheseArchitectures",
        "WinVersionTooLowError",
        "WinVersionTooHighError",
        "AdminPrivilegesRequired",
        "PowerUserPrivilegesRequired",
        "SetupAppRunningError",
        "UninstallAppRunningError",
        "PrivilegesRequiredOverrideTitle",
        "PrivilegesRequiredOverrideInstruction",
        "PrivilegesRequiredOverrideText1",
        "PrivilegesRequiredOverrideText2",
        "PrivilegesRequiredOverrideAllUsers",
        "PrivilegesRequiredOverrideAllUsersRecommended",
        "PrivilegesRequiredOverrideCurrentUser",
        "PrivilegesRequiredOverrideCurrentUserRecommended",
        "ErrorCreatingDir",
        "ErrorTooManyFilesInDir",
        "ExitSetupTitle",
        "ExitSetupMessage",
        "AboutSetupMenuItem",
        "AboutSetupTitle",
        "AboutSetupMessage",
        "AboutSetupNote",
        "TranslatorNote",
        "ButtonBack",
        "ButtonNext",
        "ButtonInstall",
        "ButtonOK",
        "ButtonCancel",
        "ButtonYes",
        "ButtonYesToAll",
        "ButtonNo",
        "ButtonNoToAll",
        "ButtonFinish",
        "ButtonBrowse",
        "ButtonWizardBrowse",
        "ButtonNewFolder",
        "SelectLanguageTitle",
        "SelectLanguageLabel",
        "ClickNext",
        "BeveledLabel",
        "BrowseDialogTitle",
        "BrowseDialogLabel",
        "NewFolderName",
        "WelcomeLabel1",
        "WelcomeLabel2",
        "WizardPassword",
        "PasswordLabel1",
        "PasswordLabel3",
        "PasswordEditLabel",
        "IncorrectPassword",
        "WizardLicense",
        "LicenseLabel",
        "LicenseLabel3",
        "LicenseAccepted",
        "LicenseNotAccepted",
        "WizardInfoBefore",
        "InfoBeforeLabel",
        "InfoBeforeClickLabel",
        "WizardInfoAfter",
        "InfoAfterLabel",
        "InfoAfterClickLabel",
        "WizardUserInfo",
        "UserInfoDesc",
        "UserInfoName",
        "UserInfoOrg",
        "UserInfoSerial",
        "UserInfoNameRequired",
        "WizardSelectDir",
        "SelectDirDesc",
        "SelectDirLabel3",
        "SelectDirBrowseLabel",
        "DiskSpaceGBLabel",
        "DiskSpaceMBLabel",
        "CannotInstallToNetworkDrive",
        "CannotInstallToUNCPath",
        "InvalidPath",
        "InvalidDrive",
        "DiskSpaceWarningTitle",
        "DiskSpaceWarning",
        "DirNameTooLong",
        "InvalidDirName",
        "BadDirName32",
        "DirExistsTitle",
        "DirExists",
        "DirDoesntExistTitle",
        "DirDoesntExist",
        "WizardSelectComponents",
        "SelectComponentsDesc",
        "SelectComponentsLabel2",
        "FullInstallation",
        "CompactInstallation",
        "CustomInstallation",
        "NoUninstallWarningTitle",
        "NoUninstallWarning",
        "ComponentSize1",
        "ComponentSize2",
        "ComponentsDiskSpaceGBLabel",
        "ComponentsDiskSpaceMBLabel",
        "WizardSelectTasks",
        "SelectTasksDesc",
        "SelectTasksLabel2",
        "WizardSelectProgramGroup",
        "SelectStartMenuFolderDesc",
        "SelectStartMenuFolderLabel3",
        "SelectStartMenuFolderBrowseLabel",
        "MustEnterGroupName",
        "GroupNameTooLong",
        "InvalidGroupName",
        "BadGroupName",
        "NoProgramGroupCheck2",
        "WizardReady",
        "ReadyLabel1",
        "ReadyLabel2a",
        "ReadyLabel2b",
        "ReadyMemoUserInfo",
        "ReadyMemoDir",
        "ReadyMemoType",
        "ReadyMemoComponents",
        "ReadyMemoGroup",
        "ReadyMemoTasks",
        "DownloadingLabel2",
        "ButtonStopDownload",
        "StopDownload",
        "ErrorDownloadAborted",
        "ErrorDownloadFailed",
        "ErrorDownloadSizeFailed",
        "ErrorProgress",
        "ErrorFileSize",
        "ExtractingLabel",
        "ButtonStopExtraction",
        "StopExtraction",
        "ErrorExtractionAborted",
        "ErrorExtractionFailed",
        "ArchiveIncorrectPassword",
        "ArchiveIsCorrupted",
        "ArchiveUnsupportedFormat",
        "WizardPreparing",
        "PreparingDesc",
        "PreviousInstallNotCompleted",
        "CannotContinue",
        "ApplicationsFound",
        "ApplicationsFound2",
        "CloseApplications",
        "DontCloseApplications",
        "ErrorCloseApplications",
        "PrepareToInstallNeedsRestart",
        "WizardInstalling",
        "InstallingLabel",
        "FinishedHeadingLabel",
        "FinishedLabelNoIcons",
        "FinishedLabel",
        "ClickFinish",
        "FinishedRestartLabel",
        "FinishedRestartMessage",
        "ShowReadmeCheck",
        "YesRadio",
        "NoRadio",
        "RunEntryExec",
        "RunEntryShellExec",
        "ChangeDiskTitle",
        "SelectDiskLabel2",
        "PathLabel",
        "FileNotInDir2",
        "SelectDirectoryLabel",
        "SetupAborted",
        "AbortRetryIgnoreSelectAction",
        "AbortRetryIgnoreRetry",
        "AbortRetryIgnoreIgnore",
        "AbortRetryIgnoreCancel",
        "RetryCancelSelectAction",
        "RetryCancelRetry",
        "RetryCancelCancel",
        "StatusClosingApplications",
        "StatusCreateDirs",
        "StatusExtractFiles",
        "StatusDownloadFiles",
        "StatusCreateIcons",
        "StatusCreateIniEntries",
        "StatusCreateRegistryEntries",
        "StatusRegisterFiles",
        "StatusSavingUninstall",
        "StatusRunProgram",
        "StatusRestartingApplications",
        "StatusRollback",
        "ErrorInternal2",
        "ErrorFunctionFailedNoCode",
        "ErrorFunctionFailed",
        "ErrorFunctionFailedWithMessage",
        "ErrorExecutingProgram",
        "ErrorRegOpenKey",
        "ErrorRegCreateKey",
        "ErrorRegWriteKey",
        "ErrorIniEntry",
        "FileAbortRetryIgnoreSkipNotRecommended",
        "FileAbortRetryIgnoreIgnoreNotRecommended",
        "SourceIsCorrupted",
        "SourceDoesntExist",
        "SourceVerificationFailed",
        "VerificationSignatureDoesntExist",
        "VerificationSignatureInvalid",
        "VerificationKeyNotFound",
        "VerificationFileNameIncorrect",
        "VerificationFileTagIncorrect",
        "VerificationFileSizeIncorrect",
        "VerificationFileHashIncorrect",
        "ExistingFileReadOnly2",
        "ExistingFileReadOnlyRetry",
        "ExistingFileReadOnlyKeepExisting",
        "ErrorReadingExistingDest",
        "FileExistsSelectAction",
        "FileExists2",
        "FileExistsOverwriteExisting",
        "FileExistsKeepExisting",
        "FileExistsOverwriteOrKeepAll",
        "ExistingFileNewerSelectAction",
        "ExistingFileNewer2",
        "ExistingFileNewerOverwriteExisting",
        "ExistingFileNewerKeepExisting",
        "ExistingFileNewerOverwriteOrKeepAll",
        "ErrorChangingAttr",
        "ErrorCreatingTemp",
        "ErrorReadingSource",
        "ErrorCopying",
        "ErrorDownloading",
        "ErrorExtracting",
        "ErrorReplacingExistingFile",
        "ErrorRestartReplace",
        "ErrorRenamingTemp",
        "ErrorRegisterServer",
        "ErrorRegSvr32Failed",
        "ErrorRegisterTypeLib",
        "UninstallDisplayNameMark",
        "UninstallDisplayNameMarks",
        "UninstallDisplayNameMark32Bit",
        "UninstallDisplayNameMark64Bit",
        "UninstallDisplayNameMarkAllUsers",
        "UninstallDisplayNameMarkCurrentUser",
        "ErrorOpeningReadme",
        "ErrorRestartingComputer",
        "UninstallNotFound",
        "UninstallOpenError",
        "UninstallUnsupportedVer",
        "UninstallUnknownEntry",
        "ConfirmUninstall",
        "UninstallOnlyOnWin64",
        "OnlyAdminCanUninstall",
        "UninstallStatusLabel",
        "UninstalledAll",
        "UninstalledMost",
        "UninstalledAndNeedsRestart",
        "UninstallDataCorrupted",
        "ConfirmDeleteSharedFileTitle",
        "ConfirmDeleteSharedFile2",
        "SharedFileNameLabel",
        "SharedFileLocationLabel",
        "WizardUninstalling",
        "StatusUninstalling",
        "ShutdownBlockReasonInstallingApp",
        "ShutdownBlockReasonUninstallingApp",
    ]
)

# Default.isl 原文里带占位符的消息。覆盖时占位符可以不用，但不能用原文没有的
# （比如只有 %1 的消息里写了 %2），Inno Setup 填不出值来。没列在这里的消息原文不带占位符。
ORIGINAL_PLACEHOLDERS = {
    "SetupWindowTitle": {"%1"},
    "UninstallAppFullTitle": {"%1"},
    "AboutSetupMessage": {"%1", "%2", "%3", "%4"},
    "WelcomeLabel1": {"[name]"},
    "WelcomeLabel2": {"[name/ver]"},
    "DiskSpaceMBLabel": {"[mb]"},
    "DiskSpaceWarning": {"%1", "%2"},
    "DirExists": {"%1"},
    "DirDoesntExist": {"%1"},
    "SetupAppRunningError": {"%1"},
    "UninstallAppRunningError": {"%1"},
    "WinVersionTooLowError": {"%1", "%2"},
    "ConfirmUninstall": {"%1"},
    "UninstallStatusLabel": {"%1"},
    "StatusUninstalling": {"%1"},
    "UninstalledAll": {"%1"},
    "UninstalledMost": {"%1"},
}
PLACEHOLDER = re.compile(r"%\d+|\[[a-z0-9/]+\]")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _directives(lines):
    """Key=Value 这样的行拆成字典。"""
    return dict(line.split("=", 1) for line in lines)


def _params(entry):
    """把 Name: "x"; Flags: a b c 这种条目拆成字典，值两头的引号去掉。"""
    found = re.findall(r'(\w+)\s*:\s*("[^"]*"|[^;]+)', entry)
    return {key: value.strip().strip('"') for key, value in found}


def _resolve(base, relative):
    """Windows 写法的相对路径（反斜杠分隔，.. 是上一级）从 base 走过去的位置。
    Inno Setup 把脚本里的相对路径都理解成相对于脚本所在目录。"""
    target = base
    for part in relative.split("\\"):
        if part == "..":
            target = target.parent
        elif part not in ("", "."):
            target = target / part
    return target


@pytest.fixture(scope="module")
def build():
    return _load("deskling_build_for_installer_test", ROOT / "scripts" / "build.py")


@pytest.fixture(scope="module")
def text():
    return ISS.read_bytes().decode("utf-8-sig")


@pytest.fixture(scope="module")
def defines(text):
    """脚本里 #define 出来的名字和值（#ifndef 里的默认值也算）。"""
    return dict(re.findall(r'^\s*#define\s+(\w+)\s+"([^"]*)"', text, re.M))


@pytest.fixture(scope="module")
def sections(text, defines):
    """{节名: [行]}：去掉空行和分号注释，节名小写，{#名字} 换成 #define 的值。"""
    parsed = {}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].lower()
            parsed.setdefault(current, [])
        elif current is not None:
            parsed[current].append(re.sub(r"\{#(\w+)\}", lambda m: defines[m.group(1)], line))
    return parsed


@pytest.fixture(scope="module")
def setup(sections):
    return _directives(sections["setup"])


def test_script_is_utf8_with_bom_and_replaces_no_language_file(text, sections):
    # 没有 BOM 的话，Inno Setup 6.3 之前的版本会按系统代码页读，中文全成乱码
    assert ISS.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "languages" not in sections  # 向导的中文化只靠 [Messages]，不另带 .isl 文件
    assert any(re.search(r"[\u4e00-\u9fff]", line) for line in sections["messages"])


def test_app_id_never_changes(setup):
    assert setup["AppId"] == APP_ID
    assert setup["AppName"] == "Deskling"


def test_installs_for_the_current_user_without_admin(setup, build):
    assert setup["PrivilegesRequired"] == "lowest"
    assert setup["DefaultDirName"] == r"{localappdata}\Programs\Deskling"
    assert setup["DefaultGroupName"] == build.APP_NAME
    assert setup["ArchitecturesAllowed"] == "x64"
    assert setup["ArchitecturesInstallIn64BitMode"] == "x64"


def test_output_file_name_matches_build_py(setup, defines, text, build, monkeypatch, tmp_path):
    monkeypatch.setattr(build, "system_name", lambda: "win")
    monkeypatch.setattr(build, "arch_name", lambda: "x64")
    monkeypatch.setattr(build, "ROOT", tmp_path)  # product() 会顺手建 dist 目录，别建到仓库里
    # 脚本里只有版本号是占位的，编译时由 build.py 用 /DMyAppVersion= 传进来
    (raw,) = [line for line in text.splitlines() if line.startswith("OutputBaseFilename=")]
    assert raw == "OutputBaseFilename=Deskling-{#MyAppVersion}-win-x64-setup"
    assert setup["OutputBaseFilename"] == f"Deskling-{defines['MyAppVersion']}-win-x64-setup"
    produced = build.product("exe", "-setup").stem
    assert produced == f"Deskling-{build.VERSION}-win-x64-setup"
    assert raw.split("=", 1)[1].replace("{#MyAppVersion}", build.VERSION) == produced


def test_sources_are_what_build_py_stages(sections, setup, defines, build):
    # build.py 打完文件夹版先把它整理到 folder_stage()，zip 和安装程序装的都是它
    assert _resolve(ISS.parent, defines["StageDir"]) == build.folder_stage()
    (files,) = [_params(line) for line in sections["files"]]
    assert files["Source"] == defines["StageDir"] + r"\*"
    assert files["DestDir"] == "{app}"
    assert {"recursesubdirs", "ignoreversion"} <= set(files["Flags"].split())
    assert setup["UninstallDisplayIcon"] == r"{app}\Deskling.exe"


def test_icon_and_license_exist(setup):
    icon = _resolve(ISS.parent, setup["SetupIconFile"])
    assert icon.name == "deskling.ico" and icon.is_file()
    assert _resolve(ISS.parent, setup["LicenseFile"]) == LICENSE
    assert "MIT License" in LICENSE.read_text(encoding="utf-8")


def test_start_menu_shortcuts(sections):
    icons = [_params(line) for line in sections["icons"]]
    assert len(icons) == 2
    assert icons[0] == {"Name": r"{group}\Deskling", "Filename": r"{app}\Deskling.exe"}
    assert icons[1]["Filename"] == "{uninstallexe}"  # 开始菜单里也放一个「卸载 Deskling」
    assert icons[1]["Name"] == r"{group}\{cm:UninstallProgram,Deskling}"


def test_autostart_is_an_opt_in_task_writing_the_same_value_as_the_app(sections):
    windows = importlib.import_module("deskling.platform.windows")

    (task,) = [_params(line) for line in sections["tasks"]]
    assert task["Name"] == "autostart"
    assert "unchecked" in task["Flags"].split()  # 默认不勾

    (entry,) = [_params(line) for line in sections["registry"]]
    assert entry["Root"] == "HKCU"  # 当前用户，不需要管理员权限；程序自己也只写这里
    assert entry["ValueType"] == "string"
    assert entry["Subkey"] == windows.RUN_KEY
    assert entry["ValueName"] == windows.VALUE_NAME
    assert entry["Tasks"] == "autostart"  # 不勾这一个任务，这一项整个不写
    assert entry["ValueData"] == "{code:AutostartCommand}"

    # 值由 [Code] 里的 AutostartCommand 现算，规则照着程序的写法来：
    # 打包版写的是 exe 的完整路径，只有路径里有空格或制表符才加引号
    assert "list2cmdline(command)" in inspect.getsource(windows.set_autostart)
    code = "\n".join(sections["code"])
    assert "function AutostartCommand(Param: String): String;" in code
    assert "ExePath := ExpandConstant('{app}') + '\\Deskling.exe';" in code
    assert "(Pos(' ', ExePath) > 0) or (Pos(#9, ExePath) > 0)" in code
    # （else 前面那一句不能带分号）
    assert "Result := '\"' + ExePath + '\"'" in code


def test_uninstall_clears_autostart_and_keeps_data_unless_asked(sections, text):
    windows = importlib.import_module("deskling.platform.windows")
    code = "\n".join(sections["code"])
    lines = sections["code"]

    # 启动项一律清掉，不管是安装程序写的还是程序自己在设置里写的；也不能顺手把整个 Run 项删掉
    assert f"RegDeleteValue(HKCU, '{windows.RUN_KEY}', '{windows.VALUE_NAME}');" in code
    assert "usUninstall" in code
    assert "uninsdeletekey" not in text.lower()

    # 卸载程序没有向导页，「同时删除配置和存档」做不成勾选框，改成问一句，默认不删；
    # 静默卸载时不问。Inno Setup 的 DelTree 只有 4 个参数。
    assert "UninstallSilent" in code
    assert "MB_YESNO or MB_DEFBUTTON2) = IDYES" in code
    assert "CreateInputOptionPage" not in code
    assert "wpUninstalling" not in code
    # [Code] 里的 MsgBox 不会把 %n 换成换行（那是编译器只对 [Messages] 做的），换行得写成 #13#10，
    # 否则用户看到的是原样的一串 %n%n
    asked = [line for line in lines if not line.lstrip().startswith("//")]
    assert not any("%n" in line for line in asked), asked
    (declared,) = [i for i, line in enumerate(asked) if line.strip() == "RemoveDataQuestion ="]
    assert "#13#10#13#10" in asked[declared + 1]
    ask = lines.index(
        "if MsgBox(RemoveDataQuestion, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then"
    )
    remove = lines.index("DelTree(ExpandConstant(UserDataDir), True, True, True);")
    assert lines[ask + 1].strip() == "RemoveUserData := True;"
    assert lines[remove - 1].strip() == "if RemoveUserData then"
    assert ask < remove


def test_uninstall_targets_the_folder_the_app_stores_data_in(sections, monkeypatch):
    paths = importlib.import_module("deskling.core.paths")
    monkeypatch.delenv(paths.ENV_HOME, raising=False)
    monkeypatch.setenv("APPDATA", r"C:\Users\Placeholder\AppData\Roaming")
    monkeypatch.setattr(paths, "system", lambda: "windows")
    home = str(paths.app_home()).replace("\\", "/")
    assert home == "C:/Users/Placeholder/AppData/Roaming/" + paths.APP_ID
    code = "\n".join(sections["code"])
    assert "UserDataDir = '{userappdata}\\" + paths.APP_ID + "';" in code


def test_finish_page_offers_to_run_deskling(sections):
    (run,) = [_params(line) for line in sections["run"]]
    assert run["Filename"] == r"{app}\Deskling.exe"
    assert {"postinstall", "skipifsilent"} <= set(run["Flags"].split())
    assert "unchecked" not in run["Flags"]  # 默认勾上


def test_upgrade_replaces_old_program_files(sections):
    # 升级时先清掉上一版的程序目录，新版已经不用的旧文件不会留在那里；{app} 下的其他东西不动
    deleted = [_params(line) for line in sections["installdelete"]]
    assert {entry["Name"] for entry in deleted} == {r"{app}\_internal", r"{app}\licenses"}
    assert all(entry["Type"] == "filesandordirs" for entry in deleted)


def test_messages_are_builtin_names_translated_with_valid_placeholders(sections):
    messages = _directives(sections["messages"])
    assert "ExitSetupMessage" in messages and "ConfirmUninstall" in messages
    unknown = set(messages) - DEFAULT_ISL_MESSAGES
    assert not unknown, f"[Messages] 里有 Inno Setup 不认识的消息名：{sorted(unknown)}"
    for name, value in messages.items():
        assert re.search(r"[\u4e00-\u9fff]", value), f"{name} 没有换成中文"
        extra = set(PLACEHOLDER.findall(value)) - ORIGINAL_PLACEHOLDERS.get(name, set())
        assert not extra, f"{name} 用了原文没有的占位符：{sorted(extra)}"


def test_no_portable_marker_in_the_installer(text):
    # PORTABLE.txt 只进便携版；装到固定位置的版本看不到它
    assert "PORTABLE" not in text.upper()


def test_build_py_passes_the_defines_the_script_expects(text, build):
    command = build.inno_command(Path("ISCC.exe"), build.VERSION, Path("stage"), Path("out"))
    passed = {re.match(r"/D(\w+)=", arg).group(1) for arg in command if arg.startswith("/D")}
    assert passed == set(re.findall(r"^#ifndef\s+(\w+)", text, re.M))
    assert Path(command[-1]) == build.INSTALLER_SCRIPT == ISS
    # Windows 的版本信息只认纯数字；.dev0 这种后缀要剥掉
    assert re.fullmatch(r"\d+(\.\d+){0,3}", build.numeric_version(build.VERSION))
    assert set(re.findall(r"\{#(\w+)\}", text)) <= passed | set(
        re.findall(r'^\s*#define\s+"?(\w+)', text, re.M)
    )


def test_release_workflow_ships_the_installer():
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    workflow = "\n".join(lines)
    assert "sha256sum *.dmg *.zip *-setup.exe > SHA256SUMS.txt" in workflow
    assert "dist/*-setup.exe" in workflow
    # Inno Setup 只在 runner 上没有时才装，不是每次都装
    (install,) = [i for i, line in enumerate(lines) if "choco install innosetup" in line]
    assert any('if [ "$have_iscc" -eq 0 ]; then' in line for line in lines[install - 3 : install])
    # secrets 不能出现在 if: 里（GitHub Actions 不支持），签名相关的判断都放在 run: 里
    assert not re.search(r"^\s*if:.*secrets\.", workflow, re.M)
