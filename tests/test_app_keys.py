"""The single keychain entry (#419): one reading per launch, safe writing, grouping of the old entries."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import keyring
import pytest
from keyring.errors import KeyringLocked, PasswordSetError

from tests.test_app_api import MemoryKeyring, support  # noqa: F401
from video_pipeline import __version__
from video_pipeline.app import keys, store

S = keys.SERVICE
OLD = {name: f"value-of-{name}" for name in keys.KEY_NAMES}


class Chain(MemoryKeyring):
    """A fake keychain that counts the reads and can refuse or fail."""

    asks_password = False

    def __init__(self) -> None:
        super().__init__()
        self.reads: list[str] = []
        self.refused: set[str] = set()
        #: (operation, account) that fails once: « delete » then « add » as ``keyring`` does on macOS.
        self.fail: tuple[str, str] | None = None
        self.delay = 0.0

    def contains(self, service: str, username: str) -> bool:
        return (service, username) in self.store

    def get_password(self, service: str, username: str) -> str | None:
        if (service, username) in self.store:
            self.reads.append(username)
            time.sleep(self.delay)
        if username in self.refused:
            raise KeyringLocked("refused")
        return super().get_password(service, username)

    def set_password(self, service: str, username: str, password: str) -> None:
        if self.fail == ("delete", username):
            self.fail = None
            raise PasswordSetError("delete failed")
        self.store.pop((service, username), None)
        if self.fail == ("add", username):
            self.fail = None
            raise PasswordSetError("add failed")
        super().set_password(service, username, password)


@pytest.fixture
def chain(support: Path) -> Iterator[Chain]:  # noqa: F811
    previous = keyring.get_keyring()
    fake = Chain()
    keyring.set_keyring(fake)
    keys.begin_launch()
    yield fake
    keyring.set_keyring(previous)
    keys.begin_launch()


def old_entries(chain: Chain) -> None:
    for name, value in OLD.items():
        chain.store[(S, name)] = value


def entry(chain: Chain) -> dict[str, str]:
    return dict(json.loads(chain.store[(S, keys.MAIN)])["values"])


def test_the_old_entries_are_grouped_then_one_reading_per_launch(chain: Chain) -> None:
    old_entries(chain)
    assert keys.get_key("GEMINI_API_KEY") == OLD["GEMINI_API_KEY"]
    assert entry(chain) == OLD and all((S, name) in chain.store for name in OLD)  # the previous version finds them
    keys.begin_launch()
    chain.reads.clear()
    chain.delay = 0.01
    threads = [threading.Thread(target=keys.key_status) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert chain.reads == [keys.MAIN]
    assert set(keys.worker_environment()) == set(keys.KEY_NAMES)


@pytest.mark.parametrize("step", [(op, account) for account in (keys.SPARE, keys.MAIN) for op in ("delete", "add")])
def test_a_failed_write_loses_no_key(chain: Chain, step: tuple[str, str]) -> None:
    old_entries(chain)
    keys.key_status()
    for name in OLD:  # the old entries do not count: the single entry must be enough
        del chain.store[(S, name)]
    chain.fail = step
    with pytest.raises(keys.KeychainUnavailableError):
        keys.set_key("WAVESPEED_API_KEY", "new-value")
    keys.begin_launch()
    found = {name: keys.get_key(name) for name in OLD}
    assert found.pop("WAVESPEED_API_KEY") in ("new-value", OLD["WAVESPEED_API_KEY"])
    assert found == {name: value for name, value in OLD.items() if name != "WAVESPEED_API_KEY"}
    assert (S, keys.SPARE) not in chain.store and set(entry(chain)) == set(OLD)


@pytest.mark.parametrize("op", ["delete", "add"])
def test_two_failures_in_the_same_launch_lose_no_key(chain: Chain, op: str) -> None:
    keys.set_key("GEMINI_API_KEY", "first-value")
    for account in (keys.MAIN, keys.SPARE):
        chain.fail = (op, account)
        with pytest.raises(keys.KeychainUnavailableError):
            keys.set_key("WAVESPEED_API_KEY", "new-value")
    assert keys.get_key("GEMINI_API_KEY") == "first-value"


def test_a_refused_reading_writes_nothing_and_is_not_asked_again(chain: Chain) -> None:
    chain.store[(S, keys.MAIN)] = json.dumps(
        {"version": 1, "values": {"WAVESPEED_API_KEY": "kept", "LATER": "unknown"}}
    )
    chain.refused = {keys.MAIN}
    for call in (
        lambda: keys.get_key("WAVESPEED_API_KEY"),
        lambda: keys.set_key("WAVESPEED_API_KEY", "x"),
        keys.key_status,
    ):
        with pytest.raises(keys.KeychainUnavailableError):
            call()
    assert chain.reads == [keys.MAIN] and entry(chain)["WAVESPEED_API_KEY"] == "kept"
    chain.refused = set()
    assert keys.unlock().error is None
    keys.set_key("GEMINI_API_KEY", "g")
    assert entry(chain) == {"WAVESPEED_API_KEY": "kept", "LATER": "unknown", "GEMINI_API_KEY": "g"}


def test_an_unreadable_entry_is_never_taken_for_no_key(chain: Chain) -> None:
    chain.store[(S, keys.MAIN)] = "not json"
    with pytest.raises(keys.KeychainUnavailableError, match="illisible"):
        keys.set_key("WAVESPEED_API_KEY", "x")
    assert chain.store[(S, keys.MAIN)] == "not json"


def test_a_partial_grouping_is_finished_later(chain: Chain) -> None:
    old_entries(chain)
    refused = keys.KEY_NAMES[2]
    chain.refused = {refused}
    assert keys.get_key(keys.KEY_NAMES[0]) == OLD[keys.KEY_NAMES[0]]
    with pytest.raises(keys.KeychainUnavailableError):
        keys.get_key(refused)  # unknown, not « absent »
    with pytest.raises(keys.KeychainUnavailableError):
        keys.worker_environment()
    assert chain.reads.count(refused) == 1 and keys.status().error == keys.PARTIAL
    chain.refused = set()
    assert keys.unlock().error is None
    assert entry(chain) == OLD


def test_a_first_refusal_groups_nothing(chain: Chain) -> None:
    old_entries(chain)
    chain.refused = {keys.KEY_NAMES[0]}
    with pytest.raises(keys.KeychainUnavailableError):
        keys.key_status()
    assert (S, keys.MAIN) not in chain.store and len(chain.reads) == 1


def test_a_deleted_or_changed_key_does_not_come_back(chain: Chain) -> None:
    old_entries(chain)
    keys.delete_key("WAVESPEED_API_KEY")
    keys.set_key("GEMINI_API_KEY", "changed")
    keys.begin_launch()
    assert keys.get_key("WAVESPEED_API_KEY") == "" and keys.get_key("GEMINI_API_KEY") == "changed"


def test_the_old_entries_leave_only_with_a_later_version_already_started(
    chain: Chain, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_entries(chain)
    keys.key_status()
    keys.confirm_started()
    keys.begin_launch()
    keys.key_status()  # same version: kept, so that « version précédente » still works
    assert (S, "GEMINI_API_KEY") in chain.store
    monkeypatch.setattr(keys, "__version__", "99.0.0")
    keys.begin_launch()
    keys.key_status()  # first launch of the next version, during the update: kept
    assert (S, "GEMINI_API_KEY") in chain.store
    keys.confirm_started()
    keys.begin_launch()
    keys.key_status()
    assert not any((S, name) in chain.store for name in OLD) and entry(chain) == OLD


@pytest.mark.parametrize("grouped", [True, False])
def test_the_message_comes_before_any_reading_once_per_version(chain: Chain, grouped: bool) -> None:
    chain.asks_password = True
    if grouped:
        chain.store[(S, keys.MAIN)] = json.dumps({"version": 1, "values": {}})
    else:
        old_entries(chain)
    status = keys.status()
    assert status.notice and status.old_entries == (0 if grouped else len(OLD))
    with pytest.raises(keys.KeychainUnavailableError):
        keys.key_status()
    assert chain.reads == []
    assert not keys.unlock().notice
    assert store.load_config().keychain_notice_version == __version__
    keys.begin_launch()
    assert not keys.status().notice


def test_no_message_on_a_new_installation(chain: Chain) -> None:
    chain.asks_password = True
    assert not keys.status().notice and keys.key_status() == {spec.name: False for spec in keys.KEYS}
    assert chain.store == {}


def test_a_waiting_keychain_does_not_delay_the_start_marker(chain: Chain) -> None:
    """The route of the marker is ``async`` and never touches the keychain (the update would be rolled back)."""
    from fastapi.testclient import TestClient

    from video_pipeline.app.server import TOKEN_HEADER, AppContext, create_app

    app = create_app(AppContext(token="t"))
    chain.store[(S, keys.MAIN)] = json.dumps({"version": 1, "values": {}})
    release, asked = threading.Event(), threading.Event()

    def blocked(service: str, username: str) -> str | None:
        asked.set()
        release.wait(10)
        return chain.store.get((service, username))

    chain.get_password = blocked  # type: ignore[method-assign]
    with TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: "t"}) as http:
        waiting = threading.Thread(target=http.get, args=("/api/keys",))
        waiting.start()
        assert asked.wait(5)
        began = time.monotonic()
        assert http.post("/api/update/started", json={}).status_code == 200
        assert http.get("/api/health").status_code == 200
        assert time.monotonic() - began < 5 and waiting.is_alive()
        release.set()
        waiting.join(10)
    assert store.load_config().started_version == __version__


# ----------------------------------------------------------------------------- the retired statistics accesses (#426)

ACCESSES = {name: f"value-of-{name}" for name in keys.RETIRED}


def grouped_before(chain: Chain, **more: object) -> None:
    """The single entry as the previous version left it: the API keys and the statistics accesses."""
    content = {"version": 1, "values": {**OLD, **ACCESSES}, "pending": [], "legacy": [], "grouped_by": "0.9.0"}
    chain.store[(S, keys.MAIN)] = json.dumps({**content, **more})


def next_launch() -> None:
    keys.confirm_started()
    keys.begin_launch()


def test_the_statistics_accesses_leave_at_the_launch_after_a_successful_start(chain: Chain) -> None:
    grouped_before(chain)
    before = chain.store[(S, keys.MAIN)]
    assert keys.worker_environment() == OLD
    assert chain.store[(S, keys.MAIN)] == before  # the automatic return to the previous version finds them
    next_launch()
    chain.reads.clear()
    assert keys.worker_environment() == OLD
    assert entry(chain) == OLD and (S, keys.SPARE) not in chain.store
    # One reading of the entry; the other reads are the checks of what was just written.
    assert set(chain.reads) <= {keys.MAIN, keys.SPARE}
    with pytest.raises(KeyError):
        keys.get_key(keys.RETIRED[0])


@pytest.mark.parametrize("step", [(op, account) for account in (keys.SPARE, keys.MAIN) for op in ("delete", "add")])
def test_an_interrupted_erasing_loses_no_key_and_is_done_later(chain: Chain, step: tuple[str, str]) -> None:
    grouped_before(chain)
    keys.key_status()
    next_launch()
    chain.fail = step
    assert keys.worker_environment() == OLD
    keys.begin_launch()
    assert keys.worker_environment() == OLD
    assert entry(chain) == OLD and (S, keys.SPARE) not in chain.store


def test_a_refused_access_is_not_waited_for_any_more(chain: Chain) -> None:
    grouped_before(chain, values=dict(OLD), pending=list(keys.RETIRED), legacy=["GEMINI_API_KEY"])
    chain.store[(S, "GEMINI_API_KEY")] = "old"
    for name, value in ACCESSES.items():
        chain.store[(S, name)] = value
    assert keys.status().error is None and keys.worker_environment() == OLD
    assert keys.status().error is None
    next_launch()
    keys.key_status()
    assert set(chain.store) == {(S, keys.MAIN)} and entry(chain) == OLD
    assert not set(keys.RETIRED).intersection(chain.reads)


def test_a_direct_update_never_reads_the_accesses_and_removes_them_with_the_others(
    chain: Chain, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_entries(chain)
    for name, value in ACCESSES.items():
        chain.store[(S, name)] = value
    chain.asks_password = True
    assert keys.status().old_entries == len(OLD)  # no question announced for the accesses
    keys.unlock()
    assert entry(chain) == OLD and all((S, name) in chain.store for name in ACCESSES)
    next_launch()
    keys.unlock()
    assert all((S, name) in chain.store for name in ACCESSES)  # same version: kept
    monkeypatch.setattr(keys, "__version__", "99.0.0")
    keys.begin_launch()
    keys.unlock()
    next_launch()
    keys.unlock()
    assert set(chain.store) == {(S, keys.MAIN)} and entry(chain) == OLD
    assert not set(keys.RETIRED).intersection(chain.reads)
