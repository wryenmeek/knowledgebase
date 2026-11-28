"""Repo-wide Bun install contract for workflows and composite actions (#817).

Every ``bun install`` in ``.github/workflows/*.yml`` and
``.github/actions/*/action.yml`` must pass ``--frozen-lockfile`` so CI installs
exactly what ``scripts/fleet/bun.lock`` records. Every ``oven-sh/setup-bun``
step must read the Bun version from one source: the ``packageManager`` field
in ``scripts/fleet/package.json`` via ``bun-version-file``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml


WORKFLOWS_DIR = Path(".github/workflows")
ACTIONS_DIR = Path(".github/actions")
FLEET_PACKAGE_JSON = Path("scripts/fleet/package.json")
FLEET_LOCKFILE = Path("scripts/fleet/bun.lock")
BUN_VERSION_FILE = FLEET_PACKAGE_JSON.as_posix()

_BUN_INSTALL_PATTERN = re.compile(r"(?<![\w-])bun\s+(?:install|i)(?![\w-])")
_EXACT_PACKAGE_MANAGER = re.compile(r"^bun@\d+\.\d+\.\d+$")


def _unfrozen_bun_installs(run: str) -> list[str]:
    """Return command lines that run ``bun install`` without ``--frozen-lockfile``."""
    offenders = []
    for line in run.splitlines():
        command = line.split("#", 1)[0]
        if _BUN_INSTALL_PATTERN.search(command) and "--frozen-lockfile" not in command:
            offenders.append(line.strip())
    return offenders


def _yaml_files() -> list[Path]:
    return sorted(WORKFLOWS_DIR.glob("*.yml")) + sorted(ACTIONS_DIR.glob("*/action.yml"))


def _step_lists(path: Path) -> list[list[dict]]:
    document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if path.name == "action.yml":
        return [document.get("runs", {}).get("steps", []) or []]
    return [job.get("steps", []) or [] for job in (document.get("jobs") or {}).values()]


def _all_steps() -> list[tuple[Path, int, list[dict]]]:
    return [
        (path, index, steps)
        for path in _yaml_files()
        for steps in _step_lists(path)
        for index in range(len(steps))
    ]


def _is_setup_bun(step: dict) -> bool:
    return str(step.get("uses", "")).startswith("oven-sh/setup-bun@")


@pytest.mark.parametrize(
    "run",
    [
        "bun install",
        "cd scripts/fleet && bun install",
        "bun i",
        "bun install --production",
        "set -e\nbun install  # --frozen-lockfile in a comment does not count",
    ],
)
def test_detector_flags_unfrozen_install(run: str) -> None:
    assert _unfrozen_bun_installs(run)


@pytest.mark.parametrize(
    "run",
    [
        "bun install --frozen-lockfile",
        "bun install --frozen-lockfile --production",
        "bun test",
        "bun run fleet-plan.ts",
        "echo 'run bunx tsc'",
    ],
)
def test_detector_accepts_frozen_or_unrelated_commands(run: str) -> None:
    assert not _unfrozen_bun_installs(run)


def test_every_bun_install_uses_frozen_lockfile() -> None:
    install_steps = 0
    offenders = []
    for path, index, steps in _all_steps():
        run = str(steps[index].get("run", ""))
        if _BUN_INSTALL_PATTERN.search(run):
            install_steps += 1
        offenders.extend(f"{path}: {line}" for line in _unfrozen_bun_installs(run))
    assert install_steps, "expected at least one bun install step; scan found none"
    assert not offenders, "bun install must use --frozen-lockfile:\n" + "\n".join(offenders)


def test_every_setup_bun_reads_single_version_source() -> None:
    setup_steps = [(path, steps[i]) for path, i, steps in _all_steps() if _is_setup_bun(steps[i])]
    assert setup_steps, "expected at least one oven-sh/setup-bun step; scan found none"
    for path, step in setup_steps:
        with_block = step.get("with") or {}
        assert "bun-version" not in with_block, (
            f"{path}: setup-bun must not set bun-version; use bun-version-file"
        )
        assert with_block.get("bun-version-file") == BUN_VERSION_FILE, (
            f"{path}: setup-bun must set bun-version-file: {BUN_VERSION_FILE}"
        )


def test_setup_bun_runs_after_checkout_in_workflows() -> None:
    """bun-version-file is read from the workspace, so checkout must come first."""
    for path, index, steps in _all_steps():
        if path.name == "action.yml" or not _is_setup_bun(steps[index]):
            continue
        assert any(
            str(step.get("uses", "")).startswith("actions/checkout@") for step in steps[:index]
        ), f"{path}: setup-bun step must follow actions/checkout in the same job"


def test_package_manager_pins_exact_bun_version_with_lockfile() -> None:
    package = json.loads(FLEET_PACKAGE_JSON.read_text(encoding="utf-8"))
    assert _EXACT_PACKAGE_MANAGER.match(package.get("packageManager", "")), (
        "scripts/fleet/package.json packageManager must pin an exact bun@X.Y.Z"
    )
    assert FLEET_LOCKFILE.is_file(), "--frozen-lockfile requires scripts/fleet/bun.lock"
