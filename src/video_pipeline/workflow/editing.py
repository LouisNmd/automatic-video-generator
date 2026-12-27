"""Simple corrections from the app: a few fields of ``script.json``, and images dropped on a scene or a character.

This is a validation cockpit, not an editing suite. Scenes are added, removed or moved by
:mod:`..scene_structure` alone (#300). Here only the fields below can change; everything else
of the script (claims, beats, cast list…) is kept as it is.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from ..core import run_files
from ..core import run_state as rs
from ..core.config import Settings
from ..core.delivery import DELIVERIES, NEUTRAL
from ..core.emphasis import emphasis_problem
from ..core.files import write_json_atomic
from ..core.hashing import sha256_file
from ..core.run_files import load_script, scene_image
from ..core.run_lock import run_lock
from ..core.script_models import EMOTIONS, Camera, Staging, estimated_duration, first_sentence
from ..core.script_rules import duration_offset, validate_script
from ..engines.images.layers.generator import LayerGenerator
from ..engines.images.layers.scene_files import merge_scene
from ..engines.images.origin import drawings_of
from ..engines.images.visuals import CAST_DIR, KeyframeGenerator, history
from ..engines.images.visuals.models import GENERATED, MANUAL, ImageEntry
from ..engines.publishing.base import normalize_hashtags
from ..engines.script import scene_structure
from . import silent_voice
from .refused import Refused
from .silent_voice import VoiceImpact
from .validation import StageState, revalidate_after_edit, stage_states

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
MAX_IMAGE_BYTES = 40 * 1024 * 1024
#: The script as it was before the first edit in the app (« revenir au texte d'origine »), written once.
ORIGINAL_SCRIPT = rs.SCRIPT_ORIGINAL
#: A prompt longer than this is not useful to the image or video model: a warning, not a refusal.
MAX_PROMPT_CHARS = 1500


class ShotPatch(BaseModel):
    frame: str | None = None
    motion: str | None = None
    camera: Camera | None = None
    light: str | None = None
    characters: list[str] | None = None
    #: Typed in French: translated before saving (:mod:`.french`), never written in the script.
    frame_fr: str | None = Field(default=None, exclude=True)
    motion_fr: str | None = Field(default=None, exclude=True)


class ScenePatch(BaseModel):
    """A scene's changes. An empty ``image_prompt`` / ``motion_prompt`` gives back the generated prompt."""

    index: int
    text: str | None = None
    shot: ShotPatch | None = None
    image_prompt: str | None = None
    motion_prompt: str | None = None
    #: Claims to be fact-checked (None = unchanged). Changed from the fact-check stage only.
    claims: list[str] | None = None
    #: Key word of the scene (a word or a group of 3 at most, as written in the text); ``""`` removes it.
    emphasis: str | None = None
    #: How the voice says the scene (#499): an id of ``core.delivery``, or ``neutral`` / ``""``.
    delivery: str | None = None
    #: Place and object of the 2D plan (``staging``), in English: texts only, the closed lists are not edited here.
    decor: str | None = None
    object: str | None = None
    #: The whole 2D description of the scene, when a new plan is accepted (#434).
    staging: Staging | None = None


#: At most this many claims per scene, each at most this long (characters).
MAX_CLAIMS = 5
MAX_CLAIM_CHARS = 300


def check_claims(claims: list[str]) -> list[str]:
    """The claims, stripped, if they follow the rules.

    Raises:
        ValueError: with a French message.
    """
    cleaned = [claim.strip() for claim in claims]
    if len(cleaned) > MAX_CLAIMS:
        raise ValueError(f"Une scène a {MAX_CLAIMS} affirmations au plus (il y en a {len(cleaned)}).")
    if any(not claim for claim in cleaned):
        raise ValueError("Une affirmation ne peut pas être vide : retirez la ligne ou écrivez l'affirmation.")
    too_long = [claim for claim in cleaned if len(claim) > MAX_CLAIM_CHARS]
    if too_long:
        raise ValueError(f"Une affirmation fait plus de {MAX_CLAIM_CHARS} caractères : raccourcissez-la.")
    return cleaned


class CastPatch(BaseModel):
    id: str
    look: str | None = None
    look_fr: str | None = None


class ScriptPatch(BaseModel):
    """The fields the app may change (None = unchanged)."""

    title: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None
    #: Time and place of the story, in English (the image prompts use it).
    setting: str | None = None
    #: The same, typed in French: translated before saving (#466).
    setting_fr: str | None = None
    #: "warm" or "cold": the palette of the whole film (checked when the script is validated).
    palette: str | None = None
    #: ``awe`` / ``surprise`` / ``tension`` (the emotion aimed at); an empty string clears it (#114).
    emotion: str | None = None
    scenes: list[ScenePatch] = Field(default_factory=list)
    cast: list[CastPatch] = Field(default_factory=list)
    #: The person ticked « ne change pas la prononciation »: the voice is kept (#302).
    silent_voice: bool | None = None


class ScriptCheck(BaseModel):
    #: What the edit does to the paid voice (#302); None when there is nothing to say.
    voice: VoiceImpact | None = None
    #: False when the edited script cannot be used at all (then ``error`` says why).
    valid: bool
    error: str | None = None
    #: Rules of a good short that are not met (hook length, number of scenes…): shown, not blocking.
    problems: list[str] = Field(default_factory=list)
    #: Spoken duration estimated from the number of words.
    duration: float | None = None
    #: ``too_long`` / ``too_short`` when the script is more than 15 % outside the duration aimed at: a strong
    #: warning, not a blocking error.
    duration_off: Literal["too_long", "too_short"] | None = None


def apply_patch(raw: dict[str, Any], patch: ScriptPatch) -> dict[str, Any]:
    """A copy of ``raw`` with the patch applied.

    Raises:
        ValueError: for an unknown scene index or character id (French message).
    """
    script: dict[str, Any] = json.loads(json.dumps(raw))
    for name in ("title", "description", "hashtags"):
        value = getattr(patch, name)
        if value is not None:
            script[name] = normalize_hashtags(value) if name == "hashtags" else value
    if patch.setting is not None:
        script["setting"] = patch.setting.strip()
    if patch.palette is not None:
        script["palette"] = patch.palette.strip()
    if patch.emotion is not None:
        emotion = patch.emotion.strip()
        if not emotion:
            script.pop("emotion", None)
        elif emotion not in EMOTIONS:
            raise ValueError(f"Émotion inconnue : « {emotion} » (attendu : {', '.join(EMOTIONS)})")
        else:
            script["emotion"] = emotion
    scenes = script.get("scenes") or []
    for change in patch.scenes:
        if not 0 <= change.index < len(scenes):
            raise ValueError(f"Scène {change.index + 1} inconnue")
        scene = scenes[change.index]
        if change.text is not None:
            scene["text"] = change.text.strip()
        if change.shot is not None:
            shot = scene.setdefault("shot", {})
            update = change.shot.model_dump(exclude_none=True)
            if "frame" in update:
                shot.pop("action", None)  # ancien champ d'un script de l'ancien format, remplacé par frame
            shot.update(update)
        if change.staging is not None:
            scene["staging"] = change.staging.model_dump(mode="json", exclude_defaults=True)
        if change.claims is not None:
            scene["claims"] = check_claims(change.claims)
        if change.emphasis is not None:
            word = " ".join(change.emphasis.split())
            problem = emphasis_problem(str(scene.get("text", "")), word)
            if problem:
                raise ValueError(f"Scène {change.index + 1} : {problem}.")
            scene["emphasis"] = word or None
        if change.delivery is not None:
            if change.delivery in ("", NEUTRAL):
                scene.pop("delivery", None)
            elif change.delivery in DELIVERIES:
                scene["delivery"] = change.delivery
            else:
                raise ValueError(f"Scène {change.index + 1} : intonation inconnue « {change.delivery} ».")
        if change.image_prompt is not None:
            scene["image_prompt"] = change.image_prompt.strip() or None
        if change.motion_prompt is not None:
            scene["motion_prompt"] = change.motion_prompt.strip() or None
        for name, value, label in (("decor", change.decor, "Le décor"), ("object", change.object, "L'objet")):
            if value is None:
                continue
            if not isinstance(scene.get("staging"), dict):
                raise ValueError(f"Scène {change.index + 1} : pas de mise en scène pour le moteur 2D.")
            if not value.strip():
                raise ValueError(f"{label} ne peut pas être vide.")
            scene["staging"][name] = value.strip()
    cast = {member.get("id"): member for member in script.get("cast") or [] if isinstance(member, dict)}
    for member_change in patch.cast:
        if member_change.id not in cast:
            raise ValueError(f"Personnage {member_change.id} inconnu")
        if member_change.look is not None:
            cast[member_change.id]["look"] = member_change.look.strip()
    return script


#: Fields edited from another stage than « Script »: « Ambiance » and « Publication » (#407).
_OTHER_STAGE_FIELDS = ("title", "description", "hashtags", "setting", "palette")


def outside_script(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """True when something changed, and only fields edited from « Ambiance » or « Publication »."""
    kept = [{k: v for k, v in raw.items() if k not in _OTHER_STAGE_FIELDS} for raw in (before, after)]
    return before != after and kept[0] == kept[1]


def only_deliveries(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """True when nothing but intonations changed: the text and the facts are what was validated (#499)."""

    def without(raw: dict[str, Any]) -> dict[str, Any]:
        scenes = [{k: v for k, v in s.items() if k != "delivery"} for s in raw.get("scenes") or []]
        return {**raw, "scenes": scenes}

    return before != after and without(before) == without(after)


def check_script(raw: dict[str, Any], settings: Settings) -> ScriptCheck:
    try:
        script = load_script(raw)
    except ValueError as e:
        return ScriptCheck(valid=False, error=str(e))
    known = {member.id for member in script.cast}
    unknown = sorted({c for scene in script.scenes for c in scene.shot.characters} - known)
    if unknown:
        return ScriptCheck(valid=False, error=f"Personnages inconnus dans les plans : {', '.join(unknown)}")
    empty = [i for i, scene in enumerate(script.scenes) if not scene.text.strip()]
    if empty:
        return ScriptCheck(valid=False, error=f"Texte vide : scène(s) {', '.join(str(i + 1) for i in empty)}")
    long_prompts = [
        f"Scène {i + 1} : {label} très long ({len(text)} caractères)"
        for i, scene in enumerate(script.scenes)
        for label, text in (
            ("prompt d'image", scene.image_prompt or ""),
            ("prompt de mouvement", scene.motion_prompt or ""),
        )
        if len(text) > MAX_PROMPT_CHARS
    ]
    return ScriptCheck(
        valid=True,
        problems=validate_script(script, settings) + long_prompts,
        duration=round(estimated_duration(script, settings), 1),
        duration_off=duration_offset(script, settings),
    )


def _follow_hook(path: Path, raw: dict[str, Any]) -> None:
    """``hook`` is the first sentence of scene 1: it follows when that text is edited (#369)."""
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
        before = previous["scenes"][0]["text"]
        after = str(raw["scenes"][0]["text"])
    except (OSError, ValueError, LookupError, TypeError):
        return
    # A caller that set ``hook`` itself (hook choice, going back) is left alone.
    if after != before and raw.get("hook") == previous.get("hook"):
        raw["hook"] = first_sentence(after).strip()


def save_script(run_dir: Path, raw: dict[str, Any]) -> None:
    """Atomic write: a temporary file, then a rename (a crash never leaves half a script)."""
    _follow_hook(run_dir / rs.SCRIPT, raw)
    write_json_atomic(run_dir / rs.SCRIPT, raw, newline=True, make_parents=True)


def keep_original(run_dir: Path) -> None:
    """Copies the script as it is now, once, before the first app edit (the generated text, for the restore)."""
    target = run_dir / ORIGINAL_SCRIPT
    if not target.exists() and (run_dir / rs.SCRIPT).exists():
        shutil.copyfile(run_dir / rs.SCRIPT, target)


def read_original(run_dir: Path) -> dict[str, Any] | None:
    """The script before the first app edit, or None when nothing was edited yet."""
    try:
        data = json.loads((run_dir / ORIGINAL_SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_edited(
    run_dir: Path,
    settings: Settings,
    before: dict[str, Any],
    raw: dict[str, Any],
    silent: bool = False,
    plans_only: bool = False,
) -> ScriptCheck:
    """The one way an edited script is written.

    Raises:
        ValueError: with a French message, when the script breaks a rule; nothing is written.
    """
    check = check_script(raw, settings)
    if not check.valid:
        raise ValueError(check.error or "Script invalide")
    # The fingerprint of « Script » is the whole file: a change made from « Ambiance » or « Publication » must not
    # send it back to « to redo » (#407). Read before writing: a script already stale stays so.
    # ``plans_only``: images accepted from « Ambiance » or « Scènes » (#434), no spoken text changes.
    keeps_script = (plans_only or outside_script(before, raw) or only_deliveries(before, raw)) and any(
        view.stage == "script" and view.status == "validated" for view in stage_states(run_dir, settings)
    )
    keep_original(run_dir)
    _mark_generated(run_dir, settings)
    save_script(run_dir, raw)
    if keeps_script:
        revalidate_after_edit(run_dir, settings, "script")
    if silent_voice.keep_voice(run_dir, settings, before, raw, silent) and silent:
        revalidate_after_edit(run_dir, settings, "script")  # the person has just written this very text
    return check


def restructure(
    run_dir: Path,
    settings: Settings,
    change: Callable[[dict[str, Any]], tuple[dict[str, Any], dict[int, int], list[str]]],
) -> list[str]:
    """Add, remove or move a scene (#300): the script, then the verdicts that follow their scene. The warnings.

    Raises:
        Refused: when the scenes of this run cannot change any more.
    """
    with run_lock(run_dir, "scenes"):
        allowed, reason = scene_structure.scene_edit_allowed(run_dir)
        if not allowed:
            raise Refused(reason)
        before = run_files.read_script(run_dir)
        raw, mapping, warnings = change(before)
        keep_original(run_dir)
        _mark_generated(run_dir, settings)
        save_script(run_dir, raw)
        scene_structure.move_factcheck(run_dir, mapping)
        if check_script(raw, settings).valid:
            revalidate_after_edit(run_dir, settings, "script")
    return warnings


def save_fixed_scene(
    run_dir: Path, settings: Settings, before: dict[str, Any], raw: dict[str, Any], silent: bool
) -> list[StageState]:
    """The correction of a scene the fact-check contested: « Script » stays validated, the check is to redo."""
    with run_lock(run_dir, "factcheck-fix"):
        keep_original(run_dir)
        _mark_generated(run_dir, settings)
        save_script(run_dir, raw)
        silent_voice.keep_voice(run_dir, settings, before, raw, silent)
        return revalidate_after_edit(run_dir, settings, "script")


def _follow_image(settings: Settings, raw: dict[str, Any], visuals: Path, scene: int) -> None:
    """The drawing of a scene follows its new image (#475): it is what the 2D engine animates."""
    try:
        LayerGenerator(settings).sync_scene(raw, visuals, scene)
    except ValueError as e:  # a script from before the cartoon format: nothing animates it
        logger.debug(f"scène {scene + 1} : pas de dessin à mettre à jour ({e})")


def _frame_key(settings: Settings, raw: dict[str, Any], visuals: Path, scene: int) -> Callable[[], str | None]:
    return lambda: KeyframeGenerator(settings).key_of(raw, visuals, scene)


def _mark_generated(run_dir: Path, settings: Settings) -> None:
    """Drawings marked « manuel » by mistake when a video of before #475 was put together (#507): marked generated
    again, with the key of the script **as it still is**, just before it changes. So the new text draws them again
    and nothing else becomes « à refaire ». Opening a video writes nothing.
    """
    visuals = run_dir / rs.VISUALS_DIR
    index = KeyframeGenerator.load_index(visuals)
    mistaken = [
        int(name)
        for name, entry in index.scenes.items()
        if entry.kind == MANUAL
        and not entry.key
        and not entry.restored
        and (image := scene_image(visuals, int(name))) is not None
        and any(d.origin == "generated" and d.sha256 == sha256_file(image) for d in drawings_of(visuals, int(name)))
    ]
    if not mistaken:
        return
    raw = run_files.read_script(run_dir)
    for scene in mistaken:
        key = KeyframeGenerator(settings).key_of(raw, visuals, scene)
        if key:
            index.scenes[str(scene)].kind, index.scenes[str(scene)].key = GENERATED, key
    KeyframeGenerator.save_index(visuals, index)


def put_image(run_dir: Path, settings: Settings, raw: dict[str, Any], kind: str, name: str, data: bytes) -> None:
    """Put an image of the person in place of a character's reference or of the image of a scene (free).

    Raises:
        ValueError: an unknown target or an unreadable image.
        RunLockedError: the run is busy.
    """
    stem = image_stem(run_dir, raw, kind, name)
    image_suffix(data)
    visuals = run_dir / rs.VISUALS_DIR
    with run_lock(run_dir, "drop-image"):
        if kind == "scene":
            merge_scene(visuals, int(name), _frame_key(settings, raw, visuals, int(name)))
        drop_image(stem, data, visuals)
        if kind == "scene":
            _follow_image(settings, raw, visuals, int(name))


def restore_image(run_dir: Path, settings: Settings, raw: dict[str, Any], kind: str, name: str, version: str) -> None:
    """Put an older version of an image back (#238); the current one joins the history."""
    stem = image_stem(run_dir, raw, kind, name)
    visuals = run_dir / rs.VISUALS_DIR
    with run_lock(run_dir, "restore-image"):
        if kind == "scene":
            merge_scene(visuals, int(name), _frame_key(settings, raw, visuals, int(name)))
        index = KeyframeGenerator.load_index(visuals)
        entries = index.cast if kind == "cast" else index.scenes
        key = name if kind == "cast" else str(int(name))
        entries[key] = history.restore(visuals, stem, version, entries.get(key))
        KeyframeGenerator.save_index(visuals, index)
        if kind == "scene":
            _follow_image(settings, raw, visuals, int(name))


def image_suffix(data: bytes) -> str:
    """The file extension of an image from its first bytes.

    Raises:
        ValueError: if it is not a PNG, JPEG or WebP image, or is too big.
    """
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image trop lourde (40 Mo au plus)")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("Format non reconnu : déposez une image PNG, JPEG ou WebP")


def image_stem(run_dir: Path, raw: dict[str, Any], kind: str, name: str) -> Path:
    """``visuals/scene_NN`` or ``visuals/cast/<id>`` (without extension), after checking the target exists."""
    visuals = run_dir / rs.VISUALS_DIR
    if kind == "scene":
        if not name.isdigit() or int(name) >= len(raw.get("scenes") or []):
            raise ValueError(f"Scène {int(name) + 1 if name.isdigit() else name} inconnue")
        return visuals / f"scene_{int(name):02d}"
    if kind == "cast":
        if name not in {m.get("id") for m in raw.get("cast") or [] if isinstance(m, dict)}:
            raise ValueError(f"Personnage {name} inconnu")
        return visuals / CAST_DIR / name
    raise ValueError("Cible inconnue")


def drop_image(stem: Path, data: bytes, visuals_dir: Path | None = None) -> Path:
    """Save an image dropped by hand; the files of the same image under another extension are removed.

    The engine keeps a hand-dropped image (its hash differs from the generated one), and a new
    reference image of a character makes every shot showing that character drawn again.
    """
    suffix = image_suffix(data)
    stem.parent.mkdir(parents=True, exist_ok=True)
    target = stem.with_suffix(suffix)
    tmp = stem.with_name(stem.name + ".upload" + suffix)
    tmp.write_bytes(data)
    if visuals_dir is not None:
        history.archive(visuals_dir, stem, _index_entry(visuals_dir, stem))  # the image it replaces is kept (#238)
    for other in IMAGE_SUFFIXES:
        stem.with_suffix(other).unlink(missing_ok=True)
    tmp.replace(target)
    return target


def _index_entry(visuals_dir: Path, stem: Path) -> ImageEntry | None:
    """What ``index.json`` remembers about the image at ``stem`` (None when nothing)."""

    index = KeyframeGenerator.load_index(visuals_dir)
    place = history.place_of(visuals_dir, stem)
    if place.startswith(f"{CAST_DIR}/"):
        return index.cast.get(place.split("/", 1)[1])
    digits = place.removeprefix("scene_")
    return index.scenes.get(str(int(digits))) if digits.isdigit() else None


def delete_image(stem: Path, visuals_dir: Path | None = None) -> bool:
    """Take an image out of its place; with ``visuals_dir`` it is set aside in the history instead of deleted."""
    if visuals_dir is not None:
        return bool(history.archive(visuals_dir, stem, _index_entry(visuals_dir, stem)))
    removed = False
    for suffix in IMAGE_SUFFIXES:
        path = stem.with_suffix(suffix)
        if path.exists():
            path.unlink()
            removed = True
    return removed
