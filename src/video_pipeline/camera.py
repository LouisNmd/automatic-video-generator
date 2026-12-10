"""The camera of one scene: a zoom that moves one way only, at a bounded speed (ticket #89).

The rule that matters: **inside a scene the zoom never turns back and never moves faster than
``assembler.max_zoom_step`` per frame** (the cut itself is the only jump allowed: frame 0 is a new image).

- The scene's own move (``in``, ``out``, ``left``, ``right``, or none) follows a smoothstep: it starts and ends gently.
- The punch-in of a cut is a tighter framing from the first frame, kept for the whole scene.
- The key word pushes the camera forward once and the push stays (on a scene that moves ``out``, which must not
  advance, the recoil pauses instead).

:func:`zoom_curve` is the reference, in plain Python, used by the tests. :func:`zoom_expression` writes the same
formulas as an FFmpeg ``zoompan`` expression from the same :class:`CameraPlan`, so they cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import pairwise

from .config import Settings

#: The framing never goes past this zoom: the 2x canvas then still holds more pixels than the output.
MAX_ZOOM = 1.5
#: Share of ``max_zoom_step`` the scene's own move may use: the rest is kept for the key-word push.
BASE_SHARE = 0.6
#: A pan keeps this share of the Ken Burns zoom (it moves sideways, the zoom stays fixed).
PAN_ZOOM_SHARE = 0.6


@dataclass(frozen=True)
class CameraPlan:
    """Everything the zoom of one scene depends on, already fitted to the speed bound."""

    frames: int
    #: ``in``, ``out``, ``left``, ``right`` or None (no Ken Burns).
    move: str | None
    #: Tighter framing of the cut (0.08 = 8 %), 0 for the first scene or when switched off.
    punch: float
    #: Zoom travelled by the scene's own move, after the speed bound.
    amplitude: float
    #: Forward push of the key word, after the speed bound (0 = none).
    push: float
    #: Frame where the push starts and frames it takes; for a scene that moves out, the pause starts there.
    impact_frame: int | None
    impact_frames: int
    #: Frames the recoil of an ``out`` scene is paused for at the key word (0 = none).
    pause: int
    step_limit: float

    @property
    def is_pan(self) -> bool:
        return self.move in ("left", "right")

    @property
    def moves(self) -> bool:
        """Whether the zoom changes during the scene at all."""
        return self.amplitude > 0 or self.push > 0 or self.pause > 0

    @property
    def static_zoom(self) -> float:
        """The fixed framing of a scene whose zoom never changes (the punch-in alone)."""
        return min(MAX_ZOOM, 1 + self.punch)


# ------------------------------------------------------------------ reference curve (plain Python)


def _smooth(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def _clock(plan: CameraPlan, on: int) -> int:
    """The frame the move has reached: it stands still during the pause of an ``out`` scene."""
    if plan.pause <= 0 or plan.impact_frame is None:
        return on
    k = plan.impact_frame
    if on < k:
        return on
    if on < k + plan.pause:
        return k
    return on - plan.pause


def _base(plan: CameraPlan, on: int) -> float:
    progress = _smooth(_clock(plan, on) / plan.frames)
    if plan.move == "in":
        return 1 + plan.amplitude * progress
    if plan.move == "out":
        return 1 + plan.amplitude * (1 - progress)
    if plan.is_pan:
        return 1 + plan.amplitude
    return 1.0


def _ramp(plan: CameraPlan, on: int) -> float:
    if plan.push <= 0 or plan.impact_frame is None:
        return 0.0
    return min(1.0, max(0.0, (on - plan.impact_frame) / plan.impact_frames))


def zoom_at(plan: CameraPlan, on: int) -> float:
    """Zoom of frame ``on`` of the scene."""
    return min(MAX_ZOOM, (1 + plan.punch) * _base(plan, on) * (1 + plan.push * _ramp(plan, on)))


def zoom_curve(plan: CameraPlan) -> list[float]:
    return [zoom_at(plan, on) for on in range(plan.frames)]


def pan_start(plan: CameraPlan) -> float:
    """The smallest zoom of a pan scene (its first frame): the pan is computed on it so it stays inside the image."""
    return zoom_at(plan, 0)


def x_curve(plan: CameraPlan) -> list[float] | None:
    """Horizontal position of the framing as a share of the image width (None when it is centred)."""
    if not plan.is_pan:
        return None
    span = 1 - 1 / pan_start(plan)
    progress = [_smooth(_clock(plan, on) / plan.frames) for on in range(plan.frames)]
    return [span * p if plan.move == "right" else span * (1 - p) for p in progress]


# ------------------------------------------------------------------ plan


def _max_step(curve: list[float]) -> float:
    return max((abs(b - a) for a, b in pairwise(curve)), default=0.0)


def plan_camera(
    settings: Settings, index: int, frames: int, move: str | None, impact_frame: int | None = None
) -> CameraPlan:
    """The camera of scene ``index`` (``frames`` long), shrunk when needed so no frame moves faster than the bound."""
    cfg = settings.assembler
    frames = max(1, frames)
    limit = max(cfg.max_zoom_step, 1e-6)
    punch = cfg.punch_in.zoom if cfg.punch_in.enabled and index > 0 else 0.0
    amplitude = cfg.ken_burns_zoom * (PAN_ZOOM_SHARE if move in ("left", "right") else 1.0) if move else 0.0
    plan = CameraPlan(frames, move, punch, amplitude, 0.0, None, 1, 0, limit)

    # 1. The scene's own move, at most BASE_SHARE of the bound (a pan has a fixed zoom: nothing to bound).
    if move in ("in", "out"):
        for _ in range(80):
            if _max_step(zoom_curve(plan)) <= limit * BASE_SHARE or plan.amplitude < 1e-4:
                break
            plan = _replace(plan, amplitude=plan.amplitude * 0.92)

    # 2. The key word: a push that stays, or a pause of the recoil on a scene that moves out.
    ik = impact_frame
    if cfg.impact.enabled and ik is not None and 0 <= ik < frames - 1 and cfg.impact.zoom > 0:
        if move == "out":
            pause = max(1, min(cfg.impact.frames, frames - 1 - ik))
            plan = _replace(plan, impact_frame=ik, pause=pause)
        else:
            plan = _replace(plan, impact_frame=ik, push=cfg.impact.zoom, impact_frames=max(1, cfg.impact.frames))
            plan = _fit_push(plan, frames - ik, limit)
    return plan


def _replace(plan: CameraPlan, **changes: float | int | None) -> CameraPlan:
    values = {name: getattr(plan, name) for name in plan.__dataclass_fields__}
    values.update(changes)
    return CameraPlan(**values)


def _fit_push(plan: CameraPlan, room: int, limit: float) -> CameraPlan:
    """Slow the push down (more frames, then a smaller push) until no frame moves faster than the bound."""
    while _max_step(zoom_curve(plan)) > limit:
        if plan.impact_frames < room - 1:
            plan = _replace(plan, impact_frames=plan.impact_frames + 1)
        elif plan.push > 1e-4:
            plan = _replace(plan, push=plan.push * 0.92)
        else:
            return _replace(plan, push=0.0)
    return plan


# ------------------------------------------------------------------ FFmpeg expressions


def _n(value: float) -> str:
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return text or "0"


def zoom_expression(plan: CameraPlan) -> str:
    """The ``z`` expression of ``zoompan`` (``on`` is the frame of the scene), the twin of :func:`zoom_at`."""
    if plan.pause > 0 and plan.impact_frame is not None:
        k = plan.impact_frame
        clock = f"if(lt(on,{k}),on,if(lt(on,{k + plan.pause}),{k},on-{plan.pause}))"
    else:
        clock = "on"
    t = f"min(1,max(0,{clock}/{plan.frames}))"
    progress = f"({t}*{t}*(3-2*{t}))"
    if plan.move == "in":
        base = f"(1+{_n(plan.amplitude)}*{progress})"
    elif plan.move == "out":
        base = f"(1+{_n(plan.amplitude)}*(1-{progress}))"
    elif plan.is_pan:
        base = f"(1+{_n(plan.amplitude)})"
    else:
        base = "1"
    parts = [_n(1 + plan.punch), base]
    if plan.push > 0 and plan.impact_frame is not None:
        ramp = f"min(1,max(0,(on-{plan.impact_frame})/{plan.impact_frames}))"
        parts.append(f"(1+{_n(plan.push)}*{ramp})")
    return f"min({_n(MAX_ZOOM)},{'*'.join(parts)})"


def x_expression(plan: CameraPlan) -> str:
    """The ``x`` expression: centred, or a pan on the first frame's zoom so it never leaves the image."""
    if not plan.is_pan:
        return "iw/2-(iw/zoom/2)"
    t = f"min(1,max(0,on/{plan.frames}))"
    progress = f"({t}*{t}*(3-2*{t}))"
    span = _n(1 - 1 / pan_start(plan))
    return f"iw*{span}*{progress}" if plan.move == "right" else f"iw*{span}*(1-{progress})"


def y_expression() -> str:
    return "ih/2-(ih/zoom/2)"


def evaluate(expression: str, on: int, zoom: float = 1.0, iw: float = 1.0, ih: float = 1.0) -> float:
    """Evaluate a ``zoompan`` expression made by this module (for the tests: no FFmpeg needed)."""
    import re

    python = re.sub(r"\bif\(", "_if(", expression)
    python = re.sub(r"\blt\(", "_lt(", python)
    env = {
        "_if": lambda c, a, b: a if c else b,
        "_lt": lambda a, b: 1 if a < b else 0,
        "min": min,
        "max": max,
        "on": on,
        "zoom": zoom,
        "iw": iw,
        "ih": ih,
    }
    return float(eval(python, {"__builtins__": {}}, env))
