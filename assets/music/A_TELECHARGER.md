# Musiques à ajouter (CC0 uniquement)

Le catalogue est **vide** dans cette version : l'application affiche « Aucune musique disponible » et la vidéo se
monte sans musique (ou avec « Ma musique » si vous en avez importé une). Les sites de musique ne sont pas
joignables depuis l'environnement où le code a été écrit : les morceaux sont à télécharger à la main.

## Règle de licence

Seule la licence **CC0** est acceptée (pas de CC BY, pas de Pixabay, pas de YouTube Audio Library). La licence se lit
**sur la page de chaque morceau**, pas seulement sur la page de l'artiste : la page d'artiste de HoliznaCC0 sur
Free Music Archive ne l'affiche pas morceau par morceau.

## Règle : instrumental uniquement

Un morceau **avec paroles** est refusé (des paroles chantées concurrencent la voix et gênent la compréhension, voir `docs/attention-sources.md`). Écoutez chaque morceau en entier avant de mettre `vocals_verified` à `true` dans `plan.json` : sans cela, `prepare_music.py` l'ignore. Le catalogue porte `vocals: false` pour chaque morceau ; une entrée avec `vocals: true` ou sans ce champ n'est pas proposée.

## Morceaux proposés (HoliznaCC0, Free Music Archive)

Voir `plan.json` : identifiants, humeur proposée, durée d'origine. Les humeurs sont des **suppositions d'après les
titres et les albums** : à confirmer à l'écoute, ainsi que l'absence de voix. Il faut 6 à 8 morceaux sur 4 humeurs
(mystère, tension, léger et curieux, épique) ; l'humeur « épique » n'a pas encore de candidat : à chercher dans les
autres albums de l'artiste.

## Marche à suivre

1. Ouvrir la page du morceau, vérifier « CC0 » et noter l'adresse exacte de la page.
2. Télécharger le MP3 dans `assets/music/_originaux/` (dossier ignoré par git), sous le nom `original` de `plan.json`.
3. Dans `plan.json`, mettre l'adresse de la page dans `url`, `license_verified` à `true`, et `vocals_verified` à `true` après écoute (aucune voix chantée).
4. `python scripts/prepare_music.py --list`, puis `python scripts/prepare_music.py` : coupe à 2 min 30 maximum,
   normalise à -20 LUFS, encode en MP3 128 kbit/s, réécrit `catalog.json` et `LICENSES.md`.
5. Écouter les morceaux dans l'étape Montage, choisir la musique par défaut (`assembler.music_default`).
