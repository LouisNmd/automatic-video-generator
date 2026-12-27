"""When the dedicated plan of the first image is written (#467), just before scene 1 is drawn.

A new video gets it on its first drawing; an existing one only when its image is drawn again on purpose. What the
person owns is never replaced: a plan or a prompt they corrected, a dropped or archive picture, an AI clip. A failure
never blocks: the image is then drawn with the current plan.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from loguru import logger

from ..core import costs
from ..core import run_state as rs
from ..core.config import Settings
from ..core.drawings import INDEX, LAYERS_DIR, LayersIndex
from ..core.files import read_json, read_model
from ..core.hashing import sha256_file
from ..core.run_files import load_script, scene_image
from ..core.scene2d_choices import load_choices
from ..core.script_models import Script, Shot, Staging, spoken_words
from ..core.timeline import WordTiming
from ..engines.hook.choice import read_choice
from ..engines.hook.models import HookResult
from ..engines.images.first_image import FirstImage, FirstImageError, FirstImageWriter, Written, sentence_hash
from ..engines.images.image_texts import keep_french
from ..engines.images.origin import drawings_of, image_source
from ..engines.images.shot_review import exclusions, plan_fingerprint, proposal_problems
from ..engines.images.visuals import KeyframeGenerator
from ..engines.images.visuals.prompts import keyframe_prompt
from ..engines.montage.captions import opening_layout
from . import editing

Mode = Literal["call", "reuse"]


def has_image(visuals: Path, index: int) -> bool:
    """Scene ``index`` was drawn: a still (key frame or composed) or a 2D drawing."""
    if scene_image(visuals, index) is not None:
        return True
    layers = read_model(visuals / LAYERS_DIR / INDEX, LayersIndex)
    return layers is not None and any(name.endswith(f":{index}") for name in layers.layers)


def _plan_of(shot: dict[str, Any] | None, staging: dict[str, Any] | None) -> tuple[Any, Any]:
    """A plan in a comparable form, whatever defaults were written."""
    return (
        Shot.model_validate(shot or {"frame": ""}).model_dump(mode="json"),
        None if staging is None else Staging.model_validate(staging).model_dump(mode="json"),
    )


def _dropped_still(visuals: Path) -> bool:
    """A still of scene 1 the program did not make, whatever the mode of the scene: it is the person's."""
    still = scene_image(visuals, 0)
    if still is None:
        return False
    drawn = drawings_of(visuals, 0)
    if image_source(still, KeyframeGenerator.load_index(visuals).scenes.get("0"), drawn) != "generated":
        return True
    # A refused drawing the person chose to keep is theirs too: only « Redessiner » replaces it.
    return any(d.origin == "kept" and d.sha256 == sha256_file(still) for d in drawn)


def _machine_plan(run_dir: Path, script: Script, record: FirstImage | None) -> bool:
    """The plan of scene 1 is one a machine wrote: the script's, the chosen hook's, or ours. In doubt: no."""
    if record is not None and record.fingerprint == plan_fingerprint(script, 0):
        return True
    original = run_dir / editing.ORIGINAL_SCRIPT
    if not original.exists():
        return True  # never edited in the app
    scene = script.scenes[0]
    staging = None if scene.staging is None else scene.staging.model_dump(mode="json")
    current = _plan_of(scene.shot.model_dump(mode="json"), staging)
    # Ours under another sentence: the text changed, the plan did not.
    if record is not None and _plan_of(record.written.shot, record.written.staging or staging) == current:
        return True
    try:
        first = json.loads(original.read_text(encoding="utf-8"))["scenes"][0]
        if _plan_of(first.get("shot"), first.get("staging")) == current:
            return True
        choice, result = read_choice(run_dir), HookResult.load(run_dir)
        entry = None
        if choice is not None and result is not None:
            entry = next((e for e in result.entries if e.id == choice.entry_id), None)
        return (
            entry is not None
            and _plan_of(entry.shot.model_dump(mode="json"), entry.staging.model_dump(mode="json")) == current
        )
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return False


def due(run_dir: Path, settings: Settings, raw: dict[str, Any], explicit: bool) -> Mode | None:
    """Whether scene 1, about to be drawn, gets the dedicated plan first. Nothing is called nor written.

    Args:
        explicit: the image of scene 1 is drawn again on purpose.

    Returns:
        « call » (one paid Claude call), « reuse » (the plan already paid for this sentence) or None.
    """
    if not settings.visuals.first_image:
        return None
    try:
        script = load_script(raw)
    except ValueError:
        return None
    if not script.scenes or exclusions(run_dir, script).get(0) or _dropped_still(run_dir / rs.VISUALS_DIR):
        return None
    record = FirstImage.load(run_dir)
    same = record is not None and record.sentence == sentence_hash(script.scenes[0].text)
    wanted = explicit or (record is not None and not same) or not has_image(run_dir / rs.VISUALS_DIR, 0)
    if not wanted or not _machine_plan(run_dir, script, record):
        return None
    if record is None or not same:
        return "call"
    return None if record.fingerprint == plan_fingerprint(script, 0) else "reuse"


def _zone(sentence: str, settings: Settings) -> str:
    """Where the sentence is written on the first image, in percent of the height (rule 7)."""
    words = [WordTiming(text=w, start=0, end=0) for w in spoken_words(sentence)]
    size = settings.assembler.size
    layout = opening_layout(words, settings.captions, size)
    bottom = 1 - settings.captions.margin_v / size[1]
    top = bottom - len(layout.lines) * 1.2 * layout.font_size / size[1]
    return (
        f"La phrase est écrite à l'écran entre {round(top * 100)} % et {round(bottom * 100)} % de la hauteur "
        f"(0 % = haut) : garde le sujet et le point fort au-dessus de {round(top * 100)} %."
    )


def _verdicts(run_dir: Path) -> list[str]:
    report = read_json(run_dir / rs.FACTCHECK)
    checks = report.get("checks") if isinstance(report, dict) else None
    return [f"{c.get('claim')} ({c.get('verdict')})" for c in checks or [] if isinstance(c, dict)]


def _requests(settings: Settings, script: Script, visuals: Path) -> dict[int, list[str]]:
    """What drawing each scene would send, key frame and 2D drawing."""
    # Late: it loads NumPy and OpenCV.
    from ..engines.images.layers.generator import LayerGenerator

    found = {i: [keyframe_prompt(settings.visuals.style, script, s)] for i, s in enumerate(script.scenes)}
    for spec in LayerGenerator(settings).specs(script.model_dump(mode="json", exclude_none=True), None, visuals)[0]:
        for i in spec.scenes:
            found[i] += [spec.id, spec.prompt]
    return found


def _redraws_others(settings: Settings, before: dict[str, Any], after: dict[str, Any], visuals: Path) -> bool:
    """Another scene, already drawn, would be asked differently (plan variety, side of the light)."""
    old = _requests(settings, load_script(before), visuals)
    new = _requests(settings, load_script(after), visuals)
    return any(old.get(i) != new.get(i) and has_image(visuals, i) for i in old if i)


def _with_plan(raw: dict[str, Any], written: Written) -> dict[str, Any]:
    new: dict[str, Any] = json.loads(json.dumps(raw))
    first = new["scenes"][0]
    first["shot"] = {**(first.get("shot") or {}), **written.shot}
    if written.staging is not None:
        first["staging"] = written.staging
    return new


def _fitted(settings: Settings, run_dir: Path, raw: dict[str, Any], written: Written, chosen: str | None) -> Written:
    """``written``, adjusted so that no other drawn scene has to be drawn again.

    The current staging is kept with the new picture, then the current light too.

    Raises:
        FirstImageError: when no such plan respects the rules.
    """
    visuals = run_dir / rs.VISUALS_DIR
    first = raw["scenes"][0]
    attempts = [written]
    kept = written.model_copy(update={"staging": first.get("staging")})
    light = (first.get("shot") or {}).get("light")
    attempts.append(kept)
    if light:
        attempts.append(kept.model_copy(update={"shot": {**written.shot, "light": light}}))
    for attempt in attempts:
        new = _with_plan(raw, attempt)
        script = load_script(new)
        scene = script.scenes[0]
        if proposal_problems(script, 0, scene.shot, scene.staging, chosen):
            continue
        if not _redraws_others(settings, raw, new, visuals):
            return attempt
    raise FirstImageError("le nouveau plan ferait redessiner d'autres scènes")


def apply(run_dir: Path, settings: Settings, raw: dict[str, Any], explicit: bool) -> dict[str, Any]:
    """Write the dedicated plan of scene 1 when it is due, and return the script to draw. Under ``run.lock``.

    Never raises: a failure keeps the current plan, says so in French, and is tried again at the next redraw.
    """
    try:
        mode = due(run_dir, settings, raw, explicit)
        if mode is None:
            return raw
        script = load_script(raw)
        chosen_entry = load_choices(run_dir / rs.VISUALS_DIR).scenes.get("0")
        chosen = chosen_entry.recipe if chosen_entry else None
        record = FirstImage.load(run_dir)
        if mode == "reuse" and record is not None:
            written = record.written
        else:
            logger.info("Première image : plan en cours d'écriture")
            with costs.context(run_dir, "visuals"), costs.scene(0):
                written = FirstImageWriter(settings).write(
                    script, _verdicts(run_dir), chosen, _zone(script.scenes[0].text, settings)
                )
        written = _fitted(settings, run_dir, raw, written, chosen)
        new = _with_plan(raw, written)
        planned = load_script(new)
        # Kept before the script: stopped in between, the next run applies it again without paying.
        FirstImage(
            sentence=sentence_hash(planned.scenes[0].text),
            fingerprint=plan_fingerprint(planned, 0),
            written=written,
        ).save(run_dir)
        editing.save_edited(run_dir, settings, raw, new, plans_only=True)
        keep_french(run_dir, {planned.scenes[0].shot.frame: written.description_fr})
        return new
    except Exception as e:
        logger.warning(f"Première image : plan non écrit ({e}). L'image est dessinée avec le plan actuel.")
        return raw
