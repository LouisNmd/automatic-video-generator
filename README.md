# Automatic Video Generator — Faits Historiques Insolites

Pipeline semi-automatique Python pour créer des vidéos courtes faceless (TikTok / Shorts / Reels) en français.

Niche : anecdotes et faits historiques surprenants.  
Style : voix-off masculine naturelle + sous-titres kinetic meme (gros texte, mot par mot, surlignage).

## Fonctionnalités

- Génération de script structuré en scènes via LLM
- Voix-off ElevenLabs (avec fallback edge-tts gratuit)
- Visuels stock Pexels (+ possibilité images IA)
- Sous-titres ASS style meme générés via faster-whisper
- Assemblage FFmpeg (Ken Burns, burn-in sous-titres, musique de fond)
- Pause de validation humaine obligatoire
- Configuration complète via .env + YAML

## Prérequis

- Python 3.10+
- FFmpeg installé et dans le PATH
- Clés API (voir .env.example)

```bash
# Installation FFmpeg (exemples)
# Ubuntu/Debian
sudo apt update && sudo apt install ffmpeg

# macOS
brew install ffmpeg

# Windows : télécharger depuis https://ffmpeg.org et ajouter au PATH
```

### Dépendances système pour faster-whisper (sous-titres)

`faster-whisper` dépend de PyAV (`av`). Sur certaines plateformes il faut les outils de compilation :

```bash
# Ubuntu / Debian
sudo apt update && sudo apt install -y pkg-config libavformat-dev libavcodec-dev libavdevice-dev libavutil-dev libswscale-dev libswresample-dev libavfilter-dev

# macOS
brew install pkg-config ffmpeg

# Windows
# Installer FFmpeg + Visual Studio Build Tools, ou utiliser une version d'av avec wheel binaire.
```

Si l'installation de `av` échoue encore, forcez une version avec wheel :

```bash
pip install "av>=11,<15"
```

## Installation

```bash
git clone https://github.com/LouisNmd/automatic-video-generator.git
cd automatic-video-generator

python -m venv .venv
source .venv/bin/activate  # ou .venv\Scripts\activate sur Windows

pip install -r requirements.txt
cp .env.example .env
# Éditez .env avec vos clés
```

## Configuration

Copiez `.env.example` vers `.env` et remplissez :

| Variable | Description | Obligatoire |
|----------|-------------|-------------|
| `LLM_PROVIDER` | openai / groq / gemini / anthropic | Oui |
| `LLM_API_KEY` | Clé API du provider | Oui |
| `ELEVENLABS_API_KEY` | Clé ElevenLabs | Non (fallback edge-tts) |
| `PEXELS_API_KEY` | Clé Pexels | Oui |
| `VOICE_ID` | ID voix ElevenLabs | Non |

Voir aussi `config/settings.yaml` pour les paramètres avancés.

### Limites ElevenLabs (free/low tier)

- Free tier : ~10 000 caractères/mois
- Une vidéo de 50s ≈ 700-900 caractères
- → Environ 10-14 vidéos/mois en free
- Recommandation : utiliser edge-tts pour le développement et les tests, ElevenLabs seulement pour la production finale.

## Usage

### Suggestion de thèmes

```bash
python -m src.video_pipeline.main suggest
python -m src.video_pipeline.main suggest -n 15 -s "rois et reines"
python -m src.video_pipeline.main suggest --json
```

### 1. Générer les assets (avec pause)

```bash
python -m src.video_pipeline.main generate "Sujet du fait insolite"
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
python -m src.video_pipeline.main assemble output/20261207_1420_exemple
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
LOG_LEVEL=DEBUG python -m src.video_pipeline.main generate "test"
```

## Licence

MIT
