"""姿态表：每个动画状态由哪些帧组成。

一帧（pose）是一个参数字典：

    rot   整体旋转        dy    上下偏移          br   呼吸缩放
    tail  尾巴摆动量      ph    步行相位          flap 翅膀扇动
    lstyle 腿型: stand / walk / dangle / splay / kick
    eye   表情: open / closed / happy / wide
    mouth 嘴型: n / o / smile      lying 是否趴卧

要加新动作（比如「挠痒」「打滚」），在这里加一个分支，再到角色的腿部
函数里处理新的 lstyle。精灵图会在启动时一次性渲染好。
"""

import math

STATES = (
    "idle",
    "blink",
    "walk",
    "sleep",
    "held",
    "fall",
    "dance",
    "purr",
    "stretch",
    "groom",
    "chase",
)


def _blank(phase):
    return dict(
        rot=0.0,
        dy=0.0,
        br=1.0,
        tail=0.0,
        ph=phase,
        lstyle="stand",
        eye="open",
        mouth="n",
        lying=False,
        flap=0.0,
    )


def build_poses(state):
    """返回该状态的帧参数列表。"""
    tau = math.tau
    poses = []

    if state == "idle":
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["dy"] = round(math.sin(t * tau) * 1.6, 2)
            o["br"] = round(1 + 0.018 * math.sin(t * tau), 4)
            o["tail"] = round(math.sin(t * tau) * 9, 1)
            poses.append(o)
    elif state == "blink":
        o = _blank(0)
        o["eye"] = "closed"
        poses.append(o)
    elif state == "walk":
        # 12 帧一个步态周期: 支撑脚前→后踩地, 摆动脚抬起前摆(见 characters/cat.py / duck.py)
        for i in range(12):
            t = i / 12
            o = _blank(t)
            o["lstyle"] = "walk"
            o["dy"] = round(-abs(math.sin(t * tau)) * 2.0, 2)  # 每步一次起伏
            o["rot"] = round(math.sin(t * tau) * 1.6, 2)  # 重心左右轻倾
            o["tail"] = round(math.sin(t * tau + 0.8) * 11, 1)
            poses.append(o)
    elif state == "sleep":
        for i in range(2):
            o = _blank(0)
            o["lying"] = True
            o["eye"] = "closed"
            o["br"] = round(1 + (0.03 if i else 0), 4)
            poses.append(o)
    elif state == "held":
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["lstyle"] = "dangle"
            o["rot"] = round(math.sin(t * tau) * 3.2, 2)
            o["eye"] = "wide"
            o["mouth"] = "o"
            poses.append(o)
    elif state == "fall":
        for _ in range(2):
            o = _blank(0)
            o["lstyle"] = "splay"
            o["eye"] = "wide"
            o["mouth"] = "o"
            poses.append(o)
    elif state == "dance":
        for i in range(8):
            t = i / 8
            o = _blank(t)
            o["rot"] = round(math.sin(t * tau) * 9, 2)
            o["dy"] = round(-abs(math.sin(t * tau)) * 5.5, 2)
            o["lstyle"] = "kick"
            o["eye"] = "happy"
            o["mouth"] = "smile"
            o["flap"] = round(max(0.0, math.sin(t * tau)), 3)
            o["tail"] = round(math.sin(t * tau + 1.2) * 13, 1)
            poses.append(o)
    elif state == "purr":
        # 长按摸头打呼噜：闭眼微笑、身体微微起伏、尾巴轻摆
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["eye"] = "closed"
            o["mouth"] = "smile"
            o["dy"] = round(math.sin(t * tau) * 1.4, 2)
            o["br"] = round(1 + 0.025 * math.sin(t * tau), 4)
            o["tail"] = round(math.sin(t * tau) * 7, 1)
            poses.append(o)
    elif state == "stretch":
        # 伸懒腰：先压低拉长，再舒服回正
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["eye"] = "closed"
            o["mouth"] = "o" if 1 <= i <= 3 else "smile"
            o["dy"] = round(math.sin(t * math.pi) * 3.5, 2)
            o["rot"] = round(-math.sin(t * math.pi) * 4.5, 2)
            o["br"] = round(1.0 + 0.06 * math.sin(t * math.pi), 4)
            o["tail"] = round(12.0 * math.sin(t * math.pi), 1)
            poses.append(o)
    elif state == "groom":
        # 理毛：轻轻低头晃动、闭眼微笑
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["eye"] = "closed"
            o["mouth"] = "smile"
            o["rot"] = round(3.0 + math.sin(t * tau) * 2.5, 2)
            o["dy"] = round(1.2 + math.sin(t * tau) * 0.8, 2)
            o["tail"] = round(math.sin(t * tau) * 5, 1)
            poses.append(o)
    elif state == "chase":
        # 追蝴蝶：仰头瞪大眼睛、小幅蹦跳挥爪
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["eye"] = "wide"
            o["mouth"] = "o"
            o["lstyle"] = "kick"
            o["dy"] = round(-abs(math.sin(t * tau)) * 4.0, 2)
            o["rot"] = round(math.sin(t * tau) * 5.0, 2)
            o["flap"] = round(max(0.0, math.sin(t * tau)), 3)
            o["tail"] = round(math.sin(t * tau) * 10, 1)
            poses.append(o)
    return poses


# {状态名: [帧参数, ...]}
POSES = {state: build_poses(state) for state in STATES}
