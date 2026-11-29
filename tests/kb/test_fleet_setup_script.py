"""Guards scripts/fleet/setup.sh against reintroducing a Bun-loadable .env (#815)."""

from __future__ import annotations

import re
from pathlib import Path

SETUP_SH = Path(__file__).resolve().parents[2] / "scripts" / "fleet" / "setup.sh"


def _code_lines() -> list[str]:
    lines = SETUP_SH.read_text(encoding="utf-8").splitlines()
    return [line for line in lines if not line.lstrip().startswith("#")]


def test_setup_does_not_create_env_file() -> None:
    code = "\n".join(_code_lines())
    assert not re.search(r"\bcp\b[^\n]*\.env\b", code)
    assert not re.search(r">>?\s*\S*\.env\b", code)
    assert "ENV_FILE=" not in code


def test_setup_uses_frozen_lockfile() -> None:
    installs = [line for line in _code_lines() if re.search(r"\bbun install\b", line)]
    assert installs
    assert all("--frozen-lockfile" in line for line in installs)
