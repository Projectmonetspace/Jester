"""Small spring and tween helpers. Pure Python, frame-rate independent."""
from __future__ import annotations

import math


class Spring:
    """Damped spring towards ``target``. ``snap`` (reduce-motion) jumps straight there."""

    __slots__ = ("value", "target", "velocity", "stiffness", "damping", "snap")

    def __init__(self, value: float = 0.0, stiffness: float = 260.0, damping: float = 24.0) -> None:
        self.value = self.target = float(value)
        self.velocity = 0.0
        self.stiffness = stiffness
        self.damping = damping
        self.snap = False

    def set(self, target: float, *, now: bool = False) -> None:
        self.target = float(target)
        if now:
            self.value, self.velocity = self.target, 0.0

    def kick(self, velocity: float) -> None:
        if not self.snap:
            self.velocity += velocity

    def tick(self, dt: float) -> float:
        if self.snap:
            self.value, self.velocity = self.target, 0.0
            return self.value
        dt = min(max(dt, 0.0), 0.1)
        steps = max(1, math.ceil(dt / (1 / 240)))
        h = dt / steps
        for _ in range(steps):  # semi-implicit Euler, stable at these step sizes
            self.velocity += (self.stiffness * (self.target - self.value) - self.damping * self.velocity) * h
            self.value += self.velocity * h
        if self.settled:
            self.value, self.velocity = self.target, 0.0
        return self.value

    @property
    def settled(self) -> bool:
        return abs(self.target - self.value) < 1e-3 and abs(self.velocity) < 1e-3


class Spring2D:
    __slots__ = ("x", "y")

    def __init__(self, x: float = 0.0, y: float = 0.0, stiffness: float = 170.0, damping: float = 22.0) -> None:
        self.x = Spring(x, stiffness, damping)
        self.y = Spring(y, stiffness, damping)

    def set(self, x: float, y: float, *, now: bool = False) -> None:
        self.x.set(x, now=now)
        self.y.set(y, now=now)

    def tick(self, dt: float) -> tuple[float, float]:
        return self.x.tick(dt), self.y.tick(dt)

    @property
    def snap(self) -> bool:
        return self.x.snap

    @snap.setter
    def snap(self, on: bool) -> None:
        self.x.snap = self.y.snap = on

    @property
    def value(self) -> tuple[float, float]:
        return self.x.value, self.y.value

    @property
    def settled(self) -> bool:
        return self.x.settled and self.y.settled


class Tween:
    """Linear 0→1 progress over ``duration`` seconds, eased on read."""

    __slots__ = ("t", "duration")

    def __init__(self, duration: float, done: bool = True) -> None:
        self.duration = max(duration, 1e-6)
        self.t = self.duration if done else 0.0

    def restart(self) -> None:
        self.t = 0.0

    def tick(self, dt: float) -> None:
        self.t = min(self.duration, self.t + max(dt, 0.0))

    @property
    def linear(self) -> float:
        return self.t / self.duration

    @property
    def eased(self) -> float:
        x = self.linear
        return 1 - (1 - x) ** 5      # the look's one curve, cubic-bezier(.22, 1, .36, 1)

    @property
    def done(self) -> bool:
        return self.t >= self.duration


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t
