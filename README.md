# Automatic Video Generator — Faits Historiques Insolites

Pipeline semi-automatique Python pour créer des vidéos courtes faceless (TikTok / Shorts / Reels) en français.

Niche : anecdotes et faits historiques surprenants.  
Style : voix-off masculine naturelle + sous-titres kinetic meme (gros texte, mot par mot, surlignage).

## Fonctionnalités

- Génération de script structuré en scènes via Claude (sortie JSON garantie par schéma, longueur et nombre de scènes contrôlés)
- Vérification des faits par Claude avec recherche web, avant de dépenser des crédits de voix
- Voix-off ElevenLabs Eleven v4, avec une voix française native choisie dans la bibliothèque ElevenLabs (`video-gen voices`). Le script entier est lu d'une seule prise, avec une intonation continue, et le minutage de chaque mot sert aux sous-titres. Repli gratuit sur edge-tts
- Visuels : images d'archive libres (Wikipédia, Wikimedia Commons, Library of Congress, Europeana, le Met, le Smithsonian) choisies par Claude, qui regarde chaque image et vérifie qu'elle montre ce que dit la voix ; repli sur l'image recadrée d'une scène voisine, puis sur une image IA signalée comme telle ; planche contact HTML pour valider ou changer une image en une commande
- Sous-titres ASS kinetic (groupes de 2-3 mots, mot prononcé surligné) synchronisés sur le minutage du TTS, sans transcription
- Assemblage FFmpeg : chaque image reste affichée exactement le temps de sa scène, effet Ken Burns, sous-titres incrustés, musique de fond
- Pause de validation humaine obligatoire
- Publication YouTube Shorts / TikTok / Instagram Reels après confirmation explicite
- Configuration complète via .env + YAML

## Prérequis

- Python 3.10+
- FFmpeg (avec libass) installé et dans le PATH — sur macOS : `brew install ffmpeg` (installez d'abord [Homebrew](https://brew.sh) si besoin). `ffmpeg` et `ffprobe` sont tous deux nécessaires ; `video-gen check` vérifie leur présence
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

Copiez `.env.example` vers `.env`, remplissez-le, puis vérifiez avec `video-gen check` (fichier lu, clés trouvées, fautes de frappe) :

| Variable | Description | Obligatoire |
|----------|-------------|-------------|
| `ANTHROPIC_API_KEY` | Clé API Claude ([console](https://platform.claude.com/settings/keys)) | Oui |
| `ELEVENLABS_API_KEY` | Clé ElevenLabs | Oui si `USE_ELEVENLABS=true` (sinon repli edge-tts) |
| `ELEVENLABS_VOICE_ID` | ID de la voix ElevenLabs, à choisir avec `video-gen voices` (défaut : « Adam », voix américaine) | Recommandé |
| `USE_ELEVENLABS` | `true` (défaut) ou `false` pour n'utiliser qu'edge-tts | Non |
| `EUROPEANA_API_KEY` | Clé Europeana gratuite ([demande](https://www.europeana.eu/fr/apis)) | Non (sans clé : Europeana ignoré) |
| `SMITHSONIAN_API_KEY` | Clé api.data.gov gratuite et immédiate ([inscription](https://api.data.gov/signup/)) | Non (sans clé : Smithsonian ignoré) |
| `GEMINI_API_KEY` | Clé Google AI Studio ([clés](https://aistudio.google.com/apikey)), facturée à l'image | Non (sans clé : pas d'image IA) |
| `LOG_LEVEL` | `DEBUG`, `INFO`… | Non |

Les modèles Claude se règlent dans `config/settings.yaml` (`llm.model` pour les scripts, `llm.suggest_model` pour les suggestions de thèmes).

Si ElevenLabs échoue, le pipeline bascule sur edge-tts avec un avertissement, et `timeline.json` ainsi que `video-gen status` indiquent le moteur réellement utilisé.

### Une voix naturelle

Trois réglages font la différence entre une voix « IA » et une voix de conteur :

1. **Une voix française native.** La voix par défaut, `pNInz6obpgDQGcFmaJgB` (« Adam »), est une voix américaine : son français sonne plat. Cherchez une voix dans la bibliothèque ElevenLabs :

   ```bash
   video-gen voices                       # voix masculines françaises les plus utilisées, avec un lien d'écoute
   video-gen voices --search documentaire # filtrer par mot-clé (narration, grave, conteur…)
   video-gen voices --add OWNER_ID VOICE_ID   # ajouter celle qui vous plaît à votre compte
   video-gen voices --test VOICE_ID       # l'écouter sur un extrait, avec vos réglages (~200 caractères)
   ```

   Mettez ensuite son ID dans `ELEVENLABS_VOICE_ID`. Certaines voix de la bibliothèque sont réservées aux offres payantes ; la liste l'indique.
2. **Le modèle `eleven_v4`** (`voice.elevenlabs_model`), le plus expressif d'ElevenLabs. Il lit le français avec `voice.language: fr` et suit une direction d'interprétation (`voice.direction`, une balise comme `[Captivating storyteller…]`, jamais lue à voix haute). `voice.stability` à 0,4 laisse plus de variations : montez-la si la voix devient instable, baissez-la si elle reste plate.
3. **Une seule prise.** Le script est envoyé en une fois, l'intonation s'enchaîne d'une phrase à l'autre ; le découpage en scènes se fait ensuite sur le minutage. Modifier une scène refait donc toute la prise (~800 caractères).

Eleven v4 n'a pas de réglage de vitesse : `voice.speed` (ex. 1.05) est alors appliqué par ffmpeg sans changer la hauteur de la voix. Pour revenir à l'ancien modèle : `elevenlabs_model: "eleven_multilingual_v2"` (la direction est alors ignorée).

### Coût indicatif

- Claude : script + suggestions, quelques centimes par vidéo.
- Vérification des faits : jusqu'à 8 recherches web (10 $ / 1 000 recherches) + les tokens des pages lues, soit environ 0,10-0,20 $ par vidéo. Désactivable (`factcheck.enabled: false`).
- Choix des images : Claude Haiku regarde ~10 vignettes par scène, quelques centimes par vidéo. Désactivable (`visuals.judge: false`), au prix d'images moins pertinentes.
- Images IA (dernier recours seulement) : ~0,07 $ l'image avec `gemini-3.1-flash-image`. Sans `GEMINI_API_KEY`, aucune n'est générée.
- ElevenLabs : Eleven v4 est facturé 0,08 $ / 1 000 caractères via l'API (tarif de base). Une vidéo de 50 s ≈ 700-900 caractères. Avec un abonnement, le nombre de crédits consommés par caractère en v4 dépend de l'offre : vérifiez-le sur votre page de tarifs ElevenLabs.

### Images : des archives qui montrent ce que dit la voix

Pour chaque scène, le script contient un plan visuel (`visual`) : la description de l'image idéale, les articles Wikipédia des personnes, lieux et événements montrés (`entities`), des requêtes d'archives (`queries`) et l'époque (`era`). Le pipeline :

1. cherche dans toutes les sources à la fois : images des articles Wikipédia concernés (les plus fiables), Wikimedia Commons, Library of Congress, Europeana, le Met et le Smithsonian. Seules les images réutilisables pour une vidéo monétisée sont gardées : domaine public, CC0, CC BY, CC BY-SA, ou « no known restrictions » à la Library of Congress ;
2. montre les vignettes à Claude, qui note chacune sur 10 selon qu'elle montre ce que dit la voix à ce moment-là (bonne personne, bonne époque, lisible sur un téléphone). La meilleure image notée au moins `visuals.min_score` (6) est retenue, jamais la même pour deux scènes ;
3. sinon, reprend l'image d'une scène voisine si Claude la juge pertinente, recadrée sur une autre partie ;
4. sinon, génère une image (Gemini). Elle porte la mention « Illustration générée par IA », et la légende publiée le signale ;
5. en tout dernier recours, garde la meilleure archive trouvée et la signale comme peu pertinente.

Gallica (BnF) n'est pas utilisé : la BnF exige une licence payante pour tout usage commercial de ses reproductions, vidéo monétisée comprise. Ses documents sont aussi écartés d'Europeana (`visuals.europeana_excluded_providers`).

Après la génération, ouvrez `visuals/contact_sheet.html` (`open output/…/visuals/contact_sheet.html` sur Mac) : chaque scène y montre son texte, l'image retenue, sa note, sa source et les autres propositions numérotées. Pour en changer :

```bash
video-gen pick output/2026-... 3 2      # scène 3 → proposition n°2
video-gen pick output/2026-... 3 ia     # scène 3 → image générée
video-gen regenerate output/2026-... visuals --scene 3   # nouvelle recherche
```

Vous pouvez aussi modifier `visual` dans `script.json` (seules les scènes modifiées sont recherchées à nouveau) ou déposer votre propre image en `visuals/scene_03.jpg`.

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
- `visuals/` (une image par scène, `contact_sheet.html` pour les valider, `index.json` : source, licence, note et propositions écartées)
- `credits.txt` (crédits des images, à reprendre dans la description pour les licences CC BY / CC BY-SA)
- `captions.ass`

Puis il s’arrête pour validation.

### 2. Validation et corrections

**Vérification des faits.** Juste après le script, chaque affirmation est vérifiée sur le web et classée *confirmé*, *douteux*, *faux* ou *non vérifié* (détails et sources dans `factcheck.md`). Si une affirmation est jugée fausse, le pipeline s'arrête **avant** la voix : corrigez `script.json` puis `video-gen resume`, ou, si vous maintenez le texte, `video-gen resume output/<run> --accept-factcheck`. La vérification n'est relancée que si le texte ou les affirmations changent.

Consultez le guide ci-dessous. Pour corriger :

- **Modifier le texte ou la requête visuelle d'une scène** : éditez `script.json`. Au prochain `resume` ou `assemble`, seules les scènes modifiées sont refaites. Exception : la voix ElevenLabs est refaite en entier dès qu'une scène change, pour garder une intonation continue (~800 caractères).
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
