"""Tests for ``ingest_render.resolve_ingest_git_sha`` subprocess fallback (#801)."""

from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from scripts.kb import ingest_render


def test_resolve_ingest_git_sha_falls_back_to_placeholder_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GITHUB_SHA", raising=False)

    def _timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired(cmd=["git", "rev-parse", "HEAD"], timeout=15)

    monkeypatch.setattr(ingest_render.subprocess, "run", _timeout)

    sha, kind = ingest_render.resolve_ingest_git_sha(Path("/repo"))

    assert sha == ingest_render.PROVISIONAL_GIT_SHA
    assert kind == "placeholder"
