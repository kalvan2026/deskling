# 官方资源包索引

这里登记 Deskling 官方做过、检查过的包。表里前三个是资源包，都是纯数据：没有代码，不联网。

| 名称 | 作者 | 许可 | 类型 | 链接 |
|---|---|---|---|---|
| 小石头 | Deskling 项目 | MIT | 角色包 | [`examples/packs/pebble/`](../examples/packs/pebble/) |
| 备考版 | Deskling 项目 | MIT | 台词包 | [`examples/packs/exam_prep/`](../examples/packs/exam_prep/) |
| 育儿版 | Deskling 项目 | MIT | 台词包 | [`examples/packs/parenting/`](../examples/packs/parenting/) |
| 团子（Python 示例） | Deskling 项目 | MIT | 源码示例，不是资源包 | [`examples/characters/mochi.py`](../examples/characters/mochi.py) |

维护者看这一行就够：新包进了仓库，在表里加一行，作者和许可照它 `pack.json` 里写的抄，链接指向仓库里的目录。共创大赛的获奖作品也进这个表（见[共创大赛](CONTEST.md)）。

- **小石头**：一颗蹲在屏幕边的小石头，话少，坐得住。两个形态、一套台词、一段叫声、一件配饰。
  它也是[做一只新角色](MAKE_CHARACTER.md)这篇教程用的示例。
- **备考版**：陪着备考的人，只换它说的话，不催，不问进度。
- **育儿版**：陪着带娃的大人，只换它说的话，说话轻一点，不评价。两个台词包的写法见
  [台词包说明](../examples/packs/README.md)。
- **团子**：用 Python 写的一只示例角色，演示怎么改源码加一只宠物。它不是资源包，不能放进 `packs/`；
  列在这里是给想写代码的人指路，做法见[扩展规范](EXTENSION.md#加一只宠物)。

## 怎么装

1. **自己下载。** 把包的文件夹下载到本地：下载整个仓库，或者用 git 克隆。
2. **放进主目录的 `packs/` 文件夹。** 放好以后是 `主目录/packs/<包id>/pack.json`，别多套一层文件夹。
   `packs` 文件夹没有就新建一个，或者点设置「资源包」页里的「打开包目录」，它会顺手建好。
3. **在设置里显式启用。** 右键点它，选「设置…」，到「资源包」页，打开这个包的开关。立刻生效，不用重启。

主目录在这几个地方：

| 系统 | 主目录 |
|---|---|
| macOS | `~/Library/Application Support/deskling/` |
| Windows | `%APPDATA%\deskling\` |
| Linux | `~/.config/deskling/` |

**不提供自动安装，程序不会自己下载任何包。** 包从哪来、装不装、开不开，都由你决定。
关掉开关，这个包带来的东西就全部卸下。

装了没反应，在设置的「常规」页点「诊断信息」，报告里带 ⚠ 的那一行写着原因。

## 收录标准

想加进这张表，要满足三条，细看[角色征集](COMMUNITY.md#收录标准)：

- **能加载。** 放进一个干净的主目录，打开开关，加载器给出的问题清单是空的。
- **许可清楚。** `pack.json` 里写了许可，内容不违反[内容上的规矩](COMMUNITY.md#内容上的规矩)。
- **作者同意。** 作者同意收录，也同意按这个许可发布。

## 自己做一个

- 从零做一只新角色：[做一只新角色](MAKE_CHARACTER.md)，跟着示例包「小石头」走一遍。
- 收什么、不收什么、怎么交：[角色征集](COMMUNITY.md)。
- 包里每一样东西的写法：[扩展规范](EXTENSION.md#资源包)。
