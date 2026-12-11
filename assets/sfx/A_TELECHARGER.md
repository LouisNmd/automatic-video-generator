# Bruitages à télécharger (CC0 uniquement)

L'environnement de l'agent n'atteint pas BigSoundBank ni Kenney : ces sons n'ont **pas été écoutés ni téléchargés**.
La sélection ci-dessous vient des titres, durées et catégories affichés par les pages. À faire :

1. Ouvrir chaque page, **vérifier que la licence affichée sur la page du son est bien « CC0 (public domain) »**
   (BigSoundBank l'affiche en face du bouton de téléchargement ; Kenney la donne sur la page du pack et dans `License.txt`),
   écouter, et supprimer de `plan.json` les sons qui ne conviennent pas.
2. Télécharger le **WAV** et l'enregistrer dans `assets/sfx/_originaux/` (dossier non versionné) sous le nom indiqué.
3. `python scripts/prepare_sfx.py` : découpe (`trim` de `plan.json`, à ajuster à l'oreille), fondus, mono 44,1 kHz,
   niveau commun, mesure de la durée et du pic, mise à jour de `sources.json` et `LICENSES.md`.
4. `python scripts/prepare_sfx.py --preview variantes.wav` pour écouter toutes les variantes à la suite, puis
   `python scripts/demo_edit.py` pour juger le rendu sous la voix.
5. Quand un type a de vrais sons, supprimer son fichier `synth_01.wav` (et son entrée de `sources.json`).

## Whooshes (BigSoundBank, catégorie SWSH)

| Nom à donner au fichier | Page | Durée | Remarque |
|---|---|---|---|
| `bigsoundbank_1796.wav` | https://bigsoundbank.com/whoosh-4-s1796.html | 2 s | « Whoosh made with a long rope » ; licence « CC0 (public domain) » lue sur la page |
| `bigsoundbank_1795.wav` | https://bigsoundbank.com/whoosh-3-s1795.html | 1 s | licence à vérifier sur la page |
| `bigsoundbank_1801.wav` | https://bigsoundbank.com/whoosh-8-s1801.html | 1 s | licence à vérifier sur la page |

`trim` provisoire : 0 à 0,6 s (à ajuster : le « coup » du whoosh doit tomber vers le milieu).

## Impacts

| Nom à donner au fichier | Page | Durée | Remarque |
|---|---|---|---|
| `bigsoundbank_1808.wav` | https://bigsoundbank.com/explosion-2-s1808.html | 1 s | explosion courte (EXPLReal) : peut être trop grosse, à écouter |
| `bigsoundbank_1806.wav` | https://bigsoundbank.com/explosion-far-away-2-s1806.html | 1 s | explosion lointaine, plus sourde |

BigSoundBank n'a pas de vrai « impact » de montage. Piste non vérifiée : le pack « Impact Sounds » de Kenney
(https://kenney.nl/assets/impact-sounds, CC0 d'après le ticket ; la page n'a pas pu être ouverte ici), à ajouter à
`plan.json` avec `"source": "Kenney (Impact Sounds)"` une fois un fichier choisi.

## Risers

Aucun candidat trouvé : la recherche « riser » et « crescendo » ne donne rien sur BigSoundBank. Le riser synthétique
reste en place. Pistes à chercher à l'oreille : « swell » sur BigSoundBank, ou les packs de sons de science-fiction de
Kenney (CC0, à vérifier).
