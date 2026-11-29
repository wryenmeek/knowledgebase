"""Conflict-recovery re-dispatch in `.github/workflows/fleet-merge.yml` (#812, #823).

Both conflict-recovery blocks delegate to `scripts/fleet/redispatch-task.ts`,
which resolves the sessionId -> taskId mapping through the shared fleet-state
reader (`scripts/fleet/resolve-task-prompt.ts` wrapping
`scripts/fleet/github/fleet-state.ts`), runs `jules.run`, and records the new
session in `.fleet/<date>/sessions.json` on the unprotected `fleet-state`
branch (never `main`) before the workflow closes the original PR.

The behavioral scenarios execute the real "Update branch and merge" and
"Merge all fleet PRs with passing CI" steps in a fixture repo (bare origin +
clone) with a stub `gh` and a stub `@google/jules-sdk` module that records the
re-dispatch prompt instead of calling Jules. They need a real `bun`; CI-2
installs it, so a missing `bun` fails the test when `CI` is set and only skips
on local machines.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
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
REDISPATCH_CALL = "bun scripts/fleet/redispatch-task.ts"
REDISPATCH_FILES = (
    "scripts/fleet/redispatch-task.ts",
    "scripts/fleet/resolve-task-prompt.ts",
    "scripts/fleet/github/fleet-state.ts",
    "scripts/fleet/github/fleet-paths.ts",
)

DATE = "2026_06_20"
SESSIONS_REL = f".fleet/{DATE}/sessions.json"
SESSION_ID = "sess12345"
NEW_SESSION_ID = "sessNew42"
ISSUE_TASKS = '{"tasks": [{"id": "task-one", "prompt": "Original prompt from main"}]}'
PR_BODY = (
    "Fix things.\n\n"
    f"*PR created automatically by Jules for task [{SESSION_ID}]"
    f"(https://jules.google.com/task/{SESSION_ID}) started by @owner*"
)
JULES_SDK_STUB = f"""import fs from "node:fs";
import {{ execFileSync }} from "node:child_process";
export const jules = {{
  async run(request) {{
    if (process.env.JULES_STUB_FAIL) throw new Error("stub jules failure");
    fs.writeFileSync(process.env.JULES_STUB_PROMPT_FILE, request.prompt);
    if (process.env.JULES_STUB_DELETE_FLEET_STATE) {{
      execFileSync("git", ["--git-dir", process.env.JULES_STUB_DELETE_FLEET_STATE, "update-ref", "-d", "refs/heads/fleet-state"]);
    }}
    return {{ id: "{NEW_SESSION_ID}" }};
  }},
}};
"""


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


def _step_env(step_name: str) -> dict[str, str]:
    workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            if step.get("name") == step_name:
                return step.get("env", {})
    raise AssertionError(f"step {step_name!r} not found")


STEPS = pytest.mark.parametrize("step_name", [MERGE_STEP, SWEEP_STEP])


@STEPS
def test_conflict_recovery_delegates_to_redispatch_cli(step_name: str) -> None:
    run = _step_run(step_name)
    code = "\n".join(line for line in run.splitlines() if not line.lstrip().startswith("#"))

    assert REDISPATCH_CALL in code
    assert "bun -e" not in code, "inline re-dispatch must not record sessions out of band"
    assert "jules.run" not in code
    assert "${{" not in code, "workflow expressions must be routed through env:"
    assert "| head -n1 || true)" in code, "only the first Jules task URL may be used"
    assert 'FLEET_FALLBACK_PROMPT="$PR_BODY"' in code, "PR-body fallback must remain"
    assert "sessions.json" not in code
    assert code.index(REDISPATCH_CALL) < code.index("gh pr close")
    assert _step_env(step_name)["JULES_API_KEY"] == "${{ secrets.JULES_API_KEY }}"


def _write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _prepare(
    tmp_path: Path,
    fleet_state_sessions: str | None,
) -> tuple[Path, dict[str, str], Path]:
    bun = _bun_binary()
    if bun is None:
        if os.environ.get("CI"):
            pytest.fail("bun is required in CI for the fleet-merge conflict-recovery e2e tests")
        pytest.skip("bun is not installed")

    branches = {"main": {f".fleet/{DATE}/issue_tasks.json": ISSUE_TASKS}}
    if fleet_state_sessions is not None:
        branches["fleet-state"] = {SESSIONS_REL: fleet_state_sessions}
    repo = build_fixture_repo(tmp_path, branches=branches)
    for rel in REDISPATCH_FILES:
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / rel, target)
    sdk = repo / "scripts" / "fleet" / "node_modules" / "@google" / "jules-sdk"
    sdk.mkdir(parents=True)
    (sdk / "package.json").write_text(
        '{"name": "@google/jules-sdk", "type": "module", "main": "index.js"}', encoding="utf-8"
    )
    (sdk / "index.js").write_text(JULES_SDK_STUB, encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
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
echo "bun $*" >> "{log}"
exec "{bun}" "$@"
""",
    )
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "PR_NUM": "42",
        "REPO": "owner/repo",
        "REPO_OWNER": "owner",
        "INPUT_BASE_BRANCH": "main",
        "JULES_STUB_PROMPT_FILE": str(tmp_path / "prompt.txt"),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "commit.gpgsign",
        "GIT_CONFIG_VALUE_0": "false",
    }
    return repo, env, tmp_path


def _run_step(step_name: str, repo: Path, env: dict[str, str]):
    script = extract_step_script(WORKFLOW_PATH, step_name)
    return run_step(script, env=env, cwd=repo, timeout=60)


def _calls(root: Path) -> list[str]:
    return (root / "calls.log").read_text(encoding="utf-8").splitlines()


def _assert_redispatched_before_close(root: Path) -> None:
    calls = _calls(root)
    assert calls.index(REDISPATCH_CALL) < next(i for i, c in enumerate(calls) if c.startswith("gh pr close"))


def _origin_show(root: Path, spec: str) -> str | None:
    proc = subprocess.run(
        ["git", "--git-dir", str(root / "origin.git"), "show", spec],
        capture_output=True,
        text=True,
        check=False,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    )
    return proc.stdout if proc.returncode == 0 else None


@STEPS
def test_conflict_recovery_redispatches_mapped_prompt_and_records_session(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(
        tmp_path,
        json.dumps([{"taskId": "task-one", "sessionId": SESSION_ID}, {"taskId": "t2", "sessionId": "s2"}]),
    )
    assert not (repo / SESSIONS_REL).exists()
    main_before = _origin_show(root, "main")

    result = _run_step(step_name, repo, env)

    assert result.returncode == 0, result.stderr
    assert (root / "prompt.txt").read_text(encoding="utf-8") == "Original prompt from main"
    assert f"via origin/fleet-state:{SESSIONS_REL}" in result.stdout
    assert json.loads(_origin_show(root, f"fleet-state:{SESSIONS_REL}") or "null") == [
        {"taskId": "task-one", "sessionId": NEW_SESSION_ID},
        {"taskId": "t2", "sessionId": "s2"},
    ]
    assert _origin_show(root, "main") == main_before, "main must never be written"
    _assert_redispatched_before_close(root)


@STEPS
def test_conflict_recovery_falls_back_to_pr_body_when_session_unmapped(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(tmp_path, '[{"taskId": "task-one", "sessionId": "other"}]')
    tip_before = _origin_show(root, "fleet-state")

    result = _run_step(step_name, repo, env)

    assert result.returncode == 0, result.stderr
    assert (root / "prompt.txt").read_text(encoding="utf-8") == PR_BODY
    assert f"new session {NEW_SESSION_ID} is not recorded in fleet-state" in result.stdout
    assert _origin_show(root, "fleet-state") == tip_before
    _assert_redispatched_before_close(root)


@STEPS
def test_conflict_recovery_fails_closed_when_fleet_state_unreadable(
    tmp_path: Path, step_name: str
) -> None:
    # Replaces the old resolver-failure fallback: an unreadable mapping must
    # not be mistaken for "unmapped", so nothing is dispatched or closed.
    repo, env, root = _prepare(tmp_path, None)

    result = _run_step(step_name, repo, env)

    assert result.returncode != 0
    assert not (root / "prompt.txt").exists(), "jules.run must not be called"
    assert "::error::Cannot read the fleet session mapping" in result.stdout
    assert "Cannot find module" not in result.stderr
    assert not any(c.startswith("gh pr close") for c in _calls(root))


@STEPS
def test_conflict_recovery_fails_closed_on_malformed_fleet_state_mapping(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(tmp_path, "{not json")

    result = _run_step(step_name, repo, env)

    assert result.returncode != 0
    assert not (root / "prompt.txt").exists()
    assert "Malformed fleet session mapping" in result.stdout
    assert not any(c.startswith("gh pr close") for c in _calls(root))


@STEPS
def test_conflict_recovery_keeps_pr_open_when_persist_fails(
    tmp_path: Path, step_name: str
) -> None:
    # fleet-state disappears between the lookup and the persist (the stub
    # deletes it during jules.run): the step must fail and keep the PR open.
    repo, env, root = _prepare(tmp_path, json.dumps([{"taskId": "task-one", "sessionId": SESSION_ID}]))
    main_before = _origin_show(root, "main")

    result = _run_step(
        step_name, repo, {**env, "JULES_STUB_DELETE_FLEET_STATE": str(root / "origin.git")}
    )

    assert result.returncode != 0
    assert (root / "prompt.txt").read_text(encoding="utf-8") == "Original prompt from main"
    assert f"::error::New Jules session {NEW_SESSION_ID} (fleet date {DATE}, task \"task-one\")" in result.stdout
    assert _origin_show(root, "main") == main_before
    assert not any(c.startswith("gh pr close") for c in _calls(root))


@STEPS
def test_conflict_recovery_keeps_pr_open_when_dispatch_fails(
    tmp_path: Path, step_name: str
) -> None:
    repo, env, root = _prepare(tmp_path, json.dumps([{"taskId": "task-one", "sessionId": SESSION_ID}]))
    tip_before = _origin_show(root, "fleet-state")

    result = _run_step(step_name, repo, {**env, "JULES_STUB_FAIL": "1"})

    assert result.returncode != 0
    assert "stub jules failure" in result.stderr
    assert _origin_show(root, "fleet-state") == tip_before
    assert not any(c.startswith("gh pr close") for c in _calls(root))
