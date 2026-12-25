"""Moteur d'animation 2D « papier découpé » (#177) : calques, détourage, courbes, écriture FFmpeg.

Ce paquet est le seul à utiliser NumPy et OpenCV. Ils sont importés **seulement** par ses sous-modules :
importer ``video_pipeline.engines.motion2d`` lui-même ne charge rien, pour que ``video-gen status``, l'application
et les tests qui n'animent rien ne paient ni leur temps de chargement ni leur absence.

OpenCV ne sert jamais à lire ou écrire une vidéo (il embarque ses propres bibliothèques vidéo) : les images
passent par ``tools.ffmpeg()``, comme tout le reste du programme.
"""

from __future__ import annotations

import importlib

__all__ = ["ENGINE_VERSION", "MotionUnavailableError", "require"]

#: 3 (#217 : le ciel de jour ne scintille plus). 4 (#267 : geste). 5 (#273 : la mer bouge).
#: 11 (#382 : plus de découpe ni de personnage déplacé). 12 (#394 : ciel par une fenêtre, fumée dessinée).
#: 15 (#401 : faisceau détecté derrière une tête, plus de fausse bande pâle sur un mur ; 14 : ciel en dégradé, #402).
#: 16 (#404 : bougies ; le sol ne passe plus pour une fenêtre). 17 (#468 : plus de « Lumière qui vacille »).
#: 18 (#472 : lampes à pétrole). 19 (#473 : fumée des lampes).
#: 20 (#474 : lueur de la flamme). 21 (#478 : poussière dans la lumière).
#: À incrémenter à chaque retouche du code qui change une image rendue : elle entre dans la clé de cache
#: des segments (#180), pour qu'un rendu périmé ne soit jamais réutilisé.
ENGINE_VERSION = 21


class MotionUnavailableError(RuntimeError):
    """NumPy ou OpenCV est absent : le moteur 2D ne peut pas tourner (le reste du programme, si)."""


def require() -> None:
    """Vérifie que NumPy et OpenCV s'importent, sinon lève une erreur en français qui dit quoi faire.

    Raises:
        MotionUnavailableError: un des deux paquets manque ou ne se charge pas (macOS trop ancien, par exemple).
    """
    for module, package in (("numpy", "numpy"), ("cv2", "opencv-python-headless")):
        try:
            importlib.import_module(module)
        except ImportError as e:
            raise MotionUnavailableError(
                f"Le moteur d'animation 2D a besoin de {package}, introuvable ou impossible à charger ({e}). "
                f'Installez-le avec : pip install "{package}". '
                "OpenCV 5.1 exige macOS 15 : sur un macOS plus ancien, le moteur 2D n'est pas disponible."
            ) from e
