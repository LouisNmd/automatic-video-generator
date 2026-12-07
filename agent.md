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
Sujet → ScriptGenerator → Script JSON (scènes)
                ↓
         VoiceGenerator → Audio par scène + timeline.json (mots minutés)
                ↓
         VisualsFetcher → Images/vidéos Pexels
                ↓
         CaptionsGenerator → Fichier ASS kinetic (depuis la timeline)
                ↓
         [PAUSE VALIDATION HUMAINE]
                ↓
         Assembler (FFmpeg) → MP4 final
```

Modules principaux :
- `llm` : client unique pour l'API Claude
- `script_generator` : Claude → script structuré en scènes
- `voice_generator` : ElevenLabs + fallback edge-tts, une piste par scène
- `timeline` : minutage réel des scènes et des mots
- `visuals` : recherche et téléchargement Pexels
- `captions` : timeline → ASS style meme
- `assembler` : FFmpeg (Ken Burns, burn-in, musique)
- `pipeline` : orchestrateur avec points de pause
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
- Dossiers de run : `output/{run_id}/` où run_id = timestamp + slug

## Comment lancer un run

```bash
# Génération des assets seulement (avec pause)
video-gen generate "Le roi qui a perdu sa couronne à cause d'un sandwich"

# Assemblage après validation
video-gen assemble output/20261207_1420_roi_sandwich
```

## Points de validation humaine

Après génération des assets, le pipeline s’arrête et demande de vérifier :
1. Qualité et exactitude du script (faits historiques)
2. Naturel de la voix-off
3. Pertinence des visuels
4. Timing et lisibilité des sous-titres
5. Durée totale (cible 45-60s)

Voir le guide de validation dans README.md.
