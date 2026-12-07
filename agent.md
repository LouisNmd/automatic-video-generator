# Pipeline de génération semi-automatique de vidéos faceless

## Rôle du projet

Ce projet est un pipeline Python modulaire pour générer des vidéos courtes faceless (TikTok / YouTube Shorts / Reels) sur le thème des faits historiques insolites et anecdotes surprenantes, en français.

Objectifs :
- Génération automatique des assets (script structuré, voix-off, visuels, sous-titres)
- Pause pour validation humaine
- Assemblage final via FFmpeg
- Budget minimal (priorité free tiers / open source)
- Code robuste, extensible et production-ready

## Architecture globale

```
Sujet → ScriptGenerator → Script JSON (scènes + affirmations)
                ↓
         FactChecker (Claude + recherche web) → factcheck.md
                ↓   (arrêt si affirmation fausse)
         VoiceGenerator → Audio par scène + timeline.json (mots minutés)
                ↓
         VisualsFetcher → Images Wikimedia Commons / Pixabay + credits.txt
                ↓
         CaptionsGenerator → Fichier ASS kinetic (depuis la timeline)
                ↓
         [PAUSE VALIDATION HUMAINE]
                ↓
         Assembler (FFmpeg) → MP4 final
                ↓
         [CONFIRMATION] → publishing (YouTube / TikTok brouillon / Instagram)
```

Modules principaux :
- `llm` : client unique pour l'API Claude
- `script_generator` : Claude → script structuré en scènes (`script_models` : schéma + règles)
- `fact_checker` : vérification des affirmations avec recherche web
- `voice_generator` : ElevenLabs + fallback edge-tts, une piste par scène
- `timeline` : minutage réel des scènes et des mots
- `visuals` : recherche et téléchargement (Commons puis Pixabay, repli, dédoublonnage, crédits)
- `captions` : timeline → ASS style meme
- `assembler` : FFmpeg (Ken Burns, burn-in, musique)
- `pipeline` : orchestrateur d'étapes reprenables (seul ce qui a changé est refait)
- `run_state` : `manifest.json`, état de chaque étape d'un run
- `publishing` : un module par plateforme + construction de la légende
- `main` : CLI

## Règles de développement

- Type hints partout
- Docstrings Google style
- Logs structurés (logging)
- Gestion d’erreurs explicite + retries
- Configuration uniquement via .env + config.yaml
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

# Assemblage après validation
video-gen assemble output/20261207_142000_roi-sandwich
```

## Points de validation humaine

Après génération des assets, le pipeline s’arrête et demande de vérifier :
1. Qualité et exactitude du script (faits historiques)
2. Naturel de la voix-off
3. Pertinence des visuels
4. Timing et lisibilité des sous-titres
5. Durée totale (cible 45-60s)

Voir le guide de validation dans README.md.
