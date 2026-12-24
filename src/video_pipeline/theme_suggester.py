"""Theme suggester for historical anecdotes videos (#438).

Two grouped calls at most: Claude writes a few more themes than asked, then a cold reader, who never sees the writing
instructions, drops or rewords the ambiguous ones. Free filters run in between. No web search: a theme is never
« verified », the fact-check of the script stays the judge.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from .core.config import Settings
from .core.prompt_files import load_system_prompt
from .core.run_state import ANGLE_MAX_LENGTH, CONTEXT_MAX_LENGTH, MANIFEST
from .core.script_models import Emotion
from .llm import LLMClient
from .motion_writer import write_json_atomic
from .script_style import capitalised, numbers_in

#: The last list of themes, in the working folder.
THEMES_FILE = "themes.json"
#: Videos whose subject is given to the writer, so that it proposes other stories.
RECENT_VIDEOS = 100
_TEXTS = ("title", "subject", "angle", "context")


class Theme(BaseModel):
    title: str = Field(description="Nom de travail, 3 à 8 mots.")
    subject: str = Field(description="Ce qui s'est passé : 1 ou 2 phrases complètes.")
    angle: str = Field(description="Comment le raconter : 1 ou 2 phrases.")
    context: str = Field(description="Ce qu'il faut savoir : 3 à 5 phrases.")
    emotion: Emotion = Field(default="surprise", description="awe (émerveillement), surprise ou tension.")
    estimated_seconds: int = Field(default=0, description="Durée qu'il faudrait pour raconter clairement l'histoire.")


class ThemeList(BaseModel):
    themes: list[Theme]


class ThemeReading(BaseModel):
    id: int
    understood: str
    problems: list[str]
    verdict: Literal["clair", "corrige", "ecarte"]
    title: str
    subject: str
    angle: str
    context: str


class ReadingList(BaseModel):
    readings: list[ThemeReading]


class SuggestedThemes(BaseModel):
    themes: list[Theme]
    requested: int
    #: False when the cold reader could not answer: the themes are shown as « non relus ».
    reviewed: bool = True
    date: str = ""


def wanted(count: int) -> int:
    """Themes asked to the writer for ``count`` shown: a few more, so that some can be dropped."""
    return count + max(1, math.ceil(count * 0.375))


def _words(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    return {word for word in re.findall(r"[a-z0-9]+", plain) if len(word) > 3}


def same_story(a: str, b: str) -> bool:
    """A plain check of two subjects or titles: most of the words of the shorter one are in the other."""
    left, right = _words(a), _words(b)
    if min(len(left), len(right)) < 2:
        return bool(left) and left == right
    return len(left & right) / min(len(left), len(right)) >= 0.7


def filter_themes(themes: Sequence[Theme], existing: Sequence[str]) -> list[Theme]:
    """The free filters: empty or too long fields, a story already made or proposed twice."""
    kept: list[Theme] = []
    for theme in themes:
        theme = theme.model_copy(update={name: getattr(theme, name).strip() for name in _TEXTS})
        if not all(getattr(theme, name) for name in _TEXTS):
            reason = "champ vide"
        elif not 2 <= len(theme.title.split()) <= 10 or len(theme.subject) > 500:
            reason = "titre ou sujet hors longueur"
        elif len(theme.angle) > ANGLE_MAX_LENGTH or len(theme.context) > CONTEXT_MAX_LENGTH:
            reason = "angle ou contexte trop long"
        elif any(same_story(mine, old) for old in existing for mine in (theme.subject, theme.title)):
            reason = "histoire déjà faite ou proposée"
        elif any(same_story(theme.subject, other.subject) for other in kept):
            reason = "doublon dans la liste"
        else:
            kept.append(theme)
            continue
        logger.info(f"Thème écarté ({reason}) : {theme.title}")
    return kept


def _new_facts(before: Theme, after: Theme) -> bool:
    """A rewording that says a number or a proper noun the theme did not."""
    old = " ".join(getattr(before, name) for name in _TEXTS)
    new = [getattr(after, name) for name in _TEXTS]
    known = {word.lower() for word, _ in capitalised(old)} | {word.lower() for word in re.findall(r"\w+", old)}
    if numbers_in(" ".join(new)) - numbers_in(old):
        return True
    return any(not opening and word.lower() not in known for text in new for word, opening in capitalised(text))


def apply_readings(themes: Sequence[Theme], readings: Sequence[ThemeReading]) -> list[Theme]:
    """Drop or reword each theme as the cold reader said; a theme it did not judge is dropped."""
    by_id = {reading.id: reading for reading in readings}
    kept: list[Theme] = []
    for i, theme in enumerate(themes):
        reading = by_id.get(i)
        if reading is not None and reading.verdict == "clair":
            kept.append(theme)
            continue
        if reading is not None and reading.verdict == "corrige":
            changes = {name: getattr(reading, name).strip() for name in _TEXTS if getattr(reading, name).strip()}
            fixed = theme.model_copy(update=changes)
            if changes and not _new_facts(theme, fixed) and filter_themes([fixed], []):
                kept.append(fixed)
                continue
        logger.info(f"Thème écarté à la relecture : {theme.title}")
    return kept


def existing_subjects(output_dir: Path) -> list[str]:
    """Subjects and titles of the most recent videos, then those of the last list of themes."""
    found: list[tuple[str, list[str]]] = []
    for manifest in output_dir.glob(f"*/{MANIFEST}"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            texts = [str(data.get(key) or "").strip() for key in ("topic", "title")]
        except (OSError, ValueError, AttributeError):
            continue
        found.append((manifest.parent.name, [text for text in texts if text]))
    recent = sorted(found, reverse=True)[:RECENT_VIDEOS]
    last = load_themes(output_dir)
    return [text for _, texts in recent for text in texts] + [t.subject for t in (last.themes if last else [])]


def load_themes(output_dir: Path) -> SuggestedThemes | None:
    try:
        return SuggestedThemes.model_validate_json((output_dir / THEMES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class ThemeSuggester:
    """Suggest surprising historical themes using Claude."""

    def __init__(self, settings: Settings, llm: LLMClient | None = None) -> None:
        self.settings = settings
        self.llm = llm or LLMClient(settings)

    def suggest(self, count: int = 8, seed: str | None = None) -> SuggestedThemes:
        """``count`` themes at most, kept as the last list of the working folder."""
        output = self.settings.output_dir
        existing = existing_subjects(output)
        asked = wanted(count)
        model = self.settings.llm.suggest_model
        logger.info(f"Generating {asked} theme suggestions")
        written = self.llm.parse(
            self._system_prompt(),
            self._user_prompt(asked, seed, existing),
            ThemeList,
            model=model,
            max_tokens=max(self.settings.llm.max_tokens, 6_000 + 900 * asked),
        )
        themes = filter_themes(written.themes, existing)
        reviewed = True
        if themes:
            try:
                themes = apply_readings(themes, self._read(themes, model))
            except Exception as e:  # the themes are paid for: shown, and said not to have been read
                logger.warning(f"Relecture des thèmes impossible : {e}")
                reviewed = False
        low, high = self.settings.project.target_duration_seconds
        # Stable: the stories that fit the duration of the settings first, in the order written.
        themes.sort(key=lambda t: bool(t.estimated_seconds) and not low * 0.8 <= t.estimated_seconds <= high * 1.2)
        result = SuggestedThemes(
            themes=themes[:count],
            requested=count,
            reviewed=reviewed,
            date=datetime.now().astimezone().isoformat(timespec="seconds"),
        )
        if result.themes:
            output.mkdir(parents=True, exist_ok=True)
            write_json_atomic(output / THEMES_FILE, result.model_dump(mode="json"))
        logger.success(f"{len(result.themes)} thèmes sur {count} demandés")
        return result

    def _read(self, themes: list[Theme], model: str) -> list[ThemeReading]:
        shown: list[dict[str, Any]] = [{"id": i, **t.model_dump(include=set(_TEXTS))} for i, t in enumerate(themes)]
        answer = self.llm.parse(
            load_system_prompt("theme_reader_system.txt"),
            json.dumps(shown, ensure_ascii=False, indent=1),
            ReadingList,
            model=model,
            max_tokens=max(self.settings.llm.max_tokens, 4_000 + 700 * len(themes)),
        )
        return answer.readings

    @staticmethod
    def _system_prompt() -> str:
        return load_system_prompt("theme_system.txt")

    def _user_prompt(self, count: int, seed: str | None, existing: Sequence[str] = ()) -> str:
        low, high = self.settings.project.target_duration_seconds
        prompt = (
            f"Propose {count} thèmes. Chaque histoire doit pouvoir se raconter clairement en {low} à {high} "
            "secondes (environ une information par scène, sans épisode annexe)."
        )
        if seed:
            prompt += f"\nInspire-toi de cette direction : {seed}"
        if existing:
            prompt += "\n\nCes histoires sont déjà faites ou proposées, donnes-en d'autres :\n- " + "\n- ".join(
                existing
            )
        return prompt
