# Automatic Video Generator — Faits Historiques Insolites

Pipeline semi-automatique Python pour créer des vidéos courtes faceless (TikTok / Shorts / Reels) en français.

Niche : anecdotes et faits historiques surprenants.  
Style : voix-off masculine naturelle + sous-titres kinetic meme (gros texte, mot par mot, surlignage).

## Fonctionnalités

- Génération de script structuré en scènes via Claude (sortie JSON garantie par schéma, longueur et nombre de scènes contrôlés)
- Vérification des faits par Claude avec recherche web, avant de dépenser des crédits de voix
- Voix-off ElevenLabs (avec fallback edge-tts gratuit), générée scène par scène avec le minutage de chaque mot
- Visuels : images d'archive libres (Wikimedia Commons) pour les personnes, lieux et documents réels, photos Pixabay pour l'illustration, avec repli automatique ; les images paysage sont affichées en entier sur fond flou
- Sous-titres ASS kinetic (groupes de 2-3 mots, mot prononcé surligné) synchronisés sur le minutage du TTS, sans transcription
- Assemblage FFmpeg : chaque image reste affichée exactement le temps de sa scène, effet Ken Burns, sous-titres incrustés, musique de fond
- Pause de validation humaine obligatoire
- Publication YouTube Shorts / TikTok / Instagram Reels après confirmation explicite
- Configuration complète via .env + YAML

## Prérequis

- Python 3.10+
- FFmpeg (avec libass) installé et dans le PATH — sur macOS : `brew install ffmpeg`
- Mac Intel : rien à faire, la version de `cryptography` est bloquée à 48.x (la dernière livrée précompilée pour Intel). Sur un Mac Apple Silicon, vérifiez que Python tourne en natif : `python3 -c "import platform; print(platform.machine())"` doit afficher `arm64`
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
| `PIXABAY_API_KEY` | Clé Pixabay gratuite ([docs](https://pixabay.com/api/docs/), visible une fois connecté) | Recommandé (sans clé : Commons uniquement) |
| `LOG_LEVEL` | `DEBUG`, `INFO`… | Non |

Les modèles Claude se règlent dans `config/settings.yaml` (`llm.model` pour les scripts, `llm.suggest_model` pour les suggestions de thèmes).

Si ElevenLabs échoue, le pipeline bascule sur edge-tts avec un avertissement, et `timeline.json` ainsi que `video-gen status` indiquent le moteur réellement utilisé.

### Coût indicatif

- Claude : script + suggestions, quelques centimes par vidéo.
- Vérification des faits : jusqu'à 8 recherches web (10 $ / 1 000 recherches) + les tokens des pages lues, soit environ 0,10-0,20 $ par vidéo. Désactivable (`factcheck.enabled: false`).
- ElevenLabs : une vidéo de 50 s ≈ 700-900 caractères. L'offre gratuite (~10 000 caractères/mois) suffit pour ~10 vidéos ; au-delà, l'offre Starter.

### Sources des images

Pour chaque scène, le script fournit `archive_query` (image d'archive précise, vide si inutile) et `visual_query` (illustration). Ordre d'essai : Wikimedia Commons avec `archive_query`, puis Pixabay avec `visual_query`, puis Pixabay avec une requête raccourcie, puis Commons avec `visual_query`. Seules les images libres (domaine public, CC0, CC BY, CC BY-SA) de Commons sont retenues, et une même image n'est jamais utilisée deux fois.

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

### 4. Publier

```bash
video-gen publish output/<run>                     # plateformes de publish.platforms
video-gen publish output/<run> -p tiktok -p instagram
```

La commande affiche la vidéo, le titre et la légende (description + hashtags + crédits des images CC BY/BY-SA) et demande une confirmation explicite (`--yes` pour l'éviter). Une plateforme déjà publiée pour ce run est ignorée (`--force` pour republier) ; l'échec d'une plateforme n'empêche pas les autres. Les résultats sont visibles avec `video-gen status`.

## Publication : mise en place (une fois)

Les API de publication sont gratuites, mais chaque plateforme impose des démarches. **Points importants avant de commencer :**

- **YouTube verrouille en privé, définitivement et sans appel, toute vidéo envoyée par un projet API qui n'a pas passé l'audit de conformité YouTube.** Tant que l'audit n'est pas accordé, `publish.youtube.privacy` reste `private` et il vaut mieux retirer `youtube` de `publish.platforms` pour publier sur YouTube à la main (app ou YouTube Studio).
- **TikTok** : la vidéo arrive en **brouillon** dans la boîte de réception TikTok ; vous finalisez la publication dans l'app (son, couverture, mention « contenu généré par IA »). Ce mode évite l'audit « Direct Post », sans lequel les posts seraient privés.
- **Instagram** : il faut un compte professionnel (Créateur ou Entreprise) **relié à une Page Facebook**.

### YouTube

1. [Google Cloud Console](https://console.cloud.google.com/) : créez un projet et activez **YouTube Data API v3**.
2. Écran de consentement OAuth : type « Externe », ajoutez votre compte Google comme utilisateur test.
3. Identifiants → Créer un ID client OAuth → **Application de bureau**. Téléchargez le JSON dans `secrets/youtube_client_secret.json`.
4. `video-gen auth youtube` (ouvre le navigateur). En mode « test », Google fait expirer l'autorisation après 7 jours : relancez la commande si l'envoi échoue pour cette raison.
5. Pour publier en public par l'API : remplissez le [formulaire d'audit YouTube API](https://support.google.com/youtube/contact/yt_api_form), puis passez `privacy` à `public` une fois l'audit accordé.

### TikTok

1. [TikTok for Developers](https://developers.tiktok.com/) : créez une app, ajoutez **Login Kit** (plateforme Desktop, URI de redirection `http://localhost:3455/callback/`) et **Content Posting API** ; scopes `user.info.basic` et `video.upload`.
2. Faites valider l'app par TikTok, ou testez d'abord en **Sandbox** en ajoutant votre compte comme utilisateur cible.
3. Copiez la clé et le secret dans `.env` (`TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`), puis `video-gen auth tiktok`. Le jeton est rafraîchi automatiquement.

### Instagram

1. Passez le compte en compte professionnel et reliez-le à une Page Facebook.
2. [Meta for Developers](https://developers.facebook.com/) : créez une app de type Business avec le produit Instagram (connexion Facebook Login for Business) et les autorisations `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`. Pour votre propre compte, l'examen de l'app (App Review) n'est pas nécessaire.
3. Avec l'Explorateur de l'API Graph, générez un jeton, échangez-le contre un jeton longue durée (60 jours), et récupérez l'ID du compte Instagram (`/me/accounts?fields=instagram_business_account`).
4. Renseignez `INSTAGRAM_USER_ID` et `INSTAGRAM_ACCESS_TOKEN` dans `.env`. Pensez à renouveler le jeton avant 60 jours.

Les jetons sont stockés dans `secrets/` (ignoré par git).

## Guide de validation humaine

Avant de lancer l’assemblage, vérifiez :

1. **Script** (`script.json`)
   - Faits historiquement corrects (relire `factcheck.md`, surtout les points douteux)
   - Hook fort dans les 3 premières secondes
   - Langage naturel et engageant
   - Durée estimée 35-50s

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
   - Cible 35-50 secondes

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
