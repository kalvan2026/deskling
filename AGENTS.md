# AGENTS.md

给在这个仓库里工作的 AI 代理看的上手说明。人也可以读。

## 这是什么

一只住在屏幕边缘的桌宠。你工作的时候它在旁边待着，它不催你、不会饿、不会死。
它要给的是情绪价值，所以**怎么说话、什么时候不说话，比功能多少更重要**。
动手写任何用户能看见的东西之前，先读 `docs/design/PRINCIPLES.md`。

## 命令

| 命令 | 作用 |
|---|---|
| `./run.sh` | 启动桌宠（源码运行） |
| `make test` | 全部测试，半分钟左右 |
| `make test-fast` | 只跑不依赖窗口的那部分，几秒 |
| `make lint` | ruff 检查、格式校验、敏感信息扫描和剧情校验，CI 的标准 |
| `make secrets` | 只跑敏感信息扫描（密钥、个人邮箱、本地路径） |
| `make format` | 自动修掉能修的，并格式化 |
| `make preview` | 所有动画帧渲染到 `build/preview.png` |
| `make trace` | 录一份行为轨迹，改 `behavior/sim.py` 前后各录一次 |
| `make demo` | 重新录演示 GIF（需要 ffmpeg） |

## 代码放在哪

| 想做什么 | 去哪里 |
|---|---|
| 行为、手感、作息 | `behavior/sim.py` |
| 它什么时候说话、什么时候不打扰 | `behavior/respond.py`（只有这一处答案） |
| 剧情和节日的内容 | `resources/stories/`、`resources/festivals.json`，都是纯数据 |
| 加一只宠物、换配色、改台词 | `characters/<角色>.py` |
| 气泡、输入框、设置窗口 | `ui/`，数值和 `docs/design/DESIGN.md` 对齐 |
| 系统差异（窗口、叫声、开机自启） | `platform/<系统>.py` |
| 配置项 | `core/config.py` |

更细的看 `docs/ARCHITECTURE.md` 和 `docs/EXTENSION.md`。

## 规矩

每次都要做到：

1. **行为逻辑只在 `behavior/` 里，`sim.py` 是中心。** 画面只读它。动它之前先 `make trace`，
   改完用 `scripts/behavior_trace.py compare` 比改前改后，每一处差异都要能解释。
2. **改了绘制就 `make preview`**，亲眼看那张对照图。
3. **测试和 lint 必须过。** `make test && make lint`（里面有剧情校验）。不新增第三方依赖。
   测试不联网、不碰真实的主目录。
4. **隐私红线。** 不记录按键内容、鼠标轨迹、屏幕内容、窗口标题。
   不联网，除非是为了用户已经开启的功能。
5. **台词不超过 14 个字。** 不催、不责怪、不卖惨。说具体的，不说空话。
6. **平台代码在目标系统上验证。** 只在一个系统上试过，就照实写「只在 macOS 上试过」。
   没验证过的东西不要写成验证过。
7. **文档跟着代码走。** 改了行为就改文档，改了配置项就改 `docs/CONFIGURATION.md`，
   动了扩展点就改 `docs/EXTENSION.md`。
8. **提交信息用 Conventional Commits**，中文标题，说清做了什么。
9. **内容里不写日期时间。文档、注释、台词、示例、更新日志里
   都不出现具体日期时间：CHANGELOG 只用版本号，版权行不带年份，docstring 示例用
   明显的占位值。功能必需的时间量照旧（节日表的日期、运行时和测试的固定时钟数值），
   但连它们的注释说明也不写日期。

## 拿不准的时候

涉及产品方向的问题（加不加一个会让用户有负担的功能、要不要联网）不要自己定：
按设计理念里最保守的做法先做，或者在 issue 里问。

## 发布

版本号只有一个来源：`src/deskling/__init__.py` 的 `VERSION`。发布流程见 `docs/BUILD.md`。
