"""The settings of the app."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ValidationError

from ...core.config import Settings
from ...engines.sound.music import (
    list_user_music,
)
from .. import store
from ..context import (
    Api,
    require_workdir,
    validation_messages,
)
from ..settings_form import SettingsForm, build_form
from .voices import VoiceChoice


class FolderStateView(BaseModel):
    defined: bool = False
    exists: bool = False
    count: int = 0
    message: str = ""


class FoldersView(BaseModel):
    music: FolderStateView


def folders_view(settings: Settings) -> FoldersView:
    """The state of the music folder of the settings, read now (an external disk may have been unplugged)."""
    tracks, note = list_user_music(settings)
    music = FolderStateView()
    if settings.assembler.music_folder.strip():
        if tracks:
            music = FolderStateView(
                defined=True, exists=True, count=len(tracks), message=note or f"{len(tracks)} musique(s) trouvée(s)."
            )
        else:
            # An unreadable or missing folder explains itself; a readable but empty one says what it needs.
            missing = note.startswith(("Dossier", "L'app")) if note else False
            music = FolderStateView(
                defined=True,
                exists=not missing,
                message=note or "Aucune musique trouvée (formats : mp3, m4a, wav, flac, ogg ; sous-dossiers ignorés).",
            )
    return FoldersView(music=music)


class SettingsPayload(BaseModel):
    values: dict[str, Any]


class SettingsState(BaseModel):
    values: dict[str, Any]
    file: str


def merge_settings(changes: dict[str, Any]) -> SettingsState:
    values = store.stored_settings_data()
    for path, value in changes.items():
        node = values
        *parents, last = path.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[last] = value
    try:
        store.save_settings(values)
    except ValidationError as e:
        raise HTTPException(422, validation_messages(e)) from e
    return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))


def register_folders(app: FastAPI, api: Api) -> None:
    @app.get("/api/settings/folders", response_model=FoldersView)
    def settings_folders() -> FoldersView:
        """State of the user's folders of sounds and music: defined, found, how many usable files, why not."""
        return folders_view(api.settings())


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/settings", response_model=SettingsState)
    def get_settings() -> SettingsState:
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    @app.put("/api/settings", response_model=SettingsState)
    def put_settings(body: SettingsPayload) -> SettingsState:
        try:
            store.save_settings(body.values)
        except ValidationError as e:
            raise HTTPException(422, validation_messages(e)) from e
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    def merge_settings(changes: dict[str, Any]) -> SettingsState:
        values = store.stored_settings_data()
        for path, value in changes.items():
            node = values
            *parents, last = path.split(".")
            for part in parents:
                node = node.setdefault(part, {})
            node[last] = value
        try:
            store.save_settings(values)
        except ValidationError as e:
            raise HTTPException(422, validation_messages(e)) from e
        return SettingsState(values=store.stored_settings_data(), file=str(store.settings_path()))

    @app.get("/api/settings/form", response_model=SettingsForm)
    def settings_form() -> SettingsForm:
        return build_form(api.settings())

    @app.put("/api/settings/voice", response_model=SettingsState)
    def use_voice(body: VoiceChoice) -> SettingsState:
        if not body.voice_id.strip():
            raise HTTPException(422, "Identifiant de voix vide")
        return merge_settings({"elevenlabs_voice_id": body.voice_id.strip()})

    @app.put("/api/settings/archive", response_model=SettingsState)
    def enable_archive() -> SettingsState:
        """« Activer », from a scene (#506): the same setting as in the Settings page."""
        return merge_settings({"archive.enabled": True})

    @app.put("/api/settings/music", response_model=SettingsState)
    async def import_music(request: Request) -> SettingsState:
        """Background music, copied into the working folder (``assets/music/background.<ext>``)."""
        data = await request.body()
        if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
            suffix = ".mp3"
        elif data[4:8] == b"ftyp":
            suffix = ".m4a"
        elif data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            suffix = ".wav"
        else:
            raise HTTPException(422, "Format non reconnu : importez un fichier MP3, M4A ou WAV")
        folder = require_workdir() / "assets" / "music"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("background.*"):
            old.unlink()
        (folder / f"background{suffix}").write_bytes(data)
        return merge_settings({"assembler.music_path": f"assets/music/background{suffix}"})
