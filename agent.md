# Pipeline de génération semi-automatique de vidéos faceless

## Rôle du projet

Ce projet est un pipeline Python modulaire pour générer des vidéos courtes faceless (TikTok / YouTube Shorts / Reels) sur le thème des faits historiques insolites et anecdotes surprenantes, en français, illustrées en dessin animé 2D façon cel animation.

Objectifs :
- Génération automatique des assets (script structuré, voix-off, visuels, sous-titres)
- Pause pour validation humaine
- Assemblage final via FFmpeg
- Budget minimal (priorité free tiers / open source)
- Code robuste, extensible et production-ready

## Architecture globale

```
Sujet → ScriptGenerator → Script JSON (personnages, scènes avec beat et plan, affirmations)
                ↓
         FactChecker (Claude + recherche web) → factcheck.md
                ↓   (arrêt si affirmation fausse)
         VoiceGenerator → Audio par scène + timeline.json (mots minutés)
                ↓
         KeyframeGenerator → Gemini : un dessin par personnage (référence),
                             puis une image clé par scène avec les références
                             + contact_sheet.html + credits.txt
                ↓
         CaptionsGenerator → Fichier ASS kinetic (depuis la timeline)
                ↓
         [PAUSE VALIDATION HUMAINE]
                ↓
         ClipGenerator → MAGI-2 (WaveSpeedAI ou Sand AI) : chaque image clé devient la première
                         image d'un clip muet (payant, seulement après validation)
                ↓
         Assembler (FFmpeg) → MP4 final
                ↓
         [CONFIRMATION] → publication assistée (textes à copier, page d'envoi, vous publiez à la main)
```

Modules principaux :
- `llm` : client unique pour l'API Claude
- `script_generator` : Claude → script structuré en scènes (`script_models` : schéma, personnages, plans, règles du récit en 5 temps)
- `motion_writer` : `regenerate <run> motion` : Claude écrit `shot.motion` des scènes qui n'en ont pas (un appel pour toutes, règles de `script_models.motion_problems`, rien écrit tant qu'une scène échoue) ; ni image ni clip, rien payé ici ; `--hint` (300 caractères au plus) et `--propose` (renvoie la proposition sans rien enregistrer, utilisé par `POST /api/runs/{run}/scenes/{index}/motion`, confirmé)
- `Script.emotion` (#114) : émotion visée (`awe`, `surprise`, `tension`), choisie avant d'écrire (champ placé avant le titre), facultative pour les anciens scripts, exigée pour un script écrit par Claude, modifiable dans la vue « Textes » (`ScriptPatch.emotion`, vide = retirée) ; chaque suggestion de thème (`Theme.emotion`) l'indique et alimente l'angle proposé. Garde-fou : jamais de colère fabriquée ni de sujet d'actualité traité pour indigner.
- `script_review` : `ScriptReviewer.review(script)` relit les seuls textes lus (numérotés, sans plans, titre, sujet ni balises audio ; le plan `essentials` dans un second bloc) comme un spectateur qui découvre le sujet : résumé, points (`who`, `missing_link`, `unknown_word`, `hook_payoff`, `other`) par scène, informations du plan non comprises ; `clear` est faux dès qu'il y a un point. `ScriptGenerator.generate` en fait une relecture après la validation, au plus **une** réécriture ciblée (gardée seulement si elle ne crée pas de problème de plus), puis une seconde relecture ; une erreur de relecture ne bloque jamais (avertissement, pas de `review.json`). `review.json` (relecture, empreinte des textes lus, `rewritten`) n'entre pas dans l'empreinte de l'étape `script`. `video-gen review <run>` et `POST /api/runs/{run}/script/review` (payant, 409 + plan tant que non confirmé) relisent sans réécrire ; réglages `review.enabled/model/auto_rewrite` ; coût enregistré à l'étape `script`
- `script_review` : test « scroll » du hook (#109, dans le même appel, `Review.hook` : une seule question, compréhensible sans le son, vrai tel qu'il est dit ; un « non » devient un problème de la scène 0, types `hook_question`/`hook_silent`/`hook_untrue`, traité comme les autres) ; `ScriptReviewer.review(script)` relit les seuls textes lus (numérotés, sans plans, titre, sujet ni balises audio ; le plan `essentials` dans un second bloc) comme un spectateur qui découvre le sujet : résumé, points (`who`, `missing_link`, `unknown_word`, `hook_payoff`, `other`) par scène, informations du plan non comprises ; `clear` est faux dès qu'il y a un point. `ScriptGenerator.generate` en fait une relecture après la validation, au plus **une** réécriture ciblée (gardée seulement si elle ne crée pas de problème de plus), puis une seconde relecture ; une erreur de relecture ne bloque jamais (avertissement, pas de `review.json`). `review.json` (relecture, empreinte des textes lus, `rewritten`) n'entre pas dans l'empreinte de l'étape `script`. `video-gen review <run>` et `POST /api/runs/{run}/script/review` (payant, 409 + plan tant que non confirmé) relisent sans réécrire ; réglages `review.enabled/model/auto_rewrite` ; coût enregistré à l'étape `script`
- `script_models.Script.essentials` : 4 à 7 informations à faire comprendre (`fact`, `scenes`), avant `scenes` dans le schéma ; exigées pour un script écrit par Claude (`require_motion`), facultatives pour un ancien script ; non modifiables dans la vue « Textes » mais conservées
- `fact_checker` : vérification des affirmations avec recherche web
- `voice_generator` : ElevenLabs (Eleven v4, script lu en une seule prise puis découpé par scène grâce au minutage des caractères) + fallback edge-tts (une piste par scène)
- `voices` : recherche, ajout et test de voix dans la bibliothèque ElevenLabs
- `timeline` : minutage réel des scènes et des mots
- `visuals/` : `prompts` (prompts d'image construits depuis le script : style, palette, époque, références), `ai_image` (Gemini avec images de référence), `contact_sheet` (planche HTML), `models` (`index.json`), `__init__` (`KeyframeGenerator` : personnages puis images clés, cache, images manuelles)
- `clip_models` : catalogue des modèles d'animation (MAGI-2 depuis `settings.clips`, plus les modèles WaveSpeedAI de `EXTRA_MODELS`, chacun avec son chemin, ses durées, ses options fixes et son prix relevé à une date). `get_model()` refuse un identifiant inconnu.
- `clips` : clients des fournisseurs choisis par le modèle (`clips.provider` pour MAGI-2 ; les autres modèles passent par WaveSpeedAI) (`WaveSpeedClient` : image clé envoyée sur `media/uploads` puis URL en `image` ; `SandClient` : API compatible Ark, `first_frame` en data URL), création jamais renvoyée automatiquement, tâches reprises depuis `clips/index.json` chez le fournisseur qui les a lancées, et `ClipGenerator`
- `clip_motion` (#110) : mouvement du clip du hook dans sa première seconde (ffmpeg, gratuit), avertissement `clips.hook_min_motion` ; pas de flash ni de fondu en scène 0.
- `captions` : timeline → ASS style meme
- `assembler` : FFmpeg (clips calés sur les scènes ou images fixes en Ken Burns, burn-in, musique)
- `rhythm` : règles du rythme d'un script écrit par Claude (#83) : relances d'attention (liste extensible `CONNECTORS`), même mot de liaison deux fois, mots clés (`emphasis`) introuvables, trop longs ou présents dans plus de 80 % des scènes. Appliquées par `validate_script(require_motion=True)` seulement ; la relecture (`script_review`) signale aussi les mots de liaison faux (`missing_link`). Charte d'honnêteté (#100) : `sequel_problems` refuse « partie 2 », « à suivre », « suite au prochain épisode »… dans les scènes, le titre et la description d'un script écrit par Claude (jamais d'un script modifié à la main) ; la relecture reçoit aussi le titre (bloc à part, après les scènes) et signale en `misleading` (« titre ou accroche trompeur ») un titre que la voix ne justifie pas ou une accroche qui exagère, promet ou présente une légende comme un fait. Aucun appel Claude en plus. `scripts/eval_scripts.py` ajoute au rapport relances, questions, mots clés et points de rythme.
- Registre des sources : `docs/attention-sources.md` (règle → source → niveau de preuve → limite). Aucune règle d'attention sans ligne dans le registre, aucun chiffre d'attention non sourcé dans `prompts/`. Dans le prompt, les renvois `[Rn]` sont des lignes `;;` retirées avant l'envoi (`strip_prompt_comments`) : le texte reçu par Claude ne change pas.
- `rhythm` : règles du rythme d'un script écrit par Claude (#83) ; règle pic-fin (#113) : `crash_zoom` réservé au hook et au turn, chute de 2 scènes au plus ; relances d'attention (liste extensible `CONNECTORS`), même mot de liaison deux fois, mots clés (`emphasis`) introuvables, trop longs ou présents dans plus de 80 % des scènes. Appliquées par `validate_script(require_motion=True)` seulement ; la relecture (`script_review`) signale aussi les mots de liaison faux (`missing_link`). `scripts/eval_scripts.py` ajoute au rapport relances, questions, mots clés et points de rythme.
- `camera` : le zoom d'une scène (#89). `plan_camera()` fixe le plan (mouvement, cadrage de la coupe, poussée du mot clé) en le ralentissant au besoin pour tenir `assembler.max_zoom_step` ; `zoom_curve()` (Python, référence des tests) et `zoom_expression()` / `x_expression()` (FFmpeg) viennent du même plan. Règle : zoom monotone dans le sens du mouvement, vitesse bornée dès l'image 1, cadrage dans l'image ; seule la coupe peut sauter. Le punch-in est un cadrage constant ; le mot clé pousse en avant et reste (pause du recul sur une scène `out`) ; le panoramique est calculé sur le zoom de la première image. Zoom fixe = simple `crop` ; zoom qui bouge = `zoompan` sur un canevas 2× (images et clips).
- Dossiers perso (#150) : `user_folders.py` (lecture tolérante, `NO_ACCESS` pour un refus macOS), `assembler.sfx.folder` (`effects.sfx_variants(kind, folder)` : dossier → données → `<type>.wav` → app, par type ; `sfx_signature(folder)` ajoute lieu et date des sons perso), `assembler.music_folder` (ids `user:<nom>` comparés à la liste du dossier, `music.list_user_music`, `track_duration` en cache mémoire), `loudness.py` (gain fixe vers -20 LUFS, `cache/loudness.json`, `Assembler.assemble(music_gain_db)`), `POST /api/app/pick-folder`, `GET /api/settings/folders`. Les deux chemins ne sont pas dans l'empreinte de `assemble` (seuls les fichiers utilisés comptent) et jamais écrits dans un run.
- `music` (#94) : catalogue CC0 (`assets/music/catalog.json`, `MusicTrack`), `resolve_music(settings, choix)` (`None` = défaut, `""`/`"none"` = aucune, id ou `"mine"` = `assembler.music_path`; id inconnu → défaut + avertissement), `credit_line`. Choix par vidéo : `AssemblyOptions.music` (`assembly.json`), `video-gen assemble --music`, `PUT /api/runs/{run}/assembly` (champ `music` absent = inchangé), `GET /api/music` et `GET /api/music/{id}/audio` (lecture seule, Range, pas de chemin venant de la requête). Le choix et le fichier font partie de l'empreinte de l'étape `assemble`. Mixage : `-ss start_seconds`, `afade` entrée/sortie, boucle, ducking. Préparation : `scripts/prepare_music.py` (`plan.json`, licence vérifiée à la main).
- `music_generator` (#153) : musiques instrumentales Eleven Music (`client.music.with_raw_response.compose`, `force_instrumental=True` et `music_length_ms` toujours envoyés, `max_retries: 0` : jamais renvoyé après une réponse ; format `auto`, un seul repli en `mp3_44100_128` si l'API refuse le format ; offre gratuite refusée avant l'appel d'après `balances.elevenlabs_tier`). `generate_music` écrit `output/musiques/musique_<hash>.mp3` + `.json` (prompt, modèle, durée demandée, date, palier, `song-id` s'il existe) et enregistre le coût (`costs.record_elevenlabs_music` : durée **demandée** × `pricing.elevenlabs_music_per_minute`, étape `music`). `keep_music` copie telle quelle dans `assembler.music_folder` (l'app crée `<données>/assets/musiques` et écrit le réglage au premier « Garder » si aucun dossier n'est réglé), nom nettoyé, jamais d'écrasement, note `.json` voisine ; `remove_music` déplace dans `_retirées/` ; `list_kept` ne liste que les musiques qui ont une note d'app. API : `GET /api/music/generated`, `POST /api/music/generated/generate` (409 + plan tant que non `confirmed`, une génération à la fois, worker `music --generate`), `GET /api/music/generated/samples/{name}`, `POST …/keep`, `POST …/remove`. Les prompts de départ (`PROMPTS`) sont des points de départ à calibrer au premier vrai essai.
- `sfx_generator` / `sfx_audio` (#152) : bruitages ElevenLabs (`text_to_sound_effects`, `max_retries: 0` : jamais renvoyé après une réponse, seul un échec de connexion est retenté une fois). `generate_sfx` écrit `output/sons/sfx_<type>_<hash>.mp3` + `.json` (prompt, modèle, durée, date, palier du compte) et enregistre le coût (`costs.record_elevenlabs_sfx` : secondes × `pricing.elevenlabs_sfx_per_minute`, étape `sfx`) ; `keep_sfx` coupe les silences, règle le pic et écrit `<dossier>/<type>/<type>_<résumé>_<hash>.wav` (chaîne partagée avec `scripts/prepare_sfx.py` via `sfx_audio.prepare_file`) ; `remove_sfx` déplace dans `_retirés/`. Dossier = `assembler.sfx.folder` s'il existe, sinon `<données>/assets/sfx`. API : `GET /api/sfx`, `POST /api/sfx/generate` (409 + plan tant que non `confirmed`, worker `sfx --generate`), `GET /api/sfx/samples/{name}`, `GET /api/sfx/kept/{type}/{name}`, `POST /api/sfx/keep`, `POST /api/sfx/remove`. Le palier (`balances.elevenlabs_tier`) n'est qu'une information : jamais d'erreur.
- `effects` : montage nerveux (#82). `AssemblyOptions` (`assembly.json` : `flash_scenes`, `sfx`, `whoosh_scenes` #158 : coupes choisies, `None` = automatique via `auto_whoosh_scenes`, liste = exactement ces coupes hors plafond, `[]` = aucun ; absent de l'empreinte du Montage tant que `None`), `build_effects()` (plafond `assembler.sfx.max_per_video`, #112 : riser, impacts des scènes d'`essentials`, autres impacts, whooshs ; avertissement quand des sons sont retirés) calcule d'après la timeline l'image d'impact du mot clé (`Scene.emphasis`), les flashs et les sons (whoosh aux coupes, impact, riser avant le premier `turn`). L'assembleur applique punch-in, mouvements de caméra (`ken_burns_moves`) et pulsations dans le `zoompan` de chaque scène, mixe les sons avec `adelay` + `amix normalize=0` et baisse la musique par `sidechaincompress`. Règle : pas de xfade ni de chevauchement, la durée totale et les coupes sont identiques avec ou sans effets (test à image près). API : `GET/PUT /api/runs/{run}/assembly` (gratuit, sous `run.lock`) ; les choix font partie de l'empreinte de l'étape `assemble`. Sons (#93) : `assets/sfx/<type>/*.wav`, notés dans `assets/sfx/sources.json` (source, licence CC0, `duration`, `peak_seconds`) ; `effects.sfx_variants(kind)` les trouve (le dossier `<données>/assets/sfx/<type>/` remplace toutes les variantes de l'app, l'ancien `<type>.wav` est une variante unique), `build_effects()` choisit la variante de façon déterministe (index de la coupe, du mot clé ou du retournement ; jamais deux fois de suite) et place chaque son d'après sa durée réelle et son pic (`Sound.file`, `Sound.skip`). `scripts/prepare_sfx.py` prépare les originaux de `plan.json` ; `scripts/make_sfx.py` ne fait plus que les sons synthétiques de repli. Les fichiers livrés font partie de l'empreinte de l'étape `assemble` (`sfx_signature`).
- `music` (#94) : catalogue CC0 instrumental (`assets/music/catalog.json`, `MusicTrack` : `vocals` obligatoire, `true` refusé avec avertissement ; `plan.json` > `vocals_verified` requis par `prepare_music.py`), `resolve_music(settings, choix)` (`None` = défaut, `""`/`"none"` = aucune, id ou `"mine"` = `assembler.music_path`; id inconnu → défaut + avertissement), `credit_line`. Choix par vidéo : `AssemblyOptions.music` (`assembly.json`), `video-gen assemble --music`, `PUT /api/runs/{run}/assembly` (champ `music` absent = inchangé), `GET /api/music` et `GET /api/music/{id}/audio` (lecture seule, Range, pas de chemin venant de la requête). Le choix et le fichier font partie de l'empreinte de l'étape `assemble`. Mixage : `-ss start_seconds`, `afade` entrée/sortie, boucle, ducking. Préparation : `scripts/prepare_music.py` (`plan.json`, licence vérifiée à la main).
- `pipeline` : orchestrateur d'étapes reprenables (seul ce qui a changé est refait)
- `run_state` : `manifest.json`, état de chaque étape d'un run
- `publishing` : `base.py` (légende), `kit.py` (textes, limites, rappels, pages d'envoi, liens), `marks.py` (« Marquer comme publiée »), `cover.py` (couverture 1080×1920). Aucun envoi par API.
- `main` : CLI (`run_command` partagé avec le worker)
- `config` : réglages (`Settings`) et emplacements : `resource_path()` (fichiers fournis avec le code : prompts, polices, réglages par défaut ; dans l'app, `sys._MEIPASS`) et `data_path()` (dossier de travail : `VIDEO_GEN_DATA`, sinon `VIDEO_GEN_ROOT`, sinon la racine du dépôt). Mode application (`VIDEO_GEN_APP=1`, app gelée ou `--settings-json`) : réglages lus dans un JSON, clés dans l'environnement seulement, jamais de `.env` ni de `settings.yaml`
- `tools` : le seul endroit qui sait où sont `ffmpeg` et `ffprobe` (`FFMPEG_PATH`/`FFPROBE_PATH`, binaires de l'app, à côté de `video-gen`, puis `PATH`)
- `run_lock` : verrou `run.lock` (flock non bloquant) pris par chaque commande qui modifie un run
- `events` : événements de progression (étapes, scènes, clips, publication), sans effet sans écouteur
- `review` : liste de validation et coût estimé des clips, en données (CLI et app)
- `costs` : coût de chaque appel facturable (`costs.jsonl` du run, ou du dossier de travail hors run) : quantité facturée renvoyée par l'API × grille `pricing` des réglages ; contexte run/étape posé par le pipeline, scène par `costs.scene()` ; estimations avant une action (`estimate_*`)
- `validation` : validation manuelle par étape (`STAGES` : script, factcheck, voice, cast, keyframes, clips, assemble, publish). Une validation (`manifest.json` > `validations`) garde l'empreinte de l'étape et celles de ses dépendances (`DEPENDS`) ; `stage_states()` en déduit `locked`, `ready`, `running`, `failed`, `to_validate`, `validated` ou `stale` sans appel réseau (`stale` : fichiers modifiés, ou règles de cache qui referaient l'étape). `generate`/`resume --until STAGE` s'arrêtent après l'étape (`cast` : personnages seuls) ; `video-gen validate RUN STAGE` valide (verrou `run.lock`) ; `plan_stage()` (planning) estime le coût d'une étape. Le CLI ne garde pas les étapes (agents, tests) ; l'API oui.
- `target_duration` : `RunState.target_duration` (`[min, max]` en secondes, `None` = réglages) ; `run_state.effective_duration(state, settings)` donne la durée d'un run et `run_state.run_settings` / `settings_of_run` des réglages dont `project.target_duration_seconds` et `project.scene_count` (`config.scene_count_for` : `round(min/4)` à `round(max/3)`) suivent cette durée, uniquement pour un run qui a la sienne. Bornes `config.check_duration` : 20-90 s, 40 s d'écart au plus. `generate TOPIC --duration 50-70`, `regenerate RUN script --duration …` (enregistrée avant la réécriture), `POST /api/runs` > `duration`, `RunAction.duration` (script seulement), `RunDetail.target_duration` / `own_duration`. `validate_script(…, duration=…)`, `ScriptGenerator.generate(…, duration=…)`, `editing.check_script`, `build_detail` et `plan_run` utilisent tous cette durée.
- `Script.fit` (`DurationFit` : `needed_seconds`, `verdict` ok/too_long/too_short, `reason`) : premier champ du schéma, le modèle juge avant d'écrire ; `RunDetail.fit` ajoute `suggested` (arrondi à 5 s, dans 20-90). `script_models.duration_offset` / `ScriptCheck.duration_off` : script à plus de 15 % hors durée = avertissement fort (la boucle d'essais le refuse déjà). `Theme.estimated_seconds` : estimation de durée de chaque suggestion, dans le même appel Haiku. Le plan de « Réécrire en X s » (`planning._add_duration_impact`) ajoute le nombre de scènes, le coût des images clés et celui des clips au modèle par défaut.
- `brief` : `generate TOPIC --brief TEXTE` (aussi le champ « Angle / contexte » de l'app, `POST /api/runs` > `brief`) est enregistré dans `RunState.brief` et repris par `_step_script` à chaque génération ; `ScriptGenerator._user_prompt` l'ajoute comme piste « pas un fait vérifié », les contraintes restant prioritaires (prompt inchangé sans `brief`). Limité à 1000 caractères (`run_state.check_brief`).
- `worker` : `video-gen worker` : mêmes commandes, une ligne JSON par événement, événement final `result` ou `error`

## Mise en scène 2D (#178)

`script_models.Staging` décrit chaque scène avec des listes fermées (sujet, action, cadrage, mot déclencheur, `decor`, `decor_id`, `object`, `target`, `ambience`) ; `Character.size` donne la taille. `staging.py` choisit le plan type avec une table fixe et la règle de variété (jamais plus de 2 fois de suite le même), recalculé et jamais écrit dans le script ; `trigger_instant` et `timing_problems` donnent l'instant du mot déclencheur et les avertissements R16 du panneau Qualité (jamais bloquants). Les contrôles (`staging_problems`) ne s'appliquent que pour `require_motion` : un ancien script sans `staging` se charge sans nouvel avertissement. `decor` est en anglais, sans personnage ni objet manipulé ; la pluie n'est pas proposée à Claude.

## Application Mac (`src/video_pipeline/app/`, `frontend/`, `packaging/`)

- `app/server.py` : FastAPI sur `127.0.0.1`, port aléatoire. Jeton aléatoire exigé à chaque requête (URL d'ouverture `/?token=…` → cookie `HttpOnly`, `SameSite=Strict` ; en-tête `X-Video-Gen-Token` pour les scripts), en-tête `Host` limité à `127.0.0.1`/`localhost`, origine étrangère refusée pour toute modification, pas de CORS. Seul `/api/health` est public. Les runs sont désignés par leur nom de dossier ; un fichier n'est servi que s'il est dans son run.
- `app/launcher.py` : serveur uvicorn dans un thread + fenêtre pywebview (`video-gen app`, `--browser`, `--headless`) ; `frozen_main()` est le point d'entrée de l'app empaquetée (sans argument : fenêtre ; sinon commande CLI, dont `worker`).
- `app/keys.py` : clés dans le trousseau macOS (`keyring`, service « Video Generator ») ; jamais renvoyées au front. `app/jobs.py` : commande et environnement d'un sous-processus worker (clés du trousseau uniquement par l'environnement).
- `app/store.py` : `~/Library/Application Support/Video Generator/` (`app.json` : dossier de travail ; `settings.json` : réglages du moteur sans secrets ni dossiers). `VIDEO_GEN_APP_SUPPORT` pour les tests.
- `fact_checker.py` : `FactCheckReport.scene_hashes` (empreinte du texte et des affirmations de chaque scène) ; `FactChecker.check(script, previous)` ne revérifie que les scènes modifiées (numéros d'origine envoyés à Claude), garde les verdicts des autres, fusionne et renumérote les sources (sans doublon d'URL), retire l'acceptation de l'utilisateur et n'appelle rien s'il n'y a rien à revérifier ; un rapport sans `scene_hashes` est entièrement refait. `planning` estime le coût au prorata des scènes. `PUT /api/runs/{run}/scenes/{index}/factcheck-fix` (texte + affirmations d'une scène contestée) passe par `apply_patch`/`save_script` sous `run.lock` puis `validation.revalidate_after_edit` (étape `script` seulement, si elle était validée) ; `RunDetail.factcheck` expose `editable_scenes`, `changed_scenes`, `recheck_usd`.
- `app/run_detail.py` : vue agrégée d'un run pour sa page (`GET /api/runs/{run}`) : manifest, script, vérification des faits, minutage, index des images et des clips, liste de validation, coût des clips, légende, `script_check` (règles du format non respectées et durée estimée du script, mêmes règles que `POST …/script/check`, `null` sans script lisible) ; un fichier absent ou illisible donne un état explicite (`missing`, `problems`), jamais une erreur 500. Médias servis depuis le dossier du run seulement, avec `Range` (lecture audio/vidéo) et une version par fichier dans l'URL. `watch_run` : SSE (`/api/runs/{run}/events`, `watchfiles`) pour rafraîchir la page pendant une tâche.
- `planning.py` (moteur) : ce qu'une commande referait et son coût, sans rien appeler ni écrire, avec les mêmes règles de cache que les étapes (`KeyframeGenerator.plan`, `ClipGenerator.plan`, clé de la prise de voix). `app/jobs.py` : registre des tâches (un sous-processus worker par tâche, au plus une par run, événements gardés en mémoire, arrêt). `app/editing.py` : corrections simples du script (titre, description, hashtags, texte et plan d'une scène, look d'un personnage ; jamais d'ajout, suppression ou réordonnancement de scènes), écriture atomique, images déposées (PNG/JPEG/WebP, ancienne extension supprimée). API : `POST /api/runs` (nouvelle vidéo), `POST /api/suggest`, `GET /api/runs/{run}/plan` (`?stage=` : coût d'une étape), `POST /api/runs/{run}/jobs` (409 avec le plan tant qu'une action payante n'est pas confirmée), `GET/POST /api/jobs…` (SSE des événements, arrêt), `POST /api/runs/{run}/stages/{stage}/validate` (valide ; avec `continue`, lance l'étape suivante dans un worker ; 409 avec le plan tant qu'elle est payante et non confirmée, **sans rien valider**) et `POST /api/runs/{run}/stages/{stage}/run` (409 si une étape précédente n'est pas validée), `PUT /api/runs/{run}/script`, `PUT /api/runs/{run}/images/{scene|cast}/{nom}`, `DELETE /api/runs/{run}/images/cast/{id}` (redessiner).
- Publication assistée, voix, réglages : `app/publication.py` (kit de publication : textes, limites, rappels, couverture, marques ; `GET /api/runs/{run}/publish`, `POST/DELETE /api/runs/{run}/published/{platform}`, `PUT /api/runs/{run}/cover`, `POST /api/clipboard` (pbcopy par l'entrée standard), `POST /api/open-url` (liste blanche), `POST /api/runs/{run}/reveal` (fichiers du run seulement)), voix (`/api/voices`, test confirmé en tâche worker), `app/settings_form.py` (formulaire généré depuis le schéma JSON de `Settings`, libellés français, champs secrets et dossiers exclus).
- `app/runs.py`, `app/health.py`, `app/updates.py`, `app/costs_report.py` : liste des runs (avec leur coût), état de l'installation, dernière Release GitHub, page Coûts (mois / budget, par service, par run, par étape, liste filtrable, CSV).
- Graphique mensuel (#131) : `costs_report.monthly()` et `GET /api/costs/monthly?year=` (12 mois toujours, par service dans l'ordre de `SERVICE_LABELS`, `years_available`, `target_eur`) ; front `MonthlyCostsChart.tsx` (SVG à la main, aucune dépendance). Le total du mois en cours est égal à `month_eur` du rapport (test).
- Soldes (#125) : `balances.py` (moteur : ElevenLabs `GET /v1/user/subscription`, WaveSpeedAI `GET /api/v3/balance` puis `/account/balance` si 404, estimation = solde saisi − coûts du journal depuis la saisie, rapport Admin legacy `/v1/organizations/cost_report` en centimes avec la clé facultative `ANTHROPIC_ADMIN_KEY`) et `app/balances_api.py` (`GET /api/balances`, `PUT /api/balances/{claude|gemini}`, cache 5 min, `Plan.warnings` ajoutés aux 409 par `_needs_confirmation`). Soldes saisis dans `app.json` (`balances`). Lectures gratuites : jamais dans `costs.jsonl`.
- `frontend/` : React + TypeScript + Vite, tests Vitest. La page d'un run est un stepper de huit étapes (`Stepper`, `RunPage`) : le front affiche `RunDetail.stages` et ne calcule jamais « à revalider » ; « Valider et continuer » appelle `POST …/stages/{stage}/validate` (confirmation du coût si 409 + plan), « Lancer » appelle `…/run` ; l'étape affichée est dans l'adresse (`#/run/<id>/<étape>`) ; un enregistrement sur une étape validée dont une suivante est validée demande confirmation (`beforeSave`). Types de l'API **générés** depuis l'OpenAPI de FastAPI (`npm run gen:openapi && npm run gen:types`) ; la CI échoue s'ils sont périmés. Textes en français.
- `packaging/` : spécification PyInstaller (sans `.env` ni `settings.yaml`), point d'entrée, test de fumée, licences tierces. Workflow `release.yml` sur `macos-15-intel`. **L'app exige macOS 15** (décision de Louis du 15 décembre 2026, #177) : `LSMinimumSystemVersion` 15.0, et le test de fumée échoue si un binaire embarqué exige un macOS plus récent ; c'est OpenCV 5.1 (moteur 2D) qui l'impose. Le front vise toujours Safari 15 (`frontend/src/compat.test.ts`) : macOS 15 n'est pas officiel sur ce Mac. 8 Go de RAM et pas de GPU utile : aucun modèle d'IA local (pas de paquets PyTorch ni ONNX Runtime pour un Mac Intel récent), et tout graphe FFmpeg qui garde plusieurs plans pleine taille est à mesurer sur ce Mac.

## Règles de développement

- Type hints partout
- Docstrings Google style
- Logs structurés (logging)
- Gestion d’erreurs explicite + retries
- Configuration via .env + config/settings.yaml (CLI) ou settings.json + variables d'environnement (application) ; jamais de chemin calculé à l'import
- ffmpeg/ffprobe uniquement via `tools.ffmpeg()` / `tools.ffprobe()`, jamais par leur nom
- Pas de secrets en dur
- Tests manuels avant chaque étape critique
- Extensibilité : chaque module doit pouvoir être remplacé facilement

## Conventions de nommage

- Fichiers : snake_case.py
- Classes : PascalCase
- Fonctions/variables : snake_case
- Constantes : UPPER_SNAKE
- Dossiers de run : `output/{run_id}/` où run_id = timestamp (secondes) + slug ; les fichiers d'un run ont des noms fixes (`run_state.py`), jamais de chemins absolus

## Comment lancer un run

```bash
# Génération des assets seulement (avec pause)
video-gen generate "Le roi qui a perdu sa couronne à cause d'un sandwich"

# Reprise après erreur ou modification de script.json
video-gen resume output/20261207_142000_roi-sandwich

# Une étape à la fois : s'arrêter après l'étape, puis la valider
video-gen resume output/20261207_142000_roi-sandwich --until voice
video-gen validate output/20261207_142000_roi-sandwich voice

# Clips animés seuls (payant), pour les vérifier
video-gen animate output/20261207_142000_roi-sandwich
# ... ou seulement certaines scènes (les autres restent des images fixes)
video-gen animate output/20261207_142000_roi-sandwich --scene 1 --scene 4

# Assemblage après validation (génère les clips manquants)
video-gen assemble output/20261207_142000_roi-sandwich
```

## Points de validation humaine

Après génération des assets, le pipeline s’arrête et demande de vérifier :
1. Qualité et exactitude du script (faits historiques)
2. Naturel de la voix-off
3. Pertinence des visuels
4. Timing et lisibilité des sous-titres
5. Durée totale (cible 35-50s)

Voir le guide de validation dans README.md.

- Titre à l'écran (#115, test) : `AssemblyOptions.title` (`assembly.json`, API `PUT …/assembly` : `title` absent = inchangé). `Pipeline._screen_title` lit le titre du script quand l'option est cochée ; `CaptionsGenerator.generate(..., title)` ajoute un événement ASS `Title` (calque 1, 0 → `captions.title_seconds`, en haut sous la barre d'état) ; `printable_title` retire emoji, symboles et caractères de contrôle ASS. L'empreinte `_edit_choices` n'inclut titre et `captions.title_*` que si l'option est active.
- `voice.beat_pauses` (#117, test, désactivé) : `VoiceGenerator.take_text(texts, beats)` compose la prise avec une ligne vide aux changements de `beat` (`compose_take`, `scene_beats`) ; planning, validation et pipeline passent les beats du script. Clé de prise inchangée tant que l'option est coupée.
- `project.pacing` (#116, test) : `regular` (défaut) ou `varied`. En `varied`, `ScriptGenerator._user_prompt` demande des scènes courtes dans la montée de `stakes` et une plus longue avant `payoff` ; `rhythm.pacing_problems` (scripts écrits par Claude seulement) exige que la scène d'avant la chute dépasse d'au moins 2 mots la moyenne des `stakes`. Un clip dure au moins `clips.min_duration` : une scène plus courte coûte autant (l'estimation des clips le compte déjà).

- Statistiques (#103) : voir `CLAUDE.md` (`stats/`, `app/stats_api.py`). Routes : `GET /api/stats/connections`, `PUT /api/stats/youtube/client`, `POST /api/stats/youtube/connect`, `DELETE /api/stats/youtube`, `PUT /api/stats/instagram/token`, `DELETE /api/stats/instagram`, `GET /api/runs/{run}/stats` (fichiers), `POST /api/runs/{run}/stats/refresh` (réseau, `force`), `PUT /api/runs/{run}/stats/{platform}/video`, `GET /api/stats/results` (fichiers).
- Statistiques YouTube (#147) : `YouTubeStats.live()` (Data API `videos?part=statistics`) + `analytics()` (raisons par mesure, `blocked` pour 403/429) ; `PlatformStats.live`, `live_fetched_at`, `missing` (clés `live_*` pour le direct), `retention_note` ; fenêtre `startDate`/`endDate` en `America/Los_Angeles` (`service._window`), délai 3 jours (`ANALYTICS_DELAY`) ; Instagram : `insights()` renvoie aussi les raisons. Le front n'affiche jamais « indisponible » seul quand une raison existe.
- Journal d'expériences (#105) : `manifest.json` > `variants` (écrit à chaque montage) ; `GET /api/stats/results` regroupe les vidéos par variante (`comparisons`), moyennes seulement à partir de 5 vidéos relevées par groupe.
- Panneau « Qualité » (#120) : `quality.py` rassemble les avertissements des contrôles existants par étape (`RunDetail.quality`) ; chaque avertissement porte sa ligne `R…` du registre. Il n'ajoute aucune règle et ne bloque jamais « Valider et continuer ».
- Scène atteinte (#104) : `stats/reach.py` projette la durée moyenne sur `timeline.json` ; `GET /api/runs/{run}/stats` ajoute `scenes`, `duration`, `reach` (sans `timeline.json` : rien). Un seul appel en plus de #103 : l'essai `audienceWatchRatio` (YouTube).

- Validation par étape (#157) : `validation.MANUAL_START` = `clips` et `assemble`. « Valider et continuer » ne lance jamais l'animation ni le montage ; le montage (gratuit, choix de musique, flashs, sons et titre dans `assembly.json`) démarre depuis `POST /api/runs/{run}/stages/assemble/run`.


## Tableau de scènes (#164)

Front seul : `frontend/src/components/SceneBoard.tsx` (`hasBoard`, `boardStages`, `SceneBoard`, carte par scène) remplace les étapes `keyframes` et `clips` dans le stepper quand les personnages sont validés et que chaque scène porte `states` ; le front ne calcule rien (statuts, raisons, coûts, plan : tout vient de l'API). Les routes utilisées sont celles de #160 à #162. Une vidéo sans `states` ou le lien « Ancienne vue » garde les anciens écrans.

## Moteur d'animation 2D (#177, 1/5 : socle)

`src/video_pipeline/motion2d/` : calques BGRA prémultipliés posés par une matrice 2×3, détourage du fond vert (intérieur opaque), courbes, écriture par l'entrée standard de FFmpeg (nombre d'images imposé, rendus identiques à l'octet près sur une même machine) et rendu de diagnostic (`video-gen motion-check`, aussi dans `video-gen check` et le test de fumée de l'app). Seul ce paquet importe NumPy et OpenCV (paresseusement) ; OpenCV ne lit ni n'écrit jamais une vidéo. `ENGINE_VERSION` entre dans la clé de cache des segments (#180).
