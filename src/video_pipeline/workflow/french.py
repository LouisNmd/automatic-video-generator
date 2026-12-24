"""The English fields of a script, read and written in French (#466).

``script.json`` keeps the English (it goes to the drawing and animation models); ``descriptions_fr.json`` keeps the
French of an English text. A French text that did not change never changes its English: characters and clips would be
paid again.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..connectors.claude import LLMClient
from ..connectors.translation import to_english, translate
from ..core import costs
from ..core.config import Settings
from ..engines.images.image_texts import french_of, keep_french
from .editing import ScriptPatch

__all__ = ["changes", "preview_patch", "to_french", "translate_patch"]


def _english(raw: dict[str, Any], ref: str) -> str:
    """The text a field shows now. ``ref``: ``setting``, ``look:<id>``, ``motion:<i>`` or ``frame:<i>``.

    Raises:
        ValueError: with a French message for a field that does not exist.
    """
    kind, _, key = ref.partition(":")
    try:
        if kind == "setting":
            return str(raw.get("setting") or "")
        if kind == "look":
            return str(next(c for c in raw.get("cast") or [] if c.get("id") == key).get("look") or "")
        if kind in ("motion", "frame") and int(key) >= 0:
            return str((raw["scenes"][int(key)].get("shot") or {}).get(kind) or "")
    except (StopIteration, ValueError, LookupError, TypeError, AttributeError):
        pass
    raise ValueError(f"Champ inconnu : {ref}")


def _targets(patch: ScriptPatch) -> list[tuple[str, str, Any, str]]:
    """The French fields of ``patch``: (reference, French typed, the object to write into, its English attribute)."""
    found: list[tuple[str, str, Any, str]] = []
    if patch.setting_fr is not None:
        found.append(("setting", patch.setting_fr, patch, "setting"))
    for member in patch.cast:
        if member.look_fr is not None:
            found.append((f"look:{member.id}", member.look_fr, member, "look"))
    for scene in patch.scenes:
        for name in ("motion", "frame"):
            typed = None if scene.shot is None else getattr(scene.shot, f"{name}_fr")
            if typed is not None:
                found.append((f"{name}:{scene.index}", typed, scene.shot, name))
    return found


def _changed(run_dir: Path, raw: dict[str, Any], patch: ScriptPatch) -> list[tuple[str, str, Any, str]]:
    """The targets whose French differs from what was shown; an unchanged one is left to its English."""
    changed = []
    for ref, typed, target, attribute in _targets(patch):
        english = _english(raw, ref)
        if typed.strip() != (french_of(run_dir, english) or english).strip():
            changed.append((ref, typed.strip(), target, attribute))
    return changed


def changes(run_dir: Path, raw: dict[str, Any], patch: ScriptPatch) -> bool:
    """Whether a French text of ``patch`` differs from what was shown, so must be translated."""
    return bool(_changed(run_dir, raw, patch))


def preview_patch(run_dir: Path, raw: dict[str, Any], patch: ScriptPatch) -> ScriptPatch:
    """``patch`` with its French standing for the English: what would be redrawn, without any call."""
    patch = patch.model_copy(deep=True)
    for _ref, typed, target, attribute in _changed(run_dir, raw, patch):
        setattr(target, attribute, typed)
    return patch


def translate_patch(
    run_dir: Path, settings: Settings, raw: dict[str, Any], patch: ScriptPatch
) -> tuple[ScriptPatch, dict[str, str]]:
    """``patch`` with its changed French turned into English, in one call, and the pairs to keep once it is saved.

    Raises:
        ValueError: unknown field. RuntimeError: the translation failed (French); nothing is to be saved.
    """
    patch = patch.model_copy(deep=True)
    changed = _changed(run_dir, raw, patch)
    typed = {ref: text for ref, text, _, _ in changed if text}
    found: dict[str, str] = {}
    if typed:
        with costs.context(run_dir, "script"):
            found = to_english(LLMClient(settings), settings, typed)
    pairs: dict[str, str] = {}
    for ref, text, target, attribute in changed:
        english = found.get(ref, "")  # an emptied field stays empty
        setattr(target, attribute, english)
        if english:
            pairs[english] = text
    return patch, pairs


def to_french(run_dir: Path, settings: Settings, raw: dict[str, Any], refs: list[str]) -> None:
    """« Traduire en français » of a video made before: translate the fields not known in French, and keep them.

    Raises:
        ValueError: unknown field. RuntimeError: the translation failed (French).
    """
    missing = {ref: text for ref in refs if (text := _english(raw, ref)).strip() and french_of(run_dir, text) is None}
    if not missing:
        return
    try:
        with costs.context(run_dir, "script"):
            found = translate(LLMClient(settings), settings, "French", missing)
    except Exception as e:
        raise RuntimeError(f"Traduction impossible ({e}). Réessayez.") from e
    if any(ref not in found for ref in missing):
        raise RuntimeError("Traduction incomplète. Réessayez.")
    keep_french(run_dir, {missing[ref]: found[ref] for ref in missing})
