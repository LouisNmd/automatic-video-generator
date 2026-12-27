"""Making a video: generate, auto, resume, regenerate, animate, assemble, preview, validate."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from ...core import events
from ...core.config import Settings, parse_duration
from ...engines.script.motion_writer import MAX_HINT_CHARS
from ...workflow import auto, new_run
from ...workflow.pipeline import REGENERABLE, Pipeline
from ...workflow.validation import UNTIL_STAGES, VALIDATABLE
from .subparsers import Subparsers

#: Commands that change a run (they take its lock and need ffmpeg).
MODEL_HELP = (
    "Modèle d'animation des clips (voir clip_models.py), par défaut clips.model. "
    "Un clip déjà fait avec un autre modèle est gardé"
)


UNTIL_HELP = (
    "S'arrêter après cette étape (" + ", ".join(UNTIL_STAGES) + ") : rien n'est calculé ni payé au-delà. "
    "Sans cette option, tout va jusqu'à la pause avant l'animation"
)


DURATION_HELP = "Durée visée de cette vidéo en secondes, « min-max » (20 à 90 s, 40 s d'écart au plus), ex : 50-70"


AUTO_HELP = "Paye chaque étape sans arrêt pour relire ; aucun clip animé, rien n'est publié"


def _duration(text: str) -> tuple[int, int]:
    """argparse type for ``--duration``: the French error of :func:`config.parse_duration` is shown as is."""
    try:
        return parse_duration(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def add_generate(sub: Subparsers) -> None:
    gen = sub.add_parser("generate", help="Créer un run et générer les assets (script, voix, images clés, sous-titres)")
    gen.add_argument("topic", help="Sujet du fait historique insolite")
    gen.add_argument("--brief", default="", help="Angle ou contexte à suivre pour le script (facultatif)")
    gen.add_argument("--title", default="", help="Nom de travail de la vidéo (facultatif)")
    gen.add_argument("--angle", default="", help="Comment raconter l'histoire (facultatif)")
    gen.add_argument("--context", default="", help="Ce qu'il faut savoir sur le sujet (facultatif)")
    gen.add_argument("--emotion", default="", choices=["", "awe", "surprise", "tension"], help="Émotion visée")
    how_far = gen.add_mutually_exclusive_group()
    how_far.add_argument("--until", choices=UNTIL_STAGES, default=None, help=UNTIL_HELP)
    how_far.add_argument("--auto", action="store_true", help="Aller jusqu'à la vidéo assemblée. " + AUTO_HELP)
    gen.add_argument("--duration", default=None, type=_duration, help=DURATION_HELP)


def add_auto(sub: Subparsers) -> None:
    run = sub.add_parser("auto", help="Tout faire d'une traite, jusqu'à la vidéo assemblée. " + AUTO_HELP)
    run.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")


def add_resume(sub: Subparsers) -> None:
    res = sub.add_parser("resume", help="Reprendre un run (après une erreur ou une modification de script.json)")
    res.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    res.add_argument(
        "--accept-factcheck",
        action="store_true",
        help="Continuer même si la vérification des faits a trouvé des affirmations fausses",
    )
    res.add_argument("--until", choices=UNTIL_STAGES, default=None, help=UNTIL_HELP)


def add_regenerate(sub: Subparsers) -> None:
    reg = sub.add_parser("regenerate", help="Forcer la régénération d'une étape, éventuellement pour certaines scènes")
    reg.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    reg.add_argument(
        "step",
        choices=(*REGENERABLE, "motion", "plan", "image-text"),
        help="Étape à refaire (motion : écrit le mouvement des scènes ; plan : propose le plan d'une scène ; "
        "image-text : propose de nouveaux textes pour l'image d'une scène, ou les traduit)",
    )
    reg.add_argument("--model", default=None, help=MODEL_HELP)
    reg.add_argument("--duration", default=None, type=_duration, help=DURATION_HELP + " Étape script seulement.")
    reg.add_argument(
        "-s",
        "--scene",
        type=int,
        action="append",
        dest="scenes",
        help="Numéro de scène (à partir de 0), répétable. Par défaut : toutes les scènes",
    )
    reg.add_argument(
        "--force",
        action="store_true",
        help="motion : réécrire aussi le mouvement déjà présent (y compris celui que vous avez écrit)",
    )
    reg.add_argument(
        "--hint",
        default=None,
        help=f"motion, image-text : consigne pour Claude (motion : {MAX_HINT_CHARS} caractères au plus)",
    )
    reg.add_argument(
        "--french",
        action="append",
        metavar="CHAMP=TEXTE",
        help="image-text : texte français à traduire en proposition (champs : frame, image_prompt, decor, object)",
    )
    reg.add_argument(
        "--propose",
        action="store_true",
        help="motion : renvoie la proposition sans rien enregistrer (utilisé par l'application)",
    )


def add_animate(sub: Subparsers) -> None:
    ani = sub.add_parser("animate", help="Animer les images clés en clips (MAGI-2, payant), sans assembler")
    ani.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    ani.add_argument("--accept-factcheck", action="store_true", help="Voir resume")
    ani.add_argument("--model", default=None, help=MODEL_HELP)
    ani_scope = ani.add_mutually_exclusive_group()
    ani_scope.add_argument(
        "-s",
        "--scene",
        type=int,
        action="append",
        dest="scenes",
        help="Animer seulement cette scène (à partir de 0), répétable. Les autres restent des images fixes "
        "dans la vidéo ; le choix est gardé dans le run",
    )
    ani_scope.add_argument(
        "--all",
        action="store_true",
        dest="all_scenes",
        help="Animer toutes les scènes (annule la sélection)",
    )


def add_assemble(sub: Subparsers) -> None:
    asm = sub.add_parser("assemble", help="Animer les images clés si besoin, puis assembler la vidéo finale")
    asm.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    asm.add_argument("--accept-factcheck", action="store_true", help="Voir resume")
    asm.add_argument(
        "--existing",
        action="store_true",
        help="Monter ce qui existe, sans aucun appel payant (ce que fait l'application) : une image périmée ou un "
        "clip absent sont montés tels quels",
    )
    asm.add_argument(
        "--music",
        help="Musique de cette vidéo : un identifiant du catalogue, « mine », « user:<fichier> » (dossier de musiques) "
        "ou « none »",
    )


def add_preview(sub: Subparsers) -> None:
    prev = sub.add_parser(
        "preview", help="Aperçu d'une scène seule (image ou clip, caméra, effets, voix et sons ; sans musique), gratuit"
    )
    prev.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    prev.add_argument("scene", type=int, help="Scène à prévisualiser (à partir de 0)")


def add_validate(sub: Subparsers) -> None:
    val = sub.add_parser("validate", help="Valider une étape (script, voix, personnages…) avant la suivante")
    val.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    val.add_argument("stage", choices=VALIDATABLE, help="Étape à valider")
    val.add_argument(
        "--accept-factcheck",
        action="store_true",
        help="Valider la vérification alors que des affirmations sont jugées fausses (maintenir le texte)",
    )
    val.add_argument(
        "--force",
        action="store_true",
        help="Débloquer après un bug : valider l'étape et les précédentes bloquées (ne répare rien)",
    )


def run_auto(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return auto.run_auto(pipeline, args.run_dir)


def run_generate(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    if args.auto:
        with events.listening(pipeline.on_event):
            run_dir = new_run.create(
                pipeline.settings,
                args.topic,
                args.brief,
                args.duration,
                args.title,
                args.angle,
                args.context,
                args.emotion,
            )
        return auto.run_auto(pipeline, run_dir)
    return pipeline.generate_assets(
        args.topic,
        until=args.until,
        brief=args.brief,
        duration=args.duration,
        title=args.title,
        angle=args.angle,
        context=args.context,
        emotion=args.emotion,
    )


def run_resume(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.resume(args.run_dir, accept_factcheck=args.accept_factcheck, until=args.until)


def _regenerate_motion(args: argparse.Namespace, pipeline: Pipeline) -> Any:
    if args.model:
        raise ValueError("--model ne s'applique qu'à l'étape clips")
    if args.hint and len(args.hint) > MAX_HINT_CHARS:
        raise ValueError(f"La consigne fait {len(args.hint)} caractères, {MAX_HINT_CHARS} au plus")
    return pipeline.write_motion(
        args.run_dir,
        set(args.scenes) if args.scenes else None,
        force=args.force,
        hint=args.hint,
        propose=args.propose,
    )


def _regenerate_image_text(args: argparse.Namespace, pipeline: Pipeline) -> Any:
    if not args.scenes or len(args.scenes) != 1:
        raise ValueError("image-text : donnez une seule scène avec --scene")
    french = dict(item.split("=", 1) for item in args.french or [] if "=" in item)
    if len(french) != len(args.french or []):
        raise ValueError("--french attend CHAMP=TEXTE")
    return pipeline.image_text(args.run_dir, args.scenes[0], hint=args.hint, french=french or None)


def run_regenerate(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    if args.step == "motion":
        return _regenerate_motion(args, pipeline)
    if args.step == "image-text":
        return _regenerate_image_text(args, pipeline)
    if args.french:
        raise ValueError("--french ne s'applique qu'à l'étape image-text")
    if args.step == "plan":
        if not args.scenes or len(args.scenes) != 1:
            raise ValueError("plan : donnez une seule scène avec --scene")
        return pipeline.propose_plan(args.run_dir, args.scenes[0])
    if args.force or args.hint or args.propose:
        raise ValueError("--force, --hint et --propose ne s'appliquent qu'à l'étape motion")
    if args.step == "script" and args.scenes:
        raise ValueError("--scene ne s'applique pas à l'étape script (elle est toujours refaite en entier)")
    if args.duration and args.step != "script":
        raise ValueError("--duration ne s'applique qu'à l'étape script")
    if args.model and args.step != "clips":
        raise ValueError("--model ne s'applique qu'à l'étape clips")
    return pipeline.resume(
        args.run_dir,
        force={args.step: set(args.scenes) if args.scenes else None},
        clip_model=args.model,
        duration=args.duration,
    )


def run_animate(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.animate(
        args.run_dir,
        accept_factcheck=args.accept_factcheck,
        scenes=set(args.scenes) if args.scenes else None,
        select_all=args.all_scenes,
        clip_model=args.model,
    )


def run_assemble(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.assemble(
        args.run_dir, accept_factcheck=args.accept_factcheck, music=args.music, existing=args.existing
    )


def run_preview(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    return pipeline.preview(args.run_dir, args.scene)


def run_validate(args: argparse.Namespace, settings: Settings, pipeline: Pipeline) -> Any:
    if args.force:
        return pipeline.force_validate(args.run_dir, args.stage, args.accept_factcheck).model_dump()
    states = pipeline.validate(args.run_dir, args.stage, accept_factcheck=args.accept_factcheck)
    return {"stages": [view.model_dump() for view in states]}
