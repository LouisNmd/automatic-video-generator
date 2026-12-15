# Registre des sources des règles d'attention

**Règle de qualité : aucune règle d'attention sans source, et aucun chiffre non sourcé dans les prompts.**
Par exemple, le mythe des « 8 secondes d'attention, moins qu'un poisson rouge » ne vient d'aucune étude : il ne doit
apparaître ni dans `prompts/`, ni dans `config/settings.yaml`.

Chaque règle d'attention du prompt (`prompts/script_system.txt`) et des réglages (`config/settings.yaml`) porte un
renvoi `[R1]`… vers une ligne de ce tableau, ou la marque `[hypothèse]` quand aucune source n'existe. Dans le prompt, ces
renvois sont des lignes qui commencent par `;;` : elles sont retirées avant l'envoi à Claude
(`script_generator.strip_prompt_comments`), le texte reçu par le modèle est donc inchangé. Un test vérifie que chaque
renvoi existe ici.

Niveaux de preuve : **A** méta-analyse · **B** étude isolée ou de laboratoire · **C** donnée de plateforme ou d'industrie ·
**Norme** : exigence d’une norme publique (sécurité), pas une étude d’attention · **Hypothèse** : aucune étude trouvée, règle gardée par choix éditorial et à tester sur nos propres vidéos.

| Renvoi | Règle actuelle | Niveau | Source | Limite |
|---|---|---|---|---|
| R1 | Hook de 12 mots maximum dans les 3 premières secondes | C | Facebook / Nielsen : 47 % de la valeur d'une vidéo mobile se joue dans les 3 premières secondes ([Marketing Dive](https://www.marketingdive.com/news/facebook-offers-tips-for-converting-tv-ads-to-mobile/448510/)) | Donnée de plateforme sur des publicités, pas sur des vidéos organiques ; les « 12 mots » sont une traduction de la durée en débit de voix |
| R2 | Une question ouverte par le hook, une boucle ouverte avant le retournement, une chute qui répond | Théorie + B | Loewenstein 1994 (écart d'information) ; Gruber et al. 2014, *Neuron* ([PMC4252494](https://pmc.ncbi.nlm.nih.gov/articles/PMC4252494)) | Effets mesurés en laboratoire sur des questions de culture générale, pas sur des vidéos courtes |
| R3 | Chute forte, rien après | B | Fredrickson & Kahneman 1993, règle pic-fin ([PDF](https://bear.warrington.ufl.edu/brenner/mar7588/Papers/fredr-kahneman-jpsp1993.pdf)) | Porte sur le souvenir d'une expérience, pas sur le fait de rester jusqu'au bout |
| R4 | Mot clé `emphasis` | A | Noetel et al. 2022, principe de signalisation ([ACU](https://acuresearchbank.acu.edu.au/item/8zqy4/multimedia-design-for-learning-an-overview-of-reviews-with-meta-meta-analysis)) | Méta-analyse sur la vidéo pédagogique |
| R5 | L'image montre ce que dit la voix, au même moment | A | Noetel et al. 2022, principe de contiguïté temporelle (même source que R4) | Idem |
| R6 | Ton oral, naturel | A | Noetel et al. 2022, principe de personnalisation (même source que R4) | Idem |
| R7 | Sous-titres incrustés | C | Verizon / Publicis 2019 : 69 % des spectateurs regardent sans le son en public ([Streaming Media](https://www.streamingmedia.com/Articles/News/Online-Video-News/80-of-Video-Caption-Users-Arent-Hearing-Impaired-Finds-Verizon-131860.aspx)) | En tension avec le principe de redondance (Mayer) : texte et voix identiques peuvent surcharger |
| R8 | Une scène de 3 à 5 s, une vidéo de 35 à 50 s, des mots de relance toutes les 3 ou 4 scènes | Hypothèse | Aucune étude trouvée sur un rythme ou une durée optimale pour des vidéos courtes organiques | À mesurer sur nos statistiques (voir les tickets de suivi) |
| R9 | Riser avant le premier `turn` | A/B | Frontières d'événements : Swallow, Zacks & Abrams 2009 ([PMC2819197](https://pmc.ncbi.nlm.nih.gov/articles/PMC2819197)) | Le riser lui-même n'est pas testé : on marque une frontière du récit. Les whooshs automatiques par défaut sont aussi posés aux seuls changements d'étape du récit (`assembler.sfx.whoosh_on: beats`, #158) ; le whoosh lui-même reste une hypothèse |
| R10 | Musique instrumentale uniquement (#107), basse, qui baisse sous la voix (ducking) | A/B | Une musique avec paroles nuit à la compréhension ([PMC10162369](https://pmc.ncbi.nlm.nih.gov/articles/PMC10162369/)) | Niveau exact de la musique (`music_volume`) : hypothèse, réglé à l'oreille |
| R11 | Vérification des faits bloquante | A | Effet de vérité illusoire, Pennycook et al. 2018 ([PMC6279465](https://pmc.ncbi.nlm.nih.gov/articles/PMC6279465)) | Ne dit pas combien de fausses affirmations sont tolérables : on en tolère zéro |
| R14 | Rythme `varied` (test) : scènes courtes dans la montée, une plus longue avant la chute | Hypothèse | Cutting et al. 2010 : la durée des plans des films populaires se corrèle à celle de leurs voisins ([Psychological Science](https://www.psychologicalscience.org/journals/psychological-science/0956797610361679/)) | Corrélation, pas une preuve ; aucune étude ne fixe un rythme optimal pour les vidéos courtes |
| R13 | Pas de détail décoratif permanent ; un plafond de bruitages par vidéo (`assembler.sfx.max_per_video`) | A | Détails séduisants : Sundararajan & Adesope 2020, méta-analyse de 58 études ([WSU](https://news.wsu.edu/press-release/2020/03/19/seductive-details-inhibit-learning)) | Le plafond (8) est une hypothèse de réglage, pas un chiffre de l'étude. Ordre de conservation des sons automatiques : montée, impacts des informations essentielles, whooshs aux changements d'étape, autres impacts, autres whooshs ; les whooshs choisis au Montage ne comptent pas dans le plafond (#158) |
| R12 | Émotion visée (awe, surprise, tension), pas de colère fabriquée | B | Berger & Milkman 2012, articles du New York Times puis expériences ([PDF](https://faculty.wharton.upenn.edu/wp-content/uploads/2011/11/Virality.pdf)) | Étude sur des articles, pas sur des vidéos courtes ; à confirmer avec le journal d'expériences (#105). Le garde-fou « pas de colère fabriquée » est un choix éthique, pas un résultat de l'étude |
| R15 | Pas plus de 3 flashs par seconde dans la vidéo (le montage retire les flashs en trop) | Norme | W3C, WCAG 2.1, critère 2.3.1 « Three Flashes or Below Threshold » ([W3C](https://www.w3.org/WAI/WCAG21/Understanding/three-flashes-or-below-threshold.html)) | Sécurité pour les personnes photosensibles : pas une règle d'attention |
| R16 | Mot déclencheur `staging.trigger` : l'action de la scène (arrivée, geste, explosion de la foule) se produit sur un mot précis de la voix, pas à un instant quelconque | Hypothèse | Idée générale : principe de contiguïté temporelle (R5, Noetel et al. 2022). Aucune étude trouvée sur la synchronisation de l'image à un mot précis ; hypothèse formulée par Louis (« une bonne idée pour faire vivre la vidéo ») | Sans chiffre : les durées d'avance et de reprise (0,7 s pour une arrivée, 1,4 s et 1,3 s pour un geste) sont des réglages de rendu à ajuster avec le moteur (#180), pas des résultats d'étude. À tester sur nos statistiques |

Ajouter une règle d'attention = ajouter sa ligne ici dans la même PR. Un chiffre qui n'est pas dans ce tableau n'entre
pas dans un prompt.

Étude source : document du projet « attention-etudes-et-roadmap-qualite » (11 décembre 2026).
