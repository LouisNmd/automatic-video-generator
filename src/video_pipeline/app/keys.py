"""API keys in the macOS keychain (``keyring``), all in **one** entry (#419).

The server never sends a key back to the front: only whether it is set. Keys
reach the engine through the environment of the worker subprocess
(:func:`worker_environment`), never through a file or a command-line argument.

Without an Apple developer identity (ad hoc signature), macOS ties the access to
an entry to the exact program: every new version is asked again, once per entry.
So every secret lives in one JSON entry (account ``secrets``), read once per
launch and kept in memory. The entries of older versions (one per secret) are
grouped into it, and removed only by a later version that has already started,
so that the automatic return to the previous version finds them.

``keyring`` replaces an entry by deleting it then adding it: every write goes to
a spare entry (``secrets.next``) first, so that one complete copy always exists.
``SecItemUpdate`` would avoid this, but ``keyring`` does not expose it and our
own ``ctypes`` call could not be tested outside a Mac.
"""

from __future__ import annotations

import contextlib
import json
import sys
import threading
from dataclasses import dataclass, field
from typing import Any

import keyring
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError, PasswordSetError
from loguru import logger

from .. import __version__
from . import store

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
)
KEY_NAMES = tuple(spec.name for spec in KEYS)
#: Account of the single entry, and of its spare copy while it is replaced.
MAIN = "secrets"
SPARE = "secrets.next"
_ALL_NAMES = KEY_NAMES
#: Accesses of the statistics, removed from the app (#426): an unused access must not stay in the keychain. Never read
#: again, only erased, by a launch that follows a successful start (so that the previous version finds them intact).
RETIRED = ("YOUTUBE_STATS_CLIENT", "YOUTUBE_STATS_TOKEN", "INSTAGRAM_ACCESS_TOKEN")

WAITING = "Cliquez d'abord sur « Continuer » à l'ouverture de l'application : macOS demandera alors votre mot de passe."
PARTIAL = (
    "Toutes les anciennes clés n'ont pas pu être lues (demande refusée) : rien n'est perdu. "
    "Cliquez sur « Réessayer » dans Réglages › Clés API."
)


class KeychainUnavailableError(RuntimeError):
    """The keychain cannot be reached (access refused, or no backend outside macOS)."""


def _message(error: Exception) -> str:
    return (
        "Trousseau macOS inaccessible : autorisez Video Generator quand macOS le demande, puis cliquez sur "
        f"« Réessayer » dans Réglages › Clés API. Détail : {error}"
    )


def _backend() -> KeyringBackend:
    """The keychain backend. The frozen app forces the macOS one: PyInstaller may miss keyring's entry points."""
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        current = keyring.get_keyring()
        if type(current).__module__ != "keyring.backends.macOS":
            # Late: macOS only: the backend does not import elsewhere.
            from keyring.backends import macOS

            keyring.set_keyring(macOS.Keyring())
    return keyring.get_keyring()


@dataclass
class _Vault:
    """What this launch knows of the keychain."""

    backend: KeyringBackend
    #: None = the entry has not been read: nothing may be written.
    values: dict[str, str] | None = None
    #: Old entries not read yet (a refusal): their keys are unknown, never « absent ».
    pending: set[str] = field(default_factory=set)
    #: Old entries still in the keychain, kept for the previous version.
    legacy: list[str] = field(default_factory=list)
    grouped_by: str = ""
    #: Fields written by a newer version, kept as they are.
    extra: dict[str, Any] = field(default_factory=dict)
    #: False after a failed write: the main entry may not hold what memory holds.
    intact: bool = True
    #: A refused read: not asked again until « Réessayer ».
    error: str | None = None


_lock = threading.RLock()
_vault: _Vault | None = None
#: The version whose window had loaded before this launch (``app.json``).
_started_before = ""


def begin_launch() -> None:
    """Forget what was read: called once when the app starts."""
    global _vault, _started_before
    with _lock:
        _vault = None
        _started_before = store.load_config().started_version


def confirm_started() -> None:
    """The window of this version has loaded: a next launch may remove what the previous version needed."""
    config = store.load_config()
    if config.started_version != __version__:
        config.started_version = __version__
        store.save_config(config)


def _current() -> _Vault:
    global _vault
    backend = _backend()
    if _vault is None or _vault.backend is not backend:
        _vault = _Vault(backend)
    return _vault


# ----------------------------------------------------------------------------- the entries


def _exists(backend: KeyringBackend, name: str) -> bool:
    """Whether an entry exists, **without reading its secret** (so without any question from macOS)."""
    contains = getattr(backend, "contains", None)
    if contains is not None:
        return bool(contains(SERVICE, name))
    if type(backend).__module__ == "keyring.backends.macOS":
        # Late: macOS only: the backend does not import elsewhere.
        from keyring.backends.macOS import api

        query = api.create_query(  # type: ignore[no-untyped-call]
            kSecClass=api.k_("kSecClassGenericPassword"),  # type: ignore[no-untyped-call]
            kSecMatchLimit=api.k_("kSecMatchLimitOne"),  # type: ignore[no-untyped-call]
            kSecAttrService=SERVICE,
            kSecAttrAccount=name,
        )
        return bool(api.SecItemCopyMatching(query, None) == 0)
    return backend.get_password(SERVICE, name) is not None


def _asks_password(backend: KeyringBackend) -> bool:
    """Only the packaged Mac app has a signature that changes with each version."""
    default = bool(getattr(sys, "frozen", False)) and sys.platform == "darwin"
    return bool(getattr(backend, "asks_password", default))


def _announce(vault: _Vault) -> tuple[bool, int]:
    """Whether the message must be shown before the first read, and the number of old entries to group (0 = none)."""
    if vault.values is not None or vault.error is not None or not _asks_password(vault.backend):
        return False, 0
    if store.load_config().keychain_notice_version == __version__:
        return False, 0
    try:
        if _exists(vault.backend, MAIN) or _exists(vault.backend, SPARE):
            return True, 0
        old = sum(_exists(vault.backend, name) for name in _ALL_NAMES)
    except KeyringError:
        return False, 0  # the read itself will explain
    return old > 0, old


def _parse(text: str | None) -> dict[str, Any] | None:
    try:
        data = json.loads(text) if text else None
    except ValueError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("values"), dict) else None


def _content(vault: _Vault) -> dict[str, Any]:
    return {
        **vault.extra,
        "version": 1,
        "values": dict(vault.values or {}),
        "pending": sorted(vault.pending),
        "legacy": list(vault.legacy),
        "grouped_by": vault.grouped_by,
    }


def _adopt(vault: _Vault, content: dict[str, Any]) -> None:
    rest = dict(content)
    rest.pop("version", None)
    vault.values = {str(k): str(v) for k, v in rest.pop("values").items()}
    pending = set(rest.pop("pending", []))
    vault.legacy = list(rest.pop("legacy", []))
    # A retired entry whose reading was refused once is not waited for any more: it only leaves with the others.
    vault.legacy += [name for name in RETIRED if name in pending and name not in vault.legacy]
    vault.pending = pending.difference(RETIRED)
    vault.grouped_by = str(rest.pop("grouped_by", ""))
    vault.extra = rest


def _put(vault: _Vault, account: str, text: str) -> None:
    vault.backend.set_password(SERVICE, account, text)
    if vault.backend.get_password(SERVICE, account) != text:
        raise PasswordSetError("l'entrée relue ne correspond pas à ce qui a été écrit")


def _remove(vault: _Vault, account: str) -> None:
    try:
        vault.backend.delete_password(SERVICE, account)
    except PasswordDeleteError:
        pass  # already gone
    except KeyringError as e:
        logger.warning(f"Trousseau : entrée « {account} » non supprimée ({e})")


def _commit(vault: _Vault, content: dict[str, Any]) -> None:
    """Replace the entry by ``content``; at every moment one of the two entries holds a complete set."""
    new = json.dumps(content, ensure_ascii=False)
    if not vault.intact:  # a write failed earlier: put the main entry back while the spare still holds a copy
        _put(vault, MAIN, json.dumps(_content(vault), ensure_ascii=False))
        vault.intact = True
    _put(vault, SPARE, new)
    vault.intact = False
    _put(vault, MAIN, new)
    vault.intact = True
    _remove(vault, SPARE)
    _adopt(vault, content)


def _group(vault: _Vault) -> None:
    """First launch with a single entry: read the old ones (one question each, for the last time)."""
    found: dict[str, str] = {}
    pending = set(_ALL_NAMES)
    for name in _ALL_NAMES:
        try:
            value = vault.backend.get_password(SERVICE, name)
        except KeyringError:
            if not found:
                raise
            break  # refused: stop asking, keep what was read
        pending.discard(name)
        if value:
            found[name] = value
    # Seen without reading their secret (so without any question): they leave with the other old entries.
    retired = [name for name in RETIRED if _exists(vault.backend, name)]
    vault.values, vault.pending, vault.legacy, vault.grouped_by = found, pending, [*found, *retired], __version__
    if not found and not retired:
        return  # nothing to group (a new installation): nothing is written
    try:
        _commit(vault, _content(vault))
    except KeyringError as e:
        vault.intact = False
        logger.warning(f"Trousseau : regroupement non enregistré, repris au prochain lancement ({e})")


def _resume(vault: _Vault) -> None:
    """Read the old entries refused before."""
    read: dict[str, str | None] = {}
    for name in [n for n in _ALL_NAMES if n in vault.pending]:
        try:
            read[name] = vault.backend.get_password(SERVICE, name)
        except KeyringError:
            break
    if not read:
        return
    content = _content(vault)
    content["pending"] = sorted(vault.pending - set(read))
    content["values"].update({name: value for name, value in read.items() if value})
    content["legacy"] += [name for name, value in read.items() if value]
    try:
        _commit(vault, content)
    except KeyringError as e:
        logger.warning(f"Trousseau : regroupement non enregistré, repris au prochain lancement ({e})")


def _remove_old_entries(vault: _Vault) -> None:
    """Only for a later version than the one that grouped them, once it has already started."""
    if not vault.legacy or vault.pending or vault.grouped_by == __version__ or _started_before != __version__:
        return
    for name in vault.legacy:
        _remove(vault, name)
    content = _content(vault)
    content["legacy"] = []
    try:
        _commit(vault, content)
    except KeyringError as e:
        logger.warning(f"Trousseau : entrée non mise à jour ({e})")


def _erase_retired(vault: _Vault) -> None:
    """Take the retired accesses out of the single entry, once this version has already started."""
    if _started_before != __version__ or not set(RETIRED).intersection(vault.values or {}):
        return
    content = _content(vault)
    for name in RETIRED:
        content["values"].pop(name, None)
    try:
        _commit(vault, content)
    except KeyringError as e:
        logger.warning(f"Trousseau : entrée non mise à jour, repris au prochain lancement ({e})")


def _read(vault: _Vault) -> None:
    spare_text = vault.backend.get_password(SERVICE, SPARE)
    spare = _parse(spare_text)
    main_text = None if spare else vault.backend.get_password(SERVICE, MAIN)
    content = spare or _parse(main_text)
    if content is None:
        if spare_text is not None or main_text is not None:
            raise KeyringError(
                f"l'entrée « {MAIN} » du trousseau est illisible (Trousseau d'accès, entrée « {SERVICE} »)"
            )
        _group(vault)
        return
    _adopt(vault, content)
    if spare is not None:  # a write was interrupted: the spare is the newest
        try:
            _put(vault, MAIN, json.dumps(content, ensure_ascii=False))
            _remove(vault, SPARE)
        except KeyringError as e:
            vault.intact = False
            logger.warning(f"Trousseau : entrée non réparée ({e})")
    elif spare_text is not None:
        _remove(vault, SPARE)
    if vault.pending:
        _resume(vault)
    _remove_old_entries(vault)
    _erase_retired(vault)


def _load() -> _Vault:
    """The entry, read once per launch; two requests at the same time give a single question."""
    with _lock:
        vault = _current()
        if vault.error is not None:
            raise KeychainUnavailableError(vault.error)
        if vault.values is not None:
            return vault
        if _announce(vault)[0]:
            raise KeychainUnavailableError(WAITING)
        try:
            _read(vault)
        except KeyringError as e:
            vault.values, vault.error = None, _message(e)
            raise KeychainUnavailableError(vault.error) from e
        return vault


# ----------------------------------------------------------------------------- the message and « Réessayer »


@dataclass(frozen=True)
class KeychainStatus:
    #: The message must be shown before macOS asks anything.
    notice: bool = False
    #: Old entries that will be asked one by one, for the last time (0 = the single entry, one question).
    old_entries: int = 0
    #: A refused read, to show with « Réessayer ».
    error: str | None = None


def status() -> KeychainStatus:
    """Where the reading stands. Never asks macOS anything."""
    with _lock:
        vault = _current()
        notice, old = _announce(vault)
        return KeychainStatus(notice, old, vault.error or (PARTIAL if vault.pending else None))


def unlock() -> KeychainStatus:
    """« Continuer » (after the message) and « Réessayer » (after a refusal): read now."""
    with _lock:
        config = store.load_config()
        if config.keychain_notice_version != __version__:
            config.keychain_notice_version = __version__
            store.save_config(config)
        vault = _current()
        vault.error = None
        with contextlib.suppress(KeychainUnavailableError):
            if vault.values is None:
                _load()
            elif vault.pending:
                _resume(vault)
        return status()


# ----------------------------------------------------------------------------- the keys


def _check(name: str) -> None:
    if name not in _ALL_NAMES:
        raise KeyError(f"Clé inconnue : {name}")


def get_key(name: str) -> str:
    _check(name)
    with _lock:
        vault = _load()
        if name in vault.pending:
            raise KeychainUnavailableError(PARTIAL)
        return (vault.values or {}).get(name, "").strip()


def _change(name: str, value: str) -> None:
    _check(name)
    with _lock:
        vault = _load()  # never write over an entry that was not read
        content = _content(vault)
        if not value and name not in content["values"] and name not in vault.pending:
            return
        content["pending"] = sorted(vault.pending - {name})
        content["values"].pop(name, None)
        if value:
            content["values"][name] = value
        try:
            _commit(vault, content)
        except KeyringError as e:
            raise KeychainUnavailableError(_message(e)) from e


def set_key(name: str, value: str) -> None:
    """Store ``value`` (trimmed) for ``name``; an empty value deletes the key."""
    _change(name, value.strip())


def delete_key(name: str) -> None:
    _change(name, "")


def secret_values() -> list[str]:
    """Every value that could be read, to hide them from reports."""
    with _lock:
        with contextlib.suppress(KeychainUnavailableError):
            _load()
        return list((_current().values or {}).values())


def key_status() -> dict[str, bool]:
    """Which keys are set (never their values)."""
    return {spec.name: bool(get_key(spec.name)) for spec in KEYS}


def worker_environment() -> dict[str, str]:
    """Variables to add to the worker's environment: the keys that are set, nothing else."""
    return {name: value for name in KEY_NAMES if (value := get_key(name))}
