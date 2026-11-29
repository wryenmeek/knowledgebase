"""Repo-wide Bun install contract for workflows and composite actions (#817).

Every ``bun install`` in ``.github/workflows/*.{yml,yaml}`` and
``.github/actions/*/action.{yml,yaml}`` must pass ``--frozen-lockfile`` on the
same command so CI installs exactly what ``scripts/fleet/bun.lock`` records;
lockfile-mutating ``bun add``/``bun update`` are forbidden. Every
``oven-sh/setup-bun`` step must read the Bun version from one source: the
``packageManager`` field in ``scripts/fleet/package.json`` via
``bun-version-file``.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest
import yaml


WORKFLOWS_DIR = Path(".github/workflows")
ACTIONS_DIR = Path(".github/actions")
FLEET_PACKAGE_JSON = Path("scripts/fleet/package.json")
FLEET_LOCKFILE = Path("scripts/fleet/bun.lock")
BUN_VERSION_FILE = FLEET_PACKAGE_JSON.as_posix()

_INSTALL_SUBCOMMANDS = frozenset({"install", "i"})
_MUTATING_SUBCOMMANDS = frozenset({"add", "a", "update"})
_COMMAND_SEPARATOR = re.compile(r"&&|\|\||[;|&\n]")
_EXACT_PACKAGE_MANAGER = re.compile(r"^bun@\d+\.\d+\.\d+$")


def _bun_commands(run: str) -> list[tuple[str | None, list[str]]]:
    """Return ``(subcommand, tokens)`` for each simple shell command starting with ``bun``."""
    commands = []
    lines = [line.split("#", 1)[0] for line in run.replace("\\\n", " ").splitlines()]
    for segment in _COMMAND_SEPARATOR.split("\n".join(lines)):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        if not tokens or tokens[0] != "bun":
            continue
        subcommand = None
        args = iter(tokens[1:])
        for token in args:
            if token == "--cwd":
                next(args, None)
            elif not token.startswith("-"):
                subcommand = token
                break
        commands.append((subcommand, tokens))
    return commands


def _bun_install_offenders(run: str) -> list[str]:
    """Return bun commands that install without ``--frozen-lockfile`` or mutate the lockfile."""
    offenders = []
    for subcommand, tokens in _bun_commands(run):
        command = " ".join(tokens)
        if subcommand in _INSTALL_SUBCOMMANDS and "--frozen-lockfile" not in tokens:
            offenders.append(command)
        elif subcommand in _MUTATING_SUBCOMMANDS:
            offenders.append(command)
    return offenders


def _yaml_files(workflows_dir: Path = WORKFLOWS_DIR, actions_dir: Path = ACTIONS_DIR) -> list[Path]:
    return sorted(
        [*workflows_dir.glob("*.yml"), *workflows_dir.glob("*.yaml")]
        + [*actions_dir.glob("*/action.yml"), *actions_dir.glob("*/action.yaml")]
    )


def _is_action(path: Path) -> bool:
    return path.name in {"action.yml", "action.yaml"}


def _step_lists(path: Path) -> list[list[dict]]:
    document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if _is_action(path):
        return [(document.get("runs") or {}).get("steps") or []]
    return [job.get("steps") or [] for job in (document.get("jobs") or {}).values()]


def _scan_offenders(workflows_dir: Path = WORKFLOWS_DIR, actions_dir: Path = ACTIONS_DIR) -> list[str]:
    return [
        f"{path}: {command}"
        for path in _yaml_files(workflows_dir, actions_dir)
        for steps in _step_lists(path)
        for step in steps
        for command in _bun_install_offenders(str(step.get("run", "")))
    ]


def _is_setup_bun(step: dict) -> bool:
    return str(step.get("uses", "")).startswith("oven-sh/setup-bun@")


def _runs_bun(step: dict) -> bool:
    return bool(_bun_commands(str(step.get("run", ""))))


def _bun_workflows() -> list[Path]:
    return [
        path
        for path in _yaml_files(actions_dir=Path("/nonexistent"))
        if any(_runs_bun(step) for steps in _step_lists(path) for step in steps)
    ]


@pytest.mark.parametrize(
    "run",
    [
        "bun install",
        "cd scripts/fleet && bun install",
        "bun i",
        "bun install --production",
        "bun --cwd scripts/fleet install",
        "bun install && echo --frozen-lockfile",
        "bun install; bun test --frozen-lockfile",
        "bun install \\\n  --production",
        "bun install  # --frozen-lockfile in a comment does not count",
        "bun add octokit",
        "bun a octokit",
        "bun update",
        "bun update --frozen-lockfile",
    ],
)
def test_detector_flags_unfrozen_or_mutating_commands(run: str) -> None:
    assert _bun_install_offenders(run)


@pytest.mark.parametrize(
    "run",
    [
        "bun install --frozen-lockfile",
        "bun install --frozen-lockfile --production",
        "bun install \\\n  --frozen-lockfile",
        "bun --cwd scripts/fleet install --frozen-lockfile",
        "cd scripts/fleet && bun install --frozen-lockfile && bun test",
        "bun test",
        "bun run fleet-plan.ts",
        "echo 'run bun install later'",
        "bunx tsc --noEmit",
    ],
)
def test_detector_accepts_frozen_or_unrelated_commands(run: str) -> None:
    assert not _bun_install_offenders(run)


@pytest.mark.parametrize("filename", ["action.yml", "action.yaml"])
def test_scan_flags_composite_action_install(tmp_path: Path, filename: str) -> None:
    workflows_dir = tmp_path / "workflows"
    workflows_dir.mkdir()
    action_dir = tmp_path / "actions" / "fake"
    action_dir.mkdir(parents=True)
    (action_dir / filename).write_text(
        "name: fake\nruns:\n  using: composite\n  steps:\n"
        "    - shell: bash\n      run: bun install\n"
        "    - shell: bash\n      run: bun install --frozen-lockfile\n",
        encoding="utf-8",
    )
    offenders = _scan_offenders(workflows_dir, tmp_path / "actions")
    assert offenders == [f"{action_dir / filename}: bun install"]


def test_scan_includes_yaml_extension_workflows(tmp_path: Path) -> None:
    workflows_dir = tmp_path / "workflows"
    workflows_dir.mkdir()
    (workflows_dir / "x.yaml").write_text(
        "jobs:\n  a:\n    steps:\n      - run: bun add left-pad\n", encoding="utf-8"
    )
    assert _scan_offenders(workflows_dir, tmp_path / "actions") == [
        f"{workflows_dir / 'x.yaml'}: bun add left-pad"
    ]


def test_every_bun_install_uses_frozen_lockfile() -> None:
    assert _bun_workflows(), "expected at least one workflow running bun; scan found none"
    offenders = _scan_offenders()
    assert not offenders, (
        "bun install must use --frozen-lockfile; bun add/update are forbidden:\n"
        + "\n".join(offenders)
    )


def test_every_setup_bun_reads_single_version_source() -> None:
    setup_steps = [
        (path, step)
        for path in _yaml_files()
        for steps in _step_lists(path)
        for step in steps
        if _is_setup_bun(step)
    ]
    assert setup_steps, "expected at least one oven-sh/setup-bun step; scan found none"
    for path, step in setup_steps:
        with_block = step.get("with") or {}
        assert "bun-version" not in with_block, (
            f"{path}: setup-bun must not set bun-version; use bun-version-file"
        )
        assert with_block.get("bun-version-file") == BUN_VERSION_FILE, (
            f"{path}: setup-bun must set bun-version-file: {BUN_VERSION_FILE}"
        )


@pytest.mark.parametrize("workflow", _bun_workflows(), ids=lambda path: path.name)
def test_workflow_running_bun_sets_up_bun_from_version_file(workflow: Path) -> None:
    """Each job that runs bun must first check out, then setup-bun via bun-version-file."""
    for steps in _step_lists(workflow):
        bun_indexes = [i for i, step in enumerate(steps) if _runs_bun(step)]
        if not bun_indexes:
            continue
        prior = steps[: bun_indexes[0]]
        setup = [i for i, step in enumerate(prior) if _is_setup_bun(step)]
        assert setup, f"{workflow}: job runs bun without a preceding setup-bun step"
        assert (prior[setup[0]].get("with") or {}).get("bun-version-file") == BUN_VERSION_FILE
        assert any(
            str(step.get("uses", "")).startswith("actions/checkout@") for step in prior[: setup[0]]
        ), f"{workflow}: setup-bun reads bun-version-file, so actions/checkout must come first"


def test_package_manager_pins_exact_bun_version_with_lockfile() -> None:
    package = json.loads(FLEET_PACKAGE_JSON.read_text(encoding="utf-8"))
    assert _EXACT_PACKAGE_MANAGER.match(package.get("packageManager", "")), (
        "scripts/fleet/package.json packageManager must pin an exact bun@X.Y.Z"
    )
    assert FLEET_LOCKFILE.is_file(), "--frozen-lockfile requires scripts/fleet/bun.lock"
