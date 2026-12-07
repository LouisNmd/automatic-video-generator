"""``visuals/contact_sheet.html``: every scene's image, why it was chosen, and the alternatives."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from ..script_models import visual_plan
from .models import AI, ARCHIVE, MANUAL, REUSE, WEAK, VisualEntry

CONTACT_SHEET = "contact_sheet.html"

_BADGES = {
    ARCHIVE: ("Archive", "ok"),
    WEAK: ("Peu pertinente", "warn"),
    REUSE: ("Image d'une autre scène, recadrée", "warn"),
    AI: ("Image IA", "ai"),
    MANUAL: ("Déposée à la main", "ok"),
}

_STYLE = """
body{font:15px/1.45 -apple-system,system-ui,sans-serif;margin:0;background:#f4f2ee;color:#1d1d1b}
header{padding:24px 32px;background:#1d1d1b;color:#f4f2ee}header h1{margin:0 0 8px;font-size:22px}
header code{background:#333;padding:2px 6px;border-radius:4px}header p{margin:4px 0}
.scene{display:grid;grid-template-columns:220px 1fr;gap:24px;padding:24px 32px;border-bottom:1px solid #ddd8cf}
.scene>img{width:220px;aspect-ratio:9/16;object-fit:cover;border-radius:8px;background:#ccc}
.text{font-size:18px;font-weight:600;margin:0 0 6px}.plan{color:#666;margin:0 0 10px}
.badge{display:inline-block;padding:2px 8px;border-radius:99px;font-size:13px;margin-right:6px}
.ok{background:#d8efd9}.warn{background:#fbe3c4}.ai{background:#e3dbf6}
.meta{font-size:13px;color:#555;margin:8px 0}.meta a{color:#555}
.alts{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px}
.alt{width:120px;font-size:12px;color:#444}.alt img{width:120px;height:120px;object-fit:cover;border-radius:6px}
.alt.chosen img{outline:3px solid #2a7d3b}.cmd{font-family:ui-monospace,monospace;font-size:12px;color:#777}
"""


def write_contact_sheet(
    output_dir: Path, scenes: list[dict[str, Any]], index: dict[str, VisualEntry], ai_available: bool
) -> Path:
    run = html.escape(str(output_dir.parent))
    parts = [
        "<!DOCTYPE html><html lang='fr'><head><meta charset='utf-8'><title>Planche contact</title>",
        f"<style>{_STYLE}</style></head><body><header><h1>Planche contact des images</h1>",
        "<p>Chaque image doit montrer ce que dit la voix à ce moment-là. Pour en changer :</p>",
        f"<p><code>video-gen pick {run} SCÈNE N</code> prend la proposition n°N</p>",
        f"<p><code>video-gen pick {run} SCÈNE ia</code> génère une image IA</p>" if ai_available else "",
        f"<p><code>video-gen regenerate {run} visuals --scene SCÈNE</code> relance une recherche, ou modifiez "
        "<code>visual</code> dans script.json, ou déposez votre image en <code>visuals/scene_03.jpg</code>.</p>",
        "<p>Puis relancez <code>video-gen assemble</code>.</p></header>",
    ]
    used = {e.key: int(k) for k, e in index.items() if e.key and int(k) < len(scenes)}
    for i, scene in enumerate(scenes):
        entry = index.get(str(i))
        plan = visual_plan(scene)
        version = (entry.sha256 or "")[:8] if entry else ""
        image = f"{html.escape(entry.file)}?v={version}" if entry else ""
        parts.append("<section class='scene'>")
        parts.append(f"<img src='{image}' alt='scène {i}'>" if image else "<img alt='aucune image'>")
        parts.append("<div>")
        parts.append(f"<p class='text'>{i}. {html.escape(scene.get('text', ''))}</p>")
        parts.append(f"<p class='plan'>Attendu : {html.escape(plan.description)}</p>")
        if entry is None:
            parts.append("<span class='badge warn'>Aucune image</span>")
        else:
            label, css = _BADGES.get(entry.kind, (entry.kind, "warn"))
            if entry.kind == REUSE and entry.reused_from is not None:
                label += f" ({entry.reused_from})"
            parts.append(f"<span class='badge {css}'>{html.escape(label)}</span>")
            if entry.score is not None:
                parts.append(f"<span class='badge {'ok' if entry.kind == ARCHIVE else 'warn'}'>{entry.score}/10</span>")
            details = [entry.reason, entry.title, entry.date, entry.author, entry.license]
            meta = " · ".join(html.escape(d) for d in details if d)
            if entry.source_url:
                meta += f" · <a href='{html.escape(entry.source_url)}'>{html.escape(entry.source)}</a>"
            parts.append(f"<p class='meta'>{meta}</p>")
            parts.append(_alternatives(entry, {k: j for k, j in used.items() if j != i}))
        parts.append("</div></section>")
    parts.append("</body></html>")
    path = output_dir / CONTACT_SHEET
    path.write_text("\n".join(p for p in parts if p), encoding="utf-8")
    return path


def _alternatives(entry: VisualEntry, used_elsewhere: dict[str, int]) -> str:
    if not entry.candidates:
        return ""
    items = []
    for n, scored in enumerate(entry.candidates, 1):
        candidate = scored.candidate
        chosen = " chosen" if entry.key == candidate.key else ""
        elsewhere = used_elsewhere.get(candidate.key)
        note = f"<div class='cmd'>déjà en scène {elsewhere}</div>" if elsewhere is not None else ""
        score = f"{scored.score}/10 · " if scored.score is not None else ""
        caption = html.escape(f"{score}{scored.reason or candidate.title}"[:90])
        link = html.escape(candidate.page_url or candidate.download_url)
        thumb = html.escape(scored.thumb)
        items.append(
            f"<div class='alt{chosen}'><a href='{link}'><img src='{thumb}' alt='{n}'></a>"
            f"<div><b>n°{n}</b> {caption}</div><div class='cmd'>{html.escape(candidate.source)}</div>{note}</div>"
        )
    return "<div class='alts'>" + "".join(items) + "</div>"
