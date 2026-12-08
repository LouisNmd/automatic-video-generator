"""Local API of the app: security, working folder, runs, keys (fake keychain), settings, installation."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import keyring
import pytest
from fastapi.testclient import TestClient
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

from video_pipeline import run_state as rs
from video_pipeline.app import jobs, keys, store, updates
from video_pipeline.app.server import TOKEN_HEADER, AppContext, create_app


class MemoryKeyring(KeyringBackend):
    priority = 1  # type: ignore[assignment]

    def __init__(self) -> None:
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if (service, username) not in self.store:
            raise PasswordDeleteError(username)
        del self.store[(service, username)]


@pytest.fixture
def keychain() -> Iterator[MemoryKeyring]:
    previous = keyring.get_keyring()
    fake = MemoryKeyring()
    keyring.set_keyring(fake)
    yield fake
    keyring.set_keyring(previous)


@pytest.fixture
def support(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "support"
    monkeypatch.setenv("VIDEO_GEN_APP_SUPPORT", str(folder))
    monkeypatch.delenv("VIDEO_GEN_DATA", raising=False)
    monkeypatch.setenv("VIDEO_GEN_APP", "1")
    return folder


def make_run(output: Path, name: str, topic: str = "Le roi", **extra: Any) -> Path:
    run = output / name
    (run / "visuals").mkdir(parents=True)
    state = rs.RunState(topic=topic, created_at=extra.get("created_at", "2026-12-01T10:00:00"))
    state.mark("script", "done", detail="12 scènes")
    state.mark("voice", "failed", error="quota ElevenLabs dépassé")
    state.save(run)
    (run / rs.SCRIPT).write_text(json.dumps({"title": "Le roi 👑", "scenes": []}), encoding="utf-8")
    (run / "visuals" / "scene_00.png").write_bytes(b"\x89PNG fake")
    return run


@pytest.fixture
def client(support: Path, keychain: MemoryKeyring, tmp_path: Path) -> Iterator[tuple[TestClient, AppContext, Path]]:
    revealed: list[Path] = []
    frontend = tmp_path / "dist"
    (frontend / "assets").mkdir(parents=True)
    (frontend / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (frontend / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    ctx = AppContext(token="secret-token", reveal=revealed.append, frontend=frontend)
    with TestClient(create_app(ctx), base_url="http://127.0.0.1:8765") as http:
        http.headers[TOKEN_HEADER] = ctx.token
        http.revealed = revealed  # type: ignore[attr-defined]
        yield http, ctx, tmp_path


def test_requests_without_token_are_refused(client: tuple[TestClient, AppContext, Path]) -> None:
    http, ctx, _ = client
    anonymous = TestClient(http.app, base_url="http://127.0.0.1:8765")
    assert anonymous.get("/api/health").json()["ok"] is True
    assert anonymous.get("/api/keys").status_code == 401
    assert anonymous.get("/api/keys", headers={TOKEN_HEADER: "wrong"}).status_code == 401
    assert anonymous.get("/").status_code == 401

    opened = anonymous.get(f"/?token={ctx.token}", follow_redirects=False)
    assert opened.status_code == 303 and opened.headers["location"] == "/"
    assert (
        "httponly" in opened.headers["set-cookie"].lower() and "samesite=strict" in opened.headers["set-cookie"].lower()
    )
    assert anonymous.get("/api/keys").status_code == 200, "the cookie set by the opening URL is enough"
    assert anonymous.get("/").text == "<html>app</html>"


def test_foreign_hosts_and_origins_are_refused(client: tuple[TestClient, AppContext, Path]) -> None:
    http, _, _ = client
    assert http.get("/api/keys", headers={"host": "evil.example:8765"}).status_code == 403
    response = http.put("/api/keys/GEMINI_API_KEY", json={"value": "x"}, headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    ok = http.put("/api/keys/GEMINI_API_KEY", json={"value": "x"}, headers={"origin": "http://127.0.0.1:8765"})
    assert ok.status_code == 200


def test_first_launch_then_working_folder_with_existing_runs(client: tuple[TestClient, AppContext, Path]) -> None:
    http, _, tmp_path = client
    info = http.get("/api/app").json()
    assert info["workdir"] is None and info["default_workdir"].endswith("Video Generator")
    assert info["can_pick_folder"] is False
    assert http.get("/api/runs").status_code == 409

    workdir = tmp_path / "Mon dossier"
    make_run(workdir / "output", "20261201_100000_roi")
    make_run(workdir / "output", "20261202_100000_reine", topic="La reine", created_at="2026-12-02T10:00:00")
    (workdir / "output" / "not-a-run").mkdir()
    (workdir / ".env").write_text("ANTHROPIC_API_KEY=ignored\n", encoding="utf-8")

    assert http.put("/api/app/workdir", json={"path": "relative/path"}).status_code == 422
    info = http.put("/api/app/workdir", json={"path": str(workdir)}).json()
    assert info["workdir"] == str(workdir.resolve())
    assert json.loads((store.support_dir() / "app.json").read_text())["workdir"] == str(workdir.resolve())

    runs = http.get("/api/runs").json()
    assert [r["id"] for r in runs] == ["20261202_100000_reine", "20261201_100000_roi"]
    first = runs[1]
    assert first["title"] == "Le roi 👑" and first["topic"] == "Le roi"
    assert first["steps"]["script"] == first["steps"]["script"] | {"status": "done", "detail": "12 scènes"}
    assert first["steps"]["voice"]["error"] == "quota ElevenLabs dépassé"
    assert first["thumbnail"] == "visuals/scene_00.png" and first["has_final"] is False

    image = http.get(f"/api/runs/{first['id']}/files/visuals/scene_00.png")
    assert image.status_code == 200 and image.content == b"\x89PNG fake"
    assert http.get(f"/api/runs/{first['id']}/files/../../.env").status_code == 404
    assert http.get(f"/api/runs/{first['id']}/files/%2E%2E/%2E%2E/.env").status_code == 404
    assert http.get("/api/runs/..%2F..%2Fetc/files/passwd").status_code == 404

    assert http.post("/api/app/open", json={}).json() == {"ok": True}
    assert http.post("/api/app/open", json={"run": first["id"]}).status_code == 200
    assert http.post("/api/app/open", json={"run": "../.."}).status_code == 404
    assert http.revealed == [workdir.resolve(), workdir.resolve() / "output" / first["id"]]  # type: ignore[attr-defined]


def test_keys_go_to_the_keychain_and_never_come_back(
    client: tuple[TestClient, AppContext, Path], keychain: MemoryKeyring
) -> None:
    http, _, _ = client
    states = http.get("/api/keys").json()
    assert {s["name"] for s in states} >= {"ANTHROPIC_API_KEY", "GEMINI_API_KEY", "WAVESPEED_API_KEY"}
    assert not any(s["set"] for s in states)

    response = http.put("/api/keys/ANTHROPIC_API_KEY", json={"value": "  sk-ant-very-secret  "})
    assert response.status_code == 200
    assert "sk-ant-very-secret" not in response.text
    assert keychain.store[(keys.SERVICE, "ANTHROPIC_API_KEY")] == "sk-ant-very-secret"
    assert next(s for s in response.json() if s["name"] == "ANTHROPIC_API_KEY")["set"] is True
    assert "sk-ant-very-secret" not in http.get("/api/keys").text

    assert http.put("/api/keys/ANTHROPIC_API_KEY", json={"value": "  "}).status_code == 422
    assert http.put("/api/keys/NOT_A_KEY", json={"value": "x"}).status_code == 404
    assert http.delete("/api/keys/ANTHROPIC_API_KEY").status_code == 200
    assert (keys.SERVICE, "ANTHROPIC_API_KEY") not in keychain.store
    assert http.delete("/api/keys/ANTHROPIC_API_KEY").status_code == 200, "deleting twice is harmless"


def test_worker_gets_the_keys_through_its_environment_only(
    keychain: MemoryKeyring, support: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys.set_key("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "inherited-from-a-terminal")
    env = jobs.worker_env(tmp_path / "work")
    assert env["GEMINI_API_KEY"] == "gem-key"
    assert "ANTHROPIC_API_KEY" not in env, "a key deleted from the keychain must not survive through the app's env"
    assert env["VIDEO_GEN_APP"] == "1" and env["VIDEO_GEN_DATA"] == str(tmp_path / "work")
    argv = jobs.worker_argv("status", "RUN", "--json")
    assert argv[-5:] == ["--settings-json", str(store.settings_path()), "status", "RUN", "--json"]
    assert "gem-key" not in " ".join(argv)


def test_settings_are_validated_and_stored_without_secrets(client: tuple[TestClient, AppContext, Path]) -> None:
    http, _, _ = client
    assert http.get("/api/settings").json()["values"] == {}
    bad = http.put("/api/settings", json={"values": {"voice": {"speed": "vite"}}})
    assert bad.status_code == 422 and bad.json()["detail"] == ["voice.speed : nombre attendu"]
    assert not store.settings_path().exists(), "nothing written when invalid"

    ok = http.put("/api/settings", json={"values": {"voice": {"speed": 1.1}, "anthropic_api_key": "sk-x"}})
    assert ok.status_code == 200
    stored = json.loads(store.settings_path().read_text(encoding="utf-8"))
    assert stored["voice"]["speed"] == 1.1
    assert "anthropic_api_key" not in stored and "output_dir" not in stored and "sk-x" not in json.dumps(stored)
    assert store.load_settings_for_app().voice.speed == 1.1


def test_installation_report(client: tuple[TestClient, AppContext, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    from video_pipeline.app import health

    http, _, tmp_path = client
    monkeypatch.setattr(health, "find_tool", lambda name: None)
    checks = {c["id"]: c for c in http.get("/api/install").json()}
    assert checks["key:ANTHROPIC_API_KEY"]["level"] == "error"
    assert checks["ffmpeg"]["level"] == "error" and checks["workdir"]["detail"] == "non choisi"

    http.put("/api/keys/ANTHROPIC_API_KEY", json={"value": "k"})
    http.put("/api/app/workdir", json={"path": str(tmp_path / "w")})
    checks = {c["id"]: c for c in http.get("/api/install").json()}
    assert checks["key:ANTHROPIC_API_KEY"]["level"] == "ok"
    assert checks["workdir"]["level"] == "ok"


def test_update_banner(monkeypatch: pytest.MonkeyPatch) -> None:
    assert updates.newer("v0.4.0", "0.3.0") and not updates.newer("v0.3.0", "0.3.0")
    assert updates.parse_version("v1.10.2-beta") == (1, 10, 2)

    class Answer:
        status_code = 200

        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, str]:
            return {"tag_name": "v9.0.0", "html_url": "https://github.com/x/releases/tag/v9.0.0"}

    monkeypatch.setattr(updates.requests, "get", lambda *a, **k: Answer())
    info = updates.check_for_update("0.3.0")
    assert info.available and info.latest == "9.0.0" and info.url and info.url.endswith("v9.0.0")

    def offline(*a: Any, **k: Any) -> None:
        raise updates.requests.ConnectionError("offline")

    monkeypatch.setattr(updates.requests, "get", offline)
    assert updates.check_for_update("0.3.0").available is False


def test_front_is_served_with_spa_fallback(client: tuple[TestClient, AppContext, Path]) -> None:
    http, _, _ = client
    assert http.get("/assets/app.js").text == "console.log(1)"
    assert http.get("/reglages").text == "<html>app</html>"
    assert http.get("/../../etc/passwd").text == "<html>app</html>"
    assert http.get("/api/nope").status_code == 404


def test_unreachable_keychain_is_explained(client: tuple[TestClient, AppContext, Path]) -> None:
    from keyring.backends.fail import Keyring as NoKeyring

    http, _, _ = client
    keyring.set_keyring(NoKeyring())
    response = http.get("/api/keys")
    assert response.status_code == 503 and "Trousseau macOS inaccessible" in response.json()["detail"]
    checks = http.get("/api/install").json()
    assert checks[0]["id"] == "keychain" and checks[0]["level"] == "error"


def test_local_server_starts_on_a_random_port(support: Path) -> None:
    import requests

    from video_pipeline.app.launcher import LocalServer

    server = LocalServer(AppContext(token="t"))
    server.start()
    try:
        assert server.port > 0 and server.open_url.endswith("/?token=t")
        assert requests.get(f"{server.base_url}/api/health", timeout=5).json()["ok"] is True
        assert requests.get(f"{server.base_url}/api/app", timeout=5).status_code == 401
    finally:
        server.stop()
