"""画布与步态参数。纯数字，不依赖 Qt，sim 和 render 都用。"""

SW, SH = 162, 122  # 造型逻辑画布（宽, 高）
GROUND = 100  # 地面 y（画面坐标：角色绘制代码用它定位脚底）
# 画作整体在画布里的平移量。角色按画面坐标画（嘴尖 x≈140、跳舞甩起的头到 y≈-9.5），
# 渲染时先平移再画，让旋转和甩动都有余量，不会再被画布边缘裁掉。
ART_DX, ART_DY = 19, 12
# 脚底枢轴（旋转中心）在画布里的位置。PIVOT_X 恒等于 SW // 2：窗口按中心对齐脚底。
PIVOT_X, PIVOT_Y = 62 + ART_DX, GROUND + ART_DY
PAD = 12  # 窗口左右内边距
BUBBLE_AREA = 88  # 头顶气泡预留高度
# 窗口内的几何：脚底在窗口顶部往下 FEET_IN_WINDOW 处，窗口再往下留 12px 给影子和落地。
FEET_IN_WINDOW = BUBBLE_AREA + GROUND
WINDOW_H = FEET_IN_WINDOW + 12
# 脚底画在 sim.y 上方几像素：影子贴地，脚不插进地里。
FEET_LIFT = 4

# ---- 步态 ----
# 步行速度必须与步幅同步：速度 = 4 × WALK_AMP / 步态周期秒数，否则会出现滑步感。
# 周期 = 12 帧 × ANIM_MS(70ms) = 0.84s，所以 PetSim.WALK_SPEED = 4 × 8.4 / 0.84 = 40px/s。
# 改其中任何一个，另外两个要跟着改（tests/test_sim.py 有一项断言守着这条关系）。
WALK_FRAMES = 12  # 一个步态周期的帧数
ANIM_MS = 70  # 动画帧间隔（毫秒）
WALK_AMP = 8.4  # 步幅半角（px）
WALK_LIFT = 5.5  # 摆动脚抬起高度


def walk_speed_for(amp=WALK_AMP, frames=WALK_FRAMES, anim_ms=ANIM_MS):
    """按步幅算出匹配的步行速度（px/s）。"""
    return 4.0 * amp / (frames * anim_ms / 1000.0)
