"""Lancer le prototype.

    python rendre.py newton                 # la vidéo (muette, sous-titres incrustés) : sortie/newton.mp4
    python rendre.py newton planche         # deux images par scène : sortie/newton.jpg
    python rendre.py newton planche 2.8 3   # aux instants donnés
    python rendre.py newton scene 5         # une scène seule : sortie/newton_05.mp4
    python rendre.py newton mesures         # la mise en page en chiffres : sortie/newton.json

Histoires : newton, darwin, tartaglia. Il faut FFmpeg avec libass, NumPy et OpenCV 5.
"""

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from dessin import FPS, POLICES, H, W
from monde import ANC, DONNEES, Monde, chevauchements

SORTIE = Path(__file__).resolve().parent.parent / "sortie"


def petite(m, k):
    return cv2.resize(m.image(k), (270, 480), interpolation=cv2.INTER_AREA)


def planche(m, instants):
    ims = []
    for t in instants:
        q = petite(m, round(t * FPS))
        for c, e in (((255, 255, 255), 3), ((0, 0, 0), 1)):
            cv2.putText(q, f"{t:.1f}", (5, 16), 0, 0.5, c, e)
        ims.append(q)
    n = min(8, len(ims))
    ims += [np.zeros_like(ims[0])] * (-len(ims) % n)
    return np.vstack([np.hstack(ims[a : a + n]) for a in range(0, len(ims), n)])


def film(m, a, b, cible, filtre=None):
    """Les images a..b-1, envoyées une à une à FFmpeg : jamais toutes en mémoire."""
    cmd = f"ffmpeg -v error -y -f rawvideo -pix_fmt rgb24 -s {W}x{H} -r {FPS} -i -".split()
    cmd += (["-vf", filtre] if filtre else []) + "-c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p".split()
    p = subprocess.Popen([*cmd, str(cible)], stdin=subprocess.PIPE)
    for k in range(a, b):
        p.stdin.write(cv2.cvtColor(m.image(k), cv2.COLOR_BGR2RGB).tobytes())
    p.stdin.close()
    assert p.wait() == 0


def mesures(m):
    """Ce qu'un portage doit retrouver avant de comparer des pixels."""
    r = lambda v: [round(float(x), 1) for x in v]
    scenes = []
    for i, b in enumerate(m.bl):
        cr, w, h, cy = m.cr[i]
        scenes.append(
            dict(
                scene=i,
                figure=m.P["scenes"][i]["figure"],
                debut=round(m.cut[i], 3),
                position=r(m.pos[i]),
                rotation=round(m.rot[i], 3),
                bas_sous_titres=round(m.bas[i], 1),
                fenetre_image=r(cr),
                cadre=[w, h, round(cy, 1)],
                boite=r(b["bb"]),
                apparition=round(b["t1"], 3),
                elements=[dict(t=round(e["t"], 3), boite=r(e["b"]), z=e["z"]) for e in b["E"]],
                dependances=m.dependances(i),
            )
        )
    return dict(
        theme=m.th_nom,
        colonnes=m.nc,
        plongees={str(k): v for k, v in m.dive.items()},
        objets=[list(n) for n in m.notes],
        ancre=ANC,
        plan_ensemble=round(m.fin, 3),
        camera=[[k, *[round(float(v), 4) for v in m.cam.pose(k / FPS)]] for k in range(0, m.total, 15)],
        fleches=[dict(de=r(c[0]), a=r(c[-1]), mot=bool(g), t=round(tc, 3)) for c, g, tc in m.F],
        controle=chevauchements(m),
        scenes=scenes,
    )


if __name__ == "__main__":
    nom, quoi, reste = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "video", sys.argv[3:]
    SORTIE.mkdir(exist_ok=True)
    m = Monde(nom)
    print(nom, "| fond", m.th_nom, "| plongées", m.dive, "| à revoir", chevauchements(m))
    if quoi == "planche":
        ts = [float(x) for x in reste] or [t for i in range(m.n) for t in (m.cut[i] + 0.4, m.cut[i + 1] - 0.45)]
        cv2.imwrite(str(SORTIE / f"{nom}.jpg"), planche(m, ts))
    elif quoi == "mesures":
        (SORTIE / f"{nom}.json").write_text(json.dumps(mesures(m), ensure_ascii=False, indent=1), encoding="utf8")
    elif quoi == "scene":
        i = int(reste[0])
        film(m, round(m.cut[i] * FPS), round(m.cut[i + 1] * FPS), SORTIE / f"{nom}_{i:02d}.mp4")
    else:
        film(m, 0, m.total, SORTIE / f"{nom}.mp4", f"ass={DONNEES / nom / 'captions.ass'}:fontsdir={POLICES}")
