# 开发规范

目标是让一件事变得容易：不管是谁（人还是 AI 代理）接手下一个任务，都能很快知道
代码该写在哪、写成什么样、怎么确认没弄坏别的东西。代码怎么分层见 [架构说明](ARCHITECTURE.md)，
怎么加新东西见 [扩展规范](EXTENSION.md)。

## 环境

需要 Python 3.9 或更新版本。`make dev` 建好虚拟环境、装好依赖之后：

| 命令 | 做什么 |
|---|---|
| `./run.sh` | 启动桌宠 |
| `make test` | 全部测试 |
| `make test-fast` | 只跑不依赖窗口的测试，最快 |
| `make lint` / `make format` | 静态检查 / 自动修复并格式化 |
| `make secrets` | 只跑敏感信息扫描（密钥、个人邮箱、本地路径） |
| `make preview` | 渲染所有动画帧到 `build/preview.png` |
| `make trace` | 录一份行为轨迹 |
| `make demo` | 重新录 README 的演示 GIF（需要 ffmpeg） |
| `make check` | 环境诊断 |
| `make build` | 打包当前平台 |

和已经装好的正式版并存：`DESKLING_HOME=/tmp/pet-dev ./run.sh`。

## 代码放哪里

按「这件事归谁管」来找位置：

- 行为规则（什么时候走、什么时候睡、指令干什么）只写在 `behavior/sim.py`。
- 画面只写在 `render/` 和 `ui/`。窗口层不保存行为状态，只读 sim。
- 系统差异只写在 `platform/`。别的代码不出现 `sys.platform` 判断（`core/paths.py` 里判断主目录那一处除外）。
- 需要当前时间的函数，把 `now` 作为参数传进来，不在函数体里直接调 `time.time()`。
- 不在每一拍的回调（`tick`、`paintEvent`）里做文件读写和网络请求。
  低频的事放到 `ui/upkeep.py` 或后台线程。
- 加了配置项，想让人在界面上调，就到 `ui/settings.py` 加控件。
  需要动系统的事（开机自启、登录项）只写在 `platform/` 里，并且把路径做成参数，
  让测试能在临时目录里验证，不碰真的系统设置。

拿不准放哪，先看架构说明开头那张「我想……去哪里」的表。

## 写法

- **语言版本。** 代码要能在 Python 3.9 上跑：不用 `match`、不用 `X | None` 和 `list[str]` 这种写法。
  `pyproject.toml` 里关掉的三条 ruff 规则（UP006、UP035、UP045）就是为这个，最低版本升上去之后再打开。
- **格式和检查。** 用 ruff，配置在 `pyproject.toml`，行宽 100。提交前跑 `make format`，
  提交后 CI 会跑 `make lint`，不过就红。
- **语言。** 标识符用英文；注释、文档字符串、日志、用户能看到的文字用中文。
- **注释写原因。** 「为什么是 0.84 秒」「为什么这里不能假设时钟很大」值得写；
  把代码翻译一遍的注释不要。踩过的坑写在旁边，后来的人会感谢你。
- **类型标注。** 对外的函数和类写上，函数内部的局部变量不用。Qt 对象的参数可以不标。
- **异常。** 给别处调用的门面函数不许抛异常：拿不到结果就返回安全值并记日志。
  接异常时写明接的是哪一类；确实要全接，就写 `except Exception` 并加 `# noqa: BLE001` 说明理由。
- **依赖。** 运行时只依赖 PySide6。要加新的第三方库，先提 issue：它得三个平台都能用、
  许可兼容、不会让安装包明显变大。
- **用户能看到的文字。** 气泡一句话不超过 14 个字，超过三行会被截断。
  报错信息说清楚「哪里不对、该怎么办」。语气参照 [设计理念](design/PRINCIPLES.md)。

## 隐私红线

这几条没有商量余地：

- 不记录按键内容、鼠标轨迹、屏幕画面、窗口标题。空闲检测只能读「空闲了多少秒」。
- 不联网，除非用户配置了 AI 或打开了检查更新；请求里只带对话内容和生成台词需要的提示词。
- 不采集使用统计。以后如果做匿名统计，必须默认关闭、明示、可随时关。

## 测试

用 pytest 和 pytest-qt，窗口走 Qt 的 offscreen 平台，不需要显示器。

- **什么必须有测试。** 行为逻辑、配置解析、存档读写、每个新功能、每个修掉的 bug。
- **隔离。** `tests/conftest.py` 给每个测试一个临时主目录（`home` 夹具），
  并且禁止一切网络连接。测试不许碰真实的主目录，不许真的发出声音。
- **行为测试不需要窗口。** 给 sim 一个受控时钟（`Clock`）和一个固定种子的 `random.Random`，
  每一拍都可以复现。参考 `tests/test_sim.py`。
- **手感由测试守着。** `tests/test_sim.py` 里的数字（每秒 40 像素、跳舞 4.2 秒、
  落地后发呆 1.2 秒）就是现在的手感。有意要改，就连断言一起改，并在 CHANGELOG 里写清楚。
- **别测实现细节。** 断言「松手之后落到了地上」，而不是「`vy` 等于多少」。
- **平台代码。** 用环境变量 `DESKLING_PLATFORM` 切换后端来测。别的系统的后端在本机上
  不可用是正常的，但不许抛异常。

全套测试十几秒跑完。CI 在 Ubuntu、macOS、Windows 上各跑一遍。

## 改行为逻辑的流程

`behavior/sim.py` 是最容易改坏手感的地方。流程是：

```sh
make trace                                                    # 改之前录一份
python scripts/behavior_trace.py record build/after.json      # 改之后
python scripts/behavior_trace.py compare build/behavior-trace.json build/after.json
```

七个场景、两万多拍逐拍比对。行为一点没变，输出全是「一致」。有差异的话，
每一处都应该是你想要的；确认之后重新 `make trace`，把新轨迹当基准。

## 改画面的流程

```sh
make preview      # 渲染所有角色的所有帧到 build/preview.png
```

对照着看：每个状态都有帧、朝向正确、趴着睡觉的造型没有出画。
配色和尺寸的数值如果变了，同步改 `docs/design/DESIGN.md`。

## 平台相关的改动

`platform/` 下的代码在哪个系统上改，就要在哪个系统上跑一次。
CI 能保证它不抛异常，保证不了它在真屏幕上的表现。
PR 里写清楚试过哪个系统、哪个版本。

## 提交

- 一个分支只做一件事，提交可以小，但每个提交都要能跑。
- 提交信息用 [Conventional Commits](https://www.conventionalcommits.org/zh-hans/)：
  `feat(sleep): …`、`fix(bubble): …`、`docs: …`、`test: …`、`chore(ci): …`。
  标题用中文说清楚做了什么。
- 不提交这些：API Key、`config.json`、`lines.txt`、日志、`build/`、`dist/`。
- **敏感信息有自动检查兜底。** `pip install pre-commit && pre-commit install` 装好后，
  每次提交自动扫一遍暂存内容（`scripts/check_secrets.py`：密钥、个人邮箱、本地用户路径）；
  不装也没关系，`make lint` 和 CI 会全量扫。测试和文档里的假值要「长得很假」
  （`sk-abcdef1234567890` 这种），太像真的会被拦下。
- PR 按模板填：做了什么、为什么、怎么验证的。

## 版本和发布

- 1.0 之前，每个迭代发布一个小版本：`0.N.0`。只修 bug 不加功能时用 `0.N.1`。
- 版本号只有一个来源：`src/deskling/__init__.py` 的 `VERSION`。`pyproject.toml` 从这里读。
- 发布流程：把 `VERSION` 的 `.dev0` 后缀去掉、在 `CHANGELOG.md` 写上这一版、
  `python scripts/check_release.py v0.N.0` 通过、打 tag 并推送。之后 CI 会自动打包并发布。
  细节见 [打包与发布](BUILD.md)。

## 出了问题怎么查

- `deskling --check`：配置、存档、叫声、平台状态一次看清。
- `deskling --debug`：输出详细日志。日志文件在主目录的 `logs/` 下。
- `--home /tmp/x`：用一个干净的主目录启动，排除旧配置的影响。
- `QT_QPA_PLATFORM=offscreen`：没有显示器也能跑，适合写自动化验证。
