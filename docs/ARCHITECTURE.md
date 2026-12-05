# 架构

一句话：`PetSim` 是大脑，`PetWindow` 是身体，`core` 是地基。角色、AI、声音、平台
各自独立，通过几个很窄的接口（注册表、sink、事件总线）接进来。

想加东西之前先看这张表，找到该动哪儿：

| 我想…… | 去哪里 |
|---|---|
| 改它的行为、手感、作息 | `behavior/sim.py` |
| 加一只宠物、换配色、改台词 | `characters/<角色>.py` |
| 给它加用户可安装的角色包（不写代码） | `packs.py` + `render/template.py`，规范见 [扩展规范](EXTENSION.md) |
| 加一种动画或表情 | `render/poses.py`，再到角色的绘制函数里处理新的腿型 |
| 改气泡、输入框的观感 | `render/speech.py`、`ui/fonts.py`，数值同步到 `docs/design/DESIGN.md` |
| 设置窗口里加减东西 | `ui/settings.py`，配置项本身在 `core/config.py` |
| 托盘菜单 | `ui/tray.py` |
| 接入新的模型服务 | `ai/client.py`、`core/config.py` |
| 处理某个系统的差异 | `platform/<系统>.py` |
| 改存档里存什么 | `state/store.py` |

## 全貌

```mermaid
flowchart LR
    subgraph app["app.py 装配"]
    end
    state[("state<br/>存档 pet.json")] --> sim
    config[("core.config<br/>config.json + 环境变量")] --> app
    app --> win

    subgraph brain["大脑（不需要窗口）"]
        sim["behavior/sim.py<br/>PetSim"]
        chars["characters/<br/>角色注册表"]
        lines["behavior/lines.py<br/>台词"]
        sim --> chars
        sim --> lines
    end

    subgraph body["身体（Qt）"]
        win["ui/pet_window.py<br/>PetWindow"]
        sprites["render/<br/>绘制与精灵图"]
        menu["ui/menu.py<br/>ui/chat_panel.py"]
        upkeep["ui/upkeep.py<br/>低频维护"]
        win --> sprites
        win --> menu
        win --> upkeep
    end

    chars --> sprites
    win -- "step(now, bounds, idle)" --> sim
    sim -- "sink.say / sink.call" --> win
    sim -- "事件广播" --> bus["core/events.py<br/>EventBus"]
    upkeep --> daily["ai/daily_lines.py"]
    menu --> chat["ai/chat.py"]
    chat --> client["ai/client.py"]
    client -- HTTPS --> llm[("模型服务")]
    win --> audio["audio/player.py"]
    audio --> platform["platform/<br/>macOS / Windows / Linux"]
    win --> platform
    tray["ui/tray.py<br/>托盘图标"]
    settings["ui/settings.py<br/>设置窗口"]
    tray -- "藏起来 / 找回来 / 静音" --> win
    settings -- "apply_config" --> win
    settings -- "set_autostart" --> platform
    bus -- "pet.state_changed" --> tray
```

## 一拍是怎么走的

窗口里有一个定时器，醒着每 70 毫秒、睡着每 150 毫秒触发一次 `tick`：

1. `PetWindow.tick()` 拿到当前时间和主屏幕的可用范围。
2. 调 `sim.step(now, bounds, idle_fn)`。sim 推进状态机（散步、发呆、睡觉、下落、跳舞）、
   物理和粒子。它想说话就叫 `sink.say(text)`，想叫出声就叫 `sink.call()`。
3. 窗口把定时器间隔对齐到 `sim.anim_ms`，把窗口挪到 sim 指定的脚底位置，然后重画。
4. 每 20 秒做一次低频维护：台词文件变了没有、今天的新台词生成了没有。

鼠标输入反过来：窗口把按下、移动、松开翻译成 `sim.pat()`、`sim.pick_up()`、
`sim.drag_to()`、`sim.drop()`。窗口自己不留任何行为状态。

## 目录

```
src/deskling/
├── app.py                 进程入口：参数、主目录、日志、单实例、装配
├── layout.py              画布常量和步态参数（纯数字）
├── packs.py               资源包：扫描主目录 packs/，装载与卸载纯数据的角色包
├── core/                  地基，不依赖 Qt
│   ├── config.py          配置：默认值 → config.json → 环境变量
│   ├── paths.py           主目录、资源目录、旧版迁移
│   ├── events.py          事件总线
│   └── logging_setup.py   日志文件、未捕获异常
├── behavior/              行为，不需要窗口
│   ├── sim.py             PetSim：状态机 + 物理 + 作息
│   ├── lines.py           台词来源与热加载
│   └── particles.py       爱心粒子
├── characters/            角色。一个角色一个文件
├── render/                绘制小工具、姿态表、精灵图缓存、气泡；template.py 是资源包用的通用造型模板
├── audio/                 叫声：合成配方、查找顺序、播放
├── ai/                    OpenAI 兼容客户端、对话、每日台词
├── platform/              平台差异层：一个门面 + 三个后端
├── state/                 存档
├── ui/                    窗口、菜单、输入框、设置窗口、托盘、字体、低频维护
└── resources/sounds/      随程序发布的叫声录音
```

依赖只能朝里：`ui` 依赖 `behavior`，`behavior` 依赖 `characters` 和 `core`；
反过来不行。`core` 连 PySide6 都不导入。

## 几个关键设计

### 行为和表现分开

`PetSim` 里没有一行 Qt。所有要当前时间的方法都由调用方把 `now` 传进来，时钟和随机种子
都能替换。这样行为可以脱离窗口、脱离真实时间来测：`tests/test_sim.py` 的四十多个用例
不到一秒跑完，`scripts/behavior_trace.py` 能把 26200 拍逐拍录下来比对。

### 角色就是一个文件

`characters/cat.py` 里放着配色、绘制函数、给 AI 用的口癖和人设，台词则按语言放在
`resources/lines/<角色id>.json` 的方案里，注册时读进来；最后一行
`register(Character(...))` 把它登记进注册表。菜单、精灵图、AI 提示词、
每日台词都是从注册表里读的，所以加一只宠物不用改别的地方。
详细步骤见 [扩展规范](EXTENSION.md)。

### sink 和事件总线

sim 对外有两个出口，用途不同：

- **sink**（就是窗口）：sim 说话、叫出声必须立刻有人响应，这是一对一的调用。
- **事件总线**：`pet.state_changed`、`pet.patted`、`pet.landed` 这些事广播出去，
  sim 不关心谁在听。订阅者抛异常会被隔离，不会影响主循环。
  现在托盘图标在听 `pet.state_changed`，据此切换睁眼和闭眼的图标。

### 配置：坏了就用默认值，但要说出声

`config.json` 里写错的值、不合法的 JSON、不认识的键，都不会让程序起不来，
一律回退默认值，并把问题记进 `AppConfig.warnings`，`--check` 和日志里都看得到。
以 `_` 开头的键是注释，所以示例配置可以直接在 JSON 里写说明。

设置窗口保存时，只把它管的那几项合并进 `config.json`，其余内容（用户自己加的键、注释）
原样保留（`write_config`）。开机自启不放在配置里：它的事实状态在系统上
（macOS 的 LaunchAgent、Windows 的注册表、Linux 的 XDG autostart），
设置窗口直接读写那里，免得两边对不上。

### 主目录

配置、存档、台词、缓存、日志都放在一个地方：macOS 是
`~/Library/Application Support/deskling`，Windows 是 `%APPDATA%\deskling`，
Linux 是 `~/.config/deskling`。环境变量 `DESKLING_HOME` 可以指到别处，
单实例锁也在这个目录里，所以换一个主目录就能再跑一只。

### 平台层

应用代码里判断操作系统的地方只有 `core/paths.py` 的 `system()` 一处，其余全走九个门面函数：
`idle_seconds()`、`pet_window_flags()`、`tune_window()`、`play_file()`、`ui_font_family()`、
`open_file()`、`autostart_supported()`、`autostart_enabled()`、`set_autostart()`。
门面保证永不抛异常，后端拿不到结果就返回「主人在场」之类的安全值。
某个平台做不了某件事，应该退化成功能缺失，而不是崩溃。
`tests/test_platform.py` 里有一条测试守着「别处不许再出现 `sys.platform`」。

### 出错兜底

每一拍都会走的回调（`tick`、`paintEvent`）包了一层 `_guarded`：出异常就记日志、
继续跑，一分钟内同样的错只记一次。`sys.excepthook` 也接到日志上。
桌宠是一个要挂着跑一整天的程序，宁可少个把效果，不能整个没了。

退出只走右键菜单和托盘里的「退出」。应用关掉了「最后一个窗口关闭就退出」：
桌宠可以先藏起来，这时关掉设置窗口是最后一个窗口关闭，应用不该跟着消失。
（`tests/test_app.py` 里有两条测试守着这件事。）

## 要守住的不变量

改代码时这三样东西是安全网，别绕开它们：

1. **渲染对照图。** `make preview` 渲染所有角色的所有帧。改了绘制代码就看一眼。
2. **行为轨迹。** 动 `sim.py` 之前 `make trace` 录一份，改完再录一份，
   用 `scripts/behavior_trace.py compare` 比。行为没变就完全一致。
3. **步态同步。** 步行速度 = 4 × 步幅 / 步态周期。`layout.py` 里三个数要一起改，
   不然会出现滑步。`tests/test_sim.py` 里有一条断言守着。

## 现在的局限

这些是已知的欠账：

- 只认主屏幕，多显示器时不会走到别的屏上。
- 精灵图固定按 2 倍渲染，Windows 125% / 150% 缩放下会略糊。
- 用墙上时钟（`time.time()`）计时，系统休眠唤醒后时间会跳一下。
- macOS 上窗口透明的那一圈也会拦截点击。
- 界面和台词只有中文。
- Windows 的实现（包括开机自启）基本只过了 CI，没经过足够的真机检验。
