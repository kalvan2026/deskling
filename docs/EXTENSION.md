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
| 加一条灯谜 | 主目录的 `festivals.json`，见「节日」一节 |
| 加一种吃的 | 主目录的 `foods.json`，见「投喂、收藏和心意卡」一节 |
| 收藏的小东西、心意卡上写什么 | 写死在代码里（`behavior/collection.py`、`behavior/cards.py`），见同一节 |
| 加一种配饰（能戴在身上的） | `characters/accessories.py` 登记一条 + `render/accessories.py` 写画法，见「节日」 |
| 加一种节日小物或环境效果 | `render/decor.py` + `behavior/festivals.py` 里的名单 |
| 让一个配角登场 | 剧情文件里的 `npc_enter` / `npc_exit` 步骤，画面在 `ui/npc_window.py` |
| 调它什么时候说话、专注、番茄钟 | `behavior/respond.py` 等几个模块，见「数值都在哪」一节 |
| 叫声 | `audio/synth.py` 里的合成配方，或者一个 wav |
| AI 的人设、口癖 | 角色文件里的 `persona`、`catchphrase` |
| 换模型服务商 | 设置窗口的「AI 对话」（预设表在 `ai/providers.py`），或 `config.json` 的 `ai` 段 |
| 加一种界面语言 | `core/i18n.py`（`resources/i18n/<代码>.json`） |
| 监听它的一举一动 | `core/events.py` 事件总线 |
| 加配置项 | `core/config.py`，再到设置窗口里加上 |
| 适配新系统 | `platform/` |
| 加一个全局快捷键 | 动作和写法在 `ui/hotkeys.py`、`app.py`，登记靠平台层，见「适配新系统」 |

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

几处跟角色相关的登记也要顺手做：

- 默认角色是 `characters/base.py` 里的 `DEFAULT_CHARACTER_ID`（现在是鸭鸭）。
  想让新来的用户第一次领养的是别的角色，改这里。
- 托盘头像取的是造型画布上「脸」的那一块，每个角色的裁剪范围登记在
  `ui/tray.py` 的 `_HEAD_RECTS` 里（猫、鸭、企鹅都在）。新角色记得去填一个，不然托盘会用
  画布上方居中的一块兜底。资源包用模板捏的角色按体型自己算（`packs.head_rect_for`）。
- 想让它戴上帽子，给角色填 `hat_anchor`：站立时头顶的位置（画面坐标）。窗口里日常用的那批帧
  只给登记了 `hat_anchor` 的角色画配饰（`render/sprites.py`），对照图也只给它们留了戴帽子那一行
  ——自己画的角色要填；资源包用模板捏的角色按体型算好了，不用管。直接调 `render/compose.py`
  的 `draw_pet` 时，没登记的也能戴：渲染时量它站着的样子，取头顶当落点。填完看
  `make preview` 的对照图末尾戴帽子那一行，照着调最省事。
- 想让帽子在点头、低头的时候还贴在头上，再登记 `head_pivot`（头绕哪一点转）；猫、鸭、
  企鹅都登记了。不登记就只跟着上下挪，见「加一种动画或表情」。
- 红围巾的带子压在哪儿，是每个角色照着自己的脖子量的（猫压住下巴和项圈，鸭压住头和
  身子的接缝），所以登记表 `characters/accessories.py` 里 `red_scarf` 的 `fits` 按角色各写了
  一条。新角色不填也围得上：渲染时按量出来的轮廓估一条，围在脸底下、脚上头。想调准，
  照着猫那一条给你的角色也写一条。对照图末尾给围巾量过尺寸的角色各有一行戴围巾的。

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
        hat_anchor=(88.0, 15.0),  # 站立时头顶在哪儿，帽子落在那儿。不填，窗口里就不给它画配饰
        lines=Lines(
            idle=("啾~", "软软的"),  # 平时闲逛
            land=("啾！",),  # 落地
            sleep=("Zzz…",),  # 入睡
            wake=("啾？",),  # 睡醒
            owner_back=("你回来啦！",),  # 主人回来
            greeting="啾~ 团子来啦",  # 启动见面
            bye=("下次见~",),  # 可选：退出前的道别。不填用所有角色共用的那句
            # 还有可选的 come / morph / morph_variant（叫它过来、变身、换形态的回应），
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
  - `o["mouth"]`：`n` / `o` / `smile` / `flat`（闭成一条扁扁的线）。
  - `o["lstyle"]`：腿型 `stand` / `walk` / `dangle` / `splay` / `kick` / `sit`，配合 `o["ph"]`
    （步行相位）。
  - `o.get("gaze")`：可选，`(dx, dy)`，发呆时眼珠朝鼠标偏过去的一点偏移量。姿态表里没有这个键，
    只有按需渲染的「眼神帧」才带。把它原样传给 `parts.eye(..., gaze=...)` 就有眼神跟随；
    不传就和从前画的一模一样。后加的几个键也是一样，不带就什么都不变：`head_dy` /
  `head_rot`（低头、点头）、`gape`（打哈欠）、`reach`（前爪往前伸）、`prop`
  （手里拿的东西：`book` 小书、`broom` 小扫帚，由 `render/compose.py` 画在角色前面）、
  `prop_rot`（手里的扫帚摆到哪儿）、`ear`（耳朵或呆毛往哪边倒，-1 到 1）、`munch`
  （嚼东西，0 到 1；带了它就不看 `mouth`）。`ear` 和 `munch` 是各角色自己画的，
  见「加一种动画或表情」。
- 现在的状态一共二十一个。`idle`、`blink`、`walk`、`sleep`、`held`、`fall`、`dance`、
  `purr`（被摸着打呼噜）是行为状态。后面十三个只是画面，不是行为状态——行为层仍然是
  站着、发呆、睡觉这些，画面上再盖一层姿势：`stretch` / `groom` / `chase`（发呆时的小
  动作）、`sweep`（拿小扫帚扫尘）、`read`（看书）、`nod`（点头）、`hug`（拥抱）、
  `yawn`（打哈欠）、`listen`（侧耳听）、`ear_wiggle`（抖耳朵）、`fetch`（叼着东西
  回来）、`eat`（嚼东西）、`shake`（甩头）。
- 帧是按需渲染的：哪只角色、哪个形态第一次用到，才把它那一组基本帧（所有状态，连同
  镜像）一次画完，之后换状态就不用再等。**任何一帧抛异常，取帧的时候就会抛出来**（这一组
  存不进缓存，下次还会再画、再抛），写完一定跑 `make preview`。节日配饰帧和眼神帧也不在
  这一批里：用到才渲染，对照图末尾各有一段。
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

1. 在 `render/poses.py` 里加状态名（`NEW_STATES`；`STATES` 是它和 `OLD_STATES` 接起来的），
   在 `build_poses()` 里加分支，返回这个状态的每一帧参数。
2. 如果用到新的腿型（`lstyle`），到每个角色的腿部函数里处理它：猫、鸭、企鹅，别忘了
   `examples/` 里的示例角色。
3. 如果它是一个新的行为状态（会走路、会自己结束），还要在 `behavior/sim.py` 的状态机里加上；
   只是表情的话不用。

`make preview` 出来的对照图是检查动画帧最直接的方式。

发呆时的小动作（伸懒腰、理毛、追蝴蝶）走的是另一条路：`behavior/idle_actions.py`
决定「这一次发呆换成哪个小动作的画面」，状态机完全不变，发呆一结束画面就交还给原来的帧。
想加一个这样的动作：在 `render/poses.py` 的 `STATES` 里加状态并画好帧，再把名字加进
`idle_actions.py` 的 `IDLE_ACTIONS`。它不该改行为轨迹，加完跑一遍 `make trace` 对比确认。
还有一类是「只在某段时间有」的小动作：`PetWindow` 的 `actions_for` 回调返回的名字会和
`IDLE_ACTIONS` 并在一起抽（现在是春节年味期的 `sweep`，由节日引擎给出），过了这段时间
就抽不到了，不用改代码。

小蝴蝶、飘雪这些「环境小物」，和圣诞帽、红围巾、小灯笼这些配饰的画法，都在
`render/accessories.py`（配饰戴在哪儿、怎么加一种，见「节日」）。屏幕右上角的灯笼和
左上角的福字贴不跟着角色走，是 `ui/decor_window.py` 另开的两个小窗口，画法在 `render/decor.py`。

剧情里的姿势（看书、点头、拥抱、打哈欠、扫尘、伸懒腰、侧耳听）又是另一回事：它们是
`behavior/sim.py` 在放剧情时往画面上盖的一层，放完这一步就收起来，和发呆小动作互不相干。

**加一个新姿势要动哪里**，以「拥抱」为例：`render/poses.py` 里加状态和帧，帧里带上
`reach`（前爪往前伸的程度）。`reach`、`gape`（嘴张开）、`sit`（坐着）这几个键是各角色
自己的绘制函数处理的——猫在 `characters/cat.py`，鸭在 `characters/duck.py`，企鹅在
`characters/penguin.py`，用模板捏的角色在 `render/template.py`——老姿势不带这些键，画出来
和从前一样。手里的东西（小书、小扫帚）在 `render/compose.py` 的 `draw_prop` 里画，握点在
`render/parts.py` 的 `GRIP`。想让它点头、低头的时候帽子还贴在头上，给角色登记
`head_pivot`（头绕哪一点转）；不登记就只跟着上下挪。最后在 `behavior/story.py` 的
`STEP_KINDS` 和 `POSE_STEPS` 里登记，剧情文件才用得上这个 `do`。

耳朵和嘴也是各角色自己画的：可选键 `ear`（-1 到 1，正数往外倒、负数往里立）决定耳朵
倒向哪边，`munch`（0 到 1）是嚼东西时嘴一张一合。猫画的是两只耳朵，鸭和企鹅是头顶的
呆毛（企鹅的翅尖也跟着抖），模板团子甩头顶的蝴蝶结，没有蝴蝶结就整个身子极轻地晃。
嘴的优先级是 `gape` > `munch` > `flat` > `mouth`。

发呆时的眼神跟随在 `render/gaze.py`：眼珠的偏移收成 3×3 个格子，中间那格就是原来的帧，
所以发呆的每一帧只多出 8 个方向的版本，用到才渲染；最多留 64 张（`GAZE_CACHE_MAX`），
超了就把最久没看过的那个方向让出去。系统开了「减弱动态效果」时发呆不看鼠标。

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
  鸭鸭有 `neck_bow`、`head_bow`、`lashes`；企鹅有 `scarf`（小围巾）、`head_bow`、`lashes`。
  写角色没有的装饰名会被忽略并记日志。
- 目前支持这种玩法的是猫猫、鸭鸭和企鹅（`packs.py` 的 `_VARIANT_TABLES`）。

### 覆盖台词

`lines/<角色id>.json` 的结构和内置台词方案完全一样（顶层按语言分段，见下文「台词」）。
包里写了哪份语言，取词就用哪份；没写的语言自动落回内置方案——只翻译了中文的包
不影响英文用户。切换界面语言立刻按新语言取词。

能覆盖的是闲逛、落地、入睡、睡醒、主人回来这些「事件栏」，加上「叫它过来」的 `come`、
变身和换形态的 `morph` / `morph_variant`、分时段的 `timed`、分心情的 `mood`、分脾气的
`personality`、投喂的 `feed` 和退出道别的 `bye`，写法见下文「台词」。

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
  和事件栏并列的 `timed`、`mood`、`personality`、`feed`、`bye` 也认，写法同「台词」一节。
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

包能改的只有上面四样。剧情、节日表、食物表、所有角色共用的兜底台词（`shared.json`）
不随包走。剧情和 `shared.json` 只从随程序发布的资源目录里读；节日表和食物表另外可以放
主目录（见「节日」和「投喂、收藏和心意卡」）。灯谜写在节日表里，所以主目录也能加；
收藏的小东西、心意卡的文字、配饰写死在代码里，哪儿都改不了。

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
| `come` / `morph` / `morph_variant` | 收到「叫它过来」的指令 / 变身成另一个角色（说新角色的话）/ 换形态 | 可选，空着不说话 |
| `bye` | 退出前回头说的道别 | 可选，空着用共用的那句 |
| `timed` | 分时段的闲逛台词，`{标签: [台词, ...]}` | 可选，没配的标签用共用的那份 |
| `mood` | 分心情的闲逛台词，`{心情名: [台词, ...]}` | 可选，没配的心情用共用的那份 |
| `personality` | 分脾气的闲逛台词，`{偏向: [台词, ...]}`。偏向是 `clingy` 黏人、`independent` 独立、`lively` 活泼、`quiet` 安静、`tsundere` 傲娇、`direct` 直率 | 可选，没配的偏向用共用的那份 |
| `feed` | 喂它吃的时候说的，`{爱吃程度: [台词, ...]}`，键是 `love` / `ok` / `no` / `full`（今天吃够了）；另有 `tsundere`、`direct` 两栏可选，是脾气把「还行」的那一口改了口味时说的（见「分脾气：`personality`」） | 可选，没配的用共用的那份 |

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

### 分脾气：`personality`

脾气不是设定出来的，是处出来的：黏人↔独立、活泼↔安静、傲娇↔直率三根轴上的偏移，按你们
每天怎么相处（聊了多少、摸了几回）慢慢变，一天结算一次，以周计（`behavior/personality.py`）。
偏得明显的时候，它闲逛想说话有三成概率（`PetSim` 的 `TRAIT_LINE_CHANCE`）换成这种脾气的
一句：角色自己的 `personality` 和 `shared.json` 的 `personality` 拼成一个池子，不够两句就不换。

傲娇↔直率这一根还管着嘴（`Personality.taste`）：食物表上写 `ok` 的那几样，偏傲娇的时候
咬一口就摇头，偏直率的时候吃得香；`love` 和 `no` 不变，那是它本来的口味。口味变了的那一口，
先从 `feed` 一节的 `tsundere` / `direct` 两栏里挑一句（角色自己的和共用的拼成一个池子），
没写就按这一口的口味说。另外两根轴不管嘴。

### 共用的兜底：`shared.json`

`resources/lines/shared.json` 是所有角色共用的一份，一种语言一段，结构固定：

- `timed`：角色没配的时段标签从这里取；
- `mood`：角色没配的心情从这里取；
- `personality`：角色没配的脾气偏向从这里取；
- `feed`：喂它吃的时候说的，按爱吃程度分 `love` / `ok` / `no`，`full` 是今天吃够了，
  `tsundere` / `direct` 是脾气改了口味的那一口说的（见「分脾气：`personality`」）；
- `found`：叼着东西回来时说的那几句；
- `riddle`：猜灯谜时说的，`right` / `wrong` 两栏；`wrong` 里的 `{answer}` 说的时候换成
  对的那个；
- `bond`：羁绊升到某一级时说的话。键是等级号（`"2"` 到 `"6"`），值是这一级的台词；
- `bye`：退出道别，角色没配 `bye` 时用；
- `care`：它主动关心你的那几句，按场合分段：`bedtime`（夜深了劝你睡）、`focus_end`
  （专注结束后的轻轻问候）、`return_nap` / `return_sunset` / `return_slept` / `return_days`
  （你回来时，按离开了多久说的一句）。`return_slept` 里的 `{h}` 是睡了几个小时、
  `return_days` 里的 `{n}` 是隔了几天，说的时候填上。这些话不算角色自己的口癖，
  所以不跟着角色走；角色文件覆盖不了这一段。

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

内置第二章的开头（英文略）：

```json
{
  "id": "ch2",
  "title": {"zh": "来信", "en": "Letters"},
  "items": {
    "blank_paper": {"emoji": "✉️", "zh": "空白信纸", "en": "A blank letter"}
  },
  "beats": [
    {
      "id": "ch2_blank",
      "title": {"zh": "空白信纸", "en": "A blank letter"},
      "trigger": {"after_days": 2},
      "scene": [
        {"do": "look_left", "say": "左边有动静…"},
        {"do": "npc_enter", "npc": "snail"},
        {"who": "snail", "say": "我是慢慢，来送信"},
        {"do": "read", "say": "咦，是张白纸"},
        {
          "do": "idle",
          "say": "白纸你想怎么用？",
          "choices": [
            {"id": "write", "label": "你留着写", "flag": "ch2_write", "reply": "好，想到什么就写"},
            {"id": "star", "label": "折成星星", "flag": "ch2_star", "reply": "折星星我在行"}
          ]
        },
        {"do": "hearts", "give": "blank_paper", "say": "那这张纸送你啦"},
        {"do": "npc_exit", "npc": "snail", "say": "我送送慢慢"}
      ]
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `id`（章） | 章的 id，不能为空 |
| `title`（章 / 片段） | 一句话，或者 `{"zh": "…", "en": "…"}`。片段的标题就是右键「回看故事」菜单里那一项 |
| `items` | 这一章送得出的纪念物：`{id: {"emoji", "zh", "en"}}`。`zh`、`en` 至少写一个——只写图标的不算有名字，校验会报出来 |
| `signal` | 章末留着悬念的那几天它偶尔的小动作：`{"after": 片段id, "until": 片段id, "hours": "17:00-20:00"}`。看过 `after` 那一段之后才有，看过 id 以 `until` 开头的任何一段（下一章）之后就停；`hours` 这几个钟点里它会侧耳听一会儿。只是画面，不说话，不改进度。三个键都要写 |
| `beats` | 片段列表。一个片段都没有的文件当作没有这一章 |
| `beats[].id` | 片段的 id。**所有章节里不能重复**：进度记的是它，回看也按它找 |
| `beats[].trigger.moments` | 允许在哪些时刻开讲：`startup`、`return`、`rest`。不写就是三种都行 |
| `beats[].trigger.after_minutes` | 陪着满这么多分钟（累计的陪伴时间）才讲 |
| `beats[].trigger.after_days` | 领养满这么多天（按日历日算）才讲 |
| `beats[].trigger.gap_days` | 离本章上一个片段至少隔这么多天（按日历日算）。老存档没记上一个片段是哪天看的，就不拦 |
| `beats[].trigger.needs_flag` | 要先有过这个标记 |
| `beats[].trigger.forbids_flag` | 有这个标记就不讲。两个互斥的分支各写一个 |
| `beats[].trigger.festival` | 节日篇：只在这个节日（节日表里的 id）的档期内排。不写就是主线 |
| `beats[].trigger.hours` | 只在一天里的这几个钟点开讲，写成 `"16:00-21:00"`。说的是钟点，不是日历 |
| `beats[].trigger.min_level` | 羁绊到了这一级才讲 |
| `beats[].recap` | 这一段讲了什么的一句话（中文不超过 14 个字）。你没看完就跳过去了，下一段开讲前它先补这一句 |
| `beats[].scene` | 一串步骤，从上往下放。写坏的一步被跳过 |

三种时刻都是你本来就会看它一眼的时候：`startup`（启动后走进来、到了老地方，歇三秒）、
`return`（你离开后回来，把它惊醒）、`rest`（你停下手里的活，它闲下来的时候——每 20 秒
看一次，你连续工作时不看）。专注里、免打扰时段、被拎着、在半空中、被摸着打呼噜、
睡着时都不会开始。条件只写关系，不挂日历：晚装的人不会错过什么。节日篇是例外，
它只在自己的档期里排，过了档期就让路，不挡主线。

每一步：

| 键 | 说明 |
|---|---|
| `do` | 做什么，见下面的「动作」 |
| `say` | 一句台词，字符串或 `{"zh", "en"}`，要的语言没配回退中文。中文超过 14 个字、英文超过 40 个字符的句子不念（记一条日志），宁可少一句 |
| `who` | 这句话谁说：`pet`（缺省）或 `snail`（配角蜗牛）。写了 `snail` 又没写 `npc`，就当作 `snail` 在说 |
| `hold` | 这一步停几秒，缺省 3，最小 1。有台词时至少停到说得完（约 0.16 秒 × 字数 + 1.5 秒） |
| `distance` | 只给 `walk_*` 用：走多少像素，缺省 36 |
| `edge` | 只给 `go_edge` 用：走到 `left` 还是 `right` 那一边，缺省 `right` |
| `npc` | 配角的 id。现在只有 `snail` |
| `give` | 这一步送你一件纪念物（`items` 里的 id）。已经有了就不重复送 |
| `choices` | 最多三个选项，每个是 `{"id", "label", "flag", "reply"}`：点一个，它说 `reply` 那句、记下 `flag` 这个标记，接着往下放 |
| `if_flag` | 有其中**任何一个**标记才做这一步。写一个字符串或字符串数组 |
| `if_not_flag` | 有其中任何一个标记就跳过这一步 |

动作（`do`）：

| `do` | 做什么 |
|---|---|
| `idle` | 站着，朝向不变 |
| `look_left` / `look_right` | 转身看向一边 |
| `walk_left` / `walk_right` | 朝一边走 `distance` 像素 |
| `go_edge` | 一直走到屏幕的 `edge` 那一边（去接配角、送配角）。走到了就走下一步，走不到最多等 30 秒 |
| `hop` | 小跳一下（落地不叫、不说落地台词） |
| `hearts` | 冒五颗爱心 |
| `read` / `nod` / `hug` / `yawn` / `sweep` / `stretch` / `listen` | 摆一个姿势（看书、点头、拥抱、打哈欠、扫尘、伸懒腰、侧耳听），停满 `hold`（至少 1.2 秒）。行为上还是站着 |
| `npc_enter` / `npc_exit` | 配角上场、退场，要写 `npc`。配角开口前会自己上场 |

放的时候守几条规矩，都来自设计理念：

- **按顺序。** 一章里前一个片段没看过，后面的不许先放；前面还有没放完的章，
  后面的章不开始。每一刻挑的是「第一个没看过又满足条件的片段」。让路的片段不挡路：
  你走了另一条分支、或者过完年回来的节日篇，都不会把后面的卡住。
- **你一插手就打住，算看过。** 右键菜单里的指令（散步、睡觉、跳舞）、AI 回复里带的
  动作、把它拎起来、长按摸到打呼噜、换角色或形态，正在放的那段就此打住，以后不再放。
  轻轻点它一下不算插手：只冒爱心，故事接着放。
- **不是你打断的，先搁下，不算看过。** 你开始专注、电脑睡了一觉（两拍之间隔了五分钟
  以上）、锁屏、换了界面语言、关掉节日模式时正在放的节日篇——这些时候没放完的那段
  以后会重新讲。
- **跳过去的，下一段开头补一句。** 被你打断的那段算看过；它写了 `recap` 的话，下一段
  开讲前先把这句补上（紧挨着的几段连着跳过，最多连着补三句），补过就不再翻旧账。
  先搁下的那种不用补——它以后会从头讲。
- **选项不勉强。** 停在选项上等你 45 秒，不选就当没问过，接着往下放，不记任何标记。
  选哪个都没有惩罚。回看的时候不出选项，台词按你当初的选择走。
- **可以回看。** 右键菜单「回看故事」按片段重放，不动进度，想什么时候看都行。
  当初被打断、没拿到手的纪念物，回看放到那一步会补上。
- 整章不超过十句，每句不超过 14 个字。严格模式的校验里，一个片段说超过 12 句会报出来。

标记（`flag`）是剧情自己的进度。`needs_flag` / `forbids_flag` / `if_flag` 里引用的标记，
要么是某个选项的 `flag`，要么是引擎自己会记的 `first_return`（你离开后它睡着，你又回来过）。
引用了没人会设置的标记，校验器会报出来。标记连着记下的时刻一起存，所以也能当
「这件事发生过」用。

进度存在存档的 `story` 段：`seen`（看过的片段 id）、`seen_at`（每段是哪天看的）、
`skipped`（被打断算看过、还没补前情提要的那几段）、
`flags`（标记和记下的时刻）、`choices`（每个片段你选了哪个）、`items`（拿到的纪念物）。
说明见[隐私说明](PRIVACY.md)。

### 校验剧情

写完跑一遍校验器，写错的地方发布之前就指出来：

```
python scripts/story_check.py                            # 查内置的全部章节（严格模式）
python scripts/story_check.py 路径/章节.json ...         # 查指定的文件
python scripts/story_check.py --no-strict 路径/章节.json  # 不管叙事红线，其余照样查
```

全对退出码是 0，有问题是 1，找不到文件是 2。它不读存档、不联网、不需要窗口；
`make lint` 里会跑一遍。它先过一遍剧情引擎自己的校验（`behavior/story.py` 的
`validate_story`），再查几样只有把几份文件放在一起才看得出来的问题：

- 引用了没人设置的标记，或者节日表里没有的节日；
- 配角还没上场就开口、退场了还在说话；
- 一个片段里的选项 id 重复，或者哪个选项没记标记（选过之后它就记不住了）。

**严格模式**（默认开着）再多管几样：

- 叙事红线：台词和选项里出现「对不起」「别丢下」「抛弃」「好孤单」这类让人愧疚的词，
  一条条列出来。词表是 `behavior/story.py` 的 `GUILT_WORDS`；
- 不认识的字段（章节顶层、`signal` 里、片段里、`trigger` 里、步骤里、纪念物里）——多半是拼错了；
- 纪念物只有图标、没有名字；
- 不认识的配角（`npc` 写了名单外的名字）。

句子长短、引用对不对、配角在不在场上，两种模式都查。


## 节日

节日按日期触发，也是数据。内置的表在 `src/deskling/resources/festivals.json`，一共
十四个条目：冬至、圣诞、元旦、腊八、情人节，再加春节的一串（年关的信、年味、除夕、
年夜饭、红包、跨年、拜年、迎财神、元宵）。

**春节那几天的日期是按 2027 年的农历写的**（除夕 2 月 5 日、初一 2 月 6 日）。
农历每年不一样，换年就要改日期：内置表要等新版本，你也可以先在主目录放一份自己的。

一个条目可以很简单，什么都不带；也可以带上台词、配饰和一种互动：

```json
{
  "events": [
    {
      "id": "wealth_day",
      "name": "迎财神",
      "start": "02-10",
      "end": "02-10",
      "accessory": "red_scarf",
      "effect": "lantern",
      "reaction": "hop"
    },
    {
      "id": "spring_festival",
      "name": "春节",
      "start": "02-16",
      "end": "02-22",
      "accessory": null,
      "effect": null,
      "lines": {"zh": ["新年好，今年也在一起"], "en": ["Happy New Year! Together again"]}
    },
    {
      "id": "my_dinner",
      "name": "团圆饭",
      "start": "02-16",
      "end": "02-17",
      "feed": {
        "fish": {"zh": "年年有余，真香", "en": "Fish! Delicious", "label_zh": "一条鱼", "label_en": "Fish"}
      },
      "_说明": "下划线开头的键是给人看的注释，程序不读。"
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `id` | 不能为空，也是覆盖内置节日时对上的那个名字 |
| `name` | 名字，不写就用 id |
| `start` / `end` | `月-日`，含两端。`start` 比 `end` 大就是跨年的区间（比如 12 月 30 日到 1 月 2 日） |
| `lines` | `{"zh": [...], "en": [...]}`，见面时说的。要的语言没配回退中文 |
| `accessory` | 戴在身上的配饰：`santa_hat`（圣诞帽）、`red_scarf`（红围巾）、`lantern`（头顶的小灯笼），或者配饰登记表里别的 id（见「加一种配饰」）。写别的名字当作没有。几个节日各带一样会一起戴上 |
| `effect` | 屏幕上另挂的小物：`snow`（窗口顶上那片雪）、`lantern`（屏幕右上角的大红灯笼，和戴在头顶的小灯笼不是一件）、`fu_sticker`（左上角的福字贴）。写别的名字当作没有。同一天几个节日各带一样，会一起挂出来 |
| `reaction` | 见面时的小动效：`hop`（蹦两下）、`hearts`、`dance`。一天只做一次 |
| `daily` | `{"月-日": {"zh": "…", "en": "…"}}`：节日期间每天主动说一句，一天只说一次 |
| `wish` / `wish_window` | 零点那一句，比如 `{"zh": "新年快乐", "en": "Happy New Year!"}`。`wish_window` 是它管用的钟点（`"00:00-06:00"`），不写就是整天。一年只说一次 |
| `collect` | 年货：`[{"id", "zh", "en", "emoji", "label_zh", "label_en"}, …]`，`zh` / `en` 是置办时它说的话，`emoji` 和 `label_*` 是它摆在口袋里的样子 |
| `gifts` | 红包里的东西，写法和 `collect` 一样 |
| `feed` | 投喂菜单：`{"吃的id": {"zh", "en", "label_zh", "label_en"}}`，`zh` / `en` 是喂它时它说的话 |
| `riddles` | 灯谜：`[{"q": …, "options": […], "answer": 1}, …]`。`q` 和每个选项是字符串或 `{"zh", "en"}`，`answer` 是对的那个选项的下标（从 0 数）。选项不足两个、下标不对的那条跳过 |
| `reward` | 猜对灯谜给的小东西，写法和 `collect` 的一项一样（`zh` / `en` 是它递给你时说的话）。整个节日只给一次，拿过之后再猜对只是夸夸你 |
| `card` | `true`：这一天它递给你一张心意卡（见「投喂、收藏和心意卡」），一天只给一次 |
| `_` 开头的键 | 注释，随便写 |

**想自己定**：在主目录放一份 `festivals.json`，结构一样。内置的表在前，你这份按 `id`
盖上去——同 id 的整个被替换（想只去掉帽子和雪，就把同 id 的节日重写一遍、
`accessory` 和 `effect` 写 `null`），不在内置表里的 id 就是新加的。日期每年要人工核对一遍，
尤其是农历的节日。主目录的表只在启动时读，改完要重启。

灯谜长这样（内置的元宵节摘了一条，略去英文）：

```json
{
  "id": "lantern_festival", "name": "元宵", "start": "02-20", "end": "02-20",
  "accessory": "lantern", "effect": "lantern",
  "riddles": [
    {"q": "白天睡夜里醒，程序员老朋友",
     "options": ["咖啡", "熬夜", "鼠标"], "answer": 1}
  ],
  "reward": {"id": "lantern_charm", "zh": "小灯笼拿好，你猜对了", "emoji": "🏮",
             "label_zh": "小灯笼"}
}
```

**到了日子会发生什么**：

- **见面那一句。** 启动那天要是正过着节，走进来时的见面话换成这个节日的第一句
  （按界面语言取）。同一天几个节日，说档期最短的那个的，和配饰是同一条规则
  （除夕落在年味期里，说的是除夕自己那句）；档期一样长，说排在前面那个的。
  这一句一天只说一次，同一天重启不会再说。
- **每天一句。** 带 `daily` 的节日，那几天里每天主动说一句（每 20 秒看一次有没有该说的）。
  带 `wish` 的，在 `wish_window` 里说零点那一句，一年只说一次；说过了，当天的 `daily`
  就不再说。
- **小动效。** 带 `reaction` 的节日，看到它在闲着就做一下，一天只做一次。它正忙
  （睡着、放剧情、专注里、免打扰时段）就先留着，空下来再补，不会白白错过。
- **戴配饰、挂小物。** 窗口每 30 秒看一次日期，跨过零点不用重启。配饰落在角色登记的
  头顶上（没登记 `hat_anchor` 的角色在窗口里不戴，见「加一只宠物」）。同一天几个节日各带一样，
  会一起戴上；挤在同一个位置的（帽子和头顶的小灯笼都在头上）留层级高的那件。
  这几天同一个位置上主人自己挑的先收着，过完节还在（见「配饰：主人挑的」）。
  灯笼、福字贴是屏幕角上另外两个小窗口，和桌宠的窗口互不相干。
- **年货和红包。** 带着年货（`collect`）的节日活跃的那段时间，每天第一次和它互动
  （聊天或摸头）置办一样；带着 `gifts` 的节日活跃时，每天第一次摸头拆一个红包。
  攒到的东西列在右键菜单「它的小口袋」里，纯装饰，攒不齐没有任何损失。
  同一段日子里发呆时还会多一个小动作：拿小扫帚扫尘。
- **年夜饭。** 带着 `feed` 的节日活跃时，右键菜单多一个「喂它吃年夜饭」，点一样它说
  一句、冒几颗爱心。它在专注里看书、睡着、放着剧情时不接这一口。
- **猜灯谜。** 带 `riddles` 的节日那天，右键菜单多一个「猜灯谜」：点一下它侧耳听，出一道
  选择题。猜对了给你 `reward`（冒出那样小东西，说它自带的那一句；今天已经拿过就只是
  夸夸你），猜错了它把对的答案告诉你。等你 45 秒，不答就当没问过；同一条一天只问一次。
  免打扰时段不出现。
- **心意卡。** 带 `card` 的节日那天，它挑一个不打扰的时候递给你一张心意卡（每 20 秒
  看一次该不该递），一天只给一次；右键菜单里也留着入口。
- **节日篇。** 剧情片段的 `trigger.festival` 写了这个节日的 id，就只在这段时间排
  （见「剧情」）。
- 你第一次在节日里用它的那天，记一笔里程碑 `first_festival`（存进羁绊那一段）。

上面这些「一天 / 一年只一次」的都记在存档的 `festivals` 段里，来回改系统时间也不会
重复说、重复发。关掉设置的「节日彩蛋」（`behavior.festivals_enabled`）之后，这些全都没有，
改了立刻生效；正在放的节日篇先搁下，不算看过。

**加一种配饰**（要写代码）只动两处，角色和窗口都不用改：

1. 登记表 `characters/accessories.py` 里 `register()` 一条 `Accessory`：戴在哪个位置
   （`slot`）、层级（`z`，大的画在上面）、跟不跟着头动（`follow`：`FOLLOW_HEAD` 跟着头
   点头、低头；`FOLLOW_NECK` 只在头低下去时跟着挪一部分；`FOLLOW_NONE` 钉在画布上）、
   中英文名字，还有每个角色怎么戴（`fits` 按角色 id 写 `Fit`，`default` 给没登记的角色）。
2. 画法写在 `render/accessories.py`：一个函数 `draw(p, ax, ay, params)`，`register_painter`
   按配饰 id 登记进去。`(ax, ay)` 是它在这个角色身上的落点，`params` 是登记表里这个角色
   的尺寸（没登记就是空的，递给画法是 `None`）。返回画没画。

```python
from deskling.characters import accessories as registry
from deskling.characters.accessories import FOLLOW_HEAD, SLOT_HEAD, Accessory
from deskling.render import accessories


def draw_flower(p, ax, ay, params):  # 画在落点 (ax, ay) 上
    ...
    return True


accessories.register_painter("flower", draw_flower)
registry.register(
    Accessory(id="flower", slot=SLOT_HEAD, z=20, follow=FOLLOW_HEAD, zh="小花", en="Flower")
)
```

节日表里的 `accessory` 写它的 id，那几天它就戴着。平时主人能不能在衣柜里挑，看
`festival_only`（小灯笼是节日专属的，不进衣柜）。同一个位置只能戴一件，层级高的留下
（一样高留 id 靠后的）。
落点默认是角色登记的 `hat_anchor` 加 `Fit.offset`；连头顶都没登记的角色，直接调 `draw_pet`
时由渲染时量轮廓兜底（窗口里那批帧不给它画，见「加一只宠物」）。画布在头顶上方只有
二十来个像素，竖得太高的东西会被裁掉。围巾那种每个角色
尺寸都不一样的，给 `fits` 按角色写；想给没登记的角色估一份，给画法配上
`guess(shape, ax, ay)`。趴着睡觉的帧默认不戴，要戴就把 `worn_lying` 设成 `True`。
改完 `make preview`：对照图末尾有每个角色戴配饰的那一行。

节日表和别的代码只认登记过的配饰：`behavior/festivals.py` 的 `ACCESSORIES` 里是内置的
三个名字，自己加的不用往那儿写。登记表本身不依赖 Qt，可它所在的 `deskling.characters`
包一导入就把角色的绘制代码、连着 PySide6 一起带进来，所以行为层不在模块顶层导入它
（节日表只问「登记表加载了没有」，见 `festivals.drawable`）。

**加一种环境效果或小动效**（要写代码）：节日表里写的名字要在 `behavior/festivals.py` 的
`EFFECTS` / `REACTIONS` 名单里才会生效。

- **环境效果**里，`snow` 由 `ui/pet_window.py` 在桌宠窗口里画。别的名字交给
  `ui/decor_window.py`：屏幕角上的一件小物一个窗口，`PetWindow.decor_for` 按名字挑窗口，
  画法在 `render/decor.py`（灯笼、蜗牛都在这个文件里）。加新的效果要在
  `DecorWindow.KINDS` 里登记，再在 `decor_for` 里接上。专注里和系统开了「减弱动态效果」
  的时候，灯笼不摆、光晕不呼吸，但还是亮着。
- **小动效**（`REACTIONS`）在 `behavior/sim.py` 的 `festival_reaction` 里，本质是让它
  执行一个指令：`hop` 是跳两下，别的名字原样当指令交给它。加一种小动效等于加一个指令。


## 配饰：主人挑的

除了节日给它戴的，主人平时也能给它打扮。「给它打扮」的衣柜是 `ui/wardrobe.py` 的
`WardrobeDialog`：能挑的就是登记表里不是 `festival_only` 的那几件，按戴的位置分组，
每一格是它戴着这一件的样子。窗口不认识 sim，只靠几个回调（`wear`、`take_off`、`outfit`、
`look`、`festival`），在 `app.py` 里接上 sim 和节日表；回调出了错只记日志、在窗口底下
说一句。

- `PetSim.wear(slot, accessory_id)` / `PetSim.take_off(slot)` 记下主人想让它戴什么，读出来
  是 `PetSim.outfit`（`{位置: 配饰 id}` 的拷贝）。它们只记这一本账，不碰状态机和随机流；
  挑不动（不认识、不是戴在这个位置的、节日专属的、本来就戴着）返回 `False`，什么都不变。
  换了发 `pet.outfit_changed`。
- 此刻身上实际戴着的，是节日要它戴的（`FestivalEngine.accessories(now)`）加上主人挑的：
  `characters/accessories.py` 的 `dress(festival, outfit)` 算好了，同一个位置节日优先。
  画面拿它的结果去画（`render/compose.py` 的 `draw_pet(..., accessories=...)`，老的
  `accessory=` 只认一件，照旧能用）。
- 存档里是 `outfit` 一段（比如 `{"head": "santa_hat"}`），没有就不写；读的时候不认识的
  条目丢掉。`PetSim(..., outfit=...)` 可以把存档里的那一段直接递进去。


## 投喂、收藏和心意卡

这三样资源包都带不了：吃的和节日菜能在主目录的表里改，小东西和心意卡的文字写死在代码里。

- **吃的**在 `src/deskling/resources/foods.json`：顶层按角色 id 分节，每样是
  `{吃的id: {"emoji", "zh", "en", "like"}}`，`like` 是它爱不爱吃（`love` / `ok` / `no`），
  其中 `ok` 的那几样看它最近的脾气（见「分脾气：`personality`」）。
  `_shared` 一节是大家都吃的，别的 `_` 开头的键是注释。右键菜单的「喂它吃点东西」只列这个
  角色自己的那几样；资源包带来的角色没有自己的表，就列大家都吃的。想在主目录放一份
  `foods.json`：内置的表在前，你这份按角色、按吃的覆盖。节日菜（年夜饭的鱼、元宵的汤圆）
  不写在这儿，写在节日表的 `feed` 里。它没有饥饿值，喂它是逗它：一天最多喂六口
  （`PetSim.FEED_MAX_A_DAY`）。
- **收藏的小东西**是它闲着时叼回来的：虫子、落叶、纽扣、回形针、糖、羽毛、硬币、弹簧、
  贴纸、玻璃珠、花生、旧邮票，一共十二件，写死在 `behavior/collection.py` 的 `ITEMS` 里
  （每件是 `Trinket(id, emoji, zh, en, note_zh, note_en)`）。一天最多叼一件，没叼过的优先；
  攒到的记在存档的 `collection` 段，右键菜单「它的收藏册」翻着看。没有集齐奖励，也没有
  限时。猜灯谜赢来的东西也列在收藏册里。
- **心意卡**是它写给你的一张小卡片，文字在 `behavior/cards.py` 的 `valentine_card`：
  每一行都从本地的记录里来（领养那天、在一起几天、它记住的你说过的话），记录里没有的
  就不写。哪一天给由节日表的 `card` 决定（内置的是情人节）。文字写死在代码里，
  主目录和资源包都覆盖不了。


## 数值都在哪

这几样不需要扩展点，但你会想调。用户在设置窗口里能改的那些（台词额度、免打扰时段、
专注、番茄钟时长……）见[配置说明](CONFIGURATION.md)，下面说的是没进设置窗口的。
**动 `behavior/sim.py` 之前先 `make trace`，改完用 `scripts/behavior_trace.py compare`
比一遍，每一处差异都要能解释。**

- 羁绊的门槛、称呼和各项给多少点在 `behavior/bond.py`（`LEVELS`、`SOURCES`）。
  改了门槛跑一遍 `python scripts/bond_sim.py` 和 `tests/test_bond.py`。
  升级时说的话在 `shared.json` 的 `bond` 段（见「台词」）。
- 心情有哪些、各持续多久、走路快慢在 `behavior/mood.py`（`MOODS`、`DURATION`、
  `WALK_SPEED_SCALE`）。
- 陪伴统计只留最近多少天在 `behavior/stats.py`（`MAX_DAYS_KEPT`）。
- **它什么时候说话**在 `behavior/respond.py`：五种类别的取舍（`allows`、`allows_sound`）、
  同一句话一天只说一次、滚动一小时的额度（`BUDGET_WINDOW_SEC`）、深夜作息的几个钟点
  （`BEDTIME_END_HOUR` 凌晨 5 点、`NIGHT_SLEEP_HOUR` 两点、`NIGHT_WAKE_HOUR` 七点）、
  「早点睡」多久说一次（`BEDTIME_CARE_COOLDOWN`，半小时）、专注多久结束才问候
  （`FOCUS_GREET_MIN_SEC`，十分钟）和两次问候的间隔（`FOCUS_GREET_COOLDOWN`）、
  你回来时按离开了多久分四档（`RETURN_SHORT_MAX`、`RETURN_LONG_MIN`、`RETURN_DAY_MIN`）。
- **怎么猜出你在专注**在 `behavior/signals.py`：每秒采样一次键鼠空闲秒数，最近一分钟里
  （`FOCUS_WINDOW_SEC`）空闲不到 5 秒（`ACTIVE_SEC`）的采样占六成（`FOCUS_RATIO`）以上
  算连续工作，至少攒十个采样（`FOCUS_MIN_SAMPLES`）再下结论；离开 5 分钟（`AWAY_SEC`）
  算长时间离开。它只看这一个秒数，猜不出你在做什么。
- **番茄钟**在 `behavior/pomodoro.py`：一段多长（`DEFAULT_WORK_MIN`、`DEFAULT_BREAK_MIN`）。
  不存盘，也不计羁绊。
- **记住你说的话**在 `behavior/memory.py`：认哪几句固定句式（`_NAME_PATTERNS`、
  `_PREF_PATTERNS`、`_TODO_PATTERNS`）、最多记多少条（`MAX_MEMORIES`）、隔几天才提一句
  （`pick_recall_line` 的 `min_age_sec`，两天）。想让它多认一种说法，加一条正则，
  并在 `tests/test_memory.py` 里补上该认的和不该认的例子。记忆的内容会进 AI 的提示词，
  加之前想清楚要不要往外发。
- **行为层的零碎**在 `behavior/sim.py` 的类常量：剧情里的选项等多久（`CHOICE_WAIT_SEC`，
  45 秒）、两拍之间隔多久算电脑睡了一觉（`SCENE_MAX_GAP_SEC`，五分钟）、迎接时停在
  鼠标旁边多远（`RETURN_BESIDE_PX`）、两次提起你说过的事至少隔多久
  （`MEMORY_RECALL_COOLDOWN`，三小时）、叼东西回来（`FETCH_*`：发着呆时隔 12 秒看一次，
  每次有 5% 的把握，一件都还没有时头一件容易三倍；刚露面的四分钟内不叼，叼回来给你看
  3.6 秒）、章末的悬念（`SIGNAL_*`：上一章留了尾巴的那几天，每次看有三成半的把握朝屏幕
  那边侧耳听 3.2 秒，一天最多三次，两次至少隔半小时）、脾气台词的概率
  （`TRAIT_LINE_CHANCE`，三成）、吃一口的工夫和一天最多几口（`FEED_SEC`、`FEED_MAX_A_DAY`）。
- **脾气怎么变**在 `behavior/personality.py`：偏移最多到哪儿（`MAX_OFFSET`）、几天算处出来
  （`TIME_CONSTANT_DAYS`，七天）、偏过多少才看得出来（`CLEAR_AT`）、安静的时候咽下多少话
  （`HOLD_BACK`）、活泼的时候主动找你的事容易多少（`BOOST`）；傲娇↔直率那一根怎么改它的
  口味（`taste`，只动「还行」的那一档）。一天里陪满 `MIN_DAY_SECONDS`
  （20 分钟）才算相处过的一天。

### 自己起一个 `PetSim`

行为层不依赖 Qt，测试和轨迹脚本都是直接构造它：

```python
PetSim(character=None, variant=None, muted=False, *, config=None, linebook=None,
       sink=None, bus=None, rng=random, clock=time.time, bond=None, mood=None,
       stats=None, story=None, reduced_motion=False, respond=None, memory=None,
       festivals=None, personality=None, collection=None, foods=None, outfit=None)
```

什么都不递也能跑，其余的都按默认值自己建；`rng` 和 `clock` 换掉就能复现一段轨迹。
sink 可以不递（不递就是不出声）；递了的话要有 `say(text)`、`call()`、`purr(level)` 三个方法，
这一轮没有新增的。想让外面的代码知道它的一举一动，递一个 `EventBus` 给 `bus`
（见「监听它的举动」）。
隐私中心删了哪几类数据，把类别递给 `forget_data(categories)`，内存里那一份跟着清掉：认
`bond`、`mood`、`stats`、`story`、`respond`、`memory`、`festivals`、`personality`、
`collection`；对话记录、日志、缓存不归它管，递进来直接跳过。

## 叫声

猫和鸭自带真实录音，其他内置角色（现在是企鹅）的叫声由代码合成。找一个角色的叫声，依次看：

1. **用户自己的录音**：主目录下 `sounds/<角色id>.wav`（想给企鹅换一段录音，就放
   `sounds/penguin.wav`）。
2. **资源包的录音**：`packs/<包id>/sounds/<角色id>.wav`。
3. **随程序发布的录音**：`src/deskling/resources/sounds/<角色id>.wav`（猫、鸭在这里）。
4. **合成**：`audio/synth.py` 里登记的配方（合成过一次的缓存在主目录 `cache/sounds/` 里，
   下回直接放缓存）。

呼噜声也走这几步，只是音色 id 有四个：`purr`（轻）、`purr_mid`（中）、`purr_loud`（响）、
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

猫猫、鸭鸭、企鹅的配方就在 `audio/synth.py` 里（`CAT_MEOW`、`DUCK_QUACK`、`PENGUIN_SQUINK`），
照着调最省事。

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
  带上它此刻的处境（`app.py` 的 `_chat_context`）：该怎么称呼你（你告诉过它名字，
  就是你的名字；没告诉过，按羁绊阶段用一句固定的称呼）、现在是什么心情、最近显出来的
  脾气（`behavior/personality.py` 的 `prompt`，偏向不明显就不带）、在一起几天到了哪个
  阶段、它记得的你说过的事（`behavior/memory.py` 的 `prompt_context`：名字，加上最近
  8 条喜好和要做的事）。这几样是程序自己拼的，角色文件里不用写。
  记忆是原样发给模型服务商的，所以往提示词里多加一样东西之前先想清楚，
  并在[隐私说明](PRIVACY.md)里写明。
- **服务商**：任何 OpenAI 兼容的 `chat/completions` 接口。在设置窗口的「AI 对话」里
  选预设或者填接口地址和模型，或者改 `config.json` 的 `ai` 段。预设表在 `ai/providers.py`
  的 `PROVIDERS`（智谱、DeepSeek、月之暗面、通义千问、OpenAI、Ollama、LM Studio；最后
  两家是本地的，Key 可以不填）。地址和模型名以各家文档为准，预设里的没有联网核对过。
  参数和排错见 [配置说明](CONFIGURATION.md)。
- **对话记录**：每个角色一份，存在主目录的 `chat-history.json`（`ai/history.py`），每个
  角色最多留最近 100 条，单条最多 500 个字。启动时（换了角色也是）把这个角色最近三天里
  的最后 12 条载回来当上下文，接着聊。它和记忆一样会发给模型服务商；隐私中心可以清空。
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
| `pet.outfit_changed` | `slot`（位置）、`accessory`（配饰 id，摘掉是 `None`） | 你给它戴上或摘下一件配饰（主人挑的那一身，节日自己戴的不发） |
| `pet.owner_back` | | 因为你回来而惊醒（它是因为你离开才睡下的） |
| `pet.owner_returned` | `away_sec`（离开了多久）、`tier`（`short` / `medium` / `long` / `day`） | 它发觉你走开过（20 秒以上）又回来了；关掉「回来时迎上来」也照发 |
| `pet.purr_started` | `streak`（一分钟里连着摸到第几次，最多 6） | 开始打呼噜 |
| `pet.purr_stopped` | | 松手，呼噜声开始停下 |
| `pet.focus_changed` | `on` | 进入或退出专注模式（自动判断的和手动开的都算） |
| `pet.pomodoro` | `kind`（`started` / `work_done` / `break_done` / `stopped`）、`remaining`（还剩几秒）、`completed`（一共完成了几个） | 番茄钟开始、干完一段、休息结束、被停掉 |
| `pet.entered` | | 启动时走到了老地方 |
| `pet.exited` | | 谢幕走完，窗口就要隐藏 |
| `pet.story_started` | `beat`（片段 id）、`replay` | 开始放一段剧情，回看也算 |
| `pet.story_ended` | `beat`、`replay`、`skipped`（是不是被打断的） | 一段剧情放完，或者被你打断 |
| `pet.story_cancelled` | `beat` | 一段剧情先搁下了：不算看过，以后还会放 |
| `pet.choices` | `beat`、`options`（`[(id, 文字), …]`）、`timeout`（等几秒） | 剧情停在选项上等你点；猜灯谜也算，这时 `beat` 是 `riddle` |
| `pet.choice_made` | `beat`、`choice`（选了哪个）、`flag`（记下的标记，可能是空的） | 你点了一个选项 |
| `pet.npc` | `npc`（配角 id）、`on`（上场还是退场） | 配角上场、退场 |
| `pet.item_given` | `item`（纪念物 id） | 它送了你一件纪念物 |
| `pet.item_found` | `item`（小东西的 id）、`emoji`、`label`（它叫这个名字） | 它叼回来一件小东西，或者你猜对灯谜赢来一样 |
| `pet.riddle_ended` | `festival`（节日 id）、`answered`（你答没答） | 灯谜到此为止：答完了、到点了、被别的事打断 |
| `pet.clock_shifted` | `seconds`（时针往回跳了多少秒，负数） | 系统时间被往回拨了 |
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
3. 程序里别的代码提供：调 `i18n.register_language("fr", 目录)`，然后把 `config.json`
   的 `ui.language` 设成 `"fr"`。配置里不认识的语言值不会被清洗掉，回退发生在取词的
   时候，所以新语言能活过一次重启。资源包是纯数据、没有入口，带不了界面语言。
4. 语言只管界面。角色的名字和台词是内容，跟着角色文件走，不在翻译范围。

## 加一个配置项

1. `core/config.py` 的 `KNOWN_KEYS` 里登记它（否则会被记成「不认识的配置项」，
   出现在 `--check` 的报告里）。
2. 加到对应的数据类上（`AIConfig` / `BehaviorConfig` / `SleepConfig` / `SoundConfig` /
   `PomodoroConfig` / `UIConfig` / `UpdateConfig` / `PacksConfig`），在解析函数里处理类型和
   取值范围。拿不准的值一律回退默认值，不要抛异常。
3. 想让它出现在设置窗口里，要动三处：`ui/settings.py` 里加一个控件，并在
   `SettingsDialog.values()` 里把控件上的值盖到对应的键上；`core/config.py` 的
   `settings_values()` 里登记这个键（保存时以打开窗口那一刻的配置为底，只拿设置窗口
   管的这几项去盖，别的键原样留着）。设置窗口没有保存按钮，控件一变就沿着这条链写进
   `config.json`，再由 `app.py` 的 `apply_settings` 把新配置应用到正在跑的这只身上。
   不进设置窗口也没关系，那一项只能手改 `config.json`。
4. 更新 `config.example.json` 和 [配置说明](CONFIGURATION.md)。
5. 在 `tests/test_config.py` 里加一条：合法的值、非法的值各试一遍。

## 适配新系统

在 `platform/` 下加一个模块，提供下面这十九个函数，再到 `core/paths.py` 的 `system()` 和
`platform/__init__.py` 的 `_SYSTEM_TO_NAME` 里登记，并把函数名补进
`tests/test_platform.py` 的 `BACKEND_API`：

| 函数 | 做什么 | 做不到的时候 |
|---|---|---|
| `idle_seconds()` | 用户键鼠空闲了多少秒 | 返回 `0.0`，意思是「主人在场」 |
| `screen_locked()` | 屏幕是不是锁着。只回答一个是 / 否 | 返回 `False` |
| `screen_off()` | 显示器是不是睡着了 | 返回 `False` |
| `pet_window_flags(Qt)` | 桌宠窗口的 Qt 窗口标志 | 照抄最接近的系统 |
| `tune_window(widget)` | 窗口显示之后的系统调校，返回是否成功 | 返回 `False` |
| `play_file(path, volume=1.0)` | 异步播放一个 wav，`volume` 是 0 到 1，返回是否成功 | 返回 `False` |
| `play_file_looping(path, volume=1.0)` | 循环播放一个 wav，一直放到 `stop_audio()`；再调一次会先停掉上一段。返回是否成功。现在只给呼噜声用 | 返回 `False`，呼噜声没有声音，其它不受影响 |
| `stop_audio()` | 停掉循环播放；没有在放就是空操作 | 不抛异常就行 |
| `audio_loops_natively()` | 这个平台自己会不会循环。不会的话播放的是一段近一分钟的录音，由 `audio/player.py` 在快放完时再起一段 | 返回 `False` |
| `ui_font_family()` | 界面用的中文字体名 | 返回 `"Noto Sans CJK SC"` |
| `open_file(path)` | 用系统默认程序打开一个文件 | 返回 `False` |
| `autostart_supported()` | 这个系统能不能设置开机自启 | 返回 `False` |
| `autostart_enabled()` | 现在是不是开机自启 | 返回 `False` |
| `set_autostart(enabled)` | 打开或关掉开机自启；成功返回 `None`，失败返回一句说明 | 返回说明 |
| `reduce_motion_enabled()` | 系统开了「减弱动态效果」吗。开着时界面动效只留淡入淡出，桌宠不压扁、眼珠不跟、耳朵不动。要问得快：主窗口每 20 秒问一遍，运行中改了这个开关不用重启 | 返回 `False` |
| `preferred_language()` | 系统界面语言，如 `"zh-Hans-CN"`，给「跟随系统」用 | 返回空串，由 `core/i18n.py` 自己兜底 |
| `hotkey_supported()` | 这个系统能不能登记全局快捷键 | 返回 `False` |
| `hotkey_register(key, mods, handler)` | 登记一个组合键，被按下时调无参的 `handler()`。成功返回 `None`，失败返回原因码 | 返回 `"unsupported"` |
| `hotkey_unregister(key, mods)` | 注销；没登记过也静默 | 不抛异常就行 |

全局快捷键有三个约定，照着写才接得上 `ui/hotkeys.py`：

- `key` 是统一键码：字母和数字用大写 ASCII 码（`ord("A")` 到 `ord("Z")`、`ord("0")` 到
  `ord("9")`），功能键是 300 加序号（F1 是 301，一直到 F12），空格是 32。`mods` 是统一
  修饰键位掩码：Ctrl=1、Alt（macOS 的 Option）=2、Shift=4、Cmd / Win=8。后端自己翻译成
  系统的虚拟键码和修饰键标志。
- 失败的原因码只有三个：`"unsupported"`（这个系统做不到）、`"conflict"`（组合键已经占了：
  自己重复登记的都会报；被别的程序占了的只有 Windows 报得出来，macOS 查不出来，照样
  登记成功）、`"error"`。三个函数都不抛异常。
- `handler` **可能在任意线程被调**，上层负责转回主线程（macOS 上按设计在主线程，Windows 上
  在一条后台接收线程上）。只登记用户自己在设置里写的那几个组合键，不装全局键盘钩子，
  也不记录、不打印任何按键。不带 Ctrl / Alt / Cmd 的裸键各后端都不登记（会把正常打字吞掉）。

这一路是怎么接起来的：动作和组合键的写法在 `ui/hotkeys.py`（现在有三个动作：`come` 叫它过来、
`pat` 摸一下、`chat` 和它聊天），`app.py` 的 `_apply_hotkeys` 按设置登记，`HotkeyManager` 把按下
转成 `triggered` 信号回到主线程，再由 `_on_hotkey` 分派。开关默认是关的，一个也不登记。

三个内置后端各自验证到什么程度，照实说：

- **macOS**：呼噜声的循环播放、音量（`afplay -v`）、锁屏和息屏检测都在真机上试过。
  锁屏只试到「锁着」这一头；亮屏没锁时算没锁，只有测试里的对照，还没在真机上复核。
  全局快捷键只在 macOS 上试过登记、冲突、注销，以及按下后派发到回调；真的按键没有按过。
  「减弱动态效果」的开关在真机上读到过「关着」这一头；开着的那一头、运行中把它打开，
  只有替身的测试。
- **Windows**：循环播放靠 winsound，音量用 `waveOutSetVolume`，锁屏问的是终端服务的
  会话标志，「减弱动态效果」问的是 `SPI_GETCLIENTAREAANIMATION`。都是照文档写的，
  只过了 CI，没有经过真机检验。全局快捷键（`RegisterHotKey`）只有假后端的测试。
- **Linux**：音量只有 `paplay`、`canberra-gtk-play`、`ffplay` 这几个播放器吃这个参数，
  `aplay` 不认，照原声放；读不到锁屏，一律当作没锁；息屏读的是 X11 的 DPMS，Wayland 下
  读不到。都没在真实桌面上验证过。macOS 和 Linux 的播放器自己不会循环，
  所以都是「一段长录音撑着」。全局快捷键不支持，设置里照实说用不了；
  没有跨桌面的「减弱动态效果」开关，一律当没开。

锁屏和息屏是隐私上最敏感的两个函数：只许回答「是 / 否」。系统接口顺带返回的别的信息
（会话里的用户名、域名）不读、不记、不写日志；问不出来或出了错一律返回 `False`。
它们是怎么实现的，要照实写进[隐私说明](PRIVACY.md)。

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
- [ ] 写了剧情：`python scripts/story_check.py` 是 0
- [ ] 动了平台层的代码：哪些系统上真的试过、哪些没有，文档里照实写了
- [ ] 动了羁绊的门槛或点数：跑过 `python scripts/bond_sim.py`，曲线和 `tests/test_bond.py` 对得上
