"""The two local image models of the parallax (#422): what they are and where they are. No NumPy, no OpenCV.

Neither is in git nor in the app: they are downloaded once, after a click, into ``Application Support/Video
Generator/modeles`` (``models_download.py``), a folder an update of the app never touches. Without both, the 2D scenes
keep the flat camera (#409). The worker never downloads anything.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from ..core.config import app_support_dir

__all__ = ["DEPTH", "FIGURES", "METHOD_VERSION", "MODELS", "Model", "model_path", "models_available", "models_dir"]


@dataclass(frozen=True)
class Model:
    file: str
    url: str
    sha256: str
    size: int


#: MiDaS v2.1 small, MIT licence (Intel ISL).
DEPTH = Model(
    "midas-v21-small.onnx",
    "https://github.com/isl-org/MiDaS/releases/download/v2_1/model-small.onnx",
    "2d8c6cb8f415229daf1eb041024208e2608c9f98e17c81cc7c6ecb449c56fd58",
    66764249,
)
#: IS-Net trained on drawn characters (SkyTNT/anime-segmentation, ``isnetis.onnx``, declared Apache 2.0).
FIGURES = Model(
    "isnet-anime.onnx",
    "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-anime.onnx",
    "f15622d853e8260172812b657053460e20806f04b9e05147d49af7bed31a6e99",
    176069933,
)
MODELS: tuple[Model, ...] = (DEPTH, FIGURES)
#: Models and processing of the parallax: raised by any change that alters a picture. In the cache keys.
METHOD_VERSION = "rig1-midas21s-isnetanime"


def models_dir() -> Path:
    return app_support_dir() / "modeles"


def model_path(model: Model) -> Path:
    return models_dir() / model.file


def models_available() -> bool:
    """Every model is there, whole. The contents are checked before each load (:func:`checked_path`)."""
    return all(model_path(m).is_file() and model_path(m).stat().st_size == m.size for m in MODELS)


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def checked_path(model: Model) -> Path:
    """The file of ``model``, only if its SHA-256 is the expected one.

    Raises:
        ValueError: (French) a damaged or replaced file is never loaded.
    """
    path = model_path(model)
    if file_hash(path) != model.sha256:
        raise ValueError(f"le fichier {model.file} est abîmé : supprimez-le puis retéléchargez les outils de parallaxe")
    return path
