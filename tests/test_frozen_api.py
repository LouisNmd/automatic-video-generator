"""The API does not move while the server is reorganised (#445): same schema, same routes, in the same order.

The order matters: ``/{full_path:path}`` must stay last, or it would answer for the routes declared after it. To write
the list again (not in the « structure du code » series)::

    REGENERATE_FROZEN=1 pytest tests/test_frozen_api.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from video_pipeline.app.openapi import schema
from video_pipeline.app.server import AppContext, create_app

ROOT = Path(__file__).parent.parent
ROUTES = Path(__file__).parent / "fixtures" / "routes_attendues.json"


def _routes(app: Any) -> list[str]:
    return [
        f"{','.join(sorted(getattr(route, 'methods', None) or []))} {route.path} {getattr(route, 'name', '')}"
        for route in app.routes
    ]


def test_the_schema_is_the_one_the_front_was_typed_from() -> None:
    committed = json.loads((ROOT / "frontend" / "openapi.json").read_text(encoding="utf-8"))
    assert json.loads(json.dumps(schema())) == committed


def test_the_routes_keep_their_names_and_order() -> None:
    found = _routes(create_app(AppContext(token="routes")))
    if os.environ.get("REGENERATE_FROZEN"):
        ROUTES.write_text(json.dumps(found, indent=1) + "\n", encoding="utf-8")
        pytest.skip("Routes réécrites")
    assert found == json.loads(ROUTES.read_text(encoding="utf-8"))
