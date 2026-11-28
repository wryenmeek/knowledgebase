"""Per-workflow contract tests for `.github/workflows/jules-account-probe.yml`.

This file pins the invariants that the cross-functional review (2026-06-21)
required before the schedule + tracking-issue notification path was considered
safe to merge (Issue #349):

1. Both `workflow_dispatch` AND `schedule` triggers are present.
2. Schedule cron is exactly `0 0,9,18 * * *` (3 slots/day: 00:00/09:00/18:00 UTC).
3. Workflow-level `permissions:` contains only `contents: read`.
   `issues: write` must NOT appear at the workflow level (widest scope).
4. The `notify` job declares `issues: write` in its own `permissions:` block
   (narrowest scope that GitHub Actions supports for issue comment writes).
5. `JULES_API_KEY` is step-scoped — NOT declared in `jobs.probe.env` or
   workflow-level `env`.
6. The notify step treats only `needs.probe.result == 'success'` as healthy;
   `cancelled` (job-level timeout), `timed_out`, `skipped`, and `failure`
   never post "✅ Recovered" (Issue #799). A `success` whose session scan
   stopped at the deadline (or lacks scan metadata) is "inconclusive" and is
   also never reported as recovered. Exercised by running the step's shell
   script against a stubbed `gh`.
7. The `scan` step exposes sanitized `stopReason`/`truncated`/`sessionsScanned`
   job outputs and writes them to the step summary.

Follows the per-workflow contract test pattern established by
`tests/kb/test_jules_archive_stale_workflow.py`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml


WORKFLOW_PATH = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "jules-account-probe.yml"
EXPECTED_CRON = "0 0,9,18 * * *"


@pytest.fixture(scope="module")
def workflow() -> dict:
    """Parse the workflow YAML once per test session."""
    assert WORKFLOW_PATH.exists(), f"Missing workflow file: {WORKFLOW_PATH}"
    return yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def workflow_text() -> str:
    """Raw workflow text for substring assertions that need the source form."""
    return WORKFLOW_PATH.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def probe_job(workflow: dict) -> dict:
    jobs = workflow.get("jobs", {})
    assert "probe" in jobs, "expected a `probe` job in jules-account-probe.yml"
    return jobs["probe"]


@pytest.fixture(scope="module")
def notify_job(workflow: dict) -> dict:
    jobs = workflow.get("jobs", {})
    assert "notify" in jobs, (
        "expected a `notify` job in jules-account-probe.yml for tracking-issue updates"
    )
    return jobs["notify"]


# ---------------------------------------------------------------------------
# Trigger tests
# ---------------------------------------------------------------------------

def test_workflow_dispatch_trigger_present(workflow: dict) -> None:
    on_block = workflow.get(True, workflow.get("on", {}))
    assert "workflow_dispatch" in on_block, (
        "jules-account-probe.yml must have a `workflow_dispatch` trigger"
    )


def test_schedule_trigger_present(workflow: dict) -> None:
    on_block = workflow.get(True, workflow.get("on", {}))
    assert "schedule" in on_block, (
        "jules-account-probe.yml must have a `schedule` trigger (cron `0 0,9,18 * * *`)"
    )


def test_schedule_cron_is_exactly_three_daily_slots(workflow: dict) -> None:
    on_block = workflow.get(True, workflow.get("on", {}))
    schedule = on_block.get("schedule", [])
    crons = [str(item["cron"]) for item in schedule if isinstance(item, dict) and "cron" in item]
    assert EXPECTED_CRON in crons, (
        f"jules-account-probe.yml must have cron schedule `{EXPECTED_CRON}` "
        f"(3 slots/day: 00:00/09:00/18:00 UTC). Found: {crons}"
    )


# ---------------------------------------------------------------------------
# Permission tests
# ---------------------------------------------------------------------------

def test_workflow_level_permissions_are_contents_read_only(workflow: dict) -> None:
    """Workflow-level permissions must be {contents: read} only.

    `issues: write` must NOT appear at the workflow level — it is scoped
    to the `notify` job to minimize the blast radius if the token is
    compromised.
    """
    perms = workflow.get("permissions", {})
    assert isinstance(perms, dict), (
        f"workflow-level permissions must be a mapping. Got: {type(perms).__name__}"
    )
    assert perms.get("contents") == "read", (
        f"workflow-level `permissions.contents` must be `read`. Got: {perms.get('contents')!r}"
    )
    assert "issues" not in perms, (
        "workflow-level `permissions.issues` must NOT be declared. "
        "`issues: write` belongs in the `notify` job's permissions block only."
    )


def test_notify_job_has_issues_write(notify_job: dict) -> None:
    """`notify` job must declare `issues: write` in its own permissions block."""
    perms = notify_job.get("permissions", {})
    assert isinstance(perms, dict), (
        f"`notify` job permissions must be a mapping. Got: {type(perms).__name__}"
    )
    assert perms.get("issues") == "write", (
        f"`notify` job must declare `permissions.issues: write`. "
        f"Got: {perms.get('issues')!r}"
    )


def test_probe_job_does_not_have_issues_write(probe_job: dict) -> None:
    """`probe` job must NOT declare `issues: write` — probe is read-only."""
    perms = probe_job.get("permissions", {})
    if not isinstance(perms, dict):
        return  # No job-level permissions at all → fine
    assert "issues" not in perms, (
        "`probe` job must NOT declare `permissions.issues` — "
        "only the `notify` job needs issue-write access."
    )


# ---------------------------------------------------------------------------
# JULES_API_KEY scope test
# ---------------------------------------------------------------------------

def test_jules_api_key_is_step_scoped_not_job_scoped(probe_job: dict) -> None:
    """`JULES_API_KEY` must be bound at the step level, not the job level.

    Per AGENTS.md: job-level secrets leak to all steps including
    `actions/checkout` and third-party actions.
    """
    job_env = probe_job.get("env", {}) or {}
    assert "JULES_API_KEY" not in job_env, (
        "JULES_API_KEY must NOT be declared at the job level (`jobs.probe.env`). "
        "Bind it at the step level (`steps[].env.JULES_API_KEY`) so it does not "
        "leak to checkout and other steps."
    )
    steps = probe_job.get("steps", [])
    step_env_declarations = [
        bool((step.get("env") or {}).get("JULES_API_KEY"))
        for step in steps
    ]
    assert any(step_env_declarations), (
        "Expected at least one step in the `probe` job to declare JULES_API_KEY "
        "in its `env` block."
    )


# ---------------------------------------------------------------------------
# Notify job structure tests
# ---------------------------------------------------------------------------

def test_notify_job_runs_if_always(notify_job: dict) -> None:
    """`notify` job must have `if: always()` so it runs even when probe fails."""
    job_if = str(notify_job.get("if", "")).strip()
    assert "always()" in job_if, (
        f"`notify` job must have `if: always()` to run even when probe fails. "
        f"Got: {job_if!r}"
    )


def test_notify_job_depends_on_probe(notify_job: dict) -> None:
    """`notify` job must declare `needs: probe`."""
    needs = notify_job.get("needs", [])
    if isinstance(needs, str):
        needs = [needs]
    assert "probe" in needs, (
        "`notify` job must declare `needs: probe` so it runs after the probe job."
    )


def test_notify_job_uses_probe_result_from_needs(workflow_text: str) -> None:
    """The notification step must read `needs.probe.result` (not a hard-coded value)."""
    assert "needs.probe.result" in workflow_text, (
        "The `notify` job must reference `needs.probe.result` to determine "
        "whether the probe succeeded or failed."
    )


# ---------------------------------------------------------------------------
# Tracking-issue lookup tests
# ---------------------------------------------------------------------------

def test_notify_step_looks_up_by_probe_tracking_label(workflow_text: str) -> None:
    """The notification step must look up the tracking issue by `probe-tracking` label."""
    assert "probe-tracking" in workflow_text, (
        "The `notify` job must look up the tracking issue using the "
        "`probe-tracking` label."
    )


def test_notify_step_fails_closed_on_missing_issue(workflow_text: str) -> None:
    """The notification step must fail closed (exit 1) when no tracking issue is found."""
    assert "exit 1" in workflow_text, (
        "The `notify` step must call `exit 1` when the tracking issue is missing."
    )


def test_failure_comment_uses_prefix(workflow_text: str) -> None:
    """Failure comments must use the `❌ Probe failed` prefix for recovery detection."""
    assert "❌ Probe failed" in workflow_text, (
        "The failure comment in the `notify` step must start with `❌ Probe failed` "
        "so the recovery-detection algorithm can identify failure comments."
    )


def test_recovery_comment_uses_prefix(workflow_text: str) -> None:
    """Recovery comments must use the `✅ Recovered` prefix."""
    assert "✅ Recovered" in workflow_text, (
        "The recovery comment in the `notify` step must start with `✅ Recovered`."
    )


# ---------------------------------------------------------------------------
# Notify-step behaviour (#799): only `success` may post "✅ Recovered"
# ---------------------------------------------------------------------------

_GH_STUB = """#!/usr/bin/env bash
set -euo pipefail
args="$*"
case "$1 $2" in
  "issue list")
    if [[ "$args" == *"length"* ]]; then echo 1; else echo 368; fi
    ;;
  "issue view")
    if [[ "$args" == *"if length > 0"* ]]; then
      printf '%s\\n' "$LAST_COMMENT"
    else
      echo "2|2026-11-27T00:00:00Z"
    fi
    ;;
  "issue comment")
    while [ $# -gt 0 ]; do
      if [ "$1" = "--body" ]; then printf '%s\\n---END---\\n' "$2" >> "$GH_COMMENT_LOG"; fi
      shift
    done
    ;;
  *) echo "unexpected gh call: $args" >&2; exit 2 ;;
esac
"""


def _notify_script(notify_job: dict) -> str:
    steps = [s for s in notify_job.get("steps", []) if s.get("name") == "Update tracking issue"]
    assert len(steps) == 1, "expected exactly one `Update tracking issue` step"
    return steps[0]["run"]


def _run_notify(
    notify_job: dict,
    tmp_path: Path,
    probe_result: str,
    last_comment: str,
    scan: tuple[str, str, str] = ("exhausted", "false", "42"),
) -> list[str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(_GH_STUB, encoding="utf-8")
    gh.chmod(0o755)
    log = tmp_path / "comments.log"
    script = tmp_path / "notify.sh"
    script.write_text(_notify_script(notify_job), encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "dummy",
        "PROBE_RESULT": probe_result,
        "RUN_URL": "https://github.com/o/r/actions/runs/1",
        "REPO": "o/r",
        "LAST_COMMENT": last_comment,
        "GH_COMMENT_LOG": str(log),
        "SCAN_STOP_REASON": scan[0],
        "SCAN_TRUNCATED": scan[1],
        "SCAN_SESSIONS": scan[2],
    }
    proc = subprocess.run(
        ["bash", "-e", str(script)], env=env, capture_output=True, text=True, timeout=30
    )
    assert proc.returncode == 0, proc.stderr
    if not log.exists():
        return []
    return [c.strip() for c in log.read_text(encoding="utf-8").split("---END---") if c.strip()]


@pytest.mark.parametrize("probe_result", ["cancelled", "timed_out", "skipped", "failure"])
def test_non_success_result_never_posts_recovered(
    notify_job: dict, tmp_path: Path, probe_result: str
) -> None:
    comments = _run_notify(notify_job, tmp_path, probe_result, "❌ Probe failed at earlier")
    assert len(comments) == 1, comments
    assert comments[0].startswith("❌ Probe failed"), comments[0]
    assert "✅ Recovered" not in comments[0]


def test_cancelled_result_is_labelled_inconclusive(notify_job: dict, tmp_path: Path) -> None:
    comments = _run_notify(notify_job, tmp_path, "cancelled", "")
    assert "probe-cancelled-or-timed-out" in comments[0]


def test_success_after_failure_posts_recovered(notify_job: dict, tmp_path: Path) -> None:
    comments = _run_notify(notify_job, tmp_path, "success", "❌ Probe failed at earlier")
    assert len(comments) == 1, comments
    assert comments[0].startswith("✅ Recovered"), comments[0]
    assert "stopReason=exhausted, truncated=false, sessionsScanned=42" in comments[0]


def test_capped_scan_recovery_reports_truncation(notify_job: dict, tmp_path: Path) -> None:
    comments = _run_notify(
        notify_job, tmp_path, "success", "❌ Probe failed at earlier", ("maxSessions", "true", "500")
    )
    assert comments[0].startswith("✅ Recovered"), comments[0]
    assert "stopReason=maxSessions, truncated=true, sessionsScanned=500" in comments[0]


@pytest.mark.parametrize(
    "scan",
    [("deadline", "true", "3"), ("", "", ""), ("evil`$(id)`", "maybe", "1; rm")],
)
def test_success_with_incomplete_scan_is_inconclusive_not_recovered(
    notify_job: dict, tmp_path: Path, scan: tuple[str, str, str]
) -> None:
    comments = _run_notify(notify_job, tmp_path, "success", "❌ Probe failed at earlier", scan)
    assert len(comments) == 1, comments
    assert comments[0].startswith("❌ Probe failed"), comments[0]
    assert "probe-scan-inconclusive" in comments[0]
    assert "✅ Recovered" not in comments[0]
    # Untrusted job outputs are reduced to fixed enums before rendering.
    assert "evil" not in comments[0] and "rm" not in comments[0]


# ---------------------------------------------------------------------------
# Scan-summary step (#799): exposes sanitized scan metadata
# ---------------------------------------------------------------------------

def _run_scan_step(probe_job: dict, tmp_path: Path, payload: str) -> tuple[dict, str]:
    steps = [s for s in probe_job.get("steps", []) if s.get("id") == "scan"]
    assert len(steps) == 1, "expected exactly one probe step with `id: scan`"
    probe_output = tmp_path / "probe-output.json"
    probe_output.write_text(payload, encoding="utf-8")
    out = tmp_path / "out"
    summary = tmp_path / "summary"
    script = tmp_path / "scan.sh"
    script.write_text(steps[0]["run"], encoding="utf-8")
    proc = subprocess.run(
        ["bash", "-e", str(script)],
        env={
            "PATH": os.environ.get("PATH", ""),
            "PROBE_OUTPUT": str(probe_output),
            "GITHUB_OUTPUT": str(out),
            "GITHUB_STEP_SUMMARY": str(summary),
        },
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    outputs = dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())
    return outputs, summary.read_text(encoding="utf-8")


def test_probe_job_exposes_scan_outputs(probe_job: dict) -> None:
    outputs = probe_job.get("outputs", {})
    for key in ("stop_reason", "truncated", "sessions_scanned"):
        assert f"steps.scan.outputs.{key}" in str(outputs.get(key, "")), key


def test_notify_reads_scan_outputs(workflow_text: str) -> None:
    assert "needs.probe.outputs.stop_reason" in workflow_text


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_scan_step_reports_truncation_in_summary(probe_job: dict, tmp_path: Path) -> None:
    payload = '{"scan": {"stopReason": "maxSessions", "truncated": true, "sessionsScanned": 500}}'
    outputs, summary = _run_scan_step(probe_job, tmp_path, payload)
    assert outputs == {"stop_reason": "maxSessions", "truncated": "true", "sessions_scanned": "500"}
    assert "maxSessions" in summary and "lower bounds" in summary


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not installed")
def test_scan_step_sanitizes_unexpected_values(probe_job: dict, tmp_path: Path) -> None:
    payload = '{"scan": {"stopReason": "x\\nmalicious=1", "truncated": "yes", "sessionsScanned": "1; rm"}}'
    outputs, _ = _run_scan_step(probe_job, tmp_path, payload)
    assert outputs == {"stop_reason": "unknown", "truncated": "unknown", "sessions_scanned": "unknown"}


def test_success_without_prior_failure_posts_nothing(notify_job: dict, tmp_path: Path) -> None:
    assert _run_notify(notify_job, tmp_path, "success", "✅ Recovered at earlier") == []
