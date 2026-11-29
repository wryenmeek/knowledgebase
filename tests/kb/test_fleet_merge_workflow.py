"""Workflow contract checks for fleet-merge.yml and fleet-dispatch.yml.

Covers:
- Trigger type (workflow_run on CI-2 only — not check_suite, not schedule)
- Fork-PR guard (workflow_run must be from the parent repo, not a fork)
- Job structure (both jobs have timeouts, correct conditions)
- Concurrency serialisation contract
- Secret scoping (JULES_API_KEY must not appear at job level in either job)
- Shell injection guards (inputs.* must not be inline in run: blocks; both spaced
  and no-space expression forms are checked)
- Bun version pin (must be 1.3.1, not latest, in all bun workflow files)
- Re-dispatch ordering (bun re-dispatch must precede gh pr close)
- PR_BASE recovery (gh pr view --json baseRefName must appear in conflict path)
- Author filter on fleet-dispatch.yml (Phase 2a) must use login equality only

Migrated to pytest (ADR-029) on 2026-06-20 to clear the way for the
Layer 4 architectural change that split fleet-dispatch.yml into Phase 2a
(this file's `FleetDispatchInjectionGuardTests`) and Phase 2b (separate
workflow + separate test file `test_fleet_dispatch_after_merge.py`).
The pre-commit ratchet hook (scripts/hooks/check_test_framework.py)
required removing `unittest.TestCase` before modifying the assertion logic
that previously asserted Phase 1 contained the now-Phase-2b steps.
"""

from __future__ import annotations

import json
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
import yaml


WORKFLOW_PATH = Path(".github/workflows/fleet-merge.yml")
DISPATCH_PATH = Path(".github/workflows/fleet-dispatch.yml")
COPILOT_SETUP_PATH = Path(".github/workflows/copilot-setup-steps.yml")

BUN_PINNED_VERSION = "1.3.1"


def _collect_run_blocks(workflow: dict) -> list[str]:
    """Return all run: string values from every step in every job."""
    runs = []
    for job in workflow.get("jobs", {}).values():
        for step in job.get("steps", []):
            run_val = step.get("run")
            if run_val:
                runs.append(str(run_val))
    return runs


class _AssertMixin:
    """unittest-compatible assertion methods backed by plain `assert`.

    Used in lieu of `unittest.TestCase` to satisfy ADR-029's pytest ratchet
    while preserving the existing assertion style across the file.
    """

    def assertEqual(self, left, right, msg=None) -> None:
        assert left == right, msg or f"expected {left!r} == {right!r}"

    def assertIn(self, member, container, msg=None) -> None:
        assert member in container, msg or f"expected {member!r} in {container!r}"

    def assertNotIn(self, member, container, msg=None) -> None:
        assert member not in container, msg or f"expected {member!r} not in {container!r}"

    def assertTrue(self, expr, msg=None) -> None:
        assert expr, msg or f"expected truthy, got {expr!r}"

    def assertFalse(self, expr, msg=None) -> None:
        assert not expr, msg or f"expected falsy, got {expr!r}"

    def assertIsNotNone(self, value, msg=None) -> None:
        assert value is not None, msg or "expected not None"

    def assertIsNone(self, value, msg=None) -> None:
        assert value is None, msg or f"expected None, got {value!r}"

    def assertGreater(self, left, right, msg=None) -> None:
        assert left > right, msg or f"expected {left!r} > {right!r}"

    def assertGreaterEqual(self, left, right, msg=None) -> None:
        assert left >= right, msg or f"expected {left!r} >= {right!r}"

    def assertLessEqual(self, left, right, msg=None) -> None:
        assert left <= right, msg or f"expected {left!r} <= {right!r}"

    def assertIsInstance(self, obj, cls, msg=None) -> None:
        assert isinstance(obj, cls), msg or f"expected {obj!r} to be instance of {cls!r}"

    @contextmanager
    def subTest(self, **kwargs):
        # Non-TestCase pytest classes have no subTest equivalent. Use a no-op
        # context manager: the surrounding for-loop's iteration variable in
        # the assertion's f-string message still identifies which iteration
        # failed (subTest in unittest is mainly used for failure reporting,
        # not for execution semantics).
        _ = kwargs
        yield


class TestFleetMergeWorkflowContract(_AssertMixin):
    def setup_method(self) -> None:
        self.assertTrue(WORKFLOW_PATH.exists(), f"Missing: {WORKFLOW_PATH}")
        self.workflow_text = WORKFLOW_PATH.read_text(encoding="utf-8")
        self.workflow = yaml.safe_load(self.workflow_text)
        # YAML parses 'on' as True
        self.on_block: dict = self.workflow.get(True, self.workflow.get("on", {}))

    # ── Trigger contract ─────────────────────────────────────────────────────

    def test_trigger_is_workflow_run_not_check_suite(self) -> None:
        """Must use workflow_run, not check_suite (prevents concurrency queue overflow)."""
        self.assertIn("workflow_run", self.on_block)
        self.assertNotIn("check_suite", self.on_block)

    def test_trigger_is_not_schedule(self) -> None:
        """Must not have a cron schedule (replaced by event-driven architecture)."""
        self.assertNotIn("schedule", self.on_block)

    def test_workflow_run_targets_ci2_only(self) -> None:
        """workflow_run must target CI-2 by name — not all workflows."""
        wr = self.on_block.get("workflow_run", {})
        self.assertEqual(
            wr.get("workflows"),
            ["CI-2 Analyst Read-Only Diagnostics"],
            "workflow_run must target CI-2 exclusively to prevent queue overflow",
        )
        self.assertIn("completed", wr.get("types", []))

    def test_workflow_dispatch_input_declared(self) -> None:
        """Manual sweep must declare base_branch input."""
        wd = self.on_block.get("workflow_dispatch", {})
        inputs = wd.get("inputs", {})
        self.assertIn("base_branch", inputs)

    # ── Fork-PR guard ────────────────────────────────────────────────────────

    def test_merge_on_ci_pass_guards_against_fork_pr_runners(self) -> None:
        """merge-on-ci-pass must only fire for CI-2 runs from the parent repo.

        Without this guard, every fork PR that passes CI-2 causes fleet-merge
        to allocate a runner for the no-op fast-exit path (runner burn).
        The guard: github.event.workflow_run.repository.full_name == github.repository
        """
        job_if = str(self.workflow["jobs"]["merge-on-ci-pass"].get("if", ""))
        self.assertIn(
            "workflow_run.repository.full_name",
            job_if,
            "merge-on-ci-pass must check repository.full_name to block fork-PR runner burn",
        )
        self.assertIn("github.repository", job_if)

    # ── Job structure ────────────────────────────────────────────────────────

    def test_both_jobs_exist(self) -> None:
        jobs = self.workflow.get("jobs", {})
        self.assertIn("merge-on-ci-pass", jobs)
        self.assertIn("manual-sweep", jobs)

    def test_both_jobs_have_timeout(self) -> None:
        jobs = self.workflow.get("jobs", {})
        for job_name in ("merge-on-ci-pass", "manual-sweep"):
            with self.subTest(job=job_name):
                timeout = jobs[job_name].get("timeout-minutes")
                self.assertIsNotNone(timeout, f"{job_name} must declare timeout-minutes")
                self.assertGreater(int(timeout), 0)

    def test_merge_on_ci_pass_condition_checks_workflow_run_conclusion(self) -> None:
        """merge-on-ci-pass must only run when workflow_run concluded successfully."""
        job_if = str(self.workflow["jobs"]["merge-on-ci-pass"].get("if", ""))
        self.assertIn("workflow_run", job_if)
        self.assertIn("conclusion", job_if)
        self.assertIn("success", job_if)

    def test_manual_sweep_condition_is_workflow_dispatch(self) -> None:
        """manual-sweep must only run for workflow_dispatch events."""
        job_if = self.workflow["jobs"]["manual-sweep"].get("if", "")
        self.assertIn("workflow_dispatch", str(job_if))

    # ── Concurrency contract ─────────────────────────────────────────────────

    def test_concurrency_cancel_in_progress_is_false(self) -> None:
        """cancel-in-progress must be False — cancelling a running merge corrupts state."""
        concurrency = self.workflow.get("concurrency", {})
        self.assertFalse(
            concurrency.get("cancel-in-progress", True),
            "cancel-in-progress must be False to prevent mid-merge cancellation",
        )

    # ── Secret scoping ───────────────────────────────────────────────────────

    def test_jules_api_key_not_in_merge_on_ci_pass_job_env(self) -> None:
        """JULES_API_KEY must not be at job level in merge-on-ci-pass.

        Mounting it at job level exposes the key on every workflow_run event,
        including the no-op fast-exit path for non-fleet PRs.
        """
        job_env = self.workflow["jobs"]["merge-on-ci-pass"].get("env", {})
        self.assertNotIn(
            "JULES_API_KEY",
            job_env,
            "JULES_API_KEY must be step-scoped, not job-level, in merge-on-ci-pass",
        )

    def test_jules_api_key_not_in_manual_sweep_job_env(self) -> None:
        """JULES_API_KEY must not be at job level in manual-sweep either.

        Job-level env exposes the key to checkout, bun install, and every other
        step — unnecessary exposure. Must be scoped to the merge/re-dispatch step.
        """
        job_env = self.workflow["jobs"]["manual-sweep"].get("env", {})
        self.assertNotIn(
            "JULES_API_KEY",
            job_env,
            "JULES_API_KEY must be step-scoped, not job-level, in manual-sweep",
        )

    def test_jules_api_key_is_step_scoped_in_merge_on_ci_pass(self) -> None:
        """JULES_API_KEY must be present in at least one step env in merge-on-ci-pass."""
        steps = self.workflow["jobs"]["merge-on-ci-pass"].get("steps", [])
        step_names_with_key = [
            s.get("name", f"step[{i}]")
            for i, s in enumerate(steps)
            if "JULES_API_KEY" in s.get("env", {})
        ]
        self.assertTrue(
            step_names_with_key,
            "JULES_API_KEY must be present in at least one step env in merge-on-ci-pass "
            "(it is correctly step-scoped — do not move it to job level)",
        )

    def test_jules_api_key_is_step_scoped_in_manual_sweep(self) -> None:
        """JULES_API_KEY must be present in at least one step env in manual-sweep."""
        steps = self.workflow["jobs"]["manual-sweep"].get("steps", [])
        step_names_with_key = [
            s.get("name", f"step[{i}]")
            for i, s in enumerate(steps)
            if "JULES_API_KEY" in s.get("env", {})
        ]
        self.assertTrue(
            step_names_with_key,
            "JULES_API_KEY must be present in at least one step env in manual-sweep "
            "(it is correctly step-scoped — do not move it to job level)",
        )

    # ── Shell injection guards ───────────────────────────────────────────────

    def test_inputs_base_branch_not_directly_interpolated_in_run_blocks(self) -> None:
        """${{ inputs.base_branch }} must never appear inside a run: block.

        Direct interpolation enables shell injection via a crafted input value.
        The safe pattern is an env: block + shell variable expansion.

        Uses YAML parse to walk all run: values accurately (avoids regex
        false-matches on `workflow_run:` YAML keys and single-line run: steps).

        Both the spaced form (${{ inputs.base_branch }}) and the no-space form
        (${{inputs.base_branch}}) are checked — GitHub Actions accepts both.
        """
        for block in _collect_run_blocks(self.workflow):
            self.assertNotIn(
                "${{ inputs.base_branch }}",
                block,
                "inputs.base_branch must not be interpolated directly in a run: block",
            )
            self.assertNotIn(
                "${{inputs.base_branch}}",
                block,
                "inputs.base_branch (no-space form) must not be interpolated directly in a run: block",
            )

    def test_base_branch_env_var_pattern_present(self) -> None:
        """The safe expansion pattern must be in the manual-sweep step."""
        self.assertIn(
            "INPUT_BASE_BRANCH: ${{ inputs.base_branch }}",
            self.workflow_text,
        )
        self.assertIn(
            'BASE_BRANCH="${INPUT_BASE_BRANCH:-main}"',
            self.workflow_text,
        )

    def test_bun_redispatch_uses_env_var_not_inline_expression(self) -> None:
        """Re-dispatch must pass the base branch via env to the typed CLI (#823)."""
        self.assertIn('JULES_BASE_BRANCH="$BASE_BRANCH"', self.workflow_text)
        self.assertIn('JULES_BASE_BRANCH="$PR_BASE"', self.workflow_text)
        self.assertNotIn("bun -e", self.workflow_text)
        self.assertNotIn("baseBranch: 'main'", self.workflow_text)
        self.assertNotIn("baseBranch: '${BASE_BRANCH}'", self.workflow_text)

    # ── Bot filter ───────────────────────────────────────────────────────────

    def test_bot_filter_is_explicit_not_endswith(self) -> None:
        """Author filter must not use endswith('[bot]') — too broad, merges any bot PR."""
        self.assertNotIn('endswith("[bot]")', self.workflow_text)
        self.assertNotIn("endswith('[bot]')", self.workflow_text)
        # Must use an explicit equality check instead (the jq string is
        # double-quoted with escaped inner quotes so shell variables such as
        # ${REPO_OWNER} can be interpolated — see the repository-owner
        # fallback test below).
        self.assertIn("google-labs-jules", self.workflow_text)

    def test_author_filter_accepts_repository_owner_login(self) -> None:
        """Both fleet-merge author-filter jq expressions must also accept
        github.repository_owner as a PR author login, not just the literal
        'google-labs-jules' bot login.

        Jules's auth model shifted from bot-as-opener to PAT-based posting
        (PR #308 / Issue #82), where the PR opener is the human repository
        owner. fleet-dispatch.yml's Phase 2a pre-filter already accounts for
        this (`github.event.pull_request.user.login == github.repository_owner`),
        but fleet-merge.yml's find-pr and manual-sweep steps historically only
        matched the bot login, silently making every PAT-authored fleet PR
        (planning or per-task) invisible to `gh pr list` and never merged.
        """
        find_pr_step = next(
            step
            for step in self.workflow["jobs"]["merge-on-ci-pass"]["steps"]
            if step.get("id") == "find-pr"
        )
        find_pr_run = find_pr_step.get("run", "")
        self.assertIn("REPO_OWNER", find_pr_step.get("env", {}))
        self.assertIn("google-labs-jules", find_pr_run)
        self.assertIn("REPO_OWNER", find_pr_run)

        manual_sweep_job = self.workflow["jobs"]["manual-sweep"]
        merge_step = next(
            step
            for step in manual_sweep_job["steps"]
            if "gh pr list" in step.get("run", "")
        )
        merge_run = merge_step.get("run", "")
        self.assertIn("REPO_OWNER", merge_step.get("env", {}))
        self.assertIn("google-labs-jules", merge_run)
        self.assertIn("REPO_OWNER", merge_run)

    def test_author_filter_requires_verified_jules_session_marker(self) -> None:
        """Owner-login match alone must not be sufficient evidence of a fleet
        PR: both find-pr and manual-sweep's jq selections must also require
        a verified Jules session marker (`https://jules.google.com/task/
        <id>`) in the PR body, since github.repository_owner is also a
        legitimate human maintainer login. Without this, an ordinary
        owner-authored PR whose CI passes could be auto-merged (or
        redispatched to Jules on conflict) with zero fleet session evidence.
        """
        find_pr_step = next(
            step
            for step in self.workflow["jobs"]["merge-on-ci-pass"]["steps"]
            if step.get("id") == "find-pr"
        )
        find_pr_run = find_pr_step.get("run", "")
        self.assertIn(r"jules\\.google\\.com/task", find_pr_run)
        # `body` must be requested in the --json field list or the marker
        # check below has nothing to test against.
        self.assertIn("--json number,headRefOid,headRefName,author,body", find_pr_run)

        manual_sweep_job = self.workflow["jobs"]["manual-sweep"]
        merge_step = next(
            step
            for step in manual_sweep_job["steps"]
            if "gh pr list" in step.get("run", "")
        )
        merge_run = merge_step.get("run", "")
        self.assertIn(r"jules\\.google\\.com/task", merge_run)
        self.assertIn("--json number,headRefName,author,body", merge_run)

    def test_jq_predicate_rejects_owner_pr_without_jules_session_marker(self) -> None:
        """Functional regression: run find-pr's actual jq selection expression
        (extracted verbatim from the workflow YAML, piped from `gh pr list`
        rather than passed via `--jq`, per the round-2 fix) against fixture
        PR data and confirm an owner-authored PR with no Jules session
        marker is excluded, a jules-memory/* branch is excluded even with a
        marker, and a fleet-dispatched PR (same login, with the real
        anchored footer) is selected. Proves the fix is not just cosmetic
        YAML text but an enforced predicate.
        """
        import json
        import subprocess

        find_pr_step = next(
            step
            for step in self.workflow["jobs"]["merge-on-ci-pass"]["steps"]
            if step.get("id") == "find-pr"
        )
        run_script = find_pr_step["run"]
        # The workflow pipes `gh pr list` JSON into a standalone
        # `jq -r --arg sha ... --arg owner ... '...'` invocation (round 2
        # fix: `gh pr list --jq` does not forward `--arg`). Extract the
        # single-quoted jq program that follows.
        match = re.search(
            r"jq -r --arg sha \"\$HEAD_SHA\" --arg owner \"\$REPO_OWNER\" '(.*?)'\)",
            run_script,
            re.S,
        )
        assert match is not None, "could not locate the piped jq --arg expression in find-pr step"
        jq_expr = match.group(1)

        fixture = [
            {
                "number": 1,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-1",
                "author": {"login": "repo-owner"},
                "body": "This is an ordinary manually-opened PR with no Jules marker.",
            },
            {
                "number": 2,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-2",
                "author": {"login": "repo-owner"},
                "body": (
                    "*PR created automatically by Jules for task "
                    "[xyz789](https://jules.google.com/task/xyz789) "
                    "started by @repo-owner*"
                ),
            },
            {
                "number": 3,
                "headRefOid": "abc123",
                "headRefName": "jules-memory/foo",
                "author": {"login": "repo-owner"},
                "body": (
                    "*PR created automatically by Jules for task "
                    "[abc](https://jules.google.com/task/abc) "
                    "started by @repo-owner*"
                ),
            },
        ]

        result = subprocess.run(
            ["jq", "-r", "--arg", "sha", "abc123", "--arg", "owner", "repo-owner", jq_expr],
            input=json.dumps(fixture),
            capture_output=True,
            text=True,
            check=True,
        )
        selected = result.stdout.strip()
        self.assertEqual(selected, "2")

    def test_manual_sweep_jq_predicate_rejects_owner_pr_without_jules_session_marker(
        self,
    ) -> None:
        """Functional regression (symmetric with the find-pr test above):
        run manual-sweep's actual jq selection expression (extracted
        verbatim from the workflow YAML) against fixture PR data and
        confirm an owner-authored PR with no Jules session marker is
        excluded, a jules-memory/* branch is excluded even with a marker,
        and only genuine fleet-dispatched PRs (matching login + verified
        footer + non-jules-memory branch) are selected. manual-sweep's
        fixture omits `headRefOid` (unlike find-pr's), since the manual
        sweep is not scoped to a specific commit SHA.
        """
        import json
        import subprocess

        manual_sweep_job = self.workflow["jobs"]["manual-sweep"]
        merge_step = next(
            step
            for step in manual_sweep_job["steps"]
            if "gh pr list" in step.get("run", "")
        )
        run_script = merge_step["run"]
        match = re.search(
            r"jq -r --arg owner \"\$REPO_OWNER\" '(.*?)'\)",
            run_script,
            re.S,
        )
        assert match is not None, "could not locate the piped jq --arg expression in manual-sweep step"
        jq_expr = match.group(1)

        fixture = [
            {
                "number": 1,
                "headRefName": "fleet/task-1",
                "author": {"login": "repo-owner"},
                "body": "This is an ordinary manually-opened PR with no Jules marker.",
            },
            {
                "number": 2,
                "headRefName": "fleet/task-2",
                "author": {"login": "repo-owner"},
                "body": (
                    "*PR created automatically by Jules for task "
                    "[xyz789](https://jules.google.com/task/xyz789) "
                    "started by @repo-owner*"
                ),
            },
            {
                "number": 3,
                "headRefName": "jules-memory/foo",
                "author": {"login": "repo-owner"},
                "body": (
                    "*PR created automatically by Jules for task "
                    "[abc](https://jules.google.com/task/abc) "
                    "started by @repo-owner*"
                ),
            },
            {
                "number": 4,
                "headRefName": "fleet/task-4",
                "author": {"login": "google-labs-jules"},
                "body": "https://jules.google.com/task/def456",
            },
        ]

        result = subprocess.run(
            ["jq", "-r", "--arg", "owner", "repo-owner", jq_expr],
            input=json.dumps(fixture),
            capture_output=True,
            text=True,
            check=True,
        )
        selected = result.stdout.strip().splitlines()
        self.assertEqual(selected, ["2", "4"])

    def test_jq_predicate_rejects_malformed_evidence_pr_tokens(self) -> None:
        """Functional regression: both find-pr's and manual-sweep's jq
        anchored-footer predicate must reject near-miss/malformed footer
        text (missing anchors, mismatched session IDs, footer embedded
        mid-line) and only accept the exact, well-formed Jules-generated
        footer. Guards against a truncated or forged footer being silently
        trusted, since login match alone is not sufficient.
        """
        import json
        import subprocess

        real_footer = (
            "*PR created automatically by Jules for task "
            "[xyz789](https://jules.google.com/task/xyz789) started by @repo-owner*"
        )
        malformed_fixture = [
            {
                "number": 1,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-1",
                "author": {"login": "repo-owner"},
                "body": "http://jules.google.com/task/xyz789",  # bare mention, no footer at all
            },
            {
                "number": 2,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-2",
                "author": {"login": "repo-owner"},
                "body": (
                    "*PR created automatically by Jules for task "
                    "[fake](https://jules.google.com/task/real) started by @repo-owner*"
                ),  # mismatched link-text/URL session IDs
            },
            {
                "number": 3,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-3",
                "author": {"login": "repo-owner"},
                "body": "prefix text " + real_footer,  # footer not at start of its own line
            },
            {
                "number": 4,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-4",
                "author": {"login": "repo-owner"},
                "body": "quoting inline: " + real_footer + " within other prose",
            },
            {
                "number": 5,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-5",
                "author": {"login": "repo-owner"},
                "body": real_footer.rstrip("*"),  # missing closing asterisk
            },
            {
                "number": 6,
                "headRefOid": "abc123",
                "headRefName": "fleet/task-6",
                "author": {"login": "repo-owner"},
                "body": real_footer,  # well-formed: must be the only match
            },
        ]

        find_pr_step = next(
            step
            for step in self.workflow["jobs"]["merge-on-ci-pass"]["steps"]
            if step.get("id") == "find-pr"
        )
        find_pr_match = re.search(
            r"jq -r --arg sha \"\$HEAD_SHA\" --arg owner \"\$REPO_OWNER\" '(.*?)'\)",
            find_pr_step["run"],
            re.S,
        )
        assert find_pr_match is not None
        find_pr_jq = find_pr_match.group(1)
        find_pr_result = subprocess.run(
            ["jq", "-r", "--arg", "sha", "abc123", "--arg", "owner", "repo-owner", find_pr_jq],
            input=json.dumps(malformed_fixture),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(find_pr_result.stdout.strip(), "6")

        manual_sweep_job = self.workflow["jobs"]["manual-sweep"]
        merge_step = next(
            step for step in manual_sweep_job["steps"] if "gh pr list" in step.get("run", "")
        )
        manual_sweep_match = re.search(
            r"jq -r --arg owner \"\$REPO_OWNER\" '(.*?)'\)",
            merge_step["run"],
            re.S,
        )
        assert manual_sweep_match is not None
        manual_sweep_jq = manual_sweep_match.group(1)
        # manual-sweep's fixture omits headRefOid (not used by that predicate).
        manual_sweep_fixture = [
            {k: v for k, v in pr.items() if k != "headRefOid"} for pr in malformed_fixture
        ]
        manual_sweep_result = subprocess.run(
            ["jq", "-r", "--arg", "owner", "repo-owner", manual_sweep_jq],
            input=json.dumps(manual_sweep_fixture),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(manual_sweep_result.stdout.strip(), "6")

    # ── Jules persona PR learning loop exclusion (U6/R12) ───────────────────

    def test_jules_memory_branch_excluded_from_find_pr(self) -> None:
        """merge-on-ci-pass's find-pr step must explicitly exclude
        jules-memory/* branches (the Jules persona PR learning loop's
        proposal branch prefix) so a learning-proposal PR can never be
        auto-merged even if its author login incidentally matches.
        """
        job = self.workflow["jobs"]["merge-on-ci-pass"]
        find_pr_step = next(
            step for step in job["steps"] if step.get("id") == "find-pr"
        )
        run_val = find_pr_step.get("run", "")
        self.assertIn("jules-memory/", run_val)
        self.assertIn("headRefName", run_val)

    def test_jules_memory_branch_excluded_from_manual_sweep(self) -> None:
        """manual-sweep's PR-listing step must explicitly exclude
        jules-memory/* branches for the same reason as find-pr above.
        """
        job = self.workflow["jobs"]["manual-sweep"]
        for step in job["steps"]:
            run_val = step.get("run", "")
            if "gh pr list" in run_val and "headRefName" in run_val:
                self.assertIn("jules-memory/", run_val)
                return
        raise AssertionError("manual-sweep has no gh pr list step referencing headRefName")

    def test_bot_filter_is_widened_to_repository_owner(self) -> None:
        """Author filter must also match github.repository_owner (PAT-based posting).

        Jules's auth model shifted from bot-authored PRs ('google-labs-jules')
        to PAT-based posting under the operator's own login some time after
        the original 'google-labs-jules'-only filter was written (mirrors the
        Phase 2a fix documented in ADR-019 Consequences row 3 / issue #82 /
        #299 / #307 / #308). A filter restricted to the bot identity alone
        silently matches zero PRs post-shift, making both the event-driven
        find-pr step and the manual-sweep step permanently no-op. Both must
        widen to accept github.repository_owner as well.

        A bare substring `test("jules.google.com/task/")` match on the PR
        body is spoofable (Codex review finding on #566, round 2): any
        owner-authored PR that merely mentions a Jules URL in unrelated
        discussion would be misclassified as a fleet PR. Cross-validating
        the extracted session ID against `.fleet/*/sessions.json` was tried
        and rejected (Codex finding on #566, round 3): that file is only
        ever committed to main by manual/historical commits, never by the
        automated fleet-dispatch-after-merge.yml pipeline itself, so real
        automation-generated PRs would always fail that lookup. Owner-
        authored candidates are instead only trusted when the body matches
        the EXACT, anchored footer Jules itself appends verbatim to every
        PR it opens (Jules-service-generated text, not produced by any
        function in this repo — buildDispatchCommentBody in
        scripts/fleet/fleet-dispatch.ts only builds the *issue* tracking
        comment, a different template), tied to the real repository_owner
        login.
        """
        self.assertIn("REPO_OWNER: ${{ github.repository_owner }}", self.workflow_text)
        self.assertIn('.author.login == "google-labs-jules"', self.workflow_text)
        self.assertIn(".author.login == $owner", self.workflow_text)
        # Owner-authored candidates must be gated on the anchored, full
        # Jules-generated footer text — not a bare task-URL substring test.
        self.assertIn(
            "PR created automatically by Jules for task",
            self.workflow_text,
        )
        self.assertIn("started by @", self.workflow_text)
        # The match must be fully line-anchored (multiline `^...$`) so a PR
        # merely quoting the footer inline within other prose does not
        # match (Codex finding on #566, round 4).
        self.assertIn("(?m)^\\\\*PR created automatically by Jules for task", self.workflow_text)
        # The session ID must be captured once and backreferenced so the
        # link text and the URL segment are required to be the SAME value —
        # a forged `[fake](.../real-id)` must not satisfy the match.
        self.assertIn("(?<sid>[A-Za-z0-9_-]+)", self.workflow_text)
        self.assertIn("\\\\k<sid>", self.workflow_text)

    def test_gh_pr_list_jq_flag_receives_single_expression(self) -> None:
        """`gh pr list --jq` must not be passed extra CLI flags like --arg.

        `gh`'s --jq flag takes exactly one expression argument and does not
        forward additional jq options — `--jq --arg owner "$X" '...'` causes
        gh to treat "--arg" as the expression and reject the remaining
        tokens as unknown arguments, failing every invocation under
        `set -e` (Codex P2 finding on #566, reproduced directly). Constrained
        values must be bound via a separate `jq --arg` invocation piped from
        `gh pr list`'s JSON output instead.
        """
        self.assertNotIn("--jq --arg", self.workflow_text)

    def test_owner_authored_match_does_not_rely_on_fleet_session_artifacts(self) -> None:
        """The author-identity classification itself may not depend on
        `.fleet/*/sessions.json` being present on main — that file is only
        ever committed by manual or historical commits, never written by
        the automated fleet-dispatch-after-merge.yml pipeline (which never
        commits/pushes its ephemeral working-tree state). A filter that
        depends on it would silently no-op for the exact automation-
        generated PRs it must recognize (Codex finding on #566, round 3).

        Note: `sessions.json` is still legitimately read elsewhere in this
        workflow for conflict re-dispatch (looking up the original task
        prompt) — that is a separate concern from author classification.
        """
        self.assertNotIn(
            'jq -e --arg sid "$SESSION_ID"',
            self.workflow_text,
        )
        self.assertNotIn('select(.sessionId == $sid)] | length > 0', self.workflow_text)

    def test_manual_sweep_uses_anchored_footer_match(self) -> None:
        """The manual-sweep job must apply the same anchored-footer gate as
        the event-driven find-pr step — not a bare task-URL substring test,
        which Codex flagged as equally spoofable in the manual-sweep
        selector.
        """
        # Restrict the search to the manual-sweep job body.
        idx = self.workflow_text.index("manual-sweep:")
        manual_sweep_text = self.workflow_text[idx:]
        self.assertIn("PR created automatically by Jules for task", manual_sweep_text)
        self.assertIn("started by @", manual_sweep_text)
        self.assertNotIn('test("jules\\\\.google\\\\.com/task/")', manual_sweep_text)

    def test_anchored_footer_regex_rejects_spoofed_prose_accepts_real_footer(self) -> None:
        """Behavioral proof (Prove-It Pattern) that the anchored footer jq
        regex — run for real via `jq`, not merely asserted as a substring —
        correctly rejects every spoof variant Codex identified across
        rounds 2-4 while still matching the real Jules-generated footer.

        Extracts the exact jq test(...) expression from the find-pr step
        and evaluates it against representative PR bodies using the real
        `jq` binary, so this test would fail if the regex were ever
        accidentally weakened (unanchored, missing backreference, etc.).
        """
        match = re.search(
            r'test\(\s*\n\s*"((?:[^"\\]|\\.)*)" \+ \$owner_lc \+ "((?:[^"\\]|\\.)*)"',
            self.workflow_text,
        )
        self.assertIsNotNone(match, "could not locate the anchored footer regex in find-pr")
        pattern_prefix, pattern_suffix = match.group(1), match.group(2)

        def matches(body: str, owner: str = "wryenmeek") -> bool:
            jq_expr = (
                f'($owner_lc) as $owner_lc | '
                f'(. | test("{pattern_prefix}" + $owner_lc + "{pattern_suffix}"; "i"))'
            )
            result = subprocess.run(
                ["jq", "-r", "--arg", "owner_lc", owner, jq_expr],
                input=json.dumps(body),
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.strip() == "true"

        real_footer = (
            "Some description.\n\n---\n"
            "*PR created automatically by Jules for task "
            "[mock-session-id-0](https://jules.google.com/task/mock-session-id-0) "
            "started by @wryenmeek*"
        )
        self.assertTrue(matches(real_footer), "must match the real, well-formed Jules footer")

        bare_mention = "random PR mentions https://jules.google.com/task/nonexistent-999 in passing"
        self.assertFalse(matches(bare_mention), "must reject a bare task-URL mention (round 2 spoof)")

        embedded_in_prose = (
            "Discussing troubleshooting: quoting "
            "*PR created automatically by Jules for task "
            "[fake](https://jules.google.com/task/real) started by @wryenmeek* "
            "inline in prose."
        )
        self.assertFalse(
            matches(embedded_in_prose),
            "must reject the footer quoted inline within other prose, not on its own line (round 4 spoof)",
        )

        mismatched_session_ids = (
            "*PR created automatically by Jules for task "
            "[fake](https://jules.google.com/task/real) started by @wryenmeek*"
        )
        self.assertFalse(
            matches(mismatched_session_ids),
            "must reject when the link text and URL session IDs disagree (round 4 spoof)",
        )

        prefixed_text = (
            "prefix text *PR created automatically by Jules for task "
            "[z](https://jules.google.com/task/z) started by @wryenmeek*"
        )
        self.assertFalse(
            matches(prefixed_text),
            "must reject when the footer is not at the start of its own line (round 4 spoof)",
        )

    # ── Re-dispatch ordering ─────────────────────────────────────────────────

    def test_pr_close_happens_after_redispatch(self) -> None:
        """gh pr close must follow the redispatch CLI in every conflict step.

        redispatch-task.ts starts the new Jules session and records it in
        fleet-state (#823); if either fails, set -e exits before the close, so
        the original PR stays open and the task is never lost.
        """
        redispatch = "bun scripts/fleet/redispatch-task.ts"
        checked = 0
        for job_name in ("merge-on-ci-pass", "manual-sweep"):
            job = self.workflow["jobs"][job_name]
            for i, step in enumerate(job.get("steps", [])):
                run_val = step.get("run", "")
                if "gh pr close" not in run_val:
                    continue
                checked += 1
                self.assertIn(redispatch, run_val)
                self.assertGreater(
                    run_val.find("gh pr close"),
                    run_val.find(redispatch),
                    f"{job_name} step[{i}] ({step.get('name', '?')}): "
                    f"gh pr close must appear after the redispatch CLI",
                )
        self.assertEqual(checked, 2)


class TestFleetDispatchInjectionGuard(_AssertMixin):
    """Author-filter and injection-guard tests for fleet-dispatch.yml (Phase 2a).

    Phase 2a was simplified on 2026-06-20 to only queue the auto-merge of
    the Jules planning PR — the post-merge dispatch logic (clearing
    .pending_session, running fleet-dispatch.ts) moved to Phase 2b
    (fleet-dispatch-after-merge.yml). The injection-guard tests for that
    moved logic live in tests/kb/test_fleet_dispatch_after_merge.py.

    This class keeps the contracts that still apply to Phase 2a:
    the author filter (login equality only, no branch-prefix bypass).
    """

    def setup_method(self) -> None:
        self.assertTrue(DISPATCH_PATH.exists(), f"Missing: {DISPATCH_PATH}")
        self.workflow_text = DISPATCH_PATH.read_text(encoding="utf-8")
        self.workflow = yaml.safe_load(self.workflow_text)

    def test_author_filter_uses_login_equality_only(self) -> None:
        """Author filter must use exact login equality, not broad branch prefixes.

        Branch-prefix conditions (startsWith 'jules/', 'fleet/') allow any
        collaborator to trigger dispatch by naming their branch accordingly.
        Removed — user.login equality is sufficient and avoids the bypass.
        The downstream session-ID check in the "Check if this PR is the
        fleet planning PR" step is the authoritative gate.
        """
        self.assertNotIn("contains(github.event.pull_request.head.ref, 'jules')", self.workflow_text)
        self.assertNotIn("contains(github.event.pull_request.head.ref, 'fleet')", self.workflow_text)
        # Branch-prefix startsWith conditions removed (collaborator bypass risk)
        self.assertNotIn("startsWith(github.event.pull_request.head.ref, 'jules/')", self.workflow_text)
        self.assertNotIn("startsWith(github.event.pull_request.head.ref, 'fleet/')", self.workflow_text)
        # Must use exact login equality
        self.assertIn("'google-labs-jules'", self.workflow_text)

    def test_jules_memory_branch_explicitly_excluded(self) -> None:
        """Phase 2a's job-level if: must explicitly exclude jules-memory/*
        branches (the Jules persona PR learning loop's proposal prefix),
        as defense-in-depth alongside the downstream session-ID check
        (U6/R12). This is a narrowing exclusion, not a widening bypass —
        distinct from the banned startsWith('jules/'/'fleet/') patterns
        above, which allowed arbitrary collaborator branches IN.
        """
        dispatch_job = self.workflow["jobs"]["dispatch"]
        condition = str(dispatch_job.get("if", ""))
        self.assertIn("jules-memory/", condition)
        self.assertIn("startsWith", condition)

        check_step = next(
            step for step in dispatch_job["steps"] if step.get("id") == "check"
        )
        self.assertIn("jules-memory/", check_step.get("run", ""))

    def test_phase_2a_does_not_run_fleet_dispatch_ts(self) -> None:
        """Phase 2a must NOT call fleet-dispatch.ts directly.

        The Layer 4 fix split fleet-dispatch into Phase 2a (queue auto-merge)
        and Phase 2b (run fleet-dispatch.ts after merge lands on main). If a
        future change re-adds the dispatch step here, the race condition
        between the merge and CI-2 returns. Phase 2a must exit after queuing.
        """
        for block in _collect_run_blocks(self.workflow):
            self.assertNotIn(
                "bun fleet-dispatch.ts",
                block,
                "Phase 2a must not invoke fleet-dispatch.ts directly — "
                "that lives in Phase 2b (fleet-dispatch-after-merge.yml)",
            )

    def test_phase_2a_uses_auto_merge(self) -> None:
        """The merge command in Phase 2a must use --auto to wait for required checks.

        Without --auto, the merge fires synchronously and loses the race against
        branch-protection required checks (notably CI-2 diagnostics ~90s runtime).
        """
        self.assertIn(
            "gh pr merge",
            self.workflow_text,
            "Phase 2a must still attempt to merge the planning PR",
        )
        self.assertIn(
            "--auto",
            self.workflow_text,
            "Phase 2a's gh pr merge must use --auto to queue the merge "
            "until branch-protection required checks pass",
        )

    def test_phase_2a_creates_github_app_token_when_credentials_exist(self) -> None:
        """Issue #310 / ADR-036 / Issue #385: Phase 2a should mint a fleet-orchestrator App token.

        Updated post-#385: detect+mint were extracted into the
        `.github/actions/fleet-orchestrator-token` composite action. Phase 2a
        now invokes the composite via a single `uses:` step with `id: app-token`.
        """
        steps = self.workflow["jobs"]["dispatch"]["steps"]
        composite_invocation = next(
            (
                step
                for step in steps
                if step.get("uses") == "./.github/actions/fleet-orchestrator-token"
            ),
            None,
        )
        self.assertIsNotNone(
            composite_invocation,
            "Phase 2a must invoke the fleet-orchestrator-token composite action per #385",
        )
        self.assertEqual(
            composite_invocation.get("id"),
            "app-token",
            "composite invocation must have id: app-token so downstream "
            "`steps.app-token.outputs.*` references resolve",
        )
        self.assertEqual(
            composite_invocation.get("if"),
            "steps.check.outputs.is_fleet_pr == 'true'",
            "composite invocation must gate on is_fleet_pr (only minted when a "
            "Jules planning PR is being processed)",
        )
        self.assertEqual(
            composite_invocation.get("with", {}).get("app-id"),
            "${{ secrets.FLEET_APP_ID }}",
        )
        self.assertEqual(
            composite_invocation.get("with", {}).get("private-key"),
            "${{ secrets.FLEET_APP_PRIVATE_KEY }}",
        )
        # The SHA pin lives inside the composite action (single source of
        # truth). This test no longer asserts the pin here; the per-workflow
        # contract is now "use the composite", and the composite owns the pin.
        # See test_composite_action_pins_create_github_app_token_v3 in
        # tests/kb/test_fleet_dispatch_app_token_diagnostics.py.

    def test_phase_2a_auto_merge_prefers_app_token_with_github_token_fallback(self) -> None:
        """Issue #310: auto-merge should use App token output when present.

        Updated post-#385: APP_TOKEN_AVAILABLE now binds to the composite
        action's `available` output (`steps.app-token.outputs.available`),
        not the pre-#385 separate detect step (`steps.app-token-inputs.outputs.available`).
        """
        steps = self.workflow["jobs"]["dispatch"]["steps"]
        auto_merge_step = next(
            (step for step in steps if step.get("name") == "Queue auto-merge of planning PR"),
            None,
        )
        self.assertIsNotNone(auto_merge_step, "Phase 2a must keep the auto-merge step")
        env = auto_merge_step.get("env", {})
        self.assertEqual(
            env.get("GH_TOKEN"),
            "${{ steps.app-token.outputs.token || secrets.GITHUB_TOKEN }}",
            "Phase 2a must prefer the App token and only fall back to GITHUB_TOKEN",
        )
        self.assertEqual(
            env.get("APP_TOKEN_AVAILABLE"),
            "${{ steps.app-token.outputs.available }}",
        )
        run = auto_merge_step.get("run", "")
        self.assertIn("::warning", run)
        self.assertIn("Issue #310", run)
        self.assertIn("Layer 6", run)


class TestBunVersionPin(_AssertMixin):
    """Assert bun-version is pinned to a specific version (not 'latest') across
    all workflow files that install bun. Issue #130.

    'latest' was replaced with a pinned version in afb1035 — this test prevents
    silent regression to an unpinned version.
    """

    # fleet-dispatch.yml (Phase 2a) no longer installs bun — that moved to
    # fleet-dispatch-after-merge.yml (Phase 2b) as part of the Layer 4 fix.
    BUN_WORKFLOW_PATHS = [
        Path(".github/workflows/fleet-merge.yml"),
        Path(".github/workflows/fleet-dispatch-after-merge.yml"),
        Path(".github/workflows/copilot-setup-steps.yml"),
    ]

    def _load(self, path: Path) -> tuple[str, dict]:
        self.assertTrue(path.exists(), f"Missing: {path}")
        text = path.read_text(encoding="utf-8")
        return text, yaml.safe_load(text)

    def _bun_setup_steps(self, workflow: dict) -> list[dict]:
        """Collect all oven-sh/setup-bun steps from any job."""
        steps = []
        for job in workflow.get("jobs", {}).values():
            for step in job.get("steps", []):
                uses = step.get("uses", "")
                if "setup-bun" in uses:
                    steps.append(step)
        return steps

    def test_bun_version_pinned_not_latest_in_fleet_merge(self) -> None:
        """fleet-merge.yml must pin bun-version to a specific version, not 'latest'."""
        _, wf = self._load(Path(".github/workflows/fleet-merge.yml"))
        steps = self._bun_setup_steps(wf)
        self.assertTrue(steps, "fleet-merge.yml must have at least one setup-bun step")
        for step in steps:
            bun_ver = step.get("with", {}).get("bun-version", "")
            self.assertEqual(
                bun_ver,
                BUN_PINNED_VERSION,
                f"fleet-merge.yml: bun-version must be '{BUN_PINNED_VERSION}', got '{bun_ver}'",
            )

    def test_bun_version_pinned_not_latest_in_fleet_dispatch_after_merge(self) -> None:
        """fleet-dispatch-after-merge.yml must pin bun-version to a specific version, not 'latest'.

        Replaces the prior test against fleet-dispatch.yml — Phase 2a no longer
        installs bun, the bun install + fleet-dispatch.ts steps moved to Phase 2b
        (this workflow) as part of the Layer 4 fix.
        """
        _, wf = self._load(Path(".github/workflows/fleet-dispatch-after-merge.yml"))
        steps = self._bun_setup_steps(wf)
        self.assertTrue(
            steps,
            "fleet-dispatch-after-merge.yml must have at least one setup-bun step "
            "(it owns the bun install + fleet-dispatch.ts invocation post-merge)",
        )
        for step in steps:
            bun_ver = step.get("with", {}).get("bun-version", "")
            self.assertEqual(
                bun_ver,
                BUN_PINNED_VERSION,
                f"fleet-dispatch-after-merge.yml: bun-version must be '{BUN_PINNED_VERSION}', got '{bun_ver}'",
            )

    def test_bun_version_pinned_not_latest_in_copilot_setup(self) -> None:
        """copilot-setup-steps.yml must pin bun-version to a specific version, not 'latest'."""
        _, wf = self._load(COPILOT_SETUP_PATH)
        for step in self._bun_setup_steps(wf):
            bun_ver = step.get("with", {}).get("bun-version", "")
            self.assertEqual(
                bun_ver,
                BUN_PINNED_VERSION,
                f"copilot-setup-steps.yml: bun-version must be '{BUN_PINNED_VERSION}', got '{bun_ver}'",
            )


class TestCopilotSetupFleetValidation(_AssertMixin):
    """Assert copilot setup runs fleet Bun tests before build checks."""

    def test_copilot_setup_timeout_is_raised_above_ten_minutes(self) -> None:
        """timeout-minutes must stay above the 10m cap without ballooning indefinitely."""
        workflow = yaml.safe_load(COPILOT_SETUP_PATH.read_text(encoding="utf-8"))
        jobs = workflow.get("jobs", {})
        self.assertIn(
            "copilot-setup-steps",
            jobs,
            "copilot-setup-steps job must exist in copilot-setup-steps.yml",
        )
        timeout = jobs["copilot-setup-steps"].get("timeout-minutes")
        self.assertIsNotNone(timeout, "copilot-setup-steps must declare timeout-minutes")
        self.assertIsInstance(timeout, int, "timeout-minutes must be a bare integer")
        self.assertGreaterEqual(
            timeout,
            15,
            "copilot-setup-steps.yml timeout must be at least 15 minutes to avoid the 10-minute cap",
        )
        self.assertLessEqual(
            timeout,
            30,
            "copilot-setup-steps.yml timeout must stay bounded unless the workload changes",
        )

    def test_copilot_setup_runs_fleet_bun_tests(self) -> None:
        self.assertTrue(COPILOT_SETUP_PATH.exists(), f"Missing: {COPILOT_SETUP_PATH}")
        workflow = yaml.safe_load(COPILOT_SETUP_PATH.read_text(encoding="utf-8"))
        steps = workflow.get("jobs", {}).get("copilot-setup-steps", {}).get("steps", [])
        matching = [
            step
            for step in steps
            if step.get("working-directory") == "scripts/fleet"
            and "bun test --bail" in str(step.get("run", ""))
        ]
        self.assertTrue(
            matching,
            "copilot-setup-steps.yml must run 'bun test --bail' in scripts/fleet",
        )

    def test_copilot_setup_triggers_on_fleet_script_changes(self) -> None:
        self.assertTrue(COPILOT_SETUP_PATH.exists(), f"Missing: {COPILOT_SETUP_PATH}")
        workflow = yaml.safe_load(COPILOT_SETUP_PATH.read_text(encoding="utf-8"))
        on_block = workflow.get(True, workflow.get("on", {}))
        for event in ("push", "pull_request"):
            with self.subTest(event=event):
                paths = on_block.get(event, {}).get("paths", [])
                self.assertIn(
                    "scripts/fleet/**",
                    paths,
                    f"copilot-setup-steps.yml must trigger on scripts/fleet/** for {event}",
                )


class TestFleetMergePRBaseRecovery(_AssertMixin):
    """Assert PR_BASE recovery uses gh pr view (not a hardcoded fallback). Issue #131.

    Regressing to PR_BASE="main" or any hardcoded branch would silently break
    re-dispatch for PRs targeting non-main branches.
    """

    def setup_method(self) -> None:
        self.assertTrue(WORKFLOW_PATH.exists(), f"Missing: {WORKFLOW_PATH}")
        self.workflow = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))

    def _conflict_run_blocks(self) -> list[str]:
        """Return run: blocks from steps that contain both the redispatch CLI and gh pr close."""
        blocks = []
        for job in self.workflow.get("jobs", {}).values():
            for step in job.get("steps", []):
                run_val = step.get("run", "")
                if "bun scripts/fleet/redispatch-task.ts" in run_val and "gh pr close" in run_val:
                    blocks.append(run_val)
        return blocks

    def _merge_on_ci_pass_conflict_blocks(self) -> list[str]:
        """Return conflict run: blocks from the merge-on-ci-pass job only."""
        blocks = []
        job = self.workflow.get("jobs", {}).get("merge-on-ci-pass", {})
        for step in job.get("steps", []):
            run_val = step.get("run", "")
            if "bun scripts/fleet/redispatch-task.ts" in run_val and "gh pr close" in run_val:
                blocks.append(run_val)
        return blocks

    def test_pr_base_recovered_via_gh_pr_view(self) -> None:
        """PR_BASE must be recovered from gh pr view --json baseRefName in merge-on-ci-pass.

        The merge-on-ci-pass conflict path has no workflow input for base_branch,
        so it must recover the branch dynamically from the PR. Regressing to a
        hardcoded 'main' fallback would silently break re-dispatch for non-main PRs.
        The manual-sweep job legitimately uses INPUT_BASE_BRANCH from its input.
        """
        conflict_blocks = self._merge_on_ci_pass_conflict_blocks()
        self.assertTrue(
            conflict_blocks,
            "Expected at least one conflict-path step (containing the redispatch CLI and gh pr close) in merge-on-ci-pass",
        )
        for block in conflict_blocks:
            self.assertIn(
                "baseRefName",
                block,
                "merge-on-ci-pass conflict step must recover PR_BASE via gh pr view --json baseRefName",
            )
            self.assertIn(
                "gh pr view",
                block,
                "merge-on-ci-pass conflict step must use gh pr view to recover PR_BASE dynamically",
            )
