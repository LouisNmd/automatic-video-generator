# Automatic Video Generator — Faits Historiques Insolites

Pipeline semi-automatique Python pour créer des vidéos courtes faceless (TikTok / Shorts / Reels) en français.

Niche : anecdotes et faits historiques surprenants.  
Style : voix-off masculine naturelle + sous-titres kinetic meme (gros texte, mot par mot, surlignage).

## Fonctionnalités

- Génération de script structuré en scènes via Claude
- Voix-off ElevenLabs (avec fallback edge-tts gratuit)
- Visuels stock Pexels (+ possibilité images IA)
- Sous-titres ASS style meme générés via faster-whisper
- Assemblage FFmpeg (Ken Burns, burn-in sous-titres, musique de fond)
- Pause de validation humaine obligatoire
- Configuration complète via .env + YAML

## Prérequis

- Python 3.10+
- FFmpeg (avec libass) installé et dans le PATH — sur macOS : `brew install ffmpeg`
- Clés API (voir .env.example)

```bash
# Installation FFmpeg (exemples)
# Ubuntu/Debian
sudo apt update && sudo apt install ffmpeg

# macOS
brew install ffmpeg

# Windows : télécharger depuis https://ffmpeg.org et ajouter au PATH
```

### Sous-titres Whisper (optionnel)

La transcription Whisper est optionnelle (`pip install -e ".[whisper]"`). Elle dépend de PyAV ; sur macOS : `brew install pkg-config ffmpeg`. Sans elle, des sous-titres minutés à partir du script sont générés.

## Installation

```bash
git clone https://github.com/LouisNmd/automatic-video-generator.git
cd automatic-video-generator

python3 -m venv .venv
source .venv/bin/activate

pip install -e ".[dev]"
cp .env.example .env
# Éditez .env avec vos clés
```

La commande `video-gen` est alors disponible dans le venv (équivalent : `python -m video_pipeline.main`).

## Configuration

Copiez `.env.example` vers `.env` et remplissez :

| Variable | Description | Obligatoire |
|----------|-------------|-------------|
| `ANTHROPIC_API_KEY` | Clé API Claude ([console](https://platform.claude.com/settings/keys)) | Oui |
| `ELEVENLABS_API_KEY` | Clé ElevenLabs | Oui si `USE_ELEVENLABS=true` (sinon repli edge-tts) |
| `ELEVENLABS_VOICE_ID` | ID voix ElevenLabs | Non |
| `USE_ELEVENLABS` | `true` (défaut) ou `false` pour n'utiliser qu'edge-tts | Non |
| `PEXELS_API_KEY` | Clé Pexels | Oui |
| `LOG_LEVEL` | `DEBUG`, `INFO`… | Non |

Les modèles Claude se règlent dans `config/settings.yaml` (`llm.model` pour les scripts, `llm.suggest_model` pour les suggestions de thèmes).

Si ElevenLabs échoue, le pipeline bascule sur edge-tts avec un avertissement, et `metadata.json` indique le moteur réellement utilisé (`voice_engine`).

### Coût indicatif

- Claude : quelques centimes par vidéo (script + suggestions).
- ElevenLabs : une vidéo de 50 s ≈ 700-900 caractères. L'offre gratuite (~10 000 caractères/mois) suffit pour ~10 vidéos ; au-delà, l'offre Starter.

## Usage

### Suggestion de thèmes

```bash
video-gen suggest
video-gen suggest -n 15 -s "rois et reines"
video-gen suggest --json
```

### 1. Générer les assets (avec pause)

```bash
video-gen generate "Sujet du fait insolite"
```

Le pipeline crée un dossier `output/{run_id}/` contenant :
- `script.json`
- `voice.mp3`
- `visuals/`
- `captions.ass`
- `metadata.json`

Puis il s’arrête pour validation.

### 2. Validation humaine

Consultez le guide ci-dessous et modifiez les fichiers si nécessaire.

### 3. Assembler la vidéo finale

```bash
video-gen assemble output/20261207_1420_exemple
```

La vidéo finale est générée dans le même dossier : `final.mp4`.

## Guide de validation humaine

Avant de lancer l’assemblage, vérifiez :

1. **Script** (`script.json`)
   - Faits historiquement corrects
   - Hook fort dans les 3 premières secondes
   - Langage naturel et engageant
   - Durée estimée 45-60s

2. **Voix** (`voice.mp3`)
   - Prononciation correcte
   - Rythme et pauses naturelles
   - Pas de coupures bizarres

3. **Visuels** (`visuals/`)
   - Pertinence par rapport aux scènes
   - Qualité et orientation verticale préférable
   - Pas de watermarks visibles

4. **Sous-titres** (`captions.ass`)
   - Synchronisation correcte
   - Texte lisible (gros, contraste)
   - Style kinetic meme respecté

5. **Durée totale**
   - Cible 45-60 secondes

## Structure du projet

Voir `agent.md` pour l’architecture détaillée.

## Variables d’environnement

Voir `.env.example`.

## Développement

```bash
# Lancer avec logs détaillés
LOG_LEVEL=DEBUG video-gen generate "test"

# Tests
pytest
```

## Licence

MIT
