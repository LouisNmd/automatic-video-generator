"""CLI entry point for the video pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from loguru import logger

from .config import Settings, load_settings
from .pipeline import REGENERABLE, Pipeline
from .publishing import PLATFORMS, PostContent, get_publisher
from .utils import setup_logging


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="video-gen", description="Pipeline de génération de vidéos faceless")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Créer un run et générer les assets (script, voix, visuels, sous-titres)")
    gen.add_argument("topic", help="Sujet du fait historique insolite")

    res = sub.add_parser("resume", help="Reprendre un run (après une erreur ou une modification de script.json)")
    res.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    res.add_argument(
        "--accept-factcheck",
        action="store_true",
        help="Continuer même si la vérification des faits a trouvé des affirmations fausses",
    )

    reg = sub.add_parser("regenerate", help="Forcer la régénération d'une étape, éventuellement pour certaines scènes")
    reg.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    reg.add_argument("step", choices=REGENERABLE, help="Étape à refaire")
    reg.add_argument(
        "-s",
        "--scene",
        type=int,
        action="append",
        dest="scenes",
        help="Numéro de scène (à partir de 0), répétable. Par défaut : toutes les scènes",
    )

    pick = sub.add_parser("pick", help="Choisir une autre image pour une scène (voir visuals/contact_sheet.html)")
    pick.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    pick.add_argument("scene", type=int, help="Numéro de scène (à partir de 0)")
    pick.add_argument("choice", help="Numéro de la proposition sur la planche contact, ou « ia » pour une image IA")

    asm = sub.add_parser("assemble", help="Assembler la vidéo finale après validation")
    asm.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    asm.add_argument("--accept-factcheck", action="store_true", help="Voir resume")

    pub = sub.add_parser("publish", help="Publier la vidéo assemblée (après confirmation)")
    pub.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")
    pub.add_argument(
        "-p",
        "--platform",
        action="append",
        dest="platforms",
        choices=PLATFORMS,
        help="Plateforme (répétable). Par défaut : publish.platforms de la config",
    )
    pub.add_argument("--yes", action="store_true", help="Ne pas demander de confirmation")
    pub.add_argument("--force", action="store_true", help="Republier même si déjà publié")

    auth = sub.add_parser("auth", help="Autoriser l'accès à un compte (une fois par plateforme)")
    auth.add_argument("platform", choices=("youtube", "tiktok"), help="Instagram : jeton dans .env, voir README")

    st = sub.add_parser("status", help="Afficher l'état d'un run")
    st.add_argument("run_dir", type=Path, help="Dossier de run (output/...)")

    sub.add_parser("check", help="Vérifier la configuration : fichier .env lu, clés trouvées")

    voc = sub.add_parser("voices", help="Trouver, ajouter et tester une voix française naturelle (ElevenLabs)")
    voc.add_argument("--female", action="store_true", help="Voix féminines (par défaut : masculines)")
    voc.add_argument("--search", help="Mot-clé (ex : narration, documentaire, grave)")
    voc.add_argument("-n", "--count", type=int, default=15, help="Nombre de voix listées (défaut : 15)")
    voc.add_argument("--add", nargs=2, metavar=("OWNER_ID", "VOICE_ID"), help="Ajouter une voix de la liste au compte")
    voc.add_argument("--test", metavar="VOICE_ID", help="Lire un extrait avec cette voix et les réglages actuels")
    voc.add_argument("--text", help="Texte de l'extrait (avec --test)")

    sug = sub.add_parser("suggest", help="Suggérer des thèmes de faits historiques insolites")
    sug.add_argument("-n", "--count", type=int, default=10, help="Nombre de thèmes à suggérer (défaut: 10)")
    sug.add_argument("-s", "--seed", type=str, default=None, help="Direction ou mot-clé pour orienter les suggestions")
    sug.add_argument("--json", action="store_true", help="Sortie en JSON brut")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    settings = load_settings()
    setup_logging(settings.log_level)

    try:
        if args.command == "suggest":
            _suggest(settings, args)
            return
        if args.command == "check":
            from .check import run

            print(run())
            return
        if args.command == "voices":
            _voices(settings, args)
            return

        from .check import FFMPEG_HELP, missing_tools

        if args.command in ("generate", "resume", "regenerate", "pick", "assemble", "publish") and missing_tools():
            raise RuntimeError(FFMPEG_HELP)
        pipeline = Pipeline(settings)
        if args.command == "generate":
            pipeline.generate_assets(args.topic)
        elif args.command == "resume":
            pipeline.resume(args.run_dir, accept_factcheck=args.accept_factcheck)
        elif args.command == "regenerate":
            if args.step == "script" and args.scenes:
                raise ValueError("--scene ne s'applique pas à l'étape script (elle est toujours refaite en entier)")
            pipeline.resume(args.run_dir, force={args.step: set(args.scenes) if args.scenes else None})
        elif args.command == "pick":
            pipeline.pick(args.run_dir, args.scene, args.choice)
        elif args.command == "assemble":
            pipeline.assemble(args.run_dir, accept_factcheck=args.accept_factcheck)
        elif args.command == "publish":
            platforms = args.platforms or settings.publish.platforms
            if "youtube" in platforms and settings.publish.youtube.privacy == "private":
                logger.warning(
                    "YouTube : la vidéo sera privée. Sans audit de votre projet API, elle restera verrouillée "
                    "en privé (voir README, section Publication)."
                )
            pipeline.publish(args.run_dir, platforms, (lambda *_: True) if args.yes else _confirm, force=args.force)
        elif args.command == "auth":
            get_publisher(args.platform, settings).authorize()
        elif args.command == "status":
            print(pipeline.status(args.run_dir))
    except Exception as e:
        logger.opt(exception=settings.log_level.upper() == "DEBUG").error(f"Échec : {e}")
        sys.exit(1)


def _confirm(content: PostContent, platforms: list[str]) -> bool:
    """Show what will be published and ask for an explicit yes."""
    print("\n" + "=" * 60)
    print(f"Vidéo  : {content.video_path} ({content.duration:.1f}s)")
    print(f"Titre  : {content.title}")
    print("Légende :")
    print("  " + content.caption.replace("\n", "\n  "))
    print(f"Plateformes : {', '.join(platforms)}")
    print("=" * 60)
    return input("Publier maintenant ? [o/N] ").strip().lower() in ("o", "oui", "y", "yes")


def _voices(settings: Settings, args: argparse.Namespace) -> None:
    from . import voices

    if args.add:
        voice_id = voices.add_voice(settings, *args.add)
        print(f"Voix ajoutée. Dans .env : ELEVENLABS_VOICE_ID={voice_id}")
        print(f"Pour l'écouter avec vos réglages : video-gen voices --test {voice_id}")
        return
    if args.test:
        sample = voices.voice_sample(settings, args.test, settings.output_dir / "voix", args.text or voices.SAMPLE)
        print(f"Extrait ({settings.voice.elevenlabs_model}) : {sample}")
        return
    found = voices.search_voices(settings, "female" if args.female else "male", args.search, args.count)
    if not found:
        print("Aucune voix trouvée : essayez sans --search")
        return
    print(f"\n{len(found)} voix françaises de la bibliothèque ElevenLabs, les plus utilisées d'abord :\n")
    for n, voice in enumerate(found, 1):
        print(voices.format_voice(n, voice) + "\n")
    print("Écoutez les extraits, ajoutez une voix avec --add, testez-la avec --test, puis mettez son ID dans .env.")


def _suggest(settings: Settings, args: argparse.Namespace) -> None:
    from .theme_suggester import ThemeSuggester

    themes = ThemeSuggester(settings).suggest(count=args.count, seed=args.seed)
    if args.json:
        print(json.dumps({"themes": themes}, ensure_ascii=False, indent=2))
        return
    print(f"\n{len(themes)} thèmes suggérés :\n")
    for i, t in enumerate(themes, 1):
        print(f"{i}. {t.get('title', 'Sans titre')}")
        print(f"   Hook  : {t.get('hook', '')}")
        print(f"   Angle : {t.get('angle', '')}\n")


if __name__ == "__main__":
    main()
