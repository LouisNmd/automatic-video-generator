"""One reading of the statistics of a run: who is connected, which video, which numbers (ticket #103).

No network call happens here unless :func:`refresh` is called, and it is called only by a click on « Actualiser »
or by opening the page of a published run (never by a background task). The only writes are to ``stats.json``.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

import requests

from .. import run_state as rs
from ..captions import printable_title
from ..run_lock import run_lock
from ..run_state import RunState
from . import google_auth, match
from .google_auth import AuthError, AuthExpired
from .instagram import InstagramError, InstagramStats, InstagramTokenExpired, ProAccountRequired
from .models import METRICS, PLATFORMS, Candidate, PlatformStats, RunStats
from .youtube import YouTubeError, YouTubeStats, video_id_from_url

#: Opening the page of a run does not read again a reading made less than this long ago.
FRESH = timedelta(minutes=15)
CLIENT = "YOUTUBE_STATS_CLIENT"
YOUTUBE_TOKEN = "YOUTUBE_STATS_TOKEN"
INSTAGRAM_TOKEN = "INSTAGRAM_ACCESS_TOKEN"
SECRET_NAMES = (CLIENT, YOUTUBE_TOKEN, INSTAGRAM_TOKEN)


class Secrets(Protocol):
    """Where the credentials live (the macOS keychain in the app)."""

    def get(self, name: str) -> str: ...


def run_texts(run_dir: Path) -> list[str]:
    """The title (without its emoji) and the description of the run, to recognise its video."""
    try:
        script = json.loads((run_dir / rs.SCRIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(script, dict):
        return []
    return [printable_title(str(script.get("title") or "")), str(script.get("description") or "")]


def is_fresh(entry: PlatformStats, now: datetime) -> bool:
    when = match.parse_time(entry.fetched_at) if entry.fetched_at else None
    return entry.status == "ok" and when is not None and now - when < FRESH


def refresh(
    run_dir: Path,
    secrets: Secrets,
    session: requests.Session,
    *,
    force: bool = True,
    now: datetime | None = None,
) -> RunStats:
    """Read again the platforms where the run was marked as published, and write ``stats.json`` (under the lock).

    ``force`` False (the page was just opened): a platform read less than :data:`FRESH` ago is left alone.
    """
    now = now or datetime.now().astimezone()
    state = RunState.load(run_dir)
    with run_lock(run_dir, "stats"):
        stats = RunStats.load(run_dir)
        for platform in PLATFORMS:
            published = state.published.get(platform)
            if published is None:
                continue
            entry = stats.platforms.get(platform) or PlatformStats()
            if not force and is_fresh(entry, now):
                continue
            stats.platforms[platform] = _read(run_dir, state, platform, published.url, entry, secrets, session, now)
        stats.save(run_dir)
    return stats


def choose_video(run_dir: Path, platform: str, video_id: str) -> PlatformStats:
    """The user picked the video in the list: remember it (no network). Under the lock."""
    if platform not in PLATFORMS:
        raise ValueError(f"Plateforme inconnue : {platform}")
    with run_lock(run_dir, "stats"):
        stats = RunStats.load(run_dir)
        entry = stats.platforms.get(platform) or PlatformStats()
        known = {c.id: c for c in entry.candidates}
        if video_id not in known:
            raise ValueError("Cette vidéo ne fait pas partie de la liste proposée : actualisez d'abord.")
        chosen = known[video_id]
        stats.platforms[platform] = entry.model_copy(
            update={"video_id": video_id, "url": chosen.url, "chosen": True, "status": "not_fetched", "message": ""}
        )
        stats.save(run_dir)
    return stats.platforms[platform]


def _read(
    run_dir: Path,
    state: RunState,
    platform: str,
    link: str,
    previous: PlatformStats,
    secrets: Secrets,
    session: requests.Session,
    now: datetime,
) -> PlatformStats:
    """One platform. Every failure becomes a status with a French sentence: a reading never raises."""
    fresh = PlatformStats(video_id=previous.video_id, url=previous.url, chosen=previous.chosen)
    try:
        if platform == "youtube":
            return _youtube(run_dir, state, link, fresh, secrets, session, now)
        return _instagram(run_dir, state, link, fresh, secrets, session, now)
    except (AuthExpired, InstagramTokenExpired) as e:
        return fresh.model_copy(update={"status": "expired", "message": str(e)})
    except ProAccountRequired as e:
        return fresh.model_copy(update={"status": "pro_required", "message": str(e)})
    except (AuthError, YouTubeError, InstagramError) as e:
        return fresh.model_copy(update={"status": "error", "message": str(e)})
    except requests.RequestException:
        return fresh.model_copy(
            update={"status": "error", "message": "Le réseau est inaccessible : réessayez avec « Actualiser »."}
        )


#: YouTube Analytics counts its days in Pacific time: a day not yet started there is not asked for.
YOUTUBE_ZONE = ZoneInfo("America/Los_Angeles")
#: Days YouTube takes to publish the detailed figures of a video (48 to 72 hours).
ANALYTICS_DELAY = 3


def _published(state: RunState, platform: str, found: Candidate | None) -> datetime:
    """When the video went online: the platform's own date, else the mark of the user, else the run's creation."""
    when = match.parse_time(found.published_at) if found and found.published_at else None
    mark = state.published.get(platform)
    return (
        when
        or (match.parse_time(mark.at) if mark else None)
        or match.parse_time(state.created_at)
        or datetime.now().astimezone()
    )


def _window(published: datetime, now: datetime) -> tuple[str, str]:
    """``(startDate, endDate)`` in YouTube's own calendar (Pacific time), the end never before the start."""
    start = published.astimezone(YOUTUBE_ZONE).date()
    end = max(now.astimezone(YOUTUBE_ZONE).date(), start)
    return start.isoformat(), end.isoformat()


def _fr_date(day: date) -> str:
    return day.strftime("%d/%m")


def _youtube(
    run_dir: Path,
    state: RunState,
    link: str,
    entry: PlatformStats,
    secrets: Secrets,
    session: requests.Session,
    now: datetime,
) -> PlatformStats:
    client_text, token_text = secrets.get(CLIENT), secrets.get(YOUTUBE_TOKEN)
    if not client_text or not token_text:
        return entry.model_copy(update={"status": "disconnected", "message": "YouTube n'est pas connecté (Réglages)."})
    try:
        client = google_auth.parse_client(client_text)
        refresh_token = str(json.loads(token_text)["refresh_token"])
    except (ValueError, KeyError, TypeError):
        return entry.model_copy(
            update={"status": "disconnected", "message": "La connexion YouTube est abîmée : reconnectez YouTube."}
        )
    access = google_auth.refresh_access_token(session, client, refresh_token)
    api = YouTubeStats(session, access)
    found: Candidate | None = None
    candidates: list[Candidate] = []
    video_id = entry.video_id if entry.chosen else video_id_from_url(link)
    if not video_id:
        candidates = api.recent_videos()
        found, candidates = match.pick(
            candidates,
            run_texts(run_dir),
            match.parse_time(state.created_at),
            match.parse_time(state.published["youtube"].at),
        )
        video_id = found.id if found else ""
    if not video_id:
        return _ambiguous(entry, candidates)
    url = found.url if found else entry.url or f"https://www.youtube.com/shorts/{video_id}"
    published = _published(state, "youtube", found)
    start, end = _window(published, now)
    live = api.live(video_id)
    analytics = api.analytics(video_id, start, end)
    curve, curve_reason = api.retention_read(video_id, start, end)
    available = (published + timedelta(days=ANALYTICS_DELAY)).astimezone(YOUTUBE_ZONE).date()
    young = now.astimezone(YOUTUBE_ZONE).date() < available
    missing: dict[str, str] = {}
    empty_reason = (
        f"YouTube publie ces chiffres 48 à 72 h après la publication : disponibles vers le {_fr_date(available)}."
        if young
        else "YouTube ne publie pas ces chiffres (trafic sous son seuil de confidentialité, ou pas encore traité)."
    )
    for name in METRICS["youtube"]:
        if analytics.values.get(name) is not None:
            continue
        missing[name] = analytics.reasons.get(name) or analytics.blocked or empty_reason
    for name, reason in live.reasons.items():
        missing[f"live_{name}"] = reason
    done = _ok(entry, video_id, url, analytics.values, now, "youtube")
    note = ""
    if not curve:
        note = analytics.blocked or (empty_reason if curve_reason == "empty" else curve_reason)
    got_live = any(v is not None for v in live.values.values())
    got_analytics = any(v is not None for v in analytics.values.values())
    if not got_live and not got_analytics:
        message = live.blocked or analytics.blocked or empty_reason
    elif not got_analytics:
        message = (
            f"Chiffres détaillés en cours de traitement par YouTube (disponibles vers le {_fr_date(available)})."
            if young and not analytics.blocked
            else analytics.blocked or empty_reason
        )
    else:
        message = ""
    return done.model_copy(
        update={
            "message": message,
            "live": live.values,
            "live_fetched_at": now.isoformat(timespec="seconds") if live.values else "",
            "missing": missing,
            "retention": curve,
            "retention_note": note,
        }
    )


def _instagram(
    run_dir: Path,
    state: RunState,
    link: str,
    entry: PlatformStats,
    secrets: Secrets,
    session: requests.Session,
    now: datetime,
) -> PlatformStats:
    token = secrets.get(INSTAGRAM_TOKEN)
    if not token:
        return entry.model_copy(
            update={"status": "disconnected", "message": "Instagram n'est pas connecté (Réglages)."}
        )
    api = InstagramStats(session, token)
    api.check_account()
    reels = api.recent_reels()
    found: Candidate | None = None
    candidates: list[Candidate] = reels
    media_id = entry.video_id if entry.chosen else ""
    if not media_id and link:
        stem = link.rstrip("/").rsplit("/", 1)[-1]
        found = next((r for r in reels if stem and r.url.rstrip("/").endswith("/" + stem)), None)
        media_id = found.id if found else ""
    if not media_id:
        found, candidates = match.pick(
            reels,
            run_texts(run_dir),
            match.parse_time(state.created_at),
            match.parse_time(state.published["instagram"].at),
        )
        media_id = found.id if found else ""
    if not media_id:
        return _ambiguous(entry, candidates)
    url = found.url if found else entry.url or link
    values, reasons = api.insights(media_id)
    done = _ok(entry, media_id, url, values, now, "instagram")
    return done.model_copy(update={"missing": {k: v for k, v in reasons.items() if values.get(k) is None}})


def _ambiguous(entry: PlatformStats, candidates: list[Candidate]) -> PlatformStats:
    message = (
        "Plusieurs vidéos récentes pourraient correspondre : cliquez sur la bonne."
        if candidates
        else "Aucune vidéo récente trouvée : publiez-la, puis actualisez."
    )
    return entry.model_copy(
        update={"status": "ambiguous" if candidates else "not_found", "message": message, "candidates": candidates}
    )


def _ok(
    entry: PlatformStats, video_id: str, url: str, values: dict[str, float | None], now: datetime, platform: str
) -> PlatformStats:
    metrics = {name: values.get(name) for name in METRICS[platform]}
    return entry.model_copy(
        update={
            "status": "ok",
            "message": "",
            "video_id": video_id,
            "url": url,
            "fetched_at": now.isoformat(timespec="seconds"),
            "metrics": metrics,
            "candidates": [],
        }
    )
