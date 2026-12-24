"""Télécharge les outils de parallaxe (deux modèles, environ 245 Mo) et vérifie leur empreinte (#422).

    python scripts/fetch_models.py

Ils vont dans ``Application Support/Video Generator/modeles`` (``VIDEO_GEN_APP_SUPPORT`` pour un autre dossier), comme
depuis l'app. Sans eux, les scènes 2D gardent la caméra à plat. Sert au développement et au test de fumée.
"""

from __future__ import annotations

import sys

import requests

from video_pipeline.app.models_download import DownloadError, fetch
from video_pipeline.core.hashing import sha256_stream
from video_pipeline.engines.motion2d.model import MODELS, model_path


def main() -> int:
    for model in MODELS:
        target = model_path(model)
        if target.is_file() and sha256_stream(target) == model.sha256:
            print(f"Déjà là : {target}")
            continue
        try:
            fetch(model, lambda _: None, lambda: False)
        except (DownloadError, requests.RequestException, OSError) as e:
            print(f"{model.file} : {e}", file=sys.stderr)
            return 1
        print(f"Téléchargé : {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
