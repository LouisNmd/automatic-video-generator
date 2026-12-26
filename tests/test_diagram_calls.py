"""The two Claude calls of the « schéma animé » (#515): sighting and plan. No network nor key."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("cv2")

import cv2
import numpy as np
from loguru import logger

from video_pipeline.app.cli import build_parser, run_command
from video_pipeline.core.config import Settings
from video_pipeline.core.diagram_plan import (
    DiagramPlan,
    SceneSighting,
    Sightings,
    Thing,
    load_plan,
    load_sightings,
    save_plan,
    save_sightings,
)
from video_pipeline.core.prompt_files import load_system_prompt
from video_pipeline.engines.diagram import planner, sighting
from video_pipeline.workflow import diagram
from video_pipeline.workflow.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]
STORIES = ["newton", "darwin", "tartaglia"]
TEXTS = ["Que cache ce prisme ?", "Newton perce un trou dans son volet.", "La lumière traverse le prisme."]


def _picture(path: Path, width: int = 768, height: int = 1344, shade: int = 80) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.full((height, width, 3), shade, np.uint8))


def _run(run_dir: Path, texts: list[str] = TEXTS) -> Path:
    for i in range(len(texts)):
        _picture(run_dir / "visuals" / f"scene_{i:02d}.png", shade=60 + i)
    _picture(run_dir / "visuals" / "cast" / "newton.png", 1000, 1000)
    script = {
        "cast": [{"id": "newton", "name": "Isaac Newton"}],
        "setting": "England, 1666",
        "scenes": [{"text": t, "beat": "hook", "shot": {"characters": ["newton"]}} for t in texts],
    }
    scenes = [
        {
            "index": i,
            "text": t,
            "audio_path": "",
            "start": i * 2,
            "duration": 2,
            "words": [
                {"text": w, "start": i * 2 + 0.1 * n, "end": i * 2 + 0.1 * n + 0.1} for n, w in enumerate(t.split())
            ],
        }
        for i, t in enumerate(texts)
    ]
    (run_dir / "script.json").write_text(json.dumps(script, ensure_ascii=False), "utf-8")
    (run_dir / "timeline.json").write_text(json.dumps({"voice_engine": "edge-tts", "scenes": scenes}), "utf-8")
    return run_dir


def _box(x1: int = 100, y1: int = 200, x2: int = 400, y2: int = 600) -> dict[str, int]:
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2}


def _sheet(index: int, **fields: Any) -> dict[str, Any]:
    empty: dict[str, Any] = {name: "" for name in planner._Planned.model_fields}
    empty |= {"index": index, "figure": "picture", "triggers": [], "pairs": [], "points": [], "bars": [], "items": []}
    empty |= {"value": 0, "together": False, "left": {"kind": "none", "name": ""}}
    empty |= {"right": {"kind": "none", "name": ""}}
    return empty | fields


def _magnifier(index: int, **fields: Any) -> dict[str, Any]:
    return _sheet(
        index, **{"figure": "magnifier", "focus": "prisme", "text": "LE PRISME", "triggers": ["prisme"]} | fields
    )


class _Claude:
    """Answers each schema with what the test prepared, and keeps what it was sent."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []
        self.sighted: list[dict[str, Any]] = []
        self.planned: list[list[dict[str, Any]] | Exception] = []

    def parse(self, system: str, user: Any, schema: Any, **kwargs: Any) -> Any:
        self.calls.append((schema.__name__, system, user))
        if schema.__name__ == "_Sighted":
            scenes = [int(b["text"].split()[1]) for b in user if b.get("text", "").startswith("Scène")]
            default = {
                "scenes": [
                    {"index": i, "objects": [{"name": "Le Prisme", "box": _box()}], "heads": []} for i in scenes
                ],
                "characters": [{"id": "newton", "head": _box(10, 10, 300, 300)}],
            }
            return schema.model_validate(self.sighted.pop(0) if self.sighted else default)
        answer = self.planned.pop(0) if self.planned else [_magnifier(0), _sheet(1), _sheet(2)]
        if isinstance(answer, Exception):
            raise answer
        return schema.model_validate({"scenes": answer})


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch) -> _Claude:
    fake = _Claude()
    monkeypatch.setattr(sighting, "LLMClient", lambda settings: fake)
    monkeypatch.setattr(planner, "LLMClient", lambda settings: fake)
    return fake


def _settings() -> Settings:
    return Settings(anthropic_api_key="sk-secret")


def _images(content: list[dict[str, Any]]) -> list[tuple[int, int]]:
    sizes = []
    for block in content:
        if block["type"] == "image":
            assert block["transformations"] == {"oversized_image": "error"}
            data = np.frombuffer(base64.b64decode(block["source"]["data"]), np.uint8)
            height, width = cv2.imdecode(data, cv2.IMREAD_COLOR).shape[:2]
            sizes.append((width, height))
    return sizes


def test_one_command_writes_the_two_files_then_costs_nothing(tmp_path: Path, claude: _Claude) -> None:
    run_dir, lines = _run(tmp_path / "run"), []
    sink = logger.add(lines.append, level="DEBUG")
    try:
        first = Pipeline(_settings()).prepare_diagram(run_dir)
        second = Pipeline(_settings()).prepare_diagram(run_dir)
    finally:
        logger.remove(sink)

    assert first == {"images": 4, "sheets": 3} and second == {"images": 0, "sheets": 0}
    assert [name for name, _, _ in claude.calls] == ["_Sighted", "_Answer"]
    _, system, content = claude.calls[0]
    assert "756 pixels de large et 1344" in system and "{width}" not in system
    texts = [block["text"] for block in content if block["type"] == "text"]
    assert texts[0] == f"Scène 0 : « {TEXTS[0]} »" and texts[3].startswith(
        "Portrait : newton (Isaac Newton), 756 × 756"
    )
    assert _images(content) == [(756, 1344)] * 3 + [(756, 756)]
    assert "personnages : newton" in claude.calls[1][2] and "année dite" not in claude.calls[1][2]
    assert load_plan(run_dir).sheet(0).figure == "magnifier"
    seen = load_sightings(run_dir)
    assert seen.scene(0).objects[0].name == "prisme" and seen.characters["newton"].head == (13, 13, 397, 397)
    assert not any("sk-secret" in str(line) for line in lines)


@pytest.mark.parametrize(("width", "height"), [(768, 1344), (1000, 1000), (1600, 900)])
def test_pixels_of_the_sent_picture_become_thousandths(tmp_path: Path, width: int, height: int) -> None:
    _picture(tmp_path / "a.png", width, height)
    _, sent_w, sent_h = sighting.encoded(tmp_path / "a.png", drawing=False)
    assert sent_w <= sighting.WIDTH and sent_h <= sighting.HEIGHT
    assert sent_w / sent_h == pytest.approx(width / height, rel=0.01)
    half = sighting._Box(x1=sent_w // 2, y1=sent_h // 4, x2=sent_w, y2=sent_h // 2)
    assert sighting._box(half, (sent_w, sent_h), "x") == pytest.approx((500, 250, 1000, 500), abs=2)


@pytest.mark.parametrize(
    ("box", "expected"),
    [
        ((400, 600, 100, 200), (132, 149, 529, 446)),  # upside down
        ((-50, -50, 400, 600), (0, 0, 529, 446)),  # clamped
        ((100, 100, 105, 600), None),  # too thin
        ((0, 0, 756, 1344), None),  # the whole picture
    ],
)
def test_a_box_is_checked_without_another_call(box: tuple[int, ...], expected: tuple[int, ...] | None) -> None:
    found = sighting._Box(**dict(zip(("x1", "y1", "x2", "y2"), box, strict=True)))
    assert sighting._box(found, (756, 1344), "x") == expected


def test_names_are_short_without_article_and_the_largest_box_wins() -> None:
    scene = sighting._Scene(
        index=0,
        objects=[
            sighting._Thing(name="L'Arbre", box=sighting._Box(**_box(0, 0, 100, 100))),
            sighting._Thing(name="un arbre", box=sighting._Box(**_box(0, 0, 300, 300))),
            sighting._Thing(name="le très grand arbre creux", box=sighting._Box(**_box())),
        ],
        heads=[],
    )
    hand = Thing(name="clé", box=(1, 1, 50, 50), by="hand")
    picture = sighting.Picture(Path("a.png"), "abc")
    seen = sighting._scene(scene, picture, (756, 1344), SceneSighting(drawing="abc", objects=[hand]))
    assert [(o.name, o.box[2]) for o in seen.objects] == [("clé", 50), ("arbre", 397)]
    redrawn = sighting._scene(scene, picture, (756, 1344), SceneSighting(drawing="old", objects=[hand]))
    assert [o.name for o in redrawn.objects] == ["arbre"]


def test_only_what_changed_is_sent_and_hand_choices_survive(tmp_path: Path, claude: _Claude) -> None:
    run_dir = _run(tmp_path / "run")
    Pipeline(_settings()).prepare_diagram(run_dir)
    plan = load_plan(run_dir)
    plan.scenes["0"].by = "hand"
    save_plan(run_dir, plan)
    seen = load_sightings(run_dir)
    seen.scenes["1"].objects[0].by = "hand"
    seen.scenes["1"].objects[0].box = (1, 2, 30, 40)
    save_sightings(run_dir, seen)
    claude.calls.clear()

    _picture(run_dir / "visuals" / "scene_02.png", shade=200)
    Pipeline(_settings()).prepare_diagram(run_dir)
    assert [name for name, _, _ in claude.calls] == ["_Sighted"]
    assert len(_images(claude.calls[0][2])) == 1

    claude.calls.clear()
    claude.planned = [[_sheet(1)]]
    Pipeline(_settings()).prepare_diagram(run_dir, [0, 1])
    assert load_plan(run_dir).scenes["0"].by == "hand" and load_plan(run_dir).sheet(0).figure == "magnifier"
    assert load_sightings(run_dir).scene(1).objects[0].box == (1, 2, 30, 40)
    asked = claude.calls[1][2]
    assert "Rends la fiche des scènes 1," in asked and "déjà choisi, ne pas changer" in asked


def test_only_refused_scenes_are_asked_again_then_become_pictures(tmp_path: Path, claude: _Claude) -> None:
    run_dir = _run(tmp_path / "run")
    wrong = _magnifier(2, focus="licorne", link="MAIS")
    claude.planned = [[_magnifier(0), _sheet(1), wrong, _sheet(9)], [wrong]]
    Pipeline(_settings()).prepare_diagram(run_dir)

    retry = claude.calls[2][2]
    assert "Rends seulement les scènes 2." in retry and "- scène 2 : " in retry and "- scène 0 : " not in retry
    plan = load_plan(run_dir)
    assert plan.sheet(2).figure == "picture" and plan.sheet(2).link == "MAIS" and plan.sheet(0).figure == "magnifier"
    assert set(plan.scenes) == {"0", "1", "2"}


def test_a_failing_second_call_keeps_the_first(tmp_path: Path, claude: _Claude) -> None:
    run_dir = _run(tmp_path / "run")
    claude.planned = [[_magnifier(0), _sheet(1)], RuntimeError("panne")]  # scene 3 missing
    Pipeline(_settings()).prepare_diagram(run_dir)
    assert load_plan(run_dir).sheet(0).figure == "magnifier" and set(load_plan(run_dir).scenes) == {"0", "1", "2"}


def test_a_failing_plan_keeps_the_sighting_already_paid(tmp_path: Path, claude: _Claude) -> None:
    run_dir = _run(tmp_path / "run")
    claude.planned = [[]]
    with pytest.raises(RuntimeError, match="aucune fiche"):
        Pipeline(_settings()).prepare_diagram(run_dir)
    assert load_sightings(run_dir).scenes and load_plan(run_dir) == DiagramPlan()


def test_nothing_is_called_without_a_voice_a_drawing_or_a_key(tmp_path: Path, claude: _Claude) -> None:
    run_dir = _run(tmp_path / "run")
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        Pipeline(Settings(anthropic_api_key="")).prepare_diagram(run_dir)
    with pytest.raises(ValueError, match="Scène 9 inconnue"):
        diagram.work(run_dir, [8])
    (run_dir / "visuals" / "scene_01.png").unlink()
    with pytest.raises(ValueError, match="l'image de la scène 2"):
        diagram.work(run_dir)
    (run_dir / "timeline.json").unlink()
    with pytest.raises(ValueError, match="Pas encore de voix"):
        diagram.work(run_dir)
    assert claude.calls == []


def test_the_command_announces_the_cost_first(tmp_path: Path, claude: _Claude) -> None:
    run_dir, parser = _run(tmp_path / "run"), build_parser()
    found = run_command(parser.parse_args(["diagram", str(run_dir), "--plan"]), _settings())
    assert 0 < found["usd_low"] < found["usd_high"] < 1
    with pytest.raises(ValueError, match="--yes"):
        run_command(parser.parse_args(["diagram", str(run_dir)]), _settings())
    assert claude.calls == []
    run_command(parser.parse_args(["diagram", str(run_dir), "--yes"]), _settings())
    assert len(claude.calls) == 2 and isinstance(load_sightings(run_dir), Sightings)


def test_the_schema_sent_has_no_optional_field_nor_union() -> None:
    from video_pipeline.connectors.claude import _json_format

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            assert not {"anyOf", "oneOf", "allOf"} & set(node)
            if node.get("type") == "object":
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for schema in (planner._Answer, sighting._Sighted):
        walk(_json_format(schema)["schema"])


def test_no_sentence_nor_word_of_a_judged_story_is_in_a_prompt() -> None:
    prompts = (
        load_system_prompt("diagram_plan_system.txt") + load_system_prompt("diagram_sighting_system.txt")
    ).lower()
    for name in STORIES:
        folder = ROOT / "tests" / "fixtures" / "diagram" / name
        script = json.loads((folder / "script.json").read_text("utf-8"))
        plan = json.loads((folder / "plan.json").read_text("utf-8"))
        written = [scene["text"] for scene in script["scenes"]]
        written += [e["sheet"].get("text", "") for e in plan["scenes"].values()]
        for text in written:
            assert len(text.split()) < 3 or text.lower() not in prompts, text


def test_the_measure_writes_a_report_and_leaves_the_video_alone(
    tmp_path: Path, claude: _Claude, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import eval_diagram

    run_dir = _run(tmp_path / "run")
    reference = tmp_path / "reference"
    reference.mkdir()
    boxes = {"0": {"objects": [{"name": "prisme", "box": [132, 149, 529, 446]}]}}
    (reference / "sightings.json").write_text(json.dumps({"scenes": boxes}), "utf-8")
    before = sorted(p.relative_to(run_dir) for p in run_dir.rglob("*"))
    monkeypatch.setattr(eval_diagram, "load_settings", _settings)
    monkeypatch.setattr(
        "sys.argv", ["eval", str(run_dir), "--out", str(tmp_path / "out"), "--reference", str(reference)]
    )

    eval_diagram.main()

    page = (tmp_path / "out" / "index.html").read_text("utf-8")
    assert "Scène 3" in page and "prisme" in page and "100% (1/1)" in page and "1.00" in page
    assert sorted(p.relative_to(run_dir) for p in run_dir.rglob("*")) == before
    assert "sk-secret" not in page + capsys.readouterr().out


def test_the_measure_checks_every_video_before_paying(
    tmp_path: Path, claude: _Claude, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import eval_diagram

    ready, mute = _run(tmp_path / "ready"), _run(tmp_path / "mute")
    (mute / "timeline.json").unlink()
    monkeypatch.setattr(eval_diagram, "load_settings", _settings)
    monkeypatch.setattr("sys.argv", ["eval", str(ready), str(mute), "--out", str(tmp_path / "out")])

    with pytest.raises(SystemExit):
        eval_diagram.main()

    message = capsys.readouterr().err
    assert claude.calls == [] and "mute" in message and "Pas encore de voix" in message


def test_the_measure_keeps_what_was_paid_when_a_later_video_fails(
    tmp_path: Path, claude: _Claude, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import eval_diagram

    first, second = _run(tmp_path / "first"), _run(tmp_path / "second")
    claude.planned = [[_magnifier(0), _sheet(1), _sheet(2)], RuntimeError("panne")]
    monkeypatch.setattr(eval_diagram, "load_settings", _settings)
    monkeypatch.setattr("sys.argv", ["eval", str(first), str(second), "--out", str(tmp_path / "out")])

    with pytest.raises(RuntimeError, match="panne"):
        eval_diagram.main()

    assert "first" in (tmp_path / "out" / "index.html").read_text("utf-8")
    assert load_plan(tmp_path / "out" / "first").sheet(0).figure == "magnifier"
