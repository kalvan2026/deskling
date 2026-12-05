---
version: alpha
name: Deskling Sticker
description: 暖色贴纸风的桌宠。粗描边、柔和渐变、五官压在脸的下缘，像一枚会动的冰箱贴。
colors:
  primary: "#5A463A"
  secondary: "#463A34"
  tertiary: "#FF7A9C"
  neutral: "#FFFDF8"
  ink: "#2F2C42"
  fur-cream: "#FFF0DE"
  fur-orange: "#F79B4E"
  fur-yellow: "#FFE070"
  surface: "#FBF6F0"
typography:
  bubble:
    fontFamily: PingFang SC
    fontSize: 12px
  bubble-float:
    fontFamily: PingFang SC
    fontSize: 13px
    fontWeight: 700
  chat-input:
    fontFamily: PingFang SC
    fontSize: 13px
  settings:
    fontFamily: PingFang SC
    fontSize: 13px
rounded:
  sm: 9px
  md: 16px
  lg: 230px
spacing:
  sm: 12px
  md: 14px
  lg: 88px
components:
  bubble:
    backgroundColor: "{colors.neutral}"
    textColor: "{colors.secondary}"
    typography: "{typography.bubble}"
    rounded: "{rounded.sm}"
    padding: 6px
  heart:
    backgroundColor: "#FF6482"
  chat-input:
    backgroundColor: "{colors.neutral}"
    textColor: "#4A4038"
    typography: "{typography.chat-input}"
    rounded: "{rounded.md}"
    padding: 8px
  settings-window:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.secondary}"
    typography: "{typography.settings}"
    rounded: "{rounded.md}"
  tray-icon:
    backgroundColor: "{colors.fur-cream}"
    textColor: "{colors.ink}"
  pet-orange-cat:
    backgroundColor: "{colors.fur-orange}"
    textColor: "{colors.ink}"
  pet-cream-cat:
    backgroundColor: "{colors.fur-cream}"
    textColor: "{colors.ink}"
  pet-duck:
    backgroundColor: "{colors.fur-yellow}"
    textColor: "{colors.ink}"
---

# Deskling 视觉规范

## Overview

它看起来该像一枚贴在屏幕上的冰箱贴：有一圈明确的描边，颜色是暖的，轮廓是圆的，
五官集中在大脸的下半部分。整个造型全部由代码绘制，没有一张图片素材，
所以改一个数字就能换一种样子。

这套观感主要出现在两个地方：桌宠本身，和它头顶那个说话的气泡。
桌宠的窗口没有边框，没有菜单栏，它越像一个「东西」而不是一个「应用」越好。
设置窗口和托盘菜单是例外：它们是给人用的普通界面。设置窗口只穿一层薄的暖色皮肤
（暖白底、圆角卡片、橘色主按钮），控件的交互形态仍然交给系统；托盘菜单老老实实用系统的样子。

代码里对应的数值在 `src/deskling/render/speech.py`（气泡）、`src/deskling/ui/fonts.py`（字体）、
`src/deskling/ui/settings.py`（设置窗口）、`src/deskling/ui/tray.py`（托盘图标）、
`src/deskling/characters/*.py`（配色）。改了那边，记得改这里。

## Colors

整体是奶油色和橘色，点缀一点粉。

- **Primary (#5A463A)：** 暖褐色。气泡的描边。不用纯黑，桌面上纯黑描边会显得硬。
- **Secondary (#463A34)：** 气泡里的文字。
- **Tertiary (#FF7A9C)：** 蝴蝶结的粉。爱心是它稍深一点的姐妹色 #FF6482，描边 #D23C5A。
  这是全项目唯一的「强调色」，只在表达喜欢的时候出现。
- **Neutral (#FFFDF8)：** 气泡的底色，暖白，透明度 242/255，透出一点点桌面。
- **输入框的边框 #F5A35C：** 橘色，表示「这里可以打字」。规范里没有「边框色」这个属性位，所以它只写在这里。
- **Ink (#2F2C42)：** 眼睛。不是黑色，是带一点紫的深蓝，显得水灵。

角色的毛色都是竖直渐变，上面亮、下面暗：

| 角色 | 上 | 下 |
|---|---|---|
| 橘猫 | #FFCA8A | #F79B4E |
| 奶油猫 | #FFF0DE | #FCD6BA |
| 小黄鸭 | #FFE06E | #F8C64C |

新增角色时沿用这套思路：毛色取暖色，描边取毛色的深色版本，不要引入冷色系的大面积颜色。

## Typography

界面字体跟随系统：macOS 用 PingFang SC，Windows 用 Microsoft YaHei UI，Linux 用 Noto Sans CJK SC。
不另外打包字体。

- **气泡 12px，常规字重。** 再大就抢过桌宠本身了。
- **漂浮的 Zzz 和音符 13px，粗体。**
- **输入框 13px。**
- **设置窗口和托盘菜单 13px。**

一行最多 11 个汉字，一句话最多三行。这是气泡的尺寸决定的，也是台词要短的原因。

## Layout

桌宠画在 162 × 122 的逻辑画布里。角色按画面坐标绘制（脚底在 y = 100，水平中心 x = 62），
渲染时整体平移进画布中央（`layout.ART_DX / ART_DY`），旋转和甩动的余量都留在画布内，
嘴尖、尾巴、跳起的头不会被裁掉。窗口宽 186 像素，脚底在窗口顶部往下 188 像素处，
头顶留出 88 像素给气泡。

- **sm (12px)：** 窗口左右两侧的内边距，给胡须和尾巴留的位置。
- **md (14px)：** 气泡的底部离宠物头顶的距离。气泡的小尾巴指向头顶的正中。
- **lg (88px)：** 头顶气泡区的高度。三行字加尾巴刚好放得下，再多就会盖住脑袋。

## Elevation & Depth

没有阴影。窗口本身没有系统投影，气泡也没有。

唯一的「深度」是桌宠脚下的那一小片淡影：跳起来时变淡变大，落地时变实。
它足以让人知道桌宠是站在桌面上的，再多就重了。

## Shapes

- **描边 2.1 像素，圆头圆角。** 这是贴纸感的来源。所有的线都用圆头。
- **大圆头小身子。** 头的半径大约是身子的宽度的一半，耳朵只占头顶两侧的很小一块，留出大额头。
- **五官压在脸的下缘。** 眼睛在头部中线以下，鼻子紧挨着眼睛下面。这是显可爱的关键比例。
- **圆角 9 像素（气泡）、16 像素（输入框胶囊）。**
- **应用图标**是一个边长 23% 圆角的圆角方块，里面是小黄鸭妹妹的头和右上角一颗爱心。
- **托盘图标**是当前角色的头像（每个角色脸的范围登记在 `src/deskling/ui/tray.py` 里），
  四周透明。它睡着的时候换成闭眼的，换了角色跟着换。

## Components

**气泡（bubble）。** 暖白的圆角矩形，一圈 1.4 像素的褐色描边，底下伸出一个 9 像素高的小尾巴。
文字居中排。最长三行，超出的部分换成省略号。

**输入框（chat-input）。** 一条胶囊，橘色两像素描边，浮在宠物头顶上方。外壳是
无边框的透明窗口，自己画一圈柔和的落影——不套系统窗口壳，桌面上只有胶囊本体
（`src/deskling/ui/chat_panel.py`，窗口标志与桌宠本体同一个来源）。按回车发送，
Esc 关闭；提示语只有一句「跟它聊两句…」，指令怎么说（散步/睡觉/跳舞）在第一次
打开时由桌宠用气泡说一次。等待回答时显示「思考中…」。

**爱心（heart）。** 两个圆加一个尖，粉色填充、褐色描边。被摸的时候冒出来，
向上飘、左右轻摆、一秒多之后消失。

**设置窗口（settings-window）。** 像 macOS 系统设置那样组织：左边一条暖白侧栏
（#FBF6F0，宽 172px），顶上是当前桌宠的小像和名字，下面四个分类：常规、作息、
AI 对话、资源包（emoji 画成 16px 图标放进导航，见 `src/deskling/ui/icons.py`）；右边是
白内容区 #FFFFFF，一行一行「左标签、右控件」，行与行之间一条 #F1EBE2 的细分隔，
小节标题是 12px 的暖灰粗字。窗口宽度固定 560px，高度跟当前页走。
开关是自绘的 40×24 胶囊（`src/deskling/ui/settings.py` 的 `_Switch`）；
数字框没有上下小箭头，直接键入、滚轮、方向键，单位是框内灰色后缀；
数字框、下拉、按钮的其它形态仍交给系统。

没有保存按钮：任何一项改动立刻写进配置并应用（文本框在回车或失焦时落盘，
数字框的连续点按聚成半秒一次），反馈在窗口底部的状态条里——平时说「改动即时
生效」，保存成功闪一下「已保存」，出错时用暗红色 #B4433A 把原因说清楚。
说明文字用暖灰 #9A9188。文案取自 `core/i18n.py`，内置中英文，语言在「常规」
页里切换，切了立刻换。「资源包」是独立一页：扫到的包逐行列出（emoji + 包名 +
说明小字，右侧开关），包名和说明是包内数据，不随界面语言翻译。

它是「配置」类的界面：低装饰、信息摆整齐、保存状态清楚。状态切换有连续过渡
（motion-continuity 的模式）：新页内容从侧栏同侧平移 14px 进入、同时淡入
（150 毫秒，从 0.35 起淡：动画卡住页面也不能消失，末帧钉回真实落位），
侧栏的选中胶囊滑过去（前缘先走、后缘跟进、途中伸展、最长处高度压缩约 15%，
240 毫秒），开关的圆点滑动 160 毫秒，「已保存」在状态条上淡入、闪完也淡着回去。
全部时长在 120～240 毫秒之间，随时可打断、中途再点从当前帧接管，动画落位后的
静止画面和没有动画时完全一致。系统开了「减弱动态效果」时，位移与缩放全部取消，
只保留 150ms 内的淡入淡出。

**托盘图标（tray-icon）。** 菜单栏或任务栏里的一个头像。菜单是朴素的文字列表：
emoji 统一画成 16px 图标，放进 Qt 菜单的图标列（`src/deskling/ui/icons.py`），
文字从同一条线开始；静音时图标在 🔊/🔇 之间切换，退出用 🚪 不用红叉。

**角色（pet-orange-cat、pet-cream-cat、pet-duck）。** 前置元数据里的三个角色条目只是毛色的色板：
底色是毛色的主色，`textColor` 是眼睛和线条的颜色。它们实际的配色表在各自的角色文件里。

## Do's and Don'ts

要做：

- 改了配色之后跑 `make preview`，在浅色和深色壁纸上各看一眼。
- 新角色沿用「暖色毛色 + 深色描边 + 五官压低」的比例。
- 让透明区域保持透明。窗口里没画东西的地方应该什么都没有。

不要做：

- 不要给窗口加投影或边框。系统算出来的投影会在透明区域周围画出一个方框。
- 不要用纯黑 (#000000) 画线。
- 不要把气泡做宽到超过窗口。186 像素是上限。
- 不要在气泡里放超过三行的字，不要为了放下长句把字号调小。
- 不要往桌宠身上加发光、外发光、玻璃质感这类效果。它是贴纸，不是界面。
- 不要给设置窗口自绘数字框、下拉、按钮的形态（自绘箭头之类）。
  开关和侧栏导航是仅有的两个自绘控件（三个平台长得一致，才有 B 方向的质感），
  其余控件长相跟着系统走。
