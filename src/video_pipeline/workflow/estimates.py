"""What an action would cost, before doing it (the app's confirmations)."""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel

from ..core.config import Settings
from ..core.costs import claude_usd, clip_usd, elevenlabs_music_usd, elevenlabs_sfx_usd, elevenlabs_usd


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


def estimate_coherence(settings: Settings) -> Estimate:
    """The check that a rewritten story still holds (#527): one short call."""
    model = settings.review.model
    one = claude_usd(settings, model, {"input_tokens": 4_000, "output_tokens": 1_500})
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


def estimate_hook(settings: Settings, *, author_checks: int, ranked: int) -> Estimate:
    """The hook engine (#188): candidates (one call), a separate reader (one call, #442),
    a viewer reading and an author check per survivor, then the
    pairwise ranking in both orders. Low: few survivors. High: the engine's guards
    (``author_checks`` and ``ranked``)."""
    model = settings.hook.model

    def one(prompt: int, answer: int) -> float:
        return claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": answer})

    candidates = one(6_000, 20_000)  # the thinking is billed as output: more than 16,000 tokens seen (#442)
    editor = one(2_500, 2_000)
    pairs = ranked * (ranked - 1)  # every pair, in both orders
    high = (
        candidates
        + editor
        + (settings.hook.candidates + 1) * one(800, 300)
        + author_checks * one(4_000, 500)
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


def estimate_diagram(settings: Settings, scenes: int, sightings_needed: int) -> Estimate:
    """The « schéma animé » (#515): one call for the pictures to read, one for the sheets to write."""
    model = settings.llm.model
    calls = []
    if sightings_needed:
        calls.append(1_296 * sightings_needed + 3_000)
    if scenes:
        calls.append(2_500 + 250 * scenes)
    low, high = (
        sum(claude_usd(settings, model, {"input_tokens": prompt, "output_tokens": out}) for prompt in calls)
        for out in (4_000, 12_000)
    )
    detail = f"Claude {model}, {sightings_needed} image(s) à repérer, {scenes} fiche(s)"
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=detail)


def estimate_suggest(settings: Settings, count: int) -> Estimate:
    """Themes (#438): one call that writes a few more than asked, one cold reading of them."""
    model = settings.llm.suggest_model
    wanted = count + max(1, math.ceil(count * 0.375))

    def two(written: int, read: int) -> float:
        writer = {"input_tokens": 3_000, "output_tokens": written * wanted}
        reader = {"input_tokens": 700 + 350 * wanted, "output_tokens": read * wanted}
        return claude_usd(settings, model, writer) + claude_usd(settings, model, reader)

    return Estimate(usd_low=round(two(350, 120), 3), usd_high=round(two(800, 450), 3), detail=f"Claude {model}")


def estimate_first_image(settings: Settings) -> Estimate:
    """The dedicated plan of the first image (#467): one short call, a second one when the plan breaks a rule."""
    low = claude_usd(settings, settings.llm.model, {"input_tokens": 2_500, "output_tokens": 1_500})
    high = 2 * claude_usd(settings, settings.llm.model, {"input_tokens": 3_000, "output_tokens": 2_500})
    return Estimate(usd_low=round(low, 3), usd_high=round(high, 3), detail=f"Claude {settings.llm.model}")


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
