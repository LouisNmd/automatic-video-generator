"""The words: review, proofreading, hook, titles, images to read again, thumbnail, archive keywords."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from loguru import logger

from ...core.config import Settings
from ...engines.hook.filters import MAX_AUTHOR_CHECKS, MAX_RANKED
from ...workflow import diagram
from ...workflow.estimates import estimate_hook, estimate_rewrite, estimate_shot_review, estimate_titles
from ...workflow.pipeline import Pipeline
from .subparsers import Subparsers


def add_review(sub: Subparsers) -> None:
    rev = sub.add_parser("review", help="Relire le script comme un spectateur qui découvre l'histoire (~0,02 $)")
    rev.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")

    rev.add_argument("--rewrite", action="store_true", help="Proposer la réécriture des points signalés (payant)")
    rev.add_argument("--instructions", default="", help="Avec --rewrite : vos consignes de réécriture (1000 max)")
    rev.add_argument("--no-points", action="store_true", help="Avec --rewrite : ne suivre que les consignes")
    rev.add_argument("--yes", action="store_true", help="Confirmer la réécriture payante")


def add_archive_queries(sub: Subparsers) -> None:
    archive = sub.add_parser("archive-queries", help="Proposer des mots-clés pour chercher une image d'archive")
    archive.add_argument("run_dir", type=Path)
    archive.add_argument("--scene", type=int, required=True)


def add_proofread(sub: Subparsers) -> None:
    proof = sub.add_parser("proofread", help="Proposer des corrections d'orthographe (rien n'est modifié)")
    proof.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")


def add_hook(sub: Subparsers) -> None:
    hk = sub.add_parser(
        "hook", help="Chercher et classer des accroches (écrit hook.json, ne modifie pas le script ; ~0,45 $ au plus)"
    )
    hk.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    hk.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")


def add_titles(sub: Subparsers) -> None:
    tt = sub.add_parser(
        "titles", help="Proposer des titres et textes de miniature (ne modifie pas le script ; ~0,08 $)"
    )
    tt.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    tt.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")


def add_shots(sub: Subparsers) -> None:
    sh = sub.add_parser("shots", help="Relire les images : idées plus fortes proposées, rien n'est appliqué (~0,10 $)")
    sh.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    sh.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")


def add_diagram(sub: Subparsers) -> None:
    di = sub.add_parser(
        "diagram", help="Préparer le schéma animé : repérer les objets et écrire les fiches (payant, ~0,25 $)"
    )
    di.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    di.add_argument("--scene", type=int, action="append", help="Refaire cette scène (à partir de 0 ; répétable)")
    di.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")
    di.add_argument("--yes", action="store_true", help="Confirmer la dépense")


def add_thumbnail(sub: Subparsers) -> None:
    th = sub.add_parser("thumbnail", help="Faire la miniature (cover.png), gratuitement")
    th.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    th.add_argument("--scene", type=int, help="Scène à partir de 0 (défaut : un gros plan, sinon la première)")
    th.add_argument("--style", choices=["A", "B", "C", "auto"], help="A scène entière, B titre en haut, C en bas")
    th.add_argument("--title", help="Texte de la miniature (défaut : celui choisi avec les titres)")


def run_review(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    if not args.rewrite:
        return pipeline.review(args.run_dir)
    if not args.yes:
        estimate = estimate_rewrite(settings)
        raise ValueError(
            f"La réécriture est payante ({estimate.usd_low:.2f} à {estimate.usd_high:.2f} $) : ajoutez --yes."
        )
    return pipeline.rewrite_points(args.run_dir, args.instructions, not args.no_points)


def run_archive_queries(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.archive_queries(args.run_dir, args.scene)


def run_proofread(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.proofread(args.run_dir)


def run_hook(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    estimate = estimate_hook(settings, author_checks=MAX_AUTHOR_CHECKS, ranked=MAX_RANKED)
    logger.info(f"Accroche : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
    if args.plan:
        return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
    return pipeline.hook(args.run_dir)


def run_titles(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    estimate = estimate_titles(settings)
    logger.info(f"Titres : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
    if args.plan:
        return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
    return pipeline.titles(args.run_dir)


def run_shots(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    script = json.loads((args.run_dir / "script.json").read_text(encoding="utf-8"))
    estimate = estimate_shot_review(settings, len(script.get("scenes", [])))
    logger.info(f"Images : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
    if args.plan:
        return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
    return pipeline.shot_review(args.run_dir)


def run_diagram(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    todo = diagram.work(args.run_dir, args.scene)
    estimate = diagram.estimate(settings, todo)
    logger.info(f"Schéma animé : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
    if args.plan:
        return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
    if estimate.usd_high and not args.yes:
        raise ValueError(f"La préparation du schéma est payante (jusqu'à {estimate.usd_high:.2f} $) : ajoutez --yes.")
    return pipeline.prepare_diagram(args.run_dir, args.scene)


def run_thumbnail(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.thumbnail(args.run_dir, args.scene, args.style, args.title)
