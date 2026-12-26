# Référence : montage « schéma animé »

Prototype validé par Louis le 26 décembre 2026 sur trois vidéos entières (Newton, Darwin, Tartaglia : « Oui » aux trois). Il remplace le montage actuel. Cette branche n'est **jamais fusionnée** : elle sert de modèle aux tickets de la série « Schéma animé ».

Le code est une démonstration : juste, mais dense, sans types ni tests, avec des noms courts. **Formules, constantes et ordre de dessin font foi ; l'écriture, non.** À porter proprement dans `src/video_pipeline/engines/diagram/`.

## Lancer

```bash
git fetch origin reference/schema-anime
git worktree add ../reference origin/reference/schema-anime
cd ../reference/reference/schema_anime/prototype
python rendre.py newton planche      # deux images par scène, sortie/newton.jpg
python rendre.py newton              # la vidéo muette avec ses sous-titres (FFmpeg avec libass)
python rendre.py newton scene 5      # une scène seule : mêmes images que dans la vidéo
python rendre.py newton mesures      # la mise en page en chiffres, à comparer avec ../attendu/newton.json
python refus.py                      # neuf erreurs glissées dans un plan, neuf refus
```

Il faut Python 3.12 ou plus, `numpy`, `opencv-python-headless>=5.0`. Histoires : `newton`, `darwin`, `tartaglia`.

## Ce qu'il y a ici

| Fichier | Rôle |
|---|---|
| `prototype/dessin.py` | courbes, matrices, sprites, flèches, texte, étiquettes, cadres, fond répété, caméra, flou de mouvement |
| `prototype/objets.py` | découpe d'un objet, avec ses six conditions d'acceptation |
| `prototype/plan.py` | contrôles d'un plan de montage, et `instant()` : quand un mot est dit |
| `prototype/monde.py` | mise en page des 13 schémas, places des étiquettes, caméra, flèches, plongée, image vivante, dépendances |
| `prototype/rendre.py` | ligne de commande, `mesures()` |
| `prototype/comparer.py` | écarts entre deux fichiers de mesures |
| `prototype/dessins_test.py` | fabrique les dessins de remplacement |
| `donnees/<histoire>/plan.json` | le plan de montage : ce que Claude devra écrire (appel texte) |
| `donnees/<histoire>/reperage.json` | les cadres des objets et des têtes, en millièmes : ce que Claude devra trouver (appel vision) |
| `donnees/<histoire>/script.json`, `timeline.json`, `captions.ass` | extraits des vraies vidéos |
| `donnees/<histoire>/dessins/` | **dessins de remplacement faits par le code**, aux mêmes emplacements que les vrais, qui ne sont pas publiés |
| `donnees/<histoire>/app/` | le même plan et le même repérage, au format de l'app |
| `contrat/diagram_plan.py` | les modèles de données de l'app (le contrat commun aux tickets), déjà testés |
| `contrat/convertir.py` | du format du prototype à celui de l'app |
| `contrat/diagram_*_system.txt` | les deux consignes pour Claude, **jamais essayées avec l'API** |
| `attendu/` | planches et mesures obtenues avec ces dessins |

`plan.json` et `reperage.json` ont été écrits par Claude dans une conversation, en regardant les vrais dessins. Aucun appel à l'API n'a encore été essayé.

## Lire `monde.py`

- `Monde(run)` prépare tout ; `image(k)` rend l'image k (30 par seconde) ; c'est une fonction pure de k.
- Un **bloc** par scène : `bloc(i)` renvoie ses éléments `E` (`t` : apparition en secondes, `b` : boîte, `z` : ordre, `f` : dessin), sa boîte `bb`, la boîte de l'image `im`, l'instant `t1` où le schéma commence, le bas de ses étiquettes `lab`.
- Abréviations : `P` plan, `S` script, `TL` minutage, `O` objets, `heads` têtes, `cut` début des scènes, `bas` haut des sous-titres à l'écran, `pos`/`rot` place et inclinaison des blocs, `dive` scènes où l'on plonge, `F` flèches, `th` fond, `A`/`M` matrices, `u`/`t` temps.
- `lien` d'une scène est le mot porté par la flèche qui **part** de cette scène.

## Mesuré (2 cœurs, sans carte graphique)

40 à 70 ms par image posée, 100 à 200 ms pendant un mouvement de caméra (jusqu'à 26 sous-images) ; 0,6 Go de mémoire pour 16 scènes ; image vivante : 10 à 25 ms de plus par image. **Jamais mesuré sur le Mac de Louis** (Intel, 8 Go).
