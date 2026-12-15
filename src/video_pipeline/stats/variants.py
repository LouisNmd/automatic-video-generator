"""The experiment log (ticket #105): which variant each video was, and a careful comparison of the results.

Several editing rules are hypotheses without a study (title on screen, varied scene lengths, micro-pauses, whooshes
only at the beats, the aimed emotion). Only our own videos can confirm or drop them. Each run records its variants
from what it already contains (no typing); the results page groups the videos by variant.

With 2-3 videos a week a difference is not a proof: a group is only compared from :data:`MIN_VIDEOS` measured videos,
below that only the number of videos is shown, and nothing here is a test of significance.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .. import run_state as rs
from ..config import Settings
from ..effects import AssemblyOptions, sfx_enabled
from ..music import resolve_music
from .engaged import stayed_estimate
from .models import RunStats

#: Videos with a reading needed in each group before its averages are shown (a documented, editorial threshold: with
#: fewer, one lucky video decides the average).
MIN_VIDEOS = 5

#: Variant → its French name, and value → its French name.
LABELS: dict[str, str] = {
    "hook": "Type d'accroche",
    "hook_family": "Famille de l'accroche",
    "hook_origin": "Origine de l'accroche",
    "emotion": "Émotion visée",
    "music": "Musique",
    "flashes": "Flashs",
    "transitions": "Whooshs de transition",
    "title": "Titre à l'écran",
    "pacing": "Rythme des scènes",
    "beat_pauses": "Micro-pauses de voix",
}
VALUE_LABELS: dict[str, dict[str, str]] = {
    "hook": {"question": "question", "figure": "chiffre", "statement": "affirmation"},
    "hook_family": {
        "defies_sense": "défie le bon sens",
        "strange_gesture": "geste étrange",
        "impossible_figure": "chiffre impossible",
        "contradiction": "contradiction",
        "effect_before_cause": "effet avant la cause",
        "imminent_danger": "danger imminent",
        "mysterious_object": "objet mystérieux",
        "current": "accroche d'origine",
    },
    "hook_origin": {"new": "nouvelle accroche", "old": "ancienne accroche"},
    "emotion": {"awe": "émerveillement", "surprise": "surprise", "tension": "tension", "none": "non choisie"},
    "music": {"yes": "avec musique", "no": "sans musique"},
    "flashes": {"yes": "avec flashs", "no": "sans flash"},
    "transitions": {
        "all": "à chaque scène",
        "beats": "aux frontières du récit",
        "chosen": "coupes choisies",
        "none": "sans bruitages",
    },
    "title": {"yes": "avec titre", "no": "sans titre"},
    "pacing": {"regular": "régulier", "varied": "varié"},
    "beat_pauses": {"yes": "avec pauses", "no": "sans pause"},
}

#: The metrics compared, by platform: (name in ``stats.json``, French label).
COMPARED: dict[str, tuple[tuple[str, str], ...]] = {
    "youtube": (
        ("stayed_ratio", "Part restée après les premières secondes (estimation, %)"),
        ("averageViewDuration", "Durée moyenne de visionnage (s)"),
        ("averageViewPercentage", "Part regardée en moyenne (%)"),
        ("shares", "Partages"),
    ),
    "instagram": (
        ("ig_reels_avg_watch_time", "Durée moyenne de visionnage (s)"),
        ("reels_skip_rate", "Part passée dans les 3 premières secondes"),
        ("shares", "Partages"),
    ),
}

_HOOK = re.compile(r"^[^.!?…]*[.!?…]?")

#: Numbers written the way they are said (« trente-neuf jours »): the script prompt asks for them. « un » and « une »
#: are not figures (« Un chien errant… »), so they are left out.
_NUMBER_WORDS = frozenset(
    [
        "zero",
        "deux",
        "trois",
        "quatre",
        "cinq",
        "six",
        "sept",
        "huit",
        "neuf",
        "dix",
        "onze",
        "douze",
        "treize",
        "quatorze",
        "quinze",
        "seize",
        "vingt",
        "vingts",
        "trente",
        "quarante",
        "cinquante",
        "soixante",
        "cent",
        "cents",
        "mille",
        "milles",
        "million",
        "millions",
        "milliard",
        "milliards",
    ]
)
_WORD = re.compile(r"[a-zà-ÿœ]+", re.IGNORECASE)


def _plain(word: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", word.lower()) if not unicodedata.combining(c))


def has_figure(sentence: str) -> bool:
    """A digit, or a number written in letters (« trente-neuf », « quatre-vingts », « mille »)."""
    if re.search(r"\d", sentence):
        return True
    return any(_plain(word) in _NUMBER_WORDS for word in _WORD.findall(sentence))


def hook_type(text: str) -> str:
    """``question`` when the first sentence asks one, ``figure`` when it holds a number, else ``statement``."""
    sentence = _HOOK.match(text.strip())
    first = sentence.group(0) if sentence else ""
    if first.endswith("?"):
        return "question"
    return "figure" if has_figure(first) else "statement"


def variants_of(run_dir: Path, settings: Settings) -> dict[str, str]:
    """The variants of a run as it is now, read from its files and the settings (no network, nothing typed)."""
    try:
        script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        script = {}
    if not isinstance(script, dict):
        script = {}
    scenes = [s for s in script.get("scenes") or [] if isinstance(s, dict)]
    options = AssemblyOptions.load(run_dir)
    effective = rs.settings_of_run(run_dir, settings)
    found: dict[str, str] = {}
    if scenes:
        found["hook"] = hook_type(str(scenes[0].get("text") or ""))
        # Chosen in the « Accroche » stage (#189): its family, and whether it is the one the script had.
        from ..app.hook_choice import read_choice

        choice = read_choice(run_dir)
        if choice is not None:
            found["hook_family"] = choice.family or "current"
            found["hook_origin"] = "old" if choice.kept_current else "new"
    found["emotion"] = str(script.get("emotion") or "none")
    found["music"] = "yes" if resolve_music(effective, options.music).path is not None else "no"
    found["flashes"] = "yes" if options.flash_scenes else "no"
    if not sfx_enabled(effective, options):
        found["transitions"] = "none"
    elif options.whoosh_scenes is not None:
        found["transitions"] = "chosen"
    else:
        found["transitions"] = effective.assembler.sfx.whoosh_on
    found["title"] = "yes" if options.title else "no"
    found["pacing"] = effective.project.pacing
    found["beat_pauses"] = "yes" if effective.voice.beat_pauses else "no"
    return found


@dataclass
class Group:
    """The videos that share one value of a variant."""

    value: str
    #: Videos of this value, with or without a reading.
    videos: int = 0
    #: Videos with a reading of the platform (the ones that count).
    measured: dict[str, int] = field(default_factory=dict)
    #: Averages by platform and metric; empty while the group is too small to be compared.
    means: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def comparable(self) -> bool:
        return any(count >= MIN_VIDEOS for count in self.measured.values())


@dataclass
class Comparison:
    """One variant: its groups, in a stable order."""

    key: str
    groups: list[Group] = field(default_factory=list)


def metric_value(platform: str, metrics: dict[str, float | None], name: str) -> float | None:
    """A metric in the unit shown (Instagram's average watch time is given in milliseconds)."""
    if name == "stayed_ratio":
        found = stayed_estimate(metrics)
        return None if found is None else found.percent
    if name == "ig_reels_avg_watch_time":
        raw = metrics.get(name)
        return None if raw is None else raw / 1000.0
    value = metrics.get(name)
    return None if value is None else float(value)


def compare(runs: list[tuple[dict[str, str], RunStats]]) -> tuple[list[Comparison], int]:
    """Groups the videos by variant and averages the metrics of the groups big enough; also the videos without a log.

    A video without recorded variants is only counted (second value). A group never gets an average below
    :data:`MIN_VIDEOS` measured videos of a platform, and no verdict is given: the page shows numbers, not a winner.
    """
    unrecorded = sum(1 for variants, _ in runs if not variants)
    comparisons: list[Comparison] = []
    for key in LABELS:
        groups: dict[str, Group] = {}
        samples: dict[str, dict[str, dict[str, list[float]]]] = {}
        for variants, stats in runs:
            value = variants.get(key)
            if value is None:
                continue
            group = groups.setdefault(value, Group(value))
            group.videos += 1
            for platform, entry in stats.platforms.items():
                if entry.status != "ok" or platform not in COMPARED:
                    continue
                group.measured[platform] = group.measured.get(platform, 0) + 1
                for name, _ in COMPARED[platform]:
                    got = metric_value(platform, entry.metrics, name)
                    if got is not None:
                        samples.setdefault(value, {}).setdefault(platform, {}).setdefault(name, []).append(got)
        for value, group in groups.items():
            for platform, count in group.measured.items():
                if count < MIN_VIDEOS:
                    continue
                group.means[platform] = {
                    name: round(sum(values) / len(values), 2)
                    for name, values in samples.get(value, {}).get(platform, {}).items()
                    if values
                }
        if groups:
            comparisons.append(Comparison(key, [groups[v] for v in sorted(groups)]))
    return comparisons, unrecorded
