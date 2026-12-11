# Journal des versions

## Non publié

- **Musiques libres de droits au choix** (#94) : catalogue de musiques CC0 dans `assets/music/` (`catalog.json`, `LICENSES.md`, `scripts/prepare_music.py`), choix par vidéo à l'étape Montage (liste par ambiance, écoute ▶, « Aucune musique »), `video-gen assemble --music`, réglage `assembler.music_default`, « Ma musique » (`assembler.music_path`) dans la liste. Fondus d'entrée et de sortie, début de lecture `start_seconds`, mention facultative `assembler.music_credit`. Le choix fait partie de l'empreinte de l'étape Montage. **Le catalogue est livré vide** : les morceaux sont à télécharger à la main (`assets/music/A_TELECHARGER.md`).

## 0.5.1 — décembre 2026

- **Caméra du montage sans demi-tour ni à-coup** (#89) : dans une scène, le zoom va toujours dans le même sens (il avance pour `in`, `left`, `right` et sans Ken Burns, il recule pour `out`) et ne varie jamais de plus de `assembler.max_zoom_step` (0,6 %) par image. Le punch-in devient un cadrage plus serré gardé toute la scène ; le mot clé pousse la caméra en avant et la poussée reste (sur une scène qui recule, le recul fait une pause) ; le Ken Burns démarre en douceur ; les zooms des clips et des scènes sans Ken Burns passent par un canevas 2× (plus de tremblement). Les réglages `punch_in.frames` et `impact.frames_in/frames_out` disparaissent (`impact.frames` les remplace) : un `settings.yaml` ancien reste valide.

## 0.5.0 — décembre 2026

- **Relances d'attention et mots clés écrits par Claude** (#83) : le prompt demande un mot de relance toutes les 3 ou 4 scènes (jamais dans l'accroche, au plus une question), des mots de liaison toujours vrais (« Pourtant » seulement s'il contredit la scène d'avant), une boucle ouverte avant le retournement et un mot clé par scène (vide pour environ une scène sur trois, recopié exactement dans le texte). `emphasis` devient visible de Claude. Un script généré sans relance dans stakes et turn, avec le même mot de liaison deux fois ou un mot clé invalide est refusé et redemandé ; la relecture signale les mots de liaison faux (« lien manquant »). `scripts/eval_scripts.py` compte relances, questions et mots clés.
- **Montage nerveux** (#82) : punch-in à chaque coupe, caméra qui alterne avance / recul / glissé gauche-droite, mot clé par scène (`emphasis`, champ « Mot clé » dans « Textes ») coloré avant d'être dit puis grossi avec un bref zoom d'impact, flash blanc choisi par scène à l'étape Montage (désactivé par défaut), habillage sonore (whoosh aux coupes, impact, montée avant le retournement, sons dans `assets/sfx/`, remplaçables) et musique qui baisse sous la voix. Aucun effet ne décale une image par rapport à la voix : durée et coupes identiques avec ou sans effets. Choix enregistrés dans `assembly.json` (`GET/PUT /api/runs/{run}/assembly`), pris en compte par l'étape Montage ; réglages `assembler.*`, `captions.emphasis_*`. `scripts/demo_edit.py` + artefact CI `demo-montage`. Claude ne remplit pas encore `emphasis` (#83).
- **Durée par vidéo et sujet qui ne tient pas dans la durée** (#81) : la durée visée reste un réglage par défaut (35-50 s), mais une vidéo peut avoir la sienne (20 à 90 s, 40 s d'écart au plus) : champ « Durée visée » de Nouvelle vidéo, `--duration 50-70` en CLI ; le nombre de scènes suit alors la durée. Les suggestions de thèmes donnent une durée estimée (« ~45 s ») et un badge quand elle sort de la durée voulue de plus de 20 %. Le script juge d'abord si le sujet tient (`fit`) ; à l'étape Script, un encadré « Durée » avertit et propose « Réécrire en 70-80 s » (coût, scènes et images annoncés avant) ou « Garder ce script ». Un script à plus de 15 % hors durée est signalé fortement.
- **Script compréhensible à la première écoute** (#80) : le prompt gagne une section « Clarté », prioritaire sur le rythme, et le script porte un plan `essentials` (4 à 7 informations que le spectateur doit comprendre, avec leurs scènes). Un lecteur qui ne connaît pas le sujet relit ensuite les seuls textes lus (qui est « elle » ? quel lien manque ? quel mot est inconnu ?), une réécriture ciblée est faite au plus une fois, puis le script est relu. À l'étape Script, une boîte « Relecture » montre le résumé et les points reliés aux scènes, avec un bouton « Relire » (≈ 0,02 $, coût confirmé) ; les remarques ne bloquent jamais la validation. Réglages `review.*`, commande `video-gen review`, script d'évaluation `scripts/eval_scripts.py`, suggestions de thèmes à fil unique.

## 0.4.3 — décembre 2026

- **« Valider et continuer » n'anime plus toutes les scènes** (#77) : valider les images clés (« Valider et choisir les scènes à animer ») ouvre l'étape Animation sans rien lancer ni payer, avec aucune scène cochée. Vous cochez les scènes, choisissez le modèle, puis « Animer N scènes · ~X $ » (confirmation du coût). Zéro scène est un choix valide : « Continuer sans animation » monte la vidéo avec les images fixes. Aucune règle du moteur ne change : en CLI, `animate` sans sélection anime toujours toutes les scènes.

## 0.4.2 — décembre 2026

- **Corriger sur place une scène contestée** (#74) : à l'étape Vérification, une scène dont une affirmation est fausse, douteuse ou non vérifiée se corrige dans la carte (texte lu et affirmations, avec « Reprendre la correction »), sans repasser par la vue « Textes ». Le script reste validé ; la vérification ne refait que les scènes modifiées (verdicts et sources des autres conservés, sources fusionnées et renumérotées) avec un coût proportionnel, confirmé avant envoi. « Revérifier les scènes modifiées (N) » les relance ; `regenerate … factcheck` refait toujours tout.

## 0.4.1 — décembre 2026

- **Étape Script lisible** (#71) : à l'étape Script, le script s'affiche en entier sans clic : durée estimée et nombre de mots comparés à la cible, avertissements sur les règles du format, personnages, et pour chaque scène son temps du récit, le texte lu, ses personnages, les affirmations à vérifier et, replié, son plan (image de départ, animation, caméra, lumière). « Modifier le script » est en haut. La page d'une vidéo s'ouvre aussi quand `script.json` est abîmé.

## 0.4.0 — décembre 2026

- **Validation étape par étape** (#61, #62) : la page d'une vidéo devient une barre de huit étapes (script, vérification, voix, personnages, images clés, animation, montage, publication). « Valider et continuer » valide l'étape affichée et lance la suivante, avec le coût estimé et la confirmation si elle est payante : un script rejeté ne coûte plus la voix ni les images. Une étape déjà validée repasse « à revalider » seulement si son résultat change vraiment, avec la raison. En CLI : `--until` sur `generate` et `resume`, et la commande `validate`.
- **Angle de la suggestion transmis au script** (#67) : choisir un thème proposé remplit un champ « Angle / contexte » (accroche et angle), modifiable, enregistré dans le run et repris à chaque génération du script (`--brief` en CLI). Claude le suit comme une piste, pas comme un fait vérifié, et garde sa propre accroche.
- **Publication d'une release depuis GitHub** (#63) : case « Publier une release » dans Actions › Release › Run workflow (depuis `main`), notes générées, cache pip et ffmpeg (signature GPG toujours vérifiée).
- **L'app s'ouvre sous macOS 12 Monterey** (elle exigeait macOS 13 sans raison technique). Tous ses composants (Python python.org, paquets compilés, ffmpeg evermeet.cx) fonctionnent dès macOS 12 ou avant ; la construction échoue désormais si un binaire embarqué exige un macOS plus récent que celui annoncé. Le front vise le WebKit de Safari 15 (couleurs `color-mix()` remplacées par leurs équivalents `rgba()`). README : ouverture de l'app selon la version de macOS.
- **Textes regroupés** : une seule vue « Textes » (titre, publication, ambiance, toutes les scènes) avec un seul enregistrement ; le compteur de mots ignore les balises audio ; l'enregistrement indique aussi les clips à refaire à la prochaine animation.
- **Prompts modifiables** : le prompt de l'image clé et celui du mouvement de chaque scène se modifient dans l'app, à partir du prompt généré (un texte vide le rend). Les personnages restent envoyés comme références. « Revenir au texte d'origine » retrouve le texte d'avant la première modification.
- **Plusieurs modèles d'animation** : MAGI-2 (défaut), Kling 4.0, Wan 3.0, MiniMax H3 et Seedance 2.0 Mini, au choix à l'animation (`--model` en CLI, liste déroulante dans l'app). Un clip déjà fait est gardé et réutilisé ; refaire une scène avec un autre modèle est explicite et payant. Prix relevés dans la doc WaveSpeedAI, à vérifier au premier clip de chaque modèle.

## 0.3.0 — décembre 2026

Première version de l'**application Mac** `Video Generator.app` (Mac Intel), qui remplace le terminal au quotidien.

- **Moteur prêt pour l'app** (#25) : dossier de travail séparé des ressources (`VIDEO_GEN_DATA`), ffmpeg/ffprobe trouvés sans `PATH`, verrou `run.lock` par run, événements de progression, mode `video-gen worker`, `status --json`.
- **App** (#26) : fenêtre, serveur local protégé par jeton, dossier de travail, clés API dans le trousseau macOS, état de l'installation, bandeau de nouvelle version, construction et publication automatiques (GitHub Actions, ffmpeg evermeet.cx inclus).
- **Coûts** (#27) : coût de chaque appel API enregistré (`costs.jsonl`), page Coûts (mois / budget, par service, par vidéo, liste filtrable, CSV).
- **Page de validation d'un run** (#28) : tout sur une page, voix avec texte surligné mot par mot, rafraîchissement en direct.
- **Actions** (#29) : nouvelle vidéo, reprendre, animer, assembler, corrections simples, images déposées ; chaque action payante confirmée avec son coût estimé ; une seule tâche par vidéo.
- **Publication, comptes, voix, réglages** (#30) : publication jamais sans clic explicite, comptes YouTube / TikTok / Instagram, choix de voix ElevenLabs, formulaire de réglages généré depuis le moteur.

Installation : télécharger le zip de la Release, glisser l'app dans Applications, puis Réglages Système › Confidentialité et sécurité › « Ouvrir quand même ».
