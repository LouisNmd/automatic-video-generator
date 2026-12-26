"""Montage « schéma animé » automatique : un monde 2D où chaque scène est un bloc (image + schéma), relié au suivant par
une flèche, et une caméra qui passe de l'un à l'autre. L'image à l'instant t est une **fonction pure** de t : une scène
rendue seule donne les mêmes pixels que dans la vidéo entière.

Entrées : script, minutage de la voix, dessins, sous-titres, plan de montage, repérage (cadres). Aucune position saisie.
Repère d'un bloc : origine au centre du bloc, x à droite, y en bas, une unité = un pixel à l'échelle 1.
"""

import json
import math
import os
from pathlib import Path

import cv2
import numpy as np
import objets
from dessin import *
from plan import instant, valide

DONNEES = Path(os.environ.get("DONNEES") or Path(__file__).resolve().parent.parent / "donnees")
THEMES = dict(
    nuit=dict(fond="#1a1b46", grille="#292a5e", grille2="#343675", fleche=YEL, trait=CREAM, liseret=CREAM),
    papier=dict(fond="#ecd9b0", grille="#d9c391", grille2="#d9c391", fleche=RED, trait=INK, liseret=CREAM),
    brique=dict(fond="#5b2230", grille="#6d3040", grille2="#7d3b4c", fleche=YEL, trait=CREAM, liseret=CREAM),
)
#: Taille visée d'un bloc, pas de la grille du monde, point de l'écran où la caméra pose ce qu'elle regarde.
SW, SH = 1000, 1060
GX, GY = 1420, 1500
ANC = (540, 655)


def theme(ims):
    """Le fond le plus éloigné des couleurs des images : elles s'en détachent toujours."""
    m = np.mean(
        [
            cv2.cvtColor(cv2.resize(i, (24, 40), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
            .reshape(-1, 3)
            .astype(np.float32)
            .mean(0)
            for i in ims
        ],
        0,
    )
    d = {
        k: float(
            np.linalg.norm(
                (cv2.cvtColor(np.uint8([[rgb(v["fond"])]]), cv2.COLOR_BGR2LAB)[0, 0].astype(np.float32) - m)
                * [0.5, 1.2, 1.2]
            )
        )
        for k, v in THEMES.items()
    }
    return max(d, key=d.get), d


def fond(th, cote=1800):
    """Un carreau de fond répété à l'infini : grain doux et quadrillage (pas de 90 et 450, d'où un côté multiple de
    450). Dessiner le fond du monde entier demandait 1,9 Go de mémoire."""
    r = np.random.default_rng(5)
    n = np.tile(r.normal(0, 1, (cote // 16, cote // 16)).astype(np.float32), (3, 3))
    n = cv2.GaussianBlur(n, (0, 0), 10)
    n = cv2.resize(n, (3 * cote, 3 * cote))[cote : 2 * cote, cote : 2 * cote]
    n /= np.abs(n).max()
    im = np.clip(np.array(rgb(th["fond"]), np.float32) + n[..., None] * 13, 0, 255).astype(np.uint8)
    for s, c, l in ((90, "grille", 2), (450, "grille2", 4)):
        for x in range(0, cote + 1, s):
            cv2.line(im, (x, 0), (x, cote), rgb(th[c]), l)
            cv2.line(im, (0, x), (cote, x), rgb(th[c]), l)
    return im


def soustitres(run, cut):
    """Pour chaque scène, le bord haut des sous-titres à l'écran : aucune étiquette ne descend plus bas."""
    st, cu, _mv = {}, [], 650
    h = lambda x: sum(float(a) * b for a, b in zip(x.split(":"), (3600, 60, 1)))
    for l in open(DONNEES / run / "captions.ass", encoding="utf8"):
        if l.startswith("Style:"):
            q = l[6:].split(",")
            st[q[0].strip()] = (float(q[2]), float(q[21]))
        elif l.startswith("Dialogue:"):
            q = l.split(",", 9)
            cu.append((h(q[1]), h(q[2]), q[3].strip(), q[9].count("\\N") + 1))
    return [
        min(
            [
                1920 - st[k][1] - n * st[k][0] - 0.15 * st[k][0] - 6
                for a, b, k, n in cu
                if b > cut[i] + 0.05 and a < cut[i + 1] - 0.05
            ]
            or [1172]
        )
        - 36
        for i in range(len(cut) - 1)
    ]


def lire(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), 1)


def dessin(dossier, i):
    """Le dessin de la scène, ramené à 1080 x 1920."""
    im = lire(next(iter(sorted(dossier.glob(f"scene_{i:02d}.*")))))
    if im.shape[1] == 1080:
        return im
    return cv2.resize(im, (1080, 1920), interpolation=cv2.INTER_AREA if im.shape[1] > 1080 else cv2.INTER_CUBIC)


class Monde:
    def __init__(s, run):
        J = lambda n: json.load(open(DONNEES / run / n, encoding="utf8"))
        s.run, s.S, s.TL, s.P = run, J("script.json"), J("timeline.json")["scenes"], J("plan.json")
        rep = J("reperage.json")
        # Cadres donnés par l'appel vision, en millièmes de l'image : objets par scène, têtes par scène et par personnage.
        s.O = {i: {o["nom"]: o["cadre"] for o in x["objets"]} for i, x in rep["scenes"].items()}
        s.heads = {
            i: [[b[0] * 1.08, b[1] * 1.92, b[2] * 1.08, b[3] * 1.92] for b in x["visages"]]
            for i, x in rep["scenes"].items()
        }
        casts = sorted((DONNEES / run / "dessins" / "personnages").glob("*.*"))
        pb = valide(s.P, s.S, dict(scenes=s.TL), s.O, [c.stem for c in casts])
        assert not pb, pb
        s.n = len(s.TL)
        s.im = [dessin(DONNEES / run / "dessins", i) for i in range(s.n)]
        s.cast = {c.stem: lire(c) for c in casts}
        for q, c in s.cast.items():
            h, w = c.shape[:2]
            b = rep["personnages"][q]
            s.heads[q] = [[b[0] * w / 1000, b[1] * h / 1000, b[2] * w / 1000, b[3] * h / 1000]]
        s.nom = {c["id"]: c["name"].split()[-1].upper() for c in s.S["cast"]}
        s.th_nom, s.th_d = theme(s.im)
        s.th = THEMES[s.th_nom]
        s.cut = [x["start"] for x in s.TL] + [s.TL[-1]["start"] + s.TL[-1]["duration"]]
        s.total = round(s.cut[-1] * FPS)
        s.notes = []
        #: Scènes animées : numéro -> fonction (image k de la scène) -> image BGR 1080 x 1920. Vide : dessins fixes.
        s.vivant = {}
        s._vif = {}
        s.bas = soustitres(run, s.cut)
        # ---- parcours en serpentin : le nombre de colonnes donne la forme la plus proche d'un écran vertical
        s.nc = min(range(2, 6), key=lambda c: abs((c * GX) / (math.ceil(s.n / c) * GY) - 9 / 16))
        r = np.random.default_rng(11)
        s.pos = []
        for i in range(s.n):
            l, c = divmod(i, s.nc)
            c = s.nc - 1 - c if l % 2 else c
            s.pos.append(np.array([c * GX + r.uniform(-40, 40), l * GY + r.uniform(-45, 45)]))
        s.rot = [(1 if i % 2 else -1) * (0.5 + 0.7 * r.random()) for i in range(s.n)]
        s.cr = {}
        s.dive = {}
        fo = lambda i: s.P["scenes"][i].get("focus") or next(iter(s.O.get(str(i), {})), None)
        for i in range(1, s.n):
            if (
                fo(i)
                and fo(i) == fo(i - 1)
                and not s.P["scenes"][i - 1].get("lien")
                and all(i - j >= 3 for j in s.dive)
            ):
                s.dive[i] = fo(i)
        s.bl = [s.bloc(i) for i in range(s.n)]
        s.camera()
        s.fleches()
        s.bg = Fond(fond(s.th))

    # ---------- outils de placement
    def boite(s, i, nom):
        b = s.O[str(i)][nom]
        return [b[0] * 1.08, b[1] * 1.92, b[2] * 1.08, b[3] * 1.92]

    def cadrage(s, i, w, h, focus=None, pf=1.5):
        """Fenêtre de l'image pour un cadre w x h : pleine largeur, placée pour garder l'objet puis les têtes, avec de l'air au-dessus."""
        a = w / h
        ww = 1080
        hh = ww / a
        if hh > 1920:
            hh = 1920
            ww = hh * a
        T = [(np.array(b, float), 1.0) for b in s.heads.get(str(i), [])[:2]]
        if focus:
            T.append((np.array(s.boite(i, focus)), pf))
        if not T:
            T = [(np.array([250, 650, 830, 1270.0]), 1.0)]
        best = None
        for y in np.linspace(0, 1920 - hh, 60):
            sc = 0
            for b, p in T:
                bh = b[3] - b[1]
                inn = max(0, min(b[3], y + hh) - max(b[1] - 0.10 * bh, y)) / (1.10 * bh)
                mid = 1 - abs((b[1] + b[3]) / 2 - (y + 0.46 * hh)) / hh
                sc += p * (inn + 0.25 * mid)
            if best is None or sc > best[0]:
                best = (sc, y)
        x = (1080 - ww) / 2
        return [x, best[1], x + ww, best[1] + hh]

    def proj(s, cr, w, h, b):
        k = w / (cr[2] - cr[0])
        return [
            (b[0] - cr[0]) * k - w / 2,
            (b[1] - cr[1]) * k - h / 2,
            (b[2] - cr[0]) * k - w / 2,
            (b[3] - cr[1]) * k - h / 2,
        ]

    def place(s, w, h, cands, obs, lim=(-SW / 2, -SH / 2, SW / 2, SH / 2)):
        """Parmi des places candidates, celle qui cache le moins (têtes, objet, autres étiquettes). Jamais plus bas que
        `yb`, le haut des sous-titres dans le repère du bloc."""
        lim = (*lim[:3], min(lim[3], s.yb))
        best = None
        cands = [(x, y, n * 0.004) for n, (x, y) in enumerate(cands)] + [
            (x, y, 0.12 + 0.10 * (1 - max(abs(x) / (SW / 2), abs(y) / (SH / 2))))
            for x in np.linspace(lim[0] + w / 2, lim[2] - w / 2, 9)
            for y in np.linspace(lim[1] + h / 2, lim[3] - h / 2, 11)
        ]
        for x, y, c0 in cands:
            x = min(max(x, lim[0] + w / 2), lim[2] - w / 2)
            y = min(max(y, lim[1] + h / 2), lim[3] - h / 2)
            c = c0
            for b, p in obs:
                ox = max(0, min(x + w / 2, b[2]) - max(x - w / 2, b[0]))
                oy = max(0, min(y + h / 2, b[3]) - max(y - h / 2, b[1]))
                c += p * ox * oy / (w * h) + p * 0.5 * ox * oy / max(1, (b[2] - b[0]) * (b[3] - b[1]))
            if best is None or c < best[0]:
                best = (c, x, y)
        s.cout = best[0]
        return best[1], best[2]

    def quand(s, i, k=0, d=None):
        q = s.P["scenes"][i].get("quand", [])
        t = [instant(s.TL[i], w) for w in q]
        t = [x for x in t if x is not None]
        v = (
            t[k]
            if k < len(t)
            else (
                d
                if d is not None
                else (t[-1] + 0.35 * (k - len(t) + 1) if t else s.cut[i] + 0.3 * (s.cut[i + 1] - s.cut[i]))
            )
        )
        return min(max(v - 0.06, s.cut[i] + 0.34), s.cut[i + 1] - 0.55)

    def objet(s, i, nom, size, loupe=False):
        """Découpe si elle est sûre, sinon loupe ronde. Renvoie l'image, son demi-encombrement et le mode."""
        b = s.O[str(i)][nom]
        M, d, org = objets.sticker(s.im[i], b)
        if d["ok"] and not loupe:
            sp = autocollant(s.im[i], M, org, size)
            return sp, (sp.w / 2 - 14, sp.h / 2 - 14), "découpe"
        x0, y0, x1, y1 = s.boite(i, nom)
        r = max(max(x1 - x0, y1 - y0) * 0.62, 150)
        r = min(r, 520)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if (y1 - y0) > 1.5 * (x1 - x0) and (y1 - y0) > 420:
            r = max(150, 0.72 * (x1 - x0))
            cy = y0 + 0.86 * r  # objet tout en hauteur : on montre le haut
        cx = min(max(cx, r), 1080 - r) if r < 540 else 540
        cy = min(max(cy, r), 1920 - r)
        q = int(size * 0.94)
        sp = carte(s.im[i], [cx - r, cy - r, cx + r, cy + r], q, q, b=16, r=0, rond=True)
        return sp, (q / 2 + 16, q / 2 + 16), "loupe"

    def noeud(s, i, q, size, loupe=False):
        if "perso" in q:
            im = s.cast[q["perso"]]
            b = s.heads[q["perso"]][0]
            r = 0.72 * max(b[2] - b[0], b[3] - b[1])
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2 + 0.06 * (b[3] - b[1])
            z = int(size * 0.94)
            return (
                carte(im, [cx - r, cy - r, cx + r, cy + r], z, z, b=15, r=0, rond=True),
                z / 2 + 15,
                s.nom.get(q["perso"], ""),
            )
        if "objet" in q:
            sp, h, _ = s.objet(i, q["objet"], size, loupe)
            return sp, max(h), ""
        sp = etiquette(q["texte"], 64, CREAM, maxw=size * 1.5)
        return sp, sp.w / 2, ""

    def vif(s, i, t, sp):
        """Le cadre de la scène i à l'instant t : son dessin, ou l'image de l'animation. Avant la scène, sa première
        image ; après, sa dernière : un bloc voisin ne demande donc jamais toute l'animation d'une autre scène."""
        if i not in s.vivant:
            return sp
        a, b = round(s.cut[i] * FPS), round(s.cut[i + 1] * FPS)
        k = min(max(int(math.floor(t * FPS + 1e-6)) - a, 0), b - a - 1)
        if s._vif.get(i, (None,))[0] != k:
            s._vif[i] = (k, carte_vivante(sp, s.vivant[i](k)))
        return s._vif[i][1]

    # ---------- un bloc par scène
    def bloc(s, i):
        p = s.P["scenes"][i]
        f = p["figure"]
        s.yb = s.bas[i] - ANC[1]
        E = []
        obs = []
        t0 = s.cut[i]
        th = s.th
        inv = i % 2 == 1 and i > 0
        large = f in ("question", "loupe", "repere", "mesure", "image")
        add = lambda t, b, fn, z=0: E.append(dict(t=t, b=b, f=fn, z=z))

        def pose(sp, x, y, t, rot=0, d=0.32, sur=1.9, eclat=None, z=0):
            vw, vh = getattr(sp, "vis", (sp.w, sp.h))
            b = (x - vw / 2, y - vh / 2, x + vw / 2, y + vh / 2)

            def g(im, A, u):
                q = pop(u - t, d, sur)
                if q > 0:
                    put(im, sp, mul(A, T(x, y, q, rot + (1 - min(1, q)) * -10)))
                if eclat:
                    burst(
                        im,
                        mul(A, T(x, y, 1, rot)),
                        sp.w / 2 - 10,
                        sp.h / 2 - 10,
                        (u - t - 0.09) / 0.3,
                        th["trait"] if th["trait"] != INK else INK,
                        14,
                        8,
                        i,
                        70,
                    )

            add(t, b, g, z)
            E[-1]["lab"] = True
            return b

        # image de la scène
        if large:
            w, h, cy = 880, 1000, 0
        else:
            w, h, cy = 880, 540, (250 if inv else -255)
        dem = p.get("focus") or (p.get("a", {}).get("objet") if f == "relation" else None)
        foc = dem or next(iter(s.O.get(str(i), {})), None)
        vis_ = s.heads.get(str(i), [])
        if f in ("nombre", "comparaison"):
            w, h, cy = 430, 960, 0
        if large and foc:
            fo_ = s.boite(i, foc)
            fh = fo_[3] - fo_[1]
            un = [fo_] + [[b[0], b[1] + 0.2 * (b[3] - b[1]), b[2], b[3]] for b in vis_[:1]]
            un = max(b[3] for b in un) - min(b[1] for b in un)
            fh = un if un < 0.95 * 1080 * 1030 / 610 else fh  # objet et visage ensemble quand un format le permet
            for w, h in ((880, 1000), (760, 1020), (700, 1030), (610, 1030)):
                if fh < 0.95 * 1080 * h / w:
                    break
        if not large and f not in ("nombre", "comparaison"):
            su = [s.boite(i, foc)] if foc and (dem or not vis_) else []
            su += vis_[:2]
            su = su or [[0, 600, 1080, 1200]]
            ht = max(b[3] for b in su) - min(b[1] for b in su)
            for w, h in ((880, 540), (740, 580), (600, 600), (440, 620)):
                if ht < 0.86 * 1080 * h / w:
                    break
            cy = 250 - (h - 540) / 2 + 10 if inv else -255 + (h - 540) / 2 - 10
        cx0 = 0 if f not in ("nombre", "comparaison") else (-275 if i % 2 else 275)
        cr = s.cadrage(i, w, h, foc, 1.5 if dem or not vis_ else 0.5)
        s.cr[i] = (cr, w, h, cy)
        sp = carte(s.im[i], cr, w, h)
        ta = 0 if i == 0 else t0 - 9 if i in s.dive else t0 - 0.14

        def im_(im, A, u):
            q = back(cl((u + 0.16) / 0.36), 1.3) if i == 0 else pop(u - ta, 0.34, 1.35)
            if q > 0:
                put(
                    im,
                    s.vif(i, u, sp),
                    mul(
                        A,
                        T(
                            cx0,
                            cy,
                            q * (1 + 0.006 * max(0, min(u, s.cut[i + 1]) - t0)),
                            (1 - min(1, q)) * (9 if i % 2 else -9),
                        ),
                    ),
                )
            if i not in s.dive:
                burst(
                    im, mul(A, T(cx0, cy)), w / 2 + 20, h / 2 + 20, (u - ta - 0.10) / 0.32, th["trait"], 18, 9, i, 110
                )

        add(-1, (cx0 - w / 2 - 20, cy - h / 2 - 20, cx0 + w / 2 + 20, cy + h / 2 + 20), im_, -1)
        P = lambda b: (lambda q: [q[0] + cx0, q[1] + cy, q[2] + cx0, q[3] + cy])(s.proj(cr, w, h, b))
        H = [P(b) for b in s.heads.get(str(i), [])[:3]]
        obs += [(b, 3.0) for b in H]
        if foc:
            fb = P(s.boite(i, foc))
            obs.append((fb, 2.0))
        obs += [(P(s.boite(i, k)), 1.0) for k in s.O.get(str(i), {}) if k != foc]

        def date():
            if p.get("date"):
                d = etiquette(p["date"], 116, RED)
                x, y = s.place(
                    d.w,
                    d.h,
                    [
                        (cx0 - w / 2 + 130, cy - h / 2 + 10),
                        (cx0 + w / 2 - 130, cy - h / 2 + 10),
                        (cx0 - w / 2 + 130, cy + h / 2 - 10),
                        (cx0 + w / 2 - 130, cy + h / 2 - 10),
                    ],
                    obs,
                )
                td = instant(s.TL[i], p["date"])
                b = pose(d, x, y, max(t0 + 0.30, (td or t0) - 0.05), -7 if x < 0 else 7, eclat=True, z=3)
                obs.append((b, 6.0))

        Z = -275 - (h - 540) / 4 if inv else 275 + (h - 540) / 4
        t1 = s.quand(i)  # milieu de la zone de schéma
        if f == "image":  # repli : l'image seule, sans étiquette (sauf une date dite)
            date()
        elif f == "repere":
            date()
            for z in (84, 72, 62):  # image chargée : étiquette plus petite plutôt que posée sur ce qu'elle montre
                g = etiquette(p["texte"], z, maxw=760 * z / 84)
                x, y = s.place(g.w, g.h, [(0, h / 2 - 30), (0, -h / 2 + 30), (-120, h / 2 - 150)], obs)
                if s.cout < 0.30:
                    break
            pose(g, x, y, t1, -2.5, z=2)
        elif f == "question":
            g = etiquette(p["texte"], 84, maxw=760)
            x, y = s.place(g.w, g.h, [(0, -h / 2 + 20), (0, h / 2 - 40)] if i else [(0, -h / 2 + 30)], obs)
            b = pose(g, x, y, t1, -2.5, z=2)
            obs.append((b, 6.0))
            q = text("?", 400, RED, 16, CREAM)
            x, y = s.place(
                q.w * 0.7, q.h * 0.7, [(330, -250), (-330, -250), (340, 40), (-340, 40), (340, 250), (-340, 250)], obs
            )
            add(
                t1 + 0.12,
                (x - 140, y - 190, x + 140, y + 190),
                lambda im, A, u: put(
                    im,
                    q,
                    mul(
                        A,
                        T(
                            x,
                            y,
                            pop(u - t1 - 0.12, 0.34, 2.6),
                            (8 if x > 0 else -8) + 5 * math.sin((u - t1) * 7) * math.exp(-1.5 * max(0, u - t1)),
                        ),
                    ),
                ),
                3,
            )
        elif f in ("loupe", "mesure"):
            date()
            fx, fy = (fb[0] + fb[2]) / 2, (fb[1] + fb[3]) / 2
            if f == "loupe" and (fb[2] - fb[0]) > 0.40 * w:
                g = etiquette(p["texte"], 80, maxw=700)
                rx, ry = min(w * 0.46, (fb[2] - fb[0]) / 2 + 18), min(h * 0.46, (fb[3] - fb[1]) / 2 + 18)
                fx, fy = (
                    min(max(fx, -w / 2 + rx - 10), w / 2 - rx + 10),
                    min(max(fy, -h / 2 + ry - 10), h / 2 - ry + 10),
                )
                x, y = s.place(
                    g.w,
                    g.h,
                    [(sx * 250, sy * 440) for sy in (1, -1) for sx in (1, -1)],
                    [(b, q) if b is not fb else (fb, 1.2) for b, q in obs],
                )
                rg = scribble(fx, fy, rx, ry, 1.10, i + 3, 0)
                s.notes.append((i + 1, p["focus"], "entouré", 0))

                def en(im, A, u):
                    k = cut(rg, 0, io((u - t1 + 0.20) / 0.5, 2.2))
                    z = sc(A)
                    if k is not None:
                        k = ap(A, k)
                        line(im, k, INK, 24 * z)
                        line(im, k, YEL, 13 * z)

                add(t1 - 0.2, (fx - rx, fy - ry, fx + rx, fy + ry), en, 1)
                pose(g, x, y, t1 + 0.16, -3 if x < 0 else 3, eclat=True, z=3)
            elif f == "loupe":
                g = etiquette(p["texte"], 70, maxw=560)
                for z in (470, 420, 370, 320):
                    ob, (hw, hh), mode = s.objet(i, p["focus"], z)
                    BW, BH = max(2 * hw, g.w), 2 * hh + g.h - 26
                    x, y = s.place(
                        BW,
                        BH,
                        [(sx * 300, sy * 300) for sx in (1, -1) for sy in (1, -1)]
                        + [(300, 0), (-300, 0), (0, 330), (0, -330)],
                        obs,
                        (-SW / 2 - 30, -SH / 2 - 20, SW / 2 + 30, SH / 2 + 30),
                    )
                    if s.cout < 0.35:
                        break
                s.notes.append((i + 1, p["focus"], mode, z))
                oy = y - BH / 2 + hh
                gy = y + BH / 2 - g.h / 2
                rx, ry = min(230, (fb[2] - fb[0]) / 2 + 22), min(300, (fb[3] - fb[1]) / 2 + 22)
                rg = scribble(fx, fy, rx, ry, 1.12, i + 3, 0)

                def lp(im, A, u):
                    k = cut(rg, 0, io((u - t1 + 0.30) / 0.34, 2.2))
                    z = sc(A)
                    if k is not None:
                        k = ap(A, k)
                        line(im, k, INK, 20 * z)
                        line(im, k, YEL, 11 * z)
                    v = np.array([x - fx, oy - fy], float)
                    L = np.hypot(*v)
                    a0 = np.array([fx, fy]) + v / max(1, L) * min(
                        L * 0.4, (abs(v[0]) * rx + abs(v[1]) * ry) / max(1, L) + 8
                    )
                    a1 = np.array([x, oy]) - v / max(1, L) * (hw * 0.93)
                    if L > hw + 90:
                        n = np.array([-v[1], v[0]]) / L * 46
                        arrow(
                            im,
                            bez(a0, a0 + (a1 - a0) * 0.35 + n, a0 + (a1 - a0) * 0.7 + n, a1),
                            A,
                            17,
                            YEL,
                            io((u - t1 + 0.04) / 0.26, 2.2),
                            ol=6,
                        )
                    q = io((u - t1) / 0.42, 2.4)  # l'objet sort de l'image et vient à sa place
                    if q > 0:
                        k0 = max(0.12, (fb[2] - fb[0]) / (2 * hw))
                        put(
                            im,
                            ob,
                            mul(
                                A,
                                T(
                                    lerp(fx, x, q),
                                    lerp(fy, oy, q) - 90 * math.sin(pi * q),
                                    lerp(min(1, k0), 1, q) * (1 + 0.05 * math.sin(pi * q)),
                                    (1 - q) * -14 + (3 if x > 0 else -3),
                                ),
                            ),
                        )

                add(t1 - 0.3, (x - hw, oy - hh, x + hw, oy + hh), lp, 2)
                pose(g, x, gy, t1 + 0.30, -3 if x > 0 else 3, z=3)
            else:
                vert = (fb[3] - fb[1]) >= (fb[2] - fb[0])
                g = etiquette(p["texte"], 78, maxw=520)
                if vert:
                    y0, y1 = max(fb[1], cy - h / 2 + 30), min(fb[3], cy + h / 2 - 30)
                    sd = 1 if fx < 0 else -1
                    x = min(max(fx + sd * ((fb[2] - fb[0]) / 2 + 46), -440), 440)
                    a, b_ = (x, y0), (x, y1)
                    gx, gy = x + sd * (g.w / 2 + 14), (y0 + y1) / 2
                    gx = min(max(gx, -SW / 2 + g.w / 2), SW / 2 - g.w / 2)
                    gy = min(gy, s.yb - g.h / 2)
                else:
                    x0, x1 = max(fb[0], -w / 2 + 30), min(fb[2], w / 2 - 30)
                    sd = 1 if fy < cy else -1
                    y = min(max(fy + sd * ((fb[3] - fb[1]) / 2 + 46), -460), 460)
                    a, b_ = (x0, y), (x1, y)
                    gx, gy = (x0 + x1) / 2, y + sd * (g.h / 2 + 18)
                    gx = min(max(gx, -SW / 2 + g.w / 2), SW / 2 - g.w / 2)
                a, b_ = np.array(a, float), np.array(b_, float)
                mi = (a + b_) / 2

                def ms(im, A, u):
                    q = io((u - t1 + 0.10) / 0.45, 2.4)
                    if q > 0:
                        for e in (a, b_):
                            arrow(im, np.linspace(mi, mi + (e - mi) * q, 12), A, 17, YEL, 1, ol=6)
                        n = np.array([1, 0]) if vert else np.array([0, 1])
                        if q > 0.97:
                            for e in (a, b_):
                                k = ap(A, [e - n * 36, e + n * 36])
                                line(im, k, INK, 24 * sc(A))
                                line(im, k, YEL, 11 * sc(A))

                add(t1 - 0.1, (min(a[0], b_[0]) - 40, min(a[1], b_[1]), max(a[0], b_[0]) + 40, max(a[1], b_[1])), ms, 2)
                pose(g, gx, gy, t1 + 0.18, -3, z=3)
        else:
            date()
            if f in ("croyance", "verdict"):
                src = (
                    p
                    if f == "croyance"
                    else next(q for q in s.P["scenes"] if q.get("id") == p["id"] and q["figure"] == "croyance")
                )
                g = etiquette(src["texte"], 92, CREAM, maxw=740)
                y = Z + 36
                ti = etiquette(src["titre"], 50, YEL, maxw=500)
                if f == "croyance":
                    pose(g, 0, y, t1, -1.5, eclat=True, z=2)
                    pose(ti, -g.w / 2 + ti.w / 2 - 14, y - g.h / 2 - ti.h / 2 + 22, max(t0 + 0.4, t1 - 0.35), -4, z=3)
                    q = text("?", 230, RED, 12, CREAM)
                    x = min(g.w / 2 + 48, 440)
                    add(
                        t1 + 0.2,
                        (x - 80, y - 110, x + 80, y + 110),
                        lambda im, A, u: put(im, q, mul(A, T(x, y - 10, pop(u - t1 - 0.25, 0.32, 2.6), 10))),
                        4,
                    )
                else:
                    ta_ = max(t0 + 0.42, t1 - 0.75)
                    pose(g, 0, y, ta_, -1.5, z=2)
                    ok = p["vrai"]
                    st = etiquette(
                        p.get("mot") or ("VRAI" if ok else "FAUX"), 120, rgb("#3fb556") if ok else RED, col=CREAM
                    )
                    g.w / 2 - 34
                    if not ok:

                        def ba_(im, A, u):
                            for j, (yy, hw_) in enumerate(g.L):
                                k = cut(
                                    np.array(
                                        [(-hw_ - 22, y + yy + 12.0), (0, y + yy + 2.0), (hw_ + 22, y + yy - 14.0)]
                                    ),
                                    0,
                                    io((u - t1 - 0.14 * j) / 0.24, 2.2),
                                )
                                if k is not None:
                                    k = ap(A, k)
                                    line(im, k, INK, 27 * sc(A))
                                    line(im, k, RED, 15 * sc(A))

                        add(t1, (0, y, 0, y), ba_, 3)
                    pose(
                        st,
                        min(300, g.w / 2 - 60),
                        y + g.h / 2 + 36 if not inv else y + g.h / 2 + 30,
                        t1 + 0.22,
                        -9,
                        sur=2.8,
                        eclat=True,
                        z=5,
                    )
            elif f == "egal":
                R = p["paires"]
                n = len(R)
                for j, (a, o, b_) in enumerate(R):
                    y = Z + (j - (n - 1) / 2) * 175
                    fl = lambda x, q: None if x in COUL else (CREAM if q == 0 else YEL)
                    so = signe(o, s.th_nom)
                    ta_, tb = s.quand(i, j if n > 1 else 0), (s.quand(i, j) + 0.38 if n > 1 else s.quand(i, 1))
                    tb = max(tb, ta_ + 0.3)
                    for z in (84, 76, 68, 60):
                        ga, gb = [etiquette(x, z, fl(x, q), maxw=2000) for q, x in enumerate((a, b_))]
                        tot = ga.w + gb.w + 120
                        if tot <= SW - 10:
                            break
                    if tot <= SW - 10:
                        x0 = -tot / 2
                        pose(ga, x0 + ga.w / 2, y, ta_, -2, z=2)
                        pose(so, x0 + ga.w + 60, y, tb - 0.14, 0, z=3)
                        pose(gb, x0 + ga.w + 120 + gb.w / 2, y, tb, 2, eclat=True, z=2)
                    else:
                        ga, gb = [etiquette(x, 84, fl(x, q), maxw=860) for q, x in enumerate((a, b_))]
                        hs = 92
                        tot = ga.h + gb.h + hs
                        y0 = y - tot / 2
                        pose(ga, 0, y0 + ga.h / 2, ta_, -1.5, z=2)
                        pose(so, 0, y0 + ga.h + hs / 2, tb - 0.14, 0, z=3)
                        pose(gb, 0, y0 + ga.h + hs + gb.h / 2, tb, 1.5, eclat=True, z=2)
            elif f == "nombre":
                X = -cx0 * 0.92
                un = etiquette(p["unite"], 64, maxw=480)
                C_ = {}
                v1 = text(str(p["valeur"]), 360, CREAM if s.th_nom != "papier" else RED, 16, INK)
                zf = min(1, 470 / v1.w)

                def nb(im, A, u):
                    q = pop(u - t1, 0.3, 1.8)
                    if q <= 0:
                        return
                    v = int(round(p["valeur"] * oc((u - t1) / 0.7, 3)))
                    if v not in C_:
                        C_[v] = text(str(v), 360, CREAM if s.th_nom != "papier" else RED, 16, INK)
                    put(
                        im,
                        C_[v],
                        mul(
                            A, T(X, -40, zf * q * (1 + 0.10 * math.exp(-9 * max(0, u - t1 - 0.7)) * (u > t1 + 0.7)), -2)
                        ),
                    )

                add(t1, (X - 230, -190, X + 230, 130), nb, 2)
                pose(un, X, 210, t1 + 0.35, -2, z=3)
                if p.get("avant"):
                    av = etiquette(p["avant"], 56, CREAM)
                    pose(av, X, -270, t1 - 0.05, -4, z=3)
            elif f == "comparaison":
                B = p["barres"]
                mx = max(b[1] for b in B)
                X = -cx0 * 0.94
                n = len(B)
                L = soeurs([b[0] for b in B], 54, 500 / n - 6, 30, lambda x: None if x in COUL else CREAM)
                bas = 400
                top = -330 + (90 if p.get("valeurs") else 0)
                full = bas - top
                if p.get("titre"):
                    g = etiquette(p["titre"], 56, YEL, maxw=480)
                    pose(g, X, -430, max(t0 + 0.35, t1 - 0.3), -2, z=3)
                add(
                    t1 - 0.2,
                    (X - 240, bas - 4, X + 240, bas + 4),
                    lambda im, A, u: (lambda k: None if k is None else line(im, ap(A, k), s.th["trait"], 9 * sc(A)))(
                        cut(np.array([(X - 240.0, bas), (X + 240.0, bas)]), 0, io((u - t1 + 0.2) / 0.3, 2.2))
                    ),
                    0,
                )
                for j, (b, l) in enumerate(zip(B, L)):
                    x = X + (j - (n - 1) / 2) * 500 / n
                    tj = t1 if p.get("ensemble") else t1 + 0.32 * j
                    pose(l, x, bas + l.h / 2 + 16, tj - 0.12, 0, z=2)
                    c = rgb(COUL[b[0]]) if b[0] in COUL else (YEL if j == 0 else ORA)
                    hb = max(40, full * b[1] / mx)
                    bw = 330 / n

                    def ba(im, A, u, x=x, tj=tj, c=c, hb=hb):
                        q = oc((u - tj) / (1.2 if p.get("ensemble") else 0.6), 2.4)
                        if q > 0.02:
                            pol = ap(A, rr(x - bw / 2, bas - hb * q, bw, hb * q - 4, 16))
                            poly(im, pol, c, INK, 14 * sc(A))
                            poly(im, pol, c)

                    add(tj, (x - bw / 2, bas - hb, x + bw / 2, bas), ba, 1)
                    if p.get("valeurs"):
                        v = text(
                            p["valeurs"][j],
                            96,
                            CREAM if s.th_nom != "papier" else INK,
                            9,
                            INK if s.th_nom != "papier" else CREAM,
                        )
                        pose(v, x, bas - hb - 52, tj + 0.4, 0, z=3)
            elif f == "frise":
                Q = []
                for d_, l in p["points"]:
                    Q.append((str(int(Q[-1][0]) + int(d_[1:])) if d_.startswith("+") else d_, l))
                num = all(q[0].isdigit() for q in Q)
                y = Z - 10
                xs = np.linspace(-300, 300, len(Q))
                G = [etiquette(q[0], 92 if num else 70, RED if num else CREAM, maxw=420) for q in Q]
                gx = lambda k: min(max(xs[k], -SW / 2 + G[k].w / 2 + 5), SW / 2 - G[k].w / 2 - 5)
                ta_ = max(t0 + 0.42, t1 - 0.55)
                add(
                    ta_,
                    (-SW / 2, y - 30, SW / 2, y + 30),
                    lambda im, A, u: arrow(
                        im,
                        np.linspace((-SW / 2 + 20, y), (SW / 2 - 10, y), 40),
                        A,
                        24,
                        s.th["fleche"],
                        io((u - ta_) / 0.8, 2.2),
                        ol=7,
                    ),
                    1,
                )
                for k, q in enumerate(Q):
                    tk = ta_ if k == 0 else t1 + 0.05
                    pose(G[k], gx(k), y, tk, -2 if k % 2 else 2, eclat=k > 0, z=2)
                    if q[1]:
                        l = etiquette(q[1], 50, YEL, maxw=430, mini=40)
                        pose(l, min(max(xs[k], -SW / 2 + l.w / 2), SW / 2 - l.w / 2), y + 118, tk + 0.2, -2, z=3)
                m = f"+ {int(Q[-1][0]) - int(Q[0][0])} ANS" if num else p.get("milieu", "")
                if m:
                    g = etiquette(m, 70, CREAM if num else YEL)
                    pose(g, 0, y - 122, t1 + 0.35, -3, eclat=True, z=3)
            elif f == "liste":
                el = p["elements"]
                n = len(el)
                ecl = p["sens"] == "eclate"
                so = etiquette(p["source"], 84)
                top = Z - 165
                bas = Z + 150
                ys, yi = (top, bas) if ecl else (bas, top)
                ts = t1 - 0.35 if ecl else s.quand(i, 1)
                ti = t1
                par = 3 if n > 4 else n
                rows = math.ceil(n / par)
                G = soeurs(el, 56, 300, 34, lambda x: None if x in COUL else CREAM)
                pos = []
                for j in range(n):
                    r_, c_ = divmod(j, par)
                    k = min(par, n - r_ * par)
                    pos.append(((c_ - (k - 1) / 2) * 310, yi + (r_ - (rows - 1) / 2) * 118 * (1 if ecl else 1)))
                for j, (g, (x, y)) in enumerate(zip(G, pos)):
                    c = rgb(COUL[el[j]]) if el[j] in COUL else s.th["fleche"]
                    tj = ti + 0.07 * j
                    o = np.array([0, ys + (so.h / 2 - 8 if ecl else -so.h / 2 + 8)])
                    e = np.array([x, y + (-g.h / 2 + 4 if ecl else g.h / 2 - 4)])
                    a, b_ = (o, e) if ecl else (e, o)
                    add(
                        tj,
                        (min(x, 0), min(o[1], y), max(x, 0), max(o[1], y)),
                        lambda im, A, u, a=a, b_=b_, c=c, tj=tj: arrow(
                            im,
                            bez(a, a + (b_ - a) * [0.1, 0.5], a + (b_ - a) * [0.9, 0.5], b_),
                            A,
                            18,
                            c,
                            io((u - tj - (0 if ecl else 0.25)) / 0.32, 2.2),
                            ol=6,
                        ),
                        1,
                    )
                    pose(g, x, y, tj + (0.16 if ecl else 0), (-2 if j % 2 else 2), z=2)
                pose(so, 0, ys, max(ts, t0 + 0.36), 0, eclat=True, z=3)
            elif f == "relation":
                sz = 300
                lo = not all(
                    objets.sticker(s.im[i], s.O[str(i)][q["objet"]])[1]["ok"] for q in (p["a"], p["b"]) if "objet" in q
                )
                (A_, ra, na), (B_, rb, nb_) = s.noeud(i, p["a"], sz, lo), s.noeud(i, p["b"], sz, lo)
                y = Z - 10
                xa, xb = -SW / 2 + ra + 8, SW / 2 - rb - 8
                ta_ = max(t0 + 0.40, t1 - 0.55)
                pose(A_, xa, y, ta_, -3, z=2)
                pose(B_, xb, y, ta_ + 0.12, 3, z=2)
                for x, n_, r_ in ((xa, na, ra), (xb, nb_, rb)):
                    if n_:
                        l = etiquette(n_, 42, CREAM, maxw=300, mini=36)
                        pose(l, x, y + r_ + 4, ta_ + 0.25, 0, z=4)
                a, b_ = np.array([xa + ra + 6, y]), np.array([xb - rb - 6, y])
                G_ = p["genre"]
                c = RED if G_ in ("contre", "refuse") and s.th_nom != "papier" or s.th_nom == "papier" else YEL
                m = (a + b_) / 2
                g = etiquette(p["texte"], 62, maxw=380)

                def re(im, A, u):
                    q = io((u - t1) / 0.36, 2.4)
                    if G_ == "contre":
                        [
                            arrow(
                                im,
                                np.linspace(m - (e - m) * 0.12 * q, m + (e - m) * max(0.05, q), 12),
                                A,
                                24,
                                c,
                                1,
                                ol=7,
                            )
                            for e in (a, b_)
                        ] if q > 0.05 else None
                    elif G_ == "refuse":
                        arrow(im, np.linspace(a, m + (b_ - m) * 0.1, 20), A, 24, s.th["fleche"], q, ol=7)
                        k = pop(u - t1 - 0.26, 0.28, 2.6)
                        if k > 0:
                            M = mul(A, T(m[0] + (b_ - m)[0] * 0.42, y, k))
                            for v in ((-1, -1), (1, -1)):
                                z = ap(M, [(v[0] * 52, v[1] * 52), (-v[0] * 52, -v[1] * 52)])
                                line(im, z, INK, 46 * sc(M))
                            for v in ((-1, -1), (1, -1)):
                                z = ap(M, [(v[0] * 52, v[1] * 52), (-v[0] * 52, -v[1] * 52)])
                                line(im, z, RED, 30 * sc(M))
                    else:
                        arrow(im, np.linspace(a, b_, 20), A, 24, c, q, ol=7)

                add(t1, (a[0], y - 30, b_[0], y + 30), re, 1)
                pose(g, min(max(m[0], -SW / 2 + g.w / 2), SW / 2 - g.w / 2), y - 150, t1 + 0.12, -3, eclat=True, z=3)
        E.sort(key=lambda e: e["z"])
        B = [e["b"] for e in E]
        bb = [min(b[0] for b in B), min(b[1] for b in B), max(b[2] for b in B), max(b[3] for b in B)]
        first = min([e["t"] for e in E if e["t"] > 0], default=t0 + 0.8)
        return dict(
            E=E,
            bb=bb,
            fb=fb if foc else None,
            im=(cx0 - w / 2 - 20, cy - h / 2 - 20, cx0 + w / 2 + 20, cy + h / 2 + 20),
            t1=first,
            large=large,
            lab=max([e["b"][3] for e in E if e["z"] >= 2 or e.get("lab")], default=bb[1]),
        )

    # ---------- caméra : on montre d'abord l'image, puis on recule quand le schéma arrive
    def vise(s, i, b, zmax):
        """Cadre une boîte dans la zone sûre de l'écran (sous le haut, au-dessus des sous-titres)."""
        lab = s.bl[i]["lab"] if b is s.bl[i]["bb"] else b[1]
        h = b[3] - b[1]
        z = min(zmax, 980 / (b[2] - b[0]), 1045 / h, (s.bas[i] - 132) / max(1, lab - b[1]))
        y0 = min(ANC[1] - z * h / 2, s.bas[i] - z * (lab - b[1]), 1180 - z * h)
        c = np.array([(b[0] + b[2]) / 2, b[1] + (ANC[1] - y0) / z])
        a = math.radians(s.rot[i])
        c = np.array([c[0] * math.cos(a) - c[1] * math.sin(a), c[0] * math.sin(a) + c[1] * math.cos(a)])
        return s.pos[i] + c, z

    def camera(s):
        P, Mv = [], []
        for i in range(s.n):
            b = s.bl[i]
            t = s.cut[i]
            e = s.cut[i + 1]
            sg = 1 if i % 2 else -1
            tr = b["t1"] - 0.12
            if i:
                Mv.append(
                    (t - 0.001, t + 0.001, 0) if i in s.dive else (t - 0.30, t + 0.32, 0.34 if i % s.nc else 0.42)
                )
            if tr - t > 0.75 and e - tr > 0.9 and i > 0:
                c, z = s.vise(i, b["im"], 1.16)
                P.append((c[0], c[1], z, -s.rot[i] * 0.6, 0, 0, 0.018, 0.25 * sg, t))
                Mv.append((tr - 0.10, tr + 0.40, 0))
            c, z = s.vise(i, b["bb"], 1.08)
            P.append((c[0], c[1], z * 0.985, -s.rot[i] * 0.35, 0, 0, 0.012, -0.2 * sg, tr))
        lo = np.min([s.pos[i] + np.array(s.bl[i]["bb"][:2]) for i in range(s.n)], 0)
        hi = np.max([s.pos[i] + np.array(s.bl[i]["bb"][2:]) for i in range(s.n)], 0)
        z = min(1010 / (hi[0] - lo[0]), 1700 / (hi[1] - lo[1]))
        c = (lo + hi) / 2
        te = s.cut[-1]
        last = max(s.cut[-2] + 1.2, te - 1.35)
        P.append((c[0], c[1] - (960 - ANC[1]) / z, z, 0, 0, 0, 0.02, 0, te))
        Mv.append((last, te - 0.25, 0))
        s.cam = Cam(P, Mv, ANC)
        s.fin = last

    def fleches(s):
        """Une flèche entre deux blocs voisins, de bord à bord, avec le mot de liaison au milieu."""
        s.F = []
        for i in range(s.n - 1):
            d = s.pos[i + 1] - s.pos[i]
            h = abs(d[0]) > abs(d[1])
            a_, b_ = s.bl[i]["bb"], s.bl[i + 1]["bb"]
            ia, ib = s.bl[i]["im"], s.bl[i + 1]["im"]
            if h:
                g = np.sign(d[0])
                A = s.pos[i] + [(a_[2] if g > 0 else a_[0]) + g * 16, (ia[1] + ia[3]) / 2 * 0.35 + 20]
                B = s.pos[i + 1] + [(b_[0] if g > 0 else b_[2]) - g * 18, (ib[1] + ib[3]) / 2]
                k = 0.5 * (B - A)[0]
                c = bez(A, A + [k, -60], B - [k, 60], B)
            else:
                A = s.pos[i] + [70, a_[3] + 16]
                B = s.pos[i + 1] + [-40, b_[1] - 18]
                k = 0.5 * (B - A)[1]
                c = bez(A, A + [60, k], B - [60, k], B)
            w = s.P["scenes"][i].get("lien", "")
            s.F.append((c, etiquette(w, 66, CREAM if s.th_nom != "papier" else YEL) if w else None, s.cut[i + 1]))

    def passage(s, t):
        for i in s.dive:
            u = (t - (s.cut[i] - 0.50)) / 0.92
            if 0 < u < 1:
                return i, (0.5 * (2 * u) ** 2.6 if u < 0.5 else 1 - 0.5 * (2 - 2 * u) ** 2.6)
        return None, 0

    def cam_flou(s, t):
        i, p = s.passage(t)
        A = s.cam.mat(t)
        if i is None:
            return A
        z = math.exp(p * 3.4 * 0.55)
        return mul(T(540, ANC[1], z), np.array([[1, 0, -540], [0, 1, -ANC[1]]], float))

    def plonge(s, i, p, t):
        """Géométrie de la plongée vers la scène i : matrices des deux mondes, ellipse d'ouverture, échelle."""
        c = s.cut[i]
        A1, A2 = s.cam.mat(min(t, c - 0.002)), s.cam.mat(max(t, c + 0.002))
        q = s.bl[i - 1]["fb"]
        M = mul(A1, T(*s.pos[i - 1], 1, s.rot[i - 1]))
        rx, ry = max(26, (q[2] - q[0]) / 2), max(26, (q[3] - q[1]) / 2)
        x, y = (q[0] + q[2]) / 2, (q[1] + q[3]) / 2
        tour = np.linspace(0, 2 * pi, 90, endpoint=False)
        el = ap(M, [(x + rx * math.cos(a), y + ry * math.sin(a)) for a in tour])
        s0 = el.mean(0)
        G = 1650 / max(8, min(np.ptp(el[:, 0]), np.ptp(el[:, 1])) / 2)
        g = math.exp(p * math.log(G))
        to = lerp(s0, np.array([540.0, ANC[1]]), ss(p * 2.2))
        sens = 1 if i % 2 else -1
        O = mul(T(*to, g, 14 * p * sens), np.array([[1, 0, -s0[0]], [0, 1, -s0[1]]], float))
        I = mul(T(*to, g / G, 14 * p * sens - 14 * sens), np.array([[1, 0, -540], [0, 1, -ANC[1]]], float))
        return mul(O, A1), mul(I, A2), A2, np.clip(ap(O, el), -20000, 20000), to, g

    def draw(s, t):
        """L'image à l'instant t (sans flou)."""
        i, p = s.passage(t)
        if i is None:
            return s.scene(t, s.cam.mat(t))
        dehors, dedans, A2, e, to, g = s.plonge(i, p, t)
        f = s.scene(t, dehors, sans=i)
        k = np.zeros((H, W), np.uint8)
        poly(k, e, 255)
        op = ss(p * 7)
        k = cv2.convertScaleAbs(k, alpha=op) if op < 1 else k
        d = s.scene(t, dedans, seul=i, fixe=A2)
        m = cv2.merge([k] * 3)
        f = cv2.add(cv2.multiply(f, cv2.bitwise_not(m), scale=1 / 255.0), cv2.multiply(d, m, scale=1 / 255.0))
        if np.abs(e - to).max() < 6000:
            line(f, e, INK, min(70, 14 * g**0.7), True)
            line(f, e, YEL, min(44, 8 * g**0.7), True)
        return f

    def a_l_ecran(s, t, A, sans=None, seul=None):
        """Les blocs à dessiner à l'instant t avec la matrice A."""
        for i, b in enumerate(s.bl):
            if t < s.cut[i] - 0.55 or (t < s.cut[i] - 0.2 and i not in s.dive):
                break
            if (
                (sans is not None and i >= sans)
                or (seul is not None and i != seul)
                or (seul is None and sans is None and i in s.dive and t < s.cut[i] - 0.45)
            ):
                continue
            x0, y0, x1, y1 = b["bb"]
            q = ap(A, [s.pos[i] + np.array([x, y]) for x in (x0 - 150, x1 + 150) for y in (y0 - 150, y1 + 150)])
            if q[:, 0].max() > -80 and q[:, 0].min() < W + 80 and q[:, 1].max() > -80 and q[:, 1].min() < H + 80:
                yield i

    def scene(s, t, A, sans=None, seul=None, fixe=None):
        f = s.bg.vue(A if fixe is None else fixe)
        for i in s.a_l_ecran(t, A, sans, seul):
            M = mul(A, T(*s.pos[i], 1, s.rot[i]))
            for e in s.bl[i]["E"]:
                if t >= e["t"] - 0.5:
                    e["f"](f, M, t)
        if seul is not None:
            return f
        for j, (c, g, tc) in enumerate(s.F):
            if t < tc - 0.45:
                break
            if j + 1 in s.dive and t < tc + 0.45:
                continue
            if j + 1 in s.dive:
                tc = tc - 2
            arrow(f, c, A, 30, s.th["fleche"], io((t - tc + 0.44) / 0.52, 2.4), ol=8)
            if g is not None:
                m = c[len(c) // 2]
                put(f, g, mul(A, T(m[0], m[1], pop(t - tc + 0.12, 0.3, 2.0), -4)))
        return f

    def dependances(s, i):
        """Les scènes dont le dessin ou le schéma apparaît pendant la scène i : à mettre dans la clé de son segment."""
        vus = {i}
        for k in range(round(s.cut[i] * FPS), round(s.cut[i + 1] * FPS)):
            for t in ((k - 0.3) / FPS, (k + 0.3) / FPS):
                j, p = s.passage(t)
                if j is None:
                    vus.update(s.a_l_ecran(t, s.cam.mat(t)))
                else:
                    dehors, dedans, *_ = s.plonge(j, p, t)
                    vus.update(s.a_l_ecran(t, dehors, sans=j))
                    vus.update(s.a_l_ecran(t, dedans, seul=j))
        return sorted(vus)

    def image(s, k):
        """L'image k de la vidéo, flou de mouvement compris."""
        return frame(s.draw, s.cam_flou, k / FPS)


def chevauchements(m):
    """Contrôle : étiquettes qui se recouvrent, ou contenu hors du bloc."""
    o = []
    for i, b in enumerate(m.bl):
        g = [e for e in b["E"] if e["z"] >= 2]
        for x in range(len(g)):
            for y in range(x + 1, len(g)):
                p, q = g[x]["b"], g[y]["b"]
                a = max(0, min(p[2], q[2]) - max(p[0], q[0])) * max(0, min(p[3], q[3]) - max(p[1], q[1]))
                s_ = min((p[2] - p[0]) * (p[3] - p[1]), (q[2] - q[0]) * (q[3] - q[1]))
                if s_ > 0 and a / s_ > 0.5:
                    o.append((i + 1, m.P["scenes"][i]["figure"], round(a / s_, 2)))
        for e in g:
            for t in (
                max(e["t"] + 0.4, m.cut[i] + 0.45),
                (m.cut[i] + m.cut[i + 1]) / 2,
                min(m.cut[i + 1], getattr(m, "fin", 1e9)) - 0.36,
            ):
                if t < e["t"] + 0.3 or t > m.cut[i + 1] - 0.3:
                    continue
                q = ap(
                    mul(m.cam.mat(t), T(*m.pos[i], 1, m.rot[i])),
                    [(e["b"][k], e["b"][l]) for k in (0, 2) for l in (1, 3)],
                )
                lo_ = q[:, 1].max()
                if lo_ > m.bas[i] + 36 or q[:, 1].min() < 60 or q[:, 0].min() < 0 or q[:, 0].max() > 1080:
                    o.append(
                        (
                            i + 1,
                            m.P["scenes"][i]["figure"],
                            "sous-titres" if lo_ > m.bas[i] + 36 else "bord",
                            round(t, 2),
                            [round(v) for v in (q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), lo_)],
                            round(m.bas[i]),
                        )
                    )
        if b["bb"][2] - b["bb"][0] > SW + 70 or b["bb"][3] - b["bb"][1] > SH + 120:
            o.append((i + 1, "déborde", [round(v) for v in b["bb"]]))
    return o
