"""Courbes du temps : lissages, ressort amorti, interpolation. Fonctions pures, sans état."""

from __future__ import annotations

import math

__all__ = ["clamp01", "ease_in", "ease_out", "lerp", "smooth", "smoother", "spring"]


def clamp01(t: float) -> float:
    """Borne ``t`` entre 0 et 1."""
    return min(1.0, max(0.0, t))


def lerp(a: float, b: float, t: float) -> float:
    """Interpolation linéaire de ``a`` (t = 0) à ``b`` (t = 1)."""
    return a + (b - a) * t


def smooth(t: float) -> float:
    """Lissage cubique 0 → 1 (démarrage et arrivée doux)."""
    t = clamp01(t)
    return t * t * (3 - 2 * t)


def smoother(t: float) -> float:
    """Lissage d'ordre 5 : vitesse et accélération nulles aux deux bouts."""
    t = clamp01(t)
    return t**3 * (t * (6 * t - 15) + 10)


def ease_out(t: float) -> float:
    """Arrivée en douceur : part vite, termine lentement (cubique)."""
    return 1 - (1 - clamp01(t)) ** 3


def ease_in(t: float) -> float:
    """Départ en douceur : part lentement, termine vite (cubique)."""
    return clamp01(t) ** 3


def spring(t: float, frequency: float = 2.2, damping: float = 5.0) -> float:
    """0 → 1 avec un léger dépassement amorti. Vaut 0 avant ``t = 0``."""
    return 0.0 if t <= 0 else 1 - math.exp(-damping * t) * math.cos(2 * math.pi * frequency * t)
