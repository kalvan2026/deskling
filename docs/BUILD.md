# 打包与发布

桌宠用 PyInstaller 打包。它能出 macOS 的 `.app` 和 Windows 的可执行文件，
但不能交叉打包：Windows 的包要在 Windows 上打。这件事交给 GitHub Actions，
平时只需要推一个 tag。

## 给使用者的：怎么装

去 [Releases](https://github.com/kalvan2026/deskling/releases) 下载对应系统的文件：

| 系统 | 下载哪个 | 说明 |
|---|---|---|
| macOS（Apple Silicon） | `Deskling-<版本>-macos-arm64.dmg` | 打开，把 `Deskling` 拖进「应用程序」。要求 macOS 13 或更新 |
| Windows | `Deskling-<版本>-win-x64-setup.exe` | 安装程序。装到当前用户的目录下，不需要管理员权限。升级、卸载都按普通软件的路子来 |
| Windows | `Deskling-<版本>-win-x64.zip` | 免安装：解压，运行里面的 `Deskling.exe`。启动快 |
| Windows | `Deskling-<版本>-win-x64-portable.zip` | 便携版，单文件：解压后是 `Deskling.exe`、`licenses/` 和 `PORTABLE.txt`，exe 放哪都能跑；配置和存档就在同一个文件夹的 `data/` 里（见下面「便携模式」）。第一次启动要解压，会慢几秒 |

**Windows 的安装程序。** 它把 Deskling 装到 `%LOCALAPPDATA%\Programs\Deskling`，
只写当前用户的东西，所以不问管理员密码；开始菜单里放「Deskling」和「卸载 Deskling」。
升级就是运行新版的安装程序：它认得出已经装过，直接装到原来的位置，先把上一版的程序文件
清掉再放新的。卸载会清掉程序文件、快捷方式，以及开机自启的启动项；配置和存档
（在 `%APPDATA%\deskling`）默认留着，卸载前会问一句要不要一起删。
向导的「附加任务」那一页有一项「登录 Windows 后自动启动 Deskling」，默认不勾；它写的和你在
Deskling 设置窗口里打开开机自启是同一个启动项，以后在设置里关得掉。
安装程序只给 64 位 x64 的 Windows 10 和 11 用（Deskling 本身也只支持这两个版本），
在别的系统上它会说明不支持、拒绝安装。ARM64 的 Windows 上可以试 zip 版或者便携版，
那边能不能跑还没有试过。

**macOS 第一次打开提示「无法打开」或「已损坏」。** 因为现在发出去的包没有经过 Apple 公证，
只做了临时签名。打开「系统设置 → 隐私与安全性」，拉到最下面点「仍要打开」。或者在终端里：

```sh
xattr -cr "/Applications/Deskling.app"
```

发布流程已经支持正式签名和公证（见下文「签名和公证」），配好以后发出去的包就不会这样了。

**Windows 弹出 SmartScreen 提示。** 点「更多信息 → 仍要运行」。原因同上：没有代码签名。
安装程序和两个 zip 里的 `Deskling.exe` 都没有数字签名，从网上下载后第一次运行都会这样提示。

**便携模式。** 可执行文件旁边有一个叫 `PORTABLE.txt` 的文件，程序就按便携模式跑：配置、存档、
对话记录、台词和日志都放在可执行文件所在文件夹下的 `data/` 里，不写 `%APPDATA%\deskling`。
整个文件夹拷进 U 盘、网盘或者另一台电脑，打开还是原来那一只。几个细节：

- 只有文件名算数。文件里写的是给人看的说明，可以打开看。
- 主目录在哪儿，按这个顺序定：环境变量 `DESKLING_HOME`（命令行 `--home`）最优先，其次是便携模式，
  最后才是系统默认的位置。
- `data/` 建不出来或者写不进去（只读的压缩包、权限不够的共享目录），程序自动退回
  `%APPDATA%\deskling`，照常能启动。
- 删掉 `PORTABLE.txt`，下次启动就回到 `%APPDATA%\deskling`。`data/` 里已有的东西不会自己搬过去，
  要留的话手动拷到那儿。
- 免安装的 zip 版想便携也行：在 `Deskling.exe` 旁边自己建一个 `PORTABLE.txt`，空的也算。
  安装版就别这么做，装在固定位置的版本用默认的 `%APPDATA%\deskling` 更合适。
- 开机自启不跟着走：它是系统里的一个启动项，和主目录在哪没关系；U 盘不在的时候自然启动不了。
- **便携模式只在 macOS 的打包版上试过**：把 `PORTABLE.txt` 放进 `.app` 里可执行文件的旁边，
  带标记文件、文件夹只读、不带标记文件三种情况各启动过一遍。Windows 的便携包还没有在
  真机上试过。

## 给开发者：在本机打包

```sh
make build
```

（没有 make 的机器上，直接 `python scripts/build.py`，做的是同一件事。）

它会依次做四件事：调 PyInstaller 打包、启动打好的程序跑一遍冒烟测试
（出错就失败）、附上第三方许可、把产物放到 `dist/<版本>/`。Windows 上会多打一个单文件版；
机器上装了 Inno Setup 的话，再把文件夹版编成安装程序。

冒烟测试在临时主目录里跑 6 秒，不出声、不联网、不碰你的配置和存档，把该建的都建一遍：
摸、跳舞、拎起松手、睡觉摸醒、换角色换形态、叫它过来、开关专注和番茄钟、配角上场说句话、
脚下冒出选项、屏幕角上摆上灯笼和福字、搭一遍右键菜单、设置窗口打开再取消、托盘图标
来回切几个状态。它证明的是「打包之后这些模块都在，窗口建得出来、画得出」，不是端到端
的功能测试：这 6 秒里它没放完一段剧情，界面上的文字你也没法逐条看。

随程序走的资源（叫声、台词、节日表、剧情、界面语言）整个 `resources/` 目录都打进了包里，
新增一种资源文件不用改 `Deskling.spec`。改了资源目录的结构、或者加了靠名字动态导入的模块，
在本机 `make build` 一次——冒烟测试就是为这种「源码跑得好好的，打包后少了个文件」准备的。

几个开关：

```sh
python scripts/build.py --target dir    # 只出文件夹版：macOS 是 .app + .dmg，Windows 是 zip 和安装程序
python scripts/build.py --target file   # 只出 Windows 单文件版，打出来是便携版的 zip
python scripts/build.py --no-smoke      # 跳过冒烟测试
```

打包相关的东西都在 `packaging/` 下：

| 文件 | 作用 |
|---|---|
| `Deskling.spec` | PyInstaller 的打包脚本 |
| `entry.py` | 打包入口 |
| `icons/` | 应用图标。`make icons` 用桌宠自己的矢量造型重新生成 |
| `licenses/` | 随包附带的第三方许可全文和 `NOTICE.md`。Qt 是 LGPL，这个必须有 |
| `installer/Deskling.iss` | Windows 安装程序的脚本，用 Inno Setup 编译 |
| `entitlements.plist` | macOS 正式签名时交给最外层 `.app` 的权限清单 |

标记文件 `PORTABLE.txt` 只进便携版的 zip（`make_portable` 负责放进去，安装程序和文件夹版都不带，
`tests/test_build_packaging.py` 和 `tests/test_installer.py` 各盯着一边）。它的名字只有一个来源：
`src/deskling/core/paths.py` 的 `PORTABLE_FILE`，程序启动时找的就是它，打包脚本从那里取。
改了名字两边一起变，不会出现「包里放的是新名字、程序找的还是旧名字」。

### Windows 安装程序

`scripts/build.py` 在 Windows 上打完文件夹版之后，会去找 Inno Setup 的编译器 `ISCC.exe`，
找到就把 `installer/Deskling.iss` 编成 `Deskling-<版本>-win-x64-setup.exe`；找不到就打一行说明、
跳过，不算失败。要 Inno Setup 6.7 或更新的版本。找的顺序是：环境变量 `INNO_SETUP_DIR`、
`PATH`、`%LOCALAPPDATA%\Programs\` 和两个 Program Files 下名叫 `Inno Setup <大版本>` 的目录，
装了几个版本用最新的。Inno Setup 装在别处的话，把 `INNO_SETUP_DIR` 指向它的安装目录。
版本号和两个目录都是 `build.py` 用 `/D` 传给脚本的，脚本里只有默认值，平时不用手动编它。

CI 的 Windows 镜像自带 Inno Setup 6.7，工作流会先找，找不到才用 choco 装一份。

### 签名和公证（macOS）

默认不做。仓库的 Actions secrets 里下面这些一个都不配，CI 就只做临时签名（ad-hoc）、不公证。

要配就配齐这七个，少一个 CI 直接失败，免得发出去一个以为签过名、其实没签的包：

| secret | 是什么 |
|---|---|
| `MACOS_CERTIFICATE_BASE64` | Developer ID Application 证书（`.p12`）的 base64 |
| `MACOS_CERTIFICATE_PASSWORD` | 导出 `.p12` 时设的口令 |
| `MACOS_SIGN_IDENTITY` | 签名身份，`codesign -dv` 能看到的那一串，形如 `Developer ID Application: Name (TEAMID)` |
| `MACOS_NOTARY_PROFILE` | 公证凭据在钥匙串里的 profile 名，自己起一个 |
| `MACOS_NOTARY_KEY_BASE64` | App Store Connect API 密钥（`.p8`）的 base64 |
| `MACOS_NOTARY_KEY_ID` | 这把密钥的 ID |
| `MACOS_NOTARY_ISSUER_ID` | 签发这把密钥的 Issuer ID |

`.p12` 和 `.p8` 各自转成一行 base64 再填，macOS 上是 `base64 -i 证书.p12 | pbcopy`。

配齐之后，macOS 的 job 比平时多做三件事：

1. **导入证书、登记公证凭据。** 证书只导进一个临时钥匙串，job 结束就删，不碰 runner 自己的；
   口令现生成。公证凭据用 `xcrun notarytool store-credentials` 登记成上面那个名字的 profile。
2. **正式签名、公证。** `scripts/build.py` 看到环境变量 `DESKLING_SIGN_IDENTITY` 和
   `DESKLING_NOTARY_PROFILE` 都在，就不再做临时签名，改成由内向外签：先是散装的动态库、
   Python 扩展模块和 Qt 插件，再是一个个 Qt 的 `.framework`，然后是主程序，最后是 `.app` 自己。
   每一步都带加固运行时（`--options runtime`）和安全时间戳（`--timestamp`），这两样是公证的
   硬性要求；权限清单（`entitlements.plist`）只给最外层的 `.app`，里面只申请了一项
   `com.apple.security.cs.allow-unsigned-executable-memory`：Deskling 用 ctypes 做全局快捷键的
   回调，ctypes 要在运行时申请一块可执行的内存，加固运行时默认不许。签完
   `codesign --verify --deep --strict` 自检，生成 dmg，
   `xcrun notarytool submit --wait` 把 dmg 交给 Apple 审，通过了 `xcrun stapler staple`
   给 dmg 和 `.app` 各装订一张票据。
3. **删掉临时钥匙串。** 打包失败了也照删。

想在本机手工走一遍：开发者证书已经在「钥匙串访问」里，先用
`xcrun notarytool store-credentials <profile 名>` 把公证凭据存进钥匙串，导出
`DESKLING_SIGN_IDENTITY` 和 `DESKLING_NOTARY_PROFILE` 这两个环境变量，再照常
`python scripts/build.py`。

**签名公证流程没有在有开发者账号的机器上跑过。** 工作流里的导入证书那一段和
`build.py` 里拼出来的命令行，都只对着 Apple 的文档和命令的帮助核对过。

### Intel 版的 macOS 包

架构跟着跑打包的那台机器走，不用改任何东西：在 Intel 的 Mac 上 `python scripts/build.py`，
出来的就是 `Deskling-<版本>-macos-x64.dmg`。PyInstaller 不能交叉打包，Apple Silicon 的机器上
出不了它。

没有 Intel 机器，可以用 GitHub 的 Intel runner：把 `.github/workflows/release.yml` 的 matrix 里
注释掉的那一组（`macos-15-intel`）放开。那是 larger runner，按分钟计费，而且要仓库属于
Team 或 Enterprise 计划的组织才用得上；用不了的话，就找一台 Intel 的 Mac 手工打。

## 发布一个版本

平时每个迭代发布一个 `0.N.0`。整个流程：

1. **确认 `main` 是绿的。** CI 在三个系统上跑测试。
2. **改版本号。** 把 `src/deskling/__init__.py` 里 `VERSION` 的 `.dev0` 后缀去掉，
   比如 `0.1.0.dev0` 改成 `0.1.0`。版本号只有这一个来源。
3. **写更新日志。** 在 `CHANGELOG.md` 里把顶上 `## [Unreleased]` 改成 `## [0.N.0]`（不带日期），
   文末再给这一版补一行链接
   （`[0.N.0]: https://github.com/kalvan2026/deskling/compare/v上一个版本...v0.N.0`），
   两个版本之间改了什么一点就开。
4. **发布前检查。**
   ```sh
   python scripts/check_release.py v0.1.0
   ```
   它会核对 tag、版本号、更新日志三者对得上。版本号是从源码里读出来的一行文本，
   不执行代码；还带着 `.dev0` 后缀会在这里被拦下。
5. **提交、打 tag，再检查一遍。**
   ```sh
   git commit -am "chore(release): v0.1.0"
   git tag v0.1.0
   python scripts/check_release.py v0.1.0
   git push origin main v0.1.0
   ```
   打完 tag 再跑一遍：tag 已经在本地了，这一遍会连它指向的那个提交一起核对，
   因为推上去以后 CI 查的是那个提交，不是手边的工作区。版本号改了没提交、tag 打在了
   旧的提交上，都要到这里才露出来。检查不过就先修好，再 `git tag -f v0.1.0` 把 tag
   挪到新的提交上。
6. **等 CI。** 推 tag 会触发 `release.yml`：在 macOS 和 Windows 上各跑一遍测试、打包、
   冒烟测试，Windows 上还会把文件夹版编成安装程序；然后把 macOS 的 dmg、Windows 的
   安装程序和两个 zip，连同 `SHA256SUMS.txt` 发到 GitHub Release。Release 的说明文字
   取自 `CHANGELOG.md` 里这个版本的段落（`scripts/release_notes.py` 抽取），末尾由
   GitHub 追加一条 Full Changelog 链接。配了签名公证的 secrets 的话，macOS 的 dmg
   在这一步里就已经签好名、公证过了。
7. **发布之后。** 把 `VERSION` 改成下一个版本加回 `.dev0`（比如 `0.2.0.dev0`），提交。

只想试打包、不想发布：在 Actions 页面手动运行 Release 工作流，产物会出现在 Artifacts 里，
不会创建 Release。

### 只修 bug 的补丁版本（`0.N.1`）

正式版出了 bug，又不想让用户等下一个 `0.(N+1).0` 的时候用它。命令和上面一样，多出来的
是「从已发布的那个版本上修」：

补丁分支是从 tag 上开的，不经过 `main`：`main` 上攒着多少没发布的改动，都不影响出补丁。

1. **从 tag 开一个分支。** `git switch -c fix/0.3.1 v0.3.0`，在它上面修 bug，
   补一个能复现这个 bug 的测试。
2. **把修复挑回 `main`。** `git cherry-pick` 那几个提交。不要把补丁分支整个合回去：
   `main` 上的版本号是下一个版本的开发号，比补丁版本高，合回去版本号和更新日志会乱。
   改到的地方在 `main` 上已经变过的话，挑回去要处理冲突。挑完在 `main` 的
   `CHANGELOG.md` 里、`## [Unreleased]` 的「修复」下补一句，下一个版本的更新日志
   才不会漏掉这次修复。
3. **版本号和更新日志。** 在补丁分支上只改这两样：`VERSION` 改成 `0.3.1`；
   `CHANGELOG.md` 顶上加一节 `## [0.3.1]`（不带日期），只写修了什么。
4. **检查、提交、打 tag、再检查一遍、推送。** `python scripts/check_release.py v0.3.1` 通过之后，
   `git commit -am "chore(release): v0.3.1"`、`git tag v0.3.1`，再跑一遍
   `python scripts/check_release.py v0.3.1`，过了再 `git push origin v0.3.1`。
   推 tag 就会触发发布，产物还是那几种包。
5. **补丁分支用完就删。** 还要修就从最新的 tag 再开一个。

补丁版本里不加功能，也不改配置文件和存档的格式：用户是带着 `0.N.0` 的主目录升上来的。
拿不准的改动，放进下一个 `0.(N+1).0`。

## 现在的局限

**Windows 安装程序还没有在真机上验证过。** 它的脚本有一组测试盯着（`tests/test_installer.py`），
工作流也配成了每次都在 Windows 的 runner 上把它编出来，但安装、升级、卸载、勾上开机自启
这几件事，还没有人在 Windows 上真的点过一遍。第一次把 `-setup.exe` 发出去之前，先在
Windows 10 和 11 上各装一遍、盖着升级一遍、卸载一遍（卸载时留数据和删数据各试一次）。
安装程序只认 64 位 x64 的系统，Windows on ARM 没有试过。

**签名公证流程没有在有开发者账号的机器上跑过。** macOS 的正式签名、公证、装订的流程
写好了（见「签名和公证」），但工作流里导入证书那一段和 `build.py` 拼出来的命令行，只对着
Apple 的文档核对过。所以现在发出去的包仍然是临时签名（ad-hoc）、没有公证，第一次打开
要绕一下（见上文）。配好 secrets 之后的第一次发布，要盯着 Actions 的日志看。

**Windows 的包没有数字签名。** 安装程序和 `Deskling.exe` 都没有，第一次运行会有 SmartScreen
提示。要消掉它得买代码签名证书，这件事还没做。

**默认不出 Intel 版的 macOS 包。** 怎么出见上文「Intel 版的 macOS 包」。

**Windows 的便携包没有在真机上试过。** 便携模式本身（可执行文件旁边的 `PORTABLE.txt`）在 macOS 的
打包版上三种情况都启动过，但那不是它真正要跑的地方：Windows 的单文件版 `Deskling.exe` 是 CI 打的，
启动时先把自己解压到临时目录再跑，`sys.executable` 指回 exe 自己这件事只对着 PyInstaller 的
文档和单元测试核对过。发第一个带便携包的版本之前，在 Windows 10 和 11 上各解压一遍：带上 `data/`
拷到别的文件夹、换一个用户、放进只读的目录，各启动一次，看配置和存档是不是真的跟着走。

**包的大小。** macOS 版解压后约 57 MB、安装包 21 MB（此前 68 MB / 25 MB：排掉了 Qt 那 96 种
语言的对白翻译、用不到的网络模块和冷门图片解码器，见 `packaging/Deskling.spec` 的 `_drop`）。
剩下的几乎全是 Qt 运行库本身，是桌宠画图的依赖，没有再省的余地——QtWidgets、QtGui、QtCore
三个框架就占 20 MB。启动这件事离屏量过：进程起到窗口冒出来不到一秒（`--smoke-test 0` 的
三次中位数），峰值内存约 170 MB。

**打包只在 Mac 上手工验证过。** `make build` 连同冒烟测试，只在 Apple Silicon 的 Mac 上
手工跑通过。Windows 的包靠 CI：推 tag（或手动触发工作流）之后在 Windows 的 runner 上打包、
跑同一套冒烟测试。但那是无人值守的 6 秒，Windows 上的托盘、开机自启、锁屏这些，没有人在
真机上一个一个试过。动过 `platform/windows.py`、安装程序的脚本或者 PyInstaller 的配置，
发布前最好找一台 Windows 机器把包下载下来装一次，并把结果写进[扩展规范](EXTENSION.md)的
「适配新系统」。
