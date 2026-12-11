"""YouTube Data + Analytics, read-only: recent videos of the channel, and the numbers of one video."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import requests

from .models import YOUTUBE_METRICS, Candidate

DATA_API = "https://www.googleapis.com/youtube/v3"
ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2/reports"
TIMEOUT = 30
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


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

    def retention(self, video_id: str, start: str, end: str) -> list[list[float]]:
        """The retention curve if the API gives one for this video (documented without mention of Shorts, so it
        is a single try that nothing depends on): empty on any refusal or empty answer, never an error."""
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
        return _curve(body) if status == 200 else []

    def metrics(self, video_id: str, start: str, end: str) -> dict[str, float | None]:
        """Every metric asked for; one the API does not give (absent, renamed, refused) is None, never an error."""
        status, body = self._query(video_id, YOUTUBE_METRICS, start, end)
        if status == 200:
            return _read(body, YOUTUBE_METRICS)
        if status in (401, 403):
            raise YouTubeError(f"YouTube Analytics refuse la lecture (code {status}) : reconnectez YouTube.")
        # One unknown metric makes the whole query fail (400): ask again one by one.
        result: dict[str, float | None] = {}
        for name in YOUTUBE_METRICS:
            single_status, single = self._query(video_id, (name,), start, end)
            result[name] = _read(single, (name,))[name] if single_status == 200 else None
        return result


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
