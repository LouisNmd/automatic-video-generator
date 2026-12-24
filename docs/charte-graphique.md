# Charte graphique « Studio pro » (#411)

Une app de travail sur des images : un gris neutre autour d'elles, une seule couleur d'action, des panneaux à
en-tête, peu de tailles. La page **`#/composants`** (aucun lien dans l'app : tapez l'adresse) montre chaque composant
dans chacun de ses états. `frontend/src/guard.test.ts` et `contrast.test.ts` figent les règles.

## Jetons

Ils sont dans les deux blocs `:root` de `frontend/src/tokens.css`, seuls endroits où une couleur s'écrit. Les écrans
sont mis en page par `styles.css`, les composants partagés par `ui/ui.css`.
Clair ou sombre suit macOS.

| Jeton | Clair | Sombre | Rôle |
|---|---|---|---|
| `--bg` | #d9d9dc | #131316 | fond |
| `--panel` | #ececee | #1f1f24 | panneaux |
| `--side` | #c9c9cd | #19191d | menu, en-tête de panneau |
| `--text` / `--muted` | #1c1c20 / #4f4f57 | #e9e9ee / #a0a0aa | texte, texte secondaire |
| `--line` / `--line-strong` | #bcbcc2 / #a5a5ac | #303038 / #44444e | séparateur, bordure de bouton |
| `--field` / `--field-line` | #fafafa / #74747c | #121215 / #7f7f8a | champ, sa bordure |
| `--accent` / `--on-accent` | #c2410c / #ffffff | #fb923c / #1b1a2b | action principale, texte posé dessus |
| `--accent-text` / `--accent-soft` | #a03508 / #f6d9c8 | #ffb77c / #3d2c1f | lien, sélection |
| `--ok` / `--ok-soft` / `--on-ok` | #11652f / #e3f3e6 / #ffffff | #62d88a / #20392b / #12261a | réussi |
| `--warn` / `--warn-soft` | #8f4205 / #ffedd0 | #ffc35a / #42351f | à revoir |
| `--err` | #b01b1b | #ff9a9a | échec, suppression |

- Texte : contraste d'au moins 4,5:1 sur son fond ; bordure de champ : 3:1.
- Texte de 13 px ; tailles 12, 13, 15, 20 et aucune autre ; graisses 400, 600, 700. Exception : un long texte à
  relire (script, accroche) en 15 px.
- Espacements 4, 8, 12, 16, 24. Rayons 4 px (contrôles), 6 px (panneaux), 999 px (pastilles).
- Hauteurs : bouton 30 px, petit bouton 26 px, champ 32 px.
- Aucune ombre, sauf les fenêtres et les menus flottants. Police du système, aucune ajoutée.
- Niveaux, de bas en haut : `--z-content`, `--z-bar` (barre d'action), `--z-menu`, `--z-modal` (fenêtres, rendues à
  la racine du document). Aucun `z-index` en chiffre hors de `tokens.css`.
- Le fond derrière une image reste neutre ; rien ne la couvre ni ne la teinte.

## Composants (`frontend/src/ui/`)

| Composant | Quand |
|---|---|
| `Button` | toute action. `primary`, `default`, `quiet` (action secondaire sans cadre), `danger` ; `size="small"` ; `busy` |
| `Spinner` | une lecture en cours, seule ou avec « Chargement… » |
| `LinkButton` | action écrite dans le texte (une vraie adresse reste un `<a>`) |
| `TextInput`, `NumberInput`, `Select`, `TextArea`, `Slider` | saisie, dans un `Field` qui lui donne titre, aide et erreur |
| `Checkbox`, `Radio` | choix, avec `label` |
| `FileButton` | choisir un fichier du Mac |
| `Panel` | un bloc d'écran : en-tête à titre, badge ou action à droite |
| `Disclosure` | ce qui ne sert pas au premier regard |
| `Badge` | un état court (`neutral`, `ok`, `attention`, `error`) ; `solid` sur une image |
| `Notice` | un message dans l'écran ; `error` est annoncé tout de suite |
| `Dialog` | toute fenêtre : focus gardé dedans, Échap, focus rendu |
| `Tile` | une vignette à choisir |
| `Table` | un tableau de chiffres ou de réglages |
| `EmptyState` | rien à montrer encore, et comment commencer |

## À faire, à ne pas faire

- Une seule action `primary` par écran.
- Un clic qui attend une réponse le montre : `onClick` rend la promesse de l'appel (jamais `void`), et `Button`
  affiche le rond après 200 ms, sauf pendant qu'une confirmation attend la personne. `busy` pour une tâche de la vidéo.
  Le bouton s'élargit alors à droite pour le rond (un lien garde une marge à côté de lui).
- Un bouton payant affiche son prix.
- `danger` seulement pour supprimer.
- Un état ne se dit jamais par la couleur seule : un mot ou une forme l'accompagne.
- Ne pas écrire `<button>`, `<input>`, `<select>`, `<textarea>` ou `role="dialog"` hors de `ui/`, ni une couleur
  hors des jetons. Exception (nommée et expliquée dans `guard.test.ts`) : les repères posés sur une image
  (`.mark-dot`). Les graphiques SVG prennent les jetons.
- Un composant manque : l'ajouter dans `ui/`, sur `#/composants` et ici.

## Safari 15 (macOS 12)

Pas de `color-mix()`, `:has()`, `@container`, `@layer` ni d'imbrication (`compat.test.ts`). Un `input[type=range]`
se dessine avec `-webkit-slider-runnable-track` et `-webkit-slider-thumb`.

## Graphiques

Le graphique des coûts prend les jetons `--chart-…` (un par service payant) ; un nouveau service en ajoute un.

## Garde

Tous les écrans sont passés aux composants (#412, #413) : `guard.test.ts` refuse tout contrôle, fenêtre ou couleur
écrits à la main, une taille de texte ou un rayon hors de la charte.
