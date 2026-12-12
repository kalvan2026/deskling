"""姿态表：每个动画状态由哪些帧组成。

一帧（pose）是一个参数字典：

    rot   整体旋转        dy    上下偏移          br   呼吸缩放
    tail  尾巴摆动量      ph    步行相位          flap 翅膀扇动
    lstyle 腿型: stand / walk / dangle / splay / kick / sit
    eye   表情: open / closed / happy / wide
    mouth 嘴型: n / o / smile / flat（闭成一条扁扁的线）      lying 是否趴卧

下面这些键可有可无。老姿势一个都不带，不带的时候画出来的和从前一模一样：

    gaze      (dx, dy) 眼珠偏几像素（看书时往下看）
    head_dy   头心下沉几像素（负数是仰头）    head_rot 头绕头心前倾几度
    gape      嘴张开的程度 0~1（打哈欠）
    reach     前爪往前伸的程度 0~1（拥抱、握着扫帚）
    prop      手持道具: book / broom / flag，画在角色前面（见 render/compose.py）
    prop_rot  道具绕握点摆动的角度
    ear       耳朵甩动的相位 -1~1：正数往外倒、负数往里立，0 和不带都是原样。
              猫是两只耳朵，鸭是头顶的呆毛；模板捏的角色有耳朵就抖耳朵，没耳朵、
              头顶有蝴蝶结就甩蝴蝶结，都没有就整个身子极轻微地晃；嘴是各角色自己画的，
              所以 munch 也在角色里处理
    munch     嘴一张一合的程度 0~1（嚼东西）。带了它就不看 mouth

要加新动作（比如「挠痒」「打滚」），在这里加一个分支，再到角色的腿部
函数里处理新的 lstyle。精灵图会在启动时一次性渲染好——每多一帧，
每个角色形态的朝左朝右各多一张位图，所以帧数够用就好。
"""

import math

# 老状态（第一个版本就有的）。“看书 / 点头 / 拥抱 / 打哈欠 / 扫尘”是后加的，
# 再往后是“侧耳听 / 抖耳朵 / 叼东西 / 吃东西 / 摇头”，都排在 OLD_STATES 之后。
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
NEW_STATES = (
    "read",
    "nod",
    "hug",
    "yawn",
    "sweep",
    "listen",
    "ear_wiggle",
    "fetch",
    "eat",
    "shake",
    "lie",
    "guard",
    "breathe",
    "blow",
)

STATES = OLD_STATES + NEW_STATES

# 深呼吸（525「我爱我」）：方形呼吸法（box breathing）——吸气四拍、屏息四拍、
# 呼气四拍、停四拍，放松练习里常用的节拍。一拍一帧、一帧一秒（sim 在这个状态
# 把动画帧间隔拉到 BREATH_MS），16 帧一轮正好 16 秒，做四轮约一分钟。
BREATH_FRAMES = 16
BREATH_HOLD_LEVEL = 0.045  # 吸满时身子鼓起来多少（br 的峰值增量）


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
    elif state == "listen":
        # 侧耳听：头往一侧歪、略微抬起前倾，瞪大眼睛盯着远处，中途眨一次眼；身子几乎不动。
        # 23 帧（70 毫秒一帧）约 1.6 秒：歪过去快，保持着，回来慢。头只抬一点点——
        # 抬多了下巴和围巾之间会张开一条缝
        tilt = (0.0, 0.3, 0.65, 0.9, 1.0, 1.0) + (1.0,) * 11 + (0.85, 0.6, 0.38, 0.2, 0.08, 0.0)
        for i, k in enumerate(tilt):
            t = i / len(tilt)
            o = _blank(t)
            o["eye"] = "closed" if i in (10, 11) else "wide"
            o["head_rot"] = round(13.0 * k, 2)
            o["head_dy"] = round(-1.5 * k, 2)
            o["dy"] = round(math.sin(t * tau) * 0.8, 2)
            o["br"] = round(1 + 0.012 * math.sin(t * tau), 4)
            poses.append(o)
    elif state == "ear_wiggle":
        # 抖耳朵：只有耳朵（鸭是头顶呆毛）甩一下，眼睛和身子都不动。六帧约 0.4 秒
        for ear in (0.0, 1.0, -0.8, 0.6, -0.3, 0.0):
            o = _blank(0)
            o["ear"] = ear
            poses.append(o)
    elif state == "fetch":
        # 叼东西：低头到地上 → 朝地上拱两下（嘴一张一合）→ 抬头回到原样。
        # 34 帧约 2.4 秒。k 是低头的深度，b 是拱那一下再往下的幅度；身子跟着往前伏低，
        # 眼睛往下看，拱的时候舒服得眯起来
        dip = (0.0, 0.2, 0.42, 0.64, 0.83, 0.95, 1.0, 1.0)  # 低头
        rise = (0.94, 0.84, 0.72, 0.58, 0.44, 0.31, 0.2, 0.11, 0.05, 0.0)  # 抬头
        low = dip + (1.0,) * 14 + rise + (0.0, 0.0)
        nudge = (0.0, 0.5, 1.0, 0.65, 0.0, 0.0) * 2  # 朝地上拱一下：六帧
        bump = (0.0,) * len(dip) + nudge + (0.0,) * (len(low) - len(dip) - len(nudge))
        chew = (
            (0.0,) * len(dip)
            + (0.0, 0.4, 0.85, 0.9, 0.45, 0.0) * 2
            + (0.0,) * (len(low) - len(dip) - len(nudge))
        )
        for i, (k, b, munch) in enumerate(zip(low, bump, chew)):
            o = _blank(0)
            o["head_dy"] = round(26.0 * k + 2.0 * b, 2)
            o["head_rot"] = round(30.0 * k + 8.0 * b, 2)
            o["gaze"] = (0.0, 1.0)
            o["eye"] = "happy" if munch >= 0.8 else "open"
            if munch > 0.0:
                o["munch"] = munch
            o["rot"] = round(4.5 * k, 2)
            o["dy"] = round(1.2 * k, 2)
            o["br"] = round(1 - 0.03 * k, 4)
            o["tail"] = 5 if len(dip) <= i < len(dip) + len(nudge) else 0
            poses.append(o)
    elif state == "eat":
        # 吃东西：低头到地上咬一口 → 抬起头嚼三下 → 满足地眯起眼。32 帧约 2.2 秒。
        # 咬的那一口和叼东西拱到底时一样深（鸭子的喙才够得到地上），身子也跟着往前伏低；
        # 嚼的时候头只低一点点（和点头差不多）：低多了下巴会埋进围巾里，嘴一张一合就看不见了。
        # 帧数以 low 为准（它最长）；chew 比它短，嚼完了（下标超过 chew）才眯起眼笑
        bite = (0.0, 0.45, 0.85, 1.0, 1.0, 1.0)  # 低头咬一口
        rise = (0.65, 0.3, 0.13)  # 抬头
        chewing = (0.2, 0.9, 0.5, 0.1) * 3  # 嚼三下，一下四帧
        settle = (0.08, 0.03, 0.0)  # 回正
        chew = (0.0, 0.0, 0.3, 0.9, 0.5, 0.0) + (0.0,) * len(rise) + chewing
        low = bite + rise + (0.13,) * len(chewing) + settle + (0.0,) * 8
        for i, k in enumerate(low):
            o = _blank(0)
            if i < len(chew):
                if chew[i] > 0.0:
                    o["munch"] = chew[i]
            else:  # 嚼完了：眯起眼笑
                o["eye"] = "happy"
                o["mouth"] = "smile"
            o["head_dy"] = round(28.0 * k, 2)
            o["head_rot"] = round(38.0 * k, 2)
            o["gaze"] = (0.0, 1.0)
            o["rot"] = round(4.5 * k, 2)
            o["dy"] = round(1.2 * k, 2)
            o["br"] = round(1 - 0.02 * k, 4)
            poses.append(o)
    elif state == "shake":
        # 摇头：头左右摆两下，嘴闭成一条扁扁的线，眼睛照常睁着——是俏皮地嫌弃，不是生气。
        # 16 帧约 1.1 秒。半个来回两帧；身子跟着轻轻晃（侧着嘴的鸭、没有头的团子
        # 光靠转头看不出左右，得靠身子带着头平移），耳朵被带得一甩一甩
        swing = (0.0, 0.0, 0.6, 1.0, 1.0, -1.0, -1.0, 0.9, 0.9, -0.9, -0.9, 0.45, -0.45)
        for k in swing + (0.0, 0.0, 0.0):
            o = _blank(0)
            o["mouth"] = "flat"
            o["head_rot"] = round(10.0 * k, 2)
            o["rot"] = round(2.4 * k, 2)
            o["ear"] = k
            poses.append(o)
    elif state == "lie":
        # 躺平：侧身往地上一倒，睁着眼睛歇着，尾巴慢悠悠地摆，身子轻轻呼吸。
        # 是歇着，不是睡着（睡着走 sleep、闭着眼）。放假这天它在发呆时偶尔来这么一下。
        for i in range(4):
            t = i / 4
            o = _blank(t)
            o["lying"] = True
            o["eye"] = "open"
            o["mouth"] = "smile"
            o["br"] = round(1 + 0.015 * math.sin(t * tau), 4)
            o["tail"] = round(math.sin(t * tau) * 6, 1)
            poses.append(o)
    elif state == "guard":
        # 守旗：安安静静站着，身前地上插一面小旗子（道具键 flag），眼睛望着屏幕那边。
        # 「同行」剧情之后，你专注时它在屏幕角上守着这面旗。不整体旋转（rot = 0）：
        # 旗子插在地上，不能跟着身子歪。
        for i in range(4):
            t = i / 4
            o = _blank(t)
            o["prop"] = "flag"
            o["gaze"] = (0.0, -0.5)
            o["mouth"] = "smile"
            o["dy"] = round(math.sin(t * tau) * 0.8, 2)
            o["br"] = round(1 + 0.012 * math.sin(t * tau), 4)
            o["tail"] = round(math.sin(t * tau) * 4, 1)
            poses.append(o)
    elif state == "breathe":
        # 深呼吸：闭着眼、嘴角带笑，跟着方形呼吸的节拍慢慢鼓、慢慢收。
        # 第 0-3 帧吸气（身子一点点鼓到 BREATH_HOLD_LEVEL），4-7 屏住，8-11 呼气
        # 收回来，12-15 停在原样。动得极慢，一秒挪一点，看着才知道在呼吸。
        half = BREATH_FRAMES // 4
        for i in range(BREATH_FRAMES):
            o = _blank(i / BREATH_FRAMES)
            o["eye"] = "closed"
            o["mouth"] = "smile"
            o["tail"] = round(math.sin(i / BREATH_FRAMES * tau) * 3, 1)
            if i < half:  # 吸：四拍鼓起来
                br = 1.0 + BREATH_HOLD_LEVEL * (i + 1) / half
            elif i < half * 2:  # 屏：鼓着不动
                br = 1.0 + BREATH_HOLD_LEVEL
            elif i < half * 3:  # 呼：慢慢收回
                br = 1.0 + BREATH_HOLD_LEVEL * (half * 3 - 1 - i) / half
            else:  # 停：原样歇着
                br = 1.0
            o["br"] = round(br, 4)
            poses.append(o)
    elif state == "blow":
        # 吹泡泡：鼓起腮帮子、嘴撅成一个小圆、把泡泡送出去，再眯眼笑一下。
        # 八帧一轮：0-1 吸一小口气，2 撅嘴，3-4 吹出去（泡泡就是这时候出来的，
        # 窗口那层看帧号冒泡泡），5-6 得意地眯眼，7 收回原样。
        br_peak = (1.0, 1.03, 1.045, 1.02, 1.0, 1.0, 1.0, 1.0)
        mouths = ("n", "n", "o", "o", "o", "smile", "smile", "n")
        eyes = ("open", "open", "open", "open", "open", "closed", "closed", "open")
        for i in range(8):
            o = _blank(i / 8)
            o["br"] = br_peak[i]
            o["mouth"] = mouths[i]
            o["eye"] = eyes[i]
            o["dy"] = round(math.sin(i / 8 * tau) * 0.8, 2)
            o["tail"] = round(math.sin(i / 8 * tau + 0.6) * 6, 1)
            poses.append(o)
    return poses


# {状态名: [帧参数, ...]}
POSES = {state: build_poses(state) for state in STATES}
