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
| 改羁绊、心情、陪伴统计的数值 | `behavior/bond.py`、`mood.py`、`stats.py` |
| 写剧情、定节日 | `behavior/story.py`、`festivals.py`；数据在 `resources/stories/`、`resources/festivals.json` |
| 节日配饰、飘雪、蝴蝶、眼神 | `render/accessories.py`、`render/gaze.py` |
| 陪伴卡 | `ui/companion_card.py` |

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
        memory["behavior/bond.py mood.py stats.py<br/>羁绊、心情、陪伴统计"]
        story["behavior/story.py<br/>剧情"]
        signals["behavior/signals.py<br/>主人在不在"]
        festivals["behavior/festivals.py<br/>节日表"]
        sim --> chars
        sim --> lines
        sim --> memory
        sim --> story
        signals -- "apply_context" --> sim
    end

    subgraph body["身体（Qt）"]
        win["ui/pet_window.py<br/>PetWindow"]
        sprites["render/<br/>绘制与精灵图"]
        menu["ui/menu.py<br/>ui/chat_panel.py"]
        upkeep["ui/upkeep.py<br/>每秒与每 20 秒的维护"]
        card["ui/companion_card.py<br/>陪伴卡"]
        win --> sprites
        win --> menu
        win --> upkeep
    end

    chars --> sprites
    win -- "step(now, bounds, idle)" --> sim
    sim -- "sink.say / sink.call / sink.purr" --> win
    sim -- "事件广播" --> bus["core/events.py<br/>EventBus"]
    upkeep -- "空闲秒数" --> signals
    upkeep -- "story_due(rest)" --> sim
    upkeep -- "进度有变就存" --> state
    upkeep -- "元旦弹一次" --> card
    menu --> card
    bus -- "pet.owner_back" --> app
    app -- "story_due(return)" --> sim
    app --> festivals
    win -- "配饰 / 效果" --> festivals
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

1. `PetWindow.tick()` 拿到当前时间和**桌宠脚下那块屏**的可用范围（多显示器时跟着它走）。
2. 调 `sim.step(now, bounds, idle_fn)`。sim 推进状态机（散步、发呆、睡觉、下落、跳舞、
   被摸着打呼噜、出场和谢幕）、物理和粒子，每秒顺手记一笔陪伴的时间。它想说话就叫
   `sink.say(text)`，想叫出声就叫 `sink.call()`，呼噜声的轻重走 `sink.purr(level)`。
3. 窗口把定时器间隔对齐到 `sim.anim_ms`，把窗口挪到 sim 指定的脚底位置，算出这一拍
   画面上该有什么（发呆小动作、眼神、节日装扮），然后重画。
4. `ui/upkeep.py` 挂在每一拍上，按自己的节拍做事：每秒拿一次空闲秒数交给
   `behavior/signals.py`，你的情形变了就发 `owner.context_changed` 并告诉 sim；
   进度有变化最多每 60 秒存一次盘；每 20 秒做一次低频维护——台词文件变了没有、
   今天的新台词生成了没有、记一笔午夜和节日的「第一次」、元旦那天弹一次陪伴卡、
   你没在连续工作时看看有没有该放的剧情。

鼠标输入反过来：窗口把按下、移动、松开翻译成 `sim.pat()`、`sim.pick_up()`、
`sim.drag_to()`、`sim.drop()`；左键按住超过 0.4 秒变成 `sim.start_purr()`。
窗口自己不留任何行为状态——画面上的小动作和眼神由窗口决定，sim 只被通知一声。

## 目录

```
src/deskling/
├── app.py                 进程入口：参数、主目录、日志、单实例、装配
├── layout.py              画布常量和步态参数（纯数字）
├── packs.py               资源包：扫描主目录 packs/，装载与卸载纯数据的角色包
├── core/                  地基，不依赖 Qt
│   ├── config.py          配置：默认值 → config.json → 环境变量
│   ├── i18n.py            界面文案，中英内置，可注册新语言
│   ├── paths.py           主目录、资源目录、旧版迁移
│   ├── events.py          事件总线
│   └── logging_setup.py   日志文件、未捕获异常
├── behavior/              行为，不需要窗口
│   ├── sim.py             PetSim：状态机 + 物理 + 作息 + 出场谢幕
│   ├── lines.py           台词来源与热加载、按时段挑台词、共用的兜底台词
│   ├── bond.py            羁绊：点数、六个阶段、对你的称呼
│   ├── mood.py            心情：六种，影响说话、走路快慢和给 AI 的提示词
│   ├── stats.py           陪伴统计：按天记陪伴的时间和互动的次数
│   ├── story.py           剧情：什么时候放、放哪一段、进度
│   ├── festivals.py       节日表：按日期查配饰、效果、台词
│   ├── signals.py         主人在不在：只凭空闲秒数分四种情形
│   ├── idle_actions.py    发呆时的小动作（只换画面，不改行为）
│   └── particles.py       爱心粒子
├── characters/            角色。一个角色一个文件
├── render/                绘制小工具、姿态表、精灵图缓存、气泡；template.py 是资源包用的通用造型模板
│   ├── accessories.py     圣诞帽、飘雪、小蝴蝶这些「环境小物」
│   ├── gaze.py            眼神跟随：把眼珠的偏移收成格子
│   └── motion.py          界面动效的时长和曲线（系统要减弱动态效果时收敛）
├── audio/                 叫声和呼噜声：合成配方、查找顺序、播放
├── ai/                    OpenAI 兼容客户端、对话、每日台词
├── platform/              平台差异层：一个门面 + 三个后端
├── state/                 存档
├── ui/                    窗口、菜单、输入框、设置窗口、托盘、陪伴卡、字体、低频维护
└── resources/
    ├── i18n/              界面文案（zh.json、en.json）
    ├── lines/             各角色的台词方案，和所有角色共用的 shared.json
    ├── stories/           剧情章节
    ├── festivals.json     内置节日表
    └── sounds/            随程序发布的叫声录音
```

依赖只能朝里：`ui` 依赖 `behavior`，`behavior` 依赖 `characters` 和 `core`；
反过来不行。`core` 连 PySide6 都不导入。剧情、节日表、共用的兜底台词都是数据，
放在 `resources/` 里，读的时候永不抛异常：读不到就当没有，不影响启动。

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
- **事件总线**：`pet.state_changed`、`pet.patted`、`pet.landed`、`pet.owner_back`、
  `pet.bond_level_up` 这些事广播出去，sim 不关心谁在听。订阅者抛异常会被隔离，
  不会影响主循环。现在托盘图标在听 `pet.state_changed`（据此切换睁眼和闭眼的图标）
  和换角色、换形态两个事件（换头像）；`app.py` 在听 `pet.owner_back`，据此看看有没有
  「你回来」时刻该放的剧情。完整的事件表见[扩展规范](EXTENSION.md)。

### 它记得的东西

除了角色和领养时间，sim 身上还挂着几个小本子。都不需要窗口，都能从存档恢复，
存了什么、怎么清掉见[隐私说明](PRIVACY.md)：

| 本子 | 在哪 | 记什么 | 谁往上写 |
|---|---|---|---|
| 羁绊 | `behavior/bond.py` | 累计点数、今天各项互动已经得了多少、有过哪几个「第一次」 | 陪着的时间（每秒一记）、摸头、聊完一轮、几个里程碑 |
| 心情 | `behavior/mood.py` | 现在是什么心情、到几点 | 摸头、摔到地上、你回来、追蝴蝶、深夜 |
| 陪伴统计 | `behavior/stats.py` | 每天陪了几秒、摸了几下、聊了几轮；哪几年弹过元旦卡 | 同上 |
| 剧情 | `behavior/story.py` | 看过哪些片段、有过哪些里程碑 | 一段放完或被跳过；你离开又回来 |

几条共同的规矩：

- **输入只有三样**：空闲检测给的一个秒数、它自己收到的点击和对话、当前时间。
  没有新的采集。
- **没有一样会因为它「被冷落」而变坏。** 羁绊只涨不掉；心情几分钟到十几分钟就过去，
  委屈不写进存档；陪伴统计只是记账，不做排名，也不拿来做比较。
- **影响的是分寸，不是生死。** 这些只改变它怎么称呼你、说什么、走多快、什么时候
  讲故事。心情会带进给 AI 的提示词，但那是程序自己拼的一句处境，不是聊天记录。
- 升级时的话和爱心要等它闲下来才出来（不打断正在说的话）。

节日不走 sim：`app.py` 启动时问 `behavior/festivals.py` 一句「今天有节吗」，有就把
见面话换成节日那句；窗口每 30 秒问一次今天该戴什么、该不该下雪。sim 本身不知道
有节日这回事。

### 配置：坏了就用默认值，但要说出声

`config.json` 里写错的值、不合法的 JSON、不认识的键，都不会让程序起不来，
一律回退默认值，并把问题记进 `AppConfig.warnings`，`--check` 和日志里都看得到。
以 `_` 开头的键是注释，所以示例配置可以直接在 JSON 里写说明。

设置窗口没有保存按钮：每改一项，就把它管的那几项合并进 `config.json`，其余内容
（用户自己加的键、注释）原样保留（`write_config`），再由 `app.py` 把新配置应用到
桌宠、播放器和设置窗口自己。开机自启不放在配置里：它的事实状态在系统上
（macOS 的 LaunchAgent、Windows 的注册表、Linux 的 XDG autostart），
设置窗口直接读写那里，免得两边对不上。

### 主目录

配置、存档、台词、缓存、日志都放在一个地方：macOS 是
`~/Library/Application Support/deskling`，Windows 是 `%APPDATA%\deskling`，
Linux 是 `~/.config/deskling`。环境变量 `DESKLING_HOME` 可以指到别处，
单实例锁也在这个目录里，所以换一个主目录就能再跑一只。

### 平台层

应用代码里判断操作系统的地方只有 `core/paths.py` 的 `system()` 一处，其余全走十四个门面函数：
`idle_seconds()`、`pet_window_flags()`、`tune_window()`、`play_file()`、`play_file_looping()`、
`stop_audio()`、`audio_loops_natively()`、`ui_font_family()`、`open_file()`、
`autostart_supported()`、`autostart_enabled()`、`set_autostart()`、
`reduce_motion_enabled()`、`preferred_language()`。每个做什么、做不到时返回什么，
见[扩展规范](EXTENSION.md)的「适配新系统」。
门面保证永不抛异常，后端拿不到结果就返回「主人在场」之类的安全值。
某个平台做不了某件事，应该退化成功能缺失，而不是崩溃。
`tests/test_platform.py` 里有一条测试守着「别处不许再出现 `sys.platform`」。

### 画面跟着屏幕走

精灵图按屏幕的缩放比例渲染（`devicePixelRatio`），每个比例各有一份缓存；
活动的范围取桌宠脚下那一块屏的可用区域，换了分辨率、拔了显示器，它会被挪回
最近的屏幕里。窗口顶上那片雪、圣诞帽、蝴蝶这些「环境小物」在 `render/accessories.py`，
和角色怎么画互不相干。界面动效的时长和曲线集中在 `render/motion.py`，系统开了
「减弱动态效果」时只剩淡入淡出。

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

- 用墙上时钟（`time.time()`）计时，系统休眠唤醒后时间会跳一下：按时刻算的倒计时
  （这一觉睡到几点、心情到几点）会一次性到期。陪伴的记账不受影响，每拍最多补 5 秒。
- macOS 上窗口透明的那一圈也会拦截点击。
- Windows 的实现（包括开机自启和呼噜声的循环播放）基本只过了 CI，没经过足够的真机检验。
  呼噜声的循环播放只在 macOS 上试过，Linux 的几个播放器没在真实桌面上验证过。
- 主人状态里的「连续工作」是猜的：只凭最近一分钟里空闲秒数低于 5 秒的比例。
  它不知道你在做什么，这是有意的。
- 剧情有三种开讲的时刻，但「刚启动走进来」那一种还没有接上：只写这一个时刻的片段
  不会放。节日的话也只在启动时说一句，配饰只有圣诞帽，效果只有雪。
- `resources/lines/shared.json` 的 `bond` 段写成了每级一个字符串，而加载器只认列表，
  所以羁绊升级时那句话和跟着的爱心现在出不来；`pet.bond_level_up` 事件照发。
- 资源包只能是纯数据，没有可执行的插件接口，也没有在线的包市场。
