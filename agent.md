# Pipeline de génération semi-automatique de vidéos faceless
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Rôle du projet
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Ce projet est un pipeline Python modulaire pour générer des vidéos courtes faceless (TikTok / YouTube Shorts / Reels) sur le thème des faits historiques insolites et anecdotes surprenantes, en français, illustrées en dessin animé 2D façon cel animation.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Objectifs :
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Génération automatique des assets (script structuré, voix-off, visuels, sous-titres)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Pause pour validation humaine
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Assemblage final via FFmpeg
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Budget minimal (priorité free tiers / open source)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Code robuste, extensible et production-ready
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Architecture globale
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
```
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Sujet → ScriptGenerator → Script JSON (personnages, scènes avec beat et plan, affirmations)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         FactChecker (Claude + recherche web) → factcheck.md
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓   (arrêt si affirmation fausse)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         VoiceGenerator → Audio par scène + timeline.json (mots minutés)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         KeyframeGenerator → Gemini : un dessin par personnage (référence),
- Consigne portrait (#274) : ajoutée à l'envoi à Gemini (`ai_image.PORTRAIT_RULE`), absente des prompts enregistrés et des clés de cache ; pas sur les calques.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                             puis une image clé par scène avec les références
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                             + contact_sheet.html + credits.txt
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         CaptionsGenerator → Fichier ASS kinetic (depuis la timeline)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         [PAUSE VALIDATION HUMAINE]
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         ClipGenerator → MAGI-2 (WaveSpeedAI ou Sand AI) : chaque image clé devient la première
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                         image d'un clip muet (payant, seulement après validation)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         Assembler (FFmpeg) → MP4 final
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
                ↓
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
         [CONFIRMATION] → publication assistée (textes à copier, page d'envoi, vous publiez à la main)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
```
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Modules principaux :
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `llm` : client unique pour l'API Claude
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `script_generator` : Claude → script structuré en scènes (`script_models` : schéma, personnages, plans, règles du récit en 5 temps)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `motion_writer` : `regenerate <run> motion` : Claude écrit `shot.motion` des scènes qui n'en ont pas (un appel pour toutes, règles de `script_models.motion_problems`, rien écrit tant qu'une scène échoue) ; ni image ni clip, rien payé ici ; `--hint` (300 caractères au plus) et `--propose` (renvoie la proposition sans rien enregistrer, utilisé par `POST /api/runs/{run}/scenes/{index}/motion`, confirmé)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `Script.emotion` (#114) : émotion visée (`awe`, `surprise`, `tension`), choisie avant d'écrire (champ placé avant le titre), facultative pour les anciens scripts, exigée pour un script écrit par Claude, modifiable dans la vue « Textes » (`ScriptPatch.emotion`, vide = retirée) ; chaque suggestion de thème (`Theme.emotion`) l'indique et alimente l'angle proposé. Garde-fou : jamais de colère fabriquée ni de sujet d'actualité traité pour indigner.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Écran « Accroche » (#190) : `frontend/src/components/HookPanel.tsx` (cartes en boutons radio, retouches avant/après avec `aria-pressed`, aperçu relu à chaque changement par `POST …/hook/preview` → `hook_choice.preview`, qui fait les mêmes contrôles que `choose` sans rien écrire). `GET …/hook` (`HookView`) donne les cartes (`Finalist` : `recipe_label` par `staging.candidates`, `edit_count`, `essential_count`), `current_card`, `others`, `previous` (`hook_history.json`, `hook_engine.keep_previous` avant chaque nouvelle recherche, 5 au plus), `choice`, `reverification`. Les candidates ont `image_fr` et `sound_fr` (français, pour l'écran ; `shot.frame` et `sound` anglais nourrissent le dessin).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/hook_choice.py` + `app/hook_api.py` (#189) : étape `hook` de `run_state.STAGES` (entre `factcheck` et `voice`, dans `MANUAL_START`, `ENGINE_STEPS`, `job_args` → `video-gen hook`). `choose(run_dir, settings, kind, entry_id, text, accepted_edits)` (`finalist` / `edited` / `current`) écrit la scène 0 et `hook` (= première phrase), applique les retouches acceptées (`Edit.before` → `after`, une seule occurrence, sinon refus), refuse une retouche indispensable non acceptée, écrit `hook_choice.json` (`HookChoice`, empreinte de l'étape) et `hook_before.json` (`revert`), garde `script.original.json`, revalide l'étape `script` si elle l'était. `reverification()` lit `factcheck.json` sans réseau : `none` / `pending` (scènes à revérifier, payant) / `ok` / `contested` ; `validate_stage("hook")` appelle `_settle_hook` (revalide `factcheck` d'office si tout est confirmé ou douteux avec la légende ; sinon refus sauf `accept_factcheck`). `_hook_skipped` : `hook.enabled` faux, ou run sans `hook.json` ni choix qui a déjà une voix ou des étapes validées après → état `skipped`, accepté comme « validé » par les étapes suivantes. Variantes `hook_family` et `hook_origin`.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `hook_engine` (#188) : `run_hook(run_dir, settings)` écrit `hook.json` (`HookResult` : empreintes du script et de la vérification, matière, une `HookEntry` par candidate avec `status` refused/kept/finalist, `stage` filters/viewer/author/ranking, `reasons`, lecture du spectateur et contrôle d'auteur, `points`, `rank`, `finalists`, `weak_subject`, `reason`, `warnings`). Étapes : matière (`material_of` : confirmées, douteuses avec leur verdict) → 12 candidates (`HookEngine.write_candidates`, 1 appel) → filtres de code (`filter_problems`) → juge spectateur (`read_as_viewer`, ne reçoit que phrase + image) → contrôle d'auteur (`check_as_author`, au plus `MAX_AUTHOR_CHECKS`) → comparaisons par paires dans les deux ordres (au plus `MAX_RANKED` classées ; réponse inutilisable = égalité) → `pick_finalists` (3, familles différentes si possible). L'accroche actuelle concourt (id 0). Une erreur du juge refuse la candidate avec la raison et un avertissement ; sans matière ou sans script/vérification, `HookError` ; `Pipeline.hook` la transforme en `{"ok": False, "warning": …}` (code de sortie 0). Ne modifie jamais `script.json`. `costs.estimate_hook`, étape `hook`. `scripts/eval_hooks.py` (payant) : les 12 phrases jugées par Louis n'y sont que là, jamais dans un prompt.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `script_review` : `ScriptReviewer.review(script)` relit les seuls textes lus (numérotés, sans plans, titre, sujet ni balises audio ; le plan `essentials` dans un second bloc) comme un spectateur qui découvre le sujet : résumé, points (`who`, `missing_link`, `unknown_word`, `hook_payoff`, `other`) par scène, informations du plan non comprises ; `clear` est faux dès qu'il y a un point. `ScriptGenerator.generate` en fait une relecture après la validation, sans jamais réécrire (#299 : la réécriture se demande, `Pipeline.rewrite_points` écrit la proposition `rewrite.json` à partir des points, d'une consigne libre (#360, ≤ 1000 caractères) ou des deux ; les scènes liées par `depends_on` forment un groupe accepté d'un coup par `POST …/script/rewrite/accept`, refusé en 409 si une scène du groupe ou une voisine a changé) ; une erreur de relecture ne bloque jamais (avertissement, pas de `review.json`). `review.json` (relecture, empreinte des textes lus, `rewritten`) n'entre pas dans l'empreinte de l'étape `script`. `video-gen review <run>` et `POST /api/runs/{run}/script/review` (payant, 409 + plan tant que non confirmé) relisent sans réécrire ; réglages `review.enabled/model` ; coût enregistré à l'étape `script`
- `script_style` (#369) : après un premier jet valide, `ScriptGenerator._restyle` fait un seul appel (réponse `RewriteAnswer`, phase `style`) avant la relecture, jamais sur un script existant, corrigé à la main ou réécrit à la demande. `guard_facts` refuse, sans réseau, une scène dont un nombre ou un nom propre change (et les scènes liées) ; une règle nouvellement rompue ou un appel en échec garde le premier jet. `script.draft.json` n'entre dans aucune empreinte, `project.writing_style` non plus. `hook` suit la première phrase de la scène 1.
- `hook_engine` (#370) : la matière des accroches est le récit seul (la vérification des faits ne sert qu'à exclure). `fidelity_problems` contrôle sans réseau le passage cité (`script_evidence`), les nombres et les noms propres ; une retouche qui en ajoute est retirée (la candidate est refusée si elle était indispensable). `refusal_counts` dans `hook.json` compte les refus par raison, sans bloquer. Même nombre d'appels payants.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `script_review` : test « scroll » du hook (#109, dans le même appel, `Review.hook` : une seule question, compréhensible sans le son, vrai tel qu'il est dit ; un « non » devient un problème de la scène 0, types `hook_question`/`hook_silent`/`hook_untrue`, traité comme les autres) ; `ScriptReviewer.review(script)` relit les seuls textes lus (numérotés, sans plans, titre, sujet ni balises audio ; le plan `essentials` dans un second bloc) comme un spectateur qui découvre le sujet : résumé, points (`who`, `missing_link`, `unknown_word`, `hook_payoff`, `other`) par scène, informations du plan non comprises ; `clear` est faux dès qu'il y a un point. `ScriptGenerator.generate` en fait une relecture après la validation, sans jamais réécrire (#299 : la réécriture se demande, `Pipeline.rewrite_points` écrit la proposition `rewrite.json` à partir des points, d'une consigne libre (#360, ≤ 1000 caractères) ou des deux ; les scènes liées par `depends_on` forment un groupe accepté d'un coup par `POST …/script/rewrite/accept`, refusé en 409 si une scène du groupe ou une voisine a changé) ; une erreur de relecture ne bloque jamais (avertissement, pas de `review.json`). `review.json` (relecture, empreinte des textes lus, `rewritten`) n'entre pas dans l'empreinte de l'étape `script`. `video-gen review <run>` et `POST /api/runs/{run}/script/review` (payant, 409 + plan tant que non confirmé) relisent sans réécrire ; réglages `review.enabled/model` ; coût enregistré à l'étape `script`
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `script_models.Script.essentials` : 4 à 7 informations à faire comprendre (`fact`, `scenes`), avant `scenes` dans le schéma ; exigées pour un script écrit par Claude (`require_motion`), facultatives pour un ancien script ; non modifiables dans la vue « Textes » mais conservées
- Scènes ajoutées, retirées ou déplacées (#300) : `scene_structure.py`, seulement tant qu'aucune image ni choix par scène n'existe ; plan d'une scène ajoutée proposé par `plan_writer.py` (`prompts/plan_system.txt`).
- Images d'archive (#305) : `archive/` (Wikimedia Commons), choisies à la main ; la scène passe en image fixe et n'est ni animée ni dessinée.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `fact_checker` : vérification des affirmations avec recherche web
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `voice_generator` : ElevenLabs (Eleven v4, script lu en une seule prise puis découpé par scène grâce au minutage des caractères) + fallback edge-tts (une piste par scène)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `voices` : recherche, ajout et test de voix dans la bibliothèque ElevenLabs
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `timeline` : minutage réel des scènes et des mots
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `visuals/` : `prompts` (prompts d'image construits depuis le script : style, palette, époque, références), `ai_image` (Gemini avec images de référence), `contact_sheet` (planche HTML), `models` (`index.json`), `__init__` (`KeyframeGenerator` : personnages puis images clés, cache, images manuelles ; une scène dont `scene2d_choices.resolved_mode` vaut « 2d » n'a pas d'image clé, sauf `force`, et `generate` rend `None` à sa place, #271)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `clip_models` : catalogue des modèles d'animation (MAGI-2 depuis `settings.clips`, plus les modèles WaveSpeedAI de `EXTRA_MODELS`, chacun avec son chemin, ses durées, ses options fixes et son prix relevé à une date). `get_model()` refuse un identifiant inconnu.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `clips` : clients des fournisseurs choisis par le modèle (`clips.provider` pour MAGI-2 ; les autres modèles passent par WaveSpeedAI) (`WaveSpeedClient` : image clé envoyée sur `media/uploads` puis URL en `image` ; `SandClient` : API compatible Ark, `first_frame` en data URL), création jamais renvoyée automatiquement, tâches reprises depuis `clips/index.json` chez le fournisseur qui les a lancées, et `ClipGenerator`
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `clip_motion` (#110) : mouvement du clip du hook dans sa première seconde (ffmpeg, gratuit), avertissement `clips.hook_min_motion` ; pas de flash ni de fondu en scène 0.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `captions` : timeline → ASS style meme
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `assembler` : FFmpeg (clips calés sur les scènes ou images fixes en Ken Burns, burn-in, musique)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `rhythm` : règles du rythme d'un script écrit par Claude (#83 ; #376 : au plus `project.max_key_words` mots clés, `limit_key_words` garde ceux du retournement, de la chute puis de l'accroche sans nouvel appel ; mot clé en `captions.emphasis_font`, blanc et fixe, chaque ligne qui en contient un est un événement ASS placé par `\pos` pour ne pas déplacer les autres mots) : relances d'attention (liste extensible `CONNECTORS`), même mot de liaison deux fois, mots clés (`emphasis`) introuvables, trop longs ou plus nombreux que `project.max_key_words`. Appliquées par `validate_script(require_motion=True)` seulement ; la relecture (`script_review`) signale aussi les mots de liaison faux (`missing_link`). Charte d'honnêteté (#100) : `sequel_problems` refuse « partie 2 », « à suivre », « suite au prochain épisode »… dans les scènes, le titre et la description d'un script écrit par Claude (jamais d'un script modifié à la main) ; la relecture reçoit aussi le titre (bloc à part, après les scènes) et signale en `misleading` (« titre ou accroche trompeur ») un titre que la voix ne justifie pas ou une accroche qui exagère, promet ou présente une légende comme un fait. Aucun appel Claude en plus. `scripts/eval_scripts.py` ajoute au rapport relances, questions, mots clés et points de rythme.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Registre des sources : `docs/attention-sources.md` (règle → source → niveau de preuve → limite). Aucune règle d'attention sans ligne dans le registre, aucun chiffre d'attention non sourcé dans `prompts/`. Dans le prompt, les renvois `[Rn]` sont des lignes `;;` retirées avant l'envoi (`strip_prompt_comments`) : le texte reçu par Claude ne change pas.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `rhythm` : règles du rythme d'un script écrit par Claude (#83) ; règle pic-fin (#113) : `crash_zoom` réservé au hook et au turn, chute de 2 scènes au plus ; relances d'attention (liste extensible `CONNECTORS`), même mot de liaison deux fois, mots clés (`emphasis`) introuvables, trop longs ou plus nombreux que `project.max_key_words`. Appliquées par `validate_script(require_motion=True)` seulement ; la relecture (`script_review`) signale aussi les mots de liaison faux (`missing_link`). `scripts/eval_scripts.py` ajoute au rapport relances, questions, mots clés et points de rythme.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `camera` : le zoom d'une scène (#89). `plan_camera()` fixe le plan (mouvement, cadrage de la coupe) en le ralentissant au besoin pour tenir `assembler.max_zoom_step` ; `zoom_curve()` (Python, référence des tests) et `zoom_expression()` / `x_expression()` (FFmpeg) viennent du même plan. Règle : zoom monotone dans le sens du mouvement, vitesse bornée dès l'image 1, cadrage dans l'image ; seule la coupe peut sauter. Le punch-in est un cadrage constant ; le mot clé pousse en avant et reste (pause du recul sur une scène `out`) ; le panoramique est calculé sur le zoom de la première image. Zoom fixe = simple `crop` ; zoom qui bouge = `zoompan` sur un canevas 2× (images et clips).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Dossiers perso (#150) : `user_folders.py` (lecture tolérante, `NO_ACCESS` pour un refus macOS), `assembler.music_folder` (ids `user:<nom>` comparés à la liste du dossier, `music.list_user_music`, `track_duration` en cache mémoire), `loudness.py` (gain fixe vers -20 LUFS, `cache/loudness.json`, `Assembler.assemble(music_gain_db)`), `POST /api/app/pick-folder`, `GET /api/settings/folders`. Les deux chemins ne sont pas dans l'empreinte de `assemble` (seuls les fichiers utilisés comptent) et jamais écrits dans un run.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `music` (#94) : catalogue CC0 (`assets/music/catalog.json`, `MusicTrack`), `resolve_music(settings, choix)` (`None` = défaut, `""`/`"none"` = aucune, id ou `"mine"` = `assembler.music_path`; id inconnu → défaut + avertissement), `credit_line`. Choix par vidéo : `AssemblyOptions.music` (`assembly.json`), `video-gen assemble --music`, `PUT /api/runs/{run}/assembly` (champ `music` absent = inchangé), `GET /api/music` et `GET /api/music/{id}/audio` (lecture seule, Range, pas de chemin venant de la requête). Le choix et le fichier font partie de l'empreinte de l'étape `assemble`. Mixage : `-ss start_seconds`, `afade` entrée/sortie, boucle, ducking. Préparation : `scripts/prepare_music.py` (`plan.json`, licence vérifiée à la main).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `music_generator` (#153) : musiques instrumentales Eleven Music (`client.music.with_raw_response.compose`, `force_instrumental=True` et `music_length_ms` toujours envoyés, `max_retries: 0` : jamais renvoyé après une réponse ; format `auto`, un seul repli en `mp3_44100_128` si l'API refuse le format ; offre gratuite refusée avant l'appel d'après `balances.elevenlabs_tier`). `generate_music` écrit `output/musiques/musique_<hash>.mp3` + `.json` (prompt, modèle, durée demandée, date, palier, `song-id` s'il existe) et enregistre le coût (`costs.record_elevenlabs_music` : durée **demandée** × `pricing.elevenlabs_music_per_minute`, étape `music`). `keep_music` copie telle quelle dans `assembler.music_folder` (l'app crée `<données>/assets/musiques` et écrit le réglage au premier « Garder » si aucun dossier n'est réglé), nom nettoyé, jamais d'écrasement, note `.json` voisine ; `remove_music` déplace dans `_retirées/` ; `list_kept` ne liste que les musiques qui ont une note d'app. API : `GET /api/music/generated`, `POST /api/music/generated/generate` (409 + plan tant que non `confirmed`, une génération à la fois, worker `music --generate`), `GET /api/music/generated/samples/{name}`, `POST …/keep`, `POST …/remove`. Les prompts de départ (`PROMPTS`) sont des points de départ à calibrer au premier vrai essai.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `sfx_generator` / `sfx_audio` (#152, réduit par #285) : le cœur de génération de sons ElevenLabs gardé pour le bruitage par scène (#276) : `generate_sfx` (0,5 à 30 s, écrit `output/sons/`, `max_retries: 0` : jamais renvoyé après une réponse, seul un échec de connexion est retenté une fois), coût `costs.record_elevenlabs_sfx` (étape `sfx`), préparation `sfx_audio.prepare_file`. Plus de bibliothèque, de route ni de commande.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `ambience` (#276) : un bruitage par scène, `ambiance/index.json` (texte tapé, texte anglais envoyé, clé = texte + durée + modèle, `actif`). Durée = scène (`timeline.json`) + 0,5 s ; traduction par Claude Haiku (échec : texte tapé envoyé, et dit) ; appel ElevenLabs par `sfx_generator` ; un son archivé (`_remplacés/`, `_retirés/`) de même clé est repris sans payer. Mixage dans `Assembler._audio_filters` (même bus que la musique, donc même ducking), pour les deux assemblages et l'aperçu ; sans son, la commande FFmpeg est inchangée. Empreintes de montage et crédits seulement quand un son est utilisé. Routes `app/ambience_api.py` (409 + plan tant que `confirmed` manque), commande `video-gen ambience`.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `effects` : montage nerveux (#82). `AssemblyOptions` (`assembly.json` : `flash_scenes`, `music`, `camera_moves` ; les clés des choix retirés sont ignorées), `build_effects()` calcule les flashs et les mouvements de caméra. **Plus aucun bruitage automatique (#285, décision de Louis du 17 décembre 2026)** : ni whoosh, ni impact ni poussée sur le mot clé, ni bruitage d'ouverture, ni montée. Le mot clé garde sa couleur dans les sous-titres. L'assembleur applique punch-in, mouvements de caméra et flash sans déplacer aucune coupe ; `validation._LEGACY_SOUND_*` garde l'empreinte des montages déjà validés.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `music` (#94) : catalogue CC0 instrumental (`assets/music/catalog.json`, `MusicTrack` : `vocals` obligatoire, `true` refusé avec avertissement ; `plan.json` > `vocals_verified` requis par `prepare_music.py`), `resolve_music(settings, choix)` (`None` = défaut, `""`/`"none"` = aucune, id ou `"mine"` = `assembler.music_path`; id inconnu → défaut + avertissement), `credit_line`. Choix par vidéo : `AssemblyOptions.music` (`assembly.json`), `video-gen assemble --music`, `PUT /api/runs/{run}/assembly` (champ `music` absent = inchangé), `GET /api/music` et `GET /api/music/{id}/audio` (lecture seule, Range, pas de chemin venant de la requête). Le choix et le fichier font partie de l'empreinte de l'étape `assemble`. Mixage : `-ss start_seconds`, `afade` entrée/sortie, boucle, ducking. Préparation : `scripts/prepare_music.py` (`plan.json`, licence vérifiée à la main).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `pipeline` : orchestrateur d'étapes reprenables (seul ce qui a changé est refait)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `run_state` : `manifest.json`, état de chaque étape d'un run
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `publishing` : `base.py` (légende), `kit.py` (textes, limites, rappels, pages d'envoi, liens), `marks.py` (« Marquer comme publiée »), `cover.py` (couverture 1080×1920). Aucun envoi par API.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `main` : CLI (`run_command` partagé avec le worker)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `config` : réglages (`Settings`) et emplacements : `resource_path()` (fichiers fournis avec le code : prompts, polices, réglages par défaut ; dans l'app, `sys._MEIPASS`) et `data_path()` (dossier de travail : `VIDEO_GEN_DATA`, sinon `VIDEO_GEN_ROOT`, sinon la racine du dépôt). Mode application (`VIDEO_GEN_APP=1`, app gelée ou `--settings-json`) : réglages lus dans un JSON, clés dans l'environnement seulement, jamais de `.env` ni de `settings.yaml`
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `tools` : le seul endroit qui sait où sont `ffmpeg` et `ffprobe` (`FFMPEG_PATH`/`FFPROBE_PATH`, binaires de l'app, à côté de `video-gen`, puis `PATH`)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `run_lock` : verrou `run.lock` (flock non bloquant) pris par chaque commande qui modifie un run
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `events` : événements de progression (étapes, scènes, clips, publication), sans effet sans écouteur
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `review` : liste de validation et coût estimé des clips, en données (CLI et app)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `costs` : coût de chaque appel facturable (`costs.jsonl` du run, ou du dossier de travail hors run) : quantité facturée renvoyée par l'API × grille `pricing` des réglages ; contexte run/étape posé par le pipeline, scène par `costs.scene()` ; estimations avant une action (`estimate_*`)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `validation` : validation manuelle par étape (`STAGES` : script, factcheck, voice, cast, keyframes, clips, assemble, publish). Une validation (`manifest.json` > `validations`) garde l'empreinte de l'étape et celles de ses dépendances (`DEPENDS`) ; `stage_states()` en déduit `locked`, `ready`, `running`, `failed`, `to_validate`, `validated`, `skipped` (étape sans objet : `clips` quand aucune scène n'est animée, #223) ou `stale` sans appel réseau (`stale` : fichiers modifiés, ou règles de cache qui referaient l'étape). `generate`/`resume --until STAGE` s'arrêtent après l'étape (`cast` : personnages seuls) ; `video-gen validate RUN STAGE` valide (verrou `run.lock`) ; `plan_stage()` (planning) estime le coût d'une étape. Le CLI ne garde pas les étapes (agents, tests) ; l'API oui. `validate --force` (#352, `force_stage`) : `Validation.forced` prime sur les règles de reprise et sur les états des scènes tant que les empreintes (étape et `DEPENDS`) sont égales ; `forced_unlock` lève le verrou du Montage pas encore assemblé.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `target_duration` : `RunState.target_duration` (`[min, max]` en secondes, `None` = réglages) ; `run_state.effective_duration(state, settings)` donne la durée d'un run et `run_state.run_settings` / `settings_of_run` des réglages dont `project.target_duration_seconds` et `project.scene_count` (`config.scene_count_for` : `round(min/4)` à `round(max/3)`) suivent cette durée, uniquement pour un run qui a la sienne. Bornes `config.check_duration` : 20-90 s, 40 s d'écart au plus. `generate TOPIC --duration 50-70`, `regenerate RUN script --duration …` (enregistrée avant la réécriture), `POST /api/runs` > `duration`, `RunAction.duration` (script seulement), `RunDetail.target_duration` / `own_duration`. `validate_script(…, duration=…)`, `ScriptGenerator.generate(…, duration=…)`, `editing.check_script`, `build_detail` et `plan_run` utilisent tous cette durée.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `Script.fit` (`DurationFit` : `needed_seconds`, `verdict` ok/too_long/too_short, `reason`) : premier champ du schéma, le modèle juge avant d'écrire ; `RunDetail.fit` ajoute `suggested` (arrondi à 5 s, dans 20-90). `script_models.duration_offset` / `ScriptCheck.duration_off` : script à plus de 15 % hors durée = avertissement fort (la boucle d'essais le refuse déjà). `Theme.estimated_seconds` : estimation de durée de chaque suggestion, dans le même appel Haiku. Le plan de « Réécrire en X s » (`planning._add_duration_impact`) ajoute le nombre de scènes, le coût des images clés et celui des clips au modèle par défaut.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `brief` : `generate TOPIC --brief TEXTE` (aussi le champ « Angle / contexte » de l'app, `POST /api/runs` > `brief`) est enregistré dans `RunState.brief` et repris par `_step_script` à chaque génération ; `ScriptGenerator._user_prompt` l'ajoute comme piste « pas un fait vérifié », les contraintes restant prioritaires (prompt inchangé sans `brief`). Limité à 1000 caractères (`run_state.check_brief`).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `worker` : `video-gen worker` : mêmes commandes, une ligne JSON par événement, événement final `result` ou `error`
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Mise en scène 2D (#178)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
`script_models.Staging` décrit chaque scène avec des listes fermées (sujet, action, cadrage, mot déclencheur, `decor`, `decor_id`, `object`, `target`, `ambience`) ; `Character.size` donne la taille. `staging.py` choisit le plan type avec une table fixe et la règle de variété (jamais plus de 2 fois de suite le même), recalculé et jamais écrit dans le script ; `trigger_instant` et `timing_problems` donnent l'instant du mot déclencheur et les avertissements R16 du panneau Qualité (jamais bloquants). Les contrôles (`staging_problems`) ne s'appliquent que pour `require_motion` : un ancien script sans `staging` se charge sans nouvel avertissement. `decor` est en anglais, sans personnage ni objet manipulé ; la pluie n'est pas proposée à Claude.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Application Mac (`src/video_pipeline/app/`, `frontend/`, `packaging/`)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/server.py` : FastAPI sur `127.0.0.1`, port aléatoire. Jeton aléatoire exigé à chaque requête (URL d'ouverture `/?token=…` → cookie `HttpOnly`, `SameSite=Strict` ; en-tête `X-Video-Gen-Token` pour les scripts), en-tête `Host` limité à `127.0.0.1`/`localhost`, origine étrangère refusée pour toute modification, pas de CORS. Seul `/api/health` est public. Les runs sont désignés par leur nom de dossier ; un fichier n'est servi que s'il est dans son run.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/launcher.py` : serveur uvicorn dans un thread + fenêtre pywebview (`video-gen app`, `--browser`, `--headless`) ; `frozen_main()` est le point d'entrée de l'app empaquetée (sans argument : fenêtre ; sinon commande CLI, dont `worker`).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/keys.py` : clés dans le trousseau macOS (`keyring`, service « Video Generator ») ; jamais renvoyées au front. `app/jobs.py` : commande et environnement d'un sous-processus worker (clés du trousseau uniquement par l'environnement).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/store.py` : `~/Library/Application Support/Video Generator/` (`app.json` : dossier de travail ; `settings.json` : réglages du moteur sans secrets ni dossiers). `VIDEO_GEN_APP_SUPPORT` pour les tests.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `fact_checker.py` : `FactCheckReport.scene_hashes` (empreinte du texte et des affirmations de chaque scène) ; `FactChecker.check(script, previous)` ne revérifie que les scènes modifiées (numéros d'origine envoyés à Claude), garde les verdicts des autres, fusionne et renumérote les sources (sans doublon d'URL), retire l'acceptation de l'utilisateur et n'appelle rien s'il n'y a rien à revérifier ; un rapport sans `scene_hashes` est entièrement refait. `planning` estime le coût au prorata des scènes. `PUT /api/runs/{run}/scenes/{index}/factcheck-fix` (texte + affirmations d'une scène contestée) passe par `apply_patch`/`save_script` sous `run.lock` puis `validation.revalidate_after_edit` (étape `script` seulement, si elle était validée) ; `RunDetail.factcheck` expose `editable_scenes`, `changed_scenes`, `recheck_usd`.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/run_detail.py` : vue agrégée d'un run pour sa page (`GET /api/runs/{run}`) : manifest, script, vérification des faits, minutage, index des images et des clips, liste de validation, coût des clips, légende, `script_check` (règles du format non respectées et durée estimée du script, mêmes règles que `POST …/script/check`, `null` sans script lisible) ; un fichier absent ou illisible donne un état explicite (`missing`, `problems`), jamais une erreur 500. Médias servis depuis le dossier du run seulement, avec `Range` (lecture audio/vidéo) et une version par fichier dans l'URL. `watch_run` : SSE (`/api/runs/{run}/events`, `watchfiles`) pour rafraîchir la page pendant une tâche.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `planning.py` (moteur) : ce qu'une commande referait et son coût, sans rien appeler ni écrire, avec les mêmes règles de cache que les étapes (`KeyframeGenerator.plan`, `ClipGenerator.plan`, clé de la prise de voix). `app/jobs.py` : registre des tâches (un sous-processus worker par tâche, au plus une par run, événements gardés en mémoire, arrêt). `app/editing.py` : corrections simples du script (titre, description, hashtags, texte et plan d'une scène, look d'un personnage ; jamais d'ajout, suppression ou réordonnancement de scènes), écriture atomique, images déposées (PNG/JPEG/WebP, ancienne extension supprimée). API : `POST /api/runs` (nouvelle vidéo), `POST /api/suggest`, `GET /api/runs/{run}/plan` (`?stage=` : coût d'une étape), `POST /api/runs/{run}/jobs` (409 avec le plan tant qu'une action payante n'est pas confirmée), `GET/POST /api/jobs…` (SSE des événements, arrêt), `POST /api/runs/{run}/stages/{stage}/validate` (valide ; avec `continue`, lance l'étape suivante dans un worker ; 409 avec le plan tant qu'elle est payante et non confirmée, **sans rien valider**) et `POST /api/runs/{run}/stages/{stage}/run` (409 si une étape précédente n'est pas validée), `PUT /api/runs/{run}/script`, `PUT /api/runs/{run}/images/{scene|cast}/{nom}`, `DELETE /api/runs/{run}/images/cast/{id}` (redessiner).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Publication assistée, voix, réglages : `app/publication.py` (kit de publication : textes, limites, rappels, couverture, marques ; `GET /api/runs/{run}/publish`, `POST/DELETE /api/runs/{run}/published/{platform}`, `PUT /api/runs/{run}/cover`, `POST /api/clipboard` (pbcopy par l'entrée standard), `POST /api/open-url` (liste blanche), `POST /api/runs/{run}/reveal` (fichiers du run seulement)), voix (`/api/voices`, test confirmé en tâche worker), `app/settings_form.py` (formulaire généré depuis le schéma JSON de `Settings`, libellés français, champs secrets et dossiers exclus).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `app/runs.py`, `app/health.py`, `app/updates.py`, `app/costs_report.py` : liste des runs (avec leur coût), état de l'installation, dernière Release GitHub (mise à jour : voir ci-dessous), page Coûts (mois / budget, par service, par run, par étape, liste filtrable, CSV).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Graphique mensuel (#131) : `costs_report.monthly()` et `GET /api/costs/monthly?year=` (12 mois toujours, par service dans l'ordre de `SERVICE_LABELS`, `years_available`, `target_eur`) ; front `MonthlyCostsChart.tsx` (SVG à la main, aucune dépendance). Le total du mois en cours est égal à `month_eur` du rapport (test).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Soldes (#125) : `balances.py` (moteur : ElevenLabs `GET /v1/user/subscription`, WaveSpeedAI `GET /api/v3/balance` puis `/account/balance` si 404, estimation = solde saisi − coûts du journal depuis la saisie, rapport Admin legacy `/v1/organizations/cost_report` en centimes avec la clé facultative `ANTHROPIC_ADMIN_KEY`) et `app/balances_api.py` (`GET /api/balances`, `PUT /api/balances/{claude|gemini}`, cache 5 min, `Plan.warnings` ajoutés aux 409 par `_needs_confirmation`). Soldes saisis dans `app.json` (`balances`). Lectures gratuites : jamais dans `costs.jsonl`.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `frontend/` : React + TypeScript + Vite, tests Vitest. La page d'un run est un stepper aux étapes fixes (`Stepper`, `RunPage` = le cadre, un composant par étape dans `pages/run/`, état partagé dans `useRun`, une seule étape montée) : le front affiche `RunDetail.stages` et ne calcule jamais « à revalider » ; « Valider » appelle `POST …/stages/{stage}/validate` avec `continue: false` et ne lance rien (#292), « Lancer · X $ » appelle `…/run` (confirmation du coût si 409 + plan) ; l'étape affichée est dans l'adresse (`#/run/<id>/<étape>`) ; un enregistrement sur une étape validée dont une suivante est validée demande confirmation (`beforeSave`). Types de l'API **générés** depuis l'OpenAPI de FastAPI (`npm run gen:openapi && npm run gen:types`) ; la CI échoue s'ils sont périmés. Champs de formulaire (#363) : un seul style dans `styles.css` ; utiliser `Field` (titre, aide, erreur) et `TextArea` (hauteur automatique, 12 lignes au plus). Textes en français.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Mise à jour depuis l'app (#366) : `app/updates.py` (dernière Release, fichier choisi par son nom exact, taille et `digest`), `app/self_update.py` (téléchargement, contrôles de l'app décompressée : identifiant, version, macOS, signature, quarantaine ; conditions ; marqueur de démarrage), `app/swap.sh` (script `/bin/sh` détaché, copié hors de l'app : attend la fin du processus, échange par renommage dans `.video-generator-update/` à côté de l'app, ouvre, revient en arrière sans marqueur en 120 s), `app/update_api.py` (routes ; le front n'envoie ni URL ni chemin). La page chargée appelle `POST /api/update/started`. Journal `update/update.log` dans le dossier de support, joint au rapport de problème de l'app. L'empreinte vient de GitHub : aucune protection contre un compte compromis. Test de bout en bout : `.github/workflows/update-e2e.yml` (`packaging/update_e2e.py`), seul endroit où `VIDEO_GEN_UPDATE_TEST_FEED` remplace GitHub (au moment de la construction).
- `packaging/` : spécification PyInstaller (sans `.env` ni `settings.yaml`), point d'entrée, test de fumée, licences tierces. Workflow `release.yml` sur `macos-15-intel` (#210 : il change lui-même la version avec `scripts/bump_version.py`, commit « Release X.Y.Z » sur `main` après le test de fumée, sans PR ; répétition case décochée). **L'app exige macOS 15** (décision de Louis du 15 décembre 2026, #177) : `LSMinimumSystemVersion` 15.0, et le test de fumée échoue si un binaire embarqué exige un macOS plus récent ; c'est OpenCV 5.1 (moteur 2D) qui l'impose. Le front vise toujours Safari 15 (`frontend/src/compat.test.ts`) : macOS 15 n'est pas officiel sur ce Mac. 8 Go de RAM et pas de GPU utile : aucun modèle d'IA local (pas de paquets PyTorch ni ONNX Runtime pour un Mac Intel récent), et tout graphe FFmpeg qui garde plusieurs plans pleine taille est à mesurer sur ce Mac.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Règles de développement
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Type hints partout
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Docstrings Google style
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Logs structurés (logging)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Gestion d’erreurs explicite + retries
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Configuration via .env + config/settings.yaml (CLI) ou settings.json + variables d'environnement (application) ; jamais de chemin calculé à l'import
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- ffmpeg/ffprobe uniquement via `tools.ffmpeg()` / `tools.ffprobe()`, jamais par leur nom
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Pas de secrets en dur
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Tests manuels avant chaque étape critique
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Extensibilité : chaque module doit pouvoir être remplacé facilement
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Conventions de nommage
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Fichiers : snake_case.py
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Classes : PascalCase
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Fonctions/variables : snake_case
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Constantes : UPPER_SNAKE
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Dossiers de run : `output/{run_id}/` où run_id = timestamp (secondes) + slug ; les fichiers d'un run ont des noms fixes (`run_state.py`), jamais de chemins absolus
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Comment lancer un run
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
```bash
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
# Génération des assets seulement (avec pause)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen generate "Le roi qui a perdu sa couronne à cause d'un sandwich"
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
# Reprise après erreur ou modification de script.json
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen resume output/20261207_142000_roi-sandwich
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
# Une étape à la fois : s'arrêter après l'étape, puis la valider
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen resume output/20261207_142000_roi-sandwich --until voice
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen validate output/20261207_142000_roi-sandwich voice
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
# Clips animés seuls (payant), pour les vérifier
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen animate output/20261207_142000_roi-sandwich
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
# ... ou seulement certaines scènes (les autres restent des images fixes)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen animate output/20261207_142000_roi-sandwich --scene 1 --scene 4
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
# Assemblage après validation (génère les clips manquants)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
video-gen assemble output/20261207_142000_roi-sandwich
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
```
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Points de validation humaine
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Après génération des assets, le pipeline s’arrête et demande de vérifier :
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
1. Qualité et exactitude du script (faits historiques)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
2. Naturel de la voix-off
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
3. Pertinence des visuels
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
4. Timing et lisibilité des sous-titres
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
5. Durée totale (cible 35-50s)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Voir le guide de validation dans README.md.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Ouverture (#191) : la phrase de la scène 1 est affichée en entier dès la première image (`captions.opening_of`, `opening_layout` : 3 lignes au plus, police réduite jusqu'à 70 % via le style ASS `Opening`, mot dit en couleur ; chaque mot a son événement, le premier démarre à 0 s). `quality.opening_warnings` signale une première scène de plus de 4 s, plus de 0,2 s de silence avant le premier mot, une phrase de plus de 3 lignes. Le moteur 2D joue la scène 0 avec l'action déjà en cours (`SceneInputs.opening` ; clé de segment « opening » ajoutée à la scène 0 seule). `AssemblyOptions.opening_sound` (vrai par défaut, hors empreinte tant qu'il l'est) : un impact bref sur le mot déclencheur de la scène 0, gardé en premier sous le plafond, jamais moins de 0,25 s après le premier mot dit. L'option « titre à l'écran » (#115) est retirée : `assembly.json` ancien avec `title: true` est ignoré, l'empreinte d'un Montage déjà validé est conservée (`validation._legacy_title`).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `voice.beat_pauses` (#117, test, désactivé) : `VoiceGenerator.take_text(texts, beats)` compose la prise avec une ligne vide aux changements de `beat` (`compose_take`, `scene_beats`) ; planning, validation et pipeline passent les beats du script. Clé de prise inchangée tant que l'option est coupée.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- `project.pacing` (#116, test) : `regular` (défaut) ou `varied`. En `varied`, `ScriptGenerator._user_prompt` demande des scènes courtes dans la montée de `stakes` et une plus longue avant `payoff` ; `rhythm.pacing_problems` (scripts écrits par Claude seulement) exige que la scène d'avant la chute dépasse d'au moins 2 mots la moyenne des `stakes`. Un clip dure au moins `clips.min_duration` : une scène plus courte coûte autant (l'estimation des clips le compte déjà).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Statistiques (#103) : voir `CLAUDE.md` (`stats/`, `app/stats_api.py`). Routes : `GET /api/stats/connections`, `PUT /api/stats/youtube/client`, `POST /api/stats/youtube/connect`, `DELETE /api/stats/youtube`, `PUT /api/stats/instagram/token`, `DELETE /api/stats/instagram`, `GET /api/runs/{run}/stats` (fichiers), `POST /api/runs/{run}/stats/refresh` (réseau, `force`), `PUT /api/runs/{run}/stats/{platform}/video`, `GET /api/stats/results` (fichiers).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Statistiques YouTube (#147) : `YouTubeStats.live()` (Data API `videos?part=statistics`) + `analytics()` (raisons par mesure, `blocked` pour 403/429) ; `PlatformStats.live`, `live_fetched_at`, `missing` (clés `live_*` pour le direct), `retention_note` ; fenêtre `startDate`/`endDate` en `America/Los_Angeles` (`service._window`), délai 3 jours (`ANALYTICS_DELAY`) ; Instagram : `insights()` renvoie aussi les raisons. Le front n'affiche jamais « indisponible » seul quand une raison existe.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Journal d'expériences (#105) : `manifest.json` > `variants` (écrit à chaque montage) ; `GET /api/stats/results` regroupe les vidéos par variante (`comparisons`), moyennes seulement à partir de 5 vidéos relevées par groupe.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Accroche mesurée (#187) : `stats/engaged.py` calcule `engagedViews / views` d'un même relevé Analytics (jamais avec le compteur `live`, absent sans vues ou si les vues engagées dépassent les vues) et l'incertitude d'échantillon `1,96 × √(p(1−p)/vues)` en points ; l'API l'expose dans `PlatformResult.stayed_percent` / `stayed_margin` (valeur calculée, pas une métrique YouTube) ; `stayed_ratio` est la première métrique comparée de `COMPARED["youtube"]` ; `hook_type` reconnaît un nombre écrit en lettres (pas « un » ni « une ») ; `manifest.json` > `app_version` (information seulement, jamais un groupe). À comparer une fois avec « Stayed to watch » de YouTube Studio sur 3 vidéos : si l'écart est grand ou instable, retirer le ratio du journal.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Correction muette (#302) : `voice/take.json` garde `scene_texts` (entendu) et `accepted` (texte corrigé approuvé) ; la clé de la prise se calcule sur `silent_edits.heard_texts`. Règles dans `silent_edits.py`, application (timeline, sous-titres) dans `silent_voice.py`.
- Relecture orthographique (#303) : `proofreader.py` (Haiku, `proofreading.model`), `proofreading.json` hors empreintes ; les corrections cochées passent par `PUT /script` ; `video-gen proofread RUN`.
- Rapport de bug (#264) : `bug_report.py` (lecture seule, ≤ 30 000 caractères), `redact.py` (clés et chemins masqués sur le texte final), `<run>/tasks.jsonl` (`task_log.py`, 50 dernières tâches, écrit par `JobRegistry.on_end`) ; `video-gen bug-report RUN [--scene N]`.
- Panneau « Qualité » (#120) : `quality.py` rassemble les avertissements des contrôles existants par étape (`RunDetail.quality`) ; chaque avertissement porte sa ligne `R…` du registre. Il n'ajoute aucune règle et ne bloque jamais « Valider ». Depuis #228, `RunDetail.quality` est la seule liste d'alertes de la page, avec un niveau (`watch` / `blocking`) ; les avertissements de lecture portent leur scène ; le front les affiche dans un bouton de l'en-tête (`AlertsButton`) et non plus dans chaque étape.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Scène atteinte (#104) : `stats/reach.py` projette la durée moyenne sur `timeline.json` ; `GET /api/runs/{run}/stats` ajoute `scenes`, `duration`, `reach` (sans `timeline.json` : rien). Un seul appel en plus de #103 : l'essai `audienceWatchRatio` (YouTube).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- États identiques entre l'app et la CLI (#313) : `stage_states` ne lit que `Settings.state_view()` (liste fermée `config.STATE_FIELDS`, sans secret) et le run ; la CLI reprend en priorité le `settings.json` de l'application.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
- Validation par étape (#157) : `validation.MANUAL_START` = `clips` et `assemble`. « Valider » ne lance rien (#292 ; le champ `continue` de l'API reste pour les agents et les tests, sans jamais lancer l'animation ni le montage) ; le montage (gratuit, choix de musique, flashs, sons et titre dans `assembly.json`) démarre depuis `POST /api/runs/{run}/stages/assemble/run`.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Historique des images (#238)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
`visuals/history.py` : `archive(visuals_dir, stem, entry)` déplace l'image (toute extension) dans `visuals/_remplacées/<lieu>.vN.<ext>` et écrit une `Version` (id, fichier relatif, origine, prompt, clé, sha256, date) dans `visuals/history.json` ; `restore()` met l'image actuelle dans l'historique et rend l'entrée d'index `manuel` (un choix de la personne : `KeyframeGenerator._keep` la garde, aucun appel Gemini). Appelé par `KeyframeGenerator._draw` (après un succès seulement), `editing.drop_image`/`delete_image`, `LayerGenerator._draw` (dessins) et la composition de l'image fixe ; `use_composed` enregistre son déplacement avec `history.record`. `RunDetail` : `SceneView.versions` et `CastView.versions` (récentes d'abord) ; route `POST /api/runs/{run}/images/{scene|cast}/{n}/restore` (`run.lock`, gratuit, `redrawn_scenes` pour un personnage). Front : `components/ImageVersions.tsx`. Pas de migration, pas de nettoyage automatique. `usage(visuals_dir, places=None)` (nombre, taille, par lieu : `PlaceUsage.kind/name`) et `clear(visuals_dir, places=None)` (#256) : seule suppression définitive de l'historique, sous `run.lock` ; ne supprime que les fichiers listés qui sont dans `_remplacées/`, jamais une image actuelle, l'index ni un fichier sans entrée (compté dans `unlisted_*`). API : `GET /api/runs/{run}/images/history`, `DELETE …/images/history` et `DELETE …/images/{kind}/{name}/history` (409 avec le texte de confirmation, le nombre et la taille tant que `confirmed` manque ; 409 aussi si une tâche tourne). Front : `HistoryClear.tsx` (la taille et le texte viennent du serveur).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Tableau de scènes (#164)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Front seul : `frontend/src/components/SceneBoard.tsx` (`hasBoard`, `boardStages`, `SceneBoard`, carte par scène) remplace toujours les étapes `keyframes` et `clips` dans le stepper (#372) ; « Scènes » est verrouillée tant que les personnages ne sont pas validés, et le tableau reste consultable si des scènes sont déjà faites ; le front ne calcule rien (statuts, raisons, coûts, plan : tout vient de l'API). Les routes utilisées sont celles de #160 à #162. Il n'y a plus d'« Ancienne vue » (#227) : une vidéo sans tableau affiche un message et reste lisible. Les actions de l'étape sont dans une barre fixe en bas de page (`pages/run/ActionBar.tsx`, `barPlan` : une action principale par étape et par état, les secondaires à gauche, la raison d'un bouton grisé écrite à côté). Depuis #236, `PreviewPlayer.tsx` joue la voix avec les images fixes (étape Voix, « Lire toute la vidéo », « Lire avec les scènes voisines »), horloge = `audio.currentTime`, aucun appel. Depuis #235, une planche (`useRun.sheet`) montre toutes les images fixes avec filtres par état et par personnage (`shot.characters`) ; la barre y propose « Revenir à la scène N » et rien n'y est validé. Depuis #234, une scène se valide en un geste (`POST …/scenes/{index}/validate`, tout ou rien, `next_scene`) et le clavier (← → Espace ⌘ Entrée) ne lance jamais d'action payante. Depuis #233, le tableau montre une scène à la fois : bande de vignettes (état de chaque scène, dessin en cours/en attente), panneau de la scène choisie (Mouvement, Image, Montage), adresse `#/run/<id>/scenes/<n>` (n à partir de 1). Le tableau porte le modèle d'animation par défaut, « Toutes / Aucune / Seulement les scènes sans clip » et « Reprendre les clips en attente ».
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
## Moteur d'animation 2D (#177, 1/5 : socle)
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
`src/video_pipeline/motion2d/` : calques BGRA prémultipliés posés par une matrice 2×3, détourage du fond vert (intérieur opaque), courbes, écriture par l'entrée standard de FFmpeg (nombre d'images imposé, rendus identiques à l'octet près sur une même machine) et rendu de diagnostic (`video-gen motion-check`, aussi dans `video-gen check` et le test de fumée de l'app). Seul ce paquet importe NumPy et OpenCV (paresseusement) ; OpenCV ne lit ni n'écrit jamais une vidéo. `ENGINE_VERSION` (2 depuis #180) entre dans la clé de cache des segments.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
`src/video_pipeline/layers/` (#179) : les dessins en calques. `specs.py` déduit, pour chaque scène avec `staging`, les dessins du plan type (`LayerSpec` : id stable `profile:<perso>:<action>`, `standing:<perso>`, `decor:<decor_id>`…) et les fusionne (un même décor ou un même personnage dans la même pose = un seul dessin) ; `prompts.py` les textes fixes (règle du fond vert) ; `checks.py` les contrôles sans réseau avec leur raison en français (`check_layer`) ; `marks.py` les repères relatifs 0-1 avec confiance (`Marks`, seuil `CONFIDENCE_THRESHOLD` 0,40 ; `merge` garde un repère cliqué) ; `generator.py` `LayerGenerator` (index `visuals/layers/index.json`, clé = prompt + modèle + références, une seule nouvelle demande avec la raison, deuxième refus gardé et jamais repayé seul, dessin déposé par l'utilisateur toujours gagnant, composition de l'image fixe `scene_NN.png` marquée `COMPOSED` pour que `KeyframeGenerator` ne la redessine pas) ; `compose.py` la composition fixe (la vraie table de mise en page est dans #180). Chaque appel payant passe par `costs.record` (étape `visuals`). Limites connues : « décor sans personnage » non vérifiable sans modèle de vision (à valider à l'œil), seuils non éprouvés sur de vrais refus, jambes/vêtement et bras découpés seulement dans #180.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
**Plans (#296, #290)** : Entrée, Présence, Décor vivant et Décor vivant avec personnage (`living_scene` : un dessin `scene:<n>` avec les personnages et leurs références ; zones `person_1`…`person_4` placées à la main dans le fichier de repères, aucun appel payant ; dans une zone l'image est rendue pixel pour pixel ; sans zone, eau, feuillage, oiseaux, fumée et ondulation sous-marine coupés ; contrôle `immobile` non bloquant ; `ENGINE_VERSION` 7). Traversée, Foule et Gros plan vivant sont retirés ; `staging.RETIRED` donne le repli lu à la volée (foule → décor vivant avec personnage, traversée → entrée, gros plan → présence), jamais écrit dans `choices.json` ; les anciens dessins restent dans l'index et sur le disque.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
`motion2d/` rendu (#180) : `table.py` (la table de mise en place : gros plan = sujet à 90 % de la largeur sur un décor agrandi de 42 % et flouté ; plan moyen = personnage debout à 60 % de la hauteur, sol à 88 % ; plan large = 38 %, sol à 84 % ; enfant à 82 % de l'adulte ; foule 16,2 % / 30,6 % de la largeur par personne), `ambience.py` (neige sur 3 profondeurs, fumée, vitres et lampes qui vacillent, poussière dans la lumière : graines fixes), `nature.py` (eau qui bouge, #273), `recipes.py` (les trois plans types : entrée en scène sans rebond, décor vivant, présence), `render.py` (clé de cache, évènements de progression, arrêt propre). Une scène est 2D si tous ses calques sont acceptés et qu'aucun clip n'est choisi pour elle ; pas de Ken Burns sur elle. `assembler.from_segments: false` est refusé quand une scène est 2D. Limites connues : rien n'est vérifié sur les vrais dessins de Louis ni sur son Mac (durée, mémoire) ; pluie ajoutée par #316. **Décor vivant (#217)** : `ambience.warm()` ne garde une zone chaude que si elle est plus claire d'au moins `MIN_LIGHT_CONTRAST` (110) que son pourtour (ciel, falaise et roche éclairée n'ont que +44 à +76, une fenêtre de nuit +200) ; `is_daytime(texte)` (mots entiers, aucun mot de lumière artificielle) coupe le scintillement du décor ; `ENGINE_VERSION` passe à 3. **Plan « geste » retiré (#279)** : plus de recette, de mains ni de décor avec objet ; une scène d'objet est une image fixe (ou un clip). **Objet éclairé (#310)** : `lit.py` (réglages du prototype #280 validés), calque `lit_object` (image entière, repère `light` calculé par `light_marks`, corrigeable). `staging.lit_default`, posé par `ScriptGenerator`, en fait le mode par défaut des seuls nouveaux scripts. `ENGINE_VERSION` passe à 8. **Pluie (#316)** : `ambience.Rain` sur trois profondeurs, force lue dans les mots de `decor` ; `ENGINE_VERSION` passe à 9. **Mer vivante (#273)** : `nature.py`. Un décor dont la description nomme de l'eau (`has_water`, mots entiers : sea, ocean, lake, river, bay, harbour… jamais `seabed` ni `underwater`) bouge : l'eau est repérée dans le dessin (`water_mask` : peinture bleu-vert, puis zones calmes autour, arrêt aux traits d'encre ; ce qui touche le haut de l'image est un ciel et est retiré avant la fermeture ; moins de 2 % de l'image, rien ne bouge), les rangées glissent en vagues (7 px en bas, 1,6 px à l'horizon, bandes plus fines vers l'horizon) et des reflets scintillent (graine fixe). Le masque est érodé : bateau, rive et horizon ne bougent jamais. `Decor.moves` est faux quand rien ne s'anime : `living_set` écrit alors un avertissement. **Décor en plein air (#277)** : `words.py` (`has_word`, mots entiers), `sky.py` (`sky_mask`, `Clouds` : seuls les nuages réellement dessinés dérivent, le soleil et la lune ronds restent fixes, un ciel sans nuage n'en reçoit pas ; `Birds` : quatre silhouettes d'encre dessinées par code, qui suivent la plus longue portion de ciel libre et passent derrière les falaises), `foliage.py` (`foliage_mask` : peinture verte seulement, l'eau est exclue ; le pied de chaque masse reste planté, un buisson ocre au soleil couchant n'est pas repéré), `underwater.py` (mots `underwater`, `seabed`, `reef`, `submerged`… : tout le dessin ondule, avec rais de lumière, particules et bulles ; les effets de surface sont alors coupés). Fonctions pures du temps, graines fixes. `ENGINE_VERSION` passe à 6.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Scènes d'objet (#289) : image fixe par défaut ; un plan choisi à la main s'applique (`recipes`, `resolved_mode` → 2d), tous les plans sont proposés, l'image clé existante n'est pas remplacée, et revenir au choix automatique désinscrit les calques de la scène (fichiers gardés).
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).

- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
Écran et API du moteur 2D (#181) : `scene2d_choices.py` (données pures : `visuals/layers/choices.json`, par scène `mode` 2d/clip/still, `recipe`, `trigger` ; `null` = choix du moteur, aucune trace) ; `LayerGenerator.recipes(script, visuals, override)` applique table → choices.json → override ; `motion2d.render._playable` est faux pour le mode `still`/`clip` (le chemin classique dessine la scène) ; le mode `clip` passe par la sélection des clips (`ClipGenerator.set_selection`), gratuit. `scene_validation` ne change l'empreinte de l'image d'une scène que si elle a un choix (anciens runs inchangés). `app/engine2d_api.py` : vue (`build_view` : mode, plan type + raison + options avec dessins à faire et coût, mots, calques avec `reused_in`/`counted_at`, repères et `to_check`), `PUT …/engine2d` (plan type payant → 409 + plan), repères (`move_mark` : 0–1, `source: click`, jamais recalculé ; `recalculate_marks`), `redraw` (avertissement de réutilisation), `PUT …/layers/image` (calque déposé). Front : `Engine2DPanel.tsx` (+ `MarkBoard` : souris et flèches). Le front affiche, le serveur calcule. **Lancer l'animation 2D (#272)** : `POST …/layers/draw` accepte `then_preview: true` (commande `layers --then-preview`, `Pipeline.layers(then_preview=True)` : dessin → composition → `render_preview` de chaque scène, un seul job sous `run.lock` ; un dessin en échec lève avant l'aperçu ; rien à dessiner = pas de 409). `PUT …/engine2d` avec `recipe` n'enregistre plus que le choix (gratuit, plus de tâche). Événements : `scene` par dessin (`started`/`done`/`failed`, id du dessin) et `progress` avec `phase` `drawing`/`compose`/`preview` ; `Engine2DView.preview_made`. `planning.plan_layers` nomme les scènes d'un dessin partagé (`LayersPlan.used_by`). **Tout dessiner (#216)** : `POST /api/runs/{run}/layers/draw` avec `scenes: null` résout côté serveur les scènes en mode 2D (`_draw_all`, mode `2d` ou aucun mode et une mise en scène) ; `GET …/layers/summary` (gratuit) donne scènes, dessins, coût, impossibles, refusées, bloquées ; le front n'envoie jamais de liste. Disjoncteur `layers.generator.MAX_FINAL_FAILURES = 4` (échecs techniques seulement, #275) ; événements `progress` « dessin k / N » et `layers_report` (`LayersReport.summary()`). **Image déposée (#218)** : `LayerGenerator._compose_pass` enregistre toujours `SceneLayers` quand tous les dessins sont acceptés ; seule une image `GENERATED`/`COMPOSED` au hash enregistré est remplacée (`_still_kept_reason`), sinon elle est gardée et dite une fois (« scène N », raison exacte) ; `use_composed()` + `POST …/scenes/{i}/engine2d/use-composed` (`confirmed` requis, run.lock, ancien fichier dans `visuals/_remplacées/`) ; `Engine2DView.still_kept`. Dessins refusés (#257) : `layers/refusals.py` (journal `visuals/layers/refusals.jsonl`, ajout seul, lecture tolérante ; `report()` par type et par code ; `KeepResult`, `RecheckResult`), `checks.inspect_layer` (verdict + valeurs mesurées ; `check_layer` inchangé ; `Refusal.measures`), un seul appel par dessin (#275) : un dessin refusé reste en place (`refusals` non vide, `LayerEntry.refused` = « à vérifier »), est journalisé, listé dans `LayersReport.flagged` / `RunDetail.layers_review` / `LayersSummary.review` (`app/layers_review.py`) et ne bloque ni le rendu (`_playable`), ni le disjoncteur ; la génération ne lève plus d'erreur pour des refus seuls ; l'ancien dossier `_refusés/` n'est plus écrit. `LayerEntry.origin = "kept"` : `refused` est faux (le contrôle est un avis, `refusals` est gardé), `_decide` renvoie `keep` (jamais redessiné sauf `--redraw`, l'ancien fichier va dans l'historique). `LayerGenerator.keep()` (repères et image composée calculés, avertissements) et `recheck()` (jamais `manual` ni `kept`). API : `PUT /layers/keep`, `POST /layers/recheck`, `GET /layers/refusals`, tous gratuits sans `confirmed` ; CLI `layers --report/--recheck/--keep`. Bords autorisés par type (`checks.EDGES`, #258) : debout `bas` seul. Les mains et les décors avec objet (plan « geste », retiré en #279) ne sont plus vérifiés ni redessinés ; leurs entrées restent lisibles dans les `index.json` des anciens runs.
- Aperçu d'une scène (#288) : montré seulement s'il est à jour (`scene_render.preview_stale`, par dates de fichiers).
