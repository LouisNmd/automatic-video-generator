"""« Schéma » (#516): its state, the preparation (409 + price until confirmed), then free corrections."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

from ...core import run_state as rs
from ...core.config import Settings
from ...core.diagram_plan import Sheet, Thing
from ...workflow import diagram, diagram_choice
from ...workflow.diagram_fields import LINKS, MAX_CHARS, MAX_WORDS, Choice, FigureView, figures
from ...workflow.planning import Plan
from ..context import answers
from ..jobs import JobView


class Belief(BaseModel):
    id: str
    text: str
    #: 1-based, as shown.
    scene: int


class Person(BaseModel):
    id: str
    name: str


class DiagramScene(BaseModel):
    index: int
    sentence: str
    words: list[str]
    #: None = no sheet yet.
    sheet: Sheet | None = None
    #: ``claude`` or ``hand``.
    by: str = ""
    #: Claude's sheet can be put back.
    revertible: bool = False
    problems: list[str] = []
    outdated: list[str] = []
    objects: list[Thing] = []
    previous: list[Thing] = []
    #: Ideas asked before this scene, for a verdict.
    beliefs: list[Belief] = []


class DiagramView(BaseModel):
    #: This video is edited as a « schéma animé ».
    active: bool
    #: ``blocked``, ``never``, ``outdated`` or ``ready``.
    state: str
    why: str = ""
    #: Scenes (0-based) a preparation would ask about, and what it costs.
    outdated: list[int] = []
    usd_low: float = 0.0
    usd_high: float = 0.0
    #: Said before assembling: which scenes would have no diagram (French).
    notice: str = ""
    scenes: list[DiagramScene] = []
    figures: list[FigureView] = []
    links: list[Choice] = []
    cast: list[Person] = []
    max_chars: int = MAX_CHARS
    max_words: int = MAX_WORDS


class PrepareRequest(BaseModel):
    confirmed: bool = False
    #: Scenes (0-based) to ask again; None = only what changed.
    scenes: list[int] | None = None


class ObjectsRequest(BaseModel):
    objects: list[Thing]
    previous: list[Thing] = []


def _notice(numbers: list[int]) -> str:
    if not numbers:
        return ""
    if len(numbers) == 1:
        return f"La scène {numbers[0]} restera sans schéma."
    listed = f"{', '.join(map(str, numbers[:-1]))} et {numbers[-1]}"
    return f"{len(numbers)} scènes resteront sans schéma : {listed}."


def view(run_dir: Path, settings: Settings) -> DiagramView:
    cfg = rs.settings_of_run(run_dir, settings)
    if cfg.assembler.montage != "diagram":
        return DiagramView(active=False, state="ready")
    state = diagram_choice.state(run_dir, cfg)
    scenes: list[DiagramScene] = []
    beliefs: list[Belief] = []
    for scene in diagram_choice.scene_states(run_dir):
        sheet = scene.entry.sheet if scene.entry else None
        scenes.append(
            DiagramScene(
                index=scene.index,
                sentence=scene.sentence,
                words=scene.words,
                sheet=sheet,
                by=scene.entry.by if scene.entry else "",
                revertible=bool(scene.entry and scene.entry.proposed),
                problems=scene.problems,
                outdated=scene.outdated,
                objects=scene.objects,
                previous=scene.previous,
                beliefs=list(beliefs),
            )
        )
        if sheet and sheet.figure == "belief":
            beliefs.append(Belief(id=sheet.belief, text=sheet.text, scene=scene.index + 1))
    raw = diagram_choice.read_cast(run_dir)
    return DiagramView(
        active=True,
        state=state.state,
        why=state.why,
        outdated=state.outdated,
        usd_low=state.usd_low,
        usd_high=state.usd_high,
        notice=_notice(sorted(i + 1 for i in diagram_choice.reasons(run_dir))),
        scenes=scenes,
        figures=figures(),
        links=LINKS,
        cast=[Person(id=key, name=name) for key, name in raw],
    )


def register(
    app: FastAPI,
    run_path: Callable[[str], Path],
    editable: Callable[[str], Path],
    settings: Callable[[], Settings],
    start: Callable[..., JobView],
    needs_confirmation: Callable[[Plan], Any],
) -> None:
    @app.get("/api/runs/{run}/diagram", response_model=DiagramView)
    def get_diagram(run: str) -> DiagramView:
        with answers():
            return view(run_path(run), settings())

    @app.post("/api/runs/{run}/diagram/prepare", response_model=JobView)
    def prepare(run: str, body: PrepareRequest) -> Any:
        run_dir = editable(run)
        cfg = rs.settings_of_run(run_dir, settings())
        with answers():
            todo = diagram.work(run_dir, body.scenes)
        plan = Plan(action="diagram")
        count = len({*todo.sheets, *todo.pictures.scenes})
        plan.add("diagram", "Préparer le schéma (Claude)", diagram.estimate(cfg, todo), count=count)
        if not body.confirmed:
            return needs_confirmation(plan)
        args = ["diagram", str(run_dir), "--yes"]
        for index in body.scenes or []:
            args += ["--scene", str(index)]
        return start(args, "Préparer le schéma", run, run_dir)

    @app.put("/api/runs/{run}/diagram/{scene}", response_model=DiagramView)
    def save(run: str, scene: int, sheet: Sheet) -> DiagramView:
        run_dir = editable(run)
        with answers():
            diagram_choice.save_sheet(run_dir, scene, sheet)
            return view(run_dir, settings())

    @app.post("/api/runs/{run}/diagram/{scene}/proposed", response_model=DiagramView)
    def proposed(run: str, scene: int) -> DiagramView:
        run_dir = editable(run)
        with answers():
            diagram_choice.restore(run_dir, scene)
            return view(run_dir, settings())

    @app.put("/api/runs/{run}/diagram/{scene}/objects", response_model=DiagramView)
    def objects(run: str, scene: int, body: ObjectsRequest) -> DiagramView:
        run_dir = editable(run)
        with answers():
            diagram_choice.save_objects(run_dir, scene, body.objects, body.previous)
            return view(run_dir, settings())
