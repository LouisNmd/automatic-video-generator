"""The version is the same at the five places of the real repository (#210)."""

from __future__ import annotations

import re
from pathlib import Path

from .test_bump_version import bump

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")


def test_the_five_versions_agree() -> None:
    assert bump.check(REPO) == [], "bump_version.py --check : un fichier de version a été oublié"


def test_no_workflow_input_is_pasted_into_a_shell_block() -> None:
    for block in re.findall(r"run: \|\n((?:          .*\n?)+)", WORKFLOW):
        assert "${{ inputs." not in block and "${{ github.event.inputs" not in block


def test_the_push_comes_after_the_smoke_test_and_is_never_forced() -> None:
    assert WORKFLOW.index("Smoke test") < WORKFLOW.index("git push origin HEAD:main")
    assert WORKFLOW.index("git push origin HEAD:main") < WORKFLOW.index("gh release create")
    pushes = [line for line in WORKFLOW.splitlines() if "git push" in line]
    assert len(pushes) == 1
    assert "--force" not in pushes[0] and " -f" not in pushes[0] and "+HEAD" not in pushes[0]


def test_the_smoke_test_can_only_be_skipped_by_the_box() -> None:
    assert "skip_smoke_test:" in WORKFLOW
    smoke = WORKFLOW[WORKFLOW.index("      - name: Smoke test\n") :]
    assert smoke.startswith("      - name: Smoke test\n        if: env.SKIP_SMOKE != 'true'")
    assert "inputs.skip_smoke_test" in WORKFLOW and "${{ inputs.skip_smoke_test }}" not in WORKFLOW.split("run: |")[-1]


def test_the_published_zip_is_made_before_the_test_copies_and_published_after_the_tests() -> None:
    steps = [
        "Smoke test",
        "- name: Zip",
        "Préparer la nouvelle version",
        "Construire l'ancienne version",
        "Mise à jour, retour automatique",
        "git push origin HEAD:main",
        "gh release create",
    ]
    places = [WORKFLOW.index(step) for step in steps]
    assert places == sorted(places)
    before_zip = WORKFLOW[WORKFLOW.index("\njobs:") : WORKFLOW.index("- name: Zip")]
    assert "VIDEO_GEN_UPDATE_TEST_FEED" not in before_zip, "the published app never holds the test address"
    assert not (REPO / ".github" / "workflows" / "update-e2e.yml").exists()
