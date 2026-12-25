"""Sound and drawings: ambience, layers of the 2D engine, voices, music."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from loguru import logger

from ...connectors import elevenlabs
from ...core import run_state as rs
from ...core.config import Settings
from ...core.delivery import DELIVERIES
from ...core.run_lock import run_lock
from ...engines.images.layers import refusals
from ...engines.sound import ambience, music_generator
from ...engines.voice import voices
from ...workflow.estimates import estimate_music
from ...workflow.pipeline import Pipeline
from ...workflow.planning import plan_ambience, plan_layers
from .subparsers import Subparsers


def _ambience(settings: Settings, args: argparse.Namespace) -> Any:
    """``video-gen ambience``: one scene (``--scene``) or every described scene without sound (``--missing``)."""
    run_dir = args.run_dir.resolve()
    settings = rs.settings_of_run(run_dir, settings)
    if not args.missing and args.scene is None:
        raise ValueError("Indiquez la scène (--scene N) ou --missing")
    if args.plan:
        scenes = ambience.missing_scenes(run_dir) if args.missing else [args.scene]
        tasks = [
            ambience.task_for(run_dir, settings, i, None if args.missing else args.text, args.regenerate)
            for i in scenes
        ]
        plan = plan_ambience(settings, tasks)
        logger.info(f"Bruitage : estimation {plan.usd_high:.4f} $.")
        return plan.model_dump(mode="json")
    if args.missing:
        ambience.generate_missing(settings, run_dir)
    else:
        ambience.generate(settings, run_dir, args.scene, args.text, force=args.regenerate)
    return run_dir


def _layers_free(settings: Settings, args: argparse.Namespace) -> Path:
    """``layers --report``, ``--recheck`` and ``--keep``: free, no network, the second and third under the run lock."""
    # Late: it loads NumPy and OpenCV.
    from ..engines.images.layers.generator import LAYERS_DIR, LayerGenerator

    run_dir: Path = args.run_dir.resolve()
    visuals = run_dir / rs.VISUALS_DIR
    if args.report:
        print(refusals.render(refusals.report(visuals / LAYERS_DIR)))
    if args.recheck or args.keep:
        raw = json.loads((run_dir / "script.json").read_text(encoding="utf-8"))
        generator = LayerGenerator(settings)
        with run_lock(run_dir, "layers"):
            for layer in args.keep or []:
                kept = generator.keep(raw, visuals, layer)
                print(f"{layer} : gardé tel quel.")
                for warning in kept.warnings:
                    print(f"  Attention : {warning}")
            if args.recheck:
                found = generator.recheck(raw, visuals)
                print(f"{len(found.accepted)} dessins acceptés maintenant : {', '.join(found.accepted) or 'aucun'}.")
                for layer, reasons in found.still_refused.items():
                    print(f"  {layer} reste refusé : {' ; '.join(reasons)}")
                for layer, why in found.unreadable.items():
                    print(f"  {layer} : fichier illisible ({why})")
    return run_dir


def _voices(settings: Settings, args: argparse.Namespace) -> dict[str, Any]:

    if args.add:
        voice_id = elevenlabs.add_voice(settings, *args.add)
        print(f"Voix ajoutée. Dans .env : ELEVENLABS_VOICE_ID={voice_id}")
        print(f"Pour l'écouter avec vos réglages : video-gen voices --test {voice_id}")
        return {"voice_id": voice_id}
    if args.test:
        sample = voices.voice_sample(
            settings, args.test, voices.samples_dir(settings), args.text or voices.SAMPLE, args.delivery
        )
        print(f"Extrait ({settings.voice.elevenlabs_model}) : {sample}")
        return {"sample": sample.name, "model": settings.voice.elevenlabs_model}
    found = elevenlabs.search_voices(settings, "female" if args.female else "male", args.search, args.count)
    if not found:
        print("Aucune voix trouvée : essayez sans --search")
        return {"voices": []}
    print(f"\n{len(found)} voix françaises de la bibliothèque ElevenLabs, les plus utilisées d'abord :\n")
    for n, voice in enumerate(found, 1):
        print(voices.format_voice(n, voice) + "\n")
    print("Écoutez les extraits, ajoutez une voix avec --add, testez-la avec --test, puis mettez son ID dans .env.")
    return {"voices": found}


def _music(settings: Settings, args: argparse.Namespace) -> dict[str, Any]:

    seconds = args.seconds or settings.music.default_seconds
    music_generator.check_request(seconds, args.generate, args.model)
    estimate = estimate_music(settings, seconds, args.model)
    print(f"Génération d'une musique instrumentale : environ {estimate.usd_high:.2f} $ ({estimate.detail}).")
    if not args.yes:
        if not sys.stdin.isatty():
            raise ValueError("Appel facturé : ajoutez --yes pour confirmer.")
        if input("Continuer ? [o/N] ").strip().lower() not in ("o", "oui", "y", "yes"):
            raise ValueError("Génération annulée.")
    path = music_generator.generate_music(settings, args.generate, seconds, args.model)
    print(f"Essai : {path}")
    return {"sample": path.name}


def add_ambience(sub: Subparsers) -> None:
    amb = sub.add_parser("ambience", help="Bruitage d'une scène (traduit puis généré par ElevenLabs, payant)")
    amb.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    amb.add_argument("-s", "--scene", type=int, help="La scène (à partir de 0)")
    amb.add_argument("--text", help="Description du son, en français (sinon celle déjà saisie)")
    amb.add_argument("--regenerate", action="store_true", help="Refaire un nouveau tirage (payant)")
    amb.add_argument("--missing", action="store_true", help="Toutes les scènes décrites mais sans son")
    amb.add_argument("--plan", action="store_true", help="Afficher le coût sans rien appeler")


def add_layers(sub: Subparsers) -> None:
    lay = sub.add_parser(
        "layers",
        help="Moteur 2D : dessiner l'image de chaque scène qui n'en a pas (Gemini, payant)",
    )
    lay.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    lay.add_argument(
        "-s", "--scene", type=int, action="append", dest="scenes", help="Seulement cette scène (à partir de 0)"
    )
    lay.add_argument(
        "--redraw",
        action="append",
        metavar="DESSIN",
        help="Redessiner ce dessin refusé (identifiant du message d'erreur, ex. lit:2) ; payant, répétable",
    )
    lay.add_argument(
        "--then-preview",
        action="store_true",
        help="Puis rendre l'aperçu de chaque scène dessinée (gratuit), dans la même tâche",
    )
    lay.add_argument("--plan", action="store_true", help="Seulement afficher ce qui serait dessiné et son coût")
    lay.add_argument(
        "--report",
        action="store_true",
        help="Gratuit : les refus de la vidéo par type de dessin et par code, avec les valeurs mesurées",
    )
    lay.add_argument(
        "--recheck",
        action="store_true",
        help="Gratuit : revérifier les dessins refusés avec les règles actuelles, sans rien redessiner",
    )
    lay.add_argument(
        "--keep",
        action="append",
        metavar="DESSIN",
        help="Gratuit : garder ce dessin refusé tel quel (le contrôle devient un avis) ; répétable",
    )


def add_voices(sub: Subparsers) -> None:
    voc = sub.add_parser("voices", help="Trouver, ajouter et tester une voix française naturelle (ElevenLabs)")
    voc.add_argument("--female", action="store_true", help="Voix féminines (par défaut : masculines)")
    voc.add_argument("--search", help="Mot-clé (ex : narration, documentaire, grave)")
    voc.add_argument("-n", "--count", type=int, default=15, help="Nombre de voix listées (défaut : 15)")
    voc.add_argument("--add", nargs=2, metavar=("OWNER_ID", "VOICE_ID"), help="Ajouter une voix de la liste au compte")
    voc.add_argument("--test", metavar="VOICE_ID", help="Lire un extrait avec cette voix et les réglages actuels")
    voc.add_argument("--text", help="Texte de l'extrait (avec --test)")
    voc.add_argument("--delivery", choices=sorted(DELIVERIES), help="Intonation de l'extrait (avec --test)")


def add_music(sub: Subparsers) -> None:
    mus = sub.add_parser(
        "music", help="Générer une musique instrumentale avec Eleven Music (payant, ~0,15 $ la minute)"
    )
    mus.add_argument("--generate", metavar="PROMPT", required=True, help="Description de la musique (en anglais)")
    mus.add_argument("--seconds", type=int, help="Durée en secondes, 15 à 90 (défaut : music.default_seconds)")
    mus.add_argument("--model", help="Modèle (défaut : music.model)")
    mus.add_argument("--yes", action="store_true", help="Ne pas demander confirmation (appel facturé)")


def run_ambience(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return _ambience(settings, args)


def run_layers(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    if args.report or args.recheck or args.keep:
        return _layers_free(settings, args)
    if args.plan:
        plan = plan_layers(args.run_dir.resolve(), settings, args.scenes, args.redraw)
        for item in plan.items:
            print(f"{item.label} : {item.usd_low:.2f} à {item.usd_high:.2f} $")
        for note in plan.notes:
            print(note)
        return args.run_dir
    return pipeline.layers(
        args.run_dir,
        scenes=set(args.scenes) if args.scenes else None,
        redraw=set(args.redraw or []),
        then_preview=args.then_preview,
    )


def run_voices(args: argparse.Namespace, settings: Settings) -> Any:
    return _voices(settings, args)


def run_music(args: argparse.Namespace, settings: Settings) -> Any:
    return _music(settings, args)
