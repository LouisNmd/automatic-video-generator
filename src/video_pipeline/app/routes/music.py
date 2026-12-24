"""The music: catalogue, the person's own, generated tracks."""

from __future__ import annotations

from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import (
    FileResponse,
)
from pydantic import BaseModel, Field

from ...connectors import balances, elevenlabs
from ...connectors.claude import LLMClient
from ...connectors.ffmpeg import probe_duration
from ...connectors.translation import to_english
from ...core import costs
from ...engines.sound import music_generator
from ...engines.sound.music import (
    MINE,
    MINE_MOOD,
    list_user_music,
    load_catalog,
    track_duration,
    track_path,
    user_music,
    user_track,
)
from ...workflow.estimates import (
    estimate_music,
)
from ...workflow.planning import Plan
from .. import keys as keystore
from ..balance_book import new_session
from ..context import (
    Api,
    require_workdir,
)
from ..jobs import JobView
from .settings import merge_settings


class MusicView(BaseModel):
    """One track of the music list (no file path: the app plays it through ``listen_url``)."""

    id: str
    title: str
    artist: str = ""
    mood: str
    duration: float
    license: str = ""
    listen_url: str
    #: The user's music of the folder: shown under « Ma musique », without credit.
    personal: bool = False


class MusicGenerate(BaseModel):
    prompt: str
    #: Seconds of the music, 15 to 90 (a video lasts 20 to 90 s; the montage loops a shorter music).
    seconds: int = Field(ge=15, le=90)
    model: str | None = None
    confirmed: bool = False


class MusicKeep(BaseModel):
    sample: str
    title: str


class MusicRemove(BaseModel):
    name: str


class GeneratedMusicView(BaseModel):
    id: str
    name: str
    title: str
    seconds: float
    prompt: str = ""
    listen_url: str


class MusicLibrary(BaseModel):
    """The musics generated and kept, and what the page needs to generate more."""

    #: Where the musics are kept; empty when no folder is set yet (the app then creates ``create_folder``).
    folder: str
    #: Folder the app creates and writes in the settings at the first « Garder » when ``folder`` is empty.
    create_folder: str = ""
    musics: list[GeneratedMusicView]
    #: Subscription tier of the ElevenLabs account, empty when it could not be read.
    tier: str = ""
    #: The account is free: Eleven Music is not offered by API (the page says so instead of failing).
    unavailable: str = ""
    licence: str
    #: The suggestions in French, as the field shows them, and the English text each one sends (#466).
    prompts: dict[str, str]
    prompts_sent: dict[str, str]
    default_seconds: int
    min_seconds: int
    max_seconds: int
    model: str
    models: list[str]


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/music", response_model=list[MusicView])
    def list_music() -> list[MusicView]:
        """The shipped CC0 tracks (grouped by mood in the front) and, when the file exists, « Ma musique »."""
        views = [
            MusicView(
                id=t.id,
                title=t.title,
                artist=t.artist,
                mood=t.mood,
                duration=t.duration,
                license=t.license,
                listen_url=f"/api/music/{t.id}/audio",
            )
            for t in load_catalog()
        ]
        mine = user_music(api.settings())
        if mine is not None:
            views.append(
                MusicView(
                    id=MINE,
                    title="Ma musique",
                    mood=MINE_MOOD,
                    duration=round(probe_duration(mine), 1),
                    listen_url=f"/api/music/{MINE}/audio",
                )
            )
        for own in list_user_music(api.settings())[0]:
            views.append(
                MusicView(
                    id=own.id,
                    title=own.title,
                    mood=MINE_MOOD,
                    duration=track_duration(own.path),
                    listen_url=f"/api/music/{quote(own.id, safe='')}/audio",
                    personal=True,
                )
            )
        return views

    @app.get("/api/music/{track_id}/audio")
    def music_audio(track_id: str) -> FileResponse:
        """Listen to a track (read-only, Range supported by ``FileResponse``). Only a catalogue id or ``mine``
        is accepted: no path comes from the request."""
        if track_id == MINE:
            path = user_music(api.settings())
        elif track_id.startswith("user:"):
            own = user_track(api.settings(), track_id)  # the name is compared with the folder's list, never joined
            path = own.path if own else None
        else:
            path = next((track_path(t) for t in load_catalog() if t.id == track_id), None)
        if path is None:
            raise HTTPException(404, "Musique introuvable.")
        return FileResponse(path)


def register_generated(app: FastAPI, api: Api) -> None:
    @app.get("/api/music/generated", response_model=MusicLibrary)
    def music_library() -> MusicLibrary:

        settings = api.settings()
        key = keystore.get_key("ELEVENLABS_API_KEY")
        tier = balances.elevenlabs_tier(new_session(), key, timeout=4.0) if key else ""
        folder = music_generator.music_folder(settings)
        return MusicLibrary(
            folder=str(folder) if folder else "",
            create_folder="" if folder else str(music_generator.default_folder()),
            musics=[
                GeneratedMusicView(
                    id=m.id,
                    name=m.name,
                    title=m.title,
                    seconds=m.seconds,
                    prompt=m.prompt,
                    listen_url=f"/api/music/{quote(m.id, safe='')}/audio",
                )
                for m in music_generator.list_kept(settings)
            ],
            tier=tier,
            unavailable=elevenlabs.NO_FREE_TIER if tier == elevenlabs.FREE_TIER else "",
            licence=music_generator.LICENCE_NOTE,
            prompts=music_generator.PROMPTS_FR,
            prompts_sent=music_generator.PROMPTS,
            default_seconds=settings.music.default_seconds,
            min_seconds=music_generator.MIN_SECONDS,
            max_seconds=music_generator.MAX_SECONDS,
            model=settings.music.model,
            models=list(music_generator.MODELS),
        )

    def _in_english(prompt: str) -> str:
        """The text sent to Eleven Music (#466): translated before anything is paid, or nothing is generated."""
        for mood, french in music_generator.PROMPTS_FR.items():
            if prompt == french:
                return music_generator.PROMPTS[mood]
        settings = api.claude_settings(api.settings())
        try:
            with costs.context(require_workdir(), "music"):
                return to_english(LLMClient(settings), settings, {"music": prompt})["music"]
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e

    @app.post("/api/music/generated/generate", response_model=JobView)
    def music_generate(body: MusicGenerate) -> Response | JobView:

        settings = api.voice_settings()
        try:
            music_generator.check_request(body.seconds, body.prompt, body.model)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if any(job.command[:1] == ["music"] for job in api.ctx.jobs.running()):
            raise HTTPException(409, "Une musique est déjà en cours de génération : attendez la fin.")
        if not body.confirmed:
            plan = Plan(action="génération d'une musique")
            plan.add(
                "music",
                f"Musique instrumentale de {body.seconds} s avec Eleven Music",
                estimate_music(settings, body.seconds, body.model),
            )
            return api.needs_confirmation(plan)
        args = ["music", "--generate", _in_english(body.prompt.strip()), "--seconds", str(body.seconds), "--yes"]
        if body.model:
            args += ["--model", body.model]
        return api.start(args, "Générer une musique")

    @app.get("/api/music/generated/samples/{name}")
    def music_sample(name: str) -> FileResponse:
        folder = (require_workdir() / "output" / "musiques").resolve()
        target = (folder / name).resolve()
        if "/" in name or not name.endswith(".mp3") or not target.is_relative_to(folder) or not target.is_file():
            raise HTTPException(404, "Essai introuvable")
        return FileResponse(target, headers={"Cache-Control": "no-store"})

    @app.post("/api/music/generated/keep", response_model=MusicLibrary)
    def music_keep(body: MusicKeep) -> MusicLibrary:

        settings = api.settings()
        try:
            missing = music_generator.music_folder(settings) is None
            folder = music_generator.default_folder() if missing else None
            music_generator.keep_music(settings, body.sample, body.title, folder)
            if folder is not None:  # written only once a music is really there: the app chose this folder
                merge_settings({"assembler.music_folder": str(folder)})
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        except (ValueError, RuntimeError, OSError) as e:
            raise HTTPException(422, str(e)) from e
        return music_library()

    @app.post("/api/music/generated/remove", response_model=MusicLibrary)
    def music_remove(body: MusicRemove) -> MusicLibrary:

        try:
            music_generator.remove_music(api.settings(), body.name)
        except FileNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        return music_library()
