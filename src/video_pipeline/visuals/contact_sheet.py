"""``visuals/contact_sheet.html``: the cast and every key frame, to review before animating."""

from __future__ import annotations

import html
from pathlib import Path

from ..script_models import Script
from .models import MANUAL, ImageEntry, VisualsIndex

CONTACT_SHEET = "contact_sheet.html"

_STYLE = """
body{font:15px/1.45 -apple-system,system-ui,sans-serif;margin:0;background:#f4f2ee;color:#1d1d1b}
header{padding:24px 32px;background:#1d1d1b;color:#f4f2ee}header h1{margin:0 0 8px;font-size:22px}
header code{background:#333;padding:2px 6px;border-radius:4px}header p{margin:4px 0}
h2{margin:0;padding:20px 32px 0;font-size:18px}
.cast{display:flex;flex-wrap:wrap;gap:20px;padding:16px 32px 24px;border-bottom:1px solid #ddd8cf}
.member{width:180px;font-size:13px;color:#444}.member img{width:180px;aspect-ratio:9/16;object-fit:cover;
border-radius:8px;background:#ccc}.member b{display:block;font-size:15px;color:#1d1d1b;margin-top:6px}
.scene{display:grid;grid-template-columns:220px 1fr;gap:24px;padding:24px 32px;border-bottom:1px solid #ddd8cf}
.scene>img{width:220px;aspect-ratio:9/16;object-fit:cover;border-radius:8px;background:#ccc}
.text{font-size:18px;font-weight:600;margin:0 0 6px}.shot{color:#555;margin:0 0 8px}
.badge{display:inline-block;padding:2px 8px;border-radius:99px;font-size:13px;margin-right:6px;background:#e3dbf6}
.manual{background:#d8efd9}.missing{background:#fbe3c4}
details{font-size:12px;color:#777;margin-top:8px}.cmd{font-family:ui-monospace,monospace;font-size:12px;color:#777}
"""


def _img(entry: ImageEntry | None, alt: str) -> str:
    if entry is None:
        return f"<img alt='{html.escape(alt)} : aucune image'>"
    version = (entry.sha256 or "")[:8]
    return f"<img src='{html.escape(entry.file)}?v={version}' alt='{html.escape(alt)}'>"


def _badge(entry: ImageEntry | None) -> str:
    if entry is None:
        return "<span class='badge missing'>Aucune image</span>"
    if entry.kind == MANUAL:
        return "<span class='badge manual'>Déposée à la main</span>"
    return "<span class='badge'>Générée par IA</span>"


def write_contact_sheet(output_dir: Path, script: Script, index: VisualsIndex, style: str) -> Path:
    run = html.escape(str(output_dir.parent))
    parts = [
        "<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>Planche contact</title>",
        f"<style>{_STYLE}</style></head><body><header><h1>Planche contact : {html.escape(script.title)}</h1>",
        "<p>Vérifiez que chaque image clé montre ce que dit la voix, et que les personnages restent les mêmes "
        "d'un plan à l'autre. Ces images sont les premières images des clips animés.</p>",
        f"<p><code>video-gen regenerate {run} visuals --scene 3</code> redessine la scène 3 ;</p>",
        "<p>ou modifiez <code>shot</code> (scène) ou <code>look</code> (personnage) dans script.json, ou déposez "
        "votre image en <code>visuals/scene_03.png</code> ou <code>visuals/cast/ID.png</code>, puis "
        f"<code>video-gen resume {run}</code>.</p>",
        "<p>Pour redessiner un personnage, supprimez son image dans <code>visuals/cast/</code> : les plans où il "
        "apparaît seront redessinés avec la nouvelle.</p></header>",
        "<h2>Personnages</h2><div class='cast'>",
    ]
    for member in script.cast:
        entry = index.cast.get(member.id)
        real = " · personne réelle" if member.real_person else ""
        parts.append(
            f"<div class='member'>{_img(entry, member.name)}<b>{html.escape(member.name)}</b>"
            f"<span class='cmd'>{html.escape(member.id)}{real}</span> {_badge(entry)}"
            f"<div>{html.escape(member.look)}</div></div>"
        )
    parts.append("</div><h2>Plans</h2>")
    names = {member.id: member.name for member in script.cast}
    for i, scene in enumerate(script.scenes):
        entry = index.scenes.get(str(i))
        who = ", ".join(names.get(c, c) for c in scene.shot.characters) or "aucun personnage"
        parts.append(f"<section class='scene'>{_img(entry, f'scène {i}')}<div>")
        parts.append(f"<p class='text'>{i}. {html.escape(scene.text)}</p>")
        parts.append(
            f"<p class='shot'><b>{html.escape(scene.beat)}</b> · {html.escape(scene.shot.camera)} · "
            f"{html.escape(who)}<br>{html.escape(scene.shot.action)} — {html.escape(scene.shot.light)}</p>"
        )
        parts.append(_badge(entry))
        if entry and entry.prompt:
            parts.append(f"<details><summary>Prompt envoyé</summary>{html.escape(entry.prompt)}</details>")
        parts.append("</div></section>")
    parts.append(f"<details style='padding:16px 32px'><summary>Style</summary>{html.escape(style)}</details>")
    parts.append("</body></html>")
    path = output_dir / CONTACT_SHEET
    path.write_text("\n".join(parts), encoding="utf-8")
    return path
