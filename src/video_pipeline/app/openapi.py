"""Print the OpenAPI schema of the local API (source of the front's TypeScript types).

``python -m video_pipeline.app.openapi > frontend/openapi.json``, then
``npm run gen:types`` in ``frontend/``. The CI fails when either file is stale.
"""

from __future__ import annotations

import json
import sys

from .context import AppContext
from .server import create_app


def schema() -> dict[str, object]:
    return create_app(AppContext(token="schema")).openapi()


if __name__ == "__main__":
    sys.stdout.write(json.dumps(schema(), ensure_ascii=False, indent=2, sort_keys=True) + "\n")
