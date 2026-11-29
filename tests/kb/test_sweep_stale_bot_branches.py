"""Tests for scripts/maintenance/sweep_stale_bot_branches.py.

Covers:
- Branch include-regex: parametrized for include and exclude cases.
- Boundary case: jules / google-labs-jules without trailing slash must NOT match.
- Staleness boundary: commit_age_days=13 → NOT flagged; 14 → flagged.
- No-open-PR filter: a stale branch WITH an open PR is NOT swept.
- Exclude-blocklist defense-in-depth: even when a broadened regex erroneously
  matches 'main', the post-filter blocklist still rejects it.
- Real-delete event guard (#797): --no-dry-run refused under GitHub Actions
  unless GITHUB_EVENT_NAME is workflow_dispatch; local runs unchanged.

All tests use pytest (ADR-029 — NOT unittest.TestCase).
"""

from __future__ import annotations

import pytest

from scripts.maintenance import sweep_stale_bot_branches as sweep
from scripts.maintenance.sweep_stale_bot_branches import (
    BRANCH_EXCLUDE_BLOCKLIST,
    BRANCH_INCLUDE_REGEX,
    REASON_REAL_DELETE_REQUIRES_DISPATCH,
    BranchInfo,
    branch_in_exclude_blocklist,
    branch_matches_include,
    filter_branches,
    is_stale,
)


# ---------------------------------------------------------------------------
# Include-regex parametrized tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "branch_name,expected",
    [
        # ── Include cases ────────────────────────────────────────────────
        ("jules/foo", True),
        ("jules/session-abc-123", True),
        ("google-labs-jules/bar", True),
        ("google-labs-jules/long/nested/path", True),
        ("copilot/baz", True),
        ("copilot/port-sweep-stale-bot-branches", True),
        # ── Exclude cases (should NOT match) ────────────────────────────
        ("agents/issue-123", False),
        ("agents/issue-456-feature", False),
        ("slice-8a-foo", False),
        ("fix/whatever", False),
        ("main", False),
        ("fleet-state", False),
        ("gh-pages", False),
        ("feature/my-feature", False),
        ("renovate/some-dep", False),
        # ── Boundary: without trailing slash MUST NOT match ──────────────
        ("jules", False),
        ("google-labs-jules", False),
        ("copilot", False),
    ],
)
def test_branch_matches_include(branch_name: str, expected: bool) -> None:
    """branch_matches_include must respect the narrow include allowlist."""
    result = branch_matches_include(branch_name)
    assert result == expected, (
        f"branch_matches_include({branch_name!r}) = {result}, expected {expected}"
    )


# ---------------------------------------------------------------------------
# Exclude-blocklist tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "branch_name,expected",
    [
        ("main", True),
        ("fleet-state", True),
        ("gh-pages", True),
        ("jules/foo", False),
        ("copilot/bar", False),
        ("google-labs-jules/baz", False),
    ],
)
def test_branch_in_exclude_blocklist(branch_name: str, expected: bool) -> None:
    assert branch_in_exclude_blocklist(branch_name) == expected


def test_exclude_blocklist_is_frozenset() -> None:
    """BRANCH_EXCLUDE_BLOCKLIST must be a frozenset (immutable, O(1) lookup)."""
    assert isinstance(BRANCH_EXCLUDE_BLOCKLIST, frozenset)


def test_exclude_blocklist_defense_in_depth() -> None:
    """Even if a broadened regex erroneously matches 'main', the blocklist rejects it.

    We synthesize a regex that matches everything (including 'main') and confirm
    that filter_branches still excludes 'main' via the post-filter blocklist.
    """
    import re

    broadened_include = re.compile(r"^")  # matches any branch

    # Monkeypatch the module-level constant for this test only
    import scripts.maintenance.sweep_stale_bot_branches as mod

    original = mod.BRANCH_INCLUDE_REGEX
    try:
        mod.BRANCH_INCLUDE_REGEX = broadened_include  # type: ignore[assignment]
        candidates = [
            BranchInfo(name="main", commit_age_days=30, has_open_pr=False),
            BranchInfo(name="fleet-state", commit_age_days=30, has_open_pr=False),
            BranchInfo(name="gh-pages", commit_age_days=30, has_open_pr=False),
            BranchInfo(name="jules/real-branch", commit_age_days=30, has_open_pr=False),
        ]
        swept = filter_branches(candidates, stale_threshold_days=14)
        swept_names = {b.name for b in swept}
        assert "main" not in swept_names, "main must be filtered by blocklist even with broadened regex"
        assert "fleet-state" not in swept_names, "fleet-state must be filtered by blocklist"
        assert "gh-pages" not in swept_names, "gh-pages must be filtered by blocklist"
        assert "jules/real-branch" in swept_names, "jules/real-branch should be swept"
    finally:
        mod.BRANCH_INCLUDE_REGEX = original  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Staleness boundary tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "commit_age_days,has_open_pr,expected_stale",
    [
        # Boundary: 13 days → NOT flagged
        (13, False, False),
        (13.9, False, False),
        # Boundary: exactly 14 days → flagged
        (14, False, True),
        (14.0, False, True),
        # Older than threshold → flagged
        (15, False, True),
        (20, False, True),
        (100, False, True),
        # Has open PR → NOT flagged regardless of age
        (20, True, False),
        (14, True, False),
        (100, True, False),
    ],
)
def test_is_stale_boundary(commit_age_days: float, has_open_pr: bool, expected_stale: bool) -> None:
    """is_stale must use >= threshold and must require no open PR."""
    branch = BranchInfo(
        name="jules/test-branch",
        commit_age_days=commit_age_days,
        has_open_pr=has_open_pr,
    )
    result = is_stale(branch, stale_threshold_days=14)
    assert result == expected_stale, (
        f"is_stale(age={commit_age_days}, pr={has_open_pr}) = {result}, expected {expected_stale}"
    )


# ---------------------------------------------------------------------------
# No-open-PR filter test
# ---------------------------------------------------------------------------


def test_stale_branch_with_open_pr_not_swept() -> None:
    """A jules/foo branch with commit_age_days=20 AND an open PR is NOT flagged."""
    branch = BranchInfo(name="jules/foo", commit_age_days=20, has_open_pr=True)
    assert not is_stale(branch, stale_threshold_days=14), (
        "Branch with open PR must not be swept regardless of age"
    )
    swept = filter_branches([branch], stale_threshold_days=14)
    assert swept == [], "Branch with open PR must not appear in sweep results"


# ---------------------------------------------------------------------------
# filter_branches integration tests
# ---------------------------------------------------------------------------


def test_filter_branches_returns_only_eligible() -> None:
    """filter_branches must combine include regex, blocklist, staleness, and open-PR checks."""
    candidates = [
        BranchInfo(name="jules/stale-no-pr", commit_age_days=20, has_open_pr=False),
        BranchInfo(name="jules/stale-with-pr", commit_age_days=20, has_open_pr=True),
        BranchInfo(name="jules/fresh-no-pr", commit_age_days=5, has_open_pr=False),
        BranchInfo(name="copilot/stale-no-pr", commit_age_days=30, has_open_pr=False),
        BranchInfo(name="google-labs-jules/stale-no-pr", commit_age_days=15, has_open_pr=False),
        BranchInfo(name="agents/issue-99", commit_age_days=60, has_open_pr=False),
        BranchInfo(name="main", commit_age_days=60, has_open_pr=False),
        BranchInfo(name="feature/something", commit_age_days=60, has_open_pr=False),
    ]
    swept = filter_branches(candidates, stale_threshold_days=14)
    swept_names = {b.name for b in swept}

    assert "jules/stale-no-pr" in swept_names
    assert "copilot/stale-no-pr" in swept_names
    assert "google-labs-jules/stale-no-pr" in swept_names

    assert "jules/stale-with-pr" not in swept_names
    assert "jules/fresh-no-pr" not in swept_names
    assert "agents/issue-99" not in swept_names
    assert "main" not in swept_names
    assert "feature/something" not in swept_names


def test_empty_candidates_returns_empty() -> None:
    assert filter_branches([], stale_threshold_days=14) == []


# ---------------------------------------------------------------------------
# Regex anchoring regression tests
# ---------------------------------------------------------------------------


def test_include_regex_is_anchored_at_start() -> None:
    """The include regex must use ^ anchor to prevent partial-prefix matches."""
    pattern = BRANCH_INCLUDE_REGEX.pattern
    assert pattern.startswith("^"), (
        f"BRANCH_INCLUDE_REGEX must start with ^ to prevent prefix-match bugs; got: {pattern!r}"
    )


def test_include_regex_requires_trailing_slash() -> None:
    """jules / google-labs-jules / copilot without a trailing slash must NOT match."""
    for bare in ("jules", "google-labs-jules", "copilot"):
        assert not branch_matches_include(bare), (
            f"Bare prefix '{bare}' (no trailing slash) must not match include regex"
        )


# ---------------------------------------------------------------------------
# Real-delete event guard (#797): defence in depth behind the workflow gate
# ---------------------------------------------------------------------------


def _forbid_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(*_a, **_k):
        raise AssertionError("git/gh must not run when real-delete is refused")

    monkeypatch.setattr(sweep, "build_branch_info_list", _fail)
    monkeypatch.setattr(sweep, "delete_branch", _fail)


@pytest.mark.parametrize("event", ["schedule", "push", "pull_request", "", None])
def test_no_dry_run_refused_outside_workflow_dispatch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], event: str | None
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    if event is None:
        monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    else:
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    _forbid_git(monkeypatch)

    assert sweep.main(["--no-dry-run"]) != 0
    assert REASON_REAL_DELETE_REQUIRES_DISPATCH in capsys.readouterr().err


def test_no_dry_run_allowed_under_workflow_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    stale = BranchInfo(name="jules/old", commit_age_days=30, has_open_pr=False)
    monkeypatch.setattr(sweep, "build_branch_info_list", lambda _d: [stale])
    deleted: list[str] = []
    monkeypatch.setattr(sweep, "delete_branch", lambda name: deleted.append(name) or True)

    assert sweep.main(["--no-dry-run"]) == 0
    assert deleted == ["jules/old"]


@pytest.mark.parametrize("actions", [None, "false", ""])
def test_no_dry_run_local_run_keeps_behaviour(
    monkeypatch: pytest.MonkeyPatch, actions: str | None
) -> None:
    if actions is None:
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    else:
        monkeypatch.setenv("GITHUB_ACTIONS", actions)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    stale = BranchInfo(name="copilot/old", commit_age_days=30, has_open_pr=False)
    monkeypatch.setattr(sweep, "build_branch_info_list", lambda _d: [stale])
    deleted: list[str] = []
    monkeypatch.setattr(sweep, "delete_branch", lambda name: deleted.append(name) or True)

    assert sweep.main(["--no-dry-run"]) == 0
    assert deleted == ["copilot/old"]


def test_dry_run_unaffected_by_event_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(sweep, "build_branch_info_list", lambda _d: [])
    monkeypatch.setattr(sweep, "delete_branch", lambda _n: pytest.fail("dry-run deleted"))

    assert sweep.main(["--dry-run"]) == 0


def test_run_timeout_raises_bounded_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> None:
        raise sweep.subprocess.TimeoutExpired(cmd, kwargs["timeout"], output="ghs_leakedtokenvalue")

    monkeypatch.setattr(sweep.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match=r"^git for-each-ref timed out after 15s$") as excinfo:
        sweep._run(["git", "for-each-ref", "refs/remotes/origin/"])
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__ is True


def test_check_open_pr_timeout_is_fail_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    def timed_out(cmd: list[str], **_kwargs: object) -> None:
        raise RuntimeError("gh pr timed out after 15s")

    monkeypatch.setattr(sweep, "_run", timed_out)
    assert sweep.check_open_pr("copilot/old") is True

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(
        sweep, "enumerate_remote_branches", lambda: [("copilot/old", 30.0)]
    )
    monkeypatch.setattr(sweep, "delete_branch", lambda _n: pytest.fail("deleted despite timeout"))

    assert sweep.main(["--no-dry-run"]) == 0
