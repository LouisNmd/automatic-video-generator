"""The hook engine (#188): filters, judges, ranking, files. No network: the model is a fake that records what it got."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from video_pipeline import costs
from video_pipeline import run_state as rs
from video_pipeline.config import Settings
from video_pipeline.fact_checker import ClaimCheck, FactCheckReport
from video_pipeline.hook_engine import (
    FINALISTS,
    MAX_AUTHOR_CHECKS,
    MAX_RANKED,
    AuthorCheck,
    Candidate,
    CandidateBatch,
    Evidence,
    HookEngine,
    HookEntry,
    HookError,
    HookResult,
    PairChoice,
    ViewerReading,
    author_problems,
    filter_problems,
    material_of,
    pick_finalists,
    run_hook,
    viewer_problems,
)
from video_pipeline.script_models import Script, Shot, Staging

EXAMPLE = json.loads(Path("examples/script_example.json").read_text(encoding="utf-8"))


def _shot(motion: str = "A man lifts a heavy iron key above his head and walks into the sea.") -> Shot:
    return Shot(
        frame="Close-up: a man holds a heavy iron key over his head", motion=motion, characters=["edward"],
        camera="static", light="low light",
    )  # fmt: skip


def _staging(trigger: str = "clé") -> Staging:
    return Staging(
        subject="character", action="reacts", framing="close_up", trigger=trigger,
        decor="a quiet harbour at dawn", decor_id="harbour", object="", target="",
    )  # fmt: skip


def cand(
    text: str, family: str = "defies_sense", form: str = "statement", claim: str = "Il garde la clé.", **kw: Any
) -> Candidate:
    data: dict[str, Any] = dict(
        text=text, family=family, form=form, claim_scene=1, claim=claim, facing="front", shot=_shot(),
        staging=_staging(text.split()[-1].strip(".?!")), sound="sea waves", open_question="Pourquoi ?",
        answered_in_scene=3, edits=[], script_evidence=Evidence(scene=1, passage="Angleterre, janvier 1936"),
    )  # fmt: skip
    data.update(kw)
    return Candidate(**data)


def report(verdicts: dict[str, str] | None = None) -> FactCheckReport:
    verdicts = verdicts or {"Il garde la clé.": "confirmed", "Il a vingt ans.": "confirmed"}
    checks = [
        ClaimCheck(scene=1, claim=c, verdict=v, explanation="ok", correction="", source_numbers=[])  # type: ignore[arg-type]
        for c, v in verdicts.items()
    ]
    return FactCheckReport(script_hash="h", checks=checks, sources=[])


class FakeLLM:
    """Answers by schema; every call is recorded with what the model received."""

    def __init__(self, texts: list[Candidate], viewer: ViewerReading | None = None) -> None:
        self.texts = texts
        self.calls: list[tuple[str, str, str]] = []
        self.viewer = viewer or good_viewer()
        self.author = AuthorCheck(
            ending_matches_payoff=False, image_gives_payoff=False, shows_cause=False, gives_result_and_means=False,
            false_alone=False, answered_in_story=True, answered_with_edits=True,
        )  # fmt: skip
        self.prefer: str | None = None
        self.fail: set[str] = set()

    def parse(
        self, system: str, user: Any, schema: type, *, model: str | None = None, max_tokens: int | None = None
    ) -> Any:
        self.calls.append((schema.__name__, system, str(user)))
        if schema.__name__ in self.fail:
            raise ValueError("Réponse structurée inutilisable (stop_reason=refusal)")
        if schema is CandidateBatch:
            return CandidateBatch(candidates=self.texts)
        if schema is ViewerReading:
            return self.viewer
        if schema is AuthorCheck:
            return self.author
        text = str(user)
        a, _ = text.split("Accroche B")
        if self.prefer is not None:  # the fake likes the sentence containing ``prefer``, whatever its position
            return PairChoice(stays="A" if self.prefer in a else "B")
        return PairChoice(stays="A")  # always the first: a pure position effect


def good_viewer() -> ViewerReading:
    return ViewerReading(
        who="un homme", unidentified_people=0, question="Pourquoi garde-t-il cette clé ?",
        ordinary_explanations=["une porte", "un héritage", "un trésor"], explanations_effortless=False,
        imagined_ending="il ouvre un coffre", guess_from_image_alone="un homme et une clé", humor=False,
        anachronistic_country=False,
    )  # fmt: skip


@pytest.fixture
def settings() -> Settings:
    return Settings()


def entries_of(settings: Settings, written: list[Candidate], rep: FactCheckReport | None = None) -> HookEngine:
    return HookEngine(settings, FakeLLM(written))  # type: ignore[arg-type]


def run_engine(
    settings: Settings, written: list[Candidate], rep: FactCheckReport | None = None, llm: FakeLLM | None = None
) -> tuple[HookResult, FakeLLM]:
    fake = llm or FakeLLM(written)
    engine = HookEngine(settings, fake)  # type: ignore[arg-type]
    return engine.run(copy.deepcopy(EXAMPLE), rep or report()), fake


def entry_of(text: str, settings: Settings, **kw: Any) -> HookEntry:
    c = cand(text, **kw)
    return HookEntry(id=1, text=c.text, family=c.family, form=c.form, claim_scene=c.claim_scene, claim=c.claim,
                     shot=c.shot, staging=c.staging, sound=c.sound)  # fmt: skip


# ------------------------------------------------------------------ filters


def test_material_keeps_confirmed_and_doubtful_claims_only() -> None:
    rep = report({"a": "confirmed", "b": "doubtful", "c": "false", "d": "unverified"})
    assert [m.claim for m in material_of(rep)] == ["a", "b"]


def test_a_hook_longer_than_the_limit_is_refused_and_the_default_is_nine_words(settings: Settings) -> None:
    assert settings.project.max_hook_words == 9
    long = entry_of("Un homme porte une lourde clé de fer jusqu'à la mer froide", settings)
    assert any("mots, maximum 9" in p for p in filter_problems(long, report(), settings, []))
    short = entry_of("Il garde la clé.", settings)
    assert filter_problems(short, report(), settings, []) == []


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("En 1896, il garde la clé.", "année"),
        ("Bonjour, il garde la clé.", "salutation"),
        ("Il garde la clé, ça va vous surprendre.", "annonce vide"),
        ("Vous n'allez pas croire cette clé.", "annonce vide"),
    ],
)
def test_year_greeting_and_empty_announcement_are_refused(settings: Settings, text: str, reason: str) -> None:
    problems = filter_problems(entry_of(text, settings), report(), settings, [])
    assert any(reason in p for p in problems), problems


def test_the_original_claim_must_exist_and_have_a_permitted_verdict(settings: Settings) -> None:
    unknown = entry_of("Il garde la clé.", settings, claim="Un fait inventé.")
    assert any("n'existe pas" in p for p in filter_problems(unknown, report(), settings, []))
    for verdict in ("false", "unverified"):
        rep = report({"Il garde la clé.": verdict})
        problems = filter_problems(entry_of("Il garde la clé.", settings), rep, settings, [])
        assert any("interdite" in p for p in problems), verdict


def test_a_doubtful_claim_needs_the_legend_in_the_sentence(settings: Settings) -> None:
    rep = report({"Il garde la clé.": "doubtful"})
    assert any("douteuse" in p for p in filter_problems(entry_of("Il garde la clé.", settings), rep, settings, []))
    legend = entry_of("Selon la légende, il garde la clé.", settings)
    assert filter_problems(legend, rep, settings, []) == []


def test_a_staging_without_a_valid_trigger_or_with_a_turn_in_the_shot_is_refused(settings: Settings) -> None:
    bad_trigger = entry_of("Il garde la clé.", settings)
    bad_trigger.staging = _staging("banane")
    assert any("trigger" in p for p in filter_problems(bad_trigger, report(), settings, []))
    turning = entry_of("Il garde la clé.", settings)
    turning.shot = _shot("A man stands in profile, then turns to face the camera.")
    assert any("de face puis de profil" in p for p in filter_problems(turning, report(), settings, []))


def test_two_almost_identical_sentences_keep_only_the_first(settings: Settings) -> None:
    first = entry_of("Il garde la clé de fer.", settings)
    first.id = 0
    second = entry_of("Il garde la clé de fer !", settings)
    assert any("presque identique" in p for p in filter_problems(second, report(), settings, [first]))


# ------------------------------------------------------------------ the judges decide in code


def test_the_viewer_refuses_each_listed_case() -> None:
    assert viewer_problems(good_viewer()) == []
    for field, value, text in (
        ("unidentified_people", 2, "plus d'une personne"),
        ("question", "  ", "aucune question"),
        ("explanations_effortless", True, "trop vague"),
        ("humor", True, "humour"),
        ("anachronistic_country", True, "pays"),
    ):
        reading = good_viewer().model_copy(update={field: value})
        assert any(text in p for p in viewer_problems(reading)), field
    assert viewer_problems(good_viewer().model_copy(update={"unidentified_people": 1})) == []


def test_the_author_refuses_each_listed_case() -> None:
    ok = AuthorCheck(
        ending_matches_payoff=False, image_gives_payoff=False, shows_cause=False, gives_result_and_means=False,
        false_alone=False, answered_in_story=True, answered_with_edits=False,
    )  # fmt: skip
    assert author_problems(ok) == []
    for field, text in (
        ("ending_matches_payoff", "vraie chute"),
        ("image_gives_payoff", "image seule"),
        ("shows_cause", "cause"),
        ("gives_result_and_means", "résultat et le moyen"),
        ("false_alone", "faux"),
    ):
        assert any(text in p for p in author_problems(ok.model_copy(update={field: True}))), field
    nothing = ok.model_copy(update={"answered_in_story": False, "answered_with_edits": False})
    assert any("ne répond pas" in p for p in author_problems(nothing))
    assert author_problems(ok.model_copy(update={"answered_in_story": False, "answered_with_edits": True})) == []


# ------------------------------------------------------------------ the whole engine


def test_the_judge_never_gets_the_script_the_title_or_the_family(settings: Settings) -> None:
    result, fake = run_engine(settings, [cand("Il garde la clé.", family="mysterious_object")])
    viewer_calls = [c for c in fake.calls if c[0] == "ViewerReading"]
    assert viewer_calls
    forbidden = [EXAMPLE["title"], "mysterious_object", "defies_sense", "renoncer à tout un empire"]
    for _, system, user in viewer_calls:
        for secret in forbidden:
            assert secret not in system and secret not in user
    for _, _, user in (c for c in fake.calls if c[0] == "PairChoice"):
        assert EXAMPLE["title"] not in user and "mysterious_object" not in user
    assert result.finalists


def test_the_current_hook_competes_and_can_win(settings: Settings) -> None:
    current = "Un roi pose sa plume."
    result, _ = run_engine(settings, [cand("Il garde la clé."), cand("Pourquoi cette clé ?", form="question")],
                           llm=_preferring(settings, "plume"))  # fmt: skip
    assert result.entries[0].source == "current" and result.entries[0].text == current
    assert result.entries[0].status == "finalist" and result.entries[0].rank == 1


def _preferring(settings: Settings, word: str) -> FakeLLM:
    fake = FakeLLM([cand("Il garde la clé."), cand("Pourquoi cette clé ?", form="question")])
    fake.prefer = word
    return fake


def test_the_ranking_does_not_depend_on_the_position_of_the_sentences(settings: Settings) -> None:
    """A fake that always answers « A » gives every candidate the same points: position decides nothing."""
    written = [cand("Il garde la clé."), cand("Pourquoi cette clé ?", form="question", family="contradiction")]
    result, _ = run_engine(settings, written)
    points = {e.points for e in result.entries if e.points is not None}
    assert len(points) == 1, "each sentence wins once as A and loses once as B"
    reversed_result, _ = run_engine(settings, list(reversed(written)))
    assert {e.text for e in result.entries if e.status == "finalist"} == {
        e.text for e in reversed_result.entries if e.status == "finalist"
    }


def test_a_pairwise_preference_is_kept_in_both_orders(settings: Settings) -> None:
    written = [
        cand("Il garde la clé."),
        cand("Pourquoi cette clé de fer ?", form="question", family="contradiction", staging=_staging("clé")),
    ]
    fake = FakeLLM(written)
    fake.prefer = "de fer"
    result, _ = run_engine(settings, written, llm=fake)
    winner = next(e for e in result.entries if e.rank == 1)
    assert "de fer" in winner.text
    assert winner.points is not None and winner.points >= 4


def test_every_refusal_says_where_and_why(settings: Settings) -> None:
    written = [
        cand("En 1896, il garde la clé."),
        cand("Il garde la clé de fer.", family="strange_gesture"),
    ]
    fake = FakeLLM(written)
    fake.author = fake.author.model_copy(update={"shows_cause": True})
    result, _ = run_engine(settings, written, llm=fake)
    year = result.entries[1]
    assert year.status == "refused" and year.stage == "filters" and year.reasons
    caused = result.entries[2]
    assert caused.status == "refused" and caused.stage == "author" and any("cause" in r for r in caused.reasons)
    assert caused.viewer is not None and caused.author is not None


def test_no_survivor_means_a_weak_subject_with_the_reason_and_never_a_block(settings: Settings) -> None:
    viewer = good_viewer().model_copy(update={"question": ""})
    result, _ = run_engine(settings, [cand("Il garde la clé.")], llm=FakeLLM([cand("Il garde la clé.")], viewer))
    assert result.weak_subject and result.finalists == []
    assert "aucune question" in result.reason and result.reason.startswith("Aucune accroche")


def test_an_unusable_judge_answer_refuses_that_candidate_and_warns(settings: Settings) -> None:
    fake = FakeLLM([cand("Il garde la clé.")])
    fake.fail = {"ViewerReading"}
    result, _ = run_engine(settings, [], llm=fake)
    assert result.weak_subject and result.warnings
    assert all("le juge n'a pas pu répondre" in e.reasons[0] for e in result.entries if e.stage == "viewer")


def test_an_unusable_comparison_is_a_tie(settings: Settings) -> None:
    fake = FakeLLM([cand("Il garde la clé."), cand("Pourquoi cette clé ?", form="question", family="contradiction")])
    fake.fail = {"PairChoice"}
    result, _ = run_engine(settings, [], llm=fake)
    assert result.finalists and result.warnings


def test_an_unusable_candidate_batch_stops_with_a_french_error(settings: Settings) -> None:
    fake = FakeLLM([])
    fake.fail = {"CandidateBatch"}
    with pytest.raises(HookError, match="n'ont pas pu être écrites"):
        run_engine(settings, [], llm=fake)


def test_only_confirmed_claims_are_a_starting_point(settings: Settings) -> None:
    with pytest.raises(HookError, match="Aucune affirmation confirmée"):
        run_engine(settings, [cand("Il garde la clé.")], rep=report({"x": "false"}))


def test_the_candidates_prompt_asks_for_the_families_questions_and_nine_words(settings: Settings) -> None:
    _, fake = run_engine(settings, [cand("Il garde la clé.")])
    system = next(s for name, s, _ in fake.calls if name == "CandidateBatch")
    assert "9 mots au plus" in system and "défie le bon sens" in system
    assert "Au moins 2 candidates" in system and "Au moins 9 candidates sont des questions" in system
    user = next(u for name, _, u in fake.calls if name == "CandidateBatch")
    assert "[confirmed] Il garde la clé." in user and "Il a vingt ans." in user


def test_finalists_have_different_families_when_possible_and_few_are_ranked() -> None:
    def e(i: int, family: str) -> HookEntry:
        c = cand("Il garde la clé.")
        return HookEntry(id=i, text=f"t{i}", family=family, form="statement", shot=c.shot, staging=c.staging)

    ordered = [e(1, "a"), e(2, "a"), e(3, "b"), e(4, "c")]
    assert [x.id for x in pick_finalists(ordered)] == [1, 3, 4]
    assert [x.id for x in pick_finalists(ordered[:2])] == [1, 2]
    assert FINALISTS == 3 and MAX_RANKED >= FINALISTS and MAX_AUTHOR_CHECKS >= MAX_RANKED


# ------------------------------------------------------------------ files, costs, never touching the script


def _run(tmp_path: Path, rep: FactCheckReport | None = None) -> Path:
    (tmp_path / rs.SCRIPT).write_text(json.dumps(EXAMPLE, ensure_ascii=False), encoding="utf-8")
    if rep is not False:  # type: ignore[comparison-overlap]
        (tmp_path / rs.FACTCHECK).write_text((rep or report()).model_dump_json(), encoding="utf-8")
    return tmp_path


def test_run_hook_writes_hook_json_and_never_changes_the_script(tmp_path: Path, settings: Settings) -> None:
    run = _run(tmp_path)
    before = (run / rs.SCRIPT).read_bytes()
    result = run_hook(run, settings, FakeLLM([cand("Il garde la clé.")]))  # type: ignore[arg-type]
    assert (run / rs.SCRIPT).read_bytes() == before
    saved = HookResult.load(run)
    assert saved is not None and saved.finalists == result.finalists
    assert len(saved.script_hash) == 64 and len(saved.factcheck_hash) == 64
    assert not any(str(run) in line for line in (run / rs.HOOK).read_text(encoding="utf-8").splitlines())


def test_without_a_factcheck_the_engine_says_what_to_do_and_leaves_the_script(
    tmp_path: Path, settings: Settings
) -> None:
    (tmp_path / rs.SCRIPT).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    with pytest.raises(HookError, match="Lancez d'abord la vérification"):
        run_hook(tmp_path, settings, FakeLLM([]))  # type: ignore[arg-type]
    assert not (tmp_path / rs.HOOK).exists()


def test_the_pipeline_command_turns_an_engine_failure_into_a_warning(tmp_path: Path) -> None:
    from video_pipeline.pipeline import Pipeline

    rs.RunState(topic="x").save(tmp_path)
    (tmp_path / rs.SCRIPT).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    answer = Pipeline(Settings()).hook(tmp_path)
    assert answer["ok"] is False and "vérification" in answer["warning"]
    assert json.loads((tmp_path / rs.SCRIPT).read_text(encoding="utf-8")) == EXAMPLE


def test_every_call_is_recorded_at_the_hook_step_and_the_estimate_fits_the_budget(
    tmp_path: Path, settings: Settings
) -> None:
    seen: list[str | None] = []

    class Recording(FakeLLM):
        def parse(self, *a: Any, **k: Any) -> Any:
            seen.append(costs._ctx.step)
            return super().parse(*a, **k)

    run_hook(_run(tmp_path), settings, Recording([cand("Il garde la clé.")]))  # type: ignore[arg-type]
    assert seen and set(seen) == {"hook"}
    estimate = costs.estimate_hook(settings)
    assert 0 < estimate.usd_low <= estimate.usd_high <= 0.30, "the target is 0.30 $ per video at most"


def test_the_judged_sentences_are_in_no_prompt() -> None:
    """The evaluation script is worthless if its sentences leak into a prompt."""
    forbidden = [
        "Il ne croit pas qu'ils vont tirer", "Cette guerre a duré moins d'une heure", "Le matin, un sultan",
        "Ils s'attachent des oreillers", "Tout le monde fuit. Lui fonce", "Son pilote veut faire demi-tour",
        "Un bâton et une ombre", "sans quitter l'Égypte", "Une fois par an, l'ombre disparaît",
        "foncé vers un volcan", "mesurer la terre entière", "plus courte qu'un épisode",
        "D'où viennent les couleurs", "poussé Newton à percer",
    ]  # fmt: skip
    texts = [Path("src/video_pipeline/hook_engine.py").read_text(encoding="utf-8")]
    texts += [p.read_text(encoding="utf-8") for p in Path("prompts").glob("*.txt")]
    for text in texts:
        for sentence in forbidden:
            assert sentence not in text, sentence


def test_the_script_model_still_loads_an_old_hook_longer_than_the_limit() -> None:
    """A longer hook of an existing script is a warning in the rules, never a refusal to open the script."""
    long = copy.deepcopy(EXAMPLE)
    long["scenes"][0]["text"] = "Un roi pose sa plume sur la table de bois sombre. Il renonce."
    assert len(Script.model_validate(long).scenes) == len(EXAMPLE["scenes"])
