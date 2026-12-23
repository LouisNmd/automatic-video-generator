# Logiciels tiers inclus dans Video Generator.app

## FFmpeg et ffprobe

Versions statiques pour macOS Intel publiées par https://evermeet.cx/ffmpeg/ (compilées avec
`--enable-gpl --enable-version3 --enable-libass`, donc sous licence **GNU GPL v3 ou ultérieure**).
Elles sont copiées telles quelles dans l'application (`Contents/Frameworks/bin/`) et exécutées comme
programmes séparés. Code source : https://ffmpeg.org/download.html (et les sources des bibliothèques
listées sur la page d'evermeet.cx). Licence : https://www.gnu.org/licenses/gpl-3.0.html

## NumPy et OpenCV (moteur d'animation 2D)

- **NumPy** (licence BSD 3 clauses) : calcul sur les images. Ses roues embarquent leurs propres bibliothèques
  (OpenBLAS, runtime Fortran…), dont les licences sont dans le fichier de licences de la roue.
- **opencv-python-headless** (OpenCV 5 : licence Apache 2.0 ; scripts de construction de la roue : MIT) : déformation
  et fusion d'images. La roue embarque aussi ses propres bibliothèques (images, et **FFmpeg sous LGPL 2.1** pour la
  vidéo), listées dans le fichier de licences de la roue. Le moteur n'utilise **jamais** la vidéo d'OpenCV : les
  images passent par le FFmpeg de l'application (voir plus haut).
- La roue macOS d'OpenCV 5.1 exige **macOS 15** : c'est ce qui fixe le plancher de l'application.

## MiDaS v2.1 small (profondeur de la parallaxe)

Modèle de profondeur d'Intel ISL, licence MIT (texte : `assets/models/LICENSE-MiDaS.txt`, livré avec le modèle).
Source : https://github.com/isl-org/MiDaS/releases/tag/v2_1. Il tourne sur le Mac, avec OpenCV ; rien n'est envoyé.

## Python et paquets

L'application contient l'interpréteur Python (licence PSF) et les paquets listés dans `pyproject.toml`
(extras `app`), chacun sous sa propre licence (métadonnées incluses dans l'application).

## Police Playball

Sous-titres : la police du mot clé (#376). Copyright 2011 The Playball Project Authors, SIL Open Font License 1.1 (`assets/fonts/OFL-playball.txt`). Source : https://github.com/google/fonts/tree/main/ofl/playball
