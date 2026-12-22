"""Visuals: a hand-drawn key frame for every scene, with the same characters in every shot.

1. Each cast member of the script gets one reference image (a character
   sheet), drawn once in the video's style (``visuals/cast/<id>.png``).
2. Each scene gets a key frame (``visuals/scene_03.png``) generated from its
   shot (action, framing, light) with the reference images of the characters
   it shows, so that faces and clothes stay the same from one shot to the next.
   The key frames are the first frames of the animated clips.

``visuals/index.json`` remembers what each image was made from: an image is
generated again only when its prompt, its model or one of its reference
images changes, or when it is regenerated on purpose. An image dropped in
``visuals/`` by hand is always kept; a reference image replaced by hand is
used for the next key frames of that character. ``visuals/contact_sheet.html``
shows the cast and every key frame for review.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from loguru import logger
from pydantic import ValidationError

from .. import costs, events
from ..config import Settings, resource_path
from ..scene2d_choices import load_choices, resolved_mode
from ..script_models import Script
from . import history
from .ai_image import GeminiImageGenerator
from .contact_sheet import CONTACT_SHEET, write_contact_sheet
from .images import add_label, sha256
from .models import COMPOSED, MANUAL, ImageEntry, VisualsIndex
from .prompts import character_prompt, keyframe_prompt, scene_cast

__all__ = ["CAST_DIR", "CONTACT_SHEET", "CREDITS", "INDEX", "KeyframeGenerator", "load_script", "scene_image"]

INDEX = "index.json"
CREDITS = "credits.txt"
CAST_DIR = "cast"
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def _find(output_dir: Path, stem: str) -> Path | None:
    for suffix in _IMAGE_SUFFIXES:
        candidate = output_dir / f"{stem}{suffix}"
        if candidate.exists():
            return candidate
    return None


def scene_image(output_dir: Path, index: int) -> Path | None:
    """Return the key frame of scene ``index`` whatever its extension."""
    return _find(output_dir, f"scene_{index:02d}")


def load_script(script: dict[str, Any]) -> Script:
    """Validate ``script.json`` for the cartoon visuals.

    Raises:
        ValueError: with a French message when the script predates the cartoon format or was mis-edited.
    """
    try:
        return Script.model_validate(script)
    except ValidationError as e:
        fields = ", ".join(".".join(str(p) for p in err["loc"]) for err in e.errors()[:5])
        raise ValueError(
            f"script.json n'est pas au format dessin animé (champs en cause : {fields}). S'il date d'avant ce "
            "format, faites-en écrire un nouveau : video-gen regenerate RUN script"
        ) from e


def _key(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


class KeyframeGenerator:
    """Draw the cast once, then one key frame per scene."""

    def __init__(self, settings: Settings, ai: GeminiImageGenerator | None = None) -> None:
        self.settings = settings
        self.ai = ai or GeminiImageGenerator(settings)

    def generate(
        self, raw_script: dict[str, Any], output_dir: Path, force: set[int] | None = None, cast_only: bool = False
    ) -> list[Path | None]:
        """Make sure every character and every 2D-free scene has its image, and return the key frames in order.

        A scene that the 2D engine draws (``resolved_mode`` = « 2d ») gets no key frame (#271): its slot is ``None``
        and an existing image is left untouched. ``force`` always wins.

        Args:
            raw_script: content of ``script.json``.
            output_dir: the run's ``visuals`` folder.
            force: scene indexes whose key frame must be drawn again.
            cast_only: draw the characters only (the « Personnages » stage of the app); no key frame is
                drawn or paid for, and the list returned is empty.

        Raises:
            ValueError: if the script is not in the cartoon format.
            RuntimeError: if some images could not be generated; the others are kept.
        """
        script = load_script(raw_script)
        force = force or set()
        output_dir.mkdir(parents=True, exist_ok=True)
        self._set_aside_archives(output_dir)
        index = self.load_index(output_dir)
        style = self.settings.visuals.style
        errors: list[str] = []

        # 1. The cast first: the key frames depend on these images.
        cast_jobs: dict[str, tuple[str, str]] = {}
        for member in script.cast:
            prompt = character_prompt(style, script, member)
            key = _key(self._model_key(), prompt)
            if self._keep(output_dir, index.cast, member.id, f"{CAST_DIR}/{member.id}", key, forced=False):
                events.scene("visuals", member.id, "reused")
                continue
            cast_jobs[member.id] = (prompt, key)
        for member_id, error in self._run(output_dir, index.cast, cast_jobs, lambda _: [], CAST_DIR).items():
            errors.append(f"personnage {member_id} ({error})")
        if cast_only:
            self.save_index(output_dir, index)
            logger.info(f"Personnages : {len(cast_jobs)} généré(s), {len(script.cast) - len(cast_jobs)} inchangé(s)")
            if errors:
                raise RuntimeError("Personnages non générés : " + " ; ".join(errors) + ". Relancez resume.")
            return []

        # 2. Then one key frame per scene, with its characters' images as references.
        scene_jobs: dict[str, tuple[str, str]] = {}
        references: dict[str, list[Path]] = {}
        skipped = self.skipped(output_dir, script, force)
        for i, scene in enumerate(script.scenes):
            if i in skipped:
                events.scene("visuals", i, "skipped")
                continue
            refs = [_find(output_dir, f"{CAST_DIR}/{c.id}") for c in scene_cast(script, scene)]
            if any(ref is None for ref in refs):
                missing = [c.id for c, ref in zip(scene_cast(script, scene), refs, strict=True) if ref is None]
                errors.append(f"scène {i + 1} (image de référence manquante : {', '.join(missing)})")
                events.scene("visuals", i, "failed", error=f"image de référence manquante : {', '.join(missing)}")
                continue
            ref_paths = [ref for ref in refs if ref is not None]
            prompt = keyframe_prompt(style, script, scene)
            key = _key(self._model_key(), prompt, *(sha256(ref) for ref in ref_paths))
            if self._keep(output_dir, index.scenes, str(i), f"scene_{i:02d}", key, forced=i in force):
                events.scene("visuals", i, "reused")
                continue
            scene_jobs[str(i)] = (prompt, key)
            references[str(i)] = ref_paths
        scene_errors = self._run(output_dir, index.scenes, scene_jobs, lambda name: references[name], "")
        errors += [f"scène {int(name) + 1} ({error})" for name, error in scene_errors.items()]

        # Scenes and characters removed from the script are forgotten.
        for name in [n for n in index.scenes if int(n) >= len(script.scenes)]:
            del index.scenes[name]
        for name in [n for n in index.cast if n not in {c.id for c in script.cast}]:
            del index.cast[name]
        self.save_index(output_dir, index)
        self._write_credits(output_dir)
        sheet = write_contact_sheet(output_dir, script, index, self.settings.visuals.style)
        logger.info(
            f"Visuels : {len(cast_jobs)} personnages et {len(scene_jobs)} images clés générés, "
            f"{len(script.scenes) - len(scene_jobs) - len(skipped)} inchangés, {len(skipped)} en moteur 2D (sans image "
            f"clé). Planche contact : {sheet}"
        )
        if errors:
            raise RuntimeError(
                "Images non générées : "
                + " ; ".join(errors)
                + ". Modifiez le plan (shot) ou le look dans script.json, ou déposez votre image dans visuals/, "
                "puis relancez resume."
            )
        return [scene_image(output_dir, i) for i in range(len(script.scenes))]

    @staticmethod
    def skipped(output_dir: Path, script: Script, force: set[int]) -> set[int]:
        """The scenes that get no key frame: those of the 2D engine, unless forced (#271)."""
        choices = load_choices(output_dir)
        return {
            i
            for i, scene in enumerate(script.scenes)
            if i not in force and resolved_mode(scene, choices.scenes.get(str(i))) == "2d"
        }

    def plan(
        self, raw_script: dict[str, Any], output_dir: Path, force: set[int] | None = None
    ) -> tuple[list[str], list[int]]:
        """What :meth:`generate` would draw, without drawing nor writing anything (for cost estimates).

        Returns:
            The cast ids and the scene indexes that would be generated. A scene
            showing a character that will be redrawn is counted too: its
            reference image changes, so its key frame will be drawn again.
        """
        script = load_script(raw_script)
        force = force or set()
        index = self.load_index(output_dir)
        style = self.settings.visuals.style
        cast: list[str] = []
        for member in script.cast:
            key = _key(self._model_key(), character_prompt(style, script, member))
            if not self._keep(output_dir, index.cast, member.id, f"{CAST_DIR}/{member.id}", key, False, quiet=True):
                cast.append(member.id)
        scenes: list[int] = []
        skipped = self.skipped(output_dir, script, force)
        for i, scene in enumerate(script.scenes):
            if i in skipped:
                continue
            members = scene_cast(script, scene)
            refs = [_find(output_dir, f"{CAST_DIR}/{c.id}") for c in members]
            if any(c.id in cast for c in members) or any(ref is None for ref in refs):
                scenes.append(i)
                continue
            prompt = keyframe_prompt(style, script, scene)
            key = _key(self._model_key(), prompt, *(sha256(ref) for ref in refs if ref is not None))
            if not self._keep(output_dir, index.scenes, str(i), f"scene_{i:02d}", key, i in force, quiet=True):
                scenes.append(i)
        return cast, scenes

    # ----------------------------------------------------------------- steps

    def _model_key(self) -> str:
        return f"{self.ai.model}|{self.settings.visuals.image_size}|{self.settings.visuals.label}"

    @staticmethod
    def _keep(
        output_dir: Path,
        entries: dict[str, ImageEntry],
        name: str,
        stem: str,
        key: str,
        forced: bool,
        quiet: bool = False,
    ) -> bool:
        """True when the existing image is still valid: same key, or dropped by hand (unless forced)."""
        existing = _find(output_dir, stem)
        if existing is None or forced:
            return False
        entry = entries.get(name)
        digest = sha256(existing)
        if entry is not None and entry.kind == COMPOSED and entry.sha256 == digest:
            return True  # composed from the layers: the layers step owns it, not the key frame prompt
        if entry is None or entry.sha256 != digest or entry.kind == MANUAL:
            if not quiet and (entry is None or entry.kind != MANUAL or entry.sha256 != digest):
                logger.info(f"{stem} : image déposée à la main, conservée")
            entries[name] = ImageEntry(
                key=key, file=existing.relative_to(output_dir).as_posix(), kind=MANUAL, sha256=digest
            )
            return True
        return entry.key == key

    def _run(
        self,
        output_dir: Path,
        entries: dict[str, ImageEntry],
        jobs: dict[str, tuple[str, str]],
        refs: Callable[[str], list[Path]],
        folder: str,
    ) -> dict[str, str]:
        """Generate the images of ``jobs`` in parallel; return the errors by name."""
        if not jobs:
            return {}

        def run(name: str) -> ImageEntry:
            prompt, key = jobs[name]
            events.scene("visuals", name, "started")
            stem = f"{folder}/{name}" if folder else f"scene_{int(name):02d}"
            with costs.scene(name if folder else int(name)):
                final = self._draw(prompt, output_dir / f"{stem}.png", refs(name), output_dir, entries.get(name))
            return ImageEntry(
                key=key, file=final.relative_to(output_dir).as_posix(), sha256=sha256(final), prompt=prompt
            )

        errors: dict[str, str] = {}
        with ThreadPoolExecutor(max_workers=max(1, self.settings.visuals.max_workers)) as pool:
            futures = {name: pool.submit(run, name) for name in jobs}
        for name, future in futures.items():
            try:
                entries[name] = future.result()
                logger.info(f"{entries[name].file} : image générée ({self.ai.model})")
                events.scene("visuals", name, "done", detail=entries[name].file)
            except Exception as e:
                logger.error(f"{folder or 'scène'} {name} : génération en échec ({e})")
                events.scene("visuals", name, "failed", error=str(e))
                errors[name] = str(e)
        return errors

    def _draw(
        self,
        prompt: str,
        target: Path,
        references: list[Path],
        visuals_dir: Path | None = None,
        previous: ImageEntry | None = None,
    ) -> Path:
        """Generate the image, then set the previous one aside (never delete it, #238) and put the new one in place.

        A failed generation raises before anything moves: the current image and the history stay as they were.
        """
        new = self.ai.generate(prompt, target.with_name(target.stem + ".new.png"), references)
        label = self.settings.visuals.label
        if label:
            labelled = new.with_name(target.stem + ".labelled.png")
            add_label(new, labelled, label, resource_path(self.settings.captions.fonts_dir))
            new.unlink()
            new = labelled
        if visuals_dir is not None:
            history.archive(visuals_dir, target.with_suffix(""), previous)
        for suffix in _IMAGE_SUFFIXES:
            target.with_suffix(suffix).unlink(missing_ok=True)
        new.replace(target)
        return target

    # --------------------------------------------------------------- files

    @staticmethod
    def _set_aside_archives(output_dir: Path) -> None:
        """Move the images of a run made before the cartoon format to ``visuals/archives/``.

        Without this, they would be taken for images dropped by hand and kept.
        """
        path = output_dir / INDEX
        if not path.exists():
            return
        raw = json.loads(path.read_text(encoding="utf-8"))
        if "cast" in raw or "scenes" in raw:
            return
        archive = output_dir / "archives"
        archive.mkdir(exist_ok=True)
        for item in list(output_dir.iterdir()):
            if item.name.startswith("scene_") or item.name in (INDEX, CONTACT_SHEET, "candidates"):
                shutil.move(str(item), str(archive / item.name))
        logger.warning(f"Images d'archive de l'ancien format déplacées dans {archive}")

    def _write_credits(self, output_dir: Path) -> None:
        """Disclosure used in the post caption (``publishing``)."""
        from ..archive import records  # it reads this module

        (output_dir.parent / CREDITS).write_text(f"Illustrations générées par IA ({self.ai.model})\n", encoding="utf-8")
        records.sync_credits(output_dir.parent)

    @staticmethod
    def load_index(output_dir: Path) -> VisualsIndex:
        path = output_dir / INDEX
        if not path.exists():
            return VisualsIndex()
        return VisualsIndex.model_validate_json(path.read_text(encoding="utf-8"))

    @staticmethod
    def save_index(output_dir: Path, index: VisualsIndex) -> None:
        index.scenes = dict(sorted(index.scenes.items(), key=lambda kv: int(kv[0])))
        (output_dir / INDEX).write_text(index.model_dump_json(indent=2), encoding="utf-8")
