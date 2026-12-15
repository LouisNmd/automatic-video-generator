"""The statistics in the app (ticket #103): connections, the reading of a run, the list of published videos.

Everything the engine does without the network is plain file reading; the network is used only by
``POST …/stats/refresh`` (the button) and by the page of a published run asking for it once (not read again within
15 minutes). The credentials are in the keychain and never go back to the front.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ..review import load_timeline
from ..run_lock import RunLockedError
from ..run_state import SCRIPT, RunState
from ..stats import google_auth, service
from ..stats.engaged import stayed_estimate
from ..stats.models import METRICS, PLATFORMS, PlatformStats, RunStats
from ..stats.reach import average_seconds, reached_scene
from ..stats.variants import COMPARED, MIN_VIDEOS, VALUE_LABELS, compare
from ..stats.variants import LABELS as VARIANT_LABELS
from . import keys as keystore
from .runs import list_runs


class Vault:
    """The statistics credentials, in the macOS keychain (``service.Secrets``)."""

    def get(self, name: str) -> str:
        return keystore.get_key(name)


class Connection(BaseModel):
    """What the Réglages screen shows for one platform."""

    #: ``unset`` (nothing yet), ``ready`` (client file given, YouTube only), ``connecting``, ``connected``.
    state: Literal["unset", "ready", "connecting", "connected"] = "unset"
    note: str = ""


class StatsConnections(BaseModel):
    youtube: Connection = Connection()
    instagram: Connection = Connection()


class ClientFile(BaseModel):
    content: str


class TokenValue(BaseModel):
    value: str


class ChosenVideo(BaseModel):
    id: str


class RefreshRequest(BaseModel):
    #: False when the page of the run was just opened: a reading less than 15 minutes old is kept.
    force: bool = True


class PlatformResult(PlatformStats):
    label: str = ""
    #: The metrics in the order they are shown, with their French name; a missing value is « indisponible ».
    shown: list[str] = Field(default_factory=list)
    #: « Stayed » estimate (#187): ``engagedViews / views`` of the Analytics reading, in percent, and its sampling
    #: uncertainty in points. Calculated here, not a metric of YouTube; None when it cannot be computed.
    stayed_percent: float | None = None
    stayed_margin: float | None = None


class SceneMark(BaseModel):
    """One scene on the frieze: where it sits in the voice-over and which beat of the story it is."""

    index: int
    beat: str = ""
    start: float
    duration: float


class ReachView(BaseModel):
    """The scene during which the average viewer stops (the projection of the average watch time)."""

    scene: int
    beat: str = ""
    seconds: float
    #: Share of the video watched on average, in percent (above 100 when viewers watch in a loop).
    percent: float
    through: bool = False


class RunResults(BaseModel):
    run: str
    title: str = ""
    #: The scenes of the video, for the frieze (empty without ``timeline.json``).
    scenes: list[SceneMark] = Field(default_factory=list)
    duration: float = 0.0
    reach: dict[str, ReachView] = Field(default_factory=dict)
    platforms: dict[str, PlatformResult] = {}
    #: Platforms the run was marked as published on and that are measured (TikTok is not).
    measured: list[str] = []


class GroupView(BaseModel):
    """The videos that share one value of a variant (#105)."""

    value: str
    label: str
    videos: int
    #: Videos with a reading, by platform.
    measured: dict[str, int] = Field(default_factory=dict)
    #: Averages by platform then metric (French label); only for a platform with enough videos.
    means: dict[str, dict[str, float]] = Field(default_factory=dict)


class ComparisonView(BaseModel):
    key: str
    label: str
    groups: list[GroupView] = Field(default_factory=list)


class MetricName(BaseModel):
    platform: str
    name: str
    label: str


class ResultsList(BaseModel):
    runs: list[RunResults] = []
    #: Videos grouped by variant (hook type, music, title on screen…), with the number of videos of each group.
    comparisons: list[ComparisonView] = Field(default_factory=list)
    #: The metrics that are compared, in order.
    compared: list[MetricName] = Field(default_factory=list)
    #: Videos with a reading needed in a group before its averages are shown.
    min_videos: int = MIN_VIDEOS
    #: Published videos whose variants were not recorded (assembled before the log).
    unrecorded: int = 0


LABELS = {"youtube": "YouTube Shorts", "instagram": "Instagram Reels"}
METRIC_LABELS = {
    "views": "Vues",
    "engagedViews": "Vues engagées",
    "averageViewDuration": "Durée moyenne de visionnage (s)",
    "averageViewPercentage": "Part regardée en moyenne (%)",
    "likes": "J'aime",
    "shares": "Partages",
    "subscribersGained": "Abonnés gagnés",
    "reach": "Personnes atteintes",
    "ig_reels_avg_watch_time": "Temps moyen de visionnage (ms)",
    "reels_skip_rate": "Taux de passage",
    "comments": "Commentaires",
    "saved": "Enregistrements",
}


def _result(platform: str, entry: PlatformStats) -> PlatformResult:
    found = stayed_estimate(entry.metrics) if platform == "youtube" and entry.status == "ok" else None
    return PlatformResult(
        **entry.model_dump(),
        label=LABELS[platform],
        shown=list(METRICS[platform]),
        stayed_percent=None if found is None else found.percent,
        stayed_margin=None if found is None else found.margin,
    )


def run_results(run_dir: Path, name: str) -> RunResults:
    """What a run shows in « Résultats »: the last reading of each measured platform where it is published."""
    try:
        state = RunState.load(run_dir)
    except (OSError, ValueError):
        return RunResults(run=name)
    stats = RunStats.load(run_dir)
    measured = [p for p in PLATFORMS if p in state.published]
    shown = {p: _result(p, stats.platforms.get(p) or PlatformStats()) for p in measured}
    timeline = load_timeline(run_dir)
    beats = _beats(run_dir)
    marks = [
        SceneMark(
            index=s.index, beat=beats[s.index] if s.index < len(beats) else "", start=s.start, duration=s.duration
        )
        for s in (timeline.scenes if timeline else [])
    ]
    reach: dict[str, ReachView] = {}
    for platform, entry in shown.items():
        found = (
            reached_scene(average_seconds(platform, entry.metrics), timeline, beats) if entry.status == "ok" else None
        )
        if found is not None:
            reach[platform] = ReachView(
                scene=found.scene,
                beat=found.beat,
                seconds=round(found.seconds, 1),
                percent=round(found.ratio * 100, 1),
                through=found.through,
            )
    return RunResults(
        run=name,
        scenes=marks,
        duration=timeline.duration if timeline else 0.0,
        reach=reach,
        platforms=shown,
        measured=measured,
    )


def _beats(run_dir: Path) -> list[str]:
    try:
        scenes = json.loads((run_dir / SCRIPT).read_text(encoding="utf-8")).get("scenes", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [str(s.get("beat") or "") if isinstance(s, dict) else "" for s in scenes]


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    output: Callable[[], Path],
    vault: service.Secrets | None = None,
    session: Callable[[], requests.Session] | None = None,
) -> None:
    """Add the statistics routes. ``vault`` and ``session`` are replaced in the tests (no keychain, no network)."""
    secrets = vault or Vault()
    new_session = session or (lambda: requests.Session())  # looked up at call time: replaced in the tests
    connecting = threading.Event()

    def _connections() -> StatsConnections:
        client, token = secrets.get(service.CLIENT), secrets.get(service.YOUTUBE_TOKEN)
        youtube = Connection(state="unset")
        if connecting.is_set():
            youtube = Connection(state="connecting", note="Autorisez l'accès dans le navigateur qui vient de s'ouvrir.")
        elif client and token:
            youtube = Connection(state="connected")
        elif client:
            youtube = Connection(state="ready")
        instagram = Connection(state="connected" if secrets.get(service.INSTAGRAM_TOKEN) else "unset")
        return StatsConnections(youtube=youtube, instagram=instagram)

    def _store(name: str, value: str) -> None:
        keystore.set_key(name, value)

    @app.get("/api/stats/connections", response_model=StatsConnections)
    def connections() -> StatsConnections:
        return _connections()

    @app.put("/api/stats/youtube/client", response_model=StatsConnections)
    def set_client(body: ClientFile) -> StatsConnections:
        """The client file downloaded from Google Cloud (type « Application de bureau »)."""
        try:
            google_auth.parse_client(body.content)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        _store(service.CLIENT, body.content)
        return _connections()

    @app.post("/api/stats/youtube/connect", response_model=StatsConnections)
    def connect_youtube() -> StatsConnections:
        """Open Google's consent page; a short-lived local listener gets the answer and stores the token."""
        text = secrets.get(service.CLIENT)
        if not text:
            raise HTTPException(422, "Donnez d'abord le fichier client Google.")
        if connecting.is_set():
            return _connections()
        client = google_auth.parse_client(text)
        redirect = google_auth.Redirect()
        flow = google_auth.new_flow(client, redirect.port)

        def finish() -> None:
            try:
                answer = redirect.wait()
                if answer.get("state") != flow.state or "code" not in answer:
                    return
                token = google_auth.exchange_code(new_session(), client, flow, answer["code"])
                _store(service.YOUTUBE_TOKEN, json.dumps({"refresh_token": token}))
            except Exception:
                return
            finally:
                connecting.clear()

        connecting.set()
        threading.Thread(target=finish, daemon=True).start()
        if not webbrowser.open(flow.url):
            connecting.clear()
            raise HTTPException(500, "Le navigateur n'a pas pu être ouvert : ouvrez Google vous-même et réessayez.")
        return _connections()

    @app.delete("/api/stats/youtube", response_model=StatsConnections)
    def disconnect_youtube() -> StatsConnections:
        keystore.delete_key(service.YOUTUBE_TOKEN)
        keystore.delete_key(service.CLIENT)
        return _connections()

    @app.put("/api/stats/instagram/token", response_model=StatsConnections)
    def set_instagram(body: TokenValue) -> StatsConnections:
        if not body.value.strip():
            raise HTTPException(422, "Valeur vide : utilisez « Déconnecter » pour retirer l'accès.")
        _store(service.INSTAGRAM_TOKEN, body.value)
        return _connections()

    @app.delete("/api/stats/instagram", response_model=StatsConnections)
    def disconnect_instagram() -> StatsConnections:
        keystore.delete_key(service.INSTAGRAM_TOKEN)
        return _connections()

    @app.get("/api/runs/{run}/stats", response_model=RunResults)
    def get_results(run: str) -> RunResults:
        """The last readings of the run, from ``stats.json``. No network."""
        return run_results(run_path(run), run)

    @app.post("/api/runs/{run}/stats/refresh", response_model=RunResults)
    def refresh_results(run: str, body: RefreshRequest | None = None) -> RunResults:
        """Read the platforms again (the only call that uses the network)."""
        run_dir = run_path(run)
        try:
            service.refresh(run_dir, secrets, new_session(), force=(body or RefreshRequest()).force)
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return run_results(run_dir, run)

    @app.put("/api/runs/{run}/stats/{platform}/video", response_model=RunResults)
    def choose_video(run: str, platform: Literal["youtube", "instagram"], body: ChosenVideo) -> RunResults:
        """The video of the run, picked in the list (no network); the next reading uses it."""
        run_dir = run_path(run)
        try:
            service.choose_video(run_dir, platform, body.id)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except RunLockedError as e:
            raise HTTPException(409, str(e)) from e
        return run_results(run_dir, run)

    @app.get("/api/stats/results", response_model=ResultsList)
    def all_results() -> ResultsList:
        """Every published video with its last reading (files only, no network)."""
        runs: list[RunResults] = []
        logged: list[tuple[dict[str, str], RunStats]] = []
        for summary in list_runs(output()):
            if not summary.published:
                continue
            run_dir = output() / summary.id
            result = run_results(run_dir, summary.id)
            if result.measured:
                result.title = summary.title or summary.topic
                runs.append(result)
                try:
                    variants = RunState.load(run_dir).variants
                except (OSError, ValueError):
                    variants = {}
                logged.append((variants, RunStats.load(run_dir)))
        comparisons, unrecorded = compare(logged)
        return ResultsList(
            runs=runs,
            comparisons=[
                ComparisonView(
                    key=c.key,
                    label=VARIANT_LABELS[c.key],
                    groups=[
                        GroupView(
                            value=g.value,
                            label=VALUE_LABELS[c.key].get(g.value, g.value),
                            videos=g.videos,
                            measured=g.measured,
                            means=g.means,
                        )
                        for g in c.groups
                    ],
                )
                for c in comparisons
            ],
            compared=[MetricName(platform=p, name=n, label=lab) for p, items in COMPARED.items() for n, lab in items],
            unrecorded=unrecorded,
        )
