"""Conflict-recovery prompt lookup in `.github/workflows/fleet-merge.yml` (#812).

Both conflict-recovery blocks must resolve the sessionId -> taskId mapping
through the shared fleet-state reader (`scripts/fleet/resolve-task-prompt.ts`,
which wraps `scripts/fleet/github/fleet-state.ts`) instead of reading the
local `sessions.json` of whatever `.fleet/` directory sorts last. CI checkouts
of main never carry live-date mappings; #809 persists them only to the
unprotected `fleet-state` branch.

The behavioral scenarios execute the real "Update branch and merge" and
"Merge all fleet PRs with passing CI" steps in a fixture repo with a stub `gh`
and a `bun` wrapper that records the re-dispatch prompt instead of calling
Jules. They need a real `bun`; CI-2 installs it, so a missing `bun` fails the
test when `CI` is set and only skips on local machines.
"""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest
import yaml

from tests.kb.fleet_dispatch_harness import (
    build_fixture_repo,
    extract_step_script,
    run_step,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "fleet-merge.yml"
MERGE_STEP = "Update branch and merge"
SWEEP_STEP = "Merge all fleet PRs with passing CI"
RESOLVER_CALL = (
    'TASK_PROMPT=$(FLEET_SESSION_ID="$SESSION_ID" bun scripts/fleet/resolve-task-prompt.ts)'
    " || RESOLVE_RC=$?"
)
RESOLVER_WARNING = "::warning::resolve-task-prompt.ts exited"
RESOLVER_FILES = (
    "scripts/fleet/resolve-task-prompt.ts",
    "scripts/fleet/github/fleet-state.ts",
    "scripts/fleet/github/fleet-paths.ts",
)

DATE = "2026_06_20"
SESSION_ID = "sess12345"
ISSUE_TASKS = '{"tasks": [{"id": "task-one", "prompt": "Original prompt from main"}]}'
PR_BODY = (
    "Fix things.\n\n"
    f"*PR created automatically by Jules for task [{SESSION_ID}]"
    f"(https://jules.google.com/task/{SESSION_ID}) started by @owner*"
)


def _bun_binary() -> str | None:
    found = shutil.which("bun")
    if found:
        return found
    candidate = Path.home() / ".bun" / "bin" / "bun"
    return str(candidate) if candidate.exists() else None


def _step_run(step_name: str) -> str:
    workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name") == step_name:
                return step["run"]
    raise AssertionError(f"step {step_name!r} not found")


@pytest.mark.parametrize("step_name", [MERGE_STEP, SWEEP_STEP])
def test_conflict_recovery_uses_shared_fleet_state_reader(step_name: str) -> None:
    run = _step_run(step_name)

    assert RESOLVER_CALL in run
    assert RESOLVER_WARNING in run
    assert "| head -n1 || true)" in run, "only the first Jules task URL may be used"
    assert "find .fleet" not in run
    code = [line for line in run.splitlines() if not line.lstrip().startswith("#")]
    assert not any("sessions.json" in line for line in code)
    assert run.index(RESOLVER_CALL) < run.index("gh pr close")
    assert "TASK_PROMPT=$(gh pr view" in run, "PR-body fallback must remain"


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _prepare(
    tmp_path: Path,
    fleet_state_sessions: str | None,
    *,
    resolver_files: tuple[str, ...] = RESOLVER_FILES,
) -> tuple[Path, dict[str, str], Path]:
    bun = _bun_binary()
    if bun is None:
        if os.environ.get("CI"):
            pytest.fail("bun is required in CI for the fleet-merge conflict-recovery e2e tests")
        pytest.skip("bun is not installed")

    branches = {"main": {f".fleet/{DATE}/issue_tasks.json": ISSUE_TASKS}}
    if fleet_state_sessions is not None:
        branches["fleet-state"] = {f".fleet/{DATE}/sessions.json": fleet_state_sessions}
    repo = build_fixture_repo(tmp_path, branches=branches)
    for rel in resolver_files:
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / rel, target)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    prompt_file = tmp_path / "prompt.txt"
    body_file = tmp_path / "body.txt"
    body_file.write_text(PR_BODY, encoding="utf-8")
    _write_executable(
        bin_dir / "gh",
        f"""#!/usr/bin/env bash
echo "gh $*" >> "{log}"
case "$*" in
  "pr list"*) echo '[{{"number": 42, "headRefName": "jules-x", "author": {{"login": "google-labs-jules"}}, "body": ""}}]' ;;
  *mergeStateStatus*) echo CLEAN ;;
  "pr update-branch"*) echo "error: merge conflict, cannot be rebased"; exit 1 ;;
  *baseRefName*) echo main ;;
  *"--json body"*) cat "{body_file}" ;;
esac
""",
    )
    _write_executable(
        bin_dir / "bun",
        f"""#!/usr/bin/env bash
if [ "${{1:-}}" = "-e" ]; then
  echo "bun -e" >> "{log}"
  printf '%s' "$TASK_PROMPT" > "{prompt_file}"
  exit 0
fi
exec "{bun}" "$@"
""",
    )
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "PR_NUM": "42",
        "REPO": "owner/repo",
        "REPO_OWNER": "owner",
        "INPUT_BASE_BRANCH": "main",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "commit.gpgsign",
        "GIT_CONFIG_VALUE_0": "false",
    }
    return repo, env, tmp_path


def _run_step(step_name: str, repo: Path, env: dict[str, str]):
    script = extract_step_script(WORKFLOW_PATH, step_name)
    return run_step(script, env=env, cwd=repo, timeout=60)


def _assert_redispatched_before_close(root: Path) -> None:
    calls = (root / "calls.log").read_text(encoding="utf-8").splitlines()
    assert calls.index("bun -e") < next(i for i, c in enumerate(calls) if c.startswith("gh pr close"))


def _assert_resolver_ran_cleanly(stderr: str) -> None:
    assert "Cannot find module" not in stderr
    assert "error:" not in stderr.lower()
    assert RESOLVER_WARNING not in stderr


STEPS = pytest.mark.parametrize("step_name", [MERGE_STEP, SWEEP_STEP])


@STEPS
def test_conflict_recovery_redispatches_prompt_mapped_on_fleet_state(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(
        tmp_path, f'[{{"taskId": "task-one", "sessionId": "{SESSION_ID}"}}]'
    )
    assert not (repo / ".fleet" / DATE / "sessions.json").exists()

    result = _run_step(step_name, repo, env)

    assert result.returncode == 0, result.stderr
    assert (root / "prompt.txt").read_text(encoding="utf-8") == "Original prompt from main"
    _assert_redispatched_before_close(root)
    assert f"via origin/fleet-state:.fleet/{DATE}/sessions.json" in result.stderr
    _assert_resolver_ran_cleanly(result.stderr)


@STEPS
def test_conflict_recovery_falls_back_to_pr_body_when_session_unmapped(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(tmp_path, '[{"taskId": "task-one", "sessionId": "other"}]')

    result = _run_step(step_name, repo, env)

    assert result.returncode == 0, result.stderr
    assert (root / "prompt.txt").read_text(encoding="utf-8") == PR_BODY
    assert f"No task prompt mapped for session {SESSION_ID}" in result.stderr
    _assert_resolver_ran_cleanly(result.stderr)
    _assert_redispatched_before_close(root)


@STEPS
def test_conflict_recovery_falls_back_when_fleet_state_branch_missing(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(tmp_path, None)

    result = _run_step(step_name, repo, env)

    assert result.returncode == 0, result.stderr
    assert (root / "prompt.txt").read_text(encoding="utf-8") == PR_BODY
    assert "could not fetch origin/fleet-state" in result.stderr
    assert f"No task prompt mapped for session {SESSION_ID}" in result.stderr
    assert "Cannot find module" not in result.stderr
    assert RESOLVER_WARNING not in result.stdout


@STEPS
def test_conflict_recovery_warns_and_falls_back_when_resolver_fails(
    tmp_path: Path, step_name: str
) -> None:
    broken = tuple(rel for rel in RESOLVER_FILES if not rel.endswith("fleet-paths.ts"))
    repo, env, root = _prepare(
        tmp_path,
        f'[{{"taskId": "task-one", "sessionId": "{SESSION_ID}"}}]',
        resolver_files=broken,
    )

    result = _run_step(step_name, repo, env)

    assert result.returncode == 0, result.stderr
    assert RESOLVER_WARNING in result.stdout
    assert (root / "prompt.txt").read_text(encoding="utf-8") == PR_BODY
    _assert_redispatched_before_close(root)
