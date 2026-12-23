"""Télécharge le modèle de profondeur (MiDaS v2.1 small, 64 Mo) et vérifie son empreinte (#422).

    python scripts/fetch_depth_model.py

Sans lui, les scènes 2D gardent la caméra à plat. Utilisé aussi par ``.github/workflows/release.yml``.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request

from video_pipeline.motion2d.model import MODEL_SHA256, MODEL_URL, model_path


def main() -> int:
    target = model_path()
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == MODEL_SHA256:
        print(f"Modèle de profondeur déjà là : {target}")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(MODEL_URL, timeout=300) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        print("Empreinte du modèle inattendue : rien n'a été écrit.", file=sys.stderr)
        return 1
    partial = target.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(target)
    print(f"Modèle de profondeur téléchargé : {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
