"""Passe le plan et le repérage du prototype (mots français courts) au format de l'app (`diagram_plan.py`).

    python convertir.py        # écrit donnees/<histoire>/app/plan.json et sightings.json
"""

import hashlib
import json
from pathlib import Path

from diagram_plan import DiagramPlan, SceneEntry, Sheet, Sightings

D = Path(__file__).resolve().parent.parent / "donnees"
FIGURES = dict(
    repere="label", question="question", loupe="magnifier", mesure="measure", croyance="belief", verdict="verdict",
    relation="relation", egal="equation", frise="timeline", nombre="number", comparaison="comparison", liste="list",
    image="picture",
)  # fmt: skip


def noeud(q):
    k = next(iter(q))
    return dict(kind=dict(perso="character", objet="object", texte="text")[k], name=q[k])


def fiche(p):
    """Une scène du prototype -> `Sheet`."""
    s = dict(figure=FIGURES[p["figure"]], link=p.get("lien", ""), triggers=p.get("quand", []))
    s |= {new: p[old] for old, new in dict(
        texte="text", date="date", focus="focus", titre="title", id="belief", milieu="between", valeur="value",
        avant="before", unite="unit", ensemble="together", source="source", elements="items",
    ).items() if old in p}  # fmt: skip
    if "vrai" in p:
        s["verdict"] = p.get("mot") or ("VRAI" if p["vrai"] else "FAUX")
    if "genre" in p:
        s["kind"] = dict(vers="towards", refuse="refuses", contre="against")[p["genre"]]
        s["left"], s["right"] = noeud(p["a"]), noeud(p["b"])
    if "paires" in p:
        s["pairs"] = [dict(left=a, sign=o, right=b) for a, o, b in p["paires"]]
    if "points" in p:
        s["points"] = [dict(mark=a, caption=b) for a, b in p["points"]]
    if "barres" in p:
        v = p.get("valeurs", [""] * len(p["barres"]))
        s["bars"] = [dict(name=n, height=h, shown=x) for (n, h), x in zip(p["barres"], v, strict=True)]
    if "sens" in p:
        s["direction"] = dict(eclate="split", rassemble="gather")[p["sens"]]
    return Sheet.model_validate(s)


if __name__ == "__main__":
    for run in ("newton", "darwin", "tartaglia"):
        J = lambda n, run=run: json.loads((D / run / n).read_text(encoding="utf8"))
        plan, rep, script = J("plan.json"), J("reperage.json"), J("script.json")
        sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
        dessins = D / run / "dessins"
        a = DiagramPlan(scenes={
            str(i): SceneEntry(sheet=fiche(p), text=script["scenes"][i]["text"]) for i, p in enumerate(plan["scenes"])
        })  # fmt: skip
        b = Sightings.model_validate(dict(
            scenes={
                i: dict(
                    drawing=sha(dessins / f"scene_{int(i):02d}.png"),
                    objects=[dict(name=o["nom"], box=o["cadre"]) for o in x["objets"]], heads=x["visages"],
                ) for i, x in rep["scenes"].items()
            },
            characters={q: dict(drawing=sha(dessins / "personnages" / f"{q}.png"), head=c)
                        for q, c in rep["personnages"].items()},
        ))  # fmt: skip
        (D / run / "app").mkdir(exist_ok=True)
        for nom, m in (("plan.json", a), ("sightings.json", b)):
            t = json.dumps(m.model_dump(mode="json", exclude_defaults=True), ensure_ascii=False, indent=1)
            (D / run / "app" / nom).write_text(t + "\n", encoding="utf8")
        print(run, len(a.scenes), "fiches,", sum(len(s.objects) for s in b.scenes.values()), "objets")
