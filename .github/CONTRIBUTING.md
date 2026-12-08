# 贡献指南

谢谢你想让这只小家伙变得更好。这份文档讲怎么搭环境、怎么提 PR。

- 想加一只新宠物、一批台词、一种叫声：看 [扩展规范](../docs/EXTENSION.md)。
- 代码风格、测试要求、提交流程：看 [开发规范](../docs/DEVELOPMENT.md)。
- 它应该是什么性格、说话什么味道：看 [设计理念](../docs/design/PRINCIPLES.md)。

## 最容易的三种贡献

**加台词。** 主目录下 `lines/<角色id>.txt`，一行一句，保存后 20 秒内生效。调到你满意，把文件提个 PR 就行。

**报问题。** 提 issue 时附上 `deskling --check` 的输出，能省一半排查时间。

**说一句「我今天用的时候，它做了什么让我笑了 / 让我烦了」。** 这类反馈决定了后面的方向。

## 搭环境

需要 Python 3.9 或更新版本。

```sh
git clone https://github.com/kalvan2026/deskling.git
cd deskling
make dev        # 建 .venv，装依赖
./run.sh        # 启动
make test       # 跑测试
```

Windows 上没有 `make`，手动来一遍：

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pip install -e . --no-deps
.venv\Scripts\python -m deskling
```

想和已经装好的正式版同时运行（比如调试时不想关掉正在陪你的那只）：

```sh
DESKLING_HOME=/tmp/pet-dev ./run.sh
```

## 提 PR 之前

1. 从 `main` 拉一个分支。
2. 改动要带上测试。新功能要有测试，修 bug 先写一个能复现它的测试。
3. `make lint` 没有告警，`make test` 全过。
4. 按改动类型多做一步：

   | 你改了什么 | 还要做 |
   |---|---|
   | 造型、配色、动画帧 | `make preview`，看一眼对照图 |
   | `behavior/sim.py` | 用 `scripts/behavior_trace.py` 比改前改后，确认每处差异都是你要的 |
   | 用户能看到的文字 | 读一遍，是不是像它会说的话 |
   | 平台相关代码 | 在那个平台上跑一次，并在 PR 里写明试过哪个系统 |

5. PR 描述里说清楚「做了什么、为什么、怎么验证的」。模板已经准备好了。

## 提交信息

用 [Conventional Commits](https://www.conventionalcommits.org/zh-hans/)，动词开头，说人话：

```
feat(sleep): 主人离开一小时以上，回来时它会跑到鼠标旁边
fix(bubble): 长句不再被窗口边缘裁掉
docs(readme): 补上 Windows 首次打开被拦截的解决办法
```

## 关于用 AI 写代码

欢迎。这个项目自己的迭代就大量借助 AI。但有两条底线：

- 你要对 PR 里的每一行负责。提交之前读懂它，别直接贴没看过的生成结果。
- 行为和手感由测试守着。AI 改完之后 `make test` 必须过；动了行为逻辑就要跑行为轨迹比对。

## 行为准则

参与这个项目要遵守 [行为准则](CODE_OF_CONDUCT.md)。简单说：对人和气，对代码严格。
