"""Visuals: an archive image that shows what the voice says, for every scene.

For each scene the script gives a visual plan (``visual``: description of the
ideal image, Wikipedia entities, archive queries, era). The fetcher then:

1. searches every archive source at once (images of the entities' Wikipedia
   articles first, then Commons, Library of Congress, Europeana, the Met,
   the Smithsonian), keeping only freely reusable images;
2. shows the candidates to Claude, which scores how well each one matches the
   voice-over (``visuals.judge``), and keeps the best one scoring at least
   ``visuals.min_score``;
3. when none does, reuses the image of a nearby scene if Claude finds it
   relevant, cropped on another part so it does not look like the same shot;
4. otherwise generates an image (Gemini), visibly labelled as generated;
5. as a very last resort, keeps the best archive found and flags it.

``visuals/index.json`` remembers each scene's image, the candidates and their
scores; ``visuals/contact_sheet.html`` shows them for review, and
``video-gen pick`` swaps an image for one of the alternatives. A scene is
searched again only when its visual plan changes or when it is regenerated.
An image dropped in ``visuals/`` by hand (``scene_03.jpg``…) is always kept,
and no archive image is used for two scenes.
"""

from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from loguru import logger

from ..config import Settings
from ..script_models import VisualPlan, visual_plan
from .ai_image import GeminiImageGenerator
from .contact_sheet import CONTACT_SHEET, write_contact_sheet
from .images import crop_variant, fetch_image, make_thumb, sha256
from .judge import VisualJudge
from .models import AI, ARCHIVE, MANUAL, REUSE, WEAK, Candidate, ScoredCandidate, VisualEntry
from .providers import (
    CommonsProvider,
    EuropeanaProvider,
    LocProvider,
    MetProvider,
    Provider,
    SmithsonianProvider,
    WikipediaProvider,
    build_providers,
)

__all__ = [
    "CONTACT_SHEET",
    "Candidate",
    "CommonsProvider",
    "EuropeanaProvider",
    "LocProvider",
    "MetProvider",
    "ScoredCandidate",
    "SmithsonianProvider",
    "VisualEntry",
    "VisualsFetcher",
    "WikipediaProvider",
    "scene_image",
    "scene_key",
]

INDEX = "index.json"
CREDITS = "credits.txt"
CANDIDATES_DIR = "candidates"
_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


def scene_image(output_dir: Path, index: int) -> Path | None:
    """Return the image file of scene ``index`` whatever its extension."""
    for suffix in _IMAGE_SUFFIXES:
        candidate = output_dir / f"scene_{index:02d}{suffix}"
        if candidate.exists():
            return candidate
    return None


def scene_key(scene: dict[str, Any]) -> str:
    """Everything that decides which image a scene gets (cache key)."""
    return json.dumps(visual_plan(scene).model_dump(), ensure_ascii=False, sort_keys=True)


def _context(scenes: list[dict[str, Any]], i: int) -> tuple[str, str]:
    previous = scenes[i - 1].get("text", "") if i > 0 else ""
    following = scenes[i + 1].get("text", "") if i + 1 < len(scenes) else ""
    return str(previous), str(following)


class VisualsFetcher:
    """Find one relevant image per scene."""

    def __init__(
        self,
        settings: Settings,
        providers: dict[str, Provider] | None = None,
        judge: VisualJudge | None = None,
        ai: GeminiImageGenerator | None = None,
    ) -> None:
        self.settings = settings
        self.providers = providers if providers is not None else build_providers(settings)
        self._judge = judge
        self.ai = ai or GeminiImageGenerator(settings)

    @property
    def judge(self) -> VisualJudge | None:
        # Created lazily: commands that fetch no image need no API key.
        if not self.settings.visuals.judge:
            return None
        if self._judge is None:
            self._judge = VisualJudge(self.settings)
        return self._judge

    # ------------------------------------------------------------------ main

    def fetch_for_scenes(
        self, scenes: list[dict[str, Any]], output_dir: Path, force: set[int] | None = None
    ) -> list[Path]:
        """Make sure every scene has an image and return them in order.

        Args:
            scenes: scenes of ``script.json``.
            output_dir: the run's ``visuals`` folder.
            force: scene indexes to search again, with a different image.

        Raises:
            RuntimeError: if some scenes have no image; the others are kept.
        """
        force = force or set()
        output_dir.mkdir(parents=True, exist_ok=True)
        index = self.load_index(output_dir)
        count = len(scenes)
        todo: dict[int, set[str]] = {}

        for i, scene in enumerate(scenes):
            key = scene_key(scene)
            entry = index.get(str(i))
            existing = scene_image(output_dir, i)
            replaced_by_hand = existing is not None and (entry is None or entry.sha256 != sha256(existing))
            if existing and i not in force and (replaced_by_hand or (entry and entry.query == key)):
                if replaced_by_hand:
                    if entry and entry.query != key:
                        logger.warning(f"Scène {i} : image remplacée à la main conservée malgré le nouveau plan visuel")
                    index[str(i)] = VisualEntry(
                        query=key,
                        file=existing.name,
                        kind=MANUAL,
                        source=MANUAL,
                        sha256=sha256(existing),
                        rejected=entry.rejected if entry else [],
                        candidates=entry.candidates if entry else [],
                    )
                continue
            rejected = set(entry.rejected) if entry else set()
            if entry and i in force and entry.key:
                rejected.add(entry.key)
            todo[i] = rejected

        failed = self._fill(scenes, output_dir, index, todo) if todo else []

        self.save_index(output_dir, index)
        self._write_credits(output_dir, index, count)
        sheet = write_contact_sheet(output_dir, scenes, index, self.ai.available)
        missing = sorted(set(failed) | {i for i in range(count) if scene_image(output_dir, i) is None})
        kinds = [index[str(i)].kind for i in range(count) if str(i) in index and i not in missing]
        logger.info(
            f"Visuels : {len(todo)} scènes cherchées, {count - len(todo)} inchangées — {kinds.count(ARCHIVE)} "
            f"archives, {kinds.count(REUSE)} recadrées, {kinds.count(AI)} IA, {kinds.count(WEAK)} peu pertinentes, "
            f"{kinds.count(MANUAL)} manuelles. Planche contact : {sheet}"
        )
        if missing:
            raise RuntimeError(
                "Visuels manquants : "
                + ", ".join(f"scène {i} ({visual_plan(scenes[i]).description[:60]})" for i in missing)
                + ". Modifiez visual dans script.json ou déposez une image dans visuals/, puis relancez resume."
            )
        return [scene_image(output_dir, i) for i in range(count)]  # type: ignore[misc]

    def pick(self, scenes: list[dict[str, Any]], output_dir: Path, scene: int, choice: str) -> Path:
        """Replace the image of ``scene`` by alternative n°``choice`` of the contact sheet, or "ia".

        Raises:
            ValueError: if the scene or the alternative does not exist.
        """
        if not 0 <= scene < len(scenes):
            raise ValueError(f"La scène {scene} n'existe pas (0 à {len(scenes) - 1})")
        index = self.load_index(output_dir)
        old = index.get(str(scene))
        if choice.strip().lower() in ("ia", "ai"):
            if not self.ai.available:
                raise ValueError("Génération d'image désactivée : renseignez GEMINI_API_KEY (et visuals.ai.enabled)")
            entry = self._generate(visual_plan(scenes[scene]), output_dir, scene)
        else:
            candidates = old.candidates if old else []
            try:
                number = int(choice)
                scored = candidates[number - 1]
                if number < 1:
                    raise IndexError
            except (ValueError, IndexError):
                raise ValueError(
                    f"Proposition « {choice} » inconnue pour la scène {scene} : choisissez entre 1 et "
                    f"{len(candidates)} (voir {CONTACT_SHEET}), ou « ia »"
                ) from None
            used = {e.key: k for k, e in index.items() if k != str(scene) and e.key}
            if scored.candidate.key in used:
                logger.warning(f"Cette image est déjà celle de la scène {used[scored.candidate.key]}")
            entry = self._download(scored, output_dir, scene, ARCHIVE)
        entry.query = scene_key(scenes[scene])
        if old:
            entry.candidates = old.candidates
            entry.rejected = old.rejected
        index[str(scene)] = entry
        self.save_index(output_dir, index)
        self._write_credits(output_dir, index, len(scenes))
        write_contact_sheet(output_dir, scenes, index, self.ai.available)
        logger.success(f"Scène {scene} : {entry.file} ({entry.kind}, {entry.license})")
        return output_dir / entry.file

    # ----------------------------------------------------------------- steps

    def _fill(
        self, scenes: list[dict[str, Any]], output_dir: Path, index: dict[str, VisualEntry], todo: dict[int, set[str]]
    ) -> list[int]:
        """Find an image for every scene of ``todo``; return the scenes left without one."""
        cfg = self.settings.visuals
        judge = self.judge  # created before the threads start
        taken = {e.key for k, e in index.items() if int(k) not in todo and int(k) < len(scenes) and e.key}

        # 1. Search and judge every scene at once (network and API bound).
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {
                i: pool.submit(self._find_candidates, scenes, i, output_dir, rejected | taken)
                for i, rejected in todo.items()
            }
        found: dict[int, list[ScoredCandidate]] = {}
        for i, future in futures.items():
            try:
                found[i] = future.result()
            except Exception as e:
                logger.error(f"Scène {i} : recherche d'images en échec ({e})")
                found[i] = []

        # 2. Best relevant archive, never the same for two scenes.
        unresolved: list[int] = []
        for i in sorted(todo):
            entry = None
            for scored in self._ranked(found[i]):
                if scored.candidate.key in taken or scored.candidate.key in todo[i]:
                    continue
                if judge is not None and (scored.score or 0) < cfg.min_score:
                    break
                entry = self._try_download(scored, output_dir, i, ARCHIVE)
                if entry:
                    break
            if entry:
                taken.add(entry.key or "")
                self._store(index, i, entry, scenes, todo[i], found[i])
            else:
                unresolved.append(i)

        # 3. A nearby scene's image, if the judge finds it relevant; 4. a generated image.
        for i in list(unresolved):
            plan = visual_plan(scenes[i])
            skip = set(unresolved)
            entry = self._reuse_nearby(scenes, output_dir, index, i, skip) if judge is not None else None
            if entry is None and self.ai.available:
                try:
                    entry = self._generate(plan, output_dir, i)
                except Exception as e:
                    logger.error(f"Scène {i} : génération d'image en échec ({e})")
            if entry:
                self._store(index, i, entry, scenes, todo[i], found[i])
                unresolved.remove(i)

        # 5. Last resort: the best archive found, flagged as weak.
        failed = []
        for i in unresolved:
            for scored in self._ranked(found[i]):
                if scored.candidate.key in taken or scored.candidate.key in todo[i]:
                    continue
                entry = self._try_download(scored, output_dir, i, WEAK if judge is not None else ARCHIVE)
                if entry:
                    taken.add(entry.key or "")
                    logger.warning(f"Scène {i} : aucune image pertinente, meilleure archive gardée ({scored.score}/10)")
                    self._store(index, i, entry, scenes, todo[i], found[i])
                    break
            else:
                logger.error(f"Scène {i} : aucune image trouvée")
                failed.append(i)
        return failed

    def _store(
        self,
        index: dict[str, VisualEntry],
        i: int,
        entry: VisualEntry,
        scenes: list[dict[str, Any]],
        rejected: set[str],
        candidates: list[ScoredCandidate],
    ) -> None:
        entry.query = scene_key(scenes[i])
        entry.rejected = sorted(rejected)
        entry.candidates = self._ranked(candidates)
        index[str(i)] = entry

    def _find_candidates(
        self, scenes: list[dict[str, Any]], i: int, output_dir: Path, exclude: set[str]
    ) -> list[ScoredCandidate]:
        """Search the sources, make thumbnails, and have them scored."""
        plan = visual_plan(scenes[i])
        candidates = self._gather(plan, exclude)
        thumbs_dir = output_dir / CANDIDATES_DIR / f"scene_{i:02d}"
        shutil.rmtree(thumbs_dir, ignore_errors=True)

        def thumbnail(item: tuple[int, Candidate]) -> ScoredCandidate | None:
            n, candidate = item
            try:
                raw = fetch_image(candidate.thumb_url or candidate.download_url, thumbs_dir / f"{n:02d}_raw")
                thumb = make_thumb(raw, thumbs_dir / f"{n:02d}.jpg")
                if raw != thumb:
                    raw.unlink(missing_ok=True)
            except Exception as e:
                logger.debug(f"Scène {i} : vignette {candidate.key} illisible ({e})")
                return None
            return ScoredCandidate(candidate=candidate, thumb=str(thumb.relative_to(output_dir)))

        with ThreadPoolExecutor(max_workers=6) as pool:
            scored = [s for s in pool.map(thumbnail, enumerate(candidates, 1)) if s]
        judge = self.judge
        if judge is not None and scored:
            results = judge.score(
                str(scenes[i].get("text", "")),
                plan,
                [(s.candidate.label, output_dir / s.thumb) for s in scored],
                _context(scenes, i),
            )
            for s, (score, reason) in zip(scored, results, strict=False):
                s.score, s.reason = score, reason
            best = max((s.score or 0 for s in scored), default=0)
            logger.info(f"Scène {i} : {len(scored)} images d'archive, meilleure note {best}/10")
        return scored

    def _gather(self, plan: VisualPlan, exclude: set[str]) -> list[Candidate]:
        """Query every source and mix the results, entities' Wikipedia images first."""
        jobs: list[tuple[str, str]] = []
        if "wikipedia" in self.providers:
            jobs += [("wikipedia", entity) for entity in plan.entities[:3] if entity.strip()]
        for query in [q for q in plan.queries if q.strip()][:3]:
            jobs += [(name, query) for name in self.providers if name != "wikipedia"]

        def run(job: tuple[str, str]) -> list[Candidate]:
            name, query = job
            try:
                return self.providers[name].search(query)
            except Exception as e:
                logger.warning(f"{name} « {query} » : {e}")
                return []

        with ThreadPoolExecutor(max_workers=6) as pool:
            lists = [list(result) for result in pool.map(run, jobs)]

        # Round robin, so that every source and every query is represented.
        out: list[Candidate] = []
        seen = set(exclude)
        urls: set[str] = set()
        while len(out) < self.settings.visuals.max_candidates and any(lists):
            for results in lists:
                while results:
                    candidate = results.pop(0)
                    too_small = 0 < max(candidate.width, candidate.height) < 400
                    if candidate.key in seen or candidate.download_url in urls or too_small:
                        continue
                    seen.add(candidate.key)
                    urls.add(candidate.download_url)
                    out.append(candidate)
                    break
                if len(out) >= self.settings.visuals.max_candidates:
                    break
        return out

    def _ranked(self, scored: list[ScoredCandidate]) -> list[ScoredCandidate]:
        """Best score first; at equal score, large images first, then the sources' order."""
        min_width = self.settings.visuals.min_width
        order = {id(s): n for n, s in enumerate(scored)}
        return sorted(
            scored,
            key=lambda s: (
                -(s.score or 0),
                0 < max(s.candidate.width, s.candidate.height) < min_width,
                order[id(s)],
            ),
        )

    def _reuse_nearby(
        self,
        scenes: list[dict[str, Any]],
        output_dir: Path,
        index: dict[str, VisualEntry],
        i: int,
        skip: set[int],
    ) -> VisualEntry | None:
        """Image of a scene at most ``reuse_window`` away, if the judge finds it relevant, cropped differently."""
        judge = self.judge
        window = self.settings.visuals.reuse_window
        options: list[tuple[int, VisualEntry, Path]] = []
        for j in sorted(range(max(0, i - window), min(len(scenes), i + window + 1)), key=lambda j: abs(j - i)):
            entry = index.get(str(j))
            path = scene_image(output_dir, j)
            if j != i and j not in skip and entry and path and entry.kind in (ARCHIVE, MANUAL, WEAK):
                options.append((j, entry, path))
        if judge is None or not options:
            return None
        thumbs = [
            (
                f"image de la scène {j} : {entry.title or entry.source}",
                make_thumb(path, output_dir / CANDIDATES_DIR / f"scene_{i:02d}" / f"reuse_{j:02d}.jpg"),
            )
            for j, entry, path in options
        ]
        scores = judge.score(str(scenes[i].get("text", "")), visual_plan(scenes[i]), thumbs, _context(scenes, i))
        best = max(range(len(options)), key=lambda n: scores[n][0])
        score, reason = scores[best]
        if score < self.settings.visuals.min_score:
            return None
        j, source, path = options[best]
        target = output_dir / f"scene_{i:02d}_new.jpg"
        crop_variant(path, target, variant=i)
        final = self._install(target, output_dir, i)
        logger.info(f"Scène {i} : image de la scène {j} recadrée ({score}/10)")
        return source.model_copy(
            update={
                "file": final.name,
                "kind": REUSE,
                "reused_from": j,
                "score": score,
                "reason": reason,
                "sha256": sha256(final),
                "candidates": [],
                "rejected": [],
            }
        )

    def _generate(self, plan: VisualPlan, output_dir: Path, i: int) -> VisualEntry:
        target = self.ai.generate(plan, output_dir / f"scene_{i:02d}_new.png")
        final = self._install(target, output_dir, i)
        logger.info(f"Scène {i} : image générée par IA ({self.ai.model})")
        return VisualEntry(
            query="",
            file=final.name,
            kind=AI,
            source="ia",
            title=plan.description,
            license=f"Image générée par IA ({self.ai.model})",
            reason="aucune archive pertinente",
            sha256=sha256(final),
        )

    def _try_download(self, scored: ScoredCandidate, output_dir: Path, i: int, kind: str) -> VisualEntry | None:
        try:
            return self._download(scored, output_dir, i, kind)
        except Exception as e:
            logger.warning(f"Scène {i} : téléchargement de {scored.candidate.key} impossible ({e})")
            return None

    def _download(self, scored: ScoredCandidate, output_dir: Path, i: int, kind: str) -> VisualEntry:
        candidate = scored.candidate
        path = fetch_image(candidate.download_url, output_dir / f"scene_{i:02d}_new")
        final = self._install(path, output_dir, i)
        logger.info(f"Scène {i} : {candidate.source} « {candidate.title[:60]} » ({scored.score}/10)")
        return VisualEntry(
            query="",
            file=final.name,
            kind=kind,
            source=candidate.source,
            source_id=candidate.source_id,
            source_url=candidate.page_url or candidate.download_url,
            title=candidate.title,
            date=candidate.date,
            author=candidate.author,
            license=candidate.license,
            attribution_required=candidate.attribution_required,
            sha256=sha256(final),
            score=scored.score,
            reason=scored.reason,
        )

    @staticmethod
    def _install(new: Path, output_dir: Path, i: int) -> Path:
        """Make ``new`` the image of scene ``i``, removing the previous one whatever its extension."""
        for suffix in _IMAGE_SUFFIXES:
            (output_dir / f"scene_{i:02d}{suffix}").unlink(missing_ok=True)
        final = output_dir / f"scene_{i:02d}{new.suffix}"
        new.replace(final)
        return final

    # --------------------------------------------------------------- files

    @staticmethod
    def _write_credits(output_dir: Path, index: dict[str, VisualEntry], count: int) -> None:
        """Image credits (needed in the post description for CC BY / CC BY-SA images)."""
        lines = []
        for key in sorted(index, key=int):
            entry = index[key]
            if int(key) >= count or entry.kind == MANUAL:
                continue
            if entry.kind == AI:
                lines.append(f"Scène {key} : {entry.license.replace('Image', 'image')}")
                continue
            author = f"{entry.author}, " if entry.author else ""
            line = f"Scène {key} : {author}{entry.license} — {entry.source_url}"
            if entry.kind == REUSE:
                line += f" (image de la scène {entry.reused_from}, recadrée)"
            lines.append(line)
        (output_dir.parent / CREDITS).write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")

    @staticmethod
    def load_index(output_dir: Path) -> dict[str, VisualEntry]:
        path = output_dir / INDEX
        if not path.exists():
            return {}
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {key: VisualEntry.model_validate(value) for key, value in raw.items()}

    @staticmethod
    def save_index(output_dir: Path, index: dict[str, VisualEntry]) -> None:
        data = {key: entry.model_dump() for key, entry in sorted(index.items(), key=lambda kv: int(kv[0]))}
        (output_dir / INDEX).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
