"""The API keys, kept in the keychain."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from .. import keys as keystore
from ..context import (
    Api,
)


class KeychainState(BaseModel):
    #: Show the message before macOS asks for the password.
    notice: bool = False
    #: Old entries asked one by one, for the last time (0 = one question).
    old_entries: int = 0
    error: str | None = None


class KeyState(BaseModel):
    name: str
    label: str
    purpose: str
    url: str
    set: bool


class KeyValue(BaseModel):
    value: str


def _key_states() -> list[KeyState]:
    status = keystore.key_status()
    return [
        KeyState(name=spec.name, label=spec.label, purpose=spec.purpose, url=spec.url, set=status[spec.name])
        for spec in keystore.KEYS
    ]


def register(app: FastAPI, api: Api) -> None:
    @app.get("/api/keychain", response_model=KeychainState)
    def keychain_state() -> KeychainState:
        return KeychainState(**asdict(keystore.status()))

    @app.post("/api/keychain/unlock", response_model=KeychainState)
    def keychain_unlock() -> KeychainState:
        return KeychainState(**asdict(keystore.unlock()))

    @app.get("/api/keys", response_model=list[KeyState])
    def keys() -> list[KeyState]:
        return _key_states()

    @app.put("/api/keys/{name}", response_model=list[KeyState])
    def set_key(name: str, body: KeyValue) -> list[KeyState]:
        if name not in keystore.KEY_NAMES:
            raise HTTPException(404, "Clé inconnue")
        if not body.value.strip():
            raise HTTPException(422, "Valeur vide : utilisez « Supprimer » pour retirer une clé.")
        keystore.set_key(name, body.value)
        return _key_states()

    @app.delete("/api/keys/{name}", response_model=list[KeyState])
    def delete_key(name: str) -> list[KeyState]:
        if name not in keystore.KEY_NAMES:
            raise HTTPException(404, "Clé inconnue")
        keystore.delete_key(name)
        return _key_states()
