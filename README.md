# Automatic Video Generator — Faits Historiques Insolites

Pipeline semi-automatique Python pour créer des vidéos courtes faceless (TikTok / Shorts / Reels) en français.

Niche : anecdotes et faits historiques surprenants.  
Style : voix-off masculine naturelle + sous-titres kinetic meme (gros texte, mot par mot, surlignage).

## Fonctionnalités

- Génération de script structuré en scènes via Claude (sortie JSON garantie par schéma, longueur et nombre de scènes contrôlés)
- Vérification des faits par Claude avec recherche web, avant de dépenser des crédits de voix
- Voix-off ElevenLabs (avec fallback edge-tts gratuit), générée scène par scène avec le minutage de chaque mot
- Visuels : images d'archive libres (Wikimedia Commons) pour les personnes, lieux et documents réels, photos Pexels pour l'illustration, avec repli automatique ; les images paysage sont affichées en entier sur fond flou
- Sous-titres ASS kinetic (groupes de 2-3 mots, mot prononcé surligné) synchronisés sur le minutage du TTS, sans transcription
- Assemblage FFmpeg : chaque image reste affichée exactement le temps de sa scène, effet Ken Burns, sous-titres incrustés, musique de fond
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

Si ElevenLabs échoue, le pipeline bascule sur edge-tts avec un avertissement, et `timeline.json` ainsi que `video-gen status` indiquent le moteur réellement utilisé.

### Coût indicatif

- Claude : script + suggestions, quelques centimes par vidéo.
- Vérification des faits : jusqu'à 8 recherches web (10 $ / 1 000 recherches) + les tokens des pages lues, soit environ 0,10-0,20 $ par vidéo. Désactivable (`factcheck.enabled: false`).
- ElevenLabs : une vidéo de 50 s ≈ 700-900 caractères. L'offre gratuite (~10 000 caractères/mois) suffit pour ~10 vidéos ; au-delà, l'offre Starter.

### Sources des images

Pour chaque scène, le script fournit `archive_query` (image d'archive précise, vide si inutile) et `visual_query` (illustration). Ordre d'essai : Wikimedia Commons avec `archive_query`, puis Pexels avec `visual_query`, puis Pexels avec une requête raccourcie, puis Commons avec `visual_query`. Seules les images libres (domaine public, CC0, CC BY, CC BY-SA) de Commons sont retenues, et une même image n'est jamais utilisée deux fois.

Les images d'archive sont souvent en paysage : en mode `visuals.fit: auto`, elles sont montrées en entier sur une copie floutée d'elles-mêmes au lieu d'être recadrées.

### Police et musique

- La police Montserrat ExtraBold (licence OFL) est fournie dans `assets/fonts/` et chargée directement par FFmpeg : pas besoin de l'installer sur le Mac. Pour en changer, déposez le fichier .ttf dans ce dossier et modifiez `captions.font`.
- Musique de fond optionnelle : déposez un fichier `assets/music/background.mp3` (bouclé si trop court).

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

Le pipeline crée un dossier `output/{date}_{heure}_{sujet}/` contenant :
- `manifest.json` (état de chaque étape)
- `script.json` (avec, par scène, les affirmations factuelles à vérifier, plus la description et les hashtags de publication)
- `factcheck.md` / `factcheck.json` (verdict et sources pour chaque affirmation)
- `voice.mp3` (et `voice/scene_XX.mp3`, une piste par scène)
- `timeline.json` (début, durée et mots minutés de chaque scène)
- `visuals/` (une image par scène + `index.json` : source, auteur, licence)
- `credits.txt` (crédits des images, à reprendre dans la description pour les licences CC BY / CC BY-SA)
- `captions.ass`

Puis il s’arrête pour validation.

### 2. Validation et corrections

**Vérification des faits.** Juste après le script, chaque affirmation est vérifiée sur le web et classée *confirmé*, *douteux*, *faux* ou *non vérifié* (détails et sources dans `factcheck.md`). Si une affirmation est jugée fausse, le pipeline s'arrête **avant** la voix : corrigez `script.json` puis `video-gen resume`, ou, si vous maintenez le texte, `video-gen resume output/<run> --accept-factcheck`. La vérification n'est relancée que si le texte ou les affirmations changent.

Consultez le guide ci-dessous. Pour corriger :

- **Modifier le texte ou la requête visuelle d'une scène** : éditez `script.json`. Au prochain `resume` ou `assemble`, seules les scènes modifiées sont refaites (voix ElevenLabs comprise : les scènes inchangées ne consomment pas de caractères).
- **Remplacer une image** : déposez votre fichier sous `visuals/scene_03.jpg` (ou `.png`). Il est conservé tel quel.
- **Forcer une régénération** :

```bash
video-gen regenerate output/<run> visuals --scene 3   # autre photo pour la scène 3
video-gen regenerate output/<run> voice --scene 0 --scene 4
video-gen regenerate output/<run> script              # nouveau script complet
video-gen regenerate output/<run> factcheck           # relancer la vérification
```

- **Après une erreur** (quota, réseau…) : corrigez puis `video-gen resume output/<run>`. Ce qui a déjà réussi est réutilisé.
- **Voir l'état d'un run** : `video-gen status output/<run>`.

### 3. Assembler la vidéo finale

```bash
video-gen assemble output/<run>
```

`assemble` applique d'abord les modifications en attente, puis génère `final.mp4` dans le même dossier.

## Guide de validation humaine

Avant de lancer l’assemblage, vérifiez :

1. **Script** (`script.json`)
   - Faits historiquement corrects (relire `factcheck.md`, surtout les points douteux)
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
   - Crédits des images CC BY / CC BY-SA repris dans la description (`credits.txt`)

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

# Vérifications (aussi lancées par la CI GitHub Actions sur chaque PR)
ruff check . && ruff format --check .
mypy
pytest
```

## Licence

MIT
