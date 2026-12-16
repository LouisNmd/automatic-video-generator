"""Stands for ``video-gen worker`` in the app tests: JSON lines on stdout, like the real one."""

import json
import os
import sys
import time


def out(**event: object) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


args = sys.argv[1:]
command = args[0] if args else ""
if command == "generate":
    out(type="run", run="20261208_120000_nouveau", path="/tmp/x", topic=args[1])
    out(type="step", step="script", status="started")
    out(type="step", step="script", status="done", detail="12 scènes")
    out(type="result", ok=True, command="generate", run="20261208_120000_nouveau", path="/tmp/x")
elif command == "suggest":
    out(type="result", ok=True, command="suggest", data={"themes": [{"title": "Le roi", "hook": "h", "angle": "a"}]})
elif command in ("animate", "assemble", "resume", "regenerate"):
    out(type="step", step="clips" if command != "resume" else "voice", status="started")
    out(type="log", level="INFO", message="argv " + " ".join(args))
    # Sleeps only on request (``--slow`` or FAKE_WORKER_SLOW=1): a test that needs a task still running asks for it,
    # every other one ends at once and checks the end (#214).
    if "--slow" in " ".join(args) or os.environ.get("FAKE_WORKER_SLOW") == "1":
        time.sleep(30)
    out(type="result", ok=True, command=command)
elif command == "blocked":
    out(type="error", ok=False, command="resume", kind="FactCheckBlocked", message="Affirmations jugées fausses")
    sys.exit(1)
else:
    print("Traceback: boom", file=sys.stderr, flush=True)
    sys.exit(2)
