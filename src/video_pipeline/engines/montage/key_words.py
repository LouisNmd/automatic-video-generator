"""Where the key word of each scene is in the timings of the voice (#477), for the captions and the warnings."""

from __future__ import annotations

from typing import Any

from ...core.emphasis import emphasis_words, find_emphasis
from ...core.timeline import Timeline


def key_words(scenes: list[dict[str, Any]], timeline: Timeline) -> tuple[dict[int, list[int]], list[str]]:
    """Scene index → indexes (in ``timeline.words``) of every word of its key word (#477), and a warning for each
    one not found."""
    found: dict[int, list[int]] = {}
    warnings: list[str] = []
    offset = 0
    for scene in timeline.scenes:
        index = scene.index
        emphasis = str(scenes[index].get("emphasis") or "").strip() if 0 <= index < len(scenes) else ""
        if emphasis:
            local = find_emphasis(scene.words, emphasis)
            if local is None:
                warnings.append(f"scène {index + 1} : mot clé « {emphasis} » introuvable dans le texte lu")
            else:
                found[index] = [offset + local + n for n in range(len(emphasis_words(emphasis)))]
        offset += len(scene.words)
    return found, warnings
