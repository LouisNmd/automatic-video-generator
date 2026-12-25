"""What an edit of the texts does to the paid voice, and how a silent correction is recorded (#302)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..core import run_state as rs
from ..core.config import Settings
from ..core.delivery import scene_deliveries
from ..core.files import write_json_atomic
from ..core.timeline import Timeline
from ..engines.montage.captions import CaptionsGenerator
from ..engines.voice.silent_edits import heard_texts, retext, why_not
from ..engines.voice.voice_generator import TAKE_DATA, VoiceGenerator, scene_beats
from .estimates import estimate_voice


class VoiceImpact(BaseModel):
    """What saving the edited texts would do to the voice already paid for."""

    #: True: the correction cannot be heard, the voice can be kept if the person confirms it.
    silent: bool
    message: str


def _texts(raw: dict[str, Any]) -> list[str]:
    return [str(s.get("text", "")) for s in raw.get("scenes", []) if isinstance(s, dict)]


def _take(run_dir: Path) -> dict[str, Any] | None:
    try:
        cached = json.loads((run_dir / rs.VOICE_DIR / TAKE_DATA).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return cached if isinstance(cached, dict) and cached.get("key") else None


def _valid(settings: Settings, cached: dict[str, Any], raw: dict[str, Any], texts: list[str]) -> bool:
    generator = VoiceGenerator(settings.state_view())
    scenes = raw.get("scenes", [])
    return generator.take_matches(cached["key"], texts, scene_beats(scenes), scene_deliveries(scenes))


def _heard(settings: Settings, cached: dict[str, Any], before: dict[str, Any]) -> list[str] | None:
    """What the take says, scene by scene; None when it was already out of date before this edit."""
    now = heard_texts(cached, _texts(before))
    if not _valid(settings, cached, before, now):
        return None
    stored = cached.get("scene_texts")
    return [str(t) for t in stored] if isinstance(stored, list) and len(stored) == len(now) else now


def voice_impact(
    run_dir: Path, settings: Settings, before: dict[str, Any], after: dict[str, Any]
) -> VoiceImpact | None:
    """None when there is nothing to say: no paid voice, no change of text, or a text the take already reads."""
    cached = _take(run_dir)
    texts = _texts(after)
    tones = scene_deliveries(after.get("scenes", []))
    retoned = tones != scene_deliveries(before.get("scenes", []))
    if cached is None or (texts == _texts(before) and not retoned):
        return None
    heard = _heard(settings, cached, before)
    if heard is None or len(heard) != len(texts) or _valid(settings, cached, after, heard_texts(cached, texts)):
        return None
    if retoned:
        generator = VoiceGenerator(settings.state_view())
        estimate = estimate_voice(settings, len(generator.take_text(texts, tones)))
        price = f" (≈ {estimate.usd:.2f} $)".replace(".", ",")
        return VoiceImpact(silent=False, message=f"La voix sera à refaire{price} : une intonation a changé.")
    recheck = " Le fact-check des scènes modifiées sera à refaire." if settings.factcheck.enabled else ""
    for i, (old, new) in enumerate(zip(heard, texts, strict=True)):
        reason = why_not(old, new) if old != new else None
        if reason:
            generator = VoiceGenerator(settings.state_view())
            estimate = estimate_voice(settings, len(generator.take_text(texts, tones)))
            price = f" (≈ {estimate.usd:.2f} $)".replace(".", ",")
            return VoiceImpact(
                silent=False, message=f"La voix sera à refaire{price} : scène {i + 1}, {reason}.{recheck}"
            )
    return VoiceImpact(
        silent=True,
        message=f"Correction muette possible : la voix déjà générée peut être conservée (aucun coût de voix).{recheck}",
    )


def keep_voice(run_dir: Path, settings: Settings, before: dict[str, Any], after: dict[str, Any], agreed: bool) -> bool:
    """Record the saved correction (the person ``agreed`` it sounds the same) and update the captions. Free.

    Also puts the captions back when the texts return to what the take reads. Returns whether the voice is kept.
    """
    cached = _take(run_dir)
    if cached is None:
        return False
    texts = _texts(after)
    if not _valid(settings, cached, after, heard_texts(cached, texts)):
        impact = voice_impact(run_dir, settings, before, after)
        heard = _heard(settings, cached, before)
        if not (agreed and impact is not None and impact.silent and heard is not None):
            return False
        cached["scene_texts"] = heard
        cached["accepted"] = {str(i): new for i, (old, new) in enumerate(zip(heard, texts, strict=True)) if old != new}
        write_json_atomic(run_dir / rs.VOICE_DIR / TAKE_DATA, cached)
    _update_captions(run_dir, settings, after, texts)
    return True


def _update_captions(run_dir: Path, settings: Settings, raw: dict[str, Any], texts: list[str]) -> None:
    path = run_dir / rs.TIMELINE
    if not path.exists():
        return
    timeline = Timeline.load(path)
    changed = False
    for scene, text in zip(timeline.scenes, texts, strict=False):
        if scene.text != text:
            scene.words, scene.text, changed = retext(scene.words, text), text, True
    if changed:
        timeline.save(path)
        if (run_dir / rs.CAPTIONS).exists():
            CaptionsGenerator(settings).generate(timeline, run_dir / rs.CAPTIONS, raw.get("scenes", []))
