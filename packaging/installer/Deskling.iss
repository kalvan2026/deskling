; Deskling 的 Windows 安装程序，用 Inno Setup 编译：按 6.7 和 7 的写法写的，更早的版本没有试过。
;
; 平时不用手动跑它：在 Windows 上 python scripts/build.py 打完文件夹版之后，会自己去找
; ISCC.exe 并调用它。要手动编译，在仓库根目录运行（在 Windows 上 ^ 是续行符）：
;
;   ISCC.exe /DMyAppVersion=0.0.0 /DMyAppVerNum=0.0.0 ^
;            /DStageDir=build\pyi\dir\dist\Deskling /DOutDir=dist packaging\installer\Deskling.iss
;
; 不传的话用下面 #ifndef 里的默认值，都是相对于本文件所在目录（packaging\installer）的路径。
; 打的是文件夹版（PyInstaller --target dir 的产物）。
; 这份脚本还没有在 Windows 真机上编译和运行过，动过之后先在 Windows 上装一遍、升级一遍、卸载一遍。
; 本文件要存成带 BOM 的 UTF-8：Inno Setup 6.3 起不带 BOM 也按 UTF-8 读，更早的版本靠 BOM
; 认出中文，带着最稳。

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif
#ifndef MyAppVerNum
  #define MyAppVerNum "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "..\..\build\pyi\dir\dist\Deskling"
#endif
#ifndef OutDir
  #define OutDir "..\..\dist"
#endif

; 程序自己在设置里打开开机自启时，写的就是这个 Run 项下名为 Deskling 的值
; （见 src/deskling/platform/windows.py）。
#define RunKey "Software\Microsoft\Windows\CurrentVersion\Run"
#define RunValueName "Deskling"

[Setup]
; AppId 固定不变。升级时安装程序靠它认出「已经装过」，直接覆盖到原来的位置；
; 换了它就会被当成另一个程序，并排装出第二份。
AppId={{C4EB98BA-6AA9-51C7-933D-5BF93325D0D3}
AppName=Deskling
AppVersion={#MyAppVersion}
AppVerName=Deskling {#MyAppVersion}
AppPublisher=kalvan2026
AppPublisherURL=https://github.com/kalvan2026/deskling
AppSupportURL=https://github.com/kalvan2026/deskling/issues
AppUpdatesURL=https://github.com/kalvan2026/deskling/releases
VersionInfoVersion={#MyAppVerNum}
VersionInfoProductName=Deskling
VersionInfoDescription=Deskling 安装程序
VersionInfoCompany=kalvan2026
VersionInfoCopyright=Copyright (c) kalvan2026
; 装到当前用户的目录下、注册表只写 HKCU，所以不需要管理员权限
DefaultDirName={localappdata}\Programs\Deskling
DefaultGroupName=Deskling
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; 只出 64 位版，Windows 10 起才能装（更早的系统上这套 Qt 运行库跑不起来），直接说明原因，不硬装
MinVersion=10.0
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
; 升级时 Deskling 正开着：先问一句，用户同意后把它关掉；它不自己退出就强制结束（它没有没保存的东西）。
; 装完不自动把它拉起来，交给完成页的「运行 Deskling」，免得启动两份。
CloseApplications=force
RestartApplications=no
OutputDir={#OutDir}
OutputBaseFilename=Deskling-{#MyAppVersion}-win-x64-setup
SetupIconFile=..\icons\deskling.ico
UninstallDisplayIcon={app}\Deskling.exe
LicenseFile=..\..\LICENSE

[Messages]
; 把向导里用得上的消息换成中文。只覆盖得到的那一些：复制文件出错、要重启电脑等少见场景的
; 提示仍是 Inno Setup 自带的英文。这里的名字必须是 Inno Setup 自带的（Default.isl 的
; [Messages] 一节），写错了编译就过不去；带 %1、%2 这类占位符的消息，占位符不能凭空多出来。
SetupAppTitle=Deskling 安装程序
SetupWindowTitle=Deskling 安装程序
UninstallAppTitle=卸载 Deskling
UninstallAppFullTitle=卸载 Deskling
InformationTitle=提示
ConfirmTitle=请确认
ErrorTitle=出错了
AboutSetupMenuItem=关于安装程序(&A)...
AboutSetupTitle=关于安装程序
AboutSetupMessage=%1 %2%n%3%n%n%1 的主页：%n%4
ExitSetupTitle=退出安装
ExitSetupMessage=安装还没有完成。现在退出的话，Deskling 不会被装上。%n%n以后可以再运行一次安装程序。现在要退出吗？

ButtonBack=< 上一步(&B)
ButtonNext=下一步(&N) >
ButtonInstall=安装(&I)
ButtonOK=确定
ButtonCancel=取消
ButtonYes=是(&Y)
ButtonNo=否(&N)
ButtonFinish=完成(&F)
ButtonBrowse=浏览(&R)...
ButtonWizardBrowse=浏览(&R)...
ButtonNewFolder=新建文件夹(&M)

ClickNext=点「下一步」继续；不想装了，点「取消」退出。
BrowseDialogTitle=选择文件夹
BrowseDialogLabel=在下面选一个文件夹，然后点「确定」。
NewFolderName=新建文件夹

WelcomeLabel1=欢迎使用 Deskling 安装向导
WelcomeLabel2=即将把 Deskling [name/ver] 装到你的电脑上。%n%n建议先关掉其他程序，再继续。

WizardLicense=许可协议
LicenseLabel3=安装前请先读一读下面的许可协议。接受其中的条款，才能继续安装。
LicenseAccepted=我接受许可协议里的条款(&a)
LicenseNotAccepted=我不接受许可协议里的条款(&d)

WizardSelectDir=选择安装位置
SelectDirDesc=Deskling 要装到哪里？
SelectDirLabel3=安装程序会把 Deskling 装进下面的文件夹。装在当前用户的目录下，不需要管理员权限。
SelectDirBrowseLabel=想换一个文件夹，点「浏览」。选好了点「下一步」。
DiskSpaceMBLabel=至少需要 [mb] MB 的可用磁盘空间。
CannotInstallToNetworkDrive=安装程序不能装到网络驱动器上。
CannotInstallToUNCPath=安装程序不能装到 UNC 路径下。
InvalidPath=请输入带盘符的完整路径，例如：C:\MyProgram
InvalidDrive=所选的驱动器或共享不存在，或者访问不到。请另选一个。
DiskSpaceWarningTitle=磁盘空间不足
DiskSpaceWarning=安装至少需要 %1 KB 的可用磁盘空间，所选的驱动器只剩下 %2 KB。%n%n仍然要继续吗？
DirNameTooLong=文件夹名或路径太长了。
DirExistsTitle=文件夹已存在
DirExists=文件夹：%n%n%1%n%n已经存在。仍然要装到这个文件夹里吗？
DirDoesntExistTitle=文件夹不存在
DirDoesntExist=文件夹：%n%n%1%n%n不存在。要新建这个文件夹吗？

WizardSelectTasks=选择附加任务
SelectTasksDesc=还要顺便做哪些事？
SelectTasksLabel2=选好安装 Deskling 时要顺便做的事，然后点「下一步」。

WizardPreparing=准备安装
PreparingDesc=安装程序正准备把 Deskling 装到你的电脑上。
ApplicationsFound=下面这些程序正开着，占着要被替换的文件。建议让安装程序自动把它们关掉：
ApplicationsFound2=下面这些程序正开着，占着要被替换的文件。建议让安装程序自动把它们关掉，装完再把它们重新打开：
CloseApplications=自动关掉这些程序(&A)
DontCloseApplications=不关，我自己来(&D)
ErrorCloseApplications=安装程序没能自动关掉这些程序。请先把它们关掉，再点「确定」继续。

WizardReady=准备安装
ReadyLabel1=安装程序马上要把 Deskling 装到你的电脑上。
ReadyLabel2a=点「安装」开始。想再看看或者改一改，点「上一步」。
ReadyMemoDir=安装位置：
ReadyMemoGroup=开始菜单文件夹：
ReadyMemoTasks=附加任务：

WizardInstalling=正在安装
InstallingLabel=Deskling 正在装到你的电脑上，请稍候。

FinishedHeadingLabel=Deskling 安装向导完成
FinishedLabelNoIcons=Deskling 已经装到你的电脑上了。
FinishedLabel=Deskling 已经装到你的电脑上了。可以从开始菜单里启动它。
ClickFinish=点「完成」退出安装程序。

SetupAppRunningError=安装程序发现 Deskling 还开着。%n%n请先把它关掉，再点「确定」继续；点「取消」退出。
UninstallAppRunningError=卸载程序发现 Deskling 还开着。%n%n请先把它关掉，再点「确定」继续；点「取消」退出。
WindowsVersionNotSupported=这个程序不支持当前运行的 Windows 版本。
WinVersionTooLowError=这个程序需要 %1 %2 或更新的版本。

StatusClosingApplications=正在关闭程序...
StatusCreateDirs=正在创建文件夹...
StatusExtractFiles=正在展开文件...
StatusCreateIcons=正在创建快捷方式...
StatusCreateRegistryEntries=正在写注册表...
StatusSavingUninstall=正在保存卸载信息...
StatusRunProgram=正在完成安装...
StatusRollback=正在回滚...

ConfirmUninstall=确定要卸载 Deskling 吗？它的所有组件都会被移除。
WizardUninstalling=正在卸载
UninstallStatusLabel=Deskling 正在从你的电脑上移除，请稍候。
StatusUninstalling=正在移除 %1...
UninstalledAll=Deskling 已经从你的电脑上移除。
UninstalledMost=Deskling 的卸载已经结束。%n%n有些组件没能移除，可以手动删掉。

[CustomMessages]
NameAndVersion=%1 %2
UninstallProgram=卸载 %1
TaskGroup=其他任务：
TaskAutostart=登录 Windows 后自动启动 Deskling
LaunchDeskling=运行 Deskling

; 开机自启是可选项，默认不勾。写的是当前用户 Run 项里名为 Deskling 的值，
; 和程序自己在设置里打开开机自启时写的是同一个值、同一种写法（见 [Code] 的
; AutostartCommand），所以勾了之后设置窗口里显示的是「已开启」。
; 不勾时这一项整个跳过，用户在设置里已经打开的启动项原样保留。
[Tasks]
Name: "autostart"; Description: "{cm:TaskAutostart}"; GroupDescription: "{cm:TaskGroup}"; Flags: unchecked

[Files]
; 文件夹版的全部内容：Deskling.exe、_internal\、licenses\
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; 升级时先把上一版的程序文件清干净，免得新版已经不用的旧文件留在那里。
; 只清程序自己的这两个目录，不碰 {app} 里的其他东西。
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"

[Icons]
Name: "{group}\Deskling"; Filename: "{app}\Deskling.exe"
Name: "{group}\{cm:UninstallProgram,Deskling}"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "{#RunKey}"; ValueType: string; ValueName: "{#RunValueName}"; ValueData: "{code:AutostartCommand}"; Tasks: autostart

; 完成页上的「运行 Deskling」，默认勾上；静默安装时不运行
[Run]
Filename: "{app}\Deskling.exe"; Description: "{cm:LaunchDeskling}"; Flags: postinstall nowait skipifsilent

[Code]
const
  // 配置、存档、聊天记录、缓存、日志都在这里，和程序里的 paths.app_home() 是同一个位置
  UserDataDir = '{userappdata}\deskling';
  // [Code] 里的 MsgBox 不认 %n（那只在 [Messages] 里由编译器换成换行），换行要自己写 #13#10
  RemoveDataQuestion =
    '要连配置和存档一起删掉吗？'#13#10#13#10'选「否」，它们会留在原来的位置，以后重装还能接着用。';

var
  RemoveUserData: Boolean;

// 和程序自己写启动项时的写法保持一致：Windows 上这个值就是 Deskling.exe 的完整路径，
// 只有路径里有空格或制表符才加引号。
function AutostartCommand(Param: String): String;
var
  ExePath: String;
begin
  ExePath := ExpandConstant('{app}') + '\Deskling.exe';
  if (Pos(' ', ExePath) > 0) or (Pos(#9, ExePath) > 0) then
    Result := '"' + ExePath + '"'
  else
    Result := ExePath;
end;

function InitializeUninstall(): Boolean;
begin
  RemoveUserData := False;
  Result := True;
end;

// Inno Setup 的卸载程序没有向导页，只有「确定要卸载吗」的确认框和一个进度窗。
// 所以「同时删除配置和存档」做不成勾选框，改成卸载前多问一句，默认是不删。
// 静默卸载时不问，数据保留。
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    // 开机自启项一律清掉，不管是安装程序写的还是程序自己在设置里写的
    RegDeleteValue(HKCU, '{#RunKey}', '{#RunValueName}');

    if not UninstallSilent and DirExists(ExpandConstant(UserDataDir)) then
      if MsgBox(RemoveDataQuestion, mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        RemoveUserData := True;
    if RemoveUserData then
      DelTree(ExpandConstant(UserDataDir), True, True, True);
  end;
end;
