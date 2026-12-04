# 致谢与第三方许可

## 运行时依赖

| 组件 | 用途 | 许可 |
|---|---|---|
| [Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/) | 界面与绘制 | GNU LGPL v3（动态链接随包分发，许可全文见各安装包的 `licenses/` 目录） |
| Python | 运行时（随安装包分发） | PSF License Agreement |

## 程序里用到的库

- PyInstaller：把程序打成 macOS / Windows 安装包。GPL v2 with exception，只在构建时使用，不进入产物。

## 素材

- 桌宠造型（猫猫、鸭鸭）、动画、应用图标：本项目原创，全部由代码绘制，随代码以 MIT 许可发布。
- 叫声：猫叫、鸭叫是普通动物叫声的真实录音（`src/deskling/resources/sounds/`），
  随代码以 MIT 许可发布；其他角色的叫声由代码合成（`src/deskling/audio/synth.py`），MIT。

想换成自己的录音，见 `src/deskling/resources/sounds/README.md`。
往仓库里放别人的素材录音，先确认许可，并在这里登记来源和作者。

## 灵感来源

桌面宠物这件事，前面有很多好玩的作品：Shimeji、Desktop Goose、Bongo Cat、VPet。
本项目的不同之处在于「不催你」：没有饥饿值，不会生病，你离开多久它都不生气。
