"""姿态表：每个动画状态由哪些帧组成。

一帧（pose）是一个参数字典：

    rot   整体旋转        dy    上下偏移          br   呼吸缩放
    tail  尾巴摆动量      ph    步行相位          flap 翅膀扇动
    lstyle 腿型: stand / walk / dangle / splay / kick / sit
    eye   表情: open / closed / happy / wide
    mouth 嘴型: n / o / smile      lying 是否趴卧

下面这些键可有可无。老姿势一个都不带，不带的时候画出来的和从前一模一样：

    gaze      (dx, dy) 眼珠偏几像素（看书时往下看）
    head_dy   头心下沉几像素（负数是仰头）    head_rot 头绕头心前倾几度
    gape      嘴张开的程度 0~1（打哈欠）
    reach     前爪往前伸的程度 0~1（拥抱、握着扫帚）
    prop      手持道具: book / broom，画在角色前面（见 render/compose.py）
    prop_rot  道具绕握点摆动的角度

要加新动作（比如「挠痒」「打滚」），在这里加一个分支，再到角色的腿部
函数里处理新的 lstyle。精灵图会在启动时一次性渲染好——每多一帧，
每个角色形态的朝左朝右各多一张位图，所以帧数够用就好。
"""

import math

# 老状态（第一个版本就有的）。“看书 / 点头 / 拥抱 / 打哈欠 / 扫尘”是后加的，
# 都在 OLD_STATES 之后。
OLD_STATES = (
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
NEW_STATES = ("read", "nod", "hug", "yawn", "sweep")

STATES = OLD_STATES + NEW_STATES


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
    elif state == "read":
        # 看书：坐下来（腿型 sit），低着头往下看；摊开的小书摆在脚边（道具键 prop），
        # 身子安安静静地呼吸。不整体旋转（rot = 0）：书是放在地上的，不能跟着身子歪。
        for i in range(4):
            t = i / 4
            o = _blank(t)
            o["lstyle"] = "sit"
            o["prop"] = "book"
            o["head_dy"] = 3.6
            o["head_rot"] = 6.0
            o["gaze"] = (0.0, 1.0)
            o["mouth"] = "smile"
            o["dy"] = round(math.sin(t * tau) * 0.8, 2)
            o["br"] = round(1 + 0.012 * math.sin(t * tau), 4)
            o["tail"] = round(math.sin(t * tau) * 4, 1)
            poses.append(o)
    elif state == "nod":
        # 点头：头轻轻往下点两下，眯眼笑。一下六帧：下去快、回来慢，末尾歇一帧
        for i in range(12):
            o = _blank(0)
            k = (0.0, 0.55, 1.0, 0.85, 0.35, 0.05)[i % 6]
            o["head_dy"] = round(3.4 * k, 2)
            o["head_rot"] = round(7.0 * k, 2)
            o["dy"] = round(0.6 * k, 2)
            o["eye"] = "happy"
            o["mouth"] = "smile"
            poses.append(o)
    elif state == "hug":
        # 拥抱：身子往前倾，两只前爪张开伸出去（reach），跟着前后轻轻摇
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["reach"] = 1.0
            o["rot"] = round(4.5 + 2.0 * math.sin(t * tau), 2)
            o["eye"] = "happy"
            o["mouth"] = "smile"
            o["tail"] = round(math.sin(t * tau + 1.0) * 6, 1)
            poses.append(o)
    elif state == "yawn":
        # 打哈欠：闭眼、头往后仰、嘴张到最大再合上，胸口跟着鼓一下。六帧是一次完整的起伏。
        # 头只往后仰、不往上抬——抬多了下巴会和围巾之间张开一条缝
        gape = (0.0, 0.55, 1.0, 1.0, 0.5, 0.15)
        lift = (0.0, -0.6, -1.0, -1.0, -0.5, 0.0)
        tilt = (0.0, -5.0, -9.0, -10.0, -5.0, -0.5)
        for i in range(6):
            o = _blank(0)
            o["eye"] = "closed"
            o["mouth"] = "smile"  # 嘴张开时（gape > 0）不看嘴型；合上后是满足的笑
            o["gape"] = gape[i]
            o["head_dy"] = lift[i]
            o["head_rot"] = tilt[i]
            o["br"] = round(1 + 0.03 * gape[i], 4)
            poses.append(o)
    elif state == "sweep":
        # 扫尘：两只前爪握着小扫帚，先收回去蓄力、再往前推出去，一下一下地扫；
        # 身子跟着这股劲前后轻晃。prop_rot 是扫帚绕握点摆动的角度
        swing = (-9.0, 7.0, 13.0, 9.0, -3.0, -9.0)
        lean = (-1.8, 1.2, 2.4, 1.6, -0.4, -1.8)
        bob = (0.6, -0.6, -0.9, -0.4, 0.3, 0.6)
        for i in range(6):
            t = i / 6
            o = _blank(t)
            o["prop"] = "broom"
            o["reach"] = 1.0
            o["prop_rot"] = swing[i]
            o["rot"] = lean[i]
            o["dy"] = bob[i]
            o["mouth"] = "smile"
            o["tail"] = round(math.sin(t * tau + 1.0) * 7, 1)
            poses.append(o)
    return poses


# {状态名: [帧参数, ...]}
POSES = {state: build_poses(state) for state in STATES}
