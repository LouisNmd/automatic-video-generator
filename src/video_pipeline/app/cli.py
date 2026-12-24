"""The commands of video-gen: the parser, what each one runs and what it prints."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from loguru import logger

from ..connectors import elevenlabs
from ..core import events
from ..core import run_state as rs
from ..core.config import SECRET_FIELDS, Settings, load_settings, parse_duration
from ..core.logs import setup_logging
from ..core.run_lock import run_lock
from ..core.tools import FFMPEG_HELP, missing_tools
from ..engines.hook.hook_engine import MAX_AUTHOR_CHECKS, MAX_RANKED
from ..engines.images.layers import refusals
from ..engines.motion2d import require
from ..engines.script.motion_writer import MAX_HINT_CHARS
from ..engines.sound import ambience, music_generator
from ..engines.themes.theme_suggester import ThemeSuggester
from ..engines.voice import voices
from ..workflow.check import run
from ..workflow.estimates import estimate_hook, estimate_music, estimate_rewrite, estimate_shot_review, estimate_titles
from ..workflow.pipeline import REGENERABLE, Pipeline
from ..workflow.planning import plan_ambience, plan_layers
from ..workflow.validation import LABELS, UNTIL_STAGES, VALIDATABLE
from .bug_report import build_report

#: Commands that change a run (they take its lock and need ffmpeg).
MODEL_HELP = (
    "Modèle d'animation des clips (voir clip_models.py), par défaut clips.model. "
    "Un clip déjà fait avec un autre modèle est gardé"
)


RUN_COMMANDS = ("generate", "resume", "regenerate", "animate", "assemble", "preview", "layers", "ambience")


UNTIL_HELP = (
    "S'arrêter après cette étape (" + ", ".join(UNTIL_STAGES) + ") : rien n'est calculé ni payé au-delà. "
    "Sans cette option, tout va jusqu'à la pause avant l'animation"
)


DURATION_HELP = "Durée visée de cette vidéo en secondes, « min-max » (20 à 90 s, 40 s d'écart au plus), ex : 50-70"


def _duration(text: str) -> tuple[int, int]:
    """argparse type for ``--duration``: the French error of :func:`config.parse_duration` is shown as is."""
    try:
        return parse_duration(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="video-gen", description="Pipeline de génération de vidéos faceless")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Créer un run et générer les assets (script, voix, images clés, sous-titres)")
    gen.add_argument("topic", help="Sujet du fait historique insolite")
    gen.add_argument("--brief", default="", help="Angle ou contexte à suivre pour le script (facultatif)")
    gen.add_argument("--title", default="", help="Nom de travail de la vidéo (facultatif)")
    gen.add_argument("--angle", default="", help="Comment raconter l'histoire (facultatif)")
    gen.add_argument("--context", default="", help="Ce qu'il faut savoir sur le sujet (facultatif)")
    gen.add_argument("--emotion", default="", choices=["", "awe", "surprise", "tension"], help="Émotion visée")
    gen.add_argument("--until", choices=UNTIL_STAGES, default=None, help=UNTIL_HELP)
    gen.add_argument("--duration", default=None, type=_duration, help=DURATION_HELP)

    res = sub.add_parser("resume", help="Reprendre un run (après une erreur ou une modification de script.json)")
    res.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    res.add_argument(
        "--accept-factcheck",
        action="store_true",
        help="Continuer même si la vérification des faits a trouvé des affirmations fausses",
    )
    res.add_argument("--until", choices=UNTIL_STAGES, default=None, help=UNTIL_HELP)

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

    asm = sub.add_parser("assemble", help="Animer les images clés si besoin, puis assembler la vidéo finale")
    asm.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    asm.add_argument("--accept-factcheck", action="store_true", help="Voir resume")
    asm.add_argument(
        "--music",
        help="Musique de cette vidéo : un identifiant du catalogue, « mine », « user:<fichier> » (dossier de musiques) "
        "ou « none »",
    )

    prev = sub.add_parser(
        "preview", help="Aperçu d'une scène seule (image ou clip, caméra, effets, voix et sons ; sans musique), gratuit"
    )
    prev.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    prev.add_argument("scene", type=int, help="Scène à prévisualiser (à partir de 0)")

    amb = sub.add_parser("ambience", help="Bruitage d'une scène (traduit puis généré par ElevenLabs, payant)")
    amb.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    amb.add_argument("-s", "--scene", type=int, help="La scène (à partir de 0)")
    amb.add_argument("--text", help="Description du son, en français (sinon celle déjà saisie)")
    amb.add_argument("--regenerate", action="store_true", help="Refaire un nouveau tirage (payant)")
    amb.add_argument("--missing", action="store_true", help="Toutes les scènes décrites mais sans son")
    amb.add_argument("--plan", action="store_true", help="Afficher le coût sans rien appeler")

    lay = sub.add_parser(
        "layers",
        help="Moteur 2D : dessiner les calques (Gemini, payant) puis composer l'image fixe de chaque scène",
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

    rev = sub.add_parser("review", help="Relire le script comme un spectateur qui découvre l'histoire (~0,02 $)")
    rev.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")

    rev.add_argument("--rewrite", action="store_true", help="Proposer la réécriture des points signalés (payant)")
    rev.add_argument("--instructions", default="", help="Avec --rewrite : vos consignes de réécriture (1000 max)")
    rev.add_argument("--no-points", action="store_true", help="Avec --rewrite : ne suivre que les consignes")
    rev.add_argument("--yes", action="store_true", help="Confirmer la réécriture payante")

    archive = sub.add_parser("archive-queries", help="Proposer des mots-clés pour chercher une image d'archive")
    archive.add_argument("run_dir", type=Path)
    archive.add_argument("--scene", type=int, required=True)

    proof = sub.add_parser("proofread", help="Proposer des corrections d'orthographe (rien n'est modifié)")
    proof.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")

    hk = sub.add_parser(
        "hook", help="Chercher et classer des accroches (écrit hook.json, ne modifie pas le script ; ~0,45 $ au plus)"
    )
    hk.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    hk.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")

    tt = sub.add_parser(
        "titles", help="Proposer des titres et textes de miniature (ne modifie pas le script ; ~0,08 $)"
    )
    tt.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    tt.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")

    sh = sub.add_parser("shots", help="Relire les images : idées plus fortes proposées, rien n'est appliqué (~0,10 $)")
    sh.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    sh.add_argument("--plan", action="store_true", help="Afficher seulement l'estimation du coût")

    th = sub.add_parser("thumbnail", help="Faire la miniature (cover.png), gratuitement")
    th.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    th.add_argument("--scene", type=int, help="Scène à partir de 0 (défaut : un gros plan, sinon la première)")
    th.add_argument("--style", choices=["A", "B", "C", "auto"], help="A scène entière, B titre en haut, C en bas")
    th.add_argument("--title", help="Texte de la miniature (défaut : celui choisi avec les titres)")

    st = sub.add_parser("status", help="Afficher l'état d'un run")
    st.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    st.add_argument("--json", action="store_true", help="État complet en JSON (manifest, publications, validation)")

    bug = sub.add_parser("bug-report", help="Imprimer le rapport de bug d'une vidéo (sans clé ni chemin)")
    bug.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    bug.add_argument("--scene", type=int, help="Numéro de la scène concernée (à partir de 1)")

    app = sub.add_parser("app", help="Ouvrir l'application (fenêtre ; --browser pour le navigateur)")
    app.add_argument("--browser", action="store_true", help="Ouvrir dans le navigateur au lieu d'une fenêtre")
    app.add_argument("--headless", action="store_true", help="Sans fenêtre : affiche l'URL et le jeton en JSON")
    app.add_argument("--port", type=int, default=0, help="Port local (défaut : choisi au hasard)")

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

    sub.add_parser("check", help="Vérifier la configuration : fichier .env lu, clés trouvées")
    sub.add_parser(
        "motion-check",
        help="Rendre une seconde de diagnostic du moteur 2D (NumPy, OpenCV) : durée et mémoire maximale",
    )

    voc = sub.add_parser("voices", help="Trouver, ajouter et tester une voix française naturelle (ElevenLabs)")
    voc.add_argument("--female", action="store_true", help="Voix féminines (par défaut : masculines)")
    voc.add_argument("--search", help="Mot-clé (ex : narration, documentaire, grave)")
    voc.add_argument("-n", "--count", type=int, default=15, help="Nombre de voix listées (défaut : 15)")
    voc.add_argument("--add", nargs=2, metavar=("OWNER_ID", "VOICE_ID"), help="Ajouter une voix de la liste au compte")
    voc.add_argument("--test", metavar="VOICE_ID", help="Lire un extrait avec cette voix et les réglages actuels")
    voc.add_argument("--text", help="Texte de l'extrait (avec --test)")

    mus = sub.add_parser(
        "music", help="Générer une musique instrumentale avec Eleven Music (payant, ~0,15 $ la minute)"
    )
    mus.add_argument("--generate", metavar="PROMPT", required=True, help="Description de la musique (en anglais)")
    mus.add_argument("--seconds", type=int, help="Durée en secondes, 15 à 90 (défaut : music.default_seconds)")
    mus.add_argument("--model", help="Modèle (défaut : music.model)")
    mus.add_argument("--yes", action="store_true", help="Ne pas demander confirmation (appel facturé)")

    sug = sub.add_parser("suggest", help="Suggérer des thèmes de faits historiques insolites")
    sug.add_argument("-n", "--count", type=int, default=10, help="Nombre de thèmes à suggérer (défaut: 10)")
    sug.add_argument("-s", "--seed", type=str, default=None, help="Direction ou mot-clé pour orienter les suggestions")
    sug.add_argument("--json", action="store_true", help="Sortie en JSON brut")
    return parser


def _print_forced(result: dict[str, Any]) -> None:
    """What ``validate --force`` did, and what it does not repair."""
    print("Forcé : " + (", ".join(LABELS[name] for name in result["forced"]) or "rien"))
    for name, reason in result["redo"].items():
        print(
            f"  {LABELS[name]} : {reason}. Le forçage ne change pas le cache : "
            "relancer cette étape peut la refaire, et la payer."
        )
    if result["unlocked"]:
        print("La vidéo n'est pas encore assemblée : « Montage » est seulement débloqué, vous pouvez l'assembler.")
    if result["forced"]:
        print("Attention : rien n'est réparé. Regardez la vidéo avant de la publier (son, sous-titres, images).")


def _print_hook(result: dict[str, Any]) -> None:
    """The finalists (and the reason when none), in French: the details are in ``hook.json``."""
    if not result.get("ok"):
        print(f"Accroche non cherchée : {result.get('warning', '')}")
        return
    entries = {e["id"]: e for e in result["entries"]}
    if result["weak_subject"]:
        print(f"Sujet faible pour l'accroche : {result['reason']}")
    for rank, entry_id in enumerate(result["finalists"], start=1):
        entry = entries[entry_id]
        print(f"  {rank}. {entry['text']}  [{entry['family']}]")
    refused = sum(1 for e in entries.values() if e["status"] == "refused")
    print(f"{len(entries)} candidates, {refused} refusées (raisons dans hook.json).")


def run_command(
    args: argparse.Namespace,
    settings: Settings,
    on_event: events.Listener | None = None,
) -> Any:
    """Run one parsed command and return its result as data (shared by the CLI and the worker).

    Returns:
        the run folder for the run commands, the themes for ``suggest``, the
        status (text, or a dict with ``--json``), the report of ``check``…
    """
    if args.command == "suggest":
        return _suggest(settings, args)
    if args.command == "check":
        return run()
    if args.command == "motion-check":
        # Late: it loads NumPy and OpenCV.
        from ..engines.motion2d.diagnostic import render_check

        require()
        return render_check(settings)
    if args.command == "voices":
        return _voices(settings, args)
    if args.command == "music":
        return _music(settings, args)

    if args.command in RUN_COMMANDS and missing_tools():
        raise RuntimeError(FFMPEG_HELP)
    pipeline = Pipeline(settings, on_event=on_event)
    if args.command == "generate":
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
    if args.command == "resume":
        return pipeline.resume(args.run_dir, accept_factcheck=args.accept_factcheck, until=args.until)
    if args.command == "validate":
        if args.force:
            return pipeline.force_validate(args.run_dir, args.stage, args.accept_factcheck).model_dump()
        states = pipeline.validate(args.run_dir, args.stage, accept_factcheck=args.accept_factcheck)
        return {"stages": [view.model_dump() for view in states]}
    if args.command == "review":
        if not args.rewrite:
            return pipeline.review(args.run_dir)
        if not args.yes:
            estimate = estimate_rewrite(settings)
            raise ValueError(
                f"La réécriture est payante ({estimate.usd_low:.2f} à {estimate.usd_high:.2f} $) : ajoutez --yes."
            )
        return pipeline.rewrite_points(args.run_dir, args.instructions, not args.no_points)
    if args.command == "archive-queries":
        return pipeline.archive_queries(args.run_dir, args.scene)
    if args.command == "proofread":
        return pipeline.proofread(args.run_dir)
    if args.command == "hook":
        estimate = estimate_hook(settings, author_checks=MAX_AUTHOR_CHECKS, ranked=MAX_RANKED)
        logger.info(f"Accroche : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
        if args.plan:
            return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
        return pipeline.hook(args.run_dir)
    if args.command == "thumbnail":
        return pipeline.thumbnail(args.run_dir, args.scene, args.style, args.title)
    if args.command == "titles":
        estimate = estimate_titles(settings)
        logger.info(f"Titres : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
        if args.plan:
            return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
        return pipeline.titles(args.run_dir)
    if args.command == "shots":
        script = json.loads((args.run_dir / "script.json").read_text(encoding="utf-8"))
        estimate = estimate_shot_review(settings, len(script.get("scenes", [])))
        logger.info(f"Images : estimation {estimate.usd_low:.2f} à {estimate.usd_high:.2f} $ ({estimate.detail}).")
        if args.plan:
            return {"usd_low": estimate.usd_low, "usd_high": estimate.usd_high, "detail": estimate.detail}
        return pipeline.shot_review(args.run_dir)
    if args.command == "regenerate":
        if args.step == "motion":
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
        if args.step == "image-text":
            if not args.scenes or len(args.scenes) != 1:
                raise ValueError("image-text : donnez une seule scène avec --scene")
            french = dict(item.split("=", 1) for item in args.french or [] if "=" in item)
            if len(french) != len(args.french or []):
                raise ValueError("--french attend CHAMP=TEXTE")
            return pipeline.image_text(args.run_dir, args.scenes[0], hint=args.hint, french=french or None)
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
    if args.command == "animate":
        return pipeline.animate(
            args.run_dir,
            accept_factcheck=args.accept_factcheck,
            scenes=set(args.scenes) if args.scenes else None,
            select_all=args.all_scenes,
            clip_model=args.model,
        )
    if args.command == "assemble":
        return pipeline.assemble(args.run_dir, accept_factcheck=args.accept_factcheck, music=args.music)
    if args.command == "preview":
        return pipeline.preview(args.run_dir, args.scene)
    if args.command == "ambience":
        return _ambience(settings, args)
    if args.command == "layers":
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
    if args.command == "bug-report":
        secrets = [getattr(settings, name) for name in SECRET_FIELDS]
        return build_report(
            settings,
            args.run_dir.resolve(),
            scene=None if args.scene is None else args.scene - 1,
            keys_set={n.upper(): bool(getattr(settings, n)) for n in SECRET_FIELDS},
            secrets=secrets,
        ).text
    if args.command == "status":
        return pipeline.status_data(args.run_dir) if args.json else pipeline.status(args.run_dir)
    raise ValueError(f"Commande inconnue : {args.command}")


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
        sample = voices.voice_sample(settings, args.test, voices.samples_dir(settings), args.text or voices.SAMPLE)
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


def dispatch(
    argv: list[str] | None,
    open_window: Callable[[bool, bool, int], None],
    run_worker: Callable[[list[str], Path | None], int],
) -> None:
    """Parse a command line and run it.

    The window and the worker are passed in: they import this module, which must not import them back.
    """
    args = build_parser().parse_args(argv)
    if args.command == "worker":
        sys.exit(run_worker(args.args, args.settings_json))
    if args.command == "app":
        try:
            open_window(args.browser, args.headless, args.port)
        except ImportError as e:
            sys.exit(f'Dépendances de l\'application absentes ({e.name}) : pip install -e ".[app]"')
        return
    settings = load_settings()
    setup_logging(settings.log_level)
    try:
        result = run_command(args, settings)
        if args.command == "status":
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result)
        elif args.command in ("check", "bug-report"):
            print(result)
        elif args.command == "motion-check":
            print(
                f"Moteur 2D : NumPy {result['numpy']}, OpenCV {result['opencv']} — {result['frames']} images "
                f"en {result['size']} : {result['seconds']} s, mémoire maximale {result['peak_memory_mb']} Mo"
            )
        elif args.command == "hook":
            _print_hook(result)
        elif args.command == "thumbnail":
            print(f"Miniature écrite : {args.run_dir / result['file']}")
        elif args.command == "shots" and not args.plan:
            for scene in result["scenes"]:
                if not scene["strong"]:
                    after = (
                        scene["after_fr"] if scene["shot"] else f"non proposée : {scene['refused'] or 'scène exclue'}"
                    )
                    print(f"- scène {scene['index'] + 1} ({scene['reason']}) : {after}")
            print(f"{result['weak']} image(s) à renforcer. Rien n'est appliqué : acceptez dans l'application.")
        elif args.command == "titles" and not args.plan:
            for pair in result["finalists"]:
                print(f"- {pair['title']}  |  miniature : {pair['thumbnail']}")
            print(f"{len(result['refused'])} paire(s) écartée(s) (raisons dans titles.json).")
        elif args.command == "validate":
            for view in result["stages"]:
                note = f" — {view['stale_reason']}" if view.get("stale_reason") else ""
                mark = " (validée de force)" if view.get("forced") else ""
                print(f"  {view['label']:<13} {view['status']}{mark}{note}")
            if "forced" in result:
                _print_forced(result)
    except Exception as e:
        logger.opt(exception=settings.log_level.upper() == "DEBUG").error(f"Échec : {e}")
        sys.exit(1)
