"""API keys in the macOS keychain (``keyring``).

The server never sends a key back to the front: only whether it is set. Keys
reach the engine through the environment of the worker subprocess
(:func:`worker_environment`), never through a file or a command-line argument.
"""

from __future__ import annotations

import contextlib
import sys
from dataclasses import dataclass

import keyring
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError

from ..stats.service import SECRET_NAMES

#: Keychain "service" under which every key is stored.
SERVICE = "Video Generator"


@dataclass(frozen=True)
class KeySpec:
    #: Environment variable read by the engine (also the keychain account name).
    name: str
    label: str
    purpose: str
    #: Where to get it.
    url: str = ""


KEYS: tuple[KeySpec, ...] = (
    KeySpec(
        "ANTHROPIC_API_KEY",
        "Claude (Anthropic)",
        "Obligatoire : scripts, vérification des faits, suggestions",
        "https://platform.claude.com/settings/keys",
    ),
    KeySpec(
        "ELEVENLABS_API_KEY",
        "ElevenLabs",
        "Voix naturelle (sinon voix de secours edge-tts)",
        "https://elevenlabs.io/app/settings/api-keys",
    ),
    KeySpec(
        "GEMINI_API_KEY",
        "Gemini (Google AI Studio)",
        "Obligatoire : personnages et images clés",
        "https://aistudio.google.com/apikey",
    ),
    KeySpec(
        "WAVESPEED_API_KEY",
        "WaveSpeedAI",
        "Clips animés MAGI-2 (fournisseur par défaut ; la clé ne marche qu'après une première recharge)",
        "https://wavespeed.ai/accesskey",
    ),
    KeySpec(
        "ANTHROPIC_ADMIN_KEY",
        "Claude : clé Admin (facultative)",
        "Facultatif : lit vos dépenses réelles pour estimer le solde Claude (lecture seule). Il faut une organisation "
        "Console : un compte individuel ne peut pas créer de clé Admin.",
        "https://platform.claude.com/settings/admin-keys",
    ),
    KeySpec("SAND_API_KEY", "Sand AI", "Clips animés MAGI-2 (autre fournisseur)", "https://platform.sand.ai/"),
)
KEY_NAMES = tuple(spec.name for spec in KEYS)
#: Credentials of the read-only statistics (#103): kept in the same keychain, never in the key list nor in the
#: worker's environment (the statistics are read by the app itself).
STATS_NAMES = SECRET_NAMES


class KeychainUnavailableError(RuntimeError):
    """The keychain cannot be reached (access refused, or no backend outside macOS)."""


def _guard(error: KeyringError) -> KeychainUnavailableError:
    return KeychainUnavailableError(
        "Trousseau macOS inaccessible : autorisez Video Generator quand macOS le demande "
        f"(une nouvelle version de l'app peut redemander l'autorisation). Détail : {error}"
    )


def _backend() -> KeyringBackend:
    """The keychain backend. The frozen app forces the macOS one: PyInstaller may miss keyring's entry points."""
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        current = keyring.get_keyring()
        if type(current).__module__ != "keyring.backends.macOS":
            from keyring.backends import macOS

            keyring.set_keyring(macOS.Keyring())
    return keyring.get_keyring()


def _check(name: str) -> None:
    if name not in KEY_NAMES and name not in STATS_NAMES:
        raise KeyError(f"Clé inconnue : {name}")


def get_key(name: str) -> str:
    _check(name)
    try:
        return (_backend().get_password(SERVICE, name) or "").strip()
    except KeyringError as e:
        raise _guard(e) from e


def set_key(name: str, value: str) -> None:
    """Store ``value`` (trimmed) for ``name``; an empty value deletes the key."""
    _check(name)
    value = value.strip()
    if not value:
        delete_key(name)
        return
    try:
        _backend().set_password(SERVICE, name, value)
    except KeyringError as e:
        raise _guard(e) from e


def delete_key(name: str) -> None:
    _check(name)
    try:
        with contextlib.suppress(PasswordDeleteError):
            _backend().delete_password(SERVICE, name)
    except KeyringError as e:
        raise _guard(e) from e


def key_status() -> dict[str, bool]:
    """Which keys are set (never their values)."""
    return {spec.name: bool(get_key(spec.name)) for spec in KEYS}


def worker_environment() -> dict[str, str]:
    """Variables to add to the worker's environment: the keys that are set, nothing else."""
    return {name: value for name in KEY_NAMES if (value := get_key(name))}
