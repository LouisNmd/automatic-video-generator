"""The « Qualité » panel (ticket #120): the warnings of the existing checks, grouped by stage of the stepper.

The app is a validation cockpit: it signals, the person decides. Nothing here blocks « Valider et continuer ». Each
warning carries the reference (``R3``…) of its row in ``docs/attention-sources.md`` so that the person can read where
the rule comes from. This module only *collects* what the checks already say; it adds no rule of its own, and it
calls no network (the checks it reuses are the pure ones, and the review is read from ``review.json``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .script_models import Script
from .timeline import Timeline

#: The page of the registry that every warning points to (GitHub renders the table; a row has no anchor).
SOURCES_URL = "https://github.com/LouisNmd/automatic-video-generator/blob/main/docs/attention-sources.md"

_SCENE_PREFIX = re.compile(r"^\s*[Ss]cène \d+ ?[:,] ?")

#: Review issue kinds → the rule they check. Everything about the hook is R2 (open question), what misleads is R11.
_REVIEW_RULES: dict[str, str] = {
    "hook_payoff": "R2",
    "hook_question": "R2",
    "hook_silent": "R1",
    "hook_untrue": "R11",
    "misleading": "R11",
}


@dataclass(frozen=True)
class QualityWarning:
    """One warning of one check, for one stage."""

    stage: str
    #: Row of ``docs/attention-sources.md`` (``R3``…).
    rule: str
    message: str
    #: Scene (0-based) it is about, when it is about one.
    scene: int | None = None
    #: ``watch`` (« à regarder »: the checks of this module) or ``blocking`` (a failed step, a false claim: the page
    #: also shows it in its stage, #228). Nothing here ever disables a validation.
    level: str = "watch"

    def __post_init__(self) -> None:
        # The panel writes « Scène N » itself: a message with its own « scène N : » would say it twice (#224).
        if self.scene is not None:
            object.__setattr__(self, "message", _SCENE_PREFIX.sub("", self.message, count=1))


def script_warnings(script: Script) -> list[QualityWarning]:
    """Peak-end (R3), key words on the essentials (R4) and a story that answers itself (R2) in the written script."""
    from .rhythm import (  # lazy: rhythm → script_models
        emphasis_problems,
        essential_emphasis_problems,
        peak_end_problems,
        sequel_problems,
    )

    found: list[QualityWarning] = []
    for rule, problems in (
        ("R3", peak_end_problems(script)),
        ("R4", emphasis_problems(script) + essential_emphasis_problems(script)),
        ("R2", sequel_problems(script)),
    ):
        found += [QualityWarning("script", rule, problem) for problem in problems]
    return found


def staging_warnings(script: Script, timeline: Timeline) -> list[QualityWarning]:
    """Trigger words of the 2D engine that fall too early or too late for their recipe (R16, hypothesis)."""
    from .staging import plan_recipes, timing_problems  # lazy: staging → effects → motion_writer

    recipes = plan_recipes([scene.staging for scene in script.scenes])
    found: list[QualityWarning] = []
    for index, (scene, recipe) in enumerate(zip(script.scenes, recipes, strict=True)):
        timing = next((t for t in timeline.scenes if t.index == index), None)
        if scene.staging is None or timing is None:
            continue
        problems = timing_problems(index, scene.staging, recipe, timing)
        found += [QualityWarning("voice", "R16", problem, index) for problem in problems]
    return found


#: Longest first scene and longest silence before the first word that are not reported (#191). Editorial limits,
#: marked ``[hypothèse]`` in the registry: no study gives these figures.
MAX_OPENING_SECONDS = 4.0
MAX_LEAD_SILENCE = 0.2


def opening_warnings(settings: Settings, timeline: Timeline) -> list[QualityWarning]:
    """The first scene as the viewer gets it: not too long, a voice from the start, a sentence that fits (R1)."""
    from .captions import opening_of, opening_problems  # lazy: captions → effects → motion_writer

    opening = opening_of(timeline)
    if opening is None:
        return []
    found: list[QualityWarning] = []
    if opening.end > MAX_OPENING_SECONDS:
        found.append(
            QualityWarning(
                "voice",
                "R1",
                f"la première scène dure {opening.end:.1f} s (plus de {MAX_OPENING_SECONDS:g} s) : l'accroche s'étire",
                0,
            )
        )
    lead = opening.words[0].start
    if lead > MAX_LEAD_SILENCE:
        found.append(
            QualityWarning(
                "voice", "R1", f"{lead:.1f} s de silence avant le premier mot (plus de {MAX_LEAD_SILENCE:g} s)", 0
            )
        )
    found += [
        QualityWarning("assemble", "R1", problem, 0)
        for problem in opening_problems(timeline, settings.captions, settings.assembler.size)
    ]
    return found


def collect(
    settings: Settings,
    script: Script | None,
    review_issues: list[Any],
    reading_warnings: list[Any],
    hook_clip_warning: str | None,
    effect_warnings: list[str],
    music_warning: str | None,
    review_outdated: bool = False,
    timeline: Timeline | None = None,
    sound_warnings: list[tuple[int, str]] | None = None,
) -> list[QualityWarning]:
    """Every warning of the run, in the order of the stepper. A check without its data gives nothing.

    ``reading_warnings``: ``ReadingSpeedIssue`` items (or bare messages). ``review_issues``: items with ``scene``,
    ``kind``, ``kind_label``, ``explanation`` (the review of the script as a viewer, #109/#100); an outdated review
    (a spoken text changed since) says nothing about the script as it is now.
    """
    found: list[QualityWarning] = []
    if script is not None:
        found += script_warnings(script)
    if not review_outdated:
        for issue in review_issues:
            rule = _REVIEW_RULES.get(issue.kind, "R5")
            found.append(QualityWarning("script", rule, f"{issue.kind_label} : {issue.explanation}", issue.scene))
    for item in reading_warnings:
        # A reading-speed issue knows its scene (#228); a bare message (older callers) does not.
        if isinstance(item, str):
            found.append(QualityWarning("voice", "R7", item))
        else:
            found.append(QualityWarning("voice", "R7", item.message, item.scene))
    if script is not None and timeline is not None:
        found += staging_warnings(script, timeline)
    if timeline is not None:
        found += opening_warnings(settings, timeline)
    if hook_clip_warning:
        found.append(QualityWarning("clips", "R1", hook_clip_warning, 0))
    for message in effect_warnings:
        found.append(QualityWarning("assemble", _effect_rule(message), message))
    if music_warning:
        found.append(QualityWarning("assemble", "R10", music_warning))
    # Background sounds shorter than their scene (#276): a fact about the files, no attention rule behind it.
    found += [QualityWarning("assemble", "", message, scene) for scene, message in sound_warnings or []]
    return found


def _effect_rule(message: str) -> str:
    """Flashes limited for photosensitivity (R15), the hook left without flash (R1), else key words (R4)."""
    if message.startswith("pas de flash en scène 1"):
        return "R1"
    return "R15" if "flash" in message else "R4"
