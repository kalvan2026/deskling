"""爱心和白汽粒子。坐标是窗口局部坐标（和绘制用同一套）。"""

import math
import random


class Heart:
    __slots__ = ("x", "y", "vx", "vy", "life", "size")

    def __init__(self, x, y, rng=random):
        self.x, self.y = x, y
        self.vx = rng.uniform(-14, 14)
        self.vy = rng.uniform(-58, -38)
        self.life = 0.0
        self.size = rng.uniform(7, 11)

    def tick(self, dt):
        self.life += dt
        self.x += self.vx * dt + math.sin(self.life * 9) * 0.6
        self.y += self.vy * dt
        self.vy += 26 * dt

    def alpha(self):
        return max(0.0, 1.0 - self.life / 1.1)


CONFETTI_COLORS = (
    (255, 122, 156),  # 粉
    (255, 202, 90),  # 黄
    (126, 217, 163),  # 绿
    (108, 178, 255),  # 蓝
    (197, 149, 255),  # 紫
)


class Confetti:
    """撒花的一把彩纸：从一处抛出去，打着转、慢慢悠悠地落下来。"""

    __slots__ = ("x", "y", "vx", "vy", "life", "size", "spin", "color")

    def __init__(self, x, y, rng=random):
        self.x, self.y = x, y
        self.vx = rng.uniform(-55, 55)
        self.vy = rng.uniform(-150, -70)
        self.life = 0.0
        self.size = rng.uniform(3.0, 5.5)
        self.spin = rng.uniform(6.0, 13.0) * (-1 if rng.random() < 0.5 else 1)
        self.color = CONFETTI_COLORS[rng.randrange(len(CONFETTI_COLORS))]

    def tick(self, dt):
        self.life += dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.vy += 210 * dt  # 纸片轻，落得慢
        self.vx *= max(0.0, 1.0 - 0.8 * dt)  # 水平上散一散就停

    def alpha(self):
        return max(0.0, 1.0 - self.life / 1.6)


class Breath:
    """雪天呼出的白汽：一小团往上飘、慢慢散开、淡掉。冷得越真，喘气越看得见。"""

    __slots__ = ("x", "y", "vx", "vy", "life", "size")

    def __init__(self, x, y, rng=random):
        self.x, self.y = x, y
        self.vx = rng.uniform(-4.0, 4.0)
        self.vy = rng.uniform(-17.0, -9.0)
        self.life = 0.0
        self.size = rng.uniform(3.5, 6.0)

    def tick(self, dt):
        self.life += dt
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.size += 3.2 * dt  # 边飘边散开

    def alpha(self):
        return max(0.0, 1.0 - self.life / 1.5)


class Bubble:
    """吹出来的泡泡：从嘴边冒出来，晃晃悠悠往上飘，边飘边鼓，到头薄成一层就没了。"""

    __slots__ = ("x", "y", "vx", "vy", "life", "size")

    def __init__(self, x, y, rng=random):
        self.x, self.y = x, y
        self.vx = rng.uniform(-5.0, 5.0)
        self.vy = rng.uniform(-24.0, -14.0)
        self.life = 0.0
        self.size = rng.uniform(2.2, 3.6)

    def tick(self, dt):
        self.life += dt
        self.x += self.vx * dt + math.sin(self.life * 5.0) * 0.45
        self.y += self.vy * dt
        self.size += 5.0 * dt  # 泡泡边飘边鼓

    def alpha(self):
        """前一段实打实的；最后薄薄一层，像破之前那一下。"""
        if self.life < 1.05:
            return 1.0
        return max(0.0, 1.0 - (self.life - 1.05) / 0.3)
