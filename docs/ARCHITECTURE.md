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
| 集成在设置里问什么、怎么答 | 集成用 `Setting` 声明；设置窗口「集成」页的零件在 `ui/integrations.py` |
| 托盘菜单 | `ui/tray.py` |
| 接入新的模型服务 | `ai/client.py`、`core/config.py` |
| 处理某个系统的差异 | `platform/<系统>.py` |
| 改存档里存什么 | `state/store.py` |
| 改羁绊、心情、陪伴统计的数值 | `behavior/bond.py`、`mood.py`、`stats.py` |
| 写剧情、定节日 | `behavior/story.py`、`festivals.py`；数据在 `resources/stories/`、`resources/festivals.json` |
| 给它打扮（衣柜） | `ui/wardrobe.py`；主人挑的记在 `PetSim.outfit`；哪几件挑得了在 `behavior/unlocks.py`，见[扩展规范](EXTENSION.md) |
| 头一回见面那场领养、以后给它改名 | `ui/onboarding.py`；名字记在存档的 `pet.name`，办没办过记在 `pet.introduced` |
| 小窗要问「我在哪块屏幕上」 | `ui/screens.py` 的 `screen_of`；不要调 `widget.screen()`，原因见「画面跟着屏幕走」 |
| 加一种配饰（能戴在身上的） | `characters/accessories.py` 登记一条；用图元拼的（内置的十一件在 `characters/wardrobe_items.py`，资源包里写成 JSON）不用写画法，手写的画法放 `render/accessories.py`，见[扩展规范](EXTENSION.md) |
| 飘雪、蝴蝶、眼神 | `render/accessories.py`、`render/gaze.py` |
| 陪伴卡 | `ui/companion_card.py` |
| 让它连上你正在用的东西（在听什么、天气、日历） | `plugins/`：`base.py` 是接口、`host.py` 是宿主，见[扩展规范](EXTENSION.md)的「集成」一节 |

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
        unlocks["behavior/unlocks.py<br/>配饰怎么到手"]
        story["behavior/story.py<br/>剧情"]
        signals["behavior/signals.py<br/>主人在不在"]
        world[("behavior/signals.py<br/>外面现在怎么样")]
        festivals["behavior/festivals.py<br/>节日表"]
        sim --> chars
        sim --> lines
        sim --> memory
        sim --> unlocks
        sim --> story
        signals -- "apply_context" --> sim
    end

    subgraph body["身体（Qt）"]
        win["ui/pet_window.py<br/>PetWindow"]
        sprites["render/<br/>绘制与精灵图"]
        menu["ui/menu.py<br/>ui/chat_panel.py"]
        upkeep["ui/upkeep.py<br/>每秒与每 20 秒的维护"]
        card["ui/companion_card.py<br/>陪伴卡"]
        wardrobe["ui/wardrobe.py<br/>衣柜（给它打扮）"]
        adopt["ui/onboarding.py<br/>领养、改名的小窗"]
        win --> sprites
        win --> menu
        win --> upkeep
    end

    chars --> sprites
    app --> wardrobe
    app --> adopt
    wardrobe -- "wear / take_off / outfit / owned_accessories" --> sim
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
    plugins["plugins/<br/>集成：把外面的事递给桌宠"]
    app --> plugins
    upkeep -- "每一拍先落地" --> plugins
    plugins -- "fact" --> world
    world -- "问一句外面现在怎么样" --> sim
    bus -- "pet.*" --> plugins
    plugins -- "plugin.<id>.<kind>" --> bus
```

## 一拍是怎么走的

窗口里有一个定时器，醒着每 70 毫秒、睡着每 150 毫秒触发一次 `tick`：

1. `PetWindow.tick()` 拿到当前时间和**桌宠脚下那块屏**的可用范围（多显示器时跟着它走）。
2. 调 `sim.step(now, bounds, idle_fn)`。sim 推进状态机（散步、发呆、睡觉、下落、跳舞、
   被摸着打呼噜、出场和谢幕）、物理和粒子，每秒顺手记一笔陪伴的时间。它想说话就叫
   `sink.say(text)`，想叫出声就叫 `sink.call()`，呼噜声的轻重走 `sink.purr(level)`。
3. 窗口把定时器间隔对齐到 `sim.anim_ms`，把窗口挪到 sim 指定的脚底位置，算出这一拍
   画面上该有什么（发呆小动作、眼神、节日装扮和主人挑的配饰），然后重画。
4. `ui/upkeep.py` 挂在每一拍上，按自己的节拍做事：先把集成递来的东西落地（外面
   现在怎么样、此刻发生了什么，见[扩展规范](EXTENSION.md)的「集成」一节）；
   每秒拿一次空闲秒数交给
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
│   ├── privacy.py         隐私中心：它知道我什么，想看就导出、想删就删
│   └── logging_setup.py   日志文件、未捕获异常
├── behavior/              行为，不需要窗口
│   ├── sim.py             PetSim：状态机 + 物理 + 作息 + 出场谢幕
│   ├── lines.py           台词来源与热加载、按时段挑台词、共用的兜底台词
│   ├── bond.py            羁绊：点数、六个阶段、对你的称呼
│   ├── mood.py            心情：六种，影响说话、走路快慢和给 AI 的提示词
│   ├── stats.py           陪伴统计：按天记陪伴的时间和互动的次数
│   ├── story.py           剧情：什么时候放、放哪一段、进度
│   ├── festivals.py       节日表：按日期查配饰、效果、台词
│   ├── unlocks.py         配饰怎么到手：条件判定的纯函数，和跟着存档走的「到过手」那一小段
│   ├── signals.py         主人在不在：只凭空闲秒数分四种情形；还有「外面现在怎么样」的小本子
│   ├── respond.py         回应策略：这一刻能不能说话，只在这里答
│   ├── album.py           回忆相册：把存档里已有的共同经历摆上同一条时间线（自己只记删掉的条目和里程碑的快照）
│   ├── achievements.py    小徽章：只用已经记下的相处数据判，到手的记进存档；不提示进度
│   ├── report.py          每周小报：上一周你们处得怎么样，这一周出不出
│   ├── portrait.py        「它眼里的你」：从陪伴统计和羁绊记号现算一张画像（不落盘、不新采集）
│   ├── idle_actions.py    发呆时的小动作（只换画面，不改行为）
│   └── particles.py       爱心粒子
├── characters/            角色。一个角色一个文件；accessories.py 是配饰登记表（纯数据）
│   └── wardrobe_items.py  平时能挑的那十一件配饰：拿图元拼出来的，每一件是一张清单
├── render/                绘制小工具、姿态表、精灵图缓存、气泡；template.py 是资源包用的通用造型模板
│   ├── accessories.py     配饰和环境小物的画法：圣诞帽、红围巾、头顶的小灯笼、飘雪、小蝴蝶
│   ├── pieces.py          照着图元清单画配饰（内置的十一件和资源包里声明的配饰都走这条路）
│   ├── compose.py         把影子、角色、道具、配饰合成一帧
│   ├── dream.py           梦境泡泡：睡着时头顶偶尔冒出今天一起做过的一件小事
│   ├── gaze.py            眼神跟随：把眼珠的偏移收成格子
│   └── motion.py          界面动效的时长和曲线（系统要减弱动态效果时收敛）
├── audio/                 叫声和呼噜声：合成配方、查找顺序、播放
├── ai/                    OpenAI 兼容客户端、对话、每日台词
├── platform/              平台差异层：一个门面 + 三个后端
├── plugins/               集成：随程序带来的小模块，把外面的事递给桌宠。只有内置的
│   ├── base.py            接口：一条集成能要的能力（权限）、状态，和往里递的事实、时刻
│   ├── host.py            宿主：一条集成一条线程，递来的东西在界面线程上落地
│   └── builtin.py         内置名单（写死的；现在一个都还没有）
├── state/                 存档
│   ├── store.py           pet.json 的读写（写入是原子的）；app 字段记上次跑的版本
│   ├── sync.py            网盘文件夹同步：把存档镜像到你选的文件夹，谁新用谁，旧的留底
│   └── backup.py          备份与迁移：带密码的备份文件、大版本升级前的自动备份、导入排队
├── ui/                    窗口、菜单、输入框、设置窗口、托盘、陪伴卡、衣柜、字体、低频维护
│   ├── onboarding.py      领养：头一回打开时的那场小仪式，和以后给它改名
│   ├── integrations.py    设置窗口「集成」页里的零件：每条内置集成一块，下面是它问你什么
│   └── home.py            小窝：屏幕角上的垫子、食盆和玩具，垫在别的窗口底下
└── resources/
    ├── i18n/              界面文案（zh.json、en.json）
    ├── lines/             各角色的台词方案，和所有角色共用的 shared.json
    ├── stories/           剧情章节
    ├── festivals.json     内置节日表
    ├── packs/             随程序发布的内置资源包（小狐狸「茸茸」）
    └── sounds/            随程序发布的叫声录音
```

依赖只能朝里：`ui` 依赖 `behavior`，`behavior` 依赖 `characters` 和 `core`；
反过来不行。`core` 连 PySide6 都不导入。剧情、节日表、共用的兜底台词都是数据，
放在 `resources/` 里，读的时候永不抛异常：读不到就当没有，不影响启动。
配饰登记表 `characters/accessories.py` 自己也是纯数据，可它所在的 `deskling.characters`
包一导入就把角色的绘制代码、连着 PySide6 一起带进来，所以 `behavior/` 不在模块顶层
导入它，只在函数里按需看它加载了没有（`festivals.drawable`）；隐私中心导出数据那条路
不开窗口也能走通。

## 几个关键设计

### 行为和表现分开

`PetSim` 里没有一行 Qt。所有要当前时间的方法都由调用方把 `now` 传进来，时钟和随机种子
都能替换。这样行为可以脱离窗口、脱离真实时间来测：`tests/test_sim.py` 的几十个用例
不到一秒跑完，`scripts/behavior_trace.py` 能把九个场景、三万多拍逐拍录下来比对。

### 谁能打断谁（行为的优先级）

行为的发起是事件驱动的，interrupt 的优先级总览在这里（高到低）：

1. **暂停**——主循环都不该跑，推一拍也不动。
2. **剧情**——在放剧情时，互动指令先排队；剧情走完把原来要做的事还回来。
3. **被拎起来 / 被摔下**——物理层的变化，压过一切日常行为。
4. **主人的指令**——过来、跳舞、睡觉、变身；互动永远优先，深呼吸也会被摸头打断。
5. **专注模式**——你全屏干活时它自己走到屏幕下角看书，只占着「发呆/散步」这两个
   空闲状态：睡着的照样睡，被摸的照样被摸。
6. **节日的小动作**——过节这天发呆时多出来的一档（劳动节躺平、儿童节吹泡泡），
   进发呆小动作的池子一起抽，不另立状态。
7. **发呆小动作**——伸懒腰、理毛、追蝴蝶，`behavior/idle_actions.py` 的调度器管；
   动作只在发呆时段替换画面，发呆一结束立刻交还，状态机不知道它存在。
8. **基础状态机**——散步、发呆、睡觉、下落。散步途中随机停下时，按
   `PetSim._PAUSE_BEHAVIORS` 这张优先级表从上往下问：小憩（冷却过了才轮到）、
   跟着音乐晃（音乐放着才轮到），谁都摇头就原地发呆。加新的停步行为就是往表里
   添一行，骰子的消费顺序跟着表序走，轨迹逐拍可比。

陪着的画面层（爱心、泡泡、白汽、彩纸）不是行为，不占优先级：它们只管在对应的事件
发生时冒出来、自己散掉。

### 角色就是一个文件

`characters/cat.py` 里放着配色、绘制函数、给 AI 用的口癖和人设，台词则按语言放在
`resources/lines/<角色id>.json` 的方案里，注册时读进来；最后一行
`register(Character(...))` 把它登记进注册表。菜单、精灵图、AI 提示词、
每日台词都是从注册表里读的，所以加一只宠物不用改别的地方。
详细步骤见 [扩展规范](EXTENSION.md)。

### sink 和事件总线

sim 对外有两个出口，用途不同：

- **sink**（就是窗口）：sim 说话、叫出声、让配角上下场，必须立刻有人响应，这是一对一的
  调用。`say`、`call` 是必须有的；`purr`、`npc_enter`、`npc_say`、`npc_exit` 是可选的，
  sim 调之前先看有没有——所以一个只会 `say` 和 `call` 的录音器照样能当 sink。
- **事件总线**：`pet.state_changed`、`pet.patted`、`pet.landed`、`pet.owner_back`、
  `pet.bond_level_up` 这些事广播出去，sim 不关心谁在听。订阅者抛异常会被隔离，
  不会影响主循环。现在在听的有：托盘图标听 `pet.state_changed`（切换睁眼和闭眼的图标）、
  换角色和换形态两个事件（换头像）、`pet.focus_changed`（头像上的专注角标）、
  `pet.pomodoro`（菜单里番茄钟那一行的文字）；`app.py` 听 `pet.owner_back` 和
  `pet.entered`，据此看看有没有「你回来」「刚走进来」时刻该放的剧情，头一回见面（还没有
  存档）也是在这一刻开领养的小窗；窗口听
  `pet.choices`（摆出选项药丸）、`pet.story_ended` / `pet.story_cancelled`（收配角）、
  `pet.item_given`（把福字贴贴到屏幕角上）。
  完整的事件表见[扩展规范](EXTENSION.md)。集成的线程也会往总线上放事件
  （`plugin.<id>.<kind>`，「你刚提交了一次」这种时刻），那是在界面线程上发的，见下面。

### 它记得的东西

除了角色和领养时间，sim 身上还挂着几个小本子。都不需要窗口，都能从存档恢复，
存了什么、怎么清掉见[隐私说明](PRIVACY.md)：

| 本子 | 在哪 | 记什么 | 谁往上写 |
|---|---|---|---|
| 羁绊 | `behavior/bond.py` | 累计点数、今天各项互动已经得了多少、有过哪几个「第一次」 | 陪着的时间（每秒一记）、摸头、聊完一轮、几个里程碑 |
| 心情 | `behavior/mood.py` | 现在是什么心情、到几点 | 摸头、摔到地上、你回来、追蝴蝶、深夜 |
| 陪伴统计 | `behavior/stats.py` | 每天陪了几秒、摸了几下、聊了几轮、做完几个番茄钟；哪几年弹过元旦卡 | 同上；番茄钟做完 |
| 剧情 | `behavior/story.py` | 看过哪些片段和看的时间、里程碑、你选过哪个选项、它送过你什么 | 一段放完或被跳过；你在选项里点了一个 |
| 说过的台词 | `behavior/respond.py` | 今天是哪天、今天它主动说过哪些句子 | 每一句主动说的话（同句一天一次） |
| 记忆 | `behavior/memory.py` | 你说过的称呼、喜好、要做的事，什么时候记的、上次什么时候提起 | 你在对话里说了一句套得上固定句式的话 |
| 春节的小东西 | `behavior/festivals.py` | 攒到的年货、拆到的红包、哪几天拜过年；陪它过过哪几个节 | 过节时摸它、跨年那一刻；应用开着、节日在档的那一天（每 20 秒看一眼） |
| 打扮 | `behavior/sim.py`（`outfit`） | 主人在衣柜里给它挑的配饰：哪个位置戴哪一件 | 衣柜里点一下 |
| 到过手的配饰 | `behavior/unlocks.py`（`Wardrobe`） | 哪几件配饰到过手、可此刻从相处记录里推不出来的 | 升级、头一回做成一件事、陪它过节的那一刻 |
| 回忆相册 | `behavior/album.py` | 你在相册里删掉的条目；领养、第一次、过过的节这三个只增不减的里程碑的样子。其余条目不另存，打开时从上面的本子现聚合 | 相册里点「删掉」；头一回把某块里程碑摆上时间线（把它的样子固化下来） |
| 小徽章 | `behavior/achievements.py` | 哪几枚到了手、各是哪天到的手。判定只用上面几个本子里已经记下的数据，不另记一套 | 隔一会儿看一眼够不够格（每 30 秒，闲时判定）；到手那一刻 |
| （画像） | `behavior/portrait.py` | 什么都不存。「它眼里的你」打开时从陪伴统计和羁绊的升级日子现算，关上就没有 | —— |

几条共同的规矩：

- **输入只有这几样**：空闲检测给的一个秒数、它自己收到的点击和对话、当前时间，
  外加两个「是 / 否」——屏幕锁没锁、鼠标在哪（只用来算眼珠偏多少和迎接时走到哪，
  用完就扔）。没有别的采集。
- **没有一样会因为它「被冷落」而变坏。** 羁绊只涨不掉；心情几分钟到十几分钟就过去，
  委屈不写进存档；陪伴统计只是记账，不做排名，也不拿来做比较；番茄钟中途停掉
  没有任何惩罚；到手的配饰只多不少。
- **影响的是分寸，不是生死。** 这些只改变它怎么称呼你、说什么、走多快、什么时候
  讲故事。心情和你让它记住的事会带进给 AI 的提示词，但那是程序自己拼的一段处境，
  不是聊天记录。
- 升级时的话和爱心要等它闲下来才出来（不打断正在说的话）。

**外面的事不算它记得的东西。** 集成递来的「外面现在怎么样」（在放音乐、外面在下雨）
放在 `PetSim.world`（`behavior/signals.py` 的 `WorldSignals`）里：只在内存里，不进存档，
不导出，每条都有谁放的、什么时候放的，放的人一收工就全收走。sim 只管问一句
`world.get("music.playing")`（放音乐时发呆跟着点头）、`world.get("weather.condition")`
（下雪天喘气冒白汽）、`world.get("calendar.busy")`（在开会），不认识任何一条集成。
全屏应用不是集成递的：`ui/fullscreen_watch.py` 的后台线程隔着几秒问一次平台层
（`platform.fullscreen_app`），窗口每拍把答案递给 `sim.set_fullscreen()`。两样合起来
是 `respond.py` 的会议免打扰（`policy.set_meeting`）：在开会、或者全屏放映时，
event、auto、react 三类台词和叫声都压住，你主动找它和番茄钟照旧。

### 什么时候说话，由谁定

台词从哪来（`lines.py`）和这句话此刻能不能说（`respond.py`）是两件事。sim 里每一句话
都带着一个类别去问 `respond.py`，类别不同，分寸不同：

| 类别 | 哪些话 | 分寸 |
|---|---|---|
| `user` | 你找它：AI 的回答、菜单里的「说句话」 | 永远允许 |
| `react` | 摸头、过来、被摸醒、落地、喂它年夜饭 | 不占额度；免打扰时段里安静 |
| `event` | 剧情、回来问候、升级、节日话、月纪念日那句 | 不占额度；免打扰和专注时不说 |
| `timer` | 番茄钟到点 | 一定冒泡提醒，免打扰时段也一样（是你自己定的） |
| `auto` | 它自己想说的：小憩、睡醒、劝你早点睡、提起你说过的事、专注结束的问候 | 滚动一小时内有上限、同句一天一次；免打扰时段零输出；过了就寝时间、专注时不说 |

专注模式（`signals.py` 判出「连续工作」，或者你在菜单里手动打开，或者番茄钟正在计专注）
和深夜作息（工作日、周末两套就寝时间）也归这里管。`respond.py` 是纯逻辑，时间和配置
都由调用方给，`tests/test_respond.py` 脱离窗口测它。

### 节日

节日表是数据（`resources/festivals.json`，主目录放一份同名的可以覆盖），
`behavior/festivals.py` 负责按日期查。三处在用它：`app.py` 启动时问「今天有节吗」，
有就把见面话换成节日那句；窗口每 30 秒重新对一遍今天该戴什么、该摆什么；sim 在你
摸它、发呆、过节的那一刻问它——摸头时顺手拆红包、置办年货，年味期发呆多一个扫尘的
小动作（劳动节那几天换成躺平），跨年说一句、初一到初七每天拜年、初五蹦两下。
劳动节的奖章和心意卡由 `app.py` 挑不打扰的时候发（奖章记进存档，一生一枚；
卡片是 `behavior/cards.py` 写好的另一张，母亲节那张带一句替你起草的话，
卡上有「复制草稿」按钮，复制走就能发给在意的人）。圆周率日它会背圆周率，背完
打个盹；525「我爱我」它说三句闲话然后闭眼做一分钟深呼吸（方形呼吸的节拍，
`render/poses.py` 的 `breathe` 帧一帧一秒，sim 把动画帧间隔收敛到一秒）——摸它
一下就停，不接着做完。520 的见面话按羁绊级挑（`stage_lines`，处到哪一步说几分），
`app.py` 走到屏幕上时把自己的级数递给节日引擎。右键菜单的「喂它吃年夜饭」
「它的小口袋」也从这里取。设置的「节日彩蛋」关掉，以上全部返回「什么都没有」。
身上这一身是两样合起来的：节日要它戴的（`accessories(now)`）加上主人在衣柜里挑的
（`PetSim.outfit`），由配饰登记表的 `dress()` 合成，挤在同一个位置时节日优先。
主人自己挑的不受「节日彩蛋」开关影响。
配饰不是一上来都能挑：每一件写着一个条件（一直都有、熟到某一级、头一回做成一件事、
陪它过过某个节），`behavior/unlocks.py` 负责判定。sim 在升级、记下「第一次」、记下
「过过节」之后顺手看一眼有没有新到手的，记进 `Wardrobe`；`PetSim.wear()` 挑一件没到手的
会直接拒绝。条件只往上走：到手了就是有了，不看连续天数，没有倒计时。
内置表里春节那几天的日期是按 2027 年写的，换年要改日期。

### 月纪念日

`behavior/anniversary.py` 管一件小事：领养日起每个月的同一天，它说一句「今天满几个月了」
再冒几颗爱心，仪式到此为止。领养在 31 号的，没有 31 号的月份落在该月最后一天；
错过了不补——当天没开着、或者免打扰和专注里说不成，这个月就跳过，办到第几个月记在
存档的 `stats.celebrated_months` 里（只增不减）。有两处在问：`app.py` 走到屏幕上时
（节日优先，没节才问它），以及 sim 在每秒的那一拍里顺手探看（说不成不算办过）。
它不受「节日彩蛋」开关管，但同样守 `respond` 的分寸。

第一百天单独有一条剧情线：第 6 章「一百天」（`resources/stories/ch6.json`），
条件是相处满一百天、且第 5 章已看完，按领养日触发——满得早的老用户升级后第一次
排片就放。第一段它把手记交给你（纪念物，进收藏册），隔一天第二段带回一枚常驻徽章，
进衣柜可以佩戴。徽章的解锁条件是第四样：「看过某一段剧情」（登记表 `Unlock` 的
`story` 字段，值是剧情片段的 id）；剧情进度被清掉也不影响——到过手的还在衣柜里。

### 配置和设置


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

打包版还认便携模式：可执行文件旁边有一个 `PORTABLE.txt`（名字只有 `core/paths.py` 的
`PORTABLE_FILE` 这一个来源，打包脚本从这里取），主目录就是可执行文件旁边的 `data/`，
排在 `DESKLING_HOME` 之后、系统默认位置之前。`data/` 写不进去就退回默认位置，
程序照常启动。源码运行时不认这个文件（那时 `sys.executable` 是 Python 解释器）。
配置本身还能从设置窗口导出、导入（`core/config.py` 的 `export_settings` / `plan_import`），
和隐私中心的导出是两回事：这里只有设置，隐私中心那份带着存档和对话。

存档还能镜像到一个网盘文件夹（`state/sync.py`，`StateSync`，设置里默认关着）：每次存档
往用户选的文件夹写一份，下次启动先跟那边对账——比的是存档里自己盖的时间章，谁新用谁，
两边都动过就取新的、旧的留在主目录。它只碰那一个文件夹，自己不联网。

### 平台层

应用代码里判断操作系统的地方只有 `core/paths.py` 的 `system()` 一处，其余全走二十一个门面函数：
`idle_seconds()`、`screen_locked()`、`screen_off()`、`pet_window_flags()`、`tune_window()`、
`play_file()`、`play_file_looping()`、`stop_audio()`、`audio_loops_natively()`、
`ui_font_family()`、`open_file()`、`autostart_supported()`、`autostart_enabled()`、
`set_autostart()`、`reduce_motion_enabled()`、`preferred_language()`、`hotkey_supported()`、
`hotkey_register()`、`hotkey_unregister()`、`home_window_flags()`、`sink_window()`。每个做什么、
做不到时返回什么，见[扩展规范](EXTENSION.md)的「适配新系统」。
门面保证永不抛异常，后端拿不到结果就返回「主人在场」「屏幕没锁、亮着」这样的安全值。
某个平台做不了某件事，应该退化成功能缺失，而不是崩溃。
`tests/test_platform.py` 里有测试守着两件事：别处不许再出现 `sys.platform`；
每个后端都得把这二十一个函数备齐。

### 小窝

`ui/home.py` 是一个独立的小窗：屏幕角上的一块垫子、食盆和玩具。它垫在别的窗口底下
（`platform.sink_window()`），不挡手头的活；你把桌宠藏进托盘，它也跟着收。
有没有小窝、放哪块屏哪个角是配置（`home` 段）；垫子此刻摆在哪儿只在内存里，
窗口层每一拍用 `PetSim.set_home()` 报给行为层。它自己要睡的时候
（`PetSim._turn_in`）要是小窝就在脚下这块屏上，先走回去，到了垫子上再躺下。
没有小窝、专注里、小窝在别的屏上，都是原地睡：没有小窝时行为和以前逐拍一样，
`make trace` 比过。

### 画面跟着屏幕走

精灵图按屏幕的缩放比例渲染（`devicePixelRatio`），每个比例各有一份缓存；
活动的范围取桌宠脚下那一块屏的可用区域，换了分辨率、拔了显示器，它会被挪回
最近的屏幕里。戴在身上的配饰有十四件：圣诞帽、红围巾、头顶的小灯笼，和平时能挑的十一件
（眼镜、领结、发夹、墨镜、小花、皇冠、背包、贝雷帽、草帽、披风、常驻徽章）。有哪些、戴在哪个位置、
跟不跟着头动、每个角色怎么戴，都登记在 `characters/accessories.py`，`render/compose.py`
的 `draw_pet` 照它把几件一起画上（同一个位置只留层级高的），没登记头顶的角色由渲染时
量轮廓兜底。前三件的画法是手写的，在 `render/accessories.py`；后十一件是图元清单
（`characters/wardrobe_items.py`），由 `render/pieces.py` 照着画——资源包里声明的配饰
也走这条路。窗口顶上那片雪、蝴蝶这些「环境小物」在
`render/accessories.py`，和角色怎么画互不相干；右上角的灯笼、左上角的福字和配角蜗牛
是另外三个各管各的小窗口（`ui/decor_window.py`、`ui/npc_window.py`），都无边框、透明、
置顶、鼠标点不到。界面动效的时长和曲线集中在 `render/motion.py`，系统开了
「减弱动态效果」时只剩淡入淡出，灯笼不摆、光晕不呼吸，桌宠也不压扁、眼珠不跟、耳朵不动。
这个开关主窗口每 20 秒重新问一遍（`ui/upkeep.py` 的低频维护里），小窗口和设置窗口
每次用到时现问，所以运行中改了它不用重启。

收藏册、心意卡、衣柜、设置这些小窗要问「我在哪块屏幕上、能用多大」，一律走
`ui/screens.py` 的 `screen_of`：按窗口的位置去查，不调用 `widget.screen()`。
PySide6 6.10 里 `widget.screen()` 会顺手把屏幕的包装对象登记成这个窗口的「孩子」，
小窗带着引用环、要等循环回收才清掉这层登记，先后顺序一对不上，屏幕对象就被当成
小窗自己的内存一起释放，之后随便建个窗口都会段错误。`tests/test_screens.py` 守着这件事。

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
4. **剧情数据。** `make lint` 里会跑 `scripts/story_check.py`，把内置的剧情按严格模式
   过一遍。改了 `resources/stories/` 里的东西就跑一遍；想看一段放出来是什么样，
   用它的 `preview` 不开程序离屏放（见[写一段剧情](MAKE_STORY.md)）。

## 现在的局限

这些是已知的欠账：

- 用墙上时钟（`time.time()`）计时，系统休眠唤醒后时间会跳一下：按时刻算的倒计时
  （这一觉睡到几点、心情到几点）会一次性到期，没放完的剧情会先搁下。陪伴的记账不受
  影响，每拍最多补 5 秒。时针往回拨的时候，每小时的那几句额度和几个冷却会跟着挪。
- 主人状态里的「连续工作」是猜的：只凭最近一分钟里空闲秒数低于 5 秒的比例，
  最快也要攒够十来秒的样本才下结论。它不知道你在做什么，这是有意的。
- 记忆是拿固定句式去套的：换个说法就抓不到，抓到的「待办」也不会真的定时提醒，
  只是隔两天提一句。
- 番茄钟不存盘，重启程序就没有了。
- 内置节日表里，春节那几天的日期是按 2027 年写的。农历每年不一样，换年要改数据。
- 锁屏和息屏检测只在 macOS 上试过，而且只试到「锁着 / 黑着」这一头；
  「亮屏没锁时算没锁」那一头只有测试里的对照。Windows 和 Linux 的实现没有在真机上
  验证过，Linux 干脆读不到锁屏。
- macOS 上窗口透明的那一圈也会拦截点击。
- Windows 的实现（开机自启、呼噜声的循环播放、音量、全局快捷键、「减弱动态效果」）
  基本只过了 CI，没经过足够的真机检验。呼噜声的循环播放只在 macOS 上试过；音量在
  macOS 上试过，Linux 上只有 paplay、canberra-gtk-play、ffplay 这几个播放器吃这个参数；
  Linux 的几个播放器都没在真实桌面上验证过。
- 全局快捷键只在 macOS 上试过登记、冲突、注销和派发到回调，真实的按键没有按过；
  Linux 上不支持。
- 「减弱动态效果」在 macOS 上只读到过「关着」这一头；开着的那一头和运行中切换，
  只有替身的测试。Linux 没有这个开关，一律当没开。
- 读屏软件没有实测过。能保证的只有：托盘图标的提示文字是它的名字，托盘菜单里每一项
  都有文字（`tests/test_tray.py` 守着）；旁白和讲述人念出来是什么样、够不够用，还不知道。
- 资源包只能是纯数据，没有可执行的插件接口，也没有在线的包市场。集成（`plugins/`）
  也只认随程序带来的，现在一个都还没带；要不要开放第三方的，没有定。
- 集成只在 macOS 上跑过测试，线程、锁屏攒下的东西怎么落地，别的系统上没试过。
