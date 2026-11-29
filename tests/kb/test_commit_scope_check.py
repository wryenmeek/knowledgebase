"""Tests for scripts/validation/check_commit_scope.py.

Covers gate B (sensitive-paths acknowledgement), gate C (deletion-ratio guard),
the both-gates-fire case (no short-circuit), and the Scribe regression.
"""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.validation.check_commit_scope import (
    GATE_B_TOKENS,
    GATE_C_NET_DELETION_THRESHOLD,
    check_gate_b,
    check_gate_c,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _valid_reverts(_value: str) -> bool:
    """Mock validator that always approves the Reverts: reference."""
    return True


def _invalid_reverts(_value: str) -> bool:
    """Mock validator that always rejects the Reverts: reference."""
    return False


# ---------------------------------------------------------------------------
# Gate B — sensitive-paths acknowledgement
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "title, body, changed_paths, expected_pass",
    [
        # ------------------------------------------------------------------ #
        # Positive cases (gate fires → FAIL)                                 #
        # ------------------------------------------------------------------ #
        pytest.param(
            "fix: clean up unused imports",
            "",
            ["wiki/foo.md"],
            False,
            id="gate_b_no_token_in_title_wiki_path_fails",
        ),
        pytest.param(
            # ``schema`` token is present but maps to ``schema/``, not ``wiki/``.
            "Adopt schema v2 for foo",
            "",
            ["wiki/bar.md"],
            False,
            id="gate_b_sibling_token_doesnt_satisfy_different_surface_fails",
        ),
        pytest.param(
            # ``wikipedia`` contains ``wiki`` as a substring but is NOT a
            # word-boundary match — the gate must reject substring-only hits.
            "wikipedia integration",
            "",
            ["wiki/baz.md"],
            False,
            id="gate_b_substring_without_word_boundary_rejected",
        ),
        # ------------------------------------------------------------------ #
        # Negative cases (gate does not fire → PASS)                         #
        # ------------------------------------------------------------------ #
        pytest.param(
            "wiki: archive obsolete page",
            "",
            ["wiki/page.md"],
            True,
            id="gate_b_wiki_token_in_title_passes",
        ),
        pytest.param(
            # Body first line has the token; title does not.
            "chore: routine cleanup",
            "Refactors wiki/\nMore detail here.",
            ["wiki/page.md"],
            True,
            id="gate_b_wiki_token_in_body_first_line_passes",
        ),
        # Non-sensitive path: gate B is not triggered.
        pytest.param(
            "fix: some random change",
            "",
            ["src/foo.py"],
            True,
            id="gate_b_non_sensitive_path_not_flagged",
        ),
        # Empty diff: nothing touched → gate does not fire.
        pytest.param(
            "chore: empty diff",
            "",
            [],
            True,
            id="gate_b_empty_diff_passes",
        ),
    ],
)
def test_gate_b(
    title: str,
    body: str,
    changed_paths: list[str],
    expected_pass: bool,
) -> None:
    passed, errors = check_gate_b(title, body, changed_paths)
    assert passed is expected_pass, (
        f"Expected gate B passed={expected_pass} but got {passed}. errors={errors}"
    )


@pytest.mark.parametrize(
    "title, changed_paths, expected_pass",
    [
        ("ADRs update", ["docs/decisions/ADR-042-foo.md"], True),
        ("adr: revise governance model", ["docs/decisions/ADR-042-foo.md"], True),
        ("update copilot config", [".github/copilot-instructions.md"], True),
        ("fix workflows", [".github/workflows/ci.yml"], True),
        ("bump contracts version", ["scripts/kb/contracts.py"], True),
        ("refactor write_utils helpers", ["scripts/kb/write_utils.py"], True),
        ("update AGENTS matrix", ["AGENTS.md"], True),
        ("schema migration", ["schema/page-template.md"], True),
        ("update spec", ["raw/processed/SPEC.md"], True),
        ("fix pre-commit hook", [".pre-commit-config.yaml"], True),
        # Gate B / U6 finding: Jules persona PR learning loop memory paths.
        ("jules-memory: append bolt learning entry", [".jules/bolt.md"], True),
        ("jules-memory: append sentinel learning entry", [".jules/sentinel.md"], True),
        # Missing token: neither path is acknowledged.
        ("fix: routine cleanup", [".jules/bolt.md"], False),
        ("fix: routine cleanup", [".jules/sentinel.md"], False),
        # Issue #820: Fleet dependency manifest and lockfile.
        # Only ``deps`` acknowledges them; the ``fleet`` commit scope must not.
        ("chore(deps): bump", ["scripts/fleet/bun.lock"], True),
        ("chore(deps): pin jules sdk", ["scripts/fleet/package.json"], True),
        ("chore(deps): set registry", ["scripts/fleet/.npmrc"], True),
        ("chore(deps): tune install", ["scripts/fleet/bunfig.toml"], True),
        ("fix(fleet): tweak merge", ["scripts/fleet/bun.lock"], False),
        ("fix(fleet): tweak merge", ["scripts/fleet/package.json"], False),
        ("fix(fleet): tweak merge", ["scripts/fleet/.npmrc"], False),
        ("fix(fleet): tweak merge", ["scripts/fleet/bunfig.toml"], False),
        ("ci(actions): harden token composite", [".github/actions/x/action.yml"], True),
        ("fix: routine cleanup", [".github/actions/x/action.yml"], False),
        # ``Wikipedia`` must NOT match ``wiki`` (word-boundary enforcement).
        ("Wikipedia article", ["wiki/page.md"], False),
        # ``Adrian`` must NOT match ``adr`` (word-boundary enforcement).
        ("Adrian's fix", ["docs/decisions/ADR-001.md"], False),
    ],
)
def test_gate_b_token_coverage(
    title: str,
    changed_paths: list[str],
    expected_pass: bool,
) -> None:
    passed, errors = check_gate_b(title, "", changed_paths)
    assert passed is expected_pass, (
        f"title={title!r}, paths={changed_paths!r}: "
        f"expected passed={expected_pass} but got {passed}. errors={errors}"
    )


def test_gate_b_token_set_is_pinned() -> None:
    """The gate B token set must match the spec-defined enumeration exactly."""
    expected = frozenset({
        "wiki",
        "schema",
        "adr",
        "adrs",
        "agents",
        "copilot",
        "contracts",
        "write_utils",
        "spec",
        "workflows",
        "pre-commit",
        "jules",
        "deps",
        "actions",
    })
    assert GATE_B_TOKENS == expected, (
        f"GATE_B_TOKENS drifted from spec. "
        f"Extra: {GATE_B_TOKENS - expected}, Missing: {expected - GATE_B_TOKENS}"
    )


def test_gate_b_jules_memory_paths_repro() -> None:
    """Regression for the PR #547 review finding: proposal-mode PRs modify
    `.jules/bolt.md`/`.jules/sentinel.md` (both in SENSITIVE_PATHS), but
    before this fix neither path had a `_PATH_TO_TOKENS` entry nor a Jules
    token in `GATE_B_TOKENS`, so `check_gate_b` always failed for these PRs
    with an empty "Add one of" list — blocking every generated learning
    proposal's normal CI/merge path. Reproduces the exact repro from the
    review comment.
    """
    passed, errors = check_gate_b(
        "jules-memory: append bolt learning entry", "", [".jules/bolt.md"]
    )
    assert passed is True, f"expected gate B to pass; got errors={errors}"


@pytest.mark.parametrize(
    "path",
    [
        "scripts/fleet/package.json",
        "scripts/fleet/bun.lock",
        "scripts/fleet/bunfig.toml",
        "scripts/fleet/.npmrc",
    ],
)
def test_gate_b_flags_fleet_dependency_files(path: str) -> None:
    """Issue #820: Fleet dependency files are sensitive and acknowledgeable."""
    from scripts.kb.contracts import SENSITIVE_PATHS  # noqa: PLC0415

    assert path in SENSITIVE_PATHS
    passed, errors = check_gate_b("fix: routine cleanup", "", [path])
    assert passed is False
    assert any("Add one of: deps." in e for e in errors), errors


def test_every_sensitive_path_has_gate_b_tokens() -> None:
    """Every SENSITIVE_PATHS entry must be acknowledgeable via gate B tokens."""
    from scripts.kb.contracts import SENSITIVE_PATHS  # noqa: PLC0415
    from scripts.validation.check_commit_scope import (  # noqa: PLC0415
        _PATH_TO_TOKENS,
    )

    unmapped = [p for p in SENSITIVE_PATHS if not _PATH_TO_TOKENS.get(p)]
    assert not unmapped, f"SENSITIVE_PATHS without gate B tokens: {unmapped}"
    for path, tokens in _PATH_TO_TOKENS.items():
        assert set(tokens) <= GATE_B_TOKENS, (path, tokens)


def test_every_gate_b_mapping_is_a_sensitive_path() -> None:
    """_PATH_TO_TOKENS must not map paths that are absent from SENSITIVE_PATHS."""
    from scripts.kb.contracts import SENSITIVE_PATHS  # noqa: PLC0415
    from scripts.validation.check_commit_scope import (  # noqa: PLC0415
        _PATH_TO_TOKENS,
    )

    assert set(_PATH_TO_TOKENS) <= set(SENSITIVE_PATHS)


# ---------------------------------------------------------------------------
# Gate C — deletion-ratio guard
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "insertions, deletions, body, last_commit, reverts_validator, expected_pass",
    [
        # ------------------------------------------------------------------ #
        # Boundary / threshold cases                                          #
        # ------------------------------------------------------------------ #
        pytest.param(
            0, 50, "", "", None,
            True,
            id="gate_c_boundary_50_strict_gt_passes",
        ),
        pytest.param(
            0, 51, "", "", None,
            False,
            id="gate_c_boundary_51_no_trailer_fails",
        ),
        # Insertions offset: net 51 still fails
        pytest.param(
            49, 100, "", "", None,
            False,
            id="gate_c_net_51_after_offset_fails",
        ),
        # ------------------------------------------------------------------ #
        # Reverts: trailer in PR body last paragraph                          #
        # ------------------------------------------------------------------ #
        pytest.param(
            0, 100,
            "Reverts: wryenmeek/knowledgebase#1",
            "",
            _valid_reverts,
            True,
            id="gate_c_valid_reverts_body_last_para_passes",
        ),
        pytest.param(
            0, 100,
            "Reverts: wryenmeek/knowledgebase#99999",
            "",
            _invalid_reverts,
            False,
            id="gate_c_nonexistent_issue_fails",
        ),
        pytest.param(
            0, 100,
            f"Reverts: {'a' * 40}",
            "",
            _invalid_reverts,
            False,
            id="gate_c_sha_not_on_main_fails",
        ),
        pytest.param(
            0, 100,
            "Some description\n\nReverts: wryenmeek/knowledgebase#1\n\nFinal paragraph.",
            "",
            _valid_reverts,
            False,
            id="gate_c_reverts_buried_mid_body_fails",
        ),
        # ------------------------------------------------------------------ #
        # Cleanup: trailer                                                    #
        # ------------------------------------------------------------------ #
        pytest.param(
            0, 100, "",
            "feat: cleanup\n\nCleanup: dead-code removal, 200 lines",
            None,
            True,
            id="gate_c_cleanup_in_last_commit_footer_passes",
        ),
        pytest.param(
            0, 100, "", "feat: cleanup\n\nCleanup: x",
            None,
            False,
            id="gate_c_cleanup_reason_too_short_fails",
        ),
        pytest.param(
            0, 100, "", "feat: cleanup\n\nCleanup: exactly10c",
            None,
            True,
            id="gate_c_cleanup_exactly_10_chars_passes",
        ),
        # ------------------------------------------------------------------ #
        # Trailer location: last commit message                               #
        # ------------------------------------------------------------------ #
        pytest.param(
            0, 100, "",
            "feat: refactor\n\nReverts: #123",
            _valid_reverts,
            True,
            id="gate_c_valid_reverts_last_commit_message_passes",
        ),
        # ------------------------------------------------------------------ #
        # Trailer location: PR body last paragraph                            #
        # ------------------------------------------------------------------ #
        pytest.param(
            0, 100, "Reverts: #456", "",
            _valid_reverts,
            True,
            id="gate_c_valid_reverts_body_only_passes",
        ),
        # ------------------------------------------------------------------ #
        # Cleanup: in PR body last paragraph                                  #
        # ------------------------------------------------------------------ #
        pytest.param(
            0, 100,
            "Some description\n\nCleanup: dead-code removal, 200 lines",
            "",
            None,
            True,
            id="gate_c_cleanup_in_body_last_paragraph_passes",
        ),
    ],
)
def test_gate_c(
    insertions: int,
    deletions: int,
    body: str,
    last_commit: str,
    reverts_validator,
    expected_pass: bool,
) -> None:
    passed, errors = check_gate_c(
        insertions, deletions, body, last_commit,
        reverts_validator=reverts_validator,
    )
    assert passed is expected_pass, (
        f"Expected gate C passed={expected_pass} but got {passed}. errors={errors}"
    )


def test_gate_c_threshold_constant_is_pinned() -> None:
    """The net-deletion threshold must be exactly 50 (strict ``>``)."""
    assert GATE_C_NET_DELETION_THRESHOLD == 50


# ---------------------------------------------------------------------------
# Both gates fire independently (no short-circuit)
# ---------------------------------------------------------------------------

def test_both_gates_fire_independently() -> None:
    """When both gates fail, both produce error messages — no short-circuit."""
    # Gate B: wiki touched, no wiki token in title or body.
    b_passed, b_errors = check_gate_b(
        "fix: tiny invisible change",
        "",
        ["wiki/important.md"],
    )
    # Gate C: net deletion > 50, no trailer.
    c_passed, c_errors = check_gate_c(0, 200, "", "")

    assert b_passed is False, "Gate B should fire"
    assert c_passed is False, "Gate C should fire"
    assert len(b_errors) >= 1, "Gate B should produce an error message"
    assert len(c_errors) >= 1, "Gate C should produce an error message"


# ---------------------------------------------------------------------------
# Scribe regression test
# ---------------------------------------------------------------------------

def test_scribe_regression_both_gates_fire() -> None:
    """Regression: the Scribe-style silent-revert pattern must fail both gates.

    The canonical attack:
    - Benign title with no sensitive-surface token.
    - ``Reverts:`` mention buried mid-body (not last paragraph → gate C
      does not consider it a valid trailer).
    - Massive net deletion from ``wiki/``.

    Both gate B and gate C must fire.
    """
    title = "bolt: optimize set conversion"
    body = (
        "Optimizing for performance.\n"
        "\n"
        "Reverts: wryenmeek/knowledgebase#1\n"
        "\n"
        "This final paragraph has no trailer."
    )
    changed_paths = [f"wiki/strategies/doc-{i}.md" for i in range(10)]
    insertions, deletions = 0, 2474

    b_passed, b_errors = check_gate_b(title, body, changed_paths)
    c_passed, c_errors = check_gate_c(
        insertions,
        deletions,
        body,
        "",
        reverts_validator=_valid_reverts,  # validator would approve #1 if it were valid
    )

    assert b_passed is False, (
        f"Gate B should fail: title has no wiki/schema/adr/etc token. errors={b_errors}"
    )
    assert c_passed is False, (
        f"Gate C should fail: Reverts: is mid-body, not last paragraph. errors={c_errors}"
    )


# ---------------------------------------------------------------------------
# Structured JSON report (--output) for false-positive audits (#803)
# ---------------------------------------------------------------------------

import json  # noqa: E402

from scripts.validation import check_commit_scope as ccs  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_main(
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    *,
    pr_number: str = "42",
    title: str = "fix: tidy",
    body: str = "",
    files: list[dict[str, object]] | None = None,
) -> int:
    monkeypatch.setenv("PR_NUMBER", pr_number)
    monkeypatch.setenv("PR_TITLE", title)
    monkeypatch.setenv("PR_BODY", body)
    monkeypatch.setattr(ccs, "_get_pr_files", lambda _n: list(files or []))
    monkeypatch.setattr(ccs, "_get_last_commit_msg", lambda: "")
    return ccs.main(argv)


def test_report_records_both_gate_reason_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "report.json"
    files = [{"filename": "wiki/a.md", "additions": 0, "deletions": 80}]
    rc = _run_main(monkeypatch, ["--output", str(out)], files=files)

    assert rc == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["surface"] == ccs.SURFACE
    assert report["status"] == "fail"
    assert report["pr_number"] == "42"
    assert report["reason_codes"] == [
        ccs.REASON_GATE_B_UNACKNOWLEDGED,
        ccs.REASON_GATE_C_NET_DELETION,
    ]
    assert report["gates"]["B"]["passed"] is False
    assert report["gates"]["B"]["uncovered_surfaces"] == ["wiki/"]
    assert report["gates"]["C"]["net_deletions"] == 80
    assert report["diff"] == {"files": 1, "insertions": 0, "deletions": 80}


def test_report_on_pass_has_no_reason_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "report.json"
    files = [{"filename": "scripts/x.py", "additions": 3, "deletions": 1}]
    rc = _run_main(monkeypatch, ["--output", str(out)], files=files)

    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "pass"
    assert report["reason_codes"] == []
    assert report["gates"]["B"]["passed"] is True
    assert report["gates"]["C"]["passed"] is True


def test_report_flags_pr_files_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An empty file list passes both gates trivially; flag it for audits."""
    out = tmp_path / "report.json"
    rc = _run_main(monkeypatch, ["--output", str(out)], files=[])

    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["warnings"] == [ccs.WARNING_PR_FILES_EMPTY]


def test_report_records_missing_pr_number(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "report.json"
    rc = _run_main(monkeypatch, ["--output", str(out)], pr_number="")

    assert rc == 1
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["status"] == "fail"
    assert report["reason_codes"] == [ccs.REASON_MISSING_PR_NUMBER]


@pytest.mark.parametrize(
    "rel", ["wiki/commit-scope-report.json", "commit-scope-report.json"]
)
def test_output_inside_repository_is_rejected(
    monkeypatch: pytest.MonkeyPatch, rel: str
) -> None:
    target = REPO_ROOT / rel
    assert not target.exists()
    rc = _run_main(monkeypatch, ["--output", str(target)])

    assert rc == 1
    assert not target.exists()


def test_output_symlink_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    real = tmp_path / "real.json"
    real.write_text("{}", encoding="utf-8")
    link = tmp_path / "link.json"
    link.symlink_to(real)

    rc = _run_main(monkeypatch, ["--output", str(link)])

    assert rc == 1
    assert real.read_text(encoding="utf-8") == "{}"


def test_output_through_symlinked_parent_into_repo_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    link_dir = tmp_path / "repo-link"
    link_dir.symlink_to(REPO_ROOT, target_is_directory=True)
    target = REPO_ROOT / "commit-scope-report-via-link.json"
    assert not target.exists()

    rc = _run_main(monkeypatch, ["--output", str(link_dir / target.name)])

    assert rc == 1
    assert not target.exists()


def test_relative_in_repo_output_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO_ROOT)
    target = REPO_ROOT / "wiki" / "x.json"
    assert not target.exists()

    rc = _run_main(monkeypatch, ["--output", "wiki/x.json"])

    assert rc == 1
    assert not target.exists()


def test_output_with_missing_parent_dir_fails_even_when_gates_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = tmp_path / "missing-dir" / "report.json"
    files = [{"filename": "scripts/x.py", "additions": 3, "deletions": 1}]

    rc = _run_main(monkeypatch, ["--output", str(out)], files=files)

    assert rc == 1
    assert not out.exists()
