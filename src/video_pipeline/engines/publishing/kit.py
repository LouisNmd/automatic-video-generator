"""The publishing kit of a video: for each platform the texts to paste, the page to open and the reminders.

Everything is computed from :class:`PostContent` (the script, the credits and the AI disclosure line) without any
network call. A text over a platform's limit gives a French warning, never a block.

Limits and wording checked on 11 December 2026 (to confirm on the platforms, they change):

- YouTube: title 100 characters, description 5,000 (YouTube Help, « Edit video settings » and « Tips for video
  descriptions »).
- TikTok: caption 2,200 UTF-16 units (TikTok for Developers; some sources report 4,000 in the app, the lower
  documented figure is kept).
- Instagram: caption 2,200 characters and 30 hashtags (Meta developer documentation, « IG User Media »).
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .base import PostContent
from .sources import Source

PLATFORMS = ("youtube", "tiktok", "instagram")
PLATFORM_LABELS = {"youtube": "YouTube Shorts", "tiktok": "TikTok", "instagram": "Instagram Reels"}
LIMITS_CHECKED = "11 décembre 2026"

#: Where the video is sent by hand. TikTok's upload page moved to TikTok Studio; check it when it stops working.
UPLOAD_URLS = {
    "youtube": "https://studio.youtube.com",
    "tiktok": "https://www.tiktok.com/tiktokstudio/upload",
    "instagram": "https://www.instagram.com",
}
UPLOAD_HINTS = {
    "youtube": "YouTube Studio : bouton Créer, puis Importer des vidéos.",
    "tiktok": "TikTok Studio : Importer, puis choisir le fichier.",
    "instagram": "Instagram : bouton Créer (+), puis Reel.",
}

#: Domains accepted for the link of a publication and for opening it.
DOMAINS = {
    "youtube": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
}

YOUTUBE_TITLE_LIMIT = 100
YOUTUBE_DESCRIPTION_LIMIT = 5000
TIKTOK_CAPTION_LIMIT = 2200
INSTAGRAM_CAPTION_LIMIT = 2200
INSTAGRAM_HASHTAG_LIMIT = 30


#: How to give ``cover.png`` to each platform. YouTube Help read on 23 December 2026; the two others not verified.
COVER_REMINDERS = {
    "youtube": "Miniature : dans YouTube Studio, ouvrir le Short, « Miniature », importer cover.png "
    "(compte vérifié par téléphone). Image 9:16.",
    "tiktok": "Couverture : sur le site TikTok, modifier la couverture et importer cover.png. "
    "Le profil la recadre en 3:4.",
    "instagram": "Couverture : à l'envoi, modifier la couverture et choisir cover.png. La grille la recadre.",
}


@dataclass
class KitText:
    """One field to paste: its label, its text and its length against the limit of the platform."""

    id: str
    label: str
    text: str
    length: int
    limit: int | None = None


@dataclass
class Reminder:
    """One line of the checklist (a memory aid: nothing blocks and nothing is stored)."""

    id: str
    text: str


@dataclass
class PlatformKit:
    platform: str
    label: str
    upload_url: str
    upload_hint: str
    texts: list[KitText] = field(default_factory=list)
    reminders: list[Reminder] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: How many sources the text holds (#503).
    sources: int = 0


def utf16_length(text: str) -> int:
    """Length in UTF-16 code units, the unit TikTok counts (an emoji is usually 2)."""
    return len(text.encode("utf-16-le")) // 2


def _hashtag_count(content: PostContent) -> int:
    return len(content.hashtags)


def _with_shorts(content: PostContent) -> PostContent:
    """YouTube Shorts: keep ``#shorts`` among the hashtags unless the script already has it."""
    if "shorts" in content.hashtags:
        return content
    return dataclasses.replace(content, hashtags=[*content.hashtags, "shorts"])


def _over(label: str, length: int, limit: int, unit: str = "caractères") -> str:
    return f"{label} : {length} {unit}, la limite est {limit}. Raccourcissez-le avant de coller."


def _ai_reminder(platform: str) -> Reminder:
    if platform == "youtube":
        return Reminder(
            "ai",
            "Déclaration IA : à la question sur le contenu modifié ou synthétique (« Altered content »), répondre Oui.",
        )
    if platform == "tiktok":
        return Reminder(
            "ai", "Déclaration IA : dans les réglages de la publication, activer « Contenu généré par l'IA »."
        )
    return Reminder("ai", "Déclaration IA : avant de partager, activer l'étiquette « Info IA » (« Add AI label »).")


def _sources_block(platform: str, sources: list[Source]) -> str:
    """YouTube makes addresses clickable; elsewhere they are not and the room is counted: the sites only."""
    if not sources:
        return ""
    if platform == "youtube":
        return "Sources :\n" + "\n".join(f"- {s.title} : {s.url}" for s in sources)
    return "Sources : " + ", ".join(s.site for s in sources)


def _fit_sources(content: PostContent, platform: str, sources: list[Source]) -> tuple[PostContent, int]:
    """``content`` with as many sources as the limit allows: they go first, never a mention or a credit."""
    measure = utf16_length if platform == "tiktok" else len
    limit = {"youtube": YOUTUBE_DESCRIPTION_LIMIT, "tiktok": TIKTOK_CAPTION_LIMIT}.get(
        platform, INSTAGRAM_CAPTION_LIMIT
    )
    for n in range(len(sources), 0, -1):
        candidate = dataclasses.replace(content, sources=_sources_block(platform, sources[:n]))
        shown = _with_shorts(candidate) if platform == "youtube" else candidate
        if measure(shown.caption) <= limit:
            return candidate, n
    return content, 0


def build_kit(content: PostContent, platform: str, sources: list[Source] | None = None) -> PlatformKit:
    """The kit of one platform."""
    if platform not in PLATFORMS:
        raise ValueError(f"Plateforme inconnue : {platform}")
    kit = PlatformKit(platform, PLATFORM_LABELS[platform], UPLOAD_URLS[platform], UPLOAD_HINTS[platform])
    content, kit.sources = _fit_sources(content, platform, sources or [])
    if sources and kit.sources < len(sources):
        kit.warnings.append(f"Sources : {len(sources) - kit.sources} retirée(s) faute de place.")
    common = [
        _ai_reminder(platform),
        Reminder("format", "Format vertical 9:16, visibilité « Public »."),
        Reminder("cover", COVER_REMINDERS[platform]),
    ]
    if platform == "youtube":
        title = content.title.strip()
        description = _with_shorts(content).caption
        kit.texts = [
            KitText("title", "Titre", title, len(title), YOUTUBE_TITLE_LIMIT),
            KitText("description", "Description", description, len(description), YOUTUBE_DESCRIPTION_LIMIT),
        ]
        if len(title) > YOUTUBE_TITLE_LIMIT:
            kit.warnings.append(_over("Le titre", len(title), YOUTUBE_TITLE_LIMIT))
        if len(description) > YOUTUBE_DESCRIPTION_LIMIT:
            kit.warnings.append(_over("La description", len(description), YOUTUBE_DESCRIPTION_LIMIT))
        kit.reminders = [
            *common,
            Reminder("kids", "Public : répondre « Non, ce contenu n'est pas conçu pour les enfants »."),
        ]
        return kit
    caption = content.caption
    if platform == "tiktok":
        length = utf16_length(caption)
        kit.texts = [KitText("caption", "Légende", caption, length, TIKTOK_CAPTION_LIMIT)]
        if length > TIKTOK_CAPTION_LIMIT:
            kit.warnings.append(_over("La légende", length, TIKTOK_CAPTION_LIMIT, "unités (emojis comptés double)"))
    else:
        length = len(caption)
        kit.texts = [KitText("caption", "Légende", caption, length, INSTAGRAM_CAPTION_LIMIT)]
        if length > INSTAGRAM_CAPTION_LIMIT:
            kit.warnings.append(_over("La légende", length, INSTAGRAM_CAPTION_LIMIT))
        if _hashtag_count(content) > INSTAGRAM_HASHTAG_LIMIT:
            kit.warnings.append(
                f"{_hashtag_count(content)} hashtags, Instagram en accepte {INSTAGRAM_HASHTAG_LIMIT} au plus."
            )
    kit.reminders = common
    return kit


def build_kits(
    content: PostContent, sources: list[Source] | None = None, without: tuple[str, ...] = ()
) -> list[PlatformKit]:
    """``without``: the platforms whose texts take no source (already published without them)."""
    return [build_kit(content, p, None if p in without else sources) for p in PLATFORMS]


def check_link(platform: str, url: str) -> str:
    """The link of a publication, trimmed, or a French ``ValueError``.

    It has to be ``https://`` on the platform's own domain: it is shown as a link and opened in the browser.
    """
    if platform not in DOMAINS:
        raise ValueError(f"Plateforme inconnue : {platform}")
    url = url.strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    domains = DOMAINS[platform]
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or not any(host == d or host.endswith("." + d) for d in domains)
    ):
        raise ValueError(
            f"Ce lien n'est pas une adresse https:// de {PLATFORM_LABELS[platform]} "
            f"({' ou '.join(domains)}) : collez le lien de la publication."
        )
    return url


def allowed_to_open(url: str, links: list[str] | None = None) -> bool:
    """Whether ``url`` may be opened in the browser: the upload pages, and the recorded links of publications."""
    url = url.strip()
    if url in UPLOAD_URLS.values():
        return True
    return any(url == known for known in links or [])
