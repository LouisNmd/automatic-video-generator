"""Boîte à outils de dessin du montage « schéma animé » : courbes, matrices, sprites, tracés encrés, texte, cadres,
caméra, flou de mouvement. OpenCV, NumPy seulement. Aucune règle de mise en page ici.

Repères : image BGR ; matrices affines 2x3 (monde -> écran) ; un sprite est une image BGRA **prémultipliée**.
"""

import math
import os
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(1)
W, H, FPS = 1080, 1920, 30
pi = math.pi
#: assets/fonts du dépôt (ce dossier est rangé dans reference/schema_anime/prototype/).
POLICES = Path(os.environ.get("POLICES") or Path(__file__).resolve().parents[3] / "assets" / "fonts")
# Piège : cv2.FontFace accepte un fichier absent sans rien dire et écrit avec une autre police.
assert (POLICES / "TitanOne-Regular.ttf").is_file(), f"Police introuvable dans {POLICES} (variable POLICES)"
TITAN = cv2.FontFace(str(POLICES / "TitanOne-Regular.ttf"))
rgb = lambda h: tuple(int(h[i : i + 2], 16) for i in (5, 3, 1))
INK = rgb("#1b1720")
CREAM = rgb("#fff6e3")
YEL = rgb("#ffc62e")
RED = rgb("#e8412c")
ORA = rgb("#f58a1f")


# ---------- courbes
cl = lambda t, a=0.0, b=1.0: min(b, max(a, t))
lerp = lambda a, b, t: a + (b - a) * t


def ss(t):
    t = cl(t)
    return t * t * (3 - 2 * t)


def io(t, k=4):
    t = cl(t)
    return 0.5 * (2 * t) ** k if t < 0.5 else 1 - 0.5 * (2 - 2 * t) ** k


def oc(t, k=3):
    return 1 - (1 - cl(t)) ** k


def ic(t, k=3):
    return cl(t) ** k


def back(t, s=1.9):
    t = cl(t)
    return 1 + (s + 1) * (t - 1) ** 3 + s * (t - 1) ** 2


def pop(t, d=0.34, s=2.2):
    return 0.0 if t <= 0 else back(t / d, s)


# ---------- matrices 2x3
def T(x=0, y=0, s=1, rot=0, sx=1, sy=1):
    a = math.radians(rot)
    c, q = math.cos(a) * s, math.sin(a) * s
    return np.array([[c * sx, -q * sy, x], [q * sx, c * sy, y]], float)


def mul(A, B):
    return np.hstack([A[:, :2] @ B[:, :2], (A[:, :2] @ B[:, 2] + A[:, 2])[:, None]])


def ap(A, p):
    p = np.atleast_2d(np.asarray(p, float))
    return p @ A[:, :2].T + A[:, 2]


sc = lambda A: math.sqrt(abs(np.linalg.det(A[:, :2])))


class Spr:
    """Image BGRA prémultipliée, avec des versions réduites pour ne jamais crénéler."""

    def __init__(s, img, piv=None):
        s.m = [img]
        h, w = img.shape[:2]
        s.p = (w / 2, h / 2) if piv is None else piv
        s.w, s.h = w, h

    def lev(s, k):
        while len(s.m) <= k:
            q = s.m[-1]
            if min(q.shape[:2]) < 24:
                break
            s.m.append(cv2.resize(q, (q.shape[1] // 2, q.shape[0] // 2), interpolation=cv2.INTER_AREA))
        k = min(k, len(s.m) - 1)
        return s.m[k], k


def put(fr, s, A, op=1.0, add=False, clip=None):
    z = sc(A)
    if z < 1e-3 or op <= 0.003:
        return
    im, k = s.lev(max(0, int(math.floor(math.log2(1 / z) + 0.35))) if z < 0.8 else 0)
    h, w = im.shape[:2]
    fx, fy = s.w / w, s.h / h
    m = mul(A, np.array([[fx, 0, -s.p[0] + (fx - 1) / 2], [0, fy, -s.p[1] + (fy - 1) / 2]]))
    c = ap(m, [[0, 0], [w, 0], [0, h], [w, h]])
    x0, y0 = max(0, int(c[:, 0].min()) - 1), max(0, int(c[:, 1].min()) - 1)
    x1, y1 = min(fr.shape[1], int(c[:, 0].max()) + 2), min(fr.shape[0], int(c[:, 1].max()) + 2)
    if x1 <= x0 or y1 <= y0:
        return
    m = m.copy()
    m[0, 2] -= x0
    m[1, 2] -= y0
    o = cv2.warpAffine(
        im,
        m,
        (x1 - x0, y1 - y0),
        flags=cv2.INTER_LINEAR if z < 1.02 else cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0,) * im.shape[2],
    )
    if op < 1:
        o = cv2.convertScaleAbs(o, alpha=op)
    if clip is not None:
        q = clip[y0:y1, x0:x1]
        o = cv2.multiply(o, cv2.merge([q] * o.shape[2]), scale=1 / 255.0)
    roi = fr[y0:y1, x0:x1]
    if add:
        roi[:] = cv2.add(roi, o[..., :3])
        return
    a = cv2.bitwise_not(o[..., 3])
    roi[:] = cv2.add(cv2.multiply(roi, cv2.merge([a] * 3), scale=1 / 255.0), o[..., :3])


class Fond:
    """Un carreau répété sans fin. Chaque niveau de réduction est prolongé une fois, puis on n'en lit que la fenêtre
    vue : BORDER_WRAP dans warpAffine donne la même image, deux fois plus lentement."""

    def __init__(s, carreau):
        s.car, s.grand = Spr(carreau, (0, 0)), {}

    def vue(s, A, size=(W, H)):
        z = sc(A)
        im, k = s.car.lev(max(0, int(math.floor(math.log2(1 / z) + 0.35))) if z < 0.8 else 0)
        n = im.shape[0]
        f = s.car.w / n
        m = mul(A, np.array([[f, 0, (f - 1) / 2], [0, f, (f - 1) / 2]]))
        inv = np.linalg.inv(np.vstack([m, [0, 0, 1]]))[:2]
        coins = ap(inv, [(0, 0), (size[0], 0), (0, size[1]), size])
        x0, y0 = np.floor(coins.min(0)).astype(int) - 2
        w, h = np.ceil(np.ptp(coins, axis=0)).astype(int) + 6
        g = s.grand.get(k)
        if g is None or g.shape[0] < n + h or g.shape[1] < n + w:
            r = lambda v: int(math.ceil((n + v + 200) / n))
            g = s.grand[k] = np.tile(im, (r(h), r(w), 1))[: n + h + 200, : n + w + 200].copy()
        ox, oy = x0 % n, y0 % n
        m = mul(m, np.array([[1, 0, x0], [0, 1, y0]], float))
        return cv2.warpAffine(
            g[oy : oy + h, ox : ox + w], m, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )


# ---------- dessin vectoriel
S4 = 16


def poly(im, p, col, out=None, lw=0):
    q = np.int32(np.round(np.asarray(p) * S4))
    if col is not None:
        cv2.fillPoly(im, [q], col, cv2.LINE_AA, 4)
    if out is not None and lw >= 1:
        cv2.polylines(im, [q], True, out, max(1, int(round(lw))), cv2.LINE_AA, 4)


def line(im, p, col, lw, closed=False):
    cv2.polylines(im, [np.int32(np.round(np.asarray(p) * S4))], closed, col, max(1, int(round(lw))), cv2.LINE_AA, 4)


def rr(x, y, w, h, r, n=10):
    o = []
    for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(n + 1):
            q = math.radians(a + 90 * i / n)
            o.append((cx + r * math.cos(q), cy + r * math.sin(q)))
    return np.array(o)


def bez(a, b, c, d, n=60):
    t = np.linspace(0, 1, n)[:, None]
    a, b, c, d = [np.array(q, float) for q in (a, b, c, d)]
    return (1 - t) ** 3 * a + 3 * t * (1 - t) ** 2 * b + 3 * t * t * (1 - t) * c + t**3 * d


def cut(p, u0, u1):
    """Portion d'un tracé, en fraction de sa longueur."""
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    L = d[-1]
    u0, u1 = cl(u0) * L, cl(u1) * L
    if u1 - u0 < 0.5:
        return None
    k = (d > u0) & (d < u1)
    f = lambda v: np.array([np.interp(v, d, p[:, 0]), np.interp(v, d, p[:, 1])])
    return np.vstack([f(u0), p[k], f(u1)])


def arrow(im, p, A, w, col, u=1.0, u0=0.0, head=1.0, out=INK, ol=7, dash=0):
    """Flèche encrée dont la pointe avance avec u."""
    q = cut(p, u0, u)
    if q is None:
        return
    z = sc(A)
    q = ap(A, q)
    w, ol = w * z, ol * z
    np.hypot(*(q[-1] - q[0]))
    hl = min(w * 3.0 * head, np.hypot(*np.diff(q, axis=0).T).sum() * 0.8)
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
    tip = q[-1]
    k = np.searchsorted(d, d[-1] - hl)
    bs = q[min(k, len(q) - 2)]
    v = (tip - bs) / max(1e-6, np.hypot(*(tip - bs)))
    n = np.array([-v[1], v[0]])
    b = tip - v * hl
    body = np.vstack([q[: max(1, k)], b + v * hl * 0.3])
    hd = np.array([tip, b + n * hl * 0.62, b + v * hl * 0.18, b - n * hl * 0.62])
    if out is not None:
        line(im, body, out, w + 2 * ol)
        poly(im, hd, out, out, 2 * ol)
    line(im, body, col, w)
    poly(im, hd, col)


def scribble(cx, cy, rx, ry, turns=1.12, seed=1, rot=-8, n=90):
    """Cercle tracé à la main."""
    r = np.random.default_rng(seed)
    a = np.linspace(-2.2, -2.2 + 2 * pi * turns, n)
    k = 1 + 0.035 * np.sin(a * 1.7 + r.random() * 6) + np.linspace(-0.05, 0.05, n)
    x, y = rx * k * np.cos(a), ry * k * np.sin(a)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return np.stack([cx + c * x - s * y, cy + s * x + c * y], 1)


def burst(im, A, rx, ry, u, col=INK, n=16, lw=9, seed=0, L=95):
    """Traits d'impact autour d'un élément qui se pose."""
    if not 0 < u < 1:
        return
    r = np.random.default_rng(seed)
    for i in range(n):
        a = 2 * pi * (i + 0.35 * r.random()) / n
        k = 1 / max(abs(math.cos(a)) / rx, abs(math.sin(a)) / ry)
        l = L * (0.6 + 0.7 * r.random())
        a0, a1 = k + 18 + l * 1.5 * oc(u, 2), k + 18 + l * 1.5 * oc(u, 2) + l * (1 - u) ** 1.2
        line(
            im,
            ap(A, [[a0 * math.cos(a), a0 * math.sin(a)], [a1 * math.cos(a), a1 * math.sin(a)]]),
            col,
            lw * sc(A) * (1 - u * 0.6),
        )


# ---------- sprites
def tmask(t, size, font=TITAN):
    x, y, w, h = cv2.getTextSize((10, 10), t, (0, 0), font, size)
    p = int(size * 0.35) + 8
    im = np.zeros((h + 2 * p, w + 2 * p, 3), np.uint8)
    im = cv2.putText(im, t, (p - x, p - y), (255, 255, 255), font, size)[1]
    return im[..., 0]


def solid(a, col):
    return np.dstack([cv2.convertScaleAbs(a, alpha=c / 255.0) for c in col] + [a])


def over(b, t):
    ia = cv2.bitwise_not(t[..., 3])
    return cv2.add(cv2.multiply(b, cv2.merge([ia] * 4), scale=1 / 255.0), t)


def text(t, size, col=CREAM, stroke=0, scol=INK, font=TITAN):
    a = tmask(t, size, font)
    if stroke:
        a = cv2.copyMakeBorder(a, *(stroke,) * 4, cv2.BORDER_CONSTANT, value=0)
        d = cv2.dilate(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * stroke + 1,) * 2))
        return Spr(over(solid(d, scol), solid(a, col)))
    return Spr(solid(a, col))


#: Un mot qui est un nom de couleur prend cette couleur.
COUL = {
    "ROUGE": "#e8412c",
    "ORANGE": "#f58a1f",
    "JAUNE": "#ffd21f",
    "VERT": "#3fb556",
    "BLEU": "#2f7de8",
    "VIOLET": "#8a45d8",
    "BLANC": "#ffffff",
    "NOIR": "#1b1720",
    "ROSE": "#f27aa8",
    "BRUN": "#8a5a35",
    "GRIS": "#9a96a0",
    "OR": "#e0a92a",
}


def etiquette(t, size=72, fill=None, maxw=900, col=None, mini=46):
    """Étiquette encrée. Un nom de couleur prend sa couleur. Le texte passe sur deux lignes, puis rétrécit, jusqu'à tenir dans la largeur."""
    if fill is None:
        fill = rgb(COUL[t]) if t in COUL else YEL
    lum = 0.114 * fill[0] + 0.587 * fill[1] + 0.299 * fill[2]
    col = col or (INK if lum > 120 else CREAM)
    w = lambda s, z: cv2.getTextSize((9, 9), s, (0, 0), TITAN, z)[2] + 86
    L = [t]
    ws = t.split()
    if w(t, size) > maxw and len(ws) > 1:
        k = min(range(1, len(ws)), key=lambda k: abs(len(" ".join(ws[:k])) - len(" ".join(ws[k:]))))
        L = [" ".join(ws[:k]), " ".join(ws[k:])]
    while max(w(l, size) for l in L) > maxw and size > mini:
        size -= 2
    ms = []
    for l in L:
        a = tmask(l, size)
        a.shape[0] // 2
        ys = np.where(a.max(1) > 40)[0]
        xs = np.where(a.max(0) > 40)[0]
        ms.append(a[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1])
    gap = int(size * 0.24)
    W_ = max(m.shape[1] for m in ms)
    H_ = sum(m.shape[0] for m in ms) + gap * (len(ms) - 1)
    px, py, ol, sh = 34, 22, 7, 9
    m = ol + 4
    bw, bh = W_ + 2 * px, H_ + 2 * py
    im = np.zeros((bh + 2 * m + sh, bw + 2 * m + sh, 4), np.uint8)
    poly(im, rr(m + sh, m + sh, bw, bh, 16), INK + (255,), INK + (255,), ol)
    poly(im, rr(m, m, bw, bh, 16), fill + (255,), INK + (255,), ol)
    y = m + py
    for q in ms:
        x = m + (bw - q.shape[1]) // 2
        im[y : y + q.shape[0], x : x + q.shape[1]] = over(im[y : y + q.shape[0], x : x + q.shape[1]], solid(q, col))
        y += q.shape[0] + gap
    sp = Spr(im, ((bw + 2 * m) / 2, (bh + 2 * m) / 2))
    sp.L = []
    y = py - bh / 2
    for q in ms:
        sp.L.append((y + q.shape[0] / 2, q.shape[1] / 2))
        y += q.shape[0] + gap
    return sp


def carte(im, box, w, h, col=CREAM, b=15, r=26, rond=False, ol=8):
    """Morceau d'image (box en pixels) dans un cadre, prêt à poser."""
    q = _morceau(im, box, w, h)
    m = 60
    bw, bh = w + 2 * b, h + 2 * b
    o = np.zeros((bh + 2 * m, bw + 2 * m, 4), np.uint8)
    shp = (
        (
            lambda x, y, a, c, _: np.array(
                [
                    (x + a / 2 + a / 2 * math.cos(t), y + c / 2 + c / 2 * math.sin(t))
                    for t in np.linspace(0, 2 * pi, 140, endpoint=False)
                ]
            )
        )
        if rond
        else rr
    )
    s = np.zeros(((bh + 2 * m) // 4, (bw + 2 * m) // 4), np.uint8)
    poly(s, shp((m + 10) / 4, (m + 20) / 4, bw / 4, bh / 4, r / 4), 255)
    o[..., 3] = cv2.convertScaleAbs(cv2.resize(cv2.GaussianBlur(s, (0, 0), 6), (bw + 2 * m, bh + 2 * m)), alpha=0.42)
    poly(o, shp(m, m, bw, bh, r + b * 0.6), col + (255,), INK + (255,), ol * 2)
    poly(o, shp(m, m, bw, bh, r + b * 0.6), col + (255,))
    poly(o, shp(m + b, m + b, w, h, r), INK + (255,), INK + (255,), 6)
    a = np.zeros((h, w), np.uint8)
    poly(a, shp(0, 0, w - 1, h - 1, r), 255)
    a3 = cv2.merge([a] * 3)
    vide, m0 = o.copy(), m + b
    sp = Spr(_remplir(o, q, a3, m0))
    sp.vis = (bw, bh)
    sp.vide, sp.a3, sp.m0, sp.box, sp.dim = vide, a3, m0, box, (w, h)  # pour `carte_vivante`
    return sp


def _morceau(im, box, w, h):
    """Le morceau `box` (pixels) de l'image, à la taille w x h, un peu accentué s'il est agrandi."""
    x0, y0, x1, y1 = box
    k = w / (x1 - x0)
    q = cv2.warpAffine(
        im,
        np.array([[k, 0, -x0 * k], [0, k, -y0 * k]], float),
        (w, h),
        flags=cv2.INTER_AREA if k < 0.8 else cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if k > 1.35:
        q = cv2.addWeighted(q, 1.5, cv2.GaussianBlur(q, (0, 0), 1.1 * k), -0.5, 0)
    return q


def _remplir(o, q, a3, m0):
    h, w = q.shape[:2]
    z = o[m0 : m0 + h, m0 : m0 + w]
    z[..., :3] = cv2.add(
        cv2.multiply(z[..., :3], cv2.bitwise_not(a3), scale=1 / 255.0), cv2.multiply(q, a3, scale=1 / 255.0)
    )
    return o


def carte_vivante(sp, im):
    """Le même cadre avec une autre image dedans : une image d'une scène animée. Même image = mêmes pixels."""
    new = Spr(_remplir(sp.vide.copy(), _morceau(im, sp.box, *sp.dim), sp.a3, sp.m0))
    new.vis = sp.vis
    return new


def autocollant(im, M, org, size, lis=11):
    """Objet découpé, cerné de clair puis d'encre, comme dans les miniatures."""
    h, w = M.shape
    x, y = org
    ys, xs = np.where(M > 60)
    a, b, c, d = max(0, ys.min() - 2), ys.max() + 3, max(0, xs.min() - 2), xs.max() + 3
    M = M[a:b, c:d]
    q = im[y + a : y + a + M.shape[0], x + c : x + c + M.shape[1]]
    k = size / max(q.shape[:2])
    fl = cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC
    q = cv2.resize(q, None, fx=k, fy=k, interpolation=fl)
    M = cv2.resize(M, (q.shape[1], q.shape[0]), interpolation=fl)
    p = lis + 14
    q = cv2.copyMakeBorder(q, p, p, p, p, cv2.BORDER_REPLICATE)
    M = cv2.copyMakeBorder(M, p, p, p, p, cv2.BORDER_CONSTANT, value=0)
    el = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * n + 1,) * 2)
    a1 = cv2.dilate(M, el(lis))
    a0 = cv2.dilate(a1, el(5))
    f = M[..., None] / 255.0
    ob = np.dstack([q * f, M.astype(np.float32)]).astype(np.uint8)
    return Spr(over(over(solid(a0, INK), solid(a1, CREAM)), ob))


def signe(o, s_):
    if o != "≠":
        return text("=", 150, YEL if s_ != "papier" else INK, 12, INK if s_ != "papier" else CREAM)
    a = tmask("=", 150)
    a = cv2.copyMakeBorder(a, 34, 34, 26, 26, cv2.BORDER_CONSTANT, value=0)
    ys, xs = np.where(a > 60)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    line(a, np.array([(cx - 26, cy + 66), (cx + 26, cy - 66)]), 255, 24)
    d = cv2.dilate(a, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
    return Spr(over(solid(d, CREAM), solid(a, RED)), (cx, cy))


def soeurs(ts, size, maxw, mini, fl):
    while size > mini and any(etiquette(t, size, fl(t), maxw=9999).w > maxw + 20 for t in ts):
        size -= 2
    return [etiquette(t, size, fl(t), maxw=max(maxw, 120), mini=mini) for t in ts]


# ---------- caméra : plans tenus avec une dérive lente, voyages rapides
class Cam:
    def __init__(c, poses, moves, anchor=(540, 800)):
        c.P, c.M, c.a = poses, moves, anchor

    def pose(c, t):
        def hold(k):
            x, y, z, r, dx, dy, dz, dr, t0 = c.P[k]
            u = t - t0
            return np.array([x + dx * u, y + dy * u, math.log(z) + dz * u, r + dr * u])

        p = hold(0)
        for k, (a, b, arc) in enumerate(c.M):
            if t <= a:
                break
            u = (t - a) / (b - a)
            e = io(u, 3.2)
            q = hold(k + 1)
            r = p + (q - p) * e
            if u < 1:
                r[2] -= arc * math.sin(pi * cl(u)) ** 2
            else:
                w = t - b
                r += (q - c.last(k, a)) * 0.012 * math.exp(-8 * w) * math.sin(2 * pi * 2.1 * w) * [1, 1, 0, 1]
            p = r
        return p

    def last(c, k, a):
        x, y, z, r, dx, dy, dz, dr, t0 = c.P[k]
        return np.array([x, y, math.log(z), r])

    def mat(c, t, par=1.0):
        x, y, z, r = c.pose(t)
        z = math.exp(z)
        if par != 1:
            z = 1 + (z - 1) * par
        A = T(*c.a, z, r)
        return mul(A, np.array([[1, 0, -x * par], [0, 1, -y * par]], float))


# ---------- rendu
def speed(cam, t):
    a, b = cam(t - 0.25 / FPS), cam(t + 0.25 / FPS)
    i = lambda A: np.linalg.inv(np.vstack([A, [0, 0, 1]]))[:2]
    w = ap(i(cam(t)), [[200, 300], [880, 1500]])
    return float(np.abs(ap(a, w) - ap(b, w)).max())


def frame(draw, cam, t, nmax=26):
    v = speed(cam, t) if cam else 0
    n = 1 if v < 4 else min(nmax, max(4, int(math.ceil(v / 5))))
    if n == 1:
        return draw(t)
    acc = np.zeros((H, W, 3), np.float32)
    for k in range(n):
        cv2.accumulate(draw(t + ((k + 0.5) / n - 0.5) * 0.55 / FPS), acc)
    return cv2.convertScaleAbs(acc, alpha=1 / n)
