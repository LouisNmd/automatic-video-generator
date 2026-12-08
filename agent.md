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
         [CONFIRMATION] → publishing (YouTube / TikTok brouillon / Instagram)
```

Modules principaux :
- `llm` : client unique pour l'API Claude
- `script_generator` : Claude → script structuré en scènes (`script_models` : schéma, personnages, plans, règles du récit en 5 temps)
- `fact_checker` : vérification des affirmations avec recherche web
- `voice_generator` : ElevenLabs (Eleven v4, script lu en une seule prise puis découpé par scène grâce au minutage des caractères) + fallback edge-tts (une piste par scène)
- `voices` : recherche, ajout et test de voix dans la bibliothèque ElevenLabs
- `timeline` : minutage réel des scènes et des mots
- `visuals/` : `prompts` (prompts d'image construits depuis le script : style, palette, époque, références), `ai_image` (Gemini avec images de référence), `contact_sheet` (planche HTML), `models` (`index.json`), `__init__` (`KeyframeGenerator` : personnages puis images clés, cache, images manuelles)
- `clips` : clients des fournisseurs de MAGI-2 choisis par `clips.provider` (`WaveSpeedClient` : image clé envoyée sur `media/uploads` puis URL en `image` ; `SandClient` : API compatible Ark, `first_frame` en data URL), création jamais renvoyée automatiquement, tâches reprises depuis `clips/index.json` chez le fournisseur qui les a lancées, et `ClipGenerator`
- `captions` : timeline → ASS style meme
- `assembler` : FFmpeg (clips calés sur les scènes ou images fixes en Ken Burns, burn-in, musique)
- `pipeline` : orchestrateur d'étapes reprenables (seul ce qui a changé est refait)
- `run_state` : `manifest.json`, état de chaque étape d'un run
- `publishing` : un module par plateforme + construction de la légende
- `main` : CLI (`run_command` partagé avec le worker)
- `config` : réglages (`Settings`) et emplacements : `resource_path()` (fichiers fournis avec le code : prompts, polices, réglages par défaut ; dans l'app, `sys._MEIPASS`) et `data_path()` (dossier de travail : `VIDEO_GEN_DATA`, sinon `VIDEO_GEN_ROOT`, sinon la racine du dépôt). Mode application (`VIDEO_GEN_APP=1`, app gelée ou `--settings-json`) : réglages lus dans un JSON, clés dans l'environnement seulement, jamais de `.env` ni de `settings.yaml`
- `tools` : le seul endroit qui sait où sont `ffmpeg` et `ffprobe` (`FFMPEG_PATH`/`FFPROBE_PATH`, binaires de l'app, à côté de `video-gen`, puis `PATH`)
- `run_lock` : verrou `run.lock` (flock non bloquant) pris par chaque commande qui modifie un run
- `events` : événements de progression (étapes, scènes, clips, publication), sans effet sans écouteur
- `review` : liste de validation et coût estimé des clips, en données (CLI et app)
- `worker` : `video-gen worker` : mêmes commandes, une ligne JSON par événement, événement final `result` ou `error`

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

# Clips animés seuls (payant), pour les vérifier
video-gen animate output/20261207_142000_roi-sandwich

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
