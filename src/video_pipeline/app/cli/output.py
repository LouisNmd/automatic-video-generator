"""What each command prints once it is done."""

from __future__ import annotations

import argparse
import json
from typing import Any

from ...workflow.validation import LABELS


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


def print_result(args: argparse.Namespace, result: Any) -> None:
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
                after = scene["after_fr"] if scene["shot"] else f"non proposée : {scene['refused'] or 'scène exclue'}"
                print(f"- scène {scene['index'] + 1} ({scene['reason']}) : {after}")
        print(f"{result['weak']} image(s) à renforcer. Rien n'est appliqué : acceptez dans l'application.")
    elif args.command == "titles" and not args.plan:
        for pair in result["finalists"]:
            note = f"  ({pair['note']})" if pair["note"] else ""
            print(f"- {pair['title'] or '(sans titre)'}  |  miniature : {pair['thumbnail'] or '(aucune)'}{note}")
        print(f"{len(result['refused'])} paire(s) écartée(s) (raisons dans titles.json).")
    elif args.command == "validate":
        for view in result["stages"]:
            note = f" — {view['stale_reason']}" if view.get("stale_reason") else ""
            mark = " (validée de force)" if view.get("forced") else ""
            if view.get("auto"):
                mark = " (fait automatiquement, non relu)"
            print(f"  {view['label']:<13} {view['status']}{mark}{note}")
        if "forced" in result:
            _print_forced(result)
