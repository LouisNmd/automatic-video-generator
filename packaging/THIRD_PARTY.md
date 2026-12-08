# Logiciels tiers inclus dans Video Generator.app

## FFmpeg et ffprobe

Versions statiques pour macOS Intel publiées par https://evermeet.cx/ffmpeg/ (compilées avec
`--enable-gpl --enable-version3 --enable-libass`, donc sous licence **GNU GPL v3 ou ultérieure**).
Elles sont copiées telles quelles dans l'application (`Contents/Frameworks/bin/`) et exécutées comme
programmes séparés. Code source : https://ffmpeg.org/download.html (et les sources des bibliothèques
listées sur la page d'evermeet.cx). Licence : https://www.gnu.org/licenses/gpl-3.0.html

## Python et paquets

L'application contient l'interpréteur Python (licence PSF) et les paquets listés dans `pyproject.toml`
(extras `app`), chacun sous sa propre licence (métadonnées incluses dans l'application).
