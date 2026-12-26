"""Contrôles d'un plan de montage : tout ce qui sort des listes ou contredit le texte est refusé, avec la raison à renvoyer à Claude."""

import re
import unicodedata

N = lambda s: "".join(
    c for c in unicodedata.normalize("NFD", str(s).lower().replace("’", "'")) if unicodedata.category(c) != "Mn"
)
FIG = {
    "repere",
    "question",
    "loupe",
    "mesure",
    "croyance",
    "verdict",
    "relation",
    "egal",
    "frise",
    "nombre",
    "comparaison",
    "liste",
    "image",
}
LIENS = {"", "PUIS", "ALORS", "DONC", "MAIS", "OR", "CAR", "RÉSULTAT", "PREUVE"}
LARGE = {"question", "loupe", "repere", "mesure", "image"}
MOTS = {
    "0": "zero",
    "1": "un",
    "2": "deux",
    "3": "trois",
    "4": "quatre",
    "5": "cinq",
    "6": "six",
    "7": "sept",
    "8": "huit",
    "9": "neuf",
    "10": "dix",
    "12": "douze",
    "15": "quinze",
    "20": "vingt",
    "25": "vingt-cinq",
    "30": "trent",
    "40": "quarant",
    "50": "cinquant",
    "60": "soixant",
    "100": "cent",
}


def instant(scene, m):
    for w in scene["words"]:
        a = N(w["text"]).strip(' ,.;:!?«»"()…')
        b = N(m)
        if a == b or a.endswith("'" + b) or a.startswith(b):
            return w["start"]
    return None


def valide(plan, script, timeline, objets, persos):
    P, S, T = plan["scenes"], script["scenes"], timeline["scenes"]
    E = []
    ouvert = {}
    er = lambda i, m: E.append(f"scène {i + 1} : {m}")
    if len(P) != len(S):
        return [f"{len(P)} scènes décrites pour {len(S)}"]
    for i, (p, s, t) in enumerate(zip(P, S, T)):
        f = p.get("figure")
        txt = N(s["text"]) + " " + " ".join(N(w["text"]) for w in t["words"])
        if f not in FIG:
            er(i, f"schéma inconnu « {f} »")
            continue
        if i == 0 and f not in LARGE:
            er(i, "l'accroche garde une grande image")
        if f != "image" and i > 1 and P[i - 1].get("figure") == f == P[i - 2].get("figure"):
            er(i, "trois fois de suite le même schéma")
        if p.get("lien", "") not in LIENS:
            er(i, f"lien « {p['lien']} » hors de la liste")
        if f != "image" and not any(instant(t, q) is not None for q in p.get("quand", [])):
            er(i, "aucun mot déclencheur trouvé dans la voix")
        L = (
            [p.get("texte", ""), p.get("titre", ""), p.get("unite", ""), p.get("source", ""), p.get("avant", "")]
            + [str(p.get("valeur", ""))]
            + list(p.get("valeurs", []))
            + list(p.get("elements", []))
            + [x for q in p.get("paires", []) for x in (q[0], q[2])]
            + [b[0] for b in p.get("barres", [])]
            + [x for q in p.get("points", []) for x in q]
        )
        for l in L:
            if len(l) > 26 or len(l.split()) > 5:
                er(i, f"« {l} » trop long")
            for n in re.findall(r"\d+", l):
                avant = " ".join(N(x["text"]) for x in S[: i + 1])
                if not (n in avant or MOTS.get(n, "§") in avant):
                    er(i, f"le nombre {n} n'est pas dit")
        if p.get("date") and p["date"] not in txt:
            er(i, f"la date {p['date']} n'est pas dans la scène")
        if f in ("loupe", "mesure") and p.get("focus") not in objets.get(str(i), {}):
            er(i, f"objet « {p.get('focus')} » introuvable dans l'image")
        if f == "relation":
            for k in "ab":
                q = p[k]
                if "objet" in q and q["objet"] not in objets.get(str(i), {}):
                    er(i, f"objet « {q['objet']} » introuvable")
                if "perso" in q and q["perso"] not in persos:
                    er(i, f"personnage « {q['perso']} » inconnu")
        if f == "croyance":
            ouvert[p["id"]] = i
        if f == "verdict":
            if p.get("mot", "") not in {"", "VRAI", "FAUX", "TRAHI"}:
                er(i, f"verdict « {p['mot']} » hors de la liste")
            if p["id"] not in ouvert:
                er(i, "verdict sans croyance avant")
            ouvert.pop(p["id"], None)
    return E + [f"scène {i + 1} : la croyance « {k} » n'est jamais tranchée" for k, i in ouvert.items()]
