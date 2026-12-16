"""Test de mutation maison : les tests voient-ils une vraie régression ? (outil de développement, hors CI)

Principe : on change **un seul endroit** du code à la fois (comparaison, + − × ÷, ``and``/``or``, constante entière
autre que 0 et 1, ``not``), on lance les tests ciblés, et on regarde s'ils échouent. Un mutant que les tests ne voient
pas (« survivant ») montre une assertion qui ne protège rien : un seuil non testé, un message jamais lu...

Le travail se fait **toujours sur une copie** du dépôt (``git archive HEAD``), jamais sur l'arbre de travail : un
plantage ne peut pas laisser un fichier source modifié. Le fichier muté est de plus restauré dans un bloc ``finally``.
Aucune dépendance en dehors de la bibliothèque standard. Jamais dans la CI : c'est lent.

Exemple :
    python scripts/mutation_check.py src/video_pipeline/rhythm.py \\
        --tests tests/test_pacing.py tests/test_rhythm.py --count 60 --seed 1

Limite : un mutant « équivalent » (le comportement ne change pas) survit forcément ; ne visez pas 100 %.
"""

from __future__ import annotations

import argparse
import ast
import copy
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

_COMPARE = {ast.Lt: ast.GtE, ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.GtE: ast.Lt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
_ARITH = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}

Site = tuple[str, int, int]  # (type, ligne, colonne)


@dataclass
class Survivor:
    kind: str
    line: int
    source: str


@dataclass
class Report:
    """Résultat d'une mesure."""

    total: int = 0
    killed: int = 0
    survivors: list[Survivor] = field(default_factory=list)
    seconds: float = 0.0

    def summary(self) -> str:
        lines = [
            f"Mutants : {self.total}  détectés : {self.killed}  survivants : {len(self.survivors)}  "
            f"({self.seconds:.0f} s)"
        ]
        if self.total:
            lines[0] += f"  soit {100 * self.killed / self.total:.0f} % détectés"
        for s in sorted(self.survivors, key=lambda s: s.line):
            lines.append(f"  survivant {s.kind:<4} ligne {s.line:<4} {s.source[:120]}")
        return "\n".join(lines)


def find_sites(tree: ast.AST) -> list[Site]:
    """Tous les endroits mutables du module (docstrings exclues : une constante texte n'est pas un entier)."""
    sites: list[Site] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _COMPARE:
            sites.append(("cmp", node.lineno, node.col_offset))
        elif isinstance(node, ast.BinOp) and type(node.op) in _ARITH:
            sites.append(("ari", node.lineno, node.col_offset))
        elif isinstance(node, ast.BoolOp):
            sites.append(("bool", node.lineno, node.col_offset))
        elif isinstance(node, ast.Constant) and type(node.value) is int and node.value not in (0, 1):
            sites.append(("int", node.lineno, node.col_offset))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            sites.append(("not", node.lineno, node.col_offset))
    return sites


class _Mutator(ast.NodeTransformer):
    def __init__(self, site: Site) -> None:
        self.site = site
        self.done = False

    def _hit(self, node: ast.expr, kind: str) -> bool:
        return not self.done and (kind, node.lineno, node.col_offset) == self.site

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        if self._hit(node, "cmp"):
            node.ops[0] = _COMPARE[type(node.ops[0])]()
            self.done = True
        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        if self._hit(node, "ari"):
            node.op = _ARITH[type(node.op)]()
            self.done = True
        return node

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        self.generic_visit(node)
        if self._hit(node, "bool"):
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            self.done = True
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if self._hit(node, "int") and isinstance(node.value, int):
            node.value += 1
            self.done = True
        return node

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        self.generic_visit(node)
        if self._hit(node, "not"):
            self.done = True
            return node.operand
        return node


def mutate(tree: ast.AST, site: Site) -> str:
    """Le code du module avec la mutation de ``site`` seulement."""
    mutated = _Mutator(site).visit(copy.deepcopy(tree))
    ast.fix_missing_locations(mutated)
    return ast.unparse(mutated)


def run_tests(tests: list[str], root: Path, timeout: float, pytest_args: list[str] | None = None) -> bool:
    """True si les tests passent. Un délai dépassé (boucle infinie créée par la mutation) compte comme un échec."""
    env = dict(os.environ, PYTHONPATH=str(root / "src"))
    try:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *(pytest_args or []), *tests],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False
    return done.returncode == 0


def check(
    root: Path,
    source: str,
    tests: list[str],
    count: int = 60,
    seed: int = 1,
    timeout: float = 120.0,
    pytest_args: list[str] | None = None,
) -> Report:
    """Mute ``source`` (chemin relatif à ``root``, **une copie** du dépôt) et lance ``tests`` pour chaque mutant.

    Le fichier est toujours restauré, même si une exception interrompt la mesure.

    Raises:
        RuntimeError: en français, si les tests ne passent pas sans mutation (la mesure n'aurait aucun sens).
    """
    path = root / source
    original = path.read_text(encoding="utf-8")
    tree = ast.parse(original)
    sites = find_sites(tree)
    random.Random(seed).shuffle(sites)
    sites = sites[:count]
    lines = original.splitlines()
    report = Report(total=len(sites))
    started = time.time()
    try:
        if not run_tests(tests, root, timeout, pytest_args):
            raise RuntimeError(f"Les tests ciblés échouent déjà sans mutation : corrigez-les d'abord ({tests}).")
        for site in sites:
            path.write_text(mutate(tree, site), encoding="utf-8")
            if run_tests(tests, root, timeout, pytest_args):
                report.survivors.append(Survivor(site[0], site[1], lines[site[1] - 1].strip()))
            else:
                report.killed += 1
    finally:
        path.write_text(original, encoding="utf-8")
    report.seconds = time.time() - started
    return report


def copy_of_repository(repo: Path, into: Path) -> Path:
    """Exporte le dernier commit de ``repo`` dans ``into`` (``git archive HEAD``) : jamais l'arbre de travail."""
    archive = subprocess.run(["git", "archive", "HEAD"], cwd=repo, capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(into)], input=archive, check=True)
    return into


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Test de mutation sur une copie du dépôt (hors CI).")
    parser.add_argument("source", help="fichier à muter, relatif au dépôt (ex. src/video_pipeline/rhythm.py)")
    parser.add_argument("--tests", nargs="+", required=True, help="fichiers de tests à lancer pour chaque mutant")
    parser.add_argument("--count", type=int, default=60, help="nombre de mutants (défaut : 60)")
    parser.add_argument("--seed", type=int, default=1, help="graine du tirage (défaut : 1)")
    parser.add_argument("--timeout", type=float, default=120.0, help="durée maximale par mutant, en secondes")
    parser.add_argument("--pytest-args", default="", help="options de pytest, ex. \"-m 'not slow'\" (défaut : aucune)")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="dépôt à copier (défaut : dossier courant)")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="mutation_") as tmp:
        root = copy_of_repository(args.repo, Path(tmp))
        # Les tests doivent importer la copie, pas le paquet installé : on le vérifie avant de muter.
        probe = subprocess.run(
            [sys.executable, "-c", "import video_pipeline; print(video_pipeline.__file__)"],
            cwd=root,
            env=dict(os.environ, PYTHONPATH=str(root / "src")),
            capture_output=True,
            text=True,
        )
        if str(root) not in probe.stdout:
            print(f"Le paquet importé n'est pas la copie ({probe.stdout.strip()}) : mesure annulée.", file=sys.stderr)
            return 2
        try:
            report = check(
                root, args.source, args.tests, args.count, args.seed, args.timeout, shlex.split(args.pytest_args)
            )
        except RuntimeError as e:
            print(e, file=sys.stderr)
            return 1
        print(report.summary())
        shutil.rmtree(root / ".git", ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
