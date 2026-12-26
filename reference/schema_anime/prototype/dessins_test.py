"""Dessins de remplacement, faits par le code, aux mêmes emplacements que les vrais (objets et têtes du repérage).

Les vrais dessins ne sont pas publiés. Ceux-ci suffisent pour lancer le prototype et comparer un portage :
`python dessins_test.py` les écrit dans donnees/<histoire>/dessins/. Ils sont déjà dans la branche.
"""

import json
import zlib

import cv2
import numpy as np
from monde import DONNEES

ENCRE = (32, 23, 27)
TONS = {"newton": (58, 74, 108), "darwin": (92, 66, 44), "tartaglia": (84, 128, 190)}  # BGR, proches des vrais


def couleur(nom, k=0):
    h = zlib.crc32(f"{nom}{k}".encode())
    return tuple(int(90 + (h >> (8 * i)) % 150) for i in range(3))


def tete(im, b, nom):
    x0, y0, x1, y1 = b
    c, r = ((x0 + x1) // 2, (y0 + y1) // 2), ((x1 - x0) // 2, (y1 - y0) // 2)
    corps = np.array(
        [(c[0] - 2 * r[0], im.shape[0]), (c[0] - r[0], y1), (c[0] + r[0], y1), (c[0] + 2 * r[0], im.shape[0])]
    )
    cv2.fillPoly(im, [corps], couleur(nom, 1), cv2.LINE_AA)
    cv2.polylines(im, [corps], True, ENCRE, 8, cv2.LINE_AA)
    cv2.ellipse(im, c, r, 0, 0, 360, (150, 190, 235), -1, cv2.LINE_AA)
    cv2.ellipse(im, c, r, 0, 0, 360, ENCRE, 9, cv2.LINE_AA)
    for s in (-1, 1):
        cv2.circle(im, (c[0] + s * r[0] // 3, c[1] - r[1] // 8), max(6, r[0] // 9), ENCRE, -1, cv2.LINE_AA)
    cv2.line(im, (c[0] - r[0] // 3, c[1] + r[1] // 2), (c[0] + r[0] // 3, c[1] + r[1] // 2), ENCRE, 9, cv2.LINE_AA)


def objet(im, b, nom):
    """Rond, losange ou rectangle selon le nom : de quoi passer, ou non, la découpe."""
    x0, y0, x1, y1 = b
    c = ((x0 + x1) // 2, (y0 + y1) // 2)
    forme = zlib.crc32(nom.encode()) % 3
    if forme == 0:
        p = cv2.ellipse2Poly(c, ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 6)
    elif forme == 1:
        p = np.array([(c[0], y0), (x1, c[1]), (c[0], y1), (x0, c[1])])
    else:
        p = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    cv2.fillPoly(im, [p], couleur(nom), cv2.LINE_AA)
    cv2.polylines(im, [p], True, ENCRE, 10, cv2.LINE_AA)


def decor(ton, graine, w=1080, h=1920):
    r = np.random.default_rng(graine)
    im = np.full((h, w, 3), ton, np.uint8)
    sol = int(h * r.uniform(0.62, 0.8))
    im[sol:] = (np.array(ton) * 0.7).astype(np.uint8)
    for _ in range(5):
        x, y, l, k = int(r.uniform(0, w)), int(r.uniform(0, sol)), int(r.uniform(90, 260)), r.uniform(0.75, 1.25)
        cv2.rectangle(im, (x, y), (x + l, y + int(l * 1.4)), tuple(int(min(255, v * k)) for v in ton), -1)
        cv2.rectangle(im, (x, y), (x + l, y + int(l * 1.4)), ENCRE, 5, cv2.LINE_AA)
    cv2.line(im, (0, sol), (w, sol), ENCRE, 7, cv2.LINE_AA)
    return im


def px(b, w=1080, h=1920):
    return [round(v * s / 1000) for v, s in zip(b, (w, h, w, h))]


if __name__ == "__main__":
    for run, ton in TONS.items():
        rep = json.loads((DONNEES / run / "reperage.json").read_text(encoding="utf8"))
        d = DONNEES / run / "dessins"
        (d / "personnages").mkdir(parents=True, exist_ok=True)
        for i, x in rep["scenes"].items():
            im = decor(ton, zlib.crc32(f"{run}{i}".encode()))
            for b in x["visages"]:
                tete(im, px(b), run)
            for o in x["objets"]:
                objet(im, px(o["cadre"]), o["nom"])
            cv2.imwrite(str(d / f"scene_{int(i):02d}.png"), im, [cv2.IMWRITE_PNG_COMPRESSION, 9])
        for q, b in rep["personnages"].items():
            im = decor(ton, zlib.crc32(q.encode()))
            tete(im, px(b), q)
            cv2.imwrite(str(d / "personnages" / f"{q}.png"), im, [cv2.IMWRITE_PNG_COMPRESSION, 9])
