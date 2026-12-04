"""爱心粒子。坐标是窗口局部坐标（和绘制用同一套）。"""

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
