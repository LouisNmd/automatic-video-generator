"""Finding the video of a run among the recent ones, without any typing (ticket #103)."""

from __future__ import annotations

from datetime import datetime, timedelta

from ..effects import normalize
from .models import Candidate


def parse_time(text: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.astimezone()


def _words(text: str) -> str:
    return " ".join(w for w in (normalize(part) for part in text.split()) if w)


def _in_window(candidate: Candidate, after: datetime | None, before: datetime | None) -> bool:
    when = parse_time(candidate.published_at)
    if when is None or after is None or before is None:
        return True
    return after - timedelta(hours=1) <= when <= before + timedelta(days=1)


def pick(
    candidates: list[Candidate],
    texts: list[str],
    created: datetime | None,
    marked: datetime | None,
) -> tuple[Candidate | None, list[Candidate]]:
    """``(the video, [])`` when exactly one recent video matches the title or the caption of the run and was
    published after the run was created; else ``(None, the videos to choose from)``.

    ``texts``: the title and description of the run. A title is matched whole, in normalised words: ``Il a
    arnaqué le mauvais cow-boy`` finds ``Il a arnaqué le mauvais cow-boy #shorts``.
    """
    wanted = [w for w in (_words(t) for t in texts if t.strip()) if len(w) >= 8]
    window = [c for c in candidates if _in_window(c, created, marked)]
    strong = [
        c
        for c in window
        if any(w in _words(c.title) or (len(_words(c.title)) >= 8 and _words(c.title) in w) for w in wanted)
    ]
    if len(strong) == 1:
        return strong[0], []
    return None, window or candidates
