"""Time curves of the edit. Pure functions, no state."""

from __future__ import annotations

from ..motion2d.curves import lerp
from ..motion2d.curves import smooth as smoothstep

__all__ = ["clamp", "ease_in", "ease_in_out", "ease_out", "lerp", "overshoot", "pop", "smoothstep"]


def clamp(t: float, low: float = 0.0, high: float = 1.0) -> float:
    return min(high, max(low, t))


def ease_in_out(t: float, power: float = 4) -> float:
    t = clamp(t)
    return float(0.5 * (2 * t) ** power if t < 0.5 else 1 - 0.5 * (2 - 2 * t) ** power)


def ease_out(t: float, power: float = 3) -> float:
    return float(1 - (1 - clamp(t)) ** power)


def ease_in(t: float, power: float = 3) -> float:
    return float(clamp(t) ** power)


def overshoot(t: float, strength: float = 1.9) -> float:
    """0 → 1, going past 1 before coming back."""
    t = clamp(t)
    return 1 + (strength + 1) * (t - 1) ** 3 + strength * (t - 1) ** 2


def pop(t: float, duration: float = 0.34, strength: float = 2.2) -> float:
    """The scale of an element that appears at ``t = 0``."""
    return 0.0 if t <= 0 else overshoot(t / duration, strength)
