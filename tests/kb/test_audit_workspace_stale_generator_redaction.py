"""Stderr redaction tests for audit-workspace stale_generator error messages."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.kb.harnesses import load_module

STALE_GENERATOR_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "skills"
    / "audit-knowledgebase-workspace"
    / "logic"
    / "stale_generator.py"
)


@pytest.fixture(scope="module")
def stale_generator():
    return load_module("audit_workspace_stale_generator_redaction", STALE_GENERATOR_PATH)


def _failed(stderr: str, returncode: int = 1) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["gh"], returncode, stdout="", stderr=stderr)


def test_command_error_message_redacts_token_in_stderr(stale_generator) -> None:
    token = "ghs_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
    message = stale_generator._command_error_message(
        "gh issue view", _failed(f"HTTP 401: Bad credentials (token={token})\nsecond line")
    )

    assert token not in message
    assert message.startswith("gh issue view failed: HTTP 401: Bad credentials")
    assert "second line" not in message


def test_command_error_message_falls_back_to_exit_code(stale_generator) -> None:
    message = stale_generator._command_error_message("rg", _failed("  \n", returncode=2))

    assert message == "rg failed: exit 2"


def test_command_error_message_handles_none_stderr(stale_generator) -> None:
    result = subprocess.CompletedProcess(["gh"], 3, stdout="", stderr=None)

    assert stale_generator._command_error_message("gh", result) == "gh failed: exit 3"
