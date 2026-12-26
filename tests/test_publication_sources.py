"""The sources added to the publication texts (#503). No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from video_pipeline.engines.factcheck.fact_checker import ClaimCheck, FactCheckReport, scene_hashes
from video_pipeline.engines.publishing import PostContent
from video_pipeline.engines.publishing.kit import TIKTOK_CAPTION_LIMIT, build_kit, build_kits
from video_pipeline.engines.publishing.sources import Source, find, set_wanted, wanted

SITES = [
    ("A", "https://www.a.org/1"),
    ("B", "https://b.org/1"),
    ("A bis", "https://a.org/2"),
    ("C", "https://c.org"),
    ("D", "https://d.org"),
    ("E", "https://e.org"),
]


def _run(tmp_path: Path, verdicts: list[tuple[str, list[int]]]) -> dict[str, Any]:
    script = {"scenes": [{"text": f"S{i}.", "claims": [f"c{i}"]} for i in range(len(verdicts))]}
    checks = [
        ClaimCheck(scene=i, claim=f"c{i}", verdict=v, explanation="", correction="", source_numbers=numbers)
        for i, (v, numbers) in enumerate(verdicts)
    ]
    report = FactCheckReport(
        script_hash="x",
        checks=checks,
        sources=[{"title": t, "url": u} for t, u in SITES],
        scene_hashes=scene_hashes(script),
    )
    report.save(tmp_path / "factcheck.json")
    (tmp_path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    return script


def test_confirmed_claims_only_three_at_most_one_per_site_the_most_used_first(tmp_path: Path) -> None:
    _run(
        tmp_path,
        [("confirmed", [2, 1]), ("confirmed", [2, 3]), ("confirmed", [4]), ("false", [5]), ("doubtful", [6])],
    )
    sources, why = find(tmp_path)
    assert [s.site for s in sources] == ["b.org", "a.org", "c.org"] and why == ""


def test_a_source_of_a_weak_claim_and_one_of_a_removed_or_changed_claim_are_left_out(tmp_path: Path) -> None:
    script = _run(tmp_path, [("confirmed", [1]), ("confirmed", [2]), ("confirmed", [4]), ("unverified", [4])])
    script["scenes"][0]["claims"] = []
    script["scenes"][1]["text"] = "Réécrite à la main."
    (tmp_path / "script.json").write_text(json.dumps(script), encoding="utf-8")
    sources, why = find(tmp_path)
    assert sources == [] and "aucune affirmation" in why


def test_no_report_or_an_old_one_gives_no_block_and_a_reason(tmp_path: Path) -> None:
    assert find(tmp_path)[0] == [] and "vérification" in find(tmp_path)[1]
    _run(tmp_path, [("confirmed", [1])])
    data = json.loads((tmp_path / "factcheck.json").read_text(encoding="utf-8"))
    del data["scene_hashes"]
    (tmp_path / "factcheck.json").write_text(json.dumps(data), encoding="utf-8")
    assert find(tmp_path)[0] == [] and "trop ancienne" in find(tmp_path)[1]


def test_each_platform_has_its_form_and_sources_go_before_any_mention(tmp_path: Path) -> None:
    content = PostContent(tmp_path / "v.mp4", "Titre", "Texte.", ["histoire"], ai_images=True)
    sources = [Source("Page A", "https://www.a.org/1"), Source("Page B", "https://b.org/x")]
    youtube = build_kit(content, "youtube", sources).texts[1].text
    assert "Sources :\n- Page A : https://www.a.org/1" in youtube
    tiktok = build_kit(content, "tiktok", sources).texts[0].text
    assert "Sources : a.org, b.org" in tiktok and "https" not in tiktok
    # Box unchecked: the very texts of before.
    assert [k.texts for k in build_kits(content)] == [k.texts for k in build_kits(content, [])]
    assert build_kits(content)[1].texts[0].text == content.caption
    long = PostContent(tmp_path / "v.mp4", "T", "x" * (TIKTOK_CAPTION_LIMIT - 45), [], ai_images=True)
    kit = build_kit(long, "tiktok", sources)
    assert kit.sources < 2 and kit.warnings and "générées par IA" in kit.texts[0].text
    assert len(kit.texts[0].text) <= TIKTOK_CAPTION_LIMIT
    assert build_kits(content, sources, ("tiktok",))[1].sources == 0


def test_the_box_is_checked_until_unchecked(tmp_path: Path) -> None:
    assert wanted(tmp_path)
    set_wanted(tmp_path, False)
    assert not wanted(tmp_path)
