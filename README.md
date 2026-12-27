# Automatic Video Generator — Faits Historiques Insolites

Pipeline semi-automatique Python pour créer des vidéos courtes faceless (TikTok / Shorts / Reels) en français.

Niche : anecdotes et faits historiques surprenants.  
Style : histoire vraie racontée en dessin animé 2D façon cel animation (traits d'encre, hachures, fonds peints), voix-off masculine naturelle + sous-titres kinetic meme (gros texte, mot par mot, surlignage).

## Fonctionnalités

- Génération de script structuré en scènes via Claude (sortie JSON garantie par schéma, longueur et nombre de scènes contrôlés) : récit en 5 temps (hook, contexte, enjeux, bascule, chute), titre court sans emoji, distribution des personnages et un plan dessiné par scène
- Script compréhensible à la première écoute : un plan « ce que le spectateur doit comprendre », puis une relecture par un lecteur qui ne connaît pas le sujet (qui est « elle » ? quel lien manque ? quel mot est inconnu ?) avec une réécriture ciblée automatique, une seule fois ; la relecture ne bloque jamais (`review.*`, bouton « Relire » dans l'app)
- Vérification des faits par Claude avec recherche web, avant de dépenser des crédits de voix
- Voix-off ElevenLabs Eleven v4, avec une voix française native choisie dans la bibliothèque ElevenLabs (`video-gen voices`). Le script entier est lu d'une seule prise, avec une intonation continue, et le minutage de chaque mot sert aux sous-titres. Repli gratuit sur edge-tts
- Visuels : chaque personnage est dessiné une fois (image de référence), puis chaque scène reçoit son image clé, générée par Gemini avec les références des personnages visibles pour garder les mêmes visages d'un plan à l'autre ; planche contact HTML pour valider avant l'animation
- Sous-titres ASS kinetic (groupes de 2-3 mots, mot prononcé surligné) synchronisés sur le minutage du TTS, sans transcription
- Images clés : une scène du moteur 2D n'en a **pas** (#271) : son image se dessine avec « Lancer l'animation 2D », sans payer d'image clé (≈ 0,07 $ économisés par scène). Une scène passée en « Image fixe » ou « Clip IA » en a besoin : bouton « Dessiner l'image clé » (confirmation du coût). `generate` / `resume --until keyframes` suivent la même règle ; dessinez ensuite les images 2D avec `video-gen layers`.
- Clips animés : après validation des images clés, chaque image devient la première image d'un clip muet de 4 à 6 s généré par MAGI-2, via WaveSpeedAI ; les tâches en cours sont reprises sans être payées deux fois
- Assemblage FFmpeg : chaque clip est calé exactement sur le temps de sa scène (coupé, ou légèrement ralenti puis figé), sous-titres incrustés, musique de fond  ; la vidéo est un schéma animé filmé en continu, sans coupure : chaque scène y est un bloc, image fixe, dessin animé en 2D ou clip
- Pause de validation humaine obligatoire
- Publication assistée YouTube Shorts / TikTok / Instagram Reels : textes à copier, page d'envoi ouverte, vous publiez vous-même
- Application Mac sans terminal (voir « Application Mac » et CHANGELOG.md) ; configuration .env + YAML pour le CLI

## Application Mac (sans terminal)

`Video Generator.app` est un poste de validation au-dessus du même moteur : liste des vidéos, réglages, clés API. Elle est construite automatiquement par GitHub Actions pour les **Mac Intel** et contient tout ce qu'il faut (Python, ffmpeg et ffprobe avec libass) : **rien à installer, aucun terminal**.

**Configuration requise : Mac Intel sous macOS 15 ou plus récent** (le moteur d'animation 2D s'appuie sur OpenCV 5, qui l'exige). La construction échoue si un composant embarqué exige un macOS plus récent.

**Installer ou mettre à jour** (même procédure) :

1. Téléchargez le fichier `Video-Generator-<version>-mac-intel.zip` de la [dernière Release](https://github.com/LouisNmd/automatic-video-generator/releases/latest).
2. Ouvrez-le (double clic) et glissez **Video Generator** dans **Applications** (remplacez l'ancienne version).
3. Ouvrez l'app. macOS la bloque la première fois (elle est signée « ad hoc », sans compte Apple Developer). À refaire à chaque nouvelle version :
   - **macOS 12 Monterey** : clic droit (ou Ctrl-clic) sur l'app › **Ouvrir**, puis **Ouvrir** dans la fenêtre d'avertissement. Sinon : **Préférences Système › Sécurité et confidentialité › Général › « Ouvrir quand même »**.
   - **macOS 13 et 14** : clic droit › Ouvrir fonctionne aussi ; sinon **Réglages Système › Confidentialité et sécurité › « Ouvrir quand même »**.
   - **macOS 15 et plus récents** : le clic droit ne suffit plus : **Réglages Système › Confidentialité et sécurité**, en bas, **« Ouvrir quand même »**, puis confirmez.
4. Au premier lancement, choisissez le **dossier de travail** (par défaut `~/Documents/Video Generator`). Il contiendra vos runs (`output/`), les journaux et la musique importée. Choisir le dossier actuel du dépôt reprend vos runs existants tels quels.
5. Dans **Réglages › Clés API**, collez vos clés : elles sont rangées dans le **trousseau macOS** et ne sont jamais réaffichées. Après une mise à jour (la signature de l'app change), macOS redemande **une fois** le mot de passe du Mac : l'app l'annonce d'abord, choisissez « Toujours autoriser ». **État de l'installation** doit être entièrement vert.

**Mettre à jour depuis l'app** (à partir de la version qui suit la 1.1.0, installée elle-même à la main) : la bannière « Version X disponible » › **Voir et mettre à jour** › **Mettre à jour**. L'app télécharge (avec progression et annulation), vérifie le fichier, se ferme et se rouvre, sans « Ouvrir quand même ». **Réglages › Mise à jour de l'app** permet de chercher une version à la demande et de **revenir à la version précédente** (une seule est gardée, dans un dossier caché à côté de l'app). Rien n'est installé sans clic.

- Refusé, avec le motif, tant qu'une tâche tourne (app ou terminal), depuis l'application non installée (« glissez l'app dans Applications ») ou hors de l'app packagée.
- Si la nouvelle version ne démarre pas en 2 minutes, l'ancienne revient toute seule, avec vos réglages d'avant.
- Si macOS refuse le remplacement : **Réglages Système › Confidentialité et sécurité › Gestion des apps**, ou le lien « Télécharger à la main », toujours affiché.
- Trousseau : toutes les clés sont dans **une seule entrée** « Video Generator » / `secrets`, d'où une seule demande par nouvelle version (deux fenêtres peuvent se suivre). À la première version qui les regroupe, il y a une demande par ancienne clé, pour la dernière fois ; les anciennes entrées sont supprimées à la version suivante. Après un refus : Réglages › Clés API › « Réessayer ».
- **Limite** : l'empreinte SHA-256 vient de GitHub, comme le fichier. Elle protège d'un téléchargement abîmé, pas d'un compte GitHub compromis.

L'icône de l'app peut rester l'ancienne après une mise à jour (macOS la garde en mémoire) : retirez l'app du Dock, puis remettez-la.

**Valider une vidéo** : cliquez sur une vidéo de la liste. Sa page rassemble tout ce qu'il faut vérifier, sans ouvrir le Finder ni un autre lecteur : coût, durée réelle comparée à la cible, état de chaque étape (avec l'erreur), moteur de voix réellement utilisé (le repli edge-tts est signalé), liste de validation à cocher (les cases restent dans l'app, pas dans le run), vérification des faits (verdicts, explications, sources ; affirmations fausses ou douteuses en évidence), lecteur de la voix avec le **texte surligné mot par mot** (un clic sur un mot ou sur une scène lit depuis là), personnages, et pour chaque scène : image clé (« générée », « déposée à la main » ou « manquante »), texte, temps du récit, plan, prompt envoyé, clip et son statut. Puis la vidéo finale et la légende qui sera publiée. La page se met à jour toute seule quand une tâche modifie le run.

**Faire une vidéo de bout en bout dans l'app** :

- **+ Nouvelle vidéo** : thèmes suggérés (nombre et orientation facultatifs) ou sujet libre, puis « Créer la vidéo ». Une suggestion (payante, confirmée, environ 0,05 à 0,15 $ pour 8 thèmes) est écrite puis relue par Claude Sonnet, évite les histoires déjà faites et n'est pas vérifiée ; la dernière liste est gardée. La choisir remplit **Sujet**, **Angle**, **Contexte** et **Émotion visée**, tous modifiables. La durée est celle des réglages. **Seul le script est écrit** ; la page de la vidéo s'ouvre sur l'étape Script.
- **Étape Script : le script se lit en entier, sans clic** : titre, durée estimée et nombre de mots comparés à la cible, avertissements sur les règles du format (accroche trop longue, scène trop longue…), personnages, puis chaque scène avec son temps du récit, le **texte lu** (sans les balises audio), ses personnages et les affirmations à vérifier ; le **plan** (image de départ, animation, caméra, lumière) est replié sous chaque scène. « Modifier le script » (en haut) ouvre l'éditeur unique des textes ; il est grisé pendant une tâche sur la vidéo.
- **Rythme du script** : Claude place un mot de relance (« Et là… », « Sauf que… », « Problème : ») toutes les 3 ou 4 scènes, jamais dans l'accroche, avec des mots de liaison toujours vrais (« Pourtant » seulement s'il contredit la scène d'avant), une boucle ouverte avant le retournement et au plus 3 mots clés dans la vidéo, écrits en calligraphie dans les sous-titres. Un script qui n'a aucune relance, répète le même mot de liaison ou a un mot clé introuvable est refusé et réécrit ; la relecture signale les liens faux. Vos corrections à la main ne sont jamais bloquées par ces règles.
- **Construction et écriture** (#502) : après l'accroche, le script suit quatre idées (une information nouvelle, une croyance mise au défi, une échéance vraie, la preuve avant la dernière phrase), montrées en haut de l'étape Script. L'écriture visée est naturelle et idiomatique ; le style de vos Réglages l'emporte, sauf s'il est resté l'ancien style par défaut. Aucun gain de rétention n'est mesuré.
- **Passe de style** (#369) : un nouveau script est retravaillé par un appel Claude avant sa relecture : phrases reliées, informations amenées avant d'être utilisées, sans toucher aux faits. Si un chiffre ou un nom change dans une scène, son premier texte est gardé ; si une règle casse, tout le premier jet est gardé (`script.draft.json`). Réglages « Style d'écriture » (`project.writing_style`, 1000 caractères au plus) et « Passe de style » (`project.style_pass`). Environ 0,05 à 0,12 $ (estimation).
- **Description des images en français** (#391) : dans le bloc Image d'une scène, les textes envoyés à Gemini pour son plan (description, décor, objet) sont listés. « Voir en français » les traduit (moins de 0,001 $) ; une consigne (« plus sombre, sans la bougie ») puis « Réécrire la description » propose un avant/après (environ 0,01 $). Vous pouvez aussi corriger le français puis « Traduire ». Rien n'est écrit sans « Accepter », et accepter ne redessine rien. En ligne de commande : `video-gen regenerate RUN image-text --scene N --hint "…"` (proposition seule).
- **Mise en scène pour le moteur 2D** (#178, #382) : chaque scène que Claude écrit porte une description fermée (sujet : personnage, groupe, objet ou décor ; action ; cadrage ; lieu `decor` ; objet montré ; ambiance neige, poussière ou fumée). Une table fixe en déduit le plan type, sans le répéter plus de deux fois de suite ; il est recalculé, pas écrit dans `script.json`.
- **Miniatures** (#424) : à « Publication » ou `video-gen thumbnail RUN [--scene N] [--style A|B|C|auto] [--title "…"]` (N à partir de 0), `cover.png` (1080×1920) : le dessin d'une scène, le personnage détouré en blanc et un titre en Titan One. Gratuit, sans appel à un service. Sans les outils d'image (bouton dans l'app), le titre seul.
- **Titres** (#425) : `video-gen titles RUN` (payant, moins de 0,10 $ ; `--plan` donne le coût sans rien appeler) propose jusqu'à 3 paires « titre YouTube + texte de miniature » dans `titles.json`, avec la raison de chaque refus. Des filtres gratuits, puis un lecteur qui ne voit que les paires et ne signale que les phrases cassées (le titre et la miniature sont jugés séparément ; une tournure douteuse est seulement signalée), puis l'auteur qui connaît le récit. Un titre écarté peut quand même être choisi. Le script n'est modifié que par votre choix, à « Publication ». Réglages `titles.model`, `titles.candidates`. `python scripts/eval_titles.py` (payant) compare les juges à des paires déjà notées.
- **Idées d'images** (#434) : `video-gen shots RUN` (payant, environ 0,10 $ ; `--plan` donne le coût sans rien appeler) relit chaque image face à sa phrase et propose un nouveau plan pour les plus faibles, dans `shot_review.json`. Rien n'est appliqué : à « Ambiance » ou « Scènes », on accepte ou non, scène par scène, et on peut revenir en arrière. Aucun dessin n'est lancé. `python scripts/eval_images.py` (payant) compare la relecture à des images déjà jugées.
- **Recherche d'accroche** (#188) : `video-gen hook RUN` (après la vérification des faits ; `--plan` donne le coût sans rien appeler) écrit 12 accroches candidates à partir des affirmations confirmées, les fait lire par un « spectateur » qui ne connaît ni le sujet ni le script, puis par l'auteur, les compare deux à deux et garde 3 finalistes dans `hook.json`, avec la raison de chaque refus. Le script n'est jamais modifié ; si aucune accroche ne tient, le fichier dit « sujet faible » et pourquoi, sans rien bloquer. Réglages `hook.enabled`, `hook.model`, `hook.candidates`. Environ 0,30 $ par vidéo au plus (estimation, pas une mesure). L'accroche fait **12 mots au plus**. La consigne (#442) vient de 102 jugements : le fait le plus fort de l'histoire, l'issue permise mais pas l'explication, affirmation ou question sans quota ; un relecteur séparé écarte et réécrit les candidates avant les juges ; elle est partagée avec le script (`prompts/hook_rules.txt`). C'est un goût, pas une mesure d'audience.
- **Accroches fidèles au script** (#370) : chaque nom, nombre, lieu, geste et objet d'une accroche doit être dit par le script, et la carte montre le passage à l'appui. Les questions de cours et les phrases lourdes sont refusées.
- **Historique des images (#238)** : redessiner ou déposer votre image ne supprime plus rien : l'ancienne image est déplacée dans `visuals/_remplacées/` et listée dans `visuals/history.json` (origine, prompt, date). Dans l'application, « Versions (N) » sous l'image d'une scène ou d'un personnage affiche les anciennes ; « Reprendre cette version » est gratuit et ne sera pas redessinée à la reprise suivante (c'est un choix de votre part). Après « Redessiner », l'ancienne et la nouvelle s'affichent côte à côte. Rien n'est nettoyé automatiquement ; les images déjà écrasées avant cette version sont perdues. Une image pèse en général de 0,5 à 2 Mo. **Vider l'historique (#256)** : dans l'étape Scènes, « Vider l'historique des images (N versions, X Mo) » (ou « Supprimer les anciennes versions de cette image » sous « Versions ») supprime définitivement les anciennes images, après une confirmation écrite avec la taille libérée ; les images actuelles ne changent jamais, et les fichiers déplacés avant l'historique (sans entrée) sont comptés mais jamais supprimés.
- **Une seule image par scène** (#475) : la même sur la planche, dans la fiche, la couverture et la vidéo. Le mode (2D, image fixe, clip) ne dit que comment la jouer : le changer, ou changer de plan type, garde l'image et ne coûte rien. Une image déposée ou une version restaurée devient l'image de la scène et s'anime ; ses repères sont les siens (ils reviennent avec l'ancienne image). Une vidéo d'avant ce changement qui a deux images garde les deux fichiers tant que vous ne touchez pas à la scène ; l'image affichée est celle que la vidéo utilise, l'autre est dans « Versions ».
- **Dessins du moteur 2D** (#179, #382) : **une image entière par scène**, sans découpage ni fond de couleur : personnage et décor sont dessinés ensemble, d'après le plan de la scène et l'image de référence des personnages. `video-gen layers RUN` les fait dessiner par Gemini (`--plan` : ce qui serait dessiné et le coût, `--scene N`, `--redraw DESSIN`). Chaque dessin n'est demandé qu'une fois (#275) : un dessin que le contrôle refuse est gardé, noté dans `refusals.jsonl` et listé dans « Dessins à vérifier ». Ce dessin est l'image de la scène (`visuals/scene_NN.png`). Environ 0,067 $ par dessin, un par scène, plus un par personnage. Deux scènes au même endroit ont deux dessins : la cohérence du lieu ne tient qu'aux mots du script. **Les vidéos faites avant cette version doivent redessiner leurs scènes 2D** (rien n'est supprimé ni payé à l'ouverture). **Tout dessiner d'un clic (#216)** : le bouton « Lancer l'animation 2D des N scènes » du tableau de scènes dessine les images manquantes de toutes les scènes en mode « Moteur 2D », puis lance leur aperçu, en une seule tâche et une seule confirmation (rien à dessiner : aperçu seul, gratuit, sans confirmation ; `video-gen layers RUN --then-preview` en ligne de commande, #272). Chaque scène a le même bouton, un seul « Redessiner l'image » (un dessin choisi parmi les miniatures, le dessin à vérifier présélectionné) et un menu « Plus d'actions » pour les actions gratuites ; le menu « Plan type » ne fait qu'enregistrer le choix et annonce ce que « Lancer » dessinerait. Un dessin en cours de redessin s'affiche atténué avec un crayon et « Dessin en cours… ». Les boutons de clips payants s'appellent « Générer le clip IA » (les scènes en clip ou en image fixe sont laissées de côté) ; la confirmation annonce le nombre de dessins et le coût (bas / haut) avant tout paiement. Un **disjoncteur** arrête les appels après 4 dessins en échec technique (appel sans résultat ; un dessin refusé par le contrôle n'en fait pas partie) : ce qui est fait est gardé, le rapport nomme les scènes à reprendre. La durée réelle d'un dessin groupé n'a pas été mesurée. **Dessins refusés (#257)** : chaque contrôle qui refuse un essai écrit une ligne dans `visuals/layers/refusals.jsonl` (raisons et valeurs mesurées), `video-gen layers RUN --report` regroupe les refus par type de dessin et par code (gratuit). Un dessin refusé à tort se garde gratuitement (« Garder ce dessin quand même », ou `--keep DESSIN`) : le contrôle devient un avis. « Revérifier les dessins refusés » (ou `--recheck`) rejoue le contrôle sur les fichiers déjà faits, sans appel à Gemini. Un dessin gardé peut montrer un défaut au rendu : regardez l'aperçu.
- **Rendu des plans types 2D** (#180, #382) : quatre plans : **Personnage éclairé** (le dessin entier, une lumière animée venue du côté, visage lisible), **Objet éclairé** (l'objet seul, même lumière), **Décor vivant** (pluie, neige, fumée, lampes et fenêtres qui vacillent, eau, nuages, feuillage, oiseaux, fond marin) et **Décor vivant avec personnage** (le premier choix des scènes de groupe : les personnages restent immobiles, le lieu bouge autour). Pour ce dernier, cliquez sur « Protéger un personnage » (panneau « Mouvement »), puis **sur chaque personnage** dans le cadre de la scène, et « Terminé ». Sans cercle, l'eau, le feuillage, les oiseaux et la fumée restent immobiles. Un ancien plan (Entrée, Présence…) est lu comme « choix automatique ». Le résultat est le segment `segments/scene_NN.mp4`, comme les autres scènes. La caméra du montage filme le bloc ; le plan 2D n'a plus de caméra ni de profondeur à lui. Deux petits modèles (les « outils d'image », environ 245 Mo, gratuits, rien n'est envoyé) servent à la miniature et à la lueur des flammes ; l'app propose de les télécharger une seule fois, ils restent après les mises à jour (en ligne de commande : `python scripts/fetch_models.py`). Un rendu ne se refait que si un dessin, un repère ou la durée changent. Une scène à la fois (comptez environ une minute ou plus sur un MacBook de 8 Go : à mesurer au premier vrai rendu). Gratuit. `python scripts/demo_motion2d.py DOSSIER` filme chaque plan avec des silhouettes générées par code (c'est aussi un artefact de la CI).
- **Rayon de lumière et ambiance** (#380) : quand le décor parle d'un rayon de lumière (ou que le script demande de la poussière), le moteur cherche ce rayon **dans le dessin** et le fait vivre : la lumière respire doucement, des grains y flottent. Il n'en invente jamais. La neige et la poussière demandées par le script s'affichent dans tous les plans avec décor. La poussière ne se voit que là où la lumière la touche (autour d'une flamme, d'un rayon ou d'une fenêtre éclairée, sinon dans les zones claires du dessin) : grains fins au loin, quelques gros flous tout près ; elle monte au-dessus d'une flamme, passe devant les personnages protégés sans les déformer, et garde une teinte neutre de jour. « Intensité » change leur nombre et leur éclat, pas leur vitesse. Un décor où rien ne peut bouger le dit dans le bloc Moteur 2D et dans « à regarder » ; choisissez alors un autre plan, redessinez le décor ou faites-en un clip IA. La fumée **dessinée** (la colonne grise qui sort d'une cheminée) ondule avec l'effet « Fumée » ; aucune fumée n'est ajoutée, et sans fumée trouvée le bloc le dit. Le ciel vu par une fenêtre est trouvé aussi : ses nuages passent, le mur ne bouge pas. Au moindre doute, rien ne bouge.
- **Effets d'une scène** (#381) : sous le plan type, le bloc « Effets » montre ce que le moteur anime. Cochez ou décochez (neige et pluie s'excluent), réglez l'intensité de 25 à 175 %, puis lancez l'aperçu (gratuit). Ce que le dessin ne permet pas est grisé avec la raison, connue après un premier aperçu. « Revenir au choix automatique » annule tout. Dans « Personnage éclairé » et « Objet éclairé », l'image entière ne pulse plus (#468) : une lampe ou une fenêtre vit seule quand la description du décor la nomme et que le dessin la montre (case « Lampes et fenêtres »). **Bougies et lampes à flamme** (#404, #472) : quand le dessin montre des bougies allumées ou la flamme d'une lampe à pétrole dans son verre, les flammes et leur halo bougent sans rien cocher ; décochez « Bougies et lampes à flamme » pour les figer. Une flamme peu nette peut être ignorée. **Lueur de la flamme** (#474) : quand une flamme est trouvée (et hors plein jour), sa lumière vacille sur ce qui l'entoure et faiblit avec la distance, avec la profondeur si les modèles sont là ; le reste de l'image ne bouge presque pas. Case et intensité comme les autres. **Fumée d'une lampe** (#473) : au-dessus d'une lampe à pétrole, la fumée dessinée ondule aussi (case « Fumée »), le décor derrière elle restant en place ; au moindre doute elle reste immobile. **Faisceau de lumière** (#401) : sous les effets, l'image montre le faisceau utilisé. S'il est faux ou absent, « Placer le faisceau » puis deux clics (source, arrivée) et la largeur ; « Revenir à la détection » l'annule. Gratuit ; un nouveau dessin repart sur la détection.
- **Moteur 2D dans l'app** (#181) : dans la fiche d'une scène, le bloc « Moteur 2D » règle le **mode** (moteur 2D gratuit, clip IA payant, image fixe : changer de mode ne supprime jamais un clip ni un dessin et ne lance jamais un clip), le **plan type** (choix automatique avec sa raison, ou un autre : s'il demande des dessins, leur nombre et leur coût sont annoncés avant), et l'aperçu. Le cadre de la scène n'affiche qu'une image ou un aperçu, et un clic n'y change rien tant qu'un bouton de placement n'est pas activé. Les zones protégées se placent d'un clic sur chaque personnage, puis se déplacent à la souris ou aux flèches du clavier. Les dessins s'affichent un par un avec leur état.
- **Nombres en chiffres** (`captions.digits`, activé) : les nombres à partir de 10, les années et les pourcentages s'affichent en chiffres dans les sous-titres ; la voix les lit en toutes lettres.
- **Montage : le schéma animé** : au lieu d'une image par scène, un seul grand schéma filmé par une caméra, sans aucune coupe : chaque scène est un bloc (le dessin encadré et un petit schéma), une flèche mène au suivant, et la caméra plonge dans un objet repris d'une scène à l'autre. Une scène en 2D ou un clip joue dans son cadre (sur un clip, rien n'est posé à un endroit précis de l'image). **Rien ne décale l'image par rapport à la voix.** Un **mot clé** par scène (`emphasis` dans `script.json`, champ « Mot clé », 3 mots au plus, tel qu'écrit dans le texte) a sa propre police dans les sous-titres ; la musique baisse quand la voix parle. Il n'y a ni flash, ni cadrage serré, ni transition, et **aucun bruitage automatique** : la piste audio est la voix, la musique et les bruitages que vous demandez. Le rendu est long (environ 18 minutes pour une vidéo entière sur un Mac de 2017).
- **Fiches du schéma** : ce que dessine chaque bloc est écrit par Claude : `video-gen diagram output/<vidéo> --plan` annonce le coût (ordre de grandeur : 0,15 à 0,35 $, pas encore mesuré), puis `--yes` lance les deux appels ; rien n'est repayé tant que les dessins et les phrases ne changent pas, et `--scene N` (à partir de 0) refait une scène. Dans l'app, la barre du bas de « Scènes » propose « Préparer le schéma » (prix confirmé avant), puis « Assembler » reste gratuit ; le bloc « Schéma » de chaque scène permet de changer la figure, les mots, le mot qui la fait apparaître, le mot de la flèche et les cadres des objets (deux clics sur l'image), et « Revenir à la proposition » reprend la fiche de Claude. Une correction faite à la main n'est jamais remplacée. Sans fiches, chaque scène est une image seule reliée à la suivante.
- **Vidéos déjà montées** : elles restent telles quelles, avec leurs validations. « Réassembler (nouveau montage) » les refait avec le schéma animé ; les réglages de l'ancien montage qu'elles contiennent sont ignorés.
- **Pauses** (`pauses.*`, étape Montage) : un silence plus long entre deux phrases, pour laisser le temps de comprendre. Le silence existant est complété jusqu'à la durée visée (entre deux scènes, au changement d'étape, avant la chute ; rien après l'accroche), jamais raccourci. Gratuit : la voix payée reste dans `voice/`, et `voice.mp3` et `timeline.json` en sont reconstruits au choix, donc audibles aussitôt dans l'aperçu. Les nouvelles vidéos partent sur « Normales », les anciennes restent sans pause tant que vous n'y touchez pas. Un clip ou un bruitage déjà payé reste valable.
- **Vitesse de lecture** (étape Montage, 1 à 1,2) : la voix déjà payée est accélérée après coup, sans changer sa hauteur, et les silences entre les scènes gardent leur durée. Gratuit et audible dans l'aperçu. Les nouvelles vidéos partent à 1,15 (`voice.speed`, Réglages) ; les anciennes ne changent pas tant que vous n'y touchez pas.
- **Bruitage d'une scène** (étape Scènes, bloc Montage) : décrivez un son en français, il est traduit en anglais (Claude Haiku) puis généré par ElevenLabs sur la durée de la scène plus 0,5 s (30 s au plus), après confirmation du coût (≈ 0,008 $ par scène). Il est mixé sous la voix et baissé quand elle parle (`assembler.ambience.*`), sans déplacer de coupe. Les fichiers sont dans `ambiance/` de la vidéo, rien n'est supprimé. En ligne de commande : `video-gen ambience output/<vidéo> --scene 0 --text "des mouettes"` (`--plan` pour le coût, `--regenerate` pour un nouveau tirage, `--missing` pour les scènes décrites sans son). L'aperçu du rythme ne joue pas les bruitages.
- **Tableau de scènes** (#164) : une fois les personnages validés, les étapes Images clés et Animation sont remplacées par un seul écran « Scènes » : une carte par scène avec trois blocs (image, animation, montage) qu'on peut valider ou rouvrir pour s'y retrouver (facultatif, #481), ses réglages (texte, mot clé, prompts, modèle et durée du clip, aperçu) et son coût ; « Assembler la vidéo · gratuit » est disponible dès que chaque scène a une image, sans rien valider scène par scène ; depuis l'application, l'assemblage ne fait **aucun appel payant** : une image périmée ou un clip absent sont montés tels quels, avec un avertissement (`video-gen assemble --existing`). Le modèle d'animation par défaut, « Toutes / Aucune / Seulement les scènes sans clip » et la reprise des clips en attente chez le fournisseur sont dans la barre du tableau. Une vidéo trop ancienne pour le tableau reste lisible mais ne se modifie plus ici.
- **Une étape à la fois.** En haut de la page, une barre de neuf étapes : Script, Vérification, Accroche, Voix, Ambiance, Personnages, Scènes, Assemblage, Publication. « Ambiance » règle l'époque, le lieu et la palette avant tout dessin payant. Le titre, la description et les hashtags se corrigent à « Publication », sans rien revalider. Chacune affiche son état en toutes lettres (validée, à valider, à revalider, en cours, en échec, prête, verrouillée). Une étape verrouillée ne s'ouvre pas ; les autres se consultent à tout moment, et l'adresse garde l'étape affichée. **« Valider »** valide l'étape affichée et ouvre la suivante sans rien lancer ; la suivante se démarre avec **« Lancer »**, qui affiche son prix et le fait confirmer si elle est payante. **Exceptions : l'accroche** (#189, #190 ; l'étape est passée pour un run qui a déjà une voix ou si `hook.enabled` est faux) : choisir une carte (la phrase, la première image décrite, le plan type, le bruit, la question du spectateur, la scène qui y répond), la réécrire (nombre de mots et durée estimée donnés par le moteur) ou garder l'accroche actuelle, accepter une à une les retouches des autres scènes, puis revérifier seulement les scènes modifiées (payant, confirmé), sans rien lancer en validant la Vérification. **Et l'animation.** Valider les images clés ouvre l'étape Animation sans rien lancer ni payer, avec **aucune scène cochée** : vous cochez les scènes à animer, choisissez le modèle, puis « Animer N scènes · ~X $ » (confirmation du coût). Sans scène cochée, « Continuer sans animation » passe au montage avec les images fixes. « Lancer » / « Relancer » fait ou refait une étape sans la valider. **Le montage ne démarre pas non plus tout seul** (#157) : Passer au montage (ou « Continuer sans animation ») ouvre l'étape Montage sans rien lancer ; vous choisissez la musique et les pauses (rien n'est payant, la musique utilisée par défaut est rappelée), puis « Assembler la vidéo » lance l'assemblage avec ces choix. Après un assemblage, un choix modifié rend l'étape « à revalider » (« Réassembler »). Si la vérification des faits trouve une affirmation fausse, « Maintenir le texte » ou « Corriger le script ». Une étape déjà validée peut être modifiée (un bandeau le rappelle, et l'app demande confirmation avant d'enregistrer si des étapes suivantes sont validées) : seules les étapes dont le résultat change vraiment passent « à revalider », avec la raison. Consulter ou rouvrir une étape ne change rien. Dans une fenêtre étroite, seule l'étape affichée garde son libellé.
- **Corriger une faute sans refaire la voix** : si la correction ne s'entend pas (accord muet, majuscule, ponctuation), une case « Cette correction ne change pas la prononciation » apparaît avant l'enregistrement. Sans la cocher, la voix est à refaire.
- **Relire l'orthographe** : dans l'étape Script, propose des corrections que vous cochez avant de les appliquer. En ligne de commande : `video-gen proofread output/…`.
- **Signaler un bug** : le bouton (en haut d'une vidéo, ou dans les réglages) prépare un rapport à coller dans un ticket GitHub, avec les erreurs, leur étape et leur heure, sans clé ni chemin de votre Mac. En ligne de commande : `video-gen bug-report output/…`. Relisez-le avant de le publier : le dépôt est public.
- **Deux lignes de sous-titres** : réglage `captions.lines: 2`. Les limites (`captions.words_per_group`, `captions.max_chars_per_group`) valent par ligne : un mot qui ne tient plus passe à la seconde ligne. Une virgule, un point-virgule ou un deux-points termine la ligne ; un point, `!`, `?` ou `…` termine le bloc.
- `video-gen status` affiche les mêmes étapes que l'application, avec leur raison et leur date. Quand le `settings.json` de l'application existe (`~/Library/Application Support/Video Generator/`), la ligne de commande le lit en priorité pour les réglages qui changent les états (voix, images, animation, montage…) et l'indique : « Réglage pris dans settings.json : voix ». Les clés restent lues dans `.env`.
- Sur la page d'une vidéo, une **barre d'action fixe en bas** porte l'action principale de l'étape (Valider, Lancer, Relancer, Assembler la vidéo, Valider et passer à la publication…), avec son prix s'il y en a un, et les actions secondaires à sa gauche ; un bouton grisé dit pourquoi. Une étape à revalider se relance avec « Relancer » (seul ce qui a changé est refait). Par scène : refaire l'image, refaire le clip, refaire la voix (**toute la prise est refaite**, la voix étant lue d'un seul tenant), modifier le texte (étape Script, qui ne contient que du texte), puis, dans la fiche de la scène (étape Scènes), l'image de départ (cadrage, caméra, lumière, personnages) et, pour une scène en « Clip IA », l'animation (ce qui se passe pendant la scène), avec leurs prompts complets : modifier l'image refait l'image clé et son clip, modifier l'animation ne refait que le clip, **remplacer l'image par glisser-déposer** (une image déposée à la main gagne toujours). Par personnage : modifier le look, remplacer l'image, **redessiner** (une tâche payante, confirmée, qui redessine le personnage tout de suite ; les images des scènes qui le montrent se refont ensuite en relançant l'étape « Images »). Titre, description et hashtags modifiables. Chaque correction est vérifiée en direct (règles du format, durée estimée) et l'app dit ce que le prochain « Reprendre » refera.
- **Toute action payante passe par une confirmation** qui détaille ce qui sera refait et son coût estimé (grille tarifaire des réglages). Les suggestions de thèmes aussi.
- **Une seule tâche à la fois par vidéo** : les boutons sont désactivés pendant une tâche, et un double clic ne lance jamais deux séries de clips. Une tâche continue si vous changez de page. **Arrêter** tue la tâche ; pendant les clips, le bouton devient « Arrêter le suivi » : les clips déjà demandés continuent chez le fournisseur et seront repris sans être payés deux fois.
- **Vérification des faits bloquante** : la page affiche, scène par scène, les affirmations fausses avec leurs sources et propose « J'ai corrigé, reprendre » ou « Maintenir le texte » (avec confirmation). **Corriger sur place** : sur une scène contestée, « Corriger cette scène » ouvre un petit éditeur (texte lu et affirmations à vérifier ; « Reprendre la correction » copie la correction proposée dans l'affirmation, jamais dans le texte lu). Le script reste validé ; la vérification passe « à revérifier » et « Revérifier les scènes modifiées (N) » ne refait (et ne facture) que ces scènes, avec confirmation.
- Quitter l'app pendant une tâche demande confirmation, puis arrête la tâche.

**Ajouter, retirer ou déplacer des scènes** (étape Script) : possible tant qu'aucune image n'existe. Une scène ne se déplace qu'à l'intérieur de sa partie du récit, la première ne se supprime pas, et le plan d'une scène ajoutée s'écrit à la main ou avec Claude.

**Images d'archive** (désactivé par défaut ; « Activer » dans le bloc « Image d'archive » d'une scène, ou dans les Réglages) : ce bloc cherche sur Wikimedia Commons (gratuit, sans clé ; « Proposer des mots-clés » coûte environ 0,001 $). Seuls le domaine public, CC0, CC BY et CC BY-SA sont proposés, à partir de 1080 px de large. Le crédit s'ajoute à `credits.txt` et à la légende. Les scènes concernées portent l'étiquette « Archive » et l'étape Assemblage dit à quel moment elles passent. Une image paysage est posée sur son propre fond flouté. Si Wikimedia est surchargé, l'application réessaie puis le dit ; vous pouvez aussi coller l'adresse d'une page Commons (`commons.wikimedia.org/wiki/File:…`). Vérifiez vous-même qu'aucune personne vivante ni aucun enfant n'est reconnaissable, et sachez que la licence CC BY-SA demande de partager les adaptations sous la même licence.

**Publier** : la page d'une vidéo assemblée propose, pour chaque plateforme, les textes à copier, la page d'envoi à ouvrir, un rappel à cocher et « Marquer comme publiée » (voir « Publier une vidéo »). L'app ne publie rien elle-même.

**Sources** (#503) : l'étape Publication ajoute aux textes jusqu'à 3 sources que la vérification des faits a réellement ouvertes, pour des affirmations confirmées (une par site ; titre et adresse sur YouTube, nom du site sur TikTok et Instagram). La case « Ajouter les sources » les retire. Sans vérification récente, l'écran dit pourquoi il n'y en a pas.

**Intonations (#499)** : avec un modèle de voix à balises (Eleven v3 ou v4), chaque scène peut être « Neutre », « Intrigué », « Stupéfait », « Tension », « Grave » ou « Émerveillé ». Claude en propose quelques-unes en écrivant le script (jamais plus de deux scènes jouées de suite) ; vous les changez à l'étape Script, avant de payer la voix, et « Écouter avec cette intonation » lit la seule phrase de la scène (moins de 0,02 $, confirmé ; réécoute gratuite). La balise n'entre jamais dans le texte : sous-titres et vérification ne la voient pas. Changer une intonation après la voix oblige à refaire **toute** la prise (environ 0,13 $ pour 16 scènes), jamais sans confirmation ; revenir à l'ancienne la rend de nouveau valable. Ignorées par les autres modèles et par la voix de secours.

**Voix** (menu Voix) : recherche dans la bibliothèque ElevenLabs (voix masculines ou féminines, mot-clé, nombre) avec écoute de l'extrait de chaque voix, « Ajouter à mon compte », « Tester avec mes réglages » (extrait lu dans l'app, ~200 caractères facturés, confirmé), « Utiliser cette voix ». La voix par défaut (« Adam ») est américaine et sonne plat en français.

**Voix et sons** (menu Voix et sons) : la section « Musiques » (#153) génère une musique **instrumentale** avec Eleven Music (`force_instrumental` toujours activé, sans option) : une ambiance du catalogue (Mystère, Tension, Léger et curieux, Épique) remplit une description en anglais modifiable, la durée est de 15 à 90 s (60 s par défaut), et la confirmation affiche le coût (≈ 0,15 $ la minute demandée, soit environ 0,15 $ pour 60 s). L'essai s'écoute dans l'app (`output/musiques/`), « Une autre version » en refait un (facturé), « Garder cette musique » la copie telle quelle, sous le titre choisi, dans le **dossier de musiques** (`assembler.music_folder`, #150) : elle devient un choix du Montage de chaque vidéo (niveau ramené à −20 LUFS à l'assemblage). Sans dossier réglé, l'app crée `<dossier de travail>/assets/musiques/` et l'enregistre dans les réglages du Montage (le dit à l'écran). « Retirer » déplace la musique dans `_retirées/`, sans rien supprimer. L'API de musique n'existe pas sur l'offre gratuite d'ElevenLabs : l'écran le dit au lieu de laisser l'appel échouer. Usage commercial permis sur les offres payantes hors cinéma, télé, radio et jeux de studio ; les conditions ne nomment ni YouTube, ni TikTok, ni Instagram : lisez-les (https://elevenlabs.io/eleven-music-model-specific-terms). Le quota mensuel de téléchargements dépend de l'offre (30 min sur Starter) : une musique de 60 s peut en consommer une minute. En ligne de commande : `video-gen music --generate "Soft strings…" --seconds 60`. Réglages : `music.model` (`music_v2_5`, repli `music_v2` ou `music_v1`) et `music.default_seconds`.

**Animation** (page d'une vidéo, panneau « Modèle d'animation ») : choisissez le modèle (libellé, prix par seconde, durées acceptées). Un modèle sans clé est grisé, avec un lien vers Réglages › Clés. Le coût affiché suit le modèle choisi. Une scène déjà animée avec un autre modèle garde son clip ; « Refaire avec … » la refait explicitement (payant). « Utiliser ce modèle par défaut » écrit `clips.model`.

**Réglages** (Réglages › Réglages du pipeline) : formulaire **généré depuis le modèle des réglages du moteur** (projet, Claude, vérification, voix, images, clips, sous-titres, montage, publication, tarifs), libellés en français, « Revenir aux valeurs par défaut » par section, import de la musique de fond (copiée dans le dossier de travail). Une valeur invalide est refusée avec un message en français. Changer un réglage de voix ou d'image refait les éléments concernés au prochain « Reprendre ».

Au quotidien, **plus aucune commande `video-gen` n'est nécessaire** : le CLI décrit plus bas reste l'outil de développement et des agents.

Quand une nouvelle version est publiée, un bandeau l’annonce dans l’app et propose de l’installer sur un clic, avec le lien de téléchargement à la main (rien n’est installé sans votre clic).

L'app **ne lit jamais** `.env` ni `config/settings.yaml`, même s'ils sont dans le dossier de travail : ses réglages sont dans `~/Library/Application Support/Video Generator/settings.json`, ses clés dans le trousseau. Le CLI et ces deux fichiers restent l'outil de développement.

## Prérequis

- Python 3.10+
- FFmpeg avec libass : `ffmpeg` **et** `ffprobe` sont tous deux nécessaires ; `video-gen check` vérifie leur présence et libass (voir ci-dessous, sans Homebrew)
- Mac Intel : rien à faire, la version de `cryptography` est bloquée à 48.x (la dernière livrée précompilée pour Intel). Sur un Mac Apple Silicon, vérifiez que Python tourne en natif : `python3 -c "import platform; print(platform.machine())"` doit afficher `arm64`
- Clés API (voir .env.example)

**FFmpeg sur Mac Intel (sans Homebrew, qui ne prend plus en charge les Mac Intel)** : téléchargez les versions statiques Intel de `ffmpeg` et de `ffprobe` sur [evermeet.cx/ffmpeg](https://evermeet.cx/ffmpeg/) (fichiers `.zip`, compilées avec libass), décompressez-les et placez les deux fichiers **à côté de la commande `video-gen`**, c'est-à-dire dans le dossier `bin/` de votre environnement Python (`.venv/bin/`). Le pipeline les y trouve même sans `PATH`. Ailleurs, indiquez leur chemin dans `FFMPEG_PATH` et `FFPROBE_PATH` (fichier ou dossier). Au premier lancement, macOS peut bloquer ces binaires téléchargés : Réglages Système › Confidentialité et sécurité › « Ouvrir quand même ».

Ordre de recherche : `FFMPEG_PATH` / `FFPROBE_PATH`, binaires fournis avec l'application Mac, binaires à côté de `video-gen` (ou de Python), puis le `PATH`.

```bash
# Ubuntu/Debian (CI, développement)
sudo apt update && sudo apt install ffmpeg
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
| `GEMINI_API_KEY` | Clé Google AI Studio ([clés](https://aistudio.google.com/apikey)), facturée à l'image | Oui (images des personnages et des scènes) |
| `WAVESPEED_API_KEY` | Clé WaveSpeedAI ([clés](https://wavespeed.ai/accesskey)), facturée à la seconde de vidéo ; elle ne fonctionne qu'après une première recharge | Oui pour les clips par défaut, sinon `clips.enabled: false` |
| `LOG_LEVEL` | `DEBUG`, `INFO`… | Non |
| `VIDEO_GEN_DATA` | Dossier de travail (runs `output/`, `logs/`, musique, `.env` et `config/settings.yaml` personnels). Défaut : la racine du dépôt | Non |
| `FFMPEG_PATH` / `FFPROBE_PATH` | Chemin de `ffmpeg` / `ffprobe` (fichier ou dossier) s'ils ne sont ni à côté de `video-gen` ni dans le `PATH` | Non |

**Ressources et données.** Les fichiers fournis avec le code (prompts, polices, `config/settings.yaml` par défaut) restent dans le dépôt ; les données (runs, journaux, musique de fond, jetons de publication) vont dans le dossier de travail (`VIDEO_GEN_DATA`, la racine du dépôt par défaut : rien ne change si vous ne définissez pas cette variable). Un `config/settings.yaml` ou un `.env` placé dans le dossier de travail est prioritaire. `.env` et `settings.yaml` sont relus à chaque commande.

Les modèles Claude se règlent dans `config/settings.yaml` (`llm.model` pour les scripts, `llm.suggest_model` pour les suggestions de thèmes). `llm.effort` (défaut `high`) fixe la durée de réflexion ; il n'est pas envoyé à Haiku.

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

La voix est toujours demandée à vitesse normale : `voice.speed` est la vitesse de lecture des nouvelles vidéos, appliquée ensuite par ffmpeg (changeable par vidéo à l'étape Montage, sans repayer). Pour revenir à l'ancien modèle : `elevenlabs_model: "eleven_multilingual_v2"` (la direction est alors ignorée).

### Évaluer le prompt du script

`scripts/eval_scripts.py` génère le script de cinq sujets (dont « Le chien brun ») avec le prompt actuel (`--prompt new`) ou un ancien (`--prompt old --old-prompt FICHIER`, par exemple `git show main~1:prompts/script_system.txt > ancien.txt`), les fait relire sans réécriture, et écrit un rapport Markdown. Coût d'environ 0,50 $ avec vos clés ; à lancer à la main, jamais en CI.

### Coût indicatif

- Claude : script + suggestions, quelques centimes par vidéo.
- Relecture du script : un appel Claude sur les seuls textes lus, environ 0,02 $. Désactivable (`review.enabled: false`). Rien n'est réécrit sans vous : « Demander la réécriture » (payant, quelques centimes) suit vos consignes (« Consignes de réécriture », 1000 caractères au plus ; « scène 3 » est le numéro affiché), les points signalés, ou les deux, et propose un nouveau texte par scène. Une scène voisine peut être retouchée pour le raccord ; les scènes liées s'acceptent ensemble (`video-gen review output/… --rewrite --instructions "scène 3 plus vive" --yes`, `--no-points` pour ignorer la relecture). Le bouton « Relire » (étape Script) refait une relecture seule, après confirmation du coût.
- Vérification des faits : jusqu'à 8 recherches web (10 $ / 1 000 recherches) + les tokens des pages lues, soit environ 0,10-0,20 $ par vidéo. Désactivable (`factcheck.enabled: false`).
- Images (Gemini `gemini-3.1-flash-image`, ~0,067 $ l'image en 1K) : une par personnage (1 à 4) et une par scène (10 à 16), soit 12 à 20 images, environ 0,80 à 1,35 $ par vidéo, plus les images redessinées. Une image n'est refaite que si son plan, le look d'un de ses personnages ou le modèle change.
- Clips MAGI-2 : 0,08 $ par seconde de vidéo générée, son coupé. Chaque scène demande un clip de 4 s minimum (durée de la scène + 0,3 s, arrondie à la seconde supérieure) : pour 13 scènes de 3 à 4 s, environ 55 à 60 s, soit **~4,50 à 5 $ par vidéo**, plus les clips refaits. Le coût exact est affiché avant de lancer la génération. Limites d'un compte WaveSpeedAI neuf : 5 créations par minute et 2 clips à la fois (les suivants attendent dans sa file) ; une recharge les relève.
- ElevenLabs : Eleven v4 est facturé 0,08 $ / 1 000 caractères via l'API (tarif de base). Une vidéo de 50 s ≈ 700-900 caractères. Avec un abonnement, le nombre de crédits consommés par caractère en v4 dépend de l'offre : vérifiez-le sur votre page de tarifs ElevenLabs.

### Images : un dessin animé aux personnages constants

Le script contient, en plus de la voix-off :

- `setting` (époque et lieu) et `palette` (`warm` : pêche, ocre, orange brûlé ; `cold` : bleus et gris avec une seule lumière chaude) ;
- `cast` : 1 à 4 personnages récurrents, chacun avec un `look` en anglais (âge, visage, coiffure, vêtements d'époque et un détail signature). Les personnes historiques réelles (`real_person: true`) sont dessinées en caricature stylisée, reconnaissables à leur costume et leurs attributs, jamais en portrait réaliste ;
- pour chaque scène, un `beat` (hook, context, stakes, turn, payoff) et un `shot` : l'image de départ (`frame`, en anglais, cadrage et pose), ce qui se passe pendant la scène (`motion`, en anglais), les personnages présents (`characters`), le mouvement de caméra (`camera`) et la lumière (`light`). Un script de l'ancien format, qui n'avait qu'une `action`, se lit comme sa `frame`, sans `motion`.

Le pipeline :

1. dessine chaque personnage une fois, en pied sur fond clair (`visuals/cast/<id>.png`) ;
2. génère l'image clé de chaque scène (`visuals/scene_03.png`) à partir du plan, en envoyant à Gemini les images des personnages présents : ils gardent le même visage et les mêmes vêtements d'un plan à l'autre (jusqu'à 4 personnages).

Le style de dessin (`visuals.style`) et le reste du prompt (palette, époque, « pas de texte à l'image ») sont ajoutés par le code : Claude n'écrit que ce qui change d'un plan à l'autre, et toutes les vidéos d'une page gardent le même style. Un prompt écrit à la main pour une scène ne remplace que ce qui est propre à cette image : le style commun, la palette, l'époque et le lieu sont toujours envoyés (#293). La fiche de scène montre le style commun, la description de l'image et le prompt complet envoyé à Gemini, avec « Copier ».

Les images se vérifient dans l'application (étape Images clés) ou dans le dossier `visuals/`. Pour changer une image :

```bash
video-gen regenerate output/2026-... visuals --scene 3   # redessiner la scène 3
```

Vous pouvez aussi modifier `shot` (une scène) ou `look` (un personnage, et donc tous ses plans) dans `script.json`, déposer votre propre image en `visuals/scene_03.png` ou `visuals/cast/<id>.png` (elle est conservée, et une image de personnage déposée à la main sert de référence aux plans suivants), ou supprimer `visuals/cast/<id>.png` pour redessiner un personnage et tous les plans où il apparaît.

Les légendes publiées indiquent « Illustrations générées par IA. » ; les images portent aussi le filigrane invisible SynthID de Google. `visuals.label` ajoute, si besoin, une mention visible sur chaque image.

Un run créé avant ce format (images d'archive) a des images rangées dans `visuals/archives/` au premier `resume`, et son script doit être réécrit : `video-gen regenerate output/<run> script`.

### Clips animés (MAGI-2)

Une fois les images clés validées, chacune devient la **première image** d'un clip muet généré par MAGI-2, le modèle vidéo de Sand AI (premier du classement image vers vidéo sans audio d'Artificial Analysis en décembre 2026).

Les clips passent par WaveSpeedAI. Sand AI ne peut plus être choisi (#452) : les clips déjà faits chez eux restent utilisés, et une tâche restée en attente n'est jamais relancée ailleurs sans votre demande.

Sur [WaveSpeedAI](https://wavespeed.ai/models/sand-ai/magi-2/image-to-video), créez une clé, faites une première recharge (la clé ne fonctionne pas avant), puis mettez-la dans `WAVESPEED_API_KEY`. L'image clé est d'abord envoyée sur le stockage de WaveSpeed (gratuit, effacé après 7 jours), puis son adresse sert de première image.

Dans la fiche d'une scène (étape Scènes, scène en « Clip IA »), « Réécrire l'animation avec Claude » propose un nouveau mouvement pour une scène (consigne facultative) : la proposition remplace le texte de l'animation dans le brouillon, et rien n'est enregistré avant « Enregistrer l'animation ». Le prompt d'animation est construit depuis le plan : même style que l'image, puis l'action de toute la scène (`shot.motion`) jouée à partir de l'image de départ (`shot.frame`) en une seule prise, mouvement de caméra du plan (`shot.camera`), pas de parole ni de texte. Un script sans `motion` (format précédent) garde l'ancien prompt, à petits mouvements (respiration, clignement, main, cheveux, tissu). `clips.motion_style` (`scene` par défaut, `legacy` pour comparer) choisit l'un des deux ; changer de réglage refait les clips concernés seulement à la demande.

```bash
video-gen animate output/<run>                      # générer les clips seuls, pour les regarder (clips/scene_03.mp4…)
video-gen animate output/<run> --scene 1 --scene 4  # animer seulement les scènes 1 et 4 ; les autres restent des images fixes
video-gen animate output/<run> --all                # animer toutes les scènes (annule la sélection)
video-gen regenerate output/<run> clips --scene 3   # (re)faire le clip de la scène 3 seulement : pratique pour essayer le modèle (~0,32 $)
video-gen regenerate output/<run> motion            # écrire le mouvement (shot.motion) des scènes qui n'en ont pas : Claude seul, aucune image ni clip
video-gen regenerate output/<run> motion -s 2 --force   # réécrire le mouvement de la scène 2, même celui écrit à la main
video-gen regenerate output/<run> motion -s 2 --hint "plus de foule" --propose   # proposition seule (rien enregistré), avec une consigne de 300 caractères au plus
video-gen animate output/<run> --model kling-v4.0    # animer avec un autre modèle (liste : clip_models.py) ; un clip déjà fait est gardé et réutilisé
video-gen regenerate output/<run> clips --scene 3 --model wan-3.0   # refaire explicitement la scène 3 avec wan-3.0 (seule cause de nouveau paiement)
video-gen assemble output/<run>                     # génère les clips manquants, puis assemble
```

Modèles d'animation disponibles (`--model`, prix relevés sur la page WaveSpeedAI de chaque modèle, en $ par seconde) : `magi-2` (défaut, 0,08), `kling-v4.0` (0,1413, 720p), `wan-3.0` (0,09, 720p, sans son), `minimax-h3` (0,04, 768p), `seedance-2.0-mini` (0,096, 720p, sans son). Les autres modèles image-to-video de WaveSpeedAI ne sont pas encore branchés. Aucun appel réel n'a été fait pour les nouveaux modèles : la première animation avec chacun doit être vérifiée.

- Les clips ne sont **jamais** générés par `generate` ni `resume` : ils coûtent ~5 $ par vidéo, et ne partent qu'après votre validation (`animate`, `assemble` ou `regenerate … clips`).
- **Choisir les scènes à animer** : `animate --scene N` (répétable) enregistre la sélection dans `clips/index.json` ; `animate --all` la retire. `assemble` et `resume` respectent cette sélection : une scène non sélectionnée reste une image fixe dans la vidéo et n'est jamais payée. Son clip, s'il existe, est gardé sur disque : le sélectionner à nouveau ne coûte rien. `regenerate clips --scene N` ajoute N à la sélection.
- Un clip n'est refait que si son image clé, son plan ou le modèle change, ou si la scène s'est tellement allongée que le clip ne la couvre plus même ralenti à 80 % (`clips.min_speed`). Un clip trop long est coupé ; un clip un peu court est ralenti, puis sa dernière image est tenue.
- Déposez votre propre clip en `clips/scene_03.mp4` : il est conservé.
- Le fournisseur facture chaque tâche acceptée, et la création n'est pas idempotente : le pipeline ne la renvoie jamais après une coupure ou une erreur serveur. L'identifiant de tâche est noté dans `clips/index.json` dès sa création ; si un clip n'est pas prêt après `clips.timeout_minutes`, relancez la même commande : la tâche est reprise, pas repayée.
- La légende publiée indique alors « Illustrations et animations générées par IA. ».
- Pour revenir aux images fixes (gratuit) : `clips.enabled: false`.

### Police et musique

- Les sous-titres utilisent **Titan One**, et **Playball** (calligraphie) pour le mot clé : blanc, sans animation, 3 au plus par nouvelle vidéo (`project.max_key_words`, `captions.emphasis_font`) ; Montserrat ExtraBold reste fournie (`captions.font: "Montserrat"`). Les polices (licence OFL) sont dans `assets/fonts/` et chargées directement par FFmpeg : rien à installer sur le Mac. Pour une autre police, déposez le fichier .ttf dans ce dossier et modifiez `captions.font`.
- **Musique de fond** : un petit catalogue de musiques **CC0** (libres de droits, sans mention obligatoire) est livré dans `assets/music/` (`catalog.json`, licences dans `LICENSES.md`). **Instrumental uniquement** : chaque morceau porte `vocals: false`, un morceau avec paroles (ou sans ce champ) est ignoré avec un avertissement, car des paroles chantées concurrencent la voix. Elle se choisit **par vidéo** à l'étape Montage (liste par ambiance, bouton ▶ pour écouter, « Aucune musique ») ou en ligne de commande : `video-gen assemble <run> --music <identifiant|mine|none>`. Sans choix, la musique par défaut est `assembler.music_default` (identifiant, `mine`, `none`) ; si ce réglage est vide, c'est « Ma musique » quand le fichier existe, sinon aucune musique. Un identifiant qui n'existe plus donne la musique par défaut avec un avertissement, jamais une erreur.
- **Dossier de musiques** (`assembler.music_folder`, Réglages › Montage, « Choisir… ») : chaque fichier (mp3, m4a, wav, flac, ogg ; dossier lui-même seulement, sans sous-dossiers ; 200 au plus) apparaît au Montage sous « Ma musique » et peut être la musique par défaut (identifiant `user:<nom du fichier>`, aussi pour `assemble --music`). Les fichiers sont **référencés, jamais copiés** : si le dossier est déplacé, ils ne sont plus trouvés (avertissement, musique par défaut utilisée). Chaque musique perso (dossier et « Ma musique ») est mesurée une fois (ffmpeg, résultat gardé dans `cache/loudness.json`) puis reçoit un **gain fixe** vers -20 LUFS (le niveau du catalogue), borné de -15 à +12 dB, sans compression et sans saturer. Rappel : **musique instrumentale conseillée ; une musique du commerce peut être signalée par YouTube (Content ID), vérifiez ses droits.** Le bouton ▶ est grisé pour un format que la fenêtre ne sait pas lire (Ogg avec Safari 15) ; la vidéo peut l'utiliser quand même.
- **Ma musique** : le fichier `assembler.music_path` (par défaut `assets/music/background.mp3`, ou importé dans les réglages) apparaît dans la liste sous « Ma musique » dès qu'il existe. Prenez une musique instrumentale (l'app le rappelle, sans rien bloquer) : l'app ne peut pas savoir si elle a des paroles.
- Le montage ajoute un fondu d'entrée (0,5 s) et un fondu de sortie (1,5 s, sur la fin de la vidéo), la musique reprend à `start_seconds` si le catalogue en donne un, elle est bouclée si elle est plus courte que la vidéo et baisse sous la voix. Elle ne change jamais la durée ni les coupes. `assembler.music_credit: true` ajoute « Musique : titre – artiste (CC0) » aux crédits et à la légende (désactivé : le CC0 n'exige rien).
- **Ajouter des musiques** : voir `assets/music/A_TELECHARGER.md` (télécharger à la main, vérifier « CC0 » sur la page du morceau, puis `python scripts/prepare_music.py` : coupe, normalise à -20 LUFS, MP3 128 kbit/s).

## Usage en ligne de commande (développement)

Les commandes ci-dessous font la même chose que l'application ; elles servent au développement et aux agents.

### Suggestion de thèmes

```bash
video-gen suggest
video-gen suggest -n 15 -s "rois et reines"
video-gen suggest --json
# Une vidéo avec son angle et son contexte : video-gen generate "…" --title "…" --angle "…" --context "…"
# Comparer l'ancien et le nouveau moteur (payant) : python scripts/eval_themes.py
```

### 1. Générer les assets (avec pause)

```bash
video-gen generate "Sujet du fait insolite"
video-gen generate "Sujet" --brief "Angle : insister sur le sandwich"   # angle ou contexte (facultatif)
```

`--duration MIN-MAX` (en secondes, de 20 à 90, 40 s d'écart au plus ; ex. `--duration 50-70`) donne à cette vidéo sa propre durée, enregistrée dans le run, avec un nombre de scènes qui la suit (une scène de 3 à 4 s). Sans elle, `project.target_duration_seconds` et `project.scene_count` s'appliquent. `video-gen regenerate RUN script --duration 70-80` réécrit le script pour une autre durée. Dans l'app, l'étape Script propose « Réécrire en X s » quand le sujet ne tient pas (confirmation du coût, avec le nombre de scènes et le coût des images et des clips que cette durée entraîne).

`--brief` (1 000 caractères au plus) donne à Claude une piste à suivre pour écrire le script. Elle est enregistrée dans le run (`manifest.json`) et reprise à chaque `regenerate script`. Ce n'est pas un fait : il passe ensuite par la vérification. Une accroche proposée n'est qu'une inspiration, les règles du format (12 mots, pas de date complète) restent prioritaires. Le nom du dossier du run ne dépend que du sujet.

Le pipeline crée un dossier `output/{date}_{heure}_{sujet}/` contenant :
- `manifest.json` (état de chaque étape)
- `script.json` (avec, par scène, les affirmations factuelles à vérifier, plus la description et les hashtags de publication)
- `factcheck.md` / `factcheck.json` (verdict et sources pour chaque affirmation)
- `voice.mp3` (et `voice/scene_XX.mp3`, une piste par scène)
- `timeline.json` (début, durée et mots minutés de chaque scène)
- `visuals/` (`cast/` : un dessin par personnage ; une image clé par scène  ; `index.json` : ce qui a servi à générer chaque image)
- `credits.txt` (mention des images générées, reprise dans la légende publiée)
- `captions.ass`

Puis il s’arrête pour validation.

**Valider étape par étape.** Pour ne payer la voix et les images qu'après avoir accepté le script, avancez d'une étape à la fois :

```bash
video-gen generate "Sujet" --until script        # le script seul
video-gen validate output/<run> script           # vous l'avez relu
video-gen resume output/<run> --until factcheck  # puis la vérification des faits…
```

**Débloquer après un bug** : `video-gen validate output/<run> <étape> --force` valide l'étape et toutes les précédentes bloquées, et les liste. Le forçage **ne répare rien** et ne change pas le cache (relancer une étape forcée peut la refaire, et la payer). Il tient tant que les fichiers de l'étape et de ses dépendances ne changent pas ; une validation normale ou une réouverture l'enlève. Des faits jugés faux demandent toujours `--accept-factcheck` ; une étape jamais produite est refusée, sauf `assemble`, qui est alors seulement débloqué. L'app affiche « validée de force » et n'a pas de bouton pour forcer.

Les étapes, dans l'ordre : `script`, `factcheck` (vérification), `voice` (voix et sous-titres), `mood` (ambiance, à valider seulement), `cast` (personnages), `keyframes` (images clés), puis `clips` (animation, payante, par `animate`), `assemble` (montage) et `publish`. `--until` s'arrête **après** l'étape demandée et ne change aucune clé de cache ; sans `--until`, rien ne change (tout est enchaîné jusqu'à la pause avant l'animation). `validate RUN ETAPE` enregistre votre validation dans le manifeste ; elle refuse si une étape précédente n'est pas validée ou si l'étape n'est pas faite (`--accept-factcheck` pour maintenir un texte dont des affirmations sont jugées fausses). Une étape validée repasse **« à revalider »** seulement si ses fichiers ont changé (image déposée à la main, texte modifié) ou si un `resume` la referait ; rouvrir ou revalider une étape sans rien changer n'invalide rien. `video-gen status --json` donne l'état de chaque étape (`stages`).

### Tout faire d'une traite

Dans l'application : sur « Nouvelle vidéo », **Tout faire d'une traite** (à côté de « Créer la vidéo ») ; sur une vidéo pas encore assemblée, **Terminer d'une traite** en haut de sa page. Une seule confirmation donne le prix par étape et au total ; ensuite la page suit l'étape en cours et le coût réel (en rouge au-delà du maximum prévu, sans arrêter). « Arrêter » garde tout ce qui est fait, et « Reprendre d'une traite » continue avec le devis de ce qui reste. À la fin, « Vidéo non relue » liste ce qu'il faut revoir ; « Publication » ne s'ouvre que si cette vidéo est affichée, sinon la liste des vidéos la signale.

En ligne de commande :

```bash
video-gen generate "Le sujet" --auto   # du sujet à la vidéo assemblée
video-gen auto output/<run>            # à partir de la première étape non passée
```

Toutes les étapes s'enchaînent **sans arrêt pour relire**, et chacune est payée comme d'habitude. Aucun clip n'est animé et rien n'est publié. Les étapes passées ainsi sont notées « fait automatiquement, non relu » : regardez la vidéo avant de la publier.

- Une étape en échec est tentée une seconde fois (sauf clé manquante ou compte sans crédit). Les clés nécessaires sont vérifiées avant toute dépense.
- Un fait jugé faux est réécrit, la cohérence du récit est contrôlée, puis les scènes modifiées sont revérifiées. Si le récit ne tient pas ou si le fait reste faux, tout s'arrête avant la voix et les images.
- `auto.json`, dans le dossier de la vidéo, dit où la chaîne en est, ce qu'elle a coûté par rapport au devis et ce qu'il faut revoir (accroche, dessin refusé, fait douteux, titres en échec…).
- Après un arrêt ou un plantage, relancez la même commande : rien de déjà fait n'est repayé, et vos choix (validations, accroche, images déposées, clips) sont gardés.

Sur un Mac, la mise en veille est empêchée pendant la chaîne (`caffeinate`) ; gardez-le ouvert et branché.

### 2. Validation et corrections

**Vérification des faits.** Juste après le script, chaque affirmation est vérifiée sur le web et classée *confirmé*, *douteux*, *faux* ou *non vérifié* (détails et sources dans `factcheck.md`). Si une affirmation est jugée fausse, le pipeline s'arrête **avant** la voix : corrigez `script.json` puis `video-gen resume`, ou, si vous maintenez le texte, `video-gen resume output/<run> --accept-factcheck`. La vérification n'est relancée que si le texte ou les affirmations changent, et seules les scènes modifiées sont revérifiées (les autres gardent leur verdict ; `regenerate … factcheck` refait tout).

Consultez le guide ci-dessous. Pour corriger :

- **Modifier le texte ou le plan (`shot`) d'une scène, ou le `look` d'un personnage** : éditez `script.json`. Au prochain `resume` ou `assemble`, seules les scènes modifiées sont refaites. Exception : la voix ElevenLabs est refaite en entier dès qu'une scène change, pour garder une intonation continue (~800 caractères).
- **Remplacer une image** : déposez votre fichier sous `visuals/scene_03.png` (ou `.jpg`), ou `visuals/cast/<id>.png` pour un personnage. Il est conservé tel quel.
- **Forcer une régénération** :

```bash
video-gen regenerate output/<run> visuals --scene 3   # redessiner la scène 3
video-gen regenerate output/<run> voice --scene 0 --scene 4
video-gen regenerate output/<run> script              # nouveau script complet
video-gen regenerate output/<run> factcheck           # relancer la vérification
```

- **Après une erreur** (quota, réseau…) : corrigez puis `video-gen resume output/<run>`. Ce qui a déjà réussi est réutilisé.
- **Voir l'état d'un run** : `video-gen status output/<run>` (`--json` pour l'état complet : étapes, publications, liste de validation, coût estimé des clips).
- **Un run à la fois** : chaque commande qui modifie un run (`generate`, `resume`, `regenerate`, `animate`, `assemble`, `validate`) prend un verrou (`run.lock` dans le dossier du run). Une deuxième commande lancée sur le même run pendant ce temps s'arrête aussitôt (« Ce run est déjà en cours de traitement ») : aucune tâche payante n'est créée deux fois. Le verrou est libéré à la fin de la commande, même après une erreur ou un arrêt brutal.

### 3. Assembler la vidéo finale

```bash
video-gen assemble output/<run>
```

`assemble` applique d'abord les modifications en attente, génère les clips manquants (payants, voir « Clips animés »), puis `final.mp4` dans le même dossier.

### 4. Publier

La publication est **assistée** : l'application ne publie rien elle-même. Voir « Publier une vidéo » ci-dessous.

## Publier une vidéo

Depuis la page d'une vidéo assemblée, la section « Publier à la main » montre une carte par plateforme (YouTube Shorts, TikTok, Instagram Reels) :

- **Copier** : titre, description ou légende (hashtags et mention IA compris), avec la longueur et la limite de la plateforme (vérifiées le 11 décembre 2026 : YouTube 100 caractères pour le titre et 5 000 pour la description, TikTok 2 200, Instagram 2 200 et 30 hashtags). Un texte trop long donne un avertissement, jamais un blocage. Sur YouTube, `#Shorts` est ajouté à la description.
- **Afficher dans le Finder** : montre `final.mp4` pour le glisser dans la page d'envoi.
- **Ouvrir la page d'envoi** : YouTube Studio, TikTok Studio ou Instagram dans votre navigateur.
- Un petit **rappel** à cocher (jamais bloquant) : déclaration de contenu généré par IA (« Altered content » sur YouTube, « Contenu généré par l'IA » sur TikTok, « Info IA » sur Instagram), format vertical, couverture, visibilité « Public », et sur YouTube « non conçue pour les enfants ». Les libellés exacts des options changent : vérifiez-les dans la plateforme.
- **Marquer comme publiée** (avec le lien de la publication, facultatif, vérifié selon le domaine : youtube.com ou youtu.be, tiktok.com, instagram.com, en https) puis **Annuler** en cas d'erreur de clic. L'étape Publication est validée dès qu'une plateforme est marquée.
- **Couverture** : l'app propose l'image clé où un personnage est en gros plan (sinon l'accroche), l'exporte en 1080×1920 (`cover.png`) et vous laisse en choisir une autre.

Pourquoi pas d'envoi par API : YouTube verrouille en privé, sans appel, les vidéos envoyées par un projet API non audité ; TikTok refuse en revue les applications à usage personnel ; Instagram exige un compte professionnel relié à une Page et un jeton à renouveler tous les 60 jours. L'envoi à la main prend une minute et ne casse jamais.

Si vous aviez connecté des comptes avant cette version, l'app ne supprime rien : les jetons restent dans `~/Library/Application Support/Video Generator/secrets/` (ou `secrets/` du dossier de travail) et, pour les clés TikTok et Instagram, dans le trousseau macOS (Trousseau d'accès, entrées « Video Generator »). Vous pouvez les supprimer à la main.

## Guide de validation humaine

Avant de lancer l’assemblage, vérifiez :

1. **Script** (`script.json`)
   - Faits historiquement corrects (relire `factcheck.md`, surtout les points douteux)
   - Hook fort dans les 3 premières secondes : l'image la plus étrange, sans date
   - Langage naturel et engageant
   - Durée estimée 35-50s

2. **Voix** (`voice.mp3`)
   - Prononciation correcte
   - Rythme et pauses naturelles
   - Pas de coupures bizarres

3. **Visuels** (étape Images clés, ou dossier `visuals/`)
   - Chaque image clé montre ce que dit la voix
   - Les personnages gardent le même visage et les mêmes vêtements d'un plan à l'autre
   - Pas de texte ni de logo dans les images
   - Les personnes réelles sont caricaturées, pas dessinées en portrait réaliste

4. **Après `animate`** (`clips/`)
   - Les personnages gardent leur visage pendant tout le clip
   - Pas de texte ni de bouche qui parle

5. **Sous-titres** (`captions.ass`)
   - Synchronisation correcte
   - Texte lisible (gros, contraste)
   - Style kinetic meme respecté

6. **Durée totale**
   - Cible 35-50 secondes

### Validation par scène (facultative)

Chaque scène a trois parties qu'on peut valider (facultatif, #481) : `image`, `animation`, `montage` (état calculé sans réseau, raison en français quand une partie est à revalider, animation « ignorée » pour une scène non animée). Les validations vivent dans `manifest.json` > `scene_validations` ; un run sans ce champ garde ses états. Ces validations ne changent ni les étapes ni les prix : `keyframes` et `clips` disent seulement « complet ou non » et ne bloquent jamais la suite ; `assemble` demande une image par scène. Chaque scène affiche aussi son coût (`cost_usd`, `cost_by_step`). Routes gratuites : `POST /api/runs/{run}/scenes/{index}/{part}/validate` et `…/reopen`. L'écran arrive avec les tickets suivants de la série.

### Aperçu d'une scène

`video-gen preview <run> <scène>` (scène à partir de 0) rend une scène seule — image ou clip dans le schéma, et voix, sans musique — dans `segments/preview_NN.mp4` : gratuit et bien plus rapide que la vidéo entière. Le segment vidéo de la scène est gardé en cache (`segments/`) tant que rien de ce qui le dessine ne change. L'assemblage final se fait à partir de ces scènes rendues : changer une scène ou la musique ne refait que ce qui change.

### Réglages par scène (moteur et API)

Pour chaque scène : modèle et durée de l'animation (`PUT /api/runs/{run}/clips/scenes/{index}`, gratuit, avec avertissements de clip trop court ou de surcoût). Le plan payant d'une animation détaille le coût par scène. Un clip déjà fait n'est jamais refait ni repayé par un simple changement de choix.

## Structure du projet

Voir `agent.md` pour l’architecture détaillée.

## Variables d’environnement

Voir `.env.example`.

## Développement

```bash
# Lancer avec logs détaillés
LOG_LEVEL=DEBUG video-gen generate "test"

# Mode machine (utilisé par l'application Mac) : une ligne JSON par événement sur la sortie standard
video-gen worker --settings-json reglages.json generate "sujet"

# Application en développement (pip install -e ".[dev,app]")
(cd frontend && npm ci && npm run build)      # compile le front servi par le serveur local
video-gen app                                 # fenêtre (Mac) ; --browser : navigateur ; --headless : URL + jeton en JSON
(cd frontend && npm run dev)                  # front à chaud, avec video-gen app --headless --port 8765
# Après une modification de l'API : régénérer les types TypeScript (la CI vérifie qu'ils sont à jour)
(cd frontend && npm run gen:openapi && npm run gen:types)
(cd frontend && npm run lint && npm run typecheck && npm test)

# Vérifications (aussi lancées par la CI GitHub Actions sur chaque PR)
ruff check . && ruff format --check .
mypy
pytest -q -n auto            # tout, en parallèle (pytest-xdist)
pytest -q -n auto -m "not slow"  # boucle rapide : saute les tests de plus d'une seconde (la CI les lance tous)
```

## Suivi des coûts

Chaque appel facturable est enregistré : script, vérification des faits et suggestions (Claude, tokens et recherches web), voix et extraits de voix (ElevenLabs, caractères facturés lus dans l'en-tête `character-cost` de la réponse), images (Gemini, images générées et tokens), clips (MAGI-2, secondes demandées, enregistrés **à la création de la tâche** et une seule fois même si la tâche est reprise). Aucun de ces services n'indique de prix dans sa réponse : le montant est la quantité facturée × la grille `pricing` de `config/settings.yaml` (« calculé d'après le tarif ») ; si un service renvoie un jour un prix, il est pris en priorité (« indiqué par l'API »).

- Une ligne par appel dans `output/<run>/costs.jsonl` (le fichier voyage avec le run), ou dans `costs.jsonl` à la racine du dossier de travail pour les appels hors run (suggestions de thèmes, extraits de voix).
- Page **Coûts** de l'application : mois en cours en € et en $ par rapport au budget mensuel (`pricing.monthly_budget_eur`, 50 € par défaut), répartition par service, total par vidéo, liste des appels filtrable (période, vidéo, service, étape) avec la quantité brute, export CSV (séparateur `;`, virgule décimale). Le coût total d'un run s'affiche aussi dans la liste des vidéos.
- **Dépenses par mois** (#131) : en haut de la page Coûts, un graphique de l'année civile (janvier à décembre) en euros, chaque barre découpée par service (couleur fixe + légende), avec la cible mensuelle (`pricing.monthly_budget_eur`, 50 €) en ligne pointillée. Un mois au-dessus de la cible a un contour rouge et son total écrit en rouge ; le mois en cours est en gras, les mois futurs sont vides. Les flèches ◀ ▶ parcourent les années déjà dépensées. Mois en heure locale comme le « mois en cours » ; taux de change actuel appliqué à tout l'historique ; les usages des clés hors de l'app et les abonnements ne sont pas comptés.
- Bloc **Soldes** en haut de la page Coûts (#125) : ce qu'il reste chez chaque fournisseur. **ElevenLabs** et **WaveSpeedAI** : solde **réel**, lu avec les clés déjà enregistrées (ElevenLabs : caractères restants, barre « utilisé / limite », date de remise à zéro ; une clé à permissions restreintes peut refuser cette lecture). **Claude** et **Gemini** : solde **estimé**, car aucune API ne donne le solde de crédits : saisissez une fois le « solde lu sur la console » (lien « Ouvrir la console »), l'app retranche les coûts enregistrés depuis. Les appels faits avec la même clé hors de l'app ne sont pas comptés ; une saisie de plus de 30 jours est signalée. **Clé Admin Claude (facultative)** : remplace l'estimation par les dépenses réelles (rapport de coûts, lecture seule). Il faut une organisation Console : l'API Admin n'existe pas pour un compte individuel, et l'API « Analytics » plus récente est réservée à Claude Enterprise. Le rapport est découpé par jour UTC : le jour de la saisie est compté d'après le journal de l'app. Un ordre de grandeur en « vidéos restantes » apparaît après 3 vidéos payées. Lecture gratuite (jamais enregistrée dans les coûts), mise en cache 5 minutes, bouton « Actualiser ».
- **Alerte de solde bas** : dans la fenêtre de confirmation d'une action payante, un avertissement apparaît si le coût prévu dépasse le solde connu (réel ou estimé). Jamais bloquant ; sans solde connu, aucune alerte.
- Le taux `pricing.usd_to_eur` est saisi à la main (aucun service appelé pour le mettre à jour).
- Les montants peuvent différer de la facture réelle (arrondis, caractères inclus dans l'abonnement ElevenLabs, changement de tarif) : comparez de temps en temps avec les tableaux de bord de facturation de chaque service (liens en bas de la page Coûts).

## Construire l'application

Le workflow `.github/workflows/release.yml` tourne sur `macos-15-intel` (la version est changée par le workflow lui-même, #210). Il compile le front, télécharge ffmpeg/ffprobe d'evermeet.cx (signature GPG vérifiée à chaque build), construit l'app avec PyInstaller (`packaging/video_generator.spec`), la signe « ad hoc », lance le test de fumée (`packaging/smoke_test.py` : pas de `.env` ni de `settings.yaml` dans l'app, serveur qui répond, outils trouvés sans `PATH`, mode worker), teste la mise à jour si elle a pu changer, puis publie le zip dans une Release. Trois façons de le lancer :

- **Actions › Release (app Mac) › Run workflow**, branche `main`, avec `bump` (`patch` par défaut, `minor` ou `major`) ou une `version` exacte `X.Y.Z` (elle l'emporte), **case « Publier une release » cochée** : le workflow calcule la version, vérifie en une minute que `vX.Y.Z` n'existe pas et que la section « Non publié » de `CHANGELOG.md` n'est pas vide, change la version aux cinq endroits (`__init__.py`, `pyproject.toml`, `package.json`, `package-lock.json`, `openapi.json`) et date le CHANGELOG **dans son dossier de travail**, construit l'app, lance le test de fumée, puis, **seulement si tout a réussi**, pousse un commit « Release X.Y.Z » (par `github-actions[bot]`, sans `--force`) sur `main` et crée la Release `vX.Y.Z` sur ce commit avec le zip. Si `main` a avancé pendant la construction, le push est refusé : « `main` a changé pendant la construction : relancez la release » ; aucune Release n'est créée.
- **Même chose, case décochée = répétition** : même calcul et même construction, le diff du changement de version est affiché dans le journal, le zip reste un artefact temporaire ; rien n'est poussé, ni tag ni Release. **Lancez toujours la répétition avant la vraie release** (et pour tester une PR).
- **Test de mise à jour** (`packaging/update_e2e.py` : mise à jour, retour automatique, retour par le bouton) : lancé seulement si le code de la mise à jour ou de la fabrication de l'app a changé depuis la dernière version (liste dans `scripts/needs_update_test.py`), ou avec la case « Tester la mise à jour même si rien n'a changé ». Un échec bloque la publication. Compter environ 15 minutes au lieu de 8 ; le résumé du run dit s'il a eu lieu et pourquoi. **Il ne tourne plus sur les PR** : une PR peut casser la mise à jour sans que rien ne le montre avant la release (les tests unitaires de `self_update` et de `swap.sh` restent dans la CI).
- **Case « Sauter les tests de l'app »** : ni le test de fumée ni celui de mise à jour ; un avertissement est écrit dans le journal et la version est marquée « non testée ». Une app cassée peut être publiée : à réserver aux cas où un test lui-même est en cause.
- **Reprise** : `version` égale à la version déjà dans le code, sans tag ni Release : publie depuis `main` sans nouveau commit (après un échec entre le push et la Release).
- **Tag `v*`** (version identique au tag, voie de secours) : build, test de fumée, Release avec le zip, sans changement de version.

Procédure pour publier une version : 1) les PR ajoutent leurs entrées sous « Non publié » dans `CHANGELOG.md` et **ne changent pas la version** ; 2) Actions › Release (app Mac) › Run workflow sur `main` (répétition d'abord, puis case « Publier une release » cochée). Le commit de version fait avec `GITHUB_TOKEN` ne déclenche aucune CI : `scripts/bump_version.py --check` tourne avant le push, et un test (`tests/test_version_coherence.py`) vérifie que les cinq versions concordent. Si `main` reçoit un jour une protection de branche, autorisez le robot `github-actions[bot]` à la contourner.

Cache : ffmpeg/ffprobe (zips et signatures) et les paquets pip sont mis en cache. Un cache inutilisé pendant 7 jours est effacé par GitHub, et un cache créé lors d'un build lancé depuis un tag n'est pas réutilisable par les autres builds. Dans ces cas, le workflow retélécharge simplement, toujours avec vérification de la signature.

**Plan B** : `macos-15-intel` est le dernier runner Intel de GitHub et doit disparaître en **août 2027**. Ensuite : construire sur un runner Apple Silicon avec un Python x86_64 lancé sous Rosetta (`arch -x86_64`), ou lancer les mêmes étapes une fois sur le Mac Intel lui-même (Python 3.15 de python.org, Node depuis nodejs.org, sans Homebrew).

Licences : ffmpeg/ffprobe sont sous GPL v3 (voir `packaging/THIRD_PARTY.md`, copié dans l'app).

## Licence

MIT

**Les trois premières secondes (#191).** La phrase d'ouverture s'affiche en entier dès la première image (3 lignes au plus ; la police rétrécit jusqu'à 70 % pour une longue phrase, sinon un avertissement), le mot dit se colore. La première scène est jouée par le moteur 2D avec l'action déjà en cours à la première image (main déjà en mouvement, yeux qui s'ouvrent, personnage déjà dans le cadre…) ; un clip IA reste un choix payant, confirmé. Des avertissements signalent une première scène de plus de 4 s ou plus de 0,2 s de silence avant le premier mot (réglages, pas des résultats d'étude : voir `docs/attention-sources.md`, R19). L'ancienne option « titre à l'écran » est retirée : elle répétait la voix.
