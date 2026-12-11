"""Where in the story the average viewer stops (ticket #104): a pure calculation on the real timings.

The platforms give an *average* watch time, not a retention curve. Projecting it on ``timeline.json`` says in which
scene the average viewer stops. An average does not say where people leave: 12 s can be « everybody leaves around
12 s » or « half at 2 s, half at 22 s ». The help text of the page says so.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..timeline import Timeline


@dataclass(frozen=True)
class Reach:
    """The scene reached on average."""

    #: Index (0-based) of the scene being watched when the average viewer stops.
    scene: int
    beat: str
    #: The average watch time, in seconds, as projected (never negative).
    seconds: float
    #: Share of the video watched on average (0 to 1; above 1 when people watch in a loop).
    ratio: float
    #: The average is at least the whole video: viewers watched it to the end (or looped it).
    through: bool


def reached_scene(average_seconds: float | None, timeline: Timeline | None, beats: list[str]) -> Reach | None:
    """The scene during which the average viewer stops, or None without a usable average or timeline.

    ``beats``: the beat of each scene (``script.json``); a missing one is an empty string. An average of 0 gives the
    first scene (nobody stayed); one beyond the end gives the last scene with ``through`` set (loops).
    """
    if average_seconds is None or average_seconds < 0 or timeline is None or not timeline.scenes:
        return None
    total = timeline.duration
    if total <= 0:
        return None
    through = average_seconds >= total
    chosen = timeline.scenes[-1]
    if not through:
        chosen = next(
            (scene for scene in timeline.scenes if scene.start <= average_seconds < scene.start + scene.duration),
            timeline.scenes[-1],
        )
    beat = beats[chosen.index] if 0 <= chosen.index < len(beats) else ""
    return Reach(chosen.index, beat, average_seconds, average_seconds / total, through)


def average_seconds(platform: str, metrics: dict[str, float | None]) -> float | None:
    """The average watch time in seconds, whatever the platform's unit (YouTube: seconds, Instagram: milliseconds)."""
    if platform == "youtube":
        return metrics.get("averageViewDuration")
    raw = metrics.get("ig_reels_avg_watch_time")
    return None if raw is None else raw / 1000.0
