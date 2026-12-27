# Architecture de Video Generator

Un pipeline Python et une app Mac qui transforment un sujet en vidéo verticale courte, narrée en français, illustrée en dessin animé 2D. Les règles à respecter sont dans `CLAUDE.md` (communes) et dans le `CLAUDE.md` de chaque dossier ; l'usage est dans `README.md`. Ce fichier dit seulement comment le tout s'assemble.

## Les couches

```
 frontend/  (React)          video-gen (terminal, agents)
      │ HTTP local                │
      ▼                           ▼
┌──────────────────────────────────────────────────────────┐
│ app/         serveur local, fenêtre, commandes (cli/)    │
├──────────────────────────────────────────────────────────┤
│ workflow/    étapes, validation, coûts prévus            │
├──────────────────────────────────────────────────────────┤
│ engines/     themes script factcheck hook titles voice   │
│              images motion2d clips sound montage         │
│              publishing                                  │
├──────────────────────────────────────────────────────────┤
│ connectors/  Claude, ElevenLabs, Gemini, clips, FFmpeg…  │
├──────────────────────────────────────────────────────────┤
│ core/        modèles, réglages, fichiers, empreintes     │
└──────────────────────────────────────────────────────────┘
```

Le code est dans `src/video_pipeline/`. Une couche n'importe que celles du dessous, sans boucle ; `tests/test_layer_rules.py` le vérifie. `main.py` et `worker.py` sont les deux points d'entrée. L'application lance chaque tâche longue dans un sous-processus `video-gen worker`, qui répond par une ligne JSON par événement : le serveur ne charge ainsi ni NumPy ni OpenCV, et une tâche s'arrête sans arrêter l'app.

## Le trajet d'une vidéo

Chaque vidéo est un dossier `output/<date>_<sujet>/` aux noms fixes (`core/run_state.py`). Chaque étape lit les fichiers des précédentes et écrit les siens, ce qui permet de reprendre, de ne refaire que ce qui a changé et de ne jamais payer deux fois.

| Étape | Qui travaille | Ce qui est écrit |
|---|---|---|
| Sujet | `engines/themes` (facultatif) | `manifest.json` |
| Script | `engines/script` | `script.json` (dont `plan`, #502), `review.json` |
| Vérification | `engines/factcheck` | `factcheck.json`, `factcheck.md` |
| Accroche | `engines/hook` | `hook.json`, `hook_choice.json` |
| Voix | `engines/voice` | `voice.mp3`, `voice/`, `timeline.json` |
| Ambiance | à la main (époque, lieu, palette) | `script.json` |
| Personnages, images | `engines/images` | `visuals/` |
| Animation | `engines/motion2d` (gratuit) ou `engines/clips` (payant) | `segments/`, `clips/` |
| Montage | `engines/montage`, `engines/sound` | `captions.ass`, `assembly.json`, `final.mp4` |
| Publication | `engines/titles`, `engines/publishing` | `titles.json`, `cover.png` |

Le montage est le « schéma animé » (#510 à #517), le seul : un monde unique filmé sans coupure. Il range à part, dans le sous-dossier diagram de la vidéo, une fiche par scène et les cadres des objets et des têtes (`core/diagram_plan.py`). Un schéma faux ou périmé devient une image seule : il ne bloque jamais le montage. `engines/diagram/world.py` dessine un monde unique filmé par une caméra et `engines/montage/diagram_segments.py` en fait un segment par scène ; l'image à l'instant t est une fonction pure de t, et la clé d'un segment contient toutes les scènes qu'on y voit. Les scènes 2D et les clips y jouent dans leur cadre : `engines/montage/diagram_sources.py` les rend dans `segments/sources`, avec leur première et leur dernière image. Les fiches et les cadres viennent de deux appels à Claude (`engines/diagram/sighting.py` puis `planner.py`, `workflow/diagram.py`) : rien n'est relu tant que le dessin et la phrase sont les mêmes, un choix fait à la main n'est jamais remplacé. L'app lit et corrige les fiches par `app/routes/diagram.py` (logique dans `workflow/diagram_choice.py`) ; les champs de chaque figure et leurs libellés viennent de `workflow/diagram_fields.py`, l'écran ne connaît aucune règle.

L'ordre et l'état des étapes sont décidés par `workflow/validation.py` ; le coût d'une action par `workflow/planning.py`, qui n'appelle rien. Le front affiche ce que le serveur dit et ne calcule rien. Vous validez avant toute dépense, puis la vidéo assemblée (les scènes n'ont pas à être validées une à une), et vous publiez à la main.

`workflow/auto.py` (#527) enchaîne toutes ces étapes sans arrêt pour relire (`video-gen auto`), sans rien recopier d'elles : il note ce qu'il passe comme « non relu » et tient `auto.json`.

Les pauses entre les scènes (#498) sont ajoutées après la voix, sans la repayer : `voice.mp3` et `timeline.json` sont reconstruits depuis `voice/base.mp3` (`engines/voice/pauses.py`).

## L'application Mac

- `app/server.py` sert le front et l'API sur `127.0.0.1`, protégés par un jeton.
- `app/launcher.py` ouvre la fenêtre (pywebview).
- Les clés sont dans le trousseau macOS ; les réglages et le dossier de travail dans `~/Library/Application Support/Video Generator/`.
- `packaging/video_generator.spec` construit l'app (PyInstaller) ; `.github/workflows/release.yml` la publie.

## Les notices par dossier

- `src/video_pipeline/core/CLAUDE.md`, `src/video_pipeline/connectors/CLAUDE.md`, `src/video_pipeline/workflow/CLAUDE.md`, `src/video_pipeline/app/CLAUDE.md`, `frontend/CLAUDE.md`
- Moteurs : `src/video_pipeline/engines/script/CLAUDE.md`, `engines/factcheck/CLAUDE.md`, `engines/hook/CLAUDE.md`, `engines/themes/CLAUDE.md`, `engines/titles/CLAUDE.md`, `engines/voice/CLAUDE.md`, `engines/images/CLAUDE.md`, `engines/motion2d/CLAUDE.md`, `engines/diagram/CLAUDE.md`, `engines/clips/CLAUDE.md`, `engines/sound/CLAUDE.md`, `engines/montage/CLAUDE.md`, `engines/publishing/CLAUDE.md`

## Conventions

Fichiers, fonctions et variables en `snake_case`, classes en `PascalCase`, constantes en `UPPER_SNAKE`.
