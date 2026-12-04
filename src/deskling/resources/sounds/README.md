# 叫声

猫和鸭自带真实录音（`cat.wav`、`duck.wav`），是普通的动物叫声，随程序发布。
其他内置角色没有录音，由代码合成（`deskling/audio/synth.py`）兜底。

想给某个角色换成自己的录音，把 wav 放到应用主目录的 `sounds/` 下（只对自己生效，
不用改程序）：

    sounds/<角色id>.wav      比如 sounds/cat.wav

查找顺序是：主目录里的同名录音 → 这里随程序发布的录音 → 代码合成。
格式是单声道 16 位 PCM wav，一到两秒就够。
