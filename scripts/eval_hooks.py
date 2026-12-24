"""Evaluate the hook engine on what Louis judged (#442). PAYING: never run by the tests or the CI.

Run it by hand, with a real ``ANTHROPIC_API_KEY``. Without ``--yes`` it only says what it would cost::

    python scripts/eval_hooks.py judges --yes        # the judges against the 102 judged sentences -> eval_hooks.md
    python scripts/eval_hooks.py generate --yes      # real hooks for 6 new stories -> eval_hooks_new.md

``judges``: each sentence goes through the free filters, then the « viewer » reading and the « author » check. The
report gives the disagreements with Louis and the share of agreement on his clear « oui » and « non » (the target
is 80 %). ``generate``: the whole engine on stories he has not judged, three finalists each, for him to judge.

The stories are short summaries written from memory: they are only there to judge sentences, never to make a video.

**The judged sentences must never enter a prompt** (neither in ``hook_engine.py`` nor in ``prompts/``): otherwise
this evaluation proves nothing. A test checks it.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from video_pipeline import costs
from video_pipeline.config import Settings, load_settings
from video_pipeline.fact_checker import ClaimCheck, FactCheckReport
from video_pipeline.hook_engine import (
    AuthorCheck,
    HookEngine,
    HookEntry,
    HookError,
    ViewerReading,
    author_problems,
    text_problems,
    viewer_problems,
)
from video_pipeline.script_models import Script, Shot, Staging

#: The answers of the two judges on one sentence, as saved.
Answers = dict[str, Any]

#: Stories of the judged sentences.
STORIES: dict[str, tuple[str, ...]] = {
    "darwin": (
        "En 1862, Charles Darwin reçoit de Madagascar une orchidée dont le nectar est caché "
        "au fond d'un très long tube.",
        "Il affirme qu'un papillon doté d'une trompe aussi longue existe forcément, sans l'avoir jamais vu.",
        "Beaucoup se moquent de sa théorie.",
        "Quarante ans plus tard, on découvre ce papillon à Madagascar.",
    ),
    "semmelweis": (
        "En 1847, à Vienne, les femmes meurent bien plus après l'accouchement chez les "
        "médecins que chez les sages-femmes.",
        "Certaines préfèrent accoucher dans la rue plutôt qu'à l'hôpital.",
        "Le docteur Semmelweis comprend que les médecins sortent des autopsies les mains sales.",
        "Il leur demande de se laver les mains, et les morts s'effondrent.",
        "On le prend pourtant pour un fou.",
    ),
    "melasse": (
        "En 1919, à Boston, un immense réservoir de mélasse explose en plein quartier.",
        "Une vague de sirop de plusieurs mètres emporte les maisons et tue vingt et une personnes.",
        "Le réservoir fuyait depuis longtemps : l'entreprise l'avait repeint en marron pour le cacher.",
    ),
    "onoda": (
        "En 1945, la guerre finit, mais le soldat japonais Hiroo Onoda, caché aux Philippines, refuse d'y croire.",
        "Il continue à se battre dans la jungle pendant vingt-neuf ans.",
        "Seul son ancien commandant peut lui ordonner d'arrêter.",
        "En 1974, celui-ci vient, et Onoda pose son arme.",
    ),
    "joconde": (
        "En 1911, un ouvrier italien se cache dans le Louvre et sort avec la Joconde sous sa blouse.",
        "Pendant une journée, personne ne remarque sa disparition.",
        "Quand le vol est connu, des milliers de gens viennent voir le mur vide.",
        "Le tableau est retrouvé deux ans plus tard.",
    ),
    "danse": (
        "En 1518, à Strasbourg, une femme se met à danser dans la rue et ne peut plus s'arrêter pendant des jours.",
        "Des dizaines de personnes dansent bientôt avec elle.",
        "Pour les soigner, la ville paie des musiciens, ce qui aggrave tout.",
    ),
    "koepcke": (
        "En 1971, un avion explose au-dessus du Pérou et Juliane Koepcke, dix-sept ans, tombe de trois mille mètres.",
        "Attachée à son siège, elle survit à la chute.",
        "Seule survivante, elle marche neuf jours dans la jungle avant d'être sauvée.",
    ),
    "gage": (
        "En 1848, une explosion envoie une barre de fer à travers le crâne de l'ouvrier Phineas Gage.",
        "Il reste conscient, parle, et survit.",
        "Mais ses amis ne le reconnaissent plus : son caractère a changé.",
    ),
    "mincemeat": (
        "En 1943, les Britanniques veulent faire croire à Hitler qu'ils vont débarquer en Grèce.",
        "Ils habillent un mort en officier, lui glissent de faux plans secrets et une fausse fiancée.",
        "La mer le rejette en Espagne, et les Allemands tombent dans le piège.",
    ),
    "petrov": (
        "En 1983, en pleine nuit, l'écran de l'officier soviétique Stanislav Petrov annonce une attaque nucléaire.",
        "Il doit la signaler pour que son pays riposte.",
        "Il décide qu'il s'agit d'une erreur et ne le fait pas.",
        "Il avait raison : des reflets du soleil avaient trompé les satellites.",
    ),
    "marshall": (
        "En 1984, le médecin Barry Marshall affirme que les ulcères viennent d'une bactérie, et personne ne le croit.",
        "Il avale un bouillon plein de ces bactéries et tombe malade.",
        "Sa théorie est prouvée, et il reçoit le prix Nobel.",
    ),
    "vasa": (
        "En 1628, le Vasa, le plus beau navire de guerre du roi de Suède, quitte le port de Stockholm.",
        "Vingt minutes après son départ, un coup de vent le couche et il coule.",
        "Il était trop haut et portait trop de canons.",
    ),
    "truie": (
        "En 1386, à Falaise, une truie qui a tué un enfant est jugée par un tribunal comme une personne.",
        "Elle est condamnée, puis pendue en public.",
        "Au Moyen Âge, on fait ainsi des procès aux animaux.",
    ),
    "jessop": (
        "Violet Jessop, femme de chambre, survit en 1912 au naufrage du Titanic.",
        "Quatre ans plus tard, elle travaille sur le Britannic, son navire jumeau.",
        "Il coule à son tour, et elle survit encore.",
    ),
    "lustig": (
        "En 1925, l'escroc Victor Lustig lit que la tour Eiffel coûte cher à entretenir.",
        "Il se fait passer pour un fonctionnaire et la vend à un ferrailleur.",
        "L'homme, honteux, ne porte pas plainte.",
    ),
    "lacks": (
        "En 1951, Henrietta Lacks meurt d'un cancer, mais un médecin a prélevé ses cellules sans le lui dire.",
        "Elles continuent à se multiplier en laboratoire, encore aujourd'hui.",
        "Elles ont servi à mettre au point des vaccins.",
    ),
    "radium": (
        "Vers 1917, aux États-Unis, des ouvrières peignent des cadrans de montres avec une peinture au radium.",
        "On leur dit qu'elle est sans danger, et elles affinent leur pinceau avec les lèvres.",
        "Le poison ronge leurs os, et beaucoup en meurent.",
    ),
    "blackjack": (
        "En 1921, Ada Blackjack part comme couturière avec une expédition sur une île de l'Arctique.",
        "Elle ne sait ni chasser ni tirer.",
        "Trois hommes partent chercher de l'aide et disparaissent, le quatrième meurt de maladie.",
        "Elle apprend à survivre seule, et un bateau la retrouve en 1923.",
    ),
    "hans": (
        "Vers 1900, à Berlin, un cheval nommé Hans répond à des calculs en frappant du sabot.",
        "Une commission d'experts ne trouve aucune tricherie.",
        "Un psychologue découvre que le cheval lit les gestes involontaires de ceux qui l'interrogent.",
    ),
    "mclean": (
        "En 1861, la première grande bataille de la guerre de Sécession passe sur les terres de l'épicier McLean.",
        "Il déménage loin de là pour fuir la guerre.",
        "En 1865, le général Lee signe sa reddition dans le salon de sa nouvelle maison.",
    ),
    "yamaguchi": (
        "En 1945, l'ingénieur japonais Tsutomu Yamaguchi est à Hiroshima quand la bombe atomique explose.",
        "Blessé, il rentre chez lui à Nagasaki.",
        "Il raconte la bombe à son chef quand la seconde explose.",
        "Il survit et meurt en 2010, à quatre-vingt-treize ans.",
    ),
    "chaplin": (
        "En 1978, en Suisse, deux mécaniciens déterrent le cercueil de Charlie Chaplin, mort depuis deux mois.",
        "Ils réclament une rançon à sa veuve, qui refuse de payer.",
        "La police les arrête, et le corps est retrouvé dans un champ.",
    ),
    "chat": (
        "Dans les années soixante, la CIA veut espionner les Soviétiques avec un chat.",
        "Des vétérinaires lui implantent un micro, une antenne et une pile.",
        "Le projet coûte des millions de dollars, puis il est abandonné.",
    ),
    "foudre": (
        "Le garde forestier américain Roy Sullivan est frappé par la foudre en 1942.",
        "Au cours de sa vie, il est foudroyé sept fois.",
        "Il survit à chaque fois.",
    ),
    "poonlim": (
        "En 1942, le marin chinois Poon Lim voit son bateau torpillé dans l'Atlantique.",
        "Seul sur un radeau, il pêche et boit l'eau de pluie.",
        "Il tient cent trente-trois jours en mer, puis marche sans aide à son arrivée.",
    ),
    "rogozov": (
        "En 1961, en Antarctique, Leonid Rogozov est le seul médecin de la base soviétique.",
        "Son appendice s'infecte, et personne ne peut venir le chercher.",
        "Il s'ouvre le ventre et le retire lui-même.",
    ),
    "cochon": (
        "En 1859, sur l'île de San Juan, un Américain tue le cochon d'un Britannique.",
        "Les deux pays envoient des soldats et des navires de guerre.",
        "Des centaines d'hommes se font face pendant des semaines, sans un seul mort.",
    ),
    "poulet": (
        "En 1945, aux États-Unis, un fermier coupe la tête d'un poulet, qui se relève et marche.",
        "Son maître le nourrit avec une pipette.",
        "Le poulet vit dix-huit mois sans tête.",
    ),
    "emeus": (
        "En 1932, en Australie, des milliers d'émeus, de grands oiseaux, ravagent les champs de blé des fermiers.",
        "Le gouvernement envoie des soldats armés de mitrailleuses.",
        "Les émeus se dispersent, courent très vite et encaissent les balles.",
        "Après des semaines, l'armée abandonne : les oiseaux ont gagné.",
    ),
    "formose": (
        "En 897, à Rome, le pape Étienne VI fait juger son prédécesseur, le pape Formose, mort depuis des mois.",
        "Le corps est déterré, habillé et assis sur un trône face à ses juges.",
        "Il est déclaré coupable, et son corps est jeté dans le Tibre.",
        "Quelques mois plus tard, le peuple renverse Étienne VI, qui meurt étranglé en prison.",
    ),
    "forssmann": (
        "En 1929, un jeune médecin allemand, Werner Forssmann, veut atteindre le cœur par une veine.",
        "Son chef le lui interdit, car tout le monde pense que cela tue.",
        "Il pousse lui-même un tube dans son bras jusqu'à son cœur, puis va se faire radiographier.",
        "Des années plus tard, il reçoit le prix Nobel.",
    ),
    "tudor": (
        "En 1833, l'Américain Frederic Tudor charge un bateau de glace découpée dans un lac et l'envoie en Inde.",
        "Le voyage dure quatre mois et passe deux fois l'équateur.",
        "Protégée par de la sciure, une grande partie de la glace arrive entière à Calcutta.",
        "Tudor devient très riche.",
    ),
    "taylor": (
        "En 1901, Annie Taylor, une institutrice ruinée de soixante-trois ans, s'enferme dans un tonneau.",
        "On le jette dans la rivière, juste au-dessus des chutes du Niagara.",
        "Elle est la première personne à les descendre ainsi et à survivre.",
        "Elle espérait la fortune, et meurt pauvre.",
    ),
    "norton": (
        "En 1859, à San Francisco, un commerçant ruiné, Joshua Norton, se proclame empereur des États-Unis.",
        "Les habitants jouent le jeu : des restaurants le servent et des commerces acceptent ses billets.",
        "Il signe des décrets que les journaux publient.",
        "À sa mort, des milliers de personnes suivent son enterrement.",
    ),
}

#: What the first image of each story would show: the viewer judge needs someone to look at. Never the outcome.
IMAGES: dict[str, str] = {
    "darwin": "Un savant barbu du XIXe siècle examine une orchidée.",
    "semmelweis": "Une femme enceinte devant la porte d'un vieil hôpital.",
    "melasse": "Une vague brune et épaisse dans une rue ancienne.",
    "onoda": "Un vieux soldat en uniforme usé, fusil à la main, dans la jungle.",
    "joconde": "Un homme en blouse dans une galerie du Louvre.",
    "danse": "Une femme en robe ancienne danse dans une rue.",
    "koepcke": "Une adolescente dans le ciel, au-dessus d'une forêt.",
    "gage": "Un ouvrier du XIXe siècle près d'une barre de fer.",
    "mincemeat": "Des officiers britanniques autour d'un corps en uniforme.",
    "petrov": "Un officier soviétique devant un écran rouge, la nuit.",
    "marshall": "Un médecin tient un verre de liquide trouble.",
    "vasa": "Un grand navire de guerre ancien en mer.",
    "truie": "Une truie dans un tribunal du Moyen Âge.",
    "jessop": "Une femme de chambre sur le pont d'un paquebot.",
    "lustig": "Un homme élégant devant la tour Eiffel.",
    "lacks": "Une femme des années cinquante, et un microscope.",
    "radium": "Des ouvrières peignent des cadrans de montres au pinceau.",
    "blackjack": "Une femme en manteau de fourrure sur la banquise.",
    "hans": "Un cheval devant un tableau couvert de chiffres.",
    "mclean": "Un commerçant du XIXe siècle dans son salon, entre des officiers.",
    "yamaguchi": "Un ingénieur japonais des années quarante devant un grand éclair.",
    "chaplin": "Deux hommes creusent une tombe la nuit.",
    "chat": "Un chat assis près d'agents en costume.",
    "foudre": "Un garde forestier sous un ciel d'orage.",
    "poonlim": "Un marin seul sur un radeau.",
    "rogozov": "Un médecin allongé, en blouse, dans une base polaire.",
    "cochon": "Un cochon entre des soldats de deux camps.",
    "poulet": "Un fermier et son poulet dans une cour.",
    "emeus": "Des soldats face à de grands oiseaux dans un champ de blé.",
    "formose": "Un pape sur son trône, des juges devant lui.",
    "forssmann": "Un jeune médecin, un tube à la main.",
    "tudor": "Un voilier chargé de blocs de glace.",
    "taylor": "Une femme âgée à côté d'un grand tonneau, près d'une chute d'eau.",
    "norton": "Un homme en uniforme usé salue dans une rue de San Francisco.",
}

#: (number, story, sentence, Louis's opinion). His opinions, not the model's (24 December 2026).
JUDGED: tuple[tuple[int, str, str, str], ...] = (
    (1, "darwin", "Darwin décrit un papillon que personne n'a jamais vu.", "oui"),
    (2, "darwin", "Pourquoi cette fleur cache-t-elle son nectar si loin ?", "non"),
    (3, "darwin", "On se moque de Darwin à cause d'une fleur.", "non"),
    (4, "semmelweis", "Ces femmes préfèrent accoucher dans la rue qu'à l'hôpital.", "oui"),
    (5, "semmelweis", "Pourquoi meurt-on plus avec un médecin qu'avec une sage-femme ?", "non"),
    (6, "semmelweis", "Il demande aux médecins de se laver les mains. On le prend pour un fou.", "oui"),
    (7, "melasse", "Une vague de sirop détruit tout un quartier.", "oui"),
    (8, "melasse", "Comment peut-on se noyer dans du sucre ?", "non"),
    (9, "melasse", "Le réservoir fuit de partout. Alors on le repeint en marron.", "non"),
    (10, "onoda", "La guerre est finie depuis vingt-neuf ans. Lui se bat encore.", "oui"),
    (11, "onoda", "Pourquoi ce soldat refuse-t-il de croire à la paix ?", "faible"),
    (12, "onoda", "Un seul homme au monde peut lui faire poser son arme.", "oui"),
    (13, "joconde", "La Joconde a disparu, et personne ne le remarque.", "oui"),
    (14, "joconde", "Pourquoi des milliers de gens viennent-ils admirer un mur vide ?", "réserve"),
    (15, "joconde", "Il sort du Louvre avec la Joconde sous sa blouse.", "oui"),
    (16, "danse", "Elle danse depuis des jours, et elle ne peut plus s'arrêter.", "oui"),
    (17, "danse", "Pourquoi soigner des malades avec un orchestre ?", "réserve"),
    (18, "danse", "Une femme danse. Le lendemain, toute la rue danse avec elle.", "non"),
    (19, "darwin", "Comment Darwin a-t-il décrit une espèce que personne n'avait jamais vue ?", "oui"),
    (20, "danse", "Pour soigner ces danseurs, la ville leur paie un orchestre.", "oui"),
    (21, "joconde", "La Joconde est volée, et la foule vient voir le mur vide.", "non"),
    (22, "koepcke", "Elle tombe d'un avion à trois mille mètres, et elle survit.", "oui"),
    (23, "koepcke", "Comment cette adolescente a-t-elle survécu à une chute de trois mille mètres ?", "oui"),
    (24, "koepcke", "Seule survivante du crash, elle doit encore traverser la jungle.", "oui"),
    (25, "gage", "Une barre de fer lui traverse le crâne, et il reste conscient.", "à corriger"),
    (26, "gage", "Il survit à l'accident, mais ses amis ne le reconnaissent plus.", "non"),
    (27, "gage", "Pourquoi cet ouvrier n'est-il plus le même homme après son accident ?", "non"),
    (28, "mincemeat", "Pour tromper Hitler, les Britanniques recrutent un mort.", "à corriger"),
    (29, "mincemeat", "Pourquoi des espions inventent-ils une fiancée à un cadavre ?", "faible"),
    (30, "mincemeat", "Ce cadavre porte des plans secrets, et tout est faux.", "non"),
    (31, "petrov", "Son écran annonce une attaque nucléaire, et il décide de ne pas y croire.", "non"),
    (32, "petrov", "Pourquoi cet officier soviétique ignore-t-il une alerte nucléaire ?", "à corriger"),
    (33, "petrov", "Cette nuit-là, la guerre nucléaire dépend d'un seul homme.", "à corriger"),
    (34, "marshall", "Ce médecin avale des bactéries pour prouver qu'il a raison.", "à corriger"),
    (35, "marshall", "Personne ne le croit, alors il se rend malade exprès.", "à corriger"),
    (36, "marshall", "Comment ce médecin a-t-il gagné un Nobel en s'empoisonnant ?", "à corriger"),
    (37, "gage", "Une barre de fer lui traverse le crâne, et il survit.", "oui"),
    (38, "mincemeat", "Pour tromper Hitler, les Britanniques envoient un mort en mission.", "oui"),
    (39, "petrov", "Son écran annonce une attaque nucléaire, mais il refuse d'y croire.", "oui"),
    (40, "petrov", "Cette nuit-là, un seul officier a peut-être évité la guerre nucléaire.", "oui"),
    (41, "marshall", "Ce médecin avale des bactéries pour prouver sa théorie.", "oui"),
    (42, "marshall", "Comment ce médecin a-t-il gagné un Nobel en se rendant malade ?", "oui"),
    (43, "vasa", "Ce navire de guerre géant coule vingt minutes après son départ.", "oui"),
    (44, "vasa", "Comment le plus beau navire du roi a-t-il coulé dès sa première sortie ?", "à corriger"),
    (45, "truie", "Cette truie est jugée, condamnée, puis pendue en public.", "oui"),
    (46, "truie", "Pourquoi un tribunal du Moyen Âge a-t-il condamné une truie à mort ?", "oui"),
    (47, "jessop", "Elle survit au naufrage du Titanic, puis à celui de son jumeau.", "oui"),
    (48, "jessop", "Comment cette femme a-t-elle survécu à deux naufrages géants ?", "non"),
    (49, "lustig", "Cet escroc a vendu la tour Eiffel à un ferrailleur.", "oui"),
    (50, "lustig", "Comment cet homme a-t-il réussi à vendre la tour Eiffel ?", "oui"),
    (51, "lacks", "Cette femme est morte en 1951, mais ses cellules vivent encore.", "oui"),
    (52, "lacks", "Pourquoi les cellules de cette femme refusent-elles de mourir ?", "oui"),
    (53, "radium", "On leur jure que cette peinture est sans danger, mais elle les tue.", "non"),
    (54, "radium", "Pour peindre des montres, ces ouvrières avalent du poison sans le savoir.", "oui"),
    (55, "blackjack", "Cette couturière ne sait pas chasser, mais survit seule en Arctique.", "oui"),
    (
        56,
        "blackjack",
        "Les explorateurs disparaissent ou meurent, mais leur couturière survit en Arctique.",
        "à corriger",
    ),
    (57, "blackjack", "Pourquoi seule la couturière est-elle revenue vivante de cette expédition arctique ?", "non"),
    (58, "hans", "Ce cheval répond à des calculs, et les experts ne trouvent aucune tricherie.", "non"),
    (59, "hans", "Pourquoi ce cheval calculateur se trompait-il face à certaines personnes ?", "non"),
    (60, "hans", "Même son maître ignorait comment ce cheval répondait aux calculs.", "non"),
    (61, "mclean", "Cet épicier fuit la guerre, mais elle s'achève dans son salon.", "oui"),
    (62, "mclean", "La guerre de Sécession a commencé et fini chez le même épicier.", "réserve"),
    (63, "mclean", "La guerre commence dans son jardin et s'achève dans son salon.", "réserve"),
    (64, "yamaguchi", "Cet ingénieur japonais a survécu aux deux bombes atomiques.", "oui"),
    (65, "yamaguchi", "Il raconte la bombe d'Hiroshima quand celle de Nagasaki explose.", "non"),
    (66, "yamaguchi", "Deux bombes atomiques l'ont frappé, pourtant il meurt à 93 ans.", "à corriger"),
    (67, "chaplin", "Deux mécaniciens déterrent Charlie Chaplin pour réclamer une rançon à sa veuve.", "à corriger"),
    (68, "chaplin", "Mort depuis deux mois, Charlie Chaplin est pris en otage.", "oui"),
    (69, "chaplin", "Pourquoi la veuve de Charlie Chaplin refuse-t-elle de payer la rançon ?", "non"),
    (70, "chat", "Pour espionner les Soviétiques, la CIA glisse un micro dans un chat.", "à corriger"),
    (71, "chat", "La CIA dépense des millions de dollars pour un chat espion.", "oui"),
    (72, "chat", "Ce chat porte un micro, une antenne et une pile pour la CIA.", "non"),
    (73, "hans", "Ce cheval réussit des calculs, et les experts ne voient aucune triche.", "non"),
    (74, "hans", "Posez un calcul à ce cheval, il répond avec son sabot.", "à corriger"),
    (75, "hans", "Comment un cheval peut-il trouver le résultat d'un calcul ?", "oui"),
    (76, "foudre", "La foudre a frappé cet homme sept fois sans le tuer.", "à corriger"),
    (77, "foudre", "Comment la foudre a-t-elle pu frapper sept fois le même homme ?", "non"),
    (78, "foudre", "Comment peut-on survivre sept fois à la foudre ?", "non"),
    (79, "poonlim", "Ce marin a tenu plus de quatre mois seul sur un radeau.", "à corriger"),
    (80, "poonlim", "Après quatre mois sur un radeau, cet homme marche sans aide.", "non"),
    (81, "poonlim", "Comment survivre cent trente-trois jours, seul sur un radeau en pleine mer ?", "oui"),
    (82, "rogozov", "Ce médecin s'ouvre le ventre pour retirer son propre appendice.", "oui"),
    (83, "rogozov", "Ce médecin a les mains plongées dans son propre ventre.", "faible"),
    (84, "rogozov", "Que fait un médecin quand c'est lui qu'il faut opérer ?", "non"),
    (85, "cochon", "Un cochon tué a failli déclencher une guerre entre deux grands pays.", "à corriger"),
    (86, "cochon", "Pendant des semaines, des centaines d'hommes se font face pour un cochon.", "faible"),
    (87, "cochon", "Comment un cochon a-t-il pu faire venir des navires de guerre ?", "à corriger"),
    (88, "poulet", "Ce poulet a vécu dix-huit mois sans tête.", "oui"),
    (89, "poulet", "Ce poulet se relève et marche alors qu'il n'a plus de tête.", "non"),
    (90, "poulet", "Comment fait-on pour nourrir un poulet qui n'a plus de tête ?", "non"),
    (91, "emeus", "Des oiseaux ont battu des soldats armés de mitrailleuses.", "oui"),
    (92, "emeus", "Une armée et ses mitrailleuses ont abandonné face à des oiseaux.", "oui"),
    (93, "emeus", "Pendant des semaines, des soldats ont mitraillé des oiseaux sans les arrêter.", "oui"),
    (94, "formose", "Un pape mort est habillé, assis sur un trône, puis jugé.", "à corriger"),
    (95, "formose", "À Rome, un pape fait juger son prédécesseur, mort depuis des mois.", "oui"),
    (96, "forssmann", "Son chef l'interdit, mais ce médecin se pousse un tube jusqu'au cœur.", "non"),
    (97, "forssmann", "Ce médecin tente sur lui-même ce que tout le monde croit mortel.", "à corriger"),
    (98, "tudor", "Un bateau de glace passe deux fois l'équateur, direction l'Inde.", "oui"),
    (99, "taylor", "À soixante-trois ans, elle survit aux chutes du Niagara dans un tonneau.", "à corriger"),
    (100, "norton", "Un commerçant ruiné se proclame empereur, et des milliers suivent son enterrement.", "à corriger"),
    (101, "norton", "Des milliers de personnes suivent l'enterrement d'un homme qui s'était proclamé empereur.", "non"),
    (102, "norton", "Un commerçant ruiné de San Francisco se proclame empereur des États-Unis.", "oui"),
)

#: Stories Louis has not judged, for a real generation.
NEW_STORIES: dict[str, tuple[str, ...]] = {
    "Le tailleur de la tour Eiffel": (
        "En 1912, à Paris, le tailleur Franz Reichelt a cousu un costume censé servir de parachute.",
        "Il obtient l'autorisation de l'essayer avec un mannequin depuis la tour Eiffel.",
        "Une fois là-haut, il saute lui-même, devant les caméras.",
        "Le costume ne s'ouvre pas, et il meurt.",
    ),
    "Le marin seul sur son île": (
        "En 1704, le marin écossais Alexander Selkirk se dispute avec son capitaine et demande à débarquer.",
        "Il est laissé sur une île déserte, au large du Chili.",
        "Il y vit seul plus de quatre ans, en chassant des chèvres.",
        "Quand on le retrouve, il a presque perdu l'usage de la parole.",
    ),
    "La première femme autour du monde": (
        "En 1766, Jeanne Baret veut embarquer pour un tour du monde, mais la marine interdit les femmes à bord.",
        "Elle bande sa poitrine et se fait passer pour le valet d'un savant.",
        "Elle est démasquée au cours du voyage.",
        "Elle devient la première femme connue à avoir fait le tour du monde.",
    ),
    "Le palais du facteur": (
        "En 1879, dans la Drôme, le facteur Ferdinand Cheval trébuche sur une pierre à la forme étrange.",
        "Il commence à en ramasser d'autres pendant ses tournées, souvent avec une brouette.",
        "Pendant trente-trois ans, il bâtit seul un palais, souvent la nuit.",
        "Ses voisins le prennent pour un fou.",
    ),
    "L'homme expédié par la poste": (
        "En 1849, Henry Brown est esclave en Virginie.",
        "Il se fait enfermer dans une caisse en bois et expédier vers Philadelphie.",
        "Le voyage dure plus d'une journée, parfois la tête en bas.",
        "Quand on ouvre la caisse, il est vivant et libre.",
    ),
    "Le prisonnier de la montagne Pelée": (
        "En 1902, en Martinique, la montagne Pelée entre en éruption et détruit la ville de Saint-Pierre.",
        "Près de trente mille personnes meurent en quelques minutes.",
        "Un prisonnier, Cyparis, enfermé dans un cachot aux murs épais, survit.",
        "Il finit sa vie en se montrant dans un cirque.",
    ),
}

#: A judge call: the sizes the estimate of the engine uses.
_VIEWER_TOKENS, _AUTHOR_TOKENS = (800, 300), (4_000, 500)


def story_of(title: str, sentences: tuple[str, ...]) -> tuple[Script, FactCheckReport]:
    """A story as the engine reads it: a script and a fact-check that confirms each sentence."""
    shot = {
        "frame": "(image non précisée)",
        "motion": "(non précisé)",
        "characters": [],
        "camera": "static",
        "light": "",
    }
    beats = ["hook", *["context"] * (len(sentences) - 2), "payoff"]
    script = Script.model_validate(
        {
            "title": title,
            "hook": sentences[0],
            "setting": "",
            "palette": "warm",
            "cast": [],
            "description": "",
            "hashtags": [],
            "scenes": [
                {"text": text, "beat": beat, "shot": shot, "claims": [text]}
                for text, beat in zip(sentences, beats, strict=True)
            ],
        }
    )
    checks = [
        ClaimCheck(scene=i, claim=text, verdict="confirmed", explanation="", correction="", source_numbers=[])
        for i, text in enumerate(sentences)
    ]
    return script, FactCheckReport(script_hash="eval", checks=checks, sources=[])


def _entry(story: str, n: int, text: str) -> HookEntry:
    shot = Shot(frame=IMAGES[story], motion="Plan presque fixe.", characters=[], camera="static", light="")
    staging = Staging(subject="character", action="none", framing="medium", decor="", object="", target="")
    form = "question" if text.endswith("?") else "statement"
    return HookEntry(id=n, text=text, family="current", form=form, shot=shot, staging=staging)


def ask(engine: HookEngine, story: str, n: int, text: str) -> Answers:
    """Both judges on every sentence the free filters keep: the answers are saved, the decision is taken later."""
    if text_problems(text, engine.settings):
        return {}
    script, report = story_of(story, STORIES[story])
    entry = _entry(story, n, text)
    entry.viewer = engine.read_as_viewer(entry)
    author = engine.check_as_author(entry, script, report)
    return {"viewer": entry.viewer.model_dump(), "author": author.model_dump()}


def reasons_for(settings: Settings, text: str, answers: Answers) -> list[str]:
    """Why the engine would refuse the sentence, empty when it keeps it."""
    reasons = [f"filtre : {r}" for r in text_problems(text, settings)]
    if reasons:
        return reasons
    viewer = ViewerReading.model_validate(answers["viewer"])
    author = AuthorCheck.model_validate(answers["author"])
    checked = author_problems(author, text.endswith("?"))
    return [f"spectateur : {r}" for r in viewer_problems(viewer)] + [f"auteur : {r}" for r in checked]


def judge_report(settings: Settings, answers: dict[str, Answers]) -> str:
    rows, agreed, clear, kept_yes, yes = [], 0, 0, 0, 0
    for n, _story, text, opinion in JUDGED:
        if str(n) not in answers:  # answers saved before the sentence was judged
            continue
        reasons = reasons_for(settings, text, answers[str(n)])
        kept = not reasons
        if opinion in ("oui", "non"):
            clear += 1
            agreed += kept == (opinion == "oui")
            yes += opinion == "oui"
            kept_yes += kept and opinion == "oui"
        if opinion not in ("oui", "non") or kept != (opinion == "oui"):
            why = " ; ".join(reasons) or "gardée"
            rows.append(f"| {n} | {text} | {opinion} | {'gardée' if kept else 'refusée'} | {why} |")
    share = round(100 * agreed / clear)
    return "\n".join(
        [
            "# Les juges face aux avis de Louis",
            "",
            f"Accord sur les « oui » et « non » francs : {agreed} sur {clear} ({share} %, objectif 80 %).",
            f"« oui » gardés : {kept_yes} sur {yes}. « non » refusés : {agreed - kept_yes} sur {clear - yes}.",
            "Les autres avis (réserve, faible, à corriger) sont listés sans être comptés.",
            "",
            "| N° | Accroche | Louis | Moteur | Motifs |",
            "|---|---|---|---|---|",
            *rows,
        ]
    )


def run_judges(engine: HookEngine, out: Path) -> None:
    """The raw answers go to a ``.json`` beside the report: the rules can then be changed and replayed for free."""
    answers: dict[str, Answers] = {}
    for n, story, text, _opinion in JUDGED:
        answers[str(n)] = ask(engine, story, n, text)
        out.with_suffix(".json").write_text(json.dumps(answers, ensure_ascii=False), encoding="utf-8")
        print(f"{n}/{len(JUDGED)}", file=sys.stderr)
    out.write_text(judge_report(engine.settings, answers), encoding="utf-8")


def spent() -> float:
    """Dollars recorded so far for the calls made outside a video."""
    return sum(entry.usd for entry in costs.load_entries(costs.journal_path(None)))


def generate_report(engine: HookEngine, out: Path) -> None:
    """Written after each story: a failure never loses the stories already paid for."""
    lines = ["# Nouvelles accroches à juger", ""]
    for title, sentences in NEW_STORIES.items():
        script, report = story_of(title, sentences)
        before = spent()
        lines += [f"## {title}", ""]
        try:
            result = engine.run(script.model_dump(mode="json"), report)
        except HookError as e:
            lines.append(f"Échec : {e}")
        else:
            lines += [f"Fait le plus fort selon le moteur : {result.strongest_fact}", ""]
            finalists = sorted((e for e in result.entries if e.status == "finalist"), key=lambda e: e.rank or 0)
            lines += [f"{e.rank}. {e.text}" for e in finalists] or [f"Aucune finaliste : {result.reason}"]
            lines += [f"Avertissement : {w}" for w in result.warnings]
            lines += ["", "Toutes les candidates :", ""]
            for e in result.entries:
                first = f" (avant relecture : {e.original})" if e.original and e.original != e.text else ""
                lines.append(f"- {e.text}{first} : {' ; '.join(e.reasons) or e.status}")
        lines += ["", f"Coût de cette histoire : {spent() - before:.2f} $", ""]
        out.write_text("\n".join(lines), encoding="utf-8")
        print(f"{title} : terminé", file=sys.stderr)


def estimate(settings: Settings, mode: str) -> float:
    """At most, in dollars."""
    if mode == "generate":
        return len(NEW_STORIES) * costs.estimate_hook(settings).usd_high
    one = sum(
        costs.claude_usd(settings, settings.hook.model, {"input_tokens": i, "output_tokens": o})
        for i, o in (_VIEWER_TOKENS, _AUTHOR_TOKENS)
    )
    return len(JUDGED) * one


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("mode", choices=("judges", "generate"))
    parser.add_argument("--yes", action="store_true", help="paie les appels à Claude")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--rescore", action="store_true", help="refait le rapport des juges à partir du .json, gratuit")
    args = parser.parse_args()
    settings = load_settings()
    out = args.out or Path("eval_hooks.md" if args.mode == "judges" else "eval_hooks_new.md")
    if args.rescore:
        answers = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
        out.write_text(judge_report(settings, answers), encoding="utf-8")
        print(f"Rapport recalculé sans rien payer dans {out}", file=sys.stderr)
        return
    print(f"Coût estimé : jusqu'à {estimate(settings, args.mode):.2f} $ ({settings.hook.model}).", file=sys.stderr)
    if not args.yes:
        print("Rien n'a été appelé. Relancez avec --yes pour payer ces appels.", file=sys.stderr)
        return
    engine = HookEngine(settings)
    judges = args.mode == "judges"
    if judges:
        run_judges(engine, out)
    else:
        generate_report(engine, out)
    print(f"Rapport écrit dans {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
