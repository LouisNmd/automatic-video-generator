"""Remaining balances (#125): providers simulated, estimate, cache, low-balance alert, secrets. No network."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient
from loguru import logger

from video_pipeline.app import keys
from video_pipeline.app.routes import balances as balances_api
from video_pipeline.app.server import AppContext
from video_pipeline.connectors import balances as bal
from video_pipeline.core.config import Settings
from video_pipeline.core.costs import CostEntry
from video_pipeline.workflow.planning import Plan

from .test_app_api import client, keychain, make_run, support  # noqa: F401

Env = tuple[TestClient, AppContext, Path]


class FakeReply:
    def __init__(self, status: int, body: dict[str, Any]) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> dict[str, Any]:
        return self._body


class FakeSession(requests.Session):
    """Answers by the end of the URL; remembers every call (to prove nothing else was asked)."""

    def __init__(self, answers: dict[str, Any]) -> None:
        super().__init__()
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def _answer(self, url: str, params: dict[str, Any]) -> FakeReply:
        self.calls.append((url, params))
        for suffix, answer in self.answers.items():
            if url.endswith(suffix):
                chosen = answer(params) if callable(answer) else answer
                return chosen if isinstance(chosen, FakeReply) else FakeReply(200, chosen)
        return FakeReply(404, {})

    def get(self, url: str, **kwargs: Any) -> FakeReply:  # type: ignore[override]
        return self._answer(url, kwargs.get("params") or {})

    def post(self, url: str, **kwargs: Any) -> FakeReply:  # type: ignore[override]
        return self._answer(url, kwargs.get("data") or {})


ADMIN = "sk-ant-admin01-SECRET-VALUE"
NOW = datetime(2026, 12, 11, 12, 0).astimezone()


class Down(requests.Session):
    def get(self, url: str, **kwargs: Any) -> Any:  # type: ignore[override]
        raise requests.Timeout("lent")


def _entry(service: str, usd: float, at: datetime, run: str | None = None) -> CostEntry:
    return CostEntry(at=at.isoformat(timespec="seconds"), service=service, usd=usd, run=run)


ELEVEN = {
    "/subscription": {
        "tier": "starter",
        "character_count": 4000,
        "character_limit": 30000,
        "next_character_count_reset_unix": 1797000000,
    }
}


def test_elevenlabs_real_balance() -> None:
    got = bal.elevenlabs(FakeSession(ELEVEN), "k")
    assert (got.status, got.value, got.used, got.limit, got.unit) == ("ok", 26000.0, 4000.0, 30000.0, "characters")
    assert got.reset_at and got.source == "real"


def test_elevenlabs_refused_key_explains_the_permission() -> None:
    got = bal.elevenlabs(FakeSession({"/subscription": FakeReply(401, {})}), "k")
    assert got.status == "denied" and "permissions" in got.message
    assert bal.elevenlabs(FakeSession({"/subscription": FakeReply(403, {})}), "k").status == "denied"


def test_elevenlabs_missing_field_missing_key_and_timeout() -> None:
    assert bal.elevenlabs(FakeSession({"/subscription": {"tier": "x"}}), "k").status == "error"
    assert bal.elevenlabs(FakeSession(ELEVEN), "").status == "missing_key"
    assert bal.elevenlabs(Down(), "k").status == "error"


def test_wavespeed_balance_and_fallback_path() -> None:
    session = FakeSession({"/api/v3/account/balance": {"code": 200, "data": {"balance": 3.5}}})
    got = bal.wavespeed(session, "k")
    assert got.value == 3.5 and got.status == "ok"
    assert [u.rsplit("/api/v3", 1)[1] for u, _ in session.calls] == ["/balance", "/account/balance"]


def test_wavespeed_errors() -> None:
    assert bal.wavespeed(FakeSession({"/balance": FakeReply(401, {})}), "k").status == "denied"
    assert bal.wavespeed(FakeSession({"/balance": {"data": {}}}), "k").status == "error"
    assert bal.wavespeed(FakeSession({}), "").status == "missing_key"
    assert bal.wavespeed(Down(), "k").status == "error"


def test_estimate_subtracts_costs_since_the_typing_and_ignores_the_rest() -> None:
    at = NOW - timedelta(days=3)
    entries = [
        _entry("claude", 1.0, at - timedelta(days=1)),  # before: ignored
        _entry("claude", 0.5, at + timedelta(hours=1)),
        _entry("claude", 0.25, NOW),
        _entry("gemini", 9.0, NOW),  # another service: ignored
    ]
    got = bal.estimate("claude", 10.0, at.isoformat(), entries, now=NOW)
    assert got.value == 9.25 and got.source == "estimated" and got.status == "ok"
    assert any("hors de l'app" in w for w in got.warnings)


def test_estimate_without_typing_and_with_an_old_one() -> None:
    assert bal.estimate("gemini", None, None, []).status == "not_entered"
    old = bal.estimate("gemini", 5.0, (NOW - timedelta(days=45)).isoformat(), [], now=NOW)
    assert any("45 jours" in w for w in old.warnings)
    fresh = bal.estimate("gemini", 5.0, (NOW - timedelta(days=2)).isoformat(), [], now=NOW)
    assert not any("jours" in w for w in fresh.warnings)


def test_admin_spend_replaces_the_local_costs_of_the_following_days() -> None:
    at = NOW - timedelta(days=3)
    entries = [_entry("claude", 99.0, NOW)]  # ignored: the admin report is used from the next day on
    got = bal.estimate("claude", 10.0, at.isoformat(), entries, admin_spend=2.0, now=NOW)
    assert got.value == 8.0
    assert any("API Admin" in w for w in got.warnings)


def test_admin_report_amounts_are_cents_and_paged() -> None:
    pages = iter(
        [
            {"data": [{"results": [{"amount": "150.5"}]}], "has_more": True, "next_page": "p2"},
            {"data": [{"results": [{"amount": "49.5"}, {"amount": "100"}]}], "has_more": False, "next_page": None},
        ]
    )
    session = FakeSession({"/cost_report": lambda params: next(pages)})
    assert bal.claude_admin_spend(session, ADMIN, NOW) == 3.0
    assert session.calls[1][1]["page"] == "p2"


def test_average_video_cost_needs_history() -> None:
    entries = [_entry("wavespeed", 2.0, NOW, run=f"r{i}") for i in range(2)]
    assert bal.average_video_cost(entries, ("wavespeed",)) is None
    entries.append(_entry("wavespeed", 5.0, NOW, run="r3"))
    assert bal.average_video_cost(entries, ("wavespeed",)) == 3.0
    got = bal.with_videos_left(bal.Balance("wavespeed", "real", value=9.0), entries)
    assert got.videos_left == 3


def test_low_balance_warning_wording_and_unknown_balance() -> None:
    plan = Plan(action="animate")
    plan.add("clips", "Clips", _estimate(2.4))
    known = {"wavespeed": bal.Balance("wavespeed", "real", value=1.2)}
    texts = balances_api.low_balance_warnings(plan, Settings(), known)
    assert texts == [
        "Solde WaveSpeedAI : 1,20 $ ; ces clips coûtent environ 2,40 $. "
        "Rechargez avant de confirmer, sinon les clips échoueront."
    ]
    assert balances_api.low_balance_warnings(plan, Settings(), {}) == []
    enough = {"wavespeed": bal.Balance("wavespeed", "real", value=5.0)}
    assert balances_api.low_balance_warnings(plan, Settings(), enough) == []


def test_elevenlabs_warning_compares_characters() -> None:
    plan = Plan(action="resume")
    plan.add("voice", "Voix", _estimate(0.8))  # 10 000 characters at 0.08 $/1000
    short = {"elevenlabs": bal.Balance("elevenlabs", "real", value=2000.0, unit="characters")}
    assert "2000 caractères" in balances_api.low_balance_warnings(plan, Settings(), short)[0]
    long = {"elevenlabs": bal.Balance("elevenlabs", "real", value=20000.0, unit="characters")}
    assert balances_api.low_balance_warnings(plan, Settings(), long) == []


def _estimate(usd: float) -> Any:
    from video_pipeline.workflow.estimates import Estimate

    return Estimate(usd_low=usd, usd_high=usd, detail="")


# ----------------------------------------------------------------------------------------------------- the API


@pytest.fixture
def env(client: Env) -> Env:  # noqa: F811
    return client


def _book(env: Env, monkeypatch: pytest.MonkeyPatch, session: Any) -> None:
    monkeypatch.setattr("video_pipeline.app.routes.balances.new_session", lambda: session)


def _workdir(env: Env) -> Path:
    http, _, tmp = env
    work = tmp / "work"
    (work / "output").mkdir(parents=True)
    assert http.put("/api/app/workdir", json={"path": str(work)}).status_code == 200
    return work


def test_balances_cards_are_independent_and_cached(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    http, _, _ = env
    _workdir(env)
    keys.set_key("ELEVENLABS_API_KEY", "el-key")
    session = FakeSession({**ELEVEN, "/api/v3/balance": FakeReply(401, {})})
    _book(env, monkeypatch, session)
    body = http.get("/api/balances").json()
    by = {b["service"]: b for b in body["balances"]}
    assert by["elevenlabs"]["value"] == 26000 and by["elevenlabs"]["source"] == "real"
    assert by["wavespeed"]["status"] == "missing_key"
    assert by["claude"]["status"] == "not_entered" and by["claude"]["can_enter"] is True
    assert by["gemini"]["source"] == "estimated" and by["elevenlabs"]["console_url"]
    calls = len(session.calls)
    http.get("/api/balances")
    assert len(session.calls) == calls, "two close readings make one call"
    http.get("/api/balances?refresh=true")
    assert len(session.calls) > calls


def test_entering_a_balance_gives_an_estimate_and_validates_the_input(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, _, _ = env
    _workdir(env)
    _book(env, monkeypatch, FakeSession({}))
    assert http.put("/api/balances/elevenlabs", json={"usd": 5}).status_code == 422
    assert http.put("/api/balances/wavespeed", json={"usd": 5}).status_code == 422
    assert http.put("/api/balances/claude", json={"usd": -1}).status_code == 422
    assert http.put("/api/balances/claude", json={"usd": 5, "at": "pas une date"}).status_code == 422
    done = http.put("/api/balances/claude", json={"usd": 12.5}).json()
    claude = next(b for b in done["balances"] if b["service"] == "claude")
    assert claude["value"] == 12.5 and claude["entered_usd"] == 12.5 and claude["eur"] is not None


def test_a_confirmation_warns_when_the_cost_exceeds_the_balance_and_stays_possible(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    http, _, _ = env
    _workdir(env)
    _book(env, monkeypatch, FakeSession({}))
    http.put("/api/balances/claude", json={"usd": 0.01})
    answer = http.post("/api/runs", json={"topic": "Le roi"})
    assert answer.status_code == 409
    warnings = answer.json()["plan"]["warnings"]
    assert warnings and warnings[0].startswith("Solde Claude (estimé) : 0,01 $")
    # never blocking: the same request confirmed goes through (the job starts)
    confirmed = http.post("/api/runs", json={"topic": "Le roi", "confirmed": True})
    assert confirmed.status_code != 409


def test_no_known_balance_means_no_warning_and_no_error(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    http, _, _ = env
    _workdir(env)
    _book(env, monkeypatch, Down())
    answer = http.post("/api/runs", json={"topic": "Le roi"})
    assert answer.status_code == 409 and answer.json()["plan"]["warnings"] == []


def test_the_admin_key_never_appears_in_any_answer_or_log(
    env: Env,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    http, _, _ = env
    _workdir(env)
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)))
    caplog.set_level(logging.DEBUG)
    assert http.put("/api/keys/ANTHROPIC_ADMIN_KEY", json={"value": ADMIN}).status_code == 200
    http.put(
        "/api/balances/claude", json={"usd": 10, "at": (datetime.now().astimezone() - timedelta(days=2)).isoformat()}
    )
    _book(env, monkeypatch, FakeSession({"/cost_report": FakeReply(500, {})}))
    seen = [
        http.get("/api/keys").text,
        http.get("/api/balances?refresh=true").text,
        http.get("/api/install").text,
        json.dumps(http.get("/api/settings").json()),
    ]
    logger.remove(sink)
    assert all(ADMIN not in text for text in seen)
    assert ADMIN not in "\n".join(messages) + caplog.text
    claude = next(b for b in http.get("/api/balances").json()["balances"] if b["service"] == "claude")
    assert any("estimation d'après le journal" in w for w in claude["warnings"]), "admin failure falls back"
    assert http.get("/api/balances").json()["admin_key_set"] is True


def test_the_admin_key_is_a_secret_field_and_stays_out_of_the_stored_settings() -> None:
    from video_pipeline.core.config import SECRET_FIELDS, settings_to_json

    assert "anthropic_admin_key" in SECRET_FIELDS
    assert "anthropic_admin_key" not in settings_to_json(Settings(anthropic_admin_key=ADMIN))
    assert "ANTHROPIC_ADMIN_KEY" in keys.KEY_NAMES
