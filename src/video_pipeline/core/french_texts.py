"""The French of the English texts of a video (``visuals/descriptions_fr.json``), keyed by the English one (#391).

A cache beside the run, in no fingerprint: once an English text changes, its old French is never shown.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from .files import write_json_atomic
from .hashing import sha256_text
from .run_state import VISUALS_DIR
from .script_models import Script

#: French translations of English texts, keyed by the fingerprint of the English one. Never a cache key.
TRANSLATIONS = "descriptions_fr.json"


class _Translations(BaseModel):
    french: dict[str, str] = Field(default_factory=dict)


def text_hash(text: str) -> str:
    return sha256_text(text)[:16]


def _translations(run_dir: Path) -> _Translations:
    try:
        return _Translations.model_validate_json((run_dir / VISUALS_DIR / TRANSLATIONS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _Translations()


def french_of(run_dir: Path, text: str) -> str | None:
    """The French of ``text`` as it reads now; an older translation is never shown."""
    return _translations(run_dir).french.get(text_hash(text))


def keep_french(run_dir: Path, pairs: dict[str, str]) -> None:
    """Remember translations (English text -> French text)."""
    if not pairs:
        return
    data = _translations(run_dir)
    data.french.update({text_hash(english): french for english, french in pairs.items() if english and french})
    (run_dir / VISUALS_DIR).mkdir(parents=True, exist_ok=True)
    write_json_atomic(run_dir / VISUALS_DIR / TRANSLATIONS, data.model_dump())


def written_french(script: Script) -> dict[str, str]:
    """The pairs Claude wrote with the script itself (#466): setting, looks and motions. A missing one is left out."""
    pairs = [(script.setting, script.setting_fr)]
    pairs += [(member.look, member.look_fr) for member in script.cast]
    pairs += [(scene.shot.motion, scene.shot.motion_fr) for scene in script.scenes]
    return {english: french.strip() for english, french in pairs if english and french.strip()}
