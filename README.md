<p align="center">
  <img src="docs/assets/demo.gif" alt="桌宠演示：从屏幕边走进来打招呼，被摸、被拎起来、右键选「跳个舞」、对话后睡着、被摸醒" width="760">
</p>

<h1 align="center">Deskling</h1>

<p align="center">一只住在屏幕边缘的桌宠（desktop pet），也是会陪你聊天、慢慢长大的桌面灵魂。<br>你只管过你的日子，它负责在旁边待着。</p>

<p align="center">
  <a href="https://github.com/kalvan2026/deskling/actions/workflows/ci.yml"><img src="https://github.com/kalvan2026/deskling/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/kalvan2026/deskling/releases/latest"><img src="https://img.shields.io/github/v/release/kalvan2026/deskling?label=Release" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-5A463A.svg" alt="License: MIT"></a>
</p>

<p align="center">
  <a href="README_EN.md">English</a> ·
  <a href="docs/CONFIGURATION.md">配置</a> ·
  <a href="docs/EXTENSION.md">扩展</a> ·
  <a href=".github/CONTRIBUTING.md">参与</a>
</p>

## 它能给你什么

- **情绪陪伴。** 无聊、疲惫、卡壳的时候，它都在旁边。你摸它，它高兴；你不管它，它睡觉。
- **持续更新。** 它隔一阵子就多会一点什么：新动作、新台词、新角色。剧情会推进，关系会变化，每次更新见 [Releases](https://github.com/kalvan2026/deskling/releases)。
- **轻量存在感。** 它不打扰你工作——你专注时它不说话，深夜它安静，你随时可以从托盘把它藏起来。
- **开源可扩展。** MIT 许可，免费使用。加一只新角色只要一个文件，它的性格和命运，欢迎你一起来定义。

## 它是什么

一只住在屏幕边缘的小家伙。开机的时候它从屏幕右边走进来，在桌面上散步、发呆、打盹。
你摸它，它会冒出爱心说一句话；你把它拎起来，它会蹬腿抗议；你很久没回来，它就自己睡下等你。

它**不催你**。没有饥饿值，不会生病，不会死。你出差一周回来，它没有任何怨言，只是很高兴。

上面那段是程序运行时的真实画面，交互和时序都是真的。背景是画出来的布景，
对话那一句的回复是演示用的预设，实际回复由你配置的模型生成。

它现在会的：

- **猫猫和鸭鸭**，各有两种形态（橘猫弟弟、奶油猫妹妹、小黄鸭弟弟、小黄鸭妹妹）。造型全部由代码绘制，没有任何图片素材；叫声是真实的猫叫鸭叫录音。
- **有自己的作息。** 一直散步，随机停下来发呆或眯一觉。你五分钟不碰键鼠，它睡下等你；你一回来，它惊醒打招呼。
- **摸、拎、跟它说话。** 点一下是摸头，拖拽是拎起来（松手会摔下去），右键是菜单。
- **能对话。** 在设置里填一个大模型的 Key 就能跟它聊天：问它问题它会回答，让它跳舞、睡觉、走到鼠标旁边，它会照做。
- **每天换一批新台词。** 配了 AI 之后，它每天给自己写一批，结合日期和时段。
- **有设置窗口，有托盘图标。** 开机自启、作息、叫声、AI 都在设置里调。不想看见它的时候从托盘把它藏起来。
- **自己的台词和叫声。** 改一个文本文件就能让它说你想听的话；放一个 wav 进去就能换叫声。

它的脾气从哪来、什么样的点子会受欢迎，写在[设计理念](docs/design/PRINCIPLES.md)里。
它隔一阵子就多会一点什么，想知道最近学了什么，去 [Releases](https://github.com/kalvan2026/deskling/releases) 看更新日志。

## 为什么不做一只「需要照顾」的电子宠物

因为那样得到的不是治愈，是愧疚。加班回家看到它饿得只剩一格血，谁都不好受。

所以这里的成长只有两个来源：**你在的时候它陪着你**，和一些很小、不强制、想到了才做的互动。
你不理它，最好的结果和最坏的结果都一样：它在睡觉。

## 安装

去 [Releases](https://github.com/kalvan2026/deskling/releases/latest) 下载：

| 系统 | 文件 | 怎么装 |
|---|---|---|
| macOS 13 或更新（Apple Silicon） | `Deskling-<版本>-macos-arm64.dmg` | 打开，拖进「应用程序」 |
| Windows 10 / 11 | `Deskling-<版本>-win-x64.zip` | 解压，运行 `Deskling.exe` |
| Windows 10 / 11 | `Deskling-<版本>-win-x64-portable.zip` | 单文件版：解压后是 `Deskling.exe`，放哪都能跑。第一次启动慢几秒 |

**macOS 第一次打开会提示「无法打开」。** 安装包没有经过 Apple 公证。打开
「系统设置 → 隐私与安全性」，拉到最下面点「仍要打开」。**Windows 的 SmartScreen 提示**同理，点「更多信息 → 仍要运行」。

**Windows 版目前只在 CI 上验证过，还没有经过足够的真机检验。** 用的时候遇到什么请[报个 issue](.github/ISSUE_TEMPLATE/bug_report.yml)，
附上设置窗口里「诊断信息」生成的 `check-report.txt`。

### 从源码运行

需要 Python 3.9 或更新版本。

```sh
git clone https://github.com/kalvan2026/deskling.git && cd deskling
make dev        # 建虚拟环境，装依赖
./run.sh
```

Windows：

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m deskling
```

Linux 有后端实现，但没有安装包，也还没在真实桌面上验证过。欢迎帮忙。

## 跟它相处

| 你做什么 | 它怎样 |
|---|---|
| 点一下 | 冒爱心，说一句话，叫一声。睡着时会把它摸醒 |
| 拖起来 | 蹬腿抗议，松手摔到屏幕底边，嗷一嗓子 |
| 右键 | 换角色、换形态、AI 问答、静音、下指令、设置、退出 |
| 五分钟不碰电脑 | 自己睡下。你一碰键鼠它就惊醒：「主人回来啦！」 |
| 不管它 | 一直散步，偶尔停下来发呆、打个盹 |
| 托盘图标 | 先藏一会儿、找回来、静音、设置。它睡着的时候图标会闭眼 |

**AI 对话**需要一个大模型的 Key。右键 →「设置…」→「AI 对话」，填上 Key，点一下「测试连接」
确认能通再保存。默认用智谱开放平台，任何 OpenAI 兼容的接口都行，本地的 Ollama 也可以
（这样对话不会离开你的电脑）。不配的话，其它功能照常。

**开机自启**在设置窗口的「常规」里。macOS 第一次打开时系统可能会提示新增了登录项，
到「系统设置 → 通用 → 登录项」里允许就行；Windows 随时可以在任务管理器的「启动应用」里关掉。

手改配置文件也行，全部配置项见[配置说明](docs/CONFIGURATION.md)。

## 它知道什么

一只住在桌面上的程序，这件事应该说清楚。它能知道的只有：你多久没碰键鼠了、现在几点、你怎么跟它互动。
它不记录你按了哪些键、不读屏幕、不看窗口标题。所有数据都留在应用主目录里。
只有你配置了 AI 之后，对话内容才会发给你指定的服务商。完整说明见[隐私](docs/PRIVACY.md)。

## 让它变成你的

门槛最低的三件事，都不用改代码：

- **改台词。** 主目录下建 `lines/cat.txt`，一行一句，保存后 20 秒生效。
- **换叫声。** 把 `cat.wav` 放进主目录的 `sounds/` 里。
- **调作息。** 在设置里拖几个数字：打盹多久、离开多久它睡、多久自己叫一声。

想走远一点：加一只新宠物只需要一个文件，照着 [`examples/characters/mochi.py`](examples/characters/mochi.py)
写就行，一百多行。怎么加动画、给叫声写一个合成配方、订阅它的事件，都在[扩展规范](docs/EXTENSION.md)里。

<p align="center">
  <img src="docs/assets/hero.png" alt="奶油猫说「键盘好暖和」，小黄鸭说「今天也要加油鸭」" width="640">
</p>

<details>
<summary>全部动画帧（点开看对照图）</summary>
<img src="docs/assets/spritesheet.png" alt="猫猫和鸭鸭在所有状态下的全部动画帧" width="100%">
</details>

## 常见问题

**Deskling 是什么？**

一只开源桌宠（desktop pet）：住在屏幕边缘，会在你的桌面上散步、发呆、打盹。可以摸、可以拎、还能跟它聊天。macOS 和 Windows 免费使用，代码以 MIT 许可发布。

**它和 Shimeji、Bongo Cat 有什么不同？**

它们是很好玩的桌面动作挂件；Deskling 更看重陪伴——不理它不会有任何惩罚，成长来自陪伴的时间而不是任务，配了大模型之后还能真的对话。脾气和分寸的来源见[设计理念](docs/design/PRINCIPLES.md)。

**需要联网吗？**

不配 AI 就完全不联网。配了大模型的 Key 之后，只有对话内容会发给你指定的服务商；也可以接本地 Ollama，让对话不出你的电脑。

**它会偷看我的屏幕吗？**

不会。它只看得见三件事：你多久没碰键鼠、现在几点、你怎么跟它互动。不记录按键内容、不读屏幕、不看窗口标题，详见[隐私说明](docs/PRIVACY.md)。

## 参与进来

最容易的三种贡献：**加几句台词**然后提个 PR；用的时候遇到问题**报个 issue**；
或者只是说一句「它今天做了什么让我笑了，或者让我烦了」。后面这句往往最有用。

开发环境、代码规范、提交流程见[贡献指南](.github/CONTRIBUTING.md)和[开发规范](docs/DEVELOPMENT.md)。
用 AI 写代码欢迎，但你要对每一行负责。

现在特别需要人帮的：

- 在 Windows 上实际用一段时间，把不顺手的地方报上来。
- 把界面和台词翻译成英文，让不懂中文的人也能用。

## 许可与致谢

代码以 [MIT 许可](LICENSE)发布。桌宠的造型、动画都是原创、全部由代码生成；
叫声是普通动物叫声的真实录音。

运行依赖 Qt for Python（PySide6，LGPL v3），安装包里附有第三方许可全文。
路线上参考了很多好玩的前作：Shimeji、Desktop Goose、Bongo Cat、VPet。详见 [CREDITS.md](CREDITS.md)。

<p align="center"><sub>Deskling · 桌宠 · 桌面宠物 · desktop pet · desktop companion · virtual pet · emotional support · 情绪陪伴 · 摸鱼伴侣 · open source · PySide6</sub></p>
