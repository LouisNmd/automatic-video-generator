"""The animation model and duration chosen for one scene."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..core.clip_index import ClipsIndex
from ..core.clip_models import get_model
from ..core.config import Settings
from ..core.run_lock import run_lock
from ..core.run_state import CLIPS_DIR
from ..engines.clips.generator import ClipGenerator


def store_scene_choice(
    run_dir: Path,
    settings: Settings,
    index: int,
    given: set[str],
    model_id: str | None,
    duration: int | None,
    check_key: Callable[[Settings, str], None],
) -> ClipsIndex:
    """Write what ``given`` names (``model``, ``duration``); None gives back the default. Free.

    Args:
        check_key: refuses a model whose key is missing.

    Raises:
        ValueError: an unknown model or a duration it cannot make; nothing is written.
    """
    clips_dir = run_dir / CLIPS_DIR
    with run_lock(run_dir, "clips-scene"):
        clips_dir.mkdir(exist_ok=True)
        stored = ClipGenerator.load_index(clips_dir)
        name = str(index)
        if "model" in given:
            if model_id is None:
                stored.scene_models.pop(name, None)
            else:
                get_model(settings, model_id)  # unknown id: French message with the choices
                check_key(settings, model_id)
                stored.scene_models[name] = model_id
        if "duration" in given:
            if duration is None:
                stored.scene_durations.pop(name, None)
            else:
                stored.scene_durations[name] = duration
        model = get_model(settings, stored.scene_models.get(name))
        chosen = stored.scene_durations.get(name)
        if chosen is not None and not model.min_duration <= chosen <= model.max_duration:
            raise ValueError(
                f"Durée de {chosen} s impossible avec {model.label} : {model.min_duration} à {model.max_duration} s."
            )
        ClipGenerator.save_index(clips_dir, stored)
    return stored
