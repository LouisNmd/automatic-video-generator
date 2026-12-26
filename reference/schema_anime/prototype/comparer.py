"""Écarts entre deux fichiers de mesures (`rendre.py <histoire> mesures`), ou entre le prototype et un portage.

    python comparer.py ../attendu/newton.json mon_portage.json        # écarts de plus de 1 pixel ou 0,01 s

Un portage doit d'abord retrouver ces chiffres ; ensuite seulement on compare des images.
"""

import json
import sys


def ecarts(a, b, chemin="", tol=1.0):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                yield f"{chemin}/{k} : présent d'un seul côté"
            else:
                yield from ecarts(a[k], b[k], f"{chemin}/{k}", 0.01 if k in ("t", "debut", "apparition") else tol)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            yield f"{chemin} : {len(a)} contre {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            yield from ecarts(x, y, f"{chemin}[{i}]", tol)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if abs(a - b) > tol:
            yield f"{chemin} : {a} contre {b}"
    elif a != b:
        yield f"{chemin} : {a} contre {b}"


if __name__ == "__main__":
    a, b = (json.loads(open(p, encoding="utf8").read()) for p in sys.argv[1:3])
    n = 0
    for n, e in enumerate(ecarts(a, b), 1):
        print(e)
    print(f"{n} écart(s)")
    sys.exit(1 if n else 0)
