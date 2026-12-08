# 打包与发布

桌宠用 PyInstaller 打包。它能出 macOS 的 `.app` 和 Windows 的可执行文件，
但不能交叉打包：Windows 的包要在 Windows 上打。这件事交给 GitHub Actions，
平时只需要推一个 tag。

## 给使用者的：怎么装

去 [Releases](https://github.com/kalvan2026/deskling/releases) 下载对应系统的文件：

| 系统 | 下载哪个 | 说明 |
|---|---|---|
| macOS（Apple Silicon） | `Deskling-<版本>-macos-arm64.dmg` | 打开，把 `Deskling` 拖进「应用程序」。要求 macOS 13 或更新 |
| Windows | `Deskling-<版本>-win-x64.zip` | 解压，运行里面的 `Deskling.exe`。启动快 |
| Windows | `Deskling-<版本>-win-x64-portable.zip` | 单文件版：解压后是 `Deskling.exe` 和 `licenses/`，exe 放哪都能跑。第一次启动要解压，会慢几秒 |

**macOS 第一次打开提示「无法打开」或「已损坏」。** 因为安装包没有经过 Apple 公证。
打开「系统设置 → 隐私与安全性」，拉到最下面点「仍要打开」。或者在终端里：

```sh
xattr -cr "/Applications/Deskling.app"
```

**Windows 弹出 SmartScreen 提示。** 点「更多信息 → 仍要运行」。原因同上：没有代码签名。

## 给开发者：在本机打包

```sh
make build
```

它会依次做四件事：调 PyInstaller 打包、启动打好的程序跑一遍冒烟测试
（出错就失败）、附上第三方许可、把产物放到 `dist/<版本>/`。Windows 上会多打一个单文件版。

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
python scripts/build.py --target file   # 只出 Windows 单文件版
python scripts/build.py --no-smoke      # 跳过冒烟测试
```

打包相关的东西都在 `packaging/` 下：

| 文件 | 作用 |
|---|---|
| `Deskling.spec` | PyInstaller 的打包脚本 |
| `entry.py` | 打包入口 |
| `icons/` | 应用图标。`make icons` 用桌宠自己的矢量造型重新生成 |
| `licenses/` | 随包附带的第三方许可全文。Qt 是 LGPL，这个必须有 |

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
   冒烟测试，然后把产物和 `SHA256SUMS.txt` 发到 GitHub Release。Release 的说明文字
   取自 `CHANGELOG.md` 里这个版本的段落（`scripts/release_notes.py` 抽取），末尾由
   GitHub 追加一条 Full Changelog 链接。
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

**没有正式的代码签名和公证。** macOS 的包只做了临时签名（ad-hoc），所以有上面那些提示。
正式签名需要 Apple Developer 账号：用开发者证书签、开启加固运行时、公证、装订。
Windows 同理需要代码签名证书。这两件事都还没做。

**没有 Intel 版的 macOS 包。** 默认只在 Apple Silicon 的 runner 上打。
需要的话在 `.github/workflows/release.yml` 里把 `macos-15-intel` 那一组取消注释
（那是付费的 runner）。

**没有 Windows 安装程序。** 现在是解压即用；开机自启在设置窗口里勾选，
它会往当前用户的注册表里写一个启动项。

**包比较大。** macOS 版解压后约 68 MB、安装包 25 MB，几乎全是 Qt 运行库，其中有些用不上。
以后再瘦身。

**打包只在 Mac 上手工验证过。** `make build` 连同冒烟测试，只在 Apple Silicon 的 Mac 上
手工跑通过。Windows 的包靠 CI：推 tag（或手动触发工作流）之后在 Windows 的 runner 上打包、
跑同一套冒烟测试。但那是无人值守的 6 秒，Windows 上的托盘、开机自启、锁屏这些，没有人在
真机上一个一个试过。动过 `platform/windows.py` 或者 PyInstaller 的配置，发布前最好找一台
Windows 机器把包下载下来装一次，并把结果写进[扩展规范](EXTENSION.md)的「适配新系统」。
