"""YouTube Data + Analytics, read-only: recent videos of the channel, and the numbers of one video."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

from .google_auth import AuthExpired
from .models import YOUTUBE_METRICS, Candidate

DATA_API = "https://www.googleapis.com/youtube/v3"
ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2/reports"
TIMEOUT = 30
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


#: Where to turn an API on in a Google Cloud project.
LIBRARY_URL = "https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com"
DATA_LIBRARY_URL = "https://console.cloud.google.com/apis/library/youtube.googleapis.com"
_NOT_ENABLED = ("accessnotconfigured", "servicedisabled", "api has not been used", "is disabled", "not enabled")
_QUOTA = ("quotaexceeded", "ratelimitexceeded", "dailylimitexceeded", "userratelimitexceeded", "quota")


class YouTubeError(RuntimeError):
    """The API refused or answered something unusable (French message)."""


def video_id_from_url(url: str) -> str:
    """The video id in a YouTube link (watch, shorts, youtu.be), or an empty string."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        parts = [p for p in parsed.path.split("/") if p]
        if parts[:1] in (["shorts"], ["embed"], ["live"]) and len(parts) > 1:
            candidate = parts[1]
        else:
            candidate = (parse_qs(parsed.query).get("v") or [""])[0]
    else:
        return ""
    return candidate if _VIDEO_ID.match(candidate) else ""


def google_error(body: dict[str, Any]) -> tuple[str, str]:
    """``(reason, message)`` of a Google error body (lower-cased reason), empty strings when there are none.

    Only the error text is read: the access token is never part of it, and is never logged or returned here.
    """
    error = body.get("error")
    if not isinstance(error, dict):
        return "", ""
    reasons = [str(e.get("reason") or "") for e in error.get("errors") or [] if isinstance(e, dict)]
    return " ".join(reasons).lower(), str(error.get("message") or "")


def refusal(status: int, body: dict[str, Any], api: str) -> str:
    """The French reason for a refused request (``api``: the name of the API, to name the one to enable)."""
    reason, message = google_error(body)
    text = f"{reason} {message}".lower()
    if status == 403 and any(marker in text for marker in _NOT_ENABLED):
        library = LIBRARY_URL if "analytics" in api.lower() else DATA_LIBRARY_URL
        return f"Activez « {api} » dans votre projet Google Cloud ({library}), puis actualisez."
    if status in (403, 429) and any(marker in text for marker in _QUOTA):
        return "Quota YouTube dépassé : réessayez demain."
    detail = f" : {message}" if message else ""
    return f"YouTube a refusé cette lecture (code {status}){detail}"


@dataclass
class Analytics:
    """What YouTube Analytics gave for one video, and why anything is missing."""

    values: dict[str, float | None] = field(default_factory=dict)
    #: A reason for each metric the API refused, by name.
    reasons: dict[str, str] = field(default_factory=dict)
    #: One refusal that holds for every metric (API not enabled, quota…).
    blocked: str = ""
    #: The API answered without any row: nothing is published yet for these days.
    empty: bool = False


@dataclass
class Live:
    """The live numbers of the Data API."""

    values: dict[str, float | None] = field(default_factory=dict)
    reasons: dict[str, str] = field(default_factory=dict)
    #: The video was not found with this id (or the API refused: ``blocked`` says why).
    blocked: str = ""


class YouTubeStats:
    def __init__(self, session: requests.Session, access_token: str) -> None:
        self.session = session
        self.headers = {"Authorization": f"Bearer {access_token}"}

    def _get(self, url: str, params: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        reply = self.session.get(url, params=params, headers=self.headers, timeout=TIMEOUT)
        try:
            body = reply.json()
        except ValueError:
            body = {}
        return reply.status_code, body if isinstance(body, dict) else {}

    def recent_videos(self, limit: int = 30) -> list[Candidate]:
        """The latest uploads of the channel (the playlist of uploads of ``mine``)."""
        status, channels = self._get(f"{DATA_API}/channels", {"part": "contentDetails", "mine": "true"})
        if status != 200:
            raise YouTubeError(f"YouTube a refusé la liste de la chaîne (code {status}).")
        items = channels.get("items") or []
        uploads = ((items[0] if items else {}).get("contentDetails") or {}).get("relatedPlaylists", {}).get("uploads")
        if not uploads:
            raise YouTubeError("Aucune chaîne YouTube n'est liée à ce compte Google.")
        status, playlist = self._get(
            f"{DATA_API}/playlistItems", {"part": "snippet,contentDetails", "playlistId": uploads, "maxResults": limit}
        )
        if status != 200:
            raise YouTubeError(f"YouTube a refusé la liste des vidéos récentes (code {status}).")
        found: list[Candidate] = []
        for item in playlist.get("items") or []:
            snippet, details = item.get("snippet") or {}, item.get("contentDetails") or {}
            video = str(details.get("videoId") or "")
            if video:
                found.append(
                    Candidate(
                        id=video,
                        title=str(snippet.get("title") or ""),
                        published_at=str(details.get("videoPublishedAt") or snippet.get("publishedAt") or ""),
                        url=f"https://www.youtube.com/shorts/{video}",
                    )
                )
        return found

    def _query(self, video_id: str, metrics: tuple[str, ...], start: str, end: str) -> tuple[int, dict[str, Any]]:
        return self._get(
            ANALYTICS_API,
            {
                "ids": "channel==MINE",
                "startDate": start,
                "endDate": end,
                "metrics": ",".join(metrics),
                "filters": f"video=={video_id}",
            },
        )

    def retention_read(self, video_id: str, start: str, end: str) -> tuple[list[list[float]], str]:
        """The retention curve and, when it is empty, why (a single try that nothing depends on: never an error
        but an expired token)."""
        status, body = self._get(
            ANALYTICS_API,
            {
                "ids": "channel==MINE",
                "startDate": start,
                "endDate": end,
                "metrics": "audienceWatchRatio",
                "dimensions": "elapsedVideoTimeRatio",
                "filters": f"video=={video_id}",
            },
        )
        if status == 401:
            raise AuthExpired("YouTube a refusé l'accès : reconnectez YouTube.")
        if status != 200:
            if status in (403, 429):
                return [], refusal(status, body, "YouTube Analytics API")
            return [], "YouTube ne fournit pas la courbe de rétention de ce Short."
        curve = _curve(body)
        return curve, "" if curve else "empty"

    def retention(self, video_id: str, start: str, end: str) -> list[list[float]]:
        """Just the curve of :meth:`retention_read` (empty on any refusal or empty answer)."""
        return self.retention_read(video_id, start, end)[0]

    def live(self, video_id: str) -> Live:
        """Views, likes and comments from the Data API (1 quota unit, at once). Raises only for a bad token."""
        status, body = self._get(f"{DATA_API}/videos", {"part": "statistics", "id": video_id})
        if status == 401:
            raise AuthExpired("YouTube a refusé l'accès : reconnectez YouTube.")
        if status != 200:
            return Live(blocked=refusal(status, body, "YouTube Data API v3"))
        items = body.get("items") or []
        if not items:
            return Live(blocked="YouTube ne trouve pas cette vidéo (supprimée, privée ou autre chaîne).")
        stats = (items[0] or {}).get("statistics") or {}
        live = Live()
        for name, key, hidden in (
            ("views", "viewCount", "YouTube ne donne pas le nombre de vues de cette vidéo."),
            ("likes", "likeCount", "Les « j'aime » de cette vidéo sont masqués."),
            ("comments", "commentCount", "Les commentaires sont désactivés ou masqués sur cette vidéo."),
        ):
            try:
                live.values[name] = float(stats[key])
            except (KeyError, TypeError, ValueError):
                live.values[name] = None
                live.reasons[name] = hidden
        return live

    def analytics(self, video_id: str, start: str, end: str) -> Analytics:
        """Every metric asked for, with the reason of each one that is missing (never an error but an expired token)."""
        result = Analytics(values={name: None for name in YOUTUBE_METRICS})
        status, body = self._query(video_id, YOUTUBE_METRICS, start, end)
        if status == 200:
            result.values = _read(body, YOUTUBE_METRICS)
            result.empty = not body.get("rows")
            return result
        if status == 401:
            raise AuthExpired("YouTube a refusé l'accès : reconnectez YouTube.")
        if status in (403, 429):
            result.blocked = refusal(status, body, "YouTube Analytics API")
            return result
        # One unknown metric makes the whole query fail (400): ask again one by one.
        asked_empty = 0
        for name in YOUTUBE_METRICS:
            single_status, single = self._query(video_id, (name,), start, end)
            if single_status == 200:
                result.values[name] = _read(single, (name,))[name]
                asked_empty += 0 if single.get("rows") else 1
            elif single_status == 401:
                raise AuthExpired("YouTube a refusé l'accès : reconnectez YouTube.")
            elif single_status in (403, 429):
                result.blocked = refusal(single_status, single, "YouTube Analytics API")
                return result
            else:
                _, message = google_error(single)
                suffix = f" ({message})" if message else ""
                result.reasons[name] = f"YouTube ne fournit pas cette mesure pour ce Short{suffix}."
        result.empty = asked_empty == len(YOUTUBE_METRICS) - len(result.reasons)
        return result

    def metrics(self, video_id: str, start: str, end: str) -> dict[str, float | None]:
        """Just the values of :meth:`analytics` (a metric the API does not give is None)."""
        return self.analytics(video_id, start, end).values


def _curve(body: dict[str, Any]) -> list[list[float]]:
    """``[[elapsedVideoTimeRatio, audienceWatchRatio], …]`` from an Analytics answer; empty when there is none."""
    headers = [str(h.get("name")) for h in body.get("columnHeaders") or [] if isinstance(h, dict)]
    if "elapsedVideoTimeRatio" not in headers or "audienceWatchRatio" not in headers:
        return []
    x, y = headers.index("elapsedVideoTimeRatio"), headers.index("audienceWatchRatio")
    points: list[list[float]] = []
    for row in body.get("rows") or []:
        if isinstance(row, list) and len(row) > max(x, y) and all(isinstance(row[i], int | float) for i in (x, y)):
            points.append([float(row[x]), float(row[y])])
    return points


def _read(body: dict[str, Any], names: tuple[str, ...]) -> dict[str, float | None]:
    """Columns → values of the first row; no row (a video not yet counted) gives None for each."""
    headers = [str(h.get("name")) for h in body.get("columnHeaders") or [] if isinstance(h, dict)]
    rows = body.get("rows") or []
    row = rows[0] if rows and isinstance(rows[0], list) else []
    by_name = dict(zip(headers, row, strict=False))
    out: dict[str, float | None] = {}
    for name in names:
        value = by_name.get(name)
        out[name] = float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None
    return out
