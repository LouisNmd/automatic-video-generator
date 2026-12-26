"""Huit erreurs glissées exprès dans le plan de Newton : chacune doit être refusée, pour la bonne raison."""

import copy
import json

from monde import DONNEES
from plan import valide

J = lambda n: json.loads((DONNEES / "newton" / n).read_text(encoding="utf8"))
P, S, T = J("plan.json"), J("script.json"), J("timeline.json")
O = {i: {o["nom"]: o["cadre"] for o in x["objets"]} for i, x in J("reperage.json")["scenes"].items()}
assert valide(P, S, T, O, ["newton"]) == []


def essai(nom, i, attendu, **change):
    p = copy.deepcopy(P)
    p["scenes"][i].update(change)
    trouve = valide(p, S, T, O, ["newton"])
    print("ok " if any(attendu in x for x in trouve) else "RATÉ", nom, "->", trouve)


v = next(i for i, s in enumerate(P["scenes"]) if s["figure"] == "verdict")
essai("nombre inventé", 5, "le nombre 12", unite="MÈTRES 12")
essai("valeur inventée", 5, "le nombre 9", valeur=9)
essai("date absente", 3, "la date 1670", date="1670")
essai("objet absent", 8, "introuvable", focus="télescope")
essai("mot inconnu", 8, "mot déclencheur", quand=["astrolabe"])
essai("verdict oublié", v, "jamais tranchée", figure="image")
essai("schéma inconnu", 4, "schéma inconnu", figure="camembert")
essai("texte trop long", 8, "trop long", texte="UNE PLANCHE DE BOIS PERCÉE D UN TROU")
essai("lien hors liste", 8, "hors de la liste", lien="ET DONC")
