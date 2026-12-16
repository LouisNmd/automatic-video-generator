# Audit d'utilité des tests (16 décembre 2026)

Ticket #215. Question : les tests **voient-ils** une vraie régression ? La couverture de lignes dit seulement qu'une ligne est exécutée ; le test de mutation change le code d'un seul endroit et regarde si un test échoue.

## Méthode

- Outil : `scripts/mutation_check.py` (bibliothèque standard seulement, **hors CI**). Il travaille sur une copie du dépôt (`git archive HEAD`), vérifie que la copie est bien le paquet importé, restaure le fichier dans un `finally`, et compte un mutant qui boucle (délai dépassé) comme détecté.
- Mutations d'un seul endroit : comparaisons, `+ − × ÷`, `and`/`or`, constantes entières autres que 0 et 1, `not`. Tirage à graine fixe (`--seed 1`).
- Tests ciblés par module (liste ci-dessous). Les tests qui lancent un rendu ffmpeg réel de plus de 5 s sont exclus de la boucle (`--pytest-args "-k 'not …'"`).
- Bac à sable : 2 cœurs, Python 3.13 (la CI est en 3.12). Mesure « avant » : `main` du 16 décembre ; « après » : cette PR.

## Résultats

| Module | Tests utilisés | Mutants | Détectés avant | Détectés après | Survivants après |
|---|---|---|---|---|---|
| `rhythm.py` | `test_rhythm`, `test_pacing` | 30 (tous) | 25 (83 %) | **30 (100 %)** | 0 |
| `camera.py` | `test_camera` sauf le rendu réel | 70 | 54 (77 %) | 68 (97 %) | 2 |
| `costs.py` | `test_costs`, `test_costs_monthly`, `test_balances` | 70 | 25 (36 %) | 53 (76 %) | 17, tous équivalents (voir plus bas) |
| `validation.py` | `test_validation`, `test_scene_validation` | 70 | 44 (63 %) | 58 (83 %) | 12 (un lot de plus tué ensuite, non remesuré) |
| `effects.py` | `test_edit_effects`, `test_whoosh_beats`, `test_sfx_cap`, `test_whoosh_choice` | 70 | 50 (71 %) | 57 (81 %) | 13 (un lot de plus tué ensuite, non remesuré) |

Les derniers tests ajoutés (`_hook_skipped`, empreinte de l'étape clips, `trigger_problem`, expression de caméra, durée d'un son perso) l'ont été **après** la seconde mesure : leurs mutants ne sont pas recomptés ici.

## Trous réels trouvés et comblés

- **`rhythm.pacing_problems`** (rythme varié, #116) : seuil exact (écart = 2 accepté, 1 refusé), seules les scènes `stakes` comptent dans la moyenne, aucune scène `stakes`, pas de chute, chute en première position, texte exact du message.
- **`camera.py`** : `moves`, `static_zoom`, horloge et rampe sans image d'impact, amplitudes exactes quand la borne de vitesse n'est pas atteinte, rétrécissement minimal, durée de la pause d'une scène qui recule, poussée ralentie dans la place restante.
- **`costs.py`** : un million de jetons coûtent exactement leur prix ; famille de modèle ; effets sonores et musique (secondes × tarif / 60, arrondi à 2 décimales de la quantité) ; Gemini ne compte que les jetons texte et les pensées ; quantités enregistrées ; **les estimations affichées avant de payer** (jetons supposés pinglés par un test de caractérisation) ; `research()` : chaque tour de recherche mis en pause est facturé et enregistré, sources classées.
- **`validation.py`** : étape suivante, nommage des scènes (1-based), choix automatiques du montage, `_selection_made`, `revalidate_after_edit`, accroche (revérification, affirmation contestée, acceptation enregistrée), `_hook_skipped`, empreinte de l'étape clips, valeurs historiques de l'empreinte du montage.
- **`effects.py`** : mot clé en fin de phrase ou égal à toute la phrase, pluriel des avertissements de flashs, décompte des sons retirés, délai d'un quart de seconde du son d'ouverture, avertissement des sons perso trop longs, messages de `trigger_problem`.

## Bug réel trouvé (corrigé dans un commit séparé, avec son test)

`costs.claude_usage()` lisait `getattr(response, "usage")` : une réponse Claude donnée **en dictionnaire** (`{"usage": {...}}`) était enregistrée à **0 $**. Aucun appelant actuel ne passe un dictionnaire (le SDK renvoie des objets), donc aucun coût réel n'a été perdu ; mais `record_claude` prévoyait ce cas. Corrigé.

## Survivants non traités

- **Mutants équivalents** : `costs.py` : 16 des 17 survivants sont des constantes de jetons des estimations (+1 jeton, invisible après l'arrondi à 0,001 $) ; le 17ᵉ (`_plain(response) if not isinstance(...)`) donne le même résultat par les deux branches. `camera.py` : `range(80)` → `range(81)` (la boucle s'arrête bien avant). `effects.py` : `range(len − len + 1)` avec `−` → `+` (les tranches trop longues ne sont jamais égales).
- **Code mort ou presque** : `camera._clock` / `_ramp` reçoivent un plan avec pause ou poussée sans image d'impact, ce que `plan_camera` ne produit jamais : la garde ne sert que de protection ; elle est maintenant testée.
- **Non tués, à regarder** : `validation.py` lignes 245, 328, 432-439 (`_follow_scenes` : bornes de statuts `ready`/`validated`/`stale`), 549 (entrées de dépendance de `revalidate_after_edit`) ; `effects.py` lignes 211 (suffixe `.wav`), 261, 294 (listage des sons livrés), 463 (priorité 3 contre 5 d'un whoosh : le plafond de sons l'ordonne mais les tests actuels ne distinguent pas 3 de 4), 475 (impact d'ouverture). Ce sont des règles d'ordre fin du plafond de sons et de listage ; à tester avec des scénarios de plafond plus serrés si elles bougent.

## Couverture

Mesurée une fois avec `pytest-cov` installé **localement seulement** (rien dans le dépôt) : **93 %** des lignes de `src/video_pipeline` (1 091 manquantes sur 14 928), contre 92,4 % avant. 1 395 tests passés.

## Modules peu couverts : lesquelles des lignes comptent

| Module | Couverture | Lignes non couvertes qui comptent | Qui ne comptent pas |
|---|---|---|---|
| `llm.py` (62 %) | `research()` maintenant couvert (appel payant en plusieurs tours) | message d'erreur de réponse tronquée (`_truncated`, lignes 43, 62) | `extract_json` d'erreur (168-169), déjà protégé par un ValueError explicite |
| `voices.py` (60 %) | — | aucune (recherche de voix de la bibliothèque : lecture seule, pas de coût) | tout le module (appel réseau, sortie CLI) |
| `main.py` (62 %) | — | aucune ligne de coût : les commandes passent par `run_command`, testé via le worker | affichage CLI |
| `motion2d/ambience.py` (77 %) | critère de contraste couvert | — | `Snow`, `chimneys`, `dust_motes` (lignes 227-266) : effets visuels non fixés par un invariant |
| `motion2d/walker.py` (78 %) | — | marche : bornes d'image (invariant visuel) vérifiées par les tests de rendu | animation de détail (720-798) |
| `app/keys.py` (81 %) | — | — | trousseau macOS (non testable ici) |
| `app/launcher.py` (48 %) | — | — | fenêtre pywebview |

Aucun test ajouté pour ces lignes hors `research()` : elles ne protègent ni un coût ni un invariant.

## Ce qui n'a pas pu être vérifié

- Une seule graine (1) et 30 à 70 mutants par module : un indice, pas un verdict.
- Le temps des modules qui lancent ffmpeg a obligé à exclure leurs tests de rendu réel (`test_camera::…cuts_and_the_duration…`, `test_edit_effects` : trois rendus).
- Python 3.13 en local, 3.12 en CI.
- Les mutants équivalents sont jugés à la lecture, pas prouvés.

## Utiliser l'outil

```
python scripts/mutation_check.py src/video_pipeline/rhythm.py \
    --tests tests/test_rhythm.py tests/test_pacing.py --count 60 --seed 1
```
