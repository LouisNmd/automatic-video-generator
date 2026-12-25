"""The voices of ElevenLabs."""

from __future__ import annotations

from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import (
    FileResponse,
)
from pydantic import BaseModel

from ...connectors import elevenlabs
from ...core.costs import elevenlabs_usd
from ...engines.voice import voices
from ...engines.voice.voices import SAMPLE
from ...workflow.estimates import (
    Estimate,
)
from ...workflow.planning import Plan
from ..context import (
    Api,
    require_workdir,
)
from ..jobs import JobView


class VoiceInfo(BaseModel):
    voice_id: str
    public_owner_id: str = ""
    name: str = ""
    accent: str | None = None
    age: str | None = None
    gender: str | None = None
    use_case: str | None = None
    descriptive: str | None = None
    description: str = ""
    preview_url: str | None = None
    free_users_allowed: bool | None = None


class AddVoice(BaseModel):
    public_owner_id: str
    voice_id: str


class VoiceTest(BaseModel):
    #: None = the voice in use.
    voice_id: str | None = None
    text: str | None = None
    #: Intonation to hear the text with (#499).
    delivery: str | None = None
    confirmed: bool = False


class VoiceChoice(BaseModel):
    voice_id: str


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/voices", response_model=list[VoiceInfo])
    def search_voices(
        gender: Literal["male", "female"] = "male", search: str | None = None, count: int = 15
    ) -> list[VoiceInfo]:

        settings = api.voice_settings()
        try:
            found = elevenlabs.search_voices(settings, gender, search or None, max(1, min(50, count)))
        except Exception as e:
            raise HTTPException(502, f"Bibliothèque ElevenLabs injoignable : {e}") from e
        keep = set(VoiceInfo.model_fields)
        return [VoiceInfo(**{k: v for k, v in voice.items() if k in keep and v is not None}) for voice in found]

    @app.post("/api/voices/add", response_model=VoiceChoice)
    def add_voice(body: AddVoice) -> VoiceChoice:

        settings = api.voice_settings()
        try:
            return VoiceChoice(voice_id=elevenlabs.add_voice(settings, body.public_owner_id, body.voice_id))
        except Exception as e:
            raise HTTPException(502, f"Ajout impossible : {e}") from e

    @app.post("/api/voices/test", response_model=JobView)
    def test_voice(body: VoiceTest) -> Response | JobView:

        settings = api.settings()
        text = (body.text or "").strip() or SAMPLE
        voice_id = body.voice_id or settings.elevenlabs_voice_id
        sent = voices.sample_text(settings, text, body.delivery)
        characters = len(sent)
        paid = voices.sample_path(settings, voice_id, voices.samples_dir(settings), sent).is_file()
        if not body.confirmed and not paid:
            plan = Plan(action="test de voix")
            usd = round(elevenlabs_usd(settings, settings.voice.elevenlabs_model, characters), 4)
            estimate = Estimate(usd_low=usd, usd_high=usd, detail=settings.voice.elevenlabs_model)
            plan.add("voice", f"Extrait ElevenLabs de {characters} caractères avec vos réglages", estimate)
            return api.needs_confirmation(plan)
        command = ["voices", "--test", voice_id, "--text", text]
        if body.delivery:
            command += ["--delivery", body.delivery]
        return api.start(command, "Test de voix")


def register_samples(app: FastAPI, api: Api) -> None:
    @app.get("/api/voices/samples/{name}")
    def voice_sample(name: str) -> FileResponse:
        folder = (require_workdir() / "output" / "voix").resolve()
        target = (folder / name).resolve()
        if not name.endswith(".mp3") or not target.is_relative_to(folder) or not target.is_file():
            raise HTTPException(404, "Extrait introuvable")
        return FileResponse(target, headers={"Cache-Control": "no-store"})
