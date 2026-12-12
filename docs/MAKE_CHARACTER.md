# 做一只新角色

不用改一行代码。一个资源包就是一个文件夹，里面只有 JSON 文件：把它放进主目录的 `packs/`，
在设置里打开开关，右键菜单里就多出一只你做的角色。

这篇教程从一个空文件夹开始，做出示例角色「小石头」：一颗蹲在屏幕边的小石头，话少，坐得住，
身上能长出一株小草。

程序自带的第四只角色「茸茸」（小狐狸）也是这样做出来的，没有为它写过一行代码：尖耳朵、大尾巴、
口鼻都是写出来的。想要一只有耳朵、有尾巴的，照着这篇做完小石头，再加上下面「耳朵、尾巴、口鼻」
那一节说的三段就行。

![小石头的两个形态](assets/tutorial/00-hero.png)

做完你会得到：

- 一只自己的角色，两个形态（青石、雨花石），带中文和英文台词；
- 一段它自己的叫声；
- 一件进了衣柜的配饰。

只需要系统自带的文本编辑器。完整的示例包在仓库的 [`examples/packs/pebble/`](../examples/packs/pebble/)，
卡住了可以打开对照。长着耳朵、尾巴的那一份（小狐狸）也在仓库里：
[`src/deskling/resources/packs/fox/`](../src/deskling/resources/packs/fox/)。

## 先知道两件事

**主目录**是 Deskling 存东西的地方：

| 系统 | 主目录 |
|---|---|
| macOS | `~/Library/Application Support/deskling/` |
| Windows | `%APPDATA%\deskling\` |
| Linux | `~/.config/deskling/` |

**资源包放在主目录的 `packs/` 里**，一个包一个文件夹。下面说的路径都从主目录算起。

截图是在 macOS 上渲染出来的，这份教程也只在 macOS 上试过。别的系统上字体和按钮的样子会不一样，
主目录的位置见上面那张表。

## 第 1 步：找到包目录

1. 右键点它，选「设置…」。
2. 点左边的「资源包」。
3. 点「打开包目录」。这个文件夹还没建的话，它会顺手建好。

![设置的「资源包」页](assets/tutorial/01-packs-page.png)

打开的就是主目录下的 `packs` 文件夹。现在它是空的，所以页面上写着「还没有资源包」。

## 第 2 步：建文件夹，写 pack.json

在 `packs` 里新建一个文件夹，叫 `pebble`。跟着做的话名字先照抄，做完再换成你自己的。
里面新建一个文件 `pack.json`，内容如下：

**文件：`packs/pebble/pack.json`**

```json
{
  "_说明": "示例角色包。author 和 license 是给资源包索引和征集页看的，程序不读；以下划线开头的键都是注释，可以随便写。",
  "schema_version": 1,
  "id": "pebble",
  "name": "小石头",
  "names": {"en": "Pebble"},
  "description": "一颗蹲在屏幕边的小石头。话少，句子短，坐得住。",
  "emoji": "⛰️",
  "author": "Deskling 项目",
  "license": "MIT"
}
```

| 字段 | 必须写吗 | 写什么 |
|---|---|---|
| `id` | 必须 | 包的 id：小写字母开头，后面只能是小写字母、数字、下划线。**必须和文件夹的名字一模一样**。不能用连字符（`-`）、大写字母、空格、中文 |
| `name` | 必须 | 包的名字，显示在设置的列表里 |
| `schema_version` | 写 `1` | 资源包格式的版本。schema 1 已冻结：以后只加字段、不改不删，这个写法不会过时 |
| `names` | 建议写 | 其他语言的名字，比如 `"en": "Pebble"`。不写的话，英文界面下也显示 `name` |
| `description` | 建议写 | 一句话，显示在名字下面 |
| `emoji` | 可以不写 | 列表里排在名字前面的图标，不写是一个拼图 |
| `author` | 投稿时要写 | 作者，索引里署名用它 |
| `license` | 投稿时要写 | 许可的名字，比如 `MIT` |
| `_` 开头的键 | 随意 | 备注，写给人看的，程序不读 |

JSON 的写法只有一种，写错一个字符整个文件就读不出来：外层是花括号，键和值都用英文双引号
（不能是中文引号），同一层的两项之间用逗号隔开，最后一项后面不能多一个逗号，里面不能写注释。
文件存成 UTF-8。写错了也不要紧：「资源包」页里它会用红字写着第几行第几列、多半是什么毛病。

保存以后重新打开设置窗口，回到「资源包」页，它就列出来了：

![包出现在列表里](assets/tutorial/02-pack-listed.png)

这时它还只是一个名字：角色还没写。

## 第 3 步：写角色文件

做完这一步，包里是这样的（后两项是可选的）：

```text
packs/
└── pebble/
    ├── pack.json
    ├── characters/
    │   └── pebble.json      角色：造型、形态、台词
    ├── voices/
    │   └── pebble.json      叫声（可选）
    └── accessories/
        └── pebble_sprout.json   配饰（可选）
```

在 `pebble` 里新建文件夹 `characters`，里面新建 `pebble.json`。**文件名就是角色 id**，
规矩和包 id 一样，还不能和已有的角色重名（`cat`、`duck`、`penguin`、`fox`，以及这个示例用的
`pebble`）。

整份文件如下，比较长。先原样存好，再往下看每一段是什么：

**文件：`packs/pebble/characters/pebble.json`**

```json
{
  "_说明": "小石头：一颗蹲在屏幕边的小石头。造型只有「团子」一种模板，这里把脚和肚皮关掉、身子压扁，让它看起来像一块石头。想照着做一只自己的，见 docs/MAKE_CHARACTER.md。",
  "name": "小石头",
  "names": {"en": "Pebble"},
  "emoji": "⛰️",
  "catchphrase": "咚",
  "persona": "一颗蹲在屏幕边的小石头。话少，句子短，说得慢。不着急，也不催人，只说凉、重、稳这些摸得着的事，偶尔用石头开玩笑，句尾常带「咚」。",
  "template": {
    "body": {"rx": 45, "ry": 24, "cy": 76},
    "colors": {
      "out": [60, 72, 90],
      "body_top": [190, 204, 218],
      "body_bot": [118, 136, 158],
      "blush": [234, 150, 160],
      "eye": [40, 48, 64],
      "belly": [214, 224, 234],
      "foot": [104, 120, 142]
    },
    "eyes": {"dx": 11, "dy": 1, "rx": 3.8, "ry": 4.6},
    "mouth": "dot",
    "blush": {"show": true, "dx": 17, "dy": 8},
    "belly": false,
    "feet": false
  },
  "variants": [
    {"id": "m", "name": "青石", "names": {"en": "Bluestone"}, "palette": {}},
    {
      "id": "f",
      "name": "雨花石",
      "names": {"en": "Flowerstone"},
      "palette": {
        "out": [128, 92, 62],
        "body_top": [240, 214, 176],
        "body_bot": [204, 156, 112],
        "blush": [240, 140, 130],
        "eye": [74, 46, 36],
        "belly": [250, 232, 200],
        "foot": [184, 142, 100]
      },
      "decor": ["lashes", "bow"]
    }
  ],
  "lines": {
    "zh": {
      "greeting": "咚。小石头来了",
      "idle": [
        "咚。",
        "今天也很凉",
        "我坐得住",
        "这边晒得到太阳",
        "键盘声像下雨",
        "搬不动我吧",
        "我有的是时间",
        "坐累了靠靠我",
        "鼠标垫挺软",
        "我又重了一点",
        "稳得很",
        "窗外的风停了",
        "我替你压着桌角",
        "摸摸我，凉的",
        "影子挪了一格",
        "屏幕的光暖暖的",
        "石头不滚，只坐着",
        "你忙你的，我看着",
        "晒得热热的了"
      ],
      "land": ["咚。", "很稳", "落地无声", "纹丝不动"],
      "sleep": ["Zzz…", "石头也要歇歇", "先躺一会儿"],
      "wake": ["嗯？", "醒着呢", "一直都在", "没睡，只是闭眼"],
      "owner_back": ["你回来了", "座位给你留着", "我一直坐这儿", "咚。是你呀"],
      "come": ["来了，慢一点", "滚过来了"],
      "morph": ["咚！换个样子", "石头翻了个面"],
      "morph_variant": ["翻好啦", "另一面也挺好"],
      "bye": ["我先坐回去了", "下次见", "滚回老地方"],
      "timed": {
        "morning": ["早安，太阳晒到我了", "早上的桌面有点凉"],
        "afternoon": ["影子挪到这边了", "午后的光很软"],
        "evening": ["灯开了，石头也亮", "天黑了，我还在"],
        "late_night": ["夜里我替你守着", "夜深了，我陪你"],
        "monday": ["周一，我先坐稳", "周一的石头最沉"],
        "friday": ["周五，可以松一点了", "周五的桌面很轻"],
        "weekend": ["周末，石头睡个懒觉", "周末的桌面真安静"]
      },
      "mood": {
        "calm": ["这样待着就很好", "心里很平"],
        "happy": ["今天轻了一点点", "石头也会开心"],
        "sleepy": ["眼皮像石头", "先眯一会儿"],
        "excited": ["石头蹦了一下", "心跳快了半拍"],
        "curious": ["那边有声音", "有东西滚过来了"],
        "sulking": ["哼，先不看那边", "揉一揉就好"]
      },
      "personality": {
        "clingy": ["往你那边挪一点", "挨着桌腿坐"],
        "independent": ["石头自己待着也行", "我去窗台坐会儿"],
        "lively": ["今天滚了两圈", "石头也坐不住"],
        "quiet": ["不说话，也在", "安静地坐着"],
        "tsundere": ["才不是特意坐这儿", "哼，才不稀罕"],
        "direct": ["你回来，我高兴", "石头想你了"]
      },
      "feed": {
        "love": ["脆的，好吃", "石头牙口好"],
        "ok": ["咽得下去", "味道还行"],
        "no": ["石头不吃辣", "这个太软了"],
        "full": ["肚子满了，圆了", "再吃就滚不动了"],
        "tsundere": ["这口先凑合", "换一样行吗"],
        "direct": ["好吃就是好吃", "再来一口"]
      }
    },
    "en": {
      "greeting": "Thunk. I'm in",
      "idle": [
        "Thunk.",
        "Cool today.",
        "I sit well.",
        "Sun on my side",
        "Taps like rain",
        "Can't lift me",
        "I've got time.",
        "Lean on me.",
        "Soft mousepad.",
        "Heavier today",
        "Steady.",
        "Wind stopped.",
        "A light wind",
        "Desk stays put",
        "Feel how cool",
        "Shadow moved",
        "Screen's warm",
        "Still here.",
        "I don't roll",
        "Nice view here",
        "Here if needed",
        "Sun-warm stone"
      ],
      "land": ["Thunk.", "Solid.", "Landed quiet", "Didn't budge"],
      "sleep": ["Zzz…", "Stones nap too", "Lying a bit"],
      "wake": ["Hm?", "I'm up.", "Wide awake.", "Wasn't asleep"],
      "owner_back": ["You're back.", "Seat's saved", "Never moved", "Thunk. You."],
      "come": ["Coming. Slowly", "Rolling over"],
      "morph": ["Thunk! New me", "Flipped over"],
      "morph_variant": ["Flipped.", "Nice this side"],
      "bye": ["To my spot", "See you", "Rolling home"],
      "timed": {
        "morning": ["Sun's on me", "Desk's cool"],
        "afternoon": ["Shadow's here", "Soft light now"],
        "evening": ["Lamp's on", "Dark out"],
        "late_night": ["Keeping watch", "Me too."],
        "monday": ["Heavy Monday", "I sit tight"],
        "friday": ["Friday at last", "Light desk day"],
        "weekend": ["Weekend. Slow", "Quiet weekend"]
      },
      "mood": {
        "calm": ["Sitting. Nice.", "All settled"],
        "happy": ["Light today", "Stones smile"],
        "sleepy": ["Heavy eyelids", "A tiny nap"],
        "excited": ["I hopped!", "Thump thump"],
        "curious": ["What's that?", "A thing rolled"],
        "sulking": ["Hmph.", "Pat fixes it"]
      },
      "personality": {
        "clingy": ["Closer to you", "Near your desk"],
        "independent": ["Fine on my own", "To the sill"],
        "lively": ["Rolled twice", "Restless today"],
        "quiet": ["Not talking", "Just sitting"],
        "tsundere": ["Not waiting", "Who wants pats"],
        "direct": ["Back? I'm glad", "Missed you"]
      },
      "feed": {
        "love": ["Crunchy. Good.", "Strong teeth"],
        "ok": ["Goes down", "Not bad"],
        "no": ["No spice", "Too soft"],
        "full": ["Round and full", "Can't roll now"],
        "tsundere": ["It'll do", "Another one?"],
        "direct": ["Good is good", "One more bite"]
      }
    }
  }
}
```

文件开头的 `name`、`names`、`emoji` 是它的名字；`catchphrase` 是口头禅；
`persona` 是它的自我介绍，开 AI 问答时用。下面四段是重点。

### 造型：`template`

![小石头各部分的参数](assets/tutorial/03-first-look.png)

造型只有一种模板：一个软软的椭圆身子，加一张脸；想要的话再长出尖耳朵、大尾巴和一小块口鼻
（见下面「耳朵、尾巴、口鼻」）。小石头把脚和肚皮关掉、身子压扁，
看起来就像一块石头。能调的是这几样：

| 键 | 能写什么 | 默认 | 管什么 |
|---|---|---|---|
| `body.rx` / `body.ry` | 18–48 / 10–40 | 36 / 27 | 身子的半宽、半高 |
| `body.cy` | 50–92 | 70 | 身子中心离地面多高（地面是 100） |
| `eyes.dx` / `eyes.dy` | 4–24 / −8–8 | 9 / −2 | 两只眼睛隔多远、比身子中心高多少 |
| `eyes.rx` / `eyes.ry` | 2–10 / 2–12 | 5.2 / 6.6 | 眼睛的大小 |
| `mouth` | `omega`、`dot`、`smile` | `omega` | 嘴型 |
| `blush.show` / `blush.dx` / `blush.dy` | 开关 / 8–32 / 0–15 | 开 / 18 / 7 | 有没有腮红、腮红离眼睛多远 |
| `belly`、`feet` | `true` 或 `false` | 开 | 肚皮的浅色块、两只小脚 |
| `ears`、`tail`、`snout` | 各是一段，见下面 | 不画 | 尖耳朵、大尾巴、口鼻。不写就没有 |
| `colors.*` | 每个颜色三个 0–255 的数 | 一套米白 | 描边和各处的颜色 |

范围外的数会被拉回范围内，不是数字的会换回默认值，「资源包」页里它名字下面的红字都会写出来
（见第 4 步）。
`colors` 能写的键是 `out`（描边）、`body_top` 和 `body_bot`（身子上、下的渐变）、`blush`（腮红）、
`eye`（眼睛）、`belly`（肚皮）、`foot`（脚），还有耳朵尾巴那三样的：`ear_in`（耳窝）、
`tail_tip`（尾巴尖）、`nose`（鼻头）。

![嘴型、脚和肚皮、眼睛、身形的对照](assets/tutorial/06-shapes.png)

键名要照表写。写错了那一项不生效，不过红字里会写着「template.eyes 里不认识的键已忽略」。

想边改边看，先把第 4 步的开关打开：每改一次文件，把开关关掉再打开，它就按新文件重画。

### 耳朵、尾巴、口鼻（可选）

![小狐狸的耳朵、尾巴、口鼻](assets/tutorial/12-parts.png)

想要它不只是个团子，`template` 里再写三段：`ears` 长出两只尖耳朵，`tail` 身后翘起一条大尾巴，
`snout` 嘴上面多一小块口鼻和一个鼻头。不写就没有。程序自带的小狐狸就是团子加上这三段。

三段都写在 `template` 里面，和 `body`、`eyes` 并列。下面就是小狐狸写的值，整份文件在仓库的
`src/deskling/resources/packs/fox/characters/fox.json`：

```json
{
  "ears": {"dx": 0.6, "h": 16, "w": 7.5, "tilt": 20, "shift": 0.1},
  "tail": {"len": 36, "w": 12, "lift": 15, "curl": 0.6, "tip": 0.25},
  "snout": {"w": 9, "h": 6.6}
}
```

只写 `"ears": true` 就是「要耳朵，都按默认」，尾巴、口鼻一样。每一段能写的键：

| 键 | 能写什么 | 默认 | 管什么 |
|---|---|---|---|
| `ears.dx` | 0.2–0.9 | 0.6 | 两只耳朵隔多远（按身子半宽算，0.9 是快到身子的两边了） |
| `ears.h` | 5–26 | 16 | 耳朵竖起来多高 |
| `ears.w` | 3–13 | 7.5 | 耳根多宽（半边） |
| `ears.tilt` | −10–50 | 20 | 往外张开多少度：0 是竖直的，负数往里收 |
| `ears.shift` | −0.3–0.3 | 0.1 | 耳朵连同脸偏离身子中线多远（按身子半宽算，正数朝右） |
| `tail.len` | 12–60 | 36 | 从身子里伸出去多长 |
| `tail.w` | 3–18 | 12 | 最粗的地方多粗（半边） |
| `tail.lift` | 0–85 | 15 | 尾巴根翘起来多少度：0 是平的，数字越大越往上翘 |
| `tail.curl` | 0–1 | 0.6 | 尾巴尖往上勾多少 |
| `tail.tip` | 0–0.6 | 0.25 | 末端多大一截换成 `tail_tip` 那个颜色 |
| `snout.w` | 3–16 | 9 | 口鼻多宽（半边） |
| `snout.h` | 2–9 | 6.6 | 口鼻多高（半边） |

这三样不用自己量位置，程序都替你办了：

- 有耳朵的，脸落在两只耳朵的正中间，帽子、眼镜也落在耳朵之间；没有耳朵的脸偏右一点，像朝右看。
- 尖不会戳出画面：耳朵写得太高会悄悄变矮，尾巴太长、太靠下的悄悄缩短、往上挪，都不写红字。
  想要竖得高的大耳朵，把身子写矮一点（`body.ry` 小些、`body.cy` 大些）。
- 过节戴的红围巾、衣柜里的小领结落在嘴底下，不挡眼睛；叼东西、吃东西脸沉下去的时候，
  嘴缩到它们后面，眼睛不会。前提是嘴底下挂得下带子：`body.ry` 减去 `eyes.dy` 不小于 28 就挂得下
  （默认身形是 27 减 −2，小狐狸是 26 减 −3，都是 29）。挂不下的（身子矮、眼睛靠下，小石头是
  24 减 1），红围巾是画的时候按轮廓估的，低头吃东西会压到眼睛下沿；小领结落在头顶上，不在嘴底下。
- 尾巴会跟着动作摇：平时轻轻晃，散步、跳舞摇得大。「抖耳朵」抖的就是这两只耳朵。

做完小石头想直接要一只狐狸的，也可以把仓库里的 `src/deskling/resources/packs/fox/` 整个文件夹
拷进主目录的 `packs/`，改成你自己的，比如叫 `kit`：文件夹改名 `kit`；`pack.json` 里的 `id` 改成
`kit`；`pack.json` 和 `characters/fox.json` 里的 `name` 换成你取的名字；`characters/fox.json`、
`voices/fox.json` 两个文件改成 `kit.json`。台词、自我介绍（`persona`）也记得换成你自己的。
再到设置里打开它。角色 id 不能还叫 `fox`：程序里已经有一只了，红字写着
「角色 id 'fox' 已经有了，换一个文件名」。

### 形态：`variants`

![青石和雨花石](assets/tutorial/08-variants.png)

`variants` 是它的几个样子，在右键菜单的「形态」里切换（领养的小窗里一只形态一格，头一回
就能挑）。每一项：

| 键 | 写什么 |
|---|---|
| `id` | 形态 id，小写字母或数字，最多 16 个。存档里记的是它 |
| `name`、`names` | 形态的名字 |
| `palette` | 只写要换的颜色，叠在 `template.colors` 上面。写 `{}` 就是和基础配色一样 |
| `decor` | 小装饰，可以写 `bow`（头顶蝴蝶结）、`lashes`（睫毛）、`collar`（挂在嘴底下的项圈，趴着的时候不画） |

不写 `variants` 的话，程序自动补一个和角色同名的形态。

戴上项圈，嘴底下得留出地方：脸写得靠下的话，这一形态的脸会往上挪一点。身子太矮实在挂不下的，
这项圈不画，红字里写着「项圈挂不下」。

给猫猫、鸭鸭、企鹅添配色是另一种写法：在包里另建 `variants/<角色id>.json`。那种文件只认这三只，
程序自带的小狐狸和这里做的模板角色都不认它。想给小狐狸换个样子，把它的包拷一份改成自己的
（见上面「耳朵、尾巴、口鼻」）。

### 台词：`lines`

`zh` 是中文，`en` 是英文。`en` 可以不写，不写的话英文界面下它说的还是这些中文。
每一栏是一个列表，`greeting` 除外，它只有一句：

| 栏目 | 什么时候说 |
|---|---|
| `greeting` | 启动时它走进来说的那句 |
| `idle` | 平时闲逛、发呆时自言自语。写得最多的一栏 |
| `land`、`sleep`、`wake`、`owner_back` | 落地、入睡、睡醒、因为你回来而醒 |
| `come`、`morph`、`morph_variant`、`bye` | 被叫过去、变身、换形态、退出前道别 |
| `timed` | 分时段：`morning`、`afternoon`、`evening`、`late_night`，分日子：`monday`、`friday`、`weekend` |
| `mood` | 分心情：`calm`、`happy`、`sleepy`、`excited`、`curious`、`sulking` |
| `personality` | 分脾气：`clingy`、`independent`、`lively`、`quiet`、`tsundere`、`direct` |
| `feed` | 喂它吃东西：`love`、`ok`、`no`、`full`、`tsundere`、`direct` |

后三栏里面再分小栏，每个小栏是一个列表，比如 `"timed": {"morning": ["…", "…"]}`。
小栏不必写全。

**`greeting` 和 `idle`、`land`、`sleep`、`wake`、`owner_back` 这五栏必须写，各至少一句。**
少了哪一栏，角色都装不上，红字里写着「台词 lines.wake 不能为空」这样的原因。别的栏目可以整栏不写。

怎么写这些话：

- **一句不超过 14 个字**，标点和空格都算。
- **不催、不责怪、不卖惨。** 说看得见、摸得着的事：小石头说的是凉、重、稳，句尾常带「咚」。
- 栏目名要和上表一字不差。写错的栏目不会报错，只是那一栏不出现。
- `idle` 写十几句就够用，同一句不要出现两次。

![它说出 idle 里的一句](assets/tutorial/07-bubble.png)

怎么写出它的味道，看[设计理念](design/PRINCIPLES.md#台词怎么写)。

### 叫声（可选）：`voices`

什么都不写，它就是一只安静的角色。想要叫声，有两种办法：

- **录一段**：在包里建 `sounds/pebble.wav`，放一段录音。
- **用配方合成**：在包里新建文件夹 `voices`，里面新建 `pebble.json`：

**文件：`packs/pebble/voices/pebble.json`**

```json
{
  "_说明": "小石头的叫声：两声闷闷的「咚、咚」，像石头碰石头。keys 是关键帧 [第几秒, 音高Hz, 响度0到1, 共振峰1, 共振峰2, 共振峰3]；syllables 是每一声从第几秒开始、多响。数值是照着这个说法调的。",
  "keys": [
    [0.0, 96, 0.05, 260, 760, 1500],
    [0.012, 104, 1.0, 300, 820, 1600],
    [0.04, 98, 0.7, 260, 700, 1400],
    [0.09, 90, 0.3, 220, 600, 1200],
    [0.15, 84, 0.0, 200, 500, 1000]
  ],
  "tilt": 0.8,
  "breath": 0.03,
  "jitter": 0.004,
  "q": 5.0,
  "gains": [1.0, 0.5, 0.2],
  "syllables": [[0.0, 1.0], [0.24, 0.85]]
}
```

`keys` 是关键帧，每一帧是 `[第几秒, 音高Hz, 响度0到1, 共振峰1, 共振峰2, 共振峰3]`，两帧之间自动过渡。
`syllables` 是每一声从第几秒开始、有多响。想调，先改音高（数字大更尖，小更闷）和 `syllables`。

![小石头叫声的波形](assets/tutorial/09-voice.png)

包里的文件只在打开开关那一下读一遍。改了配方，要把开关关掉再打开（或者重启）才生效。

### 配饰（可选）：`accessories`

包里还能声明进衣柜的配饰，用几个几何图形拼出来，不用画图。在 `pebble` 里新建文件夹
`accessories`，里面新建 `pebble_sprout.json`：

**文件：`packs/pebble/accessories/pebble_sprout.json`**

```json
{
  "_说明": "小石头身上的一株小草：图元的坐标都相对落点（右、下为正）。包里声明的配饰进衣柜，每只角色都能挑：pieces 给没单独画过的角色，characters 里给自己的角色量一次落点。",
  "id": "pebble_sprout",
  "slot": "head",
  "follow": "head",
  "z": 15,
  "zh": "一株小草",
  "en": "Little sprout",
  "icon": "🌱",
  "offset": [-10, 4],
  "pieces": [
    {"kind": "line", "points": [[0, 1], [0.6, -6.5]], "stroke": "green_dark", "width": 2.0},
    {"kind": "ellipse", "at": [-4.2, -8.0], "r": [4.4, 2.6], "rotate": -28, "fill": "green"},
    {"kind": "ellipse", "at": [4.6, -9.8], "r": [4.2, 2.5], "rotate": 24, "fill": "green"}
  ],
  "characters": {
    "pebble": {"anchor": [48, 54.5]}
  }
}
```

| 字段 | 写什么 |
|---|---|
| `id` | 配饰 id，不能和已有的配饰重名。程序认的是这一栏，文件名照它起就好 |
| `slot` | 戴在哪：`head` 头上、`face` 架在眼睛上、`neck` 脖子上、`back` 背在身后。同一个位置同时只能戴一件 |
| `follow` | 跟着什么动：帽子这类写 `head`，头怎么点都跟着；围巾这类写 `neck`，头低下去才跟着挪；背包这类写 `body`，只跟身子；钉在原地的写 `none` |
| `z` | 画的前后：数字大的画在上面。同一个位置撞了两件，数字大的留下 |
| `zh`、`en` | 衣柜里的名字，中文、英文都得写，缺一个装不上 |
| `icon` | 名字前面的小图标，可以不写 |
| `unlock` | 怎么才算是「有了」。不写就是一直都有 |
| `pieces` | 图元，画的是给所有角色的样子 |
| `offset` | 落点再挪多少，`[往右, 往下]` |
| `characters` | 给某个角色单独量落点、改大小。键是角色 id，`anchor` 是 `[x, y]` |

**图元**的坐标都相对落点，向右、向下为正。有五种：

| `kind` | 画什么 | 要写的键 |
|---|---|---|
| `ellipse` | 椭圆，`at` 是圆心 | `at`、`r`（横向、纵向的半径） |
| `rect` | 圆角矩形，`at` 是中心 | `at`、`r`（宽、高），圆角 `radius` 可不写 |
| `poly` | 多边形，顶点依次连起来 | `points` |
| `line` | 折线，只描边 | `points` |
| `arc` | 弧线，只描边 | `at`、`r`（横向半径、纵向半径、起始角、跨度） |

`fill` 是填充色，`stroke` 是描边色，`width` 是描边多粗，`rotate` 是转多少度。
颜色可以写名字（`green`、`outline`、`paper` 这些）、`#rrggbb`，或者 `@out` 这样的写法，
意思是「用这个角色自己的描边色」。

**落点**怎么找：角色站在一张宽 162、高 122 的画面里，脚底的地面是 `y = 100`，身子的中轴是
`x = 62`。小石头的落点 `[48, 54.5]` 就是中轴往左 14、石头顶上。不知道该填多少，先随便写一个，
看看它戴在了哪儿，再一点一点挪。

猫猫、鸭鸭、企鹅不用量：戴在头顶的配饰落在它们各自的帽檐上，鸭鸭身上的自动小一号。
模板捏的角色自己算。只有你的角色要单独量，所以上面 `characters` 里只写了 `pebble`。

配饰不是某一个角色专属的：进了衣柜，每只角色都能挑，`pieces` 是给所有角色的通用样子。
想让它在你的角色身上戴得正，就在 `characters` 里给它写落点。

打开以后，右键点它，选「给它打扮」，点到「头上」：

![衣柜里的小草](assets/tutorial/10-accessory.png)

包里的配饰排在「头上」这一页的最后，屏幕矮的话要往下翻。

过节那几天，同一个位置由节日的那一件做主（圣诞帽、小灯笼、红围巾），自己挑的先收起来，
过完节自己回来。

## 第 4 步：打开开关

文件都写好以后，打开设置窗口，到「资源包」页，打开这个包的开关。立刻生效，不用重启。

![打开开关](assets/tutorial/04-switch-on.png)

以后再改包里的文件，要把开关关掉再打开（或者重启），它才会重新读。

**哪儿写错了，这个包的下面会用红字写出来。** 比如角色文件里忘了写 `wake` 那一栏台词：

![包的下面用红字写着哪儿错了](assets/tutorial/11-pack-problem.png)

一个包一次最多写三条，毛病多的去「诊断信息」里看整份的：设置窗口的「常规」页，「文件」那一行，
点「诊断信息」。它会生成主目录里的 `check-report.txt` 并打开。装好了是这样，「角色」那一行里有
你的角色：

```text
资源包: 1（小石头）
角色: cat(m/f)，duck(m/f)，penguin(m/f)，fox(m/f)，pebble(m/f)
```

没装上时，「资源包」那一行下面会多出带 ⚠ 的说明。比如 `id` 和文件夹名写得不一致：

```text
资源包: 没有（有的话放进主目录的 packs 文件夹，再到设置里启用）
  ⚠ 资源包 pebble 没装：包 id 'pebble' 和目录名 'peble' 不一致
角色: cat(m/f)，duck(m/f)，penguin(m/f)，fox(m/f)
```

从源码运行的，在终端里敲 `./run.sh --check` 也是一样的内容。

## 第 5 步：在右键菜单里选它

右键点它，选「角色」，菜单里就有它了：

![右键菜单里的新角色](assets/tutorial/05-menu.png)

选上它，它就换过来了，换的时候说的是 `morph` 里的一句；`greeting` 是启动时走进来说的那句。
「形态」里切换形态；「改名字…」里给它起个名；「给它打扮」里能挑配饰，连同你包里写的那一件。

## 出问题了怎么办

先看「资源包」页里这个包下面的红字，它写着是哪个文件、哪儿不对。看不明白，或者那里什么都没写，
再按第 4 步说的点「诊断信息」。

| 现象 | 多半是 |
|---|---|
| 「资源包」页里看不到它 | 没放进主目录的 `packs` 文件夹；或者多套了一层（`packs/pebble/pebble/pack.json` 是错的）。放好之后要重新打开设置窗口 |
| 看得到，名字却是一串英文 | `pack.json` 里没写 `name` |
| 开关打开了，什么都没出现 | `pack.json` 有问题，整个包被跳过，红字写着原因。最常见的是 `id` 和文件夹名不一样、JSON 写坏了 |
| 红字写着「不是合法的 JSON（第 N 行第 M 列：…）」 | 那个文件的第 N 行写坏了，括号里说了多半是什么：多了一个逗号、少了逗号、用成了中文引号 |
| 红字写着「不是 UTF-8 编码」 | 存文件的时候没选 UTF-8。另存为，编码选 UTF-8 |
| 红字写着「角色文件名 … 不合法，跳过」 | 文件名里有大写、连字符或中文。文件名就是角色 id |
| 红字写着「角色 id … 已经有了，换一个文件名」 | 和已有的角色重名了（`cat`、`duck`、`penguin`、`fox`，或者别的包里的角色），换一个文件名 |
| 红字写着「和随程序发布的内置包撞了 id」 | 包的 `id` 用了 `fox`。改 `pack.json` 里的 `id` 和文件夹名 |
| 红字写着「角色 … 不存在或不支持声明式形态，已跳过」 | `variants/` 里那份文件的名字不是 `cat`、`duck`、`penguin`。这里做的模板角色不认这种文件 |
| 红字写着「缺少 lines.zh 段」 | 角色文件里没有中文台词那一段，或者把 `zh` 写成了别的 |
| 红字写着「台词 lines.wake 不能为空」 | 必须写的那几栏台词少了一栏（`greeting`、`idle`、`land`、`sleep`、`wake`、`owner_back`），补上 |
| 身形、眼睛怎么改都一个样 | 键名写错了，那一项用了默认值，红字里写着是哪一个键。照着上面的表一字不差地写 |
| 红字写着「嘴型 … 不认识」「不认识的键已忽略」 | 只是某一项写错，角色照常出现，那一项用了默认值 |
| 红字写着「超出范围，已夹到」「不是数字」 | 数写大了、写小了或者不是数，程序换成了范围内最近的数（或默认值） |
| 红字写着「项圈挂不下」 | 这一副身形太矮，`collar` 没有画。把 `body.ry` 调大一点，或者去掉这项装饰 |
| 红字写着「unlock.first … 不认识」 | 配饰的 `unlock` 里写了一个程序里没有的「第一次」。这件现在成了「一直都有」，能写哪些见[扩展规范](EXTENSION.md#资源包) |
| 红字写着「还有 N 条」 | 这个包毛病多，设置里只写前三条。整份的在「诊断信息」里 |
| 改了包里的文件，它没变 | 包只在打开开关那一下读。把开关关掉再打开 |
| 衣柜里找不到包里的配饰 | 它排在「头上」这一页的最后，往下翻；开关没打开的话包里的什么都不会出现 |
| 过节时头上戴的不是自己挑的那件 | 这几天同一个位置由节日的那一件做主，过完节就回来了 |

## 接下来

- 把小石头改成你自己的：换个造型、换套颜色、写它自己的话。角色的规矩见[角色征集](COMMUNITY.md)。
- 想要一只有耳朵、有尾巴的：看上面「耳朵、尾巴、口鼻」，整份文件在仓库的
  [`src/deskling/resources/packs/fox/`](../src/deskling/resources/packs/fox/)。
- 做完了想给别人用：看[官方资源包索引](PACKS.md)，那里写了怎么登记。
- 包里还能写什么（给猫猫、鸭鸭、企鹅添配色，换台词，换叫声），见[扩展规范](EXTENSION.md#资源包)。
