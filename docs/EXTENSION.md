# 扩展规范

这份文档回答一个问题：想让这只桌宠多一点什么，该从哪里下手。

| 想扩展什么 | 在哪里做 |
|---|---|
| 加一只宠物 | `characters/` 下新增一个文件 |
| 给宠物加形态（配色、装饰） | 角色文件里的 `variants` |
| 加动画、表情 | `render/poses.py` + 角色的绘制函数 |
| 改台词、加台词 | 角色文件，或主目录的 `lines/<角色id>.txt` |
| 叫声 | `audio/synth.py` 里的合成配方，或者一个 wav |
| AI 的人设、口癖 | 角色文件里的 `persona`、`catchphrase` |
| 换模型服务商 | 设置窗口的「AI 对话」，或 `config.json` 的 `ai` 段 |
| 加一种界面语言 | `core/i18n.py`，或插件里调 `register_language` |
| 监听它的一举一动 | `core/events.py` 事件总线 |
| 加配置项 | `core/config.py`，再到设置窗口里加上 |
| 适配新系统 | `platform/` |

台词包、角色包、插件这些都还没做，也没有稳定的接口。想往这些方向做，先开个 issue 聊。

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
        id="mochi",  # 小写字母、数字、下划线；存档、台词文件、叫声文件都用它
        name="团子",  # 菜单里显示的名字（默认名，中文）
        names={"en": "Mochi"},  # 可选：其它语言的显示名，缺的语言回退 name
        emoji="🍡",
        variants=(Variant("m", "白团子", PAL, {"en": "White Mochi"}),),
        draw=draw,
        lines=Lines(
            idle=("啾~", "软软的"),  # 平时闲逛
            land=("啾！",),  # 落地
            sleep=("Zzz…",),  # 入睡
            wake=("啾？",),  # 睡醒
            owner_back=("你回来啦！",),  # 主人回来
            greeting="啾~ 团子来啦",  # 启动见面
            # 还有可选的 come / morph / morph_variant（过来、变身、换形态的回应），
            # 不填就变身的那些时刻不说话；配台词见下面的「台词」一节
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
- 所有状态、所有形态的帧都会在启动时渲染一遍，**任何一帧抛异常，程序都起不来**。
  写完一定跑 `make preview`。
- 公共部件在 `render/parts.py`（眼睛、腮红、四肢、蝴蝶结、项圈、睫毛），
  基础图形在 `render/primitives.py`（画笔、渐变、椭圆、贴纸块）。

### 登记时会检查什么

`register()` 发现下面的情况会直接报错，省得带着问题启动：

- `id` 不是小写字母、数字、下划线，或者以数字开头。
- 一个形态都没有，或者形态 id 重复。
- `idle` / `land` / `sleep` / `wake` / `owner_back` 任何一栏台词是空的，`greeting` 是空白。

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

## 台词

台词是内容，不写在代码里。每个角色的台词在
`src/deskling/resources/lines/<角色id>.json` 的语言方案里：一种语言一段，
按 `ui.language` 取词，缺的语言回退中文。切换语言立刻生效，它嘴里的下一句话
就是新语言的。

```json
{
  "zh": {"greeting": "嘎~ 鸭鸭游来啦", "idle": ["嘎~", "嘎嘎~"], "land": [], "sleep": [], "wake": [], "owner_back": [], "come": ["这就来~"], "morph": ["嘎！变身鸭鸭~"], "morph_variant": ["变身完成~"]},
  "en": {"greeting": "Quack~ Duck is swimming in", "idle": ["Quack~"], "land": [], "sleep": [], "wake": [], "owner_back": [], "come": ["Coming!"], "morph": ["Quack! Duck mode!"], "morph_variant": ["Morph complete~"]}
}
```

各栏对应什么时候说：`idle` 闲逛自言自语、`land` 落地、`sleep` 入睡、`wake` 睡醒、
`owner_back` 主人回来、`come` 收到「过来」指令、`morph` 变身成另一个角色
（说的是新角色的话）、`morph_variant` 换形态。后三栏是可选的，空着就是
不说话；内置角色都配齐了。

三层，从固定到自由：

1. 资源目录里的语言方案（上面的 JSON）：角色的底子。文件坏了角色在登记时就报错，
   不会哑着上屏。
2. 主目录下的 `lines/<角色id>.txt`：用户自己写的，或每日台词生成出来的。一行一句，
   保存后约 20 秒生效，只覆盖 `idle`（平时闲逛）那一栏，不分语言。
3. 主目录下的 `lines.txt`：所有角色共用，是旧版的写法，仍然认。角色自己的文件优先。

写台词的几条原则，来自 [设计理念](design/PRINCIPLES.md)：

- 中文一句不超过 14 个字；英文一句不超过 30 个字符左右。气泡最多排三行，长了会被截断。
- 说具体的事，不说空话。「键盘好暖和」比「要加油哦」好。
- 可以带点程序员的梗，但别每句都是。
- 不催、不责怪、不卖惨。你离开三天，它不会说你抛弃了它。
- 每种语言都要有自己的声线（见 PRINCIPLES.md 的声线表），英文不是中文的直译。

## 叫声

猫和鸭自带真实录音，其他内置角色的叫声由代码合成。找一个角色的叫声，依次看：

1. **用户自己的录音**：主目录下 `sounds/<角色id>.wav`。
2. **随程序发布的录音**：`src/deskling/resources/sounds/<角色id>.wav`（猫、鸭在这里）。
3. **合成**：`audio/synth.py` 里登记的配方。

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
  和每日台词的生成提示词（`ai/chat.py`、`ai/daily_lines.py`）。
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

1. `core/config.py` 的 `KNOWN_KEYS` 里登记它（否则会被当成「不认识的配置项」报出来）。
2. 加到对应的数据类上（`AIConfig` / `BehaviorConfig` / `SleepConfig`），在解析函数里处理类型和取值范围。
   拿不准的值一律回退默认值，不要抛异常。
3. 想让它出现在设置窗口里，就到 `ui/settings.py` 加一个控件，并把它加进 `settings_values()`。
   没加进去也没关系，那一项只能手改 `config.json`。
4. 更新 `config.example.json` 和 [配置说明](CONFIGURATION.md)。
5. 在 `tests/test_config.py` 里加一条：合法的值、非法的值各试一遍。

## 适配新系统

在 `platform/` 下加一个模块，提供下面这些函数，再到 `core/paths.py` 的 `system()` 和
`platform/__init__.py` 的 `_SYSTEM_TO_NAME` 里登记：

| 函数 | 做什么 | 做不到的时候 |
|---|---|---|
| `idle_seconds()` | 用户键鼠空闲了多少秒 | 返回 `0.0`，意思是「主人在场」 |
| `pet_window_flags(Qt)` | 桌宠窗口的 Qt 窗口标志 | 照抄最接近的系统 |
| `tune_window(widget)` | 窗口显示之后的系统调校，返回是否成功 | 返回 `False` |
| `play_file(path)` | 异步播放一个 wav，返回是否成功 | 返回 `False` |
| `ui_font_family()` | 界面用的中文字体名 | 返回 `"Noto Sans CJK SC"` |
| `open_file(path)` | 用系统默认程序打开一个文件 | 返回 `False` |
| `autostart_supported()` | 这个系统能不能设置开机自启 | 返回 `False` |
| `autostart_enabled()` | 现在是不是开机自启 | 返回 `False` |
| `set_autostart(enabled)` | 打开或关掉开机自启；成功返回 `None`，失败返回一句说明 | 返回说明 |

门面函数已经包了一层「永不抛异常」，但后端自己也别主动抛。
在别的系统上导入你的模块不能出错：CI 会在三个系统上把每个后端都调一遍。
写开机自启的实现时，把路径（或注册表对象）做成可以传进来的参数，
这样测试能在任何系统上验证它的逻辑，而且不碰真的系统设置。

## 提交扩展之前

- [ ] `make test` 全过，`make lint` 没有告警
- [ ] `make preview` 看过对照图，所有状态都画得出来
- [ ] 新角色、新台词读过一遍，像它会说的话
- [ ] 用户能看到的文字写了测试或在 PR 里贴了截图
- [ ] 文档改了：扩展点变了就改这份文档，配置项变了就改配置说明
- [ ] 动了行为逻辑：跑过行为轨迹比对
