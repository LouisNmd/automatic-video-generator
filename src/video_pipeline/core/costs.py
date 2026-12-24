"""What each API call cost: one line per billable call, in ``costs.jsonl``.

No service used here returns a price: each one returns the **billed quantity**
(Claude ``usage`` tokens and web searches, ElevenLabs characters in an HTTP
header, Gemini ``usageMetadata``, the seconds asked to MAGI-2). The amount is
then that quantity × the price list of the settings (``pricing``, ``source:
"tarif"``). If an answer ever carries a cost field (``cost``, ``price``…), it
wins (``source: "api"``).

Where the lines go:

- ``<run>/costs.jsonl`` for a call made for a run (append only, travels with the run);
- ``<data>/costs.jsonl`` for the rest (theme suggestions, voice samples).

The run and the step of a call come from :func:`context`, set by the pipeline
around each step: the recording sites (``llm.py``, ``voice_generator.py``,
``visuals/ai_image.py``, ``clips.py``) do not need to know them.

Recording never makes a step fail (a warning at most) and changes no cache key.
"""

from __future__ import annotations

import contextlib
import math
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from loguru import logger
from pydantic import BaseModel, Field

from . import events
from .config import ClaudePrice, Settings, data_path

COSTS = "costs.jsonl"
Service = Literal["claude", "elevenlabs", "gemini", "wavespeed", "sandai"]

#: Answer fields that would hold a real price, if a service ever returns one.
_COST_FIELDS = ("cost", "price", "total_cost", "cost_usd", "credits_used", "credits")


class CostEntry(BaseModel):
    """One billable API call."""

    at: str = Field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    #: Run folder name (never a path), None for calls made outside a run.
    run: str | None = None
    step: str | None = None
    scene: int | str | None = None
    service: str
    model: str = ""
    #: Request or task id given by the service, when there is one.
    request_id: str | None = None
    #: Billed quantities as reported (``input_tokens``, ``characters``, ``web_search_requests``, ``seconds``…).
    quantity: dict[str, float] = Field(default_factory=dict)
    usd: float
    #: "api": amount given by the service; "tarif": quantity × the price list.
    source: Literal["api", "tarif"] = "tarif"
    pricing_version: str = ""
    #: "billed_failed": the call failed but was billed (a clip task that failed after its creation…).
    status: Literal["ok", "billed_failed"] = "ok"


# --------------------------------------------------------------------- context


class _Context:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.run_dir: Path | None = None
        self.step: str | None = None


_ctx = _Context()
_thread = threading.local()


@contextmanager
def scene(name: int | str | None) -> Iterator[None]:
    """Attribute the calls made by this thread inside the block to a scene (or a cast member id)."""
    previous = getattr(_thread, "scene", None)
    _thread.scene = name
    try:
        yield
    finally:
        _thread.scene = previous


@contextmanager
def context(run_dir: Path | None = None, step: str | None = None) -> Iterator[None]:
    """Attribute the calls made inside the block to ``run_dir`` and/or ``step`` (nested blocks refine it).

    Process-wide on purpose, like :mod:`.events`: key frames and clips are made in worker threads.
    """
    with _ctx.lock:
        previous = (_ctx.run_dir, _ctx.step)
        if run_dir is not None:
            _ctx.run_dir = run_dir
        if step is not None:
            _ctx.step = step
    try:
        yield
    finally:
        with _ctx.lock:
            _ctx.run_dir, _ctx.step = previous


def journal_path(run_dir: Path | None) -> Path:
    return run_dir / COSTS if run_dir is not None else data_path(COSTS)


# --------------------------------------------------------------------- recording


def api_cost(answer: Any) -> float | None:
    """A price given by the service in its answer, if any (none of the current services does)."""
    if isinstance(answer, Mapping):
        for name in _COST_FIELDS:
            value = answer.get(name)
            if isinstance(value, int | float) and not isinstance(value, bool) and value >= 0:
                return float(value)
        usage = answer.get("usage")
        if isinstance(usage, Mapping):
            return api_cost({k: v for k, v in usage.items() if k in _COST_FIELDS})
    return None


def record(
    service: str,
    usd: float,
    *,
    model: str = "",
    quantity: Mapping[str, float] | None = None,
    request_id: str | None = None,
    scene: int | str | None = None,
    source: Literal["api", "tarif"] = "tarif",
    status: Literal["ok", "billed_failed"] = "ok",
    settings: Settings | None = None,
    run_dir: Path | None = None,
) -> CostEntry | None:
    """Append one entry to the right journal and tell the listeners; never raises."""
    try:
        with _ctx.lock:
            target_run = run_dir or _ctx.run_dir
            step = _ctx.step
        entry = CostEntry(
            run=target_run.name if target_run is not None else None,
            step=step,
            scene=scene if scene is not None else getattr(_thread, "scene", None),
            service=service,
            model=model,
            request_id=request_id,
            quantity={k: float(v) for k, v in (quantity or {}).items() if v is not None},
            usd=round(max(0.0, usd), 6),
            source=source,
            pricing_version=settings.pricing.version if settings is not None else "",
            status=status,
        )
        path = journal_path(target_run)
        path.parent.mkdir(parents=True, exist_ok=True)
        with _ctx.lock, path.open("a", encoding="utf-8") as handle:
            handle.write(entry.model_dump_json() + "\n")
        events.emit("cost", **entry.model_dump(exclude_none=True))
        return entry
    except Exception as e:
        logger.warning(f"Coût non enregistré ({service}) : {e}")
        return None


def already_recorded(run_dir: Path, request_id: str) -> bool:
    """Whether a call with this id is in the run's journal (a resumed clip task is paid only once)."""
    return any(entry.request_id == request_id for entry in load_entries(journal_path(run_dir)))


def load_entries(path: Path) -> list[CostEntry]:
    """Entries of one journal; unreadable lines are skipped."""
    if not path.is_file():
        return []
    entries: list[CostEntry] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entries.append(CostEntry.model_validate_json(line))
        except ValueError:
            continue
    return entries


# --------------------------------------------------------------------- prices


def _per_million(tokens: float, price: float) -> float:
    return tokens * price / 1_000_000


def claude_price(settings: Settings, model: str) -> ClaudePrice:
    prices = settings.pricing.claude
    if model in prices:
        return prices[model]
    family = next((name for name in prices if name.split("-")[1:2] == model.split("-")[1:2]), None)
    return prices[family] if family else prices.get("claude-sonnet-5-6", next(iter(prices.values())))


def claude_usd(settings: Settings, model: str, usage: Mapping[str, Any]) -> float:
    """Tokens (and web searches) of one Claude answer → dollars."""
    price = claude_price(settings, model)
    tokens_in = float(usage.get("input_tokens") or 0)
    cache_read = float(usage.get("cache_read_input_tokens") or 0)
    cache_write = float(usage.get("cache_creation_input_tokens") or 0)
    tokens_out = float(usage.get("output_tokens") or 0)
    prompt = tokens_in + cache_read + cache_write
    long = price.long_prompt_threshold is not None and prompt > price.long_prompt_threshold
    p_in = (price.long_input if long else None) or price.input
    p_out = (price.long_output if long else None) or price.output
    p_read = (price.long_cache_read if long else None) or price.cache_read
    p_write = (price.long_cache_write if long else None) or price.cache_write
    usd = (
        _per_million(tokens_in, p_in)
        + _per_million(tokens_out, p_out)
        + _per_million(cache_read, p_read)
        + _per_million(cache_write, p_write)
    )
    searches = float(usage.get("web_search_requests") or 0)
    return usd + searches * settings.pricing.web_search_per_1000 / 1000


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, int | float | str | bool):
        return value
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump())
    return (
        {k: _plain(v) for k, v in vars(value).items() if not k.startswith("_")} if hasattr(value, "__dict__") else None
    )


def claude_usage(response: Any) -> dict[str, float]:
    """Billed quantities of a Claude answer (``usage``, web searches included)."""
    # A mapping answer (``{"usage": {...}}``) is read like an object: ``getattr`` alone gave an empty usage, so such
    # a call was recorded at 0 $.
    raw = response.get("usage") if isinstance(response, Mapping) else getattr(response, "usage", None)
    usage = _plain(raw) or {}
    quantity = {
        name: float(usage.get(name) or 0)
        for name in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    }
    server_tools = usage.get("server_tool_use") or {}
    quantity["web_search_requests"] = float(server_tools.get("web_search_requests") or 0)
    return quantity


def record_claude(settings: Settings, model: str, response: Any) -> None:
    """Record one Claude call from its ``usage``."""
    try:
        quantity = claude_usage(response)
        given = api_cost(_plain(response) if not isinstance(response, Mapping) else response)
    except Exception as e:  # pragma: no cover - defensive
        logger.warning(f"Usage Claude illisible : {e}")
        return
    usd = given if given is not None else claude_usd(settings, model, quantity)
    record(
        "claude",
        usd,
        model=model,
        quantity={k: v for k, v in quantity.items() if v},
        request_id=getattr(response, "id", None),
        source="api" if given is not None else "tarif",
        settings=settings,
    )


def elevenlabs_usd(settings: Settings, model: str, characters: float) -> float:
    prices = settings.pricing.elevenlabs_per_1000_chars
    price = prices.get(model, prices.get("eleven_v4", 0.08))
    return characters * price / 1000


def elevenlabs_characters(headers: Mapping[str, str], text: str) -> tuple[float, bool]:
    """Billed characters from the answer's headers (``character-cost``, or ``x-character-count``).

    Returns the count and whether it came from the headers; without them, the
    length of the text sent is used (and the entry says so).
    """
    lowered = {k.lower(): v for k, v in headers.items()}
    for name in ("character-cost", "x-character-count"):
        try:
            return float(lowered[name]), True
        except (KeyError, ValueError):
            continue
    return float(len(text)), False


def record_elevenlabs(settings: Settings, model: str, headers: Mapping[str, str], text: str) -> None:
    characters, reported = elevenlabs_characters(headers, text)
    lowered = {k.lower(): v for k, v in headers.items()}
    quantity = {"characters": characters} if reported else {"characters_sent": characters}
    record(
        "elevenlabs",
        elevenlabs_usd(settings, model, characters),
        model=model,
        quantity=quantity,
        request_id=lowered.get("request-id"),
        settings=settings,
    )


def elevenlabs_sfx_usd(settings: Settings, seconds: float) -> float:
    return seconds * settings.pricing.elevenlabs_sfx_per_minute / 60


def record_elevenlabs_sfx(settings: Settings, model: str, headers: Mapping[str, str], seconds: float) -> None:
    """One generated sound effect: the seconds of the file, and the billed ``character-cost`` when it is given."""
    lowered = {k.lower(): v for k, v in headers.items()}
    quantity = {"seconds": round(seconds, 2)}
    with contextlib.suppress(KeyError, ValueError):
        quantity["characters"] = float(lowered["character-cost"])
    with context(step="sfx"):
        record(
            "elevenlabs",
            elevenlabs_sfx_usd(settings, seconds),
            model=model,
            quantity=quantity,
            request_id=lowered.get("request-id"),
            settings=settings,
        )


def elevenlabs_music_usd(settings: Settings, seconds: float) -> float:
    return seconds * settings.pricing.elevenlabs_music_per_minute / 60


def record_elevenlabs_music(settings: Settings, model: str, headers: Mapping[str, str], seconds: float) -> None:
    """One generated music. The quantity is the length **asked for**: how Eleven Music bills is not documented."""
    lowered = {k.lower(): v for k, v in headers.items()}
    quantity = {"seconds": round(seconds, 2)}
    with contextlib.suppress(KeyError, ValueError):
        quantity["characters"] = float(lowered["character-cost"])
    with context(step="music"):
        record(
            "elevenlabs",
            elevenlabs_music_usd(settings, seconds),
            model=model,
            quantity=quantity,
            request_id=lowered.get("request-id"),
            settings=settings,
        )


def gemini_usd(settings: Settings, usage: Mapping[str, Any], images: int) -> float:
    """Images generated (priced by size) + text/image input and text/thinking output tokens."""
    pricing = settings.pricing
    per_image = pricing.gemini_image_by_size.get(settings.visuals.image_size, pricing.gemini_image_by_size["1K"])
    prompt = float(usage.get("promptTokenCount") or 0)
    output_details = usage.get("candidatesTokensDetails") or []
    text_out = sum(
        float(d.get("tokenCount") or 0) for d in output_details if str(d.get("modality", "")).upper() == "TEXT"
    )
    thoughts = float(usage.get("thoughtsTokenCount") or 0)
    return (
        images * per_image
        + _per_million(prompt, pricing.gemini_input_per_million)
        + _per_million(text_out + thoughts, pricing.gemini_text_output_per_million)
    )


def record_gemini(settings: Settings, model: str, answer: Mapping[str, Any], images: int) -> None:
    usage = answer.get("usageMetadata") or {}
    given = api_cost(answer)
    quantity = {
        "images": float(images),
        "prompt_tokens": float(usage.get("promptTokenCount") or 0),
        "output_tokens": float(usage.get("candidatesTokenCount") or 0),
        "thoughts_tokens": float(usage.get("thoughtsTokenCount") or 0),
    }
    record(
        "gemini",
        given if given is not None else gemini_usd(settings, usage, images),
        model=f"{model} ({settings.visuals.image_size})",
        quantity={k: v for k, v in quantity.items() if v},
        request_id=answer.get("responseId"),
        source="api" if given is not None else "tarif",
        settings=settings,
    )


def clip_usd(settings: Settings, seconds: float, price: float | None = None) -> float:
    """Cost of ``seconds`` of clip at ``price`` per second (the default model's price when None)."""
    return seconds * (settings.clips.price_per_second if price is None else price)


def record_clip(
    settings: Settings,
    provider: str,
    task_id: str,
    seconds: int,
    scene: int,
    run_dir: Path,
    *,
    model_id: str | None = None,
    price: float | None = None,
) -> None:
    """A clip task is billed when it is created: record it once per task id, even if resumed later."""
    try:
        if already_recorded(run_dir, task_id):
            return
    except Exception as e:  # pragma: no cover - defensive
        logger.warning(f"Journal des coûts illisible : {e}")
    record(
        provider,
        clip_usd(settings, seconds, price),
        model=model_id or settings.clips.model,
        quantity={"seconds": float(seconds)},
        request_id=task_id,
        scene=scene,
        settings=settings,
        run_dir=run_dir,
    )


# --------------------------------------------------------------------- estimates (before a call)


class Estimate(BaseModel):
    """Cost of an action before doing it (shown in the app's confirmations)."""

    usd_low: float
    usd_high: float
    detail: str

    @property
    def usd(self) -> float:
        return self.usd_high


def estimate_images(settings: Settings, count: int) -> Estimate:
    pricing = settings.pricing
    size = settings.visuals.image_size
    per_image = pricing.gemini_image_by_size.get(size, pricing.gemini_image_by_size["1K"])
    usd = round(count * per_image, 3)
    return Estimate(usd_low=usd, usd_high=usd, detail=f"{count} image(s) × {per_image:.3f} $ ({size})")


def estimate_voice(settings: Settings, characters: int) -> Estimate:
    model = settings.voice.elevenlabs_model
    usd = round(elevenlabs_usd(settings, model, characters), 3)
    if not settings.use_elevenlabs:
        return Estimate(usd_low=0, usd_high=0, detail="edge-tts (gratuit)")
    return Estimate(usd_low=usd, usd_high=usd, detail=f"{characters} caractères ({model}), toute la prise")


def estimate_sfx(settings: Settings, seconds: float) -> Estimate:
    usd = round(elevenlabs_sfx_usd(settings, seconds), 4)
    rate = settings.pricing.elevenlabs_sfx_per_minute
    return Estimate(
        usd_low=usd, usd_high=usd, detail=f"{seconds:g} s × {rate:g} $ la minute ({settings.voice.sfx_model})"
    )


def estimate_music(settings: Settings, seconds: float, model: str | None = None) -> Estimate:
    usd = round(elevenlabs_music_usd(settings, seconds), 4)
    rate = settings.pricing.elevenlabs_music_per_minute
    return Estimate(
        usd_low=usd,
        usd_high=usd,
        detail=f"{seconds:g} s × {rate:g} $ la minute ({model or settings.music.model}), facturation à confirmer",
    )


def estimate_clips(settings: Settings, seconds: int, price: float | None = None) -> Estimate:
    price = settings.clips.price_per_second if price is None else price
    usd = round(clip_usd(settings, seconds, price), 2)
    return Estimate(usd_low=usd, usd_high=usd, detail=f"{seconds} s × {price:.3f} $")


def estimate_motion(settings: Settings, scenes: int) -> Estimate:
    """One Claude call for the asked scenes: a few hundred tokens per scene, up to three attempts."""
    model = settings.llm.model
    prompt, typical = 2_000 + 300 * scenes, 150 * scenes
    low = claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": typical})
    high = 3 * claude_usd(settings, model, {"input_tokens": prompt * 2, "output_tokens": typical * 2})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}, {scenes} scène(s)")


def estimate_plan(settings: Settings) -> Estimate:
    """The plan of one scene added by hand (#300): one call, at most two attempts."""
    model = settings.llm.model
    low = claude_usd(settings, model, {"input_tokens": 3_000, "output_tokens": 600})
    high = 2 * claude_usd(settings, model, {"input_tokens": 5_000, "output_tokens": 2_000})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")


def estimate_image_rewrite(settings: Settings) -> Estimate:
    """The texts of one scene's drawing rewritten (#391): one call, at most two attempts."""
    model = settings.llm.model
    low = claude_usd(settings, model, {"input_tokens": 2_000, "output_tokens": 500})
    high = 2 * claude_usd(settings, model, {"input_tokens": 3_000, "output_tokens": 1_500})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")


def estimate_image_translation(settings: Settings) -> Estimate:
    """The texts of one scene's drawing translated (#391): a fraction of a cent."""
    model = settings.assembler.ambience.translate_model
    low = claude_usd(settings, model, {"input_tokens": 400, "output_tokens": 200})
    high = claude_usd(settings, model, {"input_tokens": 1_500, "output_tokens": 2_000})
    return Estimate(usd_low=round(low, 4), usd_high=round(high, 4), detail=f"Claude {model}")


def estimate_rewrite(settings: Settings) -> Estimate:
    """The rewrite asked by the person (#299, #360): one call with the whole script."""
    model = settings.llm.model
    low = claude_usd(settings, model, {"input_tokens": 9_000, "output_tokens": 3_000})
    high = claude_usd(settings, model, {"input_tokens": 12_000, "output_tokens": 10_000})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")


def estimate_review(settings: Settings) -> Estimate:
    """The naive-viewer reading: one call."""
    model = settings.review.model
    one = claude_usd(settings, model, {"input_tokens": 3_000, "output_tokens": 1_000})
    return Estimate(usd_low=round(one, 3), usd_high=round(one, 3), detail=f"Claude {model}")


def estimate_proofreading(settings: Settings) -> Estimate:
    """One short call on the spoken texts."""
    model = settings.proofreading.model
    low = claude_usd(settings, model, {"input_tokens": 800, "output_tokens": 200})
    high = claude_usd(settings, model, {"input_tokens": 2_000, "output_tokens": 2_000})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")


def estimate_archive_queries(settings: Settings) -> Estimate:
    """Search words for an archive picture (#305): one short call."""
    model = settings.archive.query_model
    low = claude_usd(settings, model, {"input_tokens": 300, "output_tokens": 80})
    high = claude_usd(settings, model, {"input_tokens": 800, "output_tokens": 600})
    return Estimate(usd_low=round(low, 4), usd_high=round(high, 4), detail=f"Claude {model}")


def estimate_hook(settings: Settings) -> Estimate:
    """The hook engine (#188): candidates (one call), a separate reader (one call, #442),
    a viewer reading and an author check per survivor, then the
    pairwise ranking in both orders. Low: few survivors. High: the guards of the engine (8 checks, 6 ranked)."""
    from ..hook_engine import MAX_AUTHOR_CHECKS, MAX_RANKED

    model = settings.hook.model

    def one(prompt: int, answer: int) -> float:
        return claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": answer})

    candidates = one(6_000, 20_000)  # the thinking is billed as output: more than 16,000 tokens seen (#442)
    editor = one(2_500, 2_000)
    pairs = MAX_RANKED * (MAX_RANKED - 1)  # every pair, in both orders
    high = (
        candidates
        + editor
        + (settings.hook.candidates + 1) * one(800, 300)
        + MAX_AUTHOR_CHECKS * one(4_000, 500)
        + pairs * one(500, 60)
    )
    low = candidates + editor + 6 * one(800, 300) + 3 * one(4_000, 500) + 6 * one(500, 60)
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")


def estimate_titles(settings: Settings) -> Estimate:
    """The title engine (#425): three grouped calls (write, cold reader, author)."""
    model = settings.titles.model

    def one(prompt: int, answer: int) -> float:
        return claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": answer})

    low = one(2_000, 1_500) + one(800, 1_000) + one(2_000, 500)
    high = one(4_000, 4_000) + one(2_000, 3_000) + one(4_000, 2_000)
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")


def estimate_shot_review(settings: Settings, scenes: int) -> Estimate:
    """The images read again (#434): one call for the video, a second one for the plans that break a rule."""
    model = settings.llm.model
    prompt = 3_000 + 300 * scenes
    low = claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": 250 * scenes})
    high = claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": 600 * scenes})
    high += claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": 150 * scenes})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}, {scenes} scène(s)")


def estimate_suggest(settings: Settings, count: int) -> Estimate:
    """Themes (#438): one call that writes a few more than asked, one cold reading of them."""
    model = settings.llm.suggest_model
    wanted = count + max(1, math.ceil(count * 0.375))

    def two(written: int, read: int) -> float:
        writer = {"input_tokens": 3_000, "output_tokens": written * wanted}
        reader = {"input_tokens": 700 + 350 * wanted, "output_tokens": read * wanted}
        return claude_usd(settings, model, writer) + claude_usd(settings, model, reader)

    return Estimate(usd_low=round(two(350, 120), 3), usd_high=round(two(800, 450), 3), detail=f"Claude {model}")


def estimate_claude(settings: Settings, kind: Literal["script", "factcheck"]) -> Estimate:
    """A range: the prompt is roughly known, the answer length is not (up to ``llm.max_tokens``)."""
    if kind == "factcheck":
        model, prompt, typical, attempts = settings.factcheck.model, 4_000, 3_000, 2
    else:
        model, prompt, typical, attempts = settings.llm.model, 6_000, 4_000, 3
    low = claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": typical})
    high = attempts * claude_usd(
        settings, model, {"input_tokens": prompt * 2, "output_tokens": settings.llm.max_tokens}
    )
    if kind == "factcheck":
        searches = settings.factcheck.max_searches
        low += math.ceil(searches / 2) * settings.pricing.web_search_per_1000 / 1000
        high += searches * settings.pricing.web_search_per_1000 / 1000
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {model}")
