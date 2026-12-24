"""Around a run: status, bug report, app, worker, checks, theme suggestions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from ...core.config import SECRET_FIELDS, Settings
from ...engines.motion2d import require
from ...engines.themes.theme_suggester import ThemeSuggester
from ...workflow.check import run
from ...workflow.pipeline import Pipeline
from ..bug_report import build_report
from .subparsers import Subparsers


def _suggest(settings: Settings, args: argparse.Namespace) -> dict[str, Any]:

    result = ThemeSuggester(settings).suggest(count=args.count, seed=args.seed).model_dump(mode="json")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result
    note = "" if result["reviewed"] else " (non relus)"
    print(f"\n{len(result['themes'])} thèmes sur {result['requested']} demandés{note}, non vérifiés :\n")
    for i, t in enumerate(result["themes"], 1):
        print(f"{i}. {t['title']}")
        for label, key in (("Sujet", "subject"), ("Angle", "angle"), ("Contexte", "context")):
            print(f"   {label} : {t[key]}")
        print()
    return result


def add_status(sub: Subparsers) -> None:
    st = sub.add_parser("status", help="Afficher l'état d'un run")
    st.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    st.add_argument("--json", action="store_true", help="État complet en JSON (manifest, publications, validation)")


def add_bug_report(sub: Subparsers) -> None:
    bug = sub.add_parser("bug-report", help="Imprimer le rapport de bug d'une vidéo (sans clé ni chemin)")
    bug.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    bug.add_argument("--scene", type=int, help="Numéro de la scène concernée (à partir de 1)")


def add_app(sub: Subparsers) -> None:
    app = sub.add_parser("app", help="Ouvrir l'application (fenêtre ; --browser pour le navigateur)")
    app.add_argument("--browser", action="store_true", help="Ouvrir dans le navigateur au lieu d'une fenêtre")
    app.add_argument("--headless", action="store_true", help="Sans fenêtre : affiche l'URL et le jeton en JSON")
    app.add_argument("--port", type=int, default=0, help="Port local (défaut : choisi au hasard)")


def add_worker(sub: Subparsers) -> None:
    wk = sub.add_parser(
        "worker",
        help="Mode machine (utilisé par l'application) : une ligne JSON par événement sur la sortie standard",
    )
    wk.add_argument(
        "--settings-json",
        type=Path,
        help="Réglages de l'application (JSON) ; .env et settings.yaml ne sont alors jamais lus",
    )
    wk.add_argument("args", nargs=argparse.REMAINDER, help="Commande et arguments, comme pour video-gen")


def add_check(sub: Subparsers) -> None:
    sub.add_parser("check", help="Vérifier la configuration : fichier .env lu, clés trouvées")


def add_motion_check(sub: Subparsers) -> None:
    sub.add_parser(
        "motion-check",
        help="Rendre une seconde de diagnostic du moteur 2D (NumPy, OpenCV) : durée et mémoire maximale",
    )


def add_suggest(sub: Subparsers) -> None:
    sug = sub.add_parser("suggest", help="Suggérer des thèmes de faits historiques insolites")
    sug.add_argument("-n", "--count", type=int, default=10, help="Nombre de thèmes à suggérer (défaut: 10)")
    sug.add_argument("-s", "--seed", type=str, default=None, help="Direction ou mot-clé pour orienter les suggestions")
    sug.add_argument("--json", action="store_true", help="Sortie en JSON brut")


def run_status(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.status_data(args.run_dir) if args.json else pipeline.status(args.run_dir)


def run_bug_report(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    secrets = [getattr(settings, name) for name in SECRET_FIELDS]
    return build_report(
        settings,
        args.run_dir.resolve(),
        scene=None if args.scene is None else args.scene - 1,
        keys_set={n.upper(): bool(getattr(settings, n)) for n in SECRET_FIELDS},
        secrets=secrets,
    ).text


def run_check(args: argparse.Namespace, settings: Settings) -> Any:
    return run()


def run_motion_check(args: argparse.Namespace, settings: Settings) -> Any:
    # Late: it loads NumPy and OpenCV.
    from ...engines.motion2d.diagnostic import render_check

    require()
    return render_check(settings)


def run_suggest(args: argparse.Namespace, settings: Settings) -> Any:
    return _suggest(settings, args)
