"""The local depth model of the parallax (#422): where it is, and whether it can be used. No NumPy, no OpenCV.

MiDaS v2.1 small (MIT licence), 64 MB: not in git. ``scripts/fetch_depth_model.py`` downloads it, ``release.yml``
puts it in the app. Without it, the 2D scenes keep the flat camera (#409). The app never downloads anything.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import resource_path

__all__ = ["DEPTH_VERSION", "MODEL_FILE", "MODEL_SHA256", "MODEL_SIZE", "MODEL_URL", "model_available", "model_path"]

MODEL_FILE = "assets/models/midas-v21-small.onnx"
MODEL_URL = "https://github.com/isl-org/MiDaS/releases/download/v2_1/model-small.onnx"
MODEL_SHA256 = "2d8c6cb8f415229daf1eb041024208e2608c9f98e17c81cc7c6ecb449c56fd58"
MODEL_SIZE = 66764249
#: Model and processing of the map and of the warp: raised by any change that alters a picture. In the cache keys.
DEPTH_VERSION = "midas21s-1"


def model_path() -> Path:
    """``VIDEO_GEN_DEPTH_MODEL`` (development, tests), else the file shipped with the code."""
    return Path(os.environ.get("VIDEO_GEN_DEPTH_MODEL") or resource_path(MODEL_FILE))


def model_available() -> bool:
    return model_path().is_file()
