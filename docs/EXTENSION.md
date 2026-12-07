# 扩展规范

这份文档回答一个问题：想让这只桌宠多一点什么，该从哪里下手。

| 想扩展什么 | 在哪里做 |
|---|---|
| 加一只宠物 | `characters/` 下新增一个文件 |
| 给宠物加形态（配色、装饰） | 角色文件里的 `variants` |
| 做一个别人下载就能用的角色包 | 主目录 `packs/`，见下面的「资源包」一节 |
| 加动画、表情 | `render/poses.py` + 角色的绘制函数 |
| 改台词、加台词、让台词分时段说 | 角色文件，或主目录的 `lines/<角色id>.txt`，见「台词」一节 |
| 写一段剧情 | `resources/stories/*.json`，见「剧情」一节 |
| 加一个节日、改节日的日子 | 主目录的 `festivals.json`，见「节日」一节 |
| 加一种节日配饰或环境效果 | `render/accessories.py` + `behavior/festivals.py` 里的名单 |
| 叫声 | `audio/synth.py` 里的合成配方，或者一个 wav |
| AI 的人设、口癖 | 角色文件里的 `persona`、`catchphrase` |
| 换模型服务商 | 设置窗口的「AI 对话」，或 `config.json` 的 `ai` 段 |
| 加一种界面语言 | `core/i18n.py`，或插件里调 `register_language` |
| 监听它的一举一动 | `core/events.py` 事件总线 |
| 加配置项 | `core/config.py`，再到设置窗口里加上 |
| 适配新系统 | `platform/` |

不写代码的扩展走资源包（下一节）；可执行的插件接口还没有，也没有稳定的约定。
想往这个方向做，先开个 issue 聊。

仓库里的 `examples/characters/mochi.py` 是一个完整的最小示例（一只叫「团子」的新宠物），
`tests/test_examples.py` 保证它一直能跑。下面讲怎么写这样一个文件。

## 加一只宠物

一个角色 = 一个文件，里面放着配色、怎么画、说什么话、是什么性格。三步：

1. 新建 `src/deskling/characters/<id>.py`。
2. 照着下面的结构写。
3. 在 `src/deskling/characters/__init__.py` 里 import 它。

然后 `make preview` 在对照图里能看到它，`make test` 会检查它合不合法。

两处跟角色相关的登记也要顺手做：

- 默认角色是 `characters/base.py` 里的 `DEFAULT_CHARACTER_ID`（现在是鸭鸭）。
  想让新来的用户第一次领养的是别的角色，改这里。
- 托盘头像取的是造型画布上「脸」的那一块，每个角色的裁剪范围登记在
  `ui/tray.py` 的 `_HEAD_RECTS` 里。新角色记得去填一个，不然托盘会用
  画布上方居中的一块兜底。
- 想让它在节日戴上帽子，给角色填 `hat_anchor`：站立时头顶的位置（画面坐标）。
  不填就不戴——帽子不会画到半空里去。`make preview` 的对照图末尾有每个角色
  戴帽子的那一行，照着调最省事。

```python
from deskling.characters.base import Character, Lines, Variant, register
from deskling.render.parts import blush, eye
from deskling.render.primitives import outline_ell

PAL = {
    "out": (150, 122, 104),  # 描边
    "body_top": (255, 255, 255),  # 身体渐变的上半
    "body_bot": (246, 232, 214),  # 身体渐变的下半
    "blush": (255, 150, 170),  # 腮红
    "eye": (58, 50, 70),  # 眼睛。eye() 和 blush() 会用到这两个键
}


def draw(p, o, variant):
    """画一帧。p 是 QPainter，o 是姿态参数，variant 是形态 id。"""
    outline_ell(p, 62, 70, 36, 27, PAL["body_top"], PAL["body_bot"], PAL["out"])
    eye(p, 65, 68, o["eye"], PAL)
    eye(p, 82, 68, o["eye"], PAL)
    blush(p, 58, 75, PAL)


register(
    Character(
        id="mochi",  # 小写字母开头，只用小写字母、数字、下划线，最多 32 个字符；
        # 存档、台词文件、叫声文件都用它
        name="团子",  # 菜单里显示的名字（默认名，中文）
        names={"en": "Mochi"},  # 可选：其它语言的显示名，缺的语言回退 name
        emoji="🍡",
        variants=(Variant("m", "白团子", PAL, {"en": "White Mochi"}),),
        draw=draw,
        hat_anchor=(88.0, 15.0),  # 可选：节日帽子戴在哪。不填就不戴
        lines=Lines(
            idle=("啾~", "软软的"),  # 平时闲逛
            land=("啾！",),  # 落地
            sleep=("Zzz…",),  # 入睡
            wake=("啾？",),  # 睡醒
            owner_back=("你回来啦！",),  # 主人回来
            greeting="啾~ 团子来啦",  # 启动见面
            bye=("下次见~",),  # 可选：退出前的道别。不填用所有角色共用的那句
            # 还有可选的 come / morph / morph_variant（过来、变身、换形态的回应），
            # 不填就变身的那些时刻不说话。
            # 分时段的 timed、分心情的 mood 也能写在这里（{标签: (台词, ...)}），
            # 更常见的做法是写进台词方案 JSON，见下面的「台词」一节
        ),
        catchphrase="啾",  # 口癖，每日台词生成时用
        persona="一只软乎乎的糯米团子。",  # 一句话人设，给 AI 的提示词用
    )
)
```

### 绘制函数要知道的事

- **画布是 162 × 122 的逻辑坐标，但你按画面坐标画**：地面在 `y = 100`（`layout.GROUND`），
  水平中心在 `x = 62`。渲染层会把整幅画平移进画布中央（`layout.ART_DX / ART_DY`），
  所以四周留白不用你管——旋转、跳跃、甩尾巴的余量画出去也没关系，只要别太离谱
  （画布在画面坐标外四周各留了约 2.5px）。朝向画成朝右，朝左的帧由精灵图缓存自动镜像。
- **阴影、旋转、上下起伏、呼吸缩放不用你画**，`render/compose.py` 会统一处理。
- **`o` 是姿态参数**，字段含义见 `render/poses.py`。你必须照顾到的是：
  - `o["lying"]`：趴着睡。画一个压扁的造型。
  - `o["eye"]`：`open` / `closed` / `happy` / `wide`。
  - `o["mouth"]`：`n` / `o` / `smile`。
  - `o["lstyle"]`：腿型 `stand` / `walk` / `dangle` / `splay` / `kick`，配合 `o["ph"]`（步行相位）。
  - `o.get("gaze")`：可选，`(dx, dy)`，发呆时眼珠朝鼠标偏过去的一点偏移量。姿态表里没有这个键，
    只有按需渲染的「眼神帧」才带。把它原样传给 `parts.eye(..., gaze=...)` 就有眼神跟随；
    不传就和从前画的一模一样。
- 现在的状态一共十一个：`idle`、`blink`、`walk`、`sleep`、`held`、`fall`、`dance`、`purr`
  （被摸着打呼噜）、`stretch` / `groom` / `chase`（发呆时的小动作，只是画面，不是行为状态）。
- 所有状态、所有形态的帧都会在启动时渲染一遍，**任何一帧抛异常，程序都起不来**。
  写完一定跑 `make preview`。节日配饰帧和眼神帧不在这批里：它们用到才渲染，对照图末尾
  各有一段。
- 公共部件在 `render/parts.py`（眼睛、腮红、四肢、蝴蝶结、项圈、睫毛），
  基础图形在 `render/primitives.py`（画笔、渐变、椭圆、贴纸块）。

### 登记时会检查什么

`register()` 发现下面的情况会直接报错，省得带着问题启动：

- `id` 不是小写字母开头，或者混进了别的字符，或者超过 32 个字符。
- 一个形态都没有；形态 id 不是小写字母或数字、超过 16 个字符，或者重复；形态没有名字。
- `idle` / `land` / `sleep` / `wake` / `owner_back` 任何一栏台词是空的，`greeting` 是空白。
- 角色没有名字。

菜单、精灵图、AI 提示词、每日台词都从注册表里读，所以加完角色不需要改别的地方。

## 加形态

在角色的 `variants` 里多放一个 `Variant(id, name, palette, names)`。

- `id` 存在存档里，所以要短、要稳定：`"m"`、`"f"`，或者 `"black"`、`"baby"`。
- `name` 会显示在菜单里，也是它在 AI 对话里的自称。`names` 可选，
  填各语言的显示名（如 `{"en": "Black"}`），缺的语言回退 `name`。
- 右键菜单「性别」子菜单按 `variants` 的顺序列出。

造型上有区别（比如戴不戴项圈）可以照猫猫的做法：在角色文件里放一个
`_DECOR = {"m": ("collar",), "f": ("ear_bow", "lashes")}`，绘制时按形态查。

## 加一种动画或表情

1. 在 `render/poses.py` 的 `STATES` 里加状态名，在 `build_poses()` 里加分支，
   返回这个状态的每一帧参数。
2. 如果用到新的腿型（`lstyle`），到每个角色的腿部函数里处理它。别忘了 `examples/` 里的示例角色。
3. 如果它是一个新的行为状态（会走路、会自己结束），还要在 `behavior/sim.py` 的状态机里加上；
   只是表情的话不用。

`make preview` 出来的对照图是检查动画帧最直接的方式。

发呆时的小动作（伸懒腰、理毛、追蝴蝶）走的是另一条路：`behavior/idle_actions.py`
决定「这一次发呆换成哪个小动作的画面」，状态机完全不变，发呆一结束画面就交还给原来的帧。
想加一个这样的动作：在 `render/poses.py` 的 `STATES` 里加状态并画好帧，再把名字加进
`idle_actions.py` 的 `IDLE_ACTIONS`。它不该改行为轨迹，加完跑一遍 `make trace` 对比确认。
小蝴蝶、飘雪、圣诞帽这些「环境小物」在 `render/accessories.py`。

发呆时的眼神跟随在 `render/gaze.py`：眼珠的偏移收成 3×3 个格子，中间那格就是原来的帧，
所以发呆的每一帧只多出 8 个方向的版本，用到才渲染；缓存满 64 张就整个清掉重来。

## 资源包

资源包是给普通用户的扩展方式：一个文件夹，里面只有 JSON 和 wav，**没有任何代码**。
把包放进主目录的 `packs/` 文件夹，到设置的「资源包」页里打开开关，立刻生效；
关掉开关就完全卸下，不留痕迹。

这是隐私红线上的决定：包不会联网、不会执行任何东西。加载器只做 `json.load` 和
文件查找，坏一个包只会在日志和 `deskling --check` 里留一行说明，绝不影响桌宠本身。

### 包长什么样

```
packs/<包id>/
├── pack.json                 # 必需。包的名字和身份
├── variants/<角色id>.json     # 可选。给已有角色加配色形态
├── lines/<角色id>.json        # 可选。覆盖已有角色的台词
├── sounds/<角色id>.wav        # 可选。换叫声录音
├── voices/<角色id>.json       # 可选。换合成叫声的配方
└── characters/<角色id>.json   # 可选。用通用造型模板声明一只新角色
```

`pack.json`：

| 字段 | 必填 | 说明 |
|---|---|---|
| `schema_version` | 否 | 目前只认 `1`。更大的版本号整包跳过并提示升级 Deskling |
| `id` | 是 | 包的 id：小写字母开头，只用小写字母、数字、下划线。**必须和目录名一致** |
| `name` | 是 | 显示名（中文） |
| `names` | 否 | 各语言显示名，如 `{"en": "Cat Fashion"}`，缺的语言回退 `name` |
| `description` | 否 | 设置列表里的一行说明 |
| `emoji` | 否 | 设置列表行首的图标，缺省 🧩 |
| `_` 开头的键 | — | 注释，随便写 |

只有 `config.json` 里 `packs.enabled` 列出的包才会加载（设置里的开关就是在改这个
列表）——「放进文件夹就悄悄生效」不是这个项目的做法。同一个目标被多个包认领时
**按包 id 字典序先到先得**（台词和叫声例外：后装载的覆盖先装载的）；包的形态 id
和已有形态撞名会被拒掉——谁也不能悄悄改掉别人定义好的样子。

### 给已有角色加配色形态

`variants/<角色id>.json`——写一个或几个形态，配色只写要改的键，叠加在底形态上：

```json
{
  "_说明": "palette 只写要改的键；不认识的键会被忽略并记日志。decor 只能用角色已有的装饰名。",
  "variants": [
    {
      "id": "night",
      "name": "夜行猫",
      "names": {"en": "Night"},
      "base": "m",
      "palette": {
        "out": [24, 24, 34], "body_top": [70, 74, 100], "body_bot": [46, 48, 72],
        "stripe": [56, 58, 86], "belly": [150, 152, 180], "pink": [255, 138, 164],
        "blush": [255, 150, 170], "eye": [235, 235, 245], "far": [60, 62, 90]
      },
      "decor": ["lashes"]
    }
  ]
}
```

- `id` 是形态 id（小写字母或数字，最多 16 个字符，存档里记的是它），不能和已有形态撞名。
- `base` 是底形态，缺省用第一个；没写的键全部继承它。
- `decor` 可选。猫猫有 `collar`（项圈）、`ear_bow`（耳根蝴蝶结）、`lashes`（睫毛）；
  鸭鸭有 `neck_bow`、`head_bow`、`lashes`。写角色没有的装饰名会被忽略并记日志。
- 目前支持这种玩法的是猫猫和鸭鸭；以后新内置角色会带上同样的口子。

### 覆盖台词

`lines/<角色id>.json` 的结构和内置台词方案完全一样（顶层按语言分段，见下文「台词」）。
包里写了哪份语言，取词就用哪份；没写的语言自动落回内置方案——只翻译了中文的包
不影响英文用户。切换界面语言立刻按新语言取词。

能覆盖的是闲逛、落地、入睡、睡醒、主人回来这些「事件栏」，加上分时段的 `timed`、
分心情的 `mood` 和退出道别的 `bye`，写法见下文「台词」。

### 换叫声

- `sounds/<角色id>.wav`：一段录音。查找顺序是你的录音 → 资源包的录音 →
  随程序发布的录音 → 合成。
- `voices/<角色id>.json`：合成配方，就是下文「叫声」一节关键帧的 JSON 写法：

```json
{
  "keys": [
    {"t": 0.00, "f0": 720, "amp": 0.05, "f1": 2400, "f2": 3100},
    {"t": 0.24, "f0": 610, "amp": 0.95, "f1": 1800, "f2": 1200},
    {"t": 0.90, "f0": 470, "amp": 0.00, "f1": 600,  "f2": 800}
  ],
  "tilt": 0.55, "breath": 0.10, "q": 7.0,
  "gains": [1.0, 0.75, 0.2],
  "syllables": [[0.02, 1.0]]
}
```

`keys` 也可以写成数组 `[t, f0, amp, f1, f2, f3]`。数值越界会被夹进安全范围。
改了配方把开关关掉再打开（或重启），缓存自动重建。

### 用模板捏一只新角色

`characters/<角色id>.json`——文件名就是角色 id。一份文件同时是角色声明和台词方案：

```json
{
  "name": "团子",
  "names": {"en": "Blob"},
  "emoji": "🍡",
  "catchphrase": "啾",
  "persona": "一只软乎乎的团子，说话简短，句尾常带「啾」。",
  "template": {
    "body":  {"rx": 36, "ry": 27, "cy": 70},
    "colors": {"out": [150,122,104], "body_top": [255,255,255], "body_bot": [246,232,214],
               "blush": [255,150,170], "eye": [58,50,70]},
    "eyes":  {"dx": 9, "dy": -2, "rx": 5.2, "ry": 6.6},
    "mouth": "omega",
    "blush": {"show": true, "dx": 18, "dy": 7},
    "belly": true,
    "feet":  true
  },
  "variants": [
    {"id": "m", "name": "白团子", "names": {"en": "White"}, "palette": {}},
    {"id": "f", "name": "粉团子", "names": {"en": "Pink"},
     "palette": {"body_top": [255,240,244], "body_bot": [250,214,224]},
     "decor": ["bow", "lashes"]}
  ],
  "lines": {
    "zh": {"greeting": "啾~ 团子来啦", "idle": ["啾~", "软软的"], "land": ["啾！"],
           "sleep": ["Zzz…"], "wake": ["啾？"], "owner_back": ["你回来啦！"]},
    "en": {"greeting": "Chu~ Blob is here", "idle": ["Chu~"], "land": ["Chu!"],
           "sleep": ["Zzz…"], "wake": ["Chu?"], "owner_back": ["You're back!"]}
  }
}
```

造型是「单团子」：一个软软的椭圆身体 + 一张脸。能调的参数：

| 键 | 范围（越界被夹取） | 默认 | 是什么 |
|---|---|---|---|
| `body.rx` / `body.ry` | 18–48 / 10–40 | 36 / 27 | 身体半宽 / 半高 |
| `body.cy` | 50–92 | 70 | 身体中心的高度（地面是 100） |
| `eyes.dx` / `eyes.dy` | 4–24 / −8–8 | 9 / −2 | 眼睛的间距 / 相对身体中心的高度 |
| `eyes.rx` / `eyes.ry` | 2–10 / 2–12 | 5.2 / 6.6 | 眼睛的大小 |
| `mouth` | `omega` / `dot` / `smile` | `omega` | 嘴型，写错了回退 omega |
| `blush.show` / `blush.dx` / `blush.dy` | 开关 / 8–32 / 0–15 | 开 / 18 / 7 | 腮红 |
| `belly` | 开关 | 开 | 肚皮浅色块 |
| `feet` | 开关 | 开 | 两只小脚 |
| `colors.*` | RGB 各 0–255 | 见默认配色 | 基础配色，可写的键是 `out`、`body_top`、`body_bot`、`blush`、`eye`、`belly`（肚皮，默认 `[255,251,244]`）、`foot`（脚，默认 `[236,218,198]`）。写别的键会被忽略并记一条说明 |

- `variants` 每项就是上文「加形态」的写法（`palette` 在这里从 `colors` 派生，
  装饰可选 `bow` 头顶蝴蝶结 / `lashes` / `collar`）；整个 `variants` 缺省时
  自动补一个和角色同名的形态。
- `lines` 必须有 `zh` 段（它就是角色自带的中文台词）；有 `en` 段英文就跟着生效。
  和事件栏并列的 `timed`、`mood`、`bye` 也认，写法同「台词」一节。
  台词的规矩见设计理念：一句不超过 14 个字，说具体的事，不催不怪不卖惨。
- 想让它有叫声，在包里加 `sounds/<角色id>.wav` 或 `voices/<角色id>.json`；
  什么都不放就是一只安静的团子。
- 模板角色的帽子落点和托盘头像的裁剪框按体型比例自动算，不用自己登记；
  节日一到它照样戴帽子。
- 角色上线后一切平权：右键菜单、托盘头像、AI 的人设、每日台词全套生效。
  关掉包它就离开，存档里留着它的名字，包回来它就回来。

### 隐私与边界

包是纯数据，加载器不执行任何代码。官方的在线包市场还没有做，也没有任何联网
下载逻辑；`schema_version` 字段是为它预留的版本判断。想讨论方向，开 issue。

包能改的只有上面四样。剧情、节日表、所有角色共用的兜底台词（`shared.json`）不随包走：
它们只从随程序发布的资源目录里读，节日表另外可以放主目录（见「节日」）。

## 台词

台词是内容，不写在代码里。每个角色的台词在
`src/deskling/resources/lines/<角色id>.json` 的语言方案里：一种语言一段，
按 `ui.language` 取词，缺的语言回退中文。切换语言立刻生效，它嘴里的下一句话
就是新语言的。

```json
{
  "zh": {
    "greeting": "嘎~ 鸭鸭游来啦",
    "idle": ["嘎~", "嘎嘎~"],
    "land": ["嘎！"], "sleep": ["Zzz…"], "wake": ["嘎？"], "owner_back": ["你回来啦！"],
    "come": ["这就来~"], "morph": ["嘎！变身鸭鸭~"], "morph_variant": ["变身完成~"],
    "bye": ["下次见鸭！"],
    "timed": {"morning": ["早安鸭！今天也亮堂"], "late_night": ["夜深了，我小声点鸭"]},
    "mood": {"happy": ["嘎嘎~开心到跺脚"], "sulking": ["嘎…屁股先着地啦"]}
  },
  "en": {
    "greeting": "Quack~ Duck is swimming in",
    "idle": ["Quack~"],
    "land": ["Quack!"], "sleep": ["Zzz…"], "wake": ["Quack?"], "owner_back": ["You're back!"],
    "come": ["Coming!"], "morph": ["Quack! Duck mode!"], "morph_variant": ["Morph complete~"],
    "bye": ["See you, quack!"],
    "timed": {"morning": ["Morning! Bright day, quack!"]},
    "mood": {"happy": ["Quack~ so happy I stomped"]}
  }
}
```

各栏对应什么时候说：

| 栏 | 什么时候 | 必须配吗 |
|---|---|---|
| `greeting` | 启动时走进来的见面话（只有一句） | 必须 |
| `idle` | 闲逛时自言自语的台词池 | 必须 |
| `land` / `sleep` / `wake` / `owner_back` | 落地 / 入睡 / 睡醒 / 因为你回来而惊醒 | 必须 |
| `come` / `morph` / `morph_variant` | 收到「过来」指令 / 变身成另一个角色（说新角色的话）/ 换形态 | 可选，空着不说话 |
| `bye` | 退出前回头说的道别 | 可选，空着用共用的那句 |
| `timed` | 分时段的闲逛台词，`{标签: [台词, ...]}` | 可选，没配的标签用共用的那份 |
| `mood` | 分心情的闲逛台词，`{心情名: [台词, ...]}` | 可选，没配的心情用共用的那份 |

### 分时段：`[标签]` 写法和 `timed`

一句话可以带时段标签，写成 `[标签] 台词`，例如 `[morning] 早安喵`。一共七个标签：
`morning`（5–12 点）、`afternoon`（12–18 点）、`evening`（18–23 点）、`late_night`
（23 点到次日 5 点），以及星期标签 `monday`、`friday`、`weekend`。每一刻会同时命中
一个时段标签，可能再加一个星期标签。规则只有两条：

- 带标签的只在对应时段说；
- 不带标签的任何时候都说，所以老的「每行一句」照样能用。

不认识的标签（或者根本不是标签的方括号）不会被念出来：括号连同里面的字一起去掉，
只留台词本身。凌晨 3 点不会命中 `morning`，所以不会说「早安」。

这个写法在三处都能用：

- 主目录的 `lines/<角色id>.txt`（一行一句，见下文「三层」）。全是别的时段的标签时，
  会去掉标签兜底，保证有话可说。
- 角色方案和资源包 `lines/<角色id>.json` 的 `timed` 一节。也认直接写在外层的
  `"morning": [...]`（和 `idle` 并列），外层的优先。模板角色文件
  （`characters/<角色id>.json`）的 `lines` 段只认 `timed` 这种写法，而且只认这七个标签。
- `resources/lines/shared.json` 的 `timed`：角色没配某个标签时，用共用的那句。

闲逛的台词池每次时段变了（到了深夜、到了周五）会重新取一遍。

### 分心情：`mood`

键是六种心情的名字：`calm` 平静、`happy` 开心、`sleepy` 困倦、`excited` 兴奋、
`curious` 好奇、`sulking` 委屈（怎么来的、各持续多久见 `behavior/mood.py`）。
此刻有心情（不是 `calm`）的时候，它随口说话有四成概率说这种心情的一句，
并且尽量不连着说同一句。`calm` 的台词平时不会专门去说。

### 共用的兜底：`shared.json`

`resources/lines/shared.json` 是所有角色共用的一份，一种语言一段，结构固定：

- `timed`：角色没配的时段标签从这里取；
- `mood`：角色没配的心情从这里取；
- `bond`：羁绊升到某一级时说的话。键是等级号（`"2"` 到 `"6"`），值是这一级的台词列表；
- `bye`：退出道别，角色没配 `bye` 时用。

这一份只从资源目录读，主目录和资源包都覆盖不了。

三层，从固定到自由：

1. 资源目录里的语言方案（上面的 JSON）：角色的底子。文件坏了角色在登记时就报错，
   不会哑着上屏。资源包的 `lines/<角色id>.json` 会盖在这一层上面（见「资源包」一节）。
2. 主目录下的 `lines/<角色id>.txt`：用户自己写的，或每日台词生成出来的。一行一句，
   保存后约 20 秒生效，只覆盖 `idle`（平时闲逛）那一栏，不分语言。
3. 主目录下的 `lines.txt`：所有角色共用，是旧版的写法，仍然认。角色自己的文件优先。

写台词的几条原则，来自 [设计理念](design/PRINCIPLES.md)：

- 中文一句不超过 14 个字；英文一句不超过 30 个字符左右。气泡最多排三行，长了会被截断。
- 说具体的事，不说空话。「键盘好暖和」比「要加油哦」好。
- 可以带点程序员的梗，但别每句都是。
- 不催、不责怪、不卖惨。你离开三天，它不会说你抛弃了它。
- 每种语言都要有自己的声线（见 PRINCIPLES.md 的声线表），英文不是中文的直译。

## 剧情

剧情是一串「动作 + 台词」，在合适的时刻放一小段，讲它自己的故事。剧情是数据：
`src/deskling/resources/stories/<章节>.json`，一个文件是一章，目录下全部 `*.json`
按文件名排序依次读。它只从资源目录读，随程序发布——主目录和资源包都放不了剧情。
读不到或写坏的文件会被跳过并记一条日志，不影响其它章节。

```json
{
  "id": "ch2",
  "title": {"zh": "熟悉", "en": "Settled In"},
  "beats": [
    {
      "id": "ch2_rain",
      "title": {"zh": "下雨", "en": "Rain"},
      "trigger": {"after_days": 7, "needs_flag": "first_return", "moments": ["rest", "return"]},
      "scene": [
        {"do": "look_left", "say": "窗外在下雨", "hold": 3.0},
        {"do": "walk_left", "say": {"zh": "我挪过去看看", "en": "I'll go look"}, "distance": 36},
        {"do": "hearts", "say": "这里的视野最好"}
      ]
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `id`（章） | 章的 id，不能为空 |
| `title`（章 / 片段） | 一句话，或者 `{"zh": "…", "en": "…"}`。片段的标题就是右键「回看故事」菜单里那一项 |
| `beats` | 片段列表。一个片段都没有的文件当作没有这一章 |
| `beats[].id` | 片段的 id。**所有章节里不能重复**：进度记的是它，回看也按它找 |
| `beats[].trigger.moments` | 允许在哪些时刻开讲：`startup`、`return`、`rest`。不写就是三种都行；写得不认识的会被丢掉，丢光了等于没写 |
| `beats[].trigger.after_minutes` | 陪着满这么多分钟（累计的陪伴时间）才讲 |
| `beats[].trigger.after_days` | 领养满这么多天（按日历日算）才讲 |
| `beats[].trigger.needs_flag` | 要先有过这个里程碑。现在只有 `first_return`（你离开后它睡着，你又回来过） |
| `beats[].scene` | 一串步骤，从上往下放。写坏的一步被跳过 |

三种时刻都是你本来就会看它一眼的时候：`startup`（刚启动走进来）、`return`
（你离开后回来，把它惊醒）、`rest`（你停下手里的活，它闲下来的时候——每 20 秒
看一次）。你连续工作的时候剧情不会插进来；被拎着、在半空中、被摸着打呼噜、
睡着时也不会开始。条件只写关系，不挂日历：晚装的人不会错过什么。

每一步：

| 键 | 说明 |
|---|---|
| `do` | `idle` 站着、`look_left` / `look_right` 看向一边、`walk_left` / `walk_right` 走几步、`hop` 小跳一下（落地不叫、不说落地台词）、`hearts` 冒五颗爱心。写别的这一步被跳过 |
| `say` | 一句台词，字符串或 `{"zh", "en"}`，要的语言没配回退中文。中文超过 14 个字、英文超过 40 个字符的句子不念（记一条日志），宁可少一句 |
| `hold` | 这一步停几秒，缺省 3，最小 1。有台词时至少停到说得完（约 0.16 秒 × 字数 + 1.5 秒） |
| `distance` | 只给 `walk_*` 用：走多少像素，缺省 36 |

放的时候守几条规矩，都来自设计理念：

- **按顺序。** 一章里前一个片段没看过，后面的不许先放；前面还有没放完的章，
  后面的章不开始。每一刻挑的是「第一个没看过又满足条件的片段」。
- **可以跳过，跳过不再放。** 你一插手（点它、点右键菜单、跟它说话）正在放的那段
  就此打住，算看过。
- **可以回看。** 右键菜单「回看故事」按片段重放，不动进度。放的时候发
  `pet.story_started`（带 `beat` 和 `replay`）。
- 整章不超过十句，每句不超过 14 个字。

进度存在存档的 `story` 段（`seen` 是看过的片段 id，`flags` 是里程碑和它的时间），
说明见[隐私说明](PRIVACY.md)。

> `startup` 这个时刻目前没有人去问：程序只在「你回来」和「你停下来」的时候查有没有
> 该放的片段。只写了 `["startup"]` 的片段现在永远不会放，三种时刻都写的片段不受影响。

## 节日

节日按日期触发，也是数据。内置的表在 `src/deskling/resources/festivals.json`，
现在有冬至（12 月 21 日）、圣诞（12 月 19 日到 26 日）、元旦（1 月 1 日）。

```json
{
  "events": [
    {
      "id": "spring_festival",
      "name": "春节",
      "start": "02-16",
      "end": "02-22",
      "accessory": null,
      "effect": null,
      "lines": {"zh": ["新年好，今年也在一起"], "en": ["Happy New Year! Together again"]}
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `id` | 不能为空，也是覆盖内置节日时对上的那个名字 |
| `name` | 名字，不写就用 id |
| `start` / `end` | `月-日`，含两端。`start` 比 `end` 大就是跨年的区间（比如 12 月 30 日到 1 月 2 日） |
| `accessory` | 配饰名，现在只有 `santa_hat`。写别的名字当作没有 |
| `effect` | 环境效果，现在只有 `snow`。写别的名字当作没有 |
| `lines` | `{"zh": [...], "en": [...]}`，要的语言没配回退中文 |

**想自己定**：在主目录放一份 `festivals.json`，结构一样。内置的表在前，你这份按 `id`
盖上去——同 id 的整个被替换（想只去掉帽子和雪，就把同 id 的节日重写一遍、
`accessory` 和 `effect` 写 `null`），不在内置表里的 id 就是新加的。日期每年要人工核对一遍，
尤其是农历的节日。主目录的表只在启动时读，改完要重启。

**到了日子会发生什么**：

- 启动那天要是正过着节，见面话换成这个节日的第一句（按界面语言取）。节日的话
  只在启动时说这一次，别的时间不会再说；同一天几个节日，说排在前面那个的。
- 戴配饰、出环境效果。窗口每 30 秒看一次日期，所以跨过零点不用重启。
  配饰要角色登记了 `hat_anchor` 才戴得上；效果现在只有窗口顶上那片雪。
- 你第一次在节日里用它的那天，记一笔里程碑 `first_festival`（存进羁绊那一段）。

关掉设置的「节日彩蛋」（`behavior.festivals_enabled`）之后，上面这些全都没有，
改了立刻生效。

**加一种配饰或效果**（要写代码）：节日表里写的名字要在 `behavior/festivals.py` 的
`ACCESSORIES` / `EFFECTS` 名单里才会生效，画法在 `render/accessories.py`——配饰加一个
`draw_xxx(p, ax, ay)` 并在 `draw_accessory` 里按名字分派，`ax`、`ay` 是角色的 `hat_anchor`。
画布在头顶上方只留了二十来个像素，竖得太高的东西会被裁掉。改完 `make preview`：
对照图末尾有每个角色戴配饰的那一行。环境效果由 `ui/pet_window.py` 在窗口里画，
加新的效果要连那里一起改。

## 羁绊和心情的数值在哪

这几样不需要扩展点，但你会想调：

- 羁绊的门槛、称呼和各项给多少点在 `behavior/bond.py`（`LEVELS`、`SOURCES`）。
  改了门槛跑一遍 `python scripts/bond_sim.py` 和 `tests/test_bond.py`。
  升级时说的话在 `shared.json` 的 `bond` 段（见「台词」）。
- 心情有哪些、各持续多久、走路快慢在 `behavior/mood.py`（`MOODS`、`DURATION`、
  `WALK_SPEED_SCALE`）。
- 陪伴统计只留最近多少天在 `behavior/stats.py`（`MAX_DAYS_KEPT`）。

## 叫声

猫和鸭自带真实录音，其他内置角色的叫声由代码合成。找一个角色的叫声，依次看：

1. **用户自己的录音**：主目录下 `sounds/<角色id>.wav`。
2. **随程序发布的录音**：`src/deskling/resources/sounds/<角色id>.wav`（猫、鸭在这里）。
3. **合成**：`audio/synth.py` 里登记的配方。

呼噜声也走这三步，只是音色 id 有四个：`purr`（轻）、`purr_mid`（中）、`purr_loud`（响）、
`purr_fade`（松手以后越来越轻的那段尾音）。想换成自己录的，往主目录 `sounds/` 里放
`purr.wav`、`purr_mid.wav`、`purr_loud.wav`。只放 `purr.wav` 的话，摸久了切到中档、
响档时听到的还是合成的。

### 用关键帧描述一声（推荐）

合成的方式模仿发声：一串谐波当声带，三个随时间移动的共振峰当口腔。你只要用几个关键帧
说出每一刻的音高、响度、共振峰在哪，中间自动过渡：

```python
import math
from deskling.audio import synth

synth.register_voice(
    "mochi",
    synth.Voice(
        keys=(
            # (第几秒, 音高 Hz, 响度, 共振峰 1, 共振峰 2)
            synth.Key(0.00, 900, 0.05, 2000, 3000),
            synth.Key(0.06, 1400, 0.9, 2400, 3200),
            synth.Key(0.16, 1750, 0.8, 2600, 3400),
            synth.Key(0.20, 1600, 0.0, 2600, 3200),
        ),
        tilt=0.6,  # 谐波衰减，越小越亮
    ),
    syllables=((0.0, 1.0), (0.30, 0.8)),  # 叫两声，第二声轻一点
)
```

猫猫和鸭鸭的配方就在 `audio/synth.py` 里，照着调最省事。

### 自己写采样

需要完全自定义的时候，往采样列表里追加 int16 采样点：

```python
import math
from deskling.audio import synth


def _chirp(out, rng):
    for i in range(int(synth.SR * 0.2)):
        t = i / synth.SR
        out.append(int(3200 * math.sin(math.tau * 1000 * t) * (1.0 - t / 0.2)))


synth.register_recipe("mochi", _chirp)
```

改了已有配方，要把 `synth.SYNTH_VERSION` 加一，旧的缓存才会失效。
想随程序带一段素材录音，先确认许可，并在 `CREDITS.md` 里登记来源。

## AI 的人设和服务商

- **人设**：角色文件里的 `persona` 和 `catchphrase` 会被拼进对话的系统提示词
  和每日台词的生成提示词（`ai/chat.py`、`ai/daily_lines.py`）。每次提问时还会
  带上它此刻的处境（`app.py` 的 `_chat_context`）：按羁绊阶段该怎么称呼你、
  现在是什么心情。这几样是程序自己拼的，角色文件里不用写。
- **服务商**：任何 OpenAI 兼容的 `chat/completions` 接口。在设置窗口的「AI 对话」里
  填接口地址和模型，或者改 `config.json` 的 `ai` 段。参数和排错见 [配置说明](CONFIGURATION.md)。
- 只有智谱的接口会自动带上 `thinking: {"type": "disabled"}`。别家需要特殊字段的话，
  在配置里写 `ai.extra_body`，它原样合并进请求体。
- 需要写代码适配的服务商（签名、流式之外的协议）目前没有扩展位，提 issue 讨论。

## 监听它的举动：事件总线

`core/events.py` 里有一个进程内的同步事件总线。sim 只管广播，不关心谁在听；
订阅者抛异常会被隔离并记日志，不会影响主循环。

| 事件 | 带的数据 | 什么时候发 |
|---|---|---|
| `pet.state_changed` | `old`、`new`、`kind`（入睡时） | 状态切换 |
| `pet.said` | `text` | 说了话 |
| `pet.patted` | `x`、`y`（窗口坐标） | 被点了一下 |
| `pet.picked_up` | | 被拎起来 |
| `pet.dropped` | | 松手 |
| `pet.landed` | `x` | 落地 |
| `pet.commanded` | `action` | 收到指令（包括不认识的） |
| `pet.character_changed` | `character` | 换了角色 |
| `pet.variant_changed` | `variant` | 换了形态 |
| `pet.mute_changed` | `muted` | 静音开关 |
| `pet.owner_back` | | 因为你回来而惊醒（它是因为你离开才睡下的） |
| `pet.purr_started` | `streak`（一分钟里连着摸到第几次，最多 6） | 开始打呼噜 |
| `pet.purr_stopped` | | 松手，呼噜声开始停下 |
| `pet.entered` | | 启动时走到了老地方 |
| `pet.exited` | | 谢幕走完，窗口就要隐藏 |
| `pet.story_started` | `beat`（片段 id）、`replay` | 开始放一段剧情，回看也算 |
| `pet.bond_level_up` | `level`（新等级，1–6）、`name`（这一级的中文名） | 羁绊升了一级 |
| `owner.context_changed` | `state`、`slot`、`late_night`、`idle_sec` | 你的状态变了，见下 |

`owner.context_changed` 由 `ui/upkeep.py` 发，不是 sim。`state` 是四种情形之一：
`active` 你刚碰过键鼠、`focusing` 你连续工作了一阵、`away` 你离开了、`unknown`
读不到空闲时间；`slot` 是 `morning` / `afternoon` / `evening` / `late_night`；
`late_night` 是不是 23 点到 5 点；`idle_sec` 就是系统给的「键鼠空闲了多少秒」，
整件事只用了这一个数字。门槛和规则在 `behavior/signals.py`。

```python
from deskling.core.events import EventBus

bus = EventBus()
off = bus.subscribe("pet.landed", lambda e: print("落在", e.data["x"]))
off()  # 取消订阅
```

总线对象在 `PetApp` 里创建，目前还没有把它交给程序外面代码的入口。

**兼容性承诺**：表里的事件名和数据字段视为稳定接口。新增事件、给事件加字段随时可以做；
改名或删掉一个已有的事件、字段属于破坏性变更，要进 CHANGELOG，并在一个版本之前先标注弃用。

## 加一种界面语言

界面文案（菜单、设置窗口、输入框提示）都从 `core/i18n.py` 取词。内置中文和英文。
加一种语言不用动任何界面代码：

1. 写一份目录：key 和中英文目录对齐，缺的词条运行时回退中文。可以有占位符
   （`"ping_ok": "Verbunden — es hat geantwortet: {text}"`）。
2. 随程序内置：把目录加进 `core/i18n.py` 的 `_BUILTIN`，并在 `tests/test_i18n.py`
   的完整性检查里加上它（en 的完整性检查是现成的，照着加一份）。
3. 插件 / 皮肤包提供：在包的入口调 `i18n.register_language("fr", 目录)`，然后把
   `config.json` 的 `ui.language` 设成 `"fr"`。配置里不认识的语言值不会被清洗掉，
   回退发生在取词的时候，所以新语言能活过一次重启。
4. 语言只管界面。角色的名字和台词是内容，跟着角色文件走，不在翻译范围。

## 加一个配置项

1. `core/config.py` 的 `KNOWN_KEYS` 里登记它（否则会被记成「不认识的配置项」，
   出现在 `--check` 的报告里）。
2. 加到对应的数据类上（`AIConfig` / `BehaviorConfig` / `SleepConfig` / `UIConfig` /
   `UpdateConfig` / `PacksConfig`），在解析函数里处理类型和取值范围。
   拿不准的值一律回退默认值，不要抛异常。
3. 想让它出现在设置窗口里，一共要动三处：`ui/settings.py` 加一个控件；
   `SettingsDialog.values()` 里把控件上的值传给 `config_from_values()`（这个函数
   认的参数名是平铺的，比如 `update_auto_check`）；`core/config.py` 的
   `config_from_values()` 和 `settings_values()` 里各加一行。设置窗口没有保存按钮，
   控件一变就沿着这条链写进 `config.json`，再由 `app.py` 把新配置应用到桌宠上。
   不进设置窗口也没关系，那一项只能手改 `config.json`。
4. 更新 `config.example.json` 和 [配置说明](CONFIGURATION.md)。
5. 在 `tests/test_config.py` 里加一条：合法的值、非法的值各试一遍。

## 适配新系统

在 `platform/` 下加一个模块，提供下面这十四个函数，再到 `core/paths.py` 的 `system()` 和
`platform/__init__.py` 的 `_SYSTEM_TO_NAME` 里登记，并把函数名补进
`tests/test_platform.py` 的 `BACKEND_API`（这份清单现在还缺 `play_file_looping`、
`stop_audio`、`audio_loops_natively`、`reduce_motion_enabled` 四个，别被它漏过去）：

| 函数 | 做什么 | 做不到的时候 |
|---|---|---|
| `idle_seconds()` | 用户键鼠空闲了多少秒 | 返回 `0.0`，意思是「主人在场」 |
| `pet_window_flags(Qt)` | 桌宠窗口的 Qt 窗口标志 | 照抄最接近的系统 |
| `tune_window(widget)` | 窗口显示之后的系统调校，返回是否成功 | 返回 `False` |
| `play_file(path)` | 异步播放一个 wav，返回是否成功 | 返回 `False` |
| `play_file_looping(path, volume=1.0)` | 循环播放一个 wav，一直放到 `stop_audio()`；再调一次会先停掉上一段。返回是否成功。现在只给呼噜声用 | 返回 `False`，呼噜声没有声音，其它不受影响 |
| `stop_audio()` | 停掉循环播放；没有在放就是空操作 | 不抛异常就行 |
| `audio_loops_natively()` | 这个平台自己会不会循环。不会的话播放的是一段近一分钟的录音，由 `audio/player.py` 在快放完时再起一段 | 返回 `False` |
| `ui_font_family()` | 界面用的中文字体名 | 返回 `"Noto Sans CJK SC"` |
| `open_file(path)` | 用系统默认程序打开一个文件 | 返回 `False` |
| `autostart_supported()` | 这个系统能不能设置开机自启 | 返回 `False` |
| `autostart_enabled()` | 现在是不是开机自启 | 返回 `False` |
| `set_autostart(enabled)` | 打开或关掉开机自启；成功返回 `None`，失败返回一句说明 | 返回说明 |
| `reduce_motion_enabled()` | 系统开了「减弱动态效果」吗。开着时界面动效只留淡入淡出 | 返回 `False` |
| `preferred_language()` | 系统界面语言，如 `"zh-Hans-CN"`，给「跟随系统」用 | 返回空串，由 `core/i18n.py` 自己兜底 |

三个内置后端里，`volume` 只有 macOS 的实现真的用了；Windows 的循环播放靠 winsound
（只在 CI 的 Windows runner 上验证过，还没有经过真机检验），macOS 和 Linux 的播放器
自己不会循环，所以都是「一段长录音撑着」。呼噜声的循环播放只在 macOS 上试过。

门面函数已经包了一层「永不抛异常」，但后端自己也别主动抛。
在别的系统上导入你的模块不能出错：CI 会在三个系统上把每个后端都调一遍。
写开机自启的实现时，把路径（或注册表对象）做成可以传进来的参数，
这样测试能在任何系统上验证它的逻辑，而且不碰真的系统设置。
按规矩，新系统上哪些功能真的试过、哪些没有，写文档时要照实说。

## 提交扩展之前

- [ ] `make test` 全过，`make lint` 没有告警
- [ ] `make preview` 看过对照图，所有状态都画得出来
- [ ] 新角色、新台词读过一遍，像它会说的话
- [ ] 用户能看到的文字写了测试或在 PR 里贴了截图
- [ ] 文档改了：扩展点变了就改这份文档，配置项变了就改配置说明
- [ ] 动了行为逻辑：跑过行为轨迹比对
- [ ] 新增了会留在主目录里的东西（存档多一段、多一个文件）：[隐私说明](PRIVACY.md) 跟着改
- [ ] 写了剧情或节日表：通读一遍，一句不超过 14 个字，节日的日期核对过
- [ ] 动了羁绊的门槛或点数：跑过 `python scripts/bond_sim.py`，曲线和 `tests/test_bond.py` 对得上
