"""The share of viewers who stay past the first seconds, estimated from YouTube's engaged views (#187).

YouTube computes its two « average view » figures on *engaged* views only: people who swipe away at once are not in
them, so they say little about a hook. ``engagedViews / views`` comes close to the « Stayed to watch » figure of
YouTube Studio, which the API does not give. It is a **calculated** value, never written as a metric of YouTube:
looped replays count in the views and lower it, and with few views it is imprecise.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: The two-sided 95 % factor of the normal approximation.
Z95 = 1.96


@dataclass(frozen=True)
class Stayed:
    """The estimate, in percent, with the sampling uncertainty (± points, 95 %)."""

    percent: float
    margin: float


def stayed_estimate(metrics: dict[str, float | None]) -> Stayed | None:
    """``engagedViews / views`` of **one** Analytics reading, or None when it cannot be computed.

    ``metrics`` is the Analytics reading of the platform; the live counter of the Data API is never mixed in (it is
    read at another moment). Absent without views, with zero views, or when the engaged views exceed the views
    (inconsistent reading). The margin is only the sampling one, ``1.96 * sqrt(p * (1 - p) / views)``.
    """
    views = metrics.get("views")
    engaged = metrics.get("engagedViews")
    if views is None or engaged is None or views <= 0 or engaged < 0 or engaged > views:
        return None
    p = engaged / views
    margin = Z95 * math.sqrt(p * (1 - p) / views)
    return Stayed(percent=round(p * 100, 1), margin=float(round(margin * 100)))
