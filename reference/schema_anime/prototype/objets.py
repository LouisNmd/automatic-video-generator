"""Découpe d'un objet dans un dessin, à partir de son cadre (millièmes de l'image).

Acceptée seulement si elle est **stable** (trois GrabCut partis de trois cadres un peu différents donnent la même
forme), posée sur les traits d'encre et jamais coupée par le cadre. Sinon l'appelant montre l'objet dans une loupe
ronde : dans le doute, on ne découpe pas.
"""

import cv2
import numpy as np


def gc_(q, rc):
    m = np.zeros(q.shape[:2], np.uint8)
    bg, fg = np.zeros((1, 65)), np.zeros((1, 65))
    cv2.setRNGSeed(1)
    cv2.grabCut(q, m, tuple(rc), bg, fg, 6, cv2.GC_INIT_WITH_RECT)
    k = ((m == 1) | (m == 3)).astype(np.uint8)
    e = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k = cv2.morphologyEx(cv2.morphologyEx(k, cv2.MORPH_OPEN, e), cv2.MORPH_CLOSE, e)
    n, lab, st, _ = cv2.connectedComponentsWithStats(k)
    if n < 2:
        return np.zeros_like(k)
    k = (lab == 1 + int(np.argmax(st[1:, 4]))).astype(np.uint8)
    return cv2.drawContours(
        np.zeros_like(k), cv2.findContours(k, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], -1, 1, -1
    )


def sticker(im, box):
    h, w = im.shape[:2]
    b = np.array(box, float) * [w / 1000, h / 1000, w / 1000, h / 1000]
    bw, bh = b[2] - b[0], b[3] - b[1]
    pad = 0.35 * max(bw, bh) + 20
    X0, Y0, X1, Y1 = int(max(0, b[0] - pad)), int(max(0, b[1] - pad)), int(min(w, b[2] + pad)), int(min(h, b[3] + pad))
    c = im[Y0:Y1, X0:X1]
    s = min(1.0, 380 / max(c.shape[:2]))
    q = cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else c.copy()
    H, W = q.shape[:2]
    K = []
    R = []
    for g in (0.05, 0.11, 0.17):
        r = [(b[0] - g * bw - X0) * s, (b[1] - g * bh - Y0) * s, (b[2] + g * bw - X0) * s, (b[3] + g * bh - Y0) * s]
        r = [int(max(1, r[0])), int(max(1, r[1])), int(min(W - 2, r[2])), int(min(H - 2, r[3]))]
        rc = [r[0], r[1], r[2] - r[0], r[3] - r[1]]
        if min(rc[2:]) < 12:
            return None, dict(ok=False, raison="trop petit"), (X0, Y0)
        K.append(gc_(q, rc))
        R.append(rc)
    iou = lambda a, c_: (a & c_).sum() / max(1, (a | c_).sum())
    st = min(iou(K[0], K[1]), iou(K[1], K[2]), iou(K[0], K[2]))
    k = K[1]
    x, y, rw, rh = R[1]
    edge = cv2.morphologyEx(k, cv2.MORPH_GRADIENT, np.ones((3, 3)))
    fr = np.zeros_like(k)
    cv2.rectangle(fr, (x, y), (x + rw, y + rh), 1, 5)
    touch = (edge & fr).sum() / max(1, edge.sum())
    g = cv2.cvtColor(q, cv2.COLOR_BGR2GRAY)
    loc = cv2.GaussianBlur(g, (0, 0), 9).astype(np.float32)
    ink = cv2.dilate(((g < 0.62 * loc) | (g < 38)).astype(np.uint8), np.ones((5, 5)))
    on = (ink & edge).sum() / max(1, edge.sum())
    area = k.sum() / (rw * rh)
    bx = cv2.boundingRect(k) if k.any() else (0, 0, 0, 0)
    cover = min(bx[2] / rw, bx[3] / rh)
    ct = max(cv2.findContours(k, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea, default=None)
    per = cv2.arcLength(ct, True) if ct is not None else 1
    rough = per / max(1, cv2.arcLength(cv2.approxPolyDP(ct, 0.006 * per, True), True)) if ct is not None else 9
    d = dict(
        stable=round(st, 3),
        bord=round(float(touch), 3),
        encre=round(float(on), 2),
        surface=round(float(area), 2),
        couvre=round(cover, 2),
        net=round(rough, 3),
    )
    d["ok"] = bool(st > 0.93 and touch < 0.02 and on > 0.62 and 0.18 < area < 0.92 and cover > 0.66 and rough < 1.12)
    M = cv2.resize(k * 255, (c.shape[1], c.shape[0]), interpolation=cv2.INTER_CUBIC)
    M = cv2.GaussianBlur(M, (0, 0), max(1.2, 0.9 / s))
    M = np.clip((M.astype(np.float32) - 85) * 255 / 85, 0, 255).astype(np.uint8)
    return M, d, (X0, Y0)
