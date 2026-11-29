"""Containment regressions through the public documentation helper APIs."""

from pathlib import Path
import sys

import pytest

from tests.kb.harnesses import REPO_ROOT, load_module


@pytest.fixture
def documentation_helpers(monkeypatch):
    logic = REPO_ROOT / ".github/skills/documentation-and-adrs/logic"
    repair = load_module("containment_repair", logic / "repair_markdown_structure.py")
    monkeypatch.setitem(sys.modules, "repair_markdown_structure", repair)
    batch = load_module("containment_batch", logic / "validate_doc_batch.py")
    return repair, batch


def test_repair_rejects_source_symlink_outside_repo(tmp_path, documentation_helpers):
    repair, _ = documentation_helpers
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    (root / "docs/guide.md").symlink_to(outside)

    result = repair.repair_markdown_structure("docs/guide.md", repo_root=root)

    assert not result.valid
    assert result.reason_code == "path_traversal"
    assert result.normalized_text is None
    assert outside.read_text(encoding="utf-8") == "# Outside\n"


@pytest.mark.parametrize("target", ["../../outside.md", "/../outside.md", "linked.md", "linked/page.md"])
def test_batch_rejects_link_target_outside_repo(tmp_path, documentation_helpers, target):
    _, batch = documentation_helpers
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\n", encoding="utf-8")
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    (outside_dir / "page.md").write_text("# Outside\n", encoding="utf-8")
    if target == "linked.md":
        (root / "docs/linked.md").symlink_to(outside)
    elif target == "linked/page.md":
        (root / "docs/linked").symlink_to(outside_dir, target_is_directory=True)
    (root / "docs/guide.md").write_text(f"# Guide\n\n[Link]({target})\n", encoding="utf-8")

    result = batch.validate_doc_batch(("docs/guide.md",), repo_root=root)

    assert not result.valid
    assert result.reason_code == "batch_invalid"
    assert result.results[0].reason_code == "path_traversal"


def test_repair_rejects_source_ancestor_symlink_outside_repo(tmp_path, documentation_helpers):
    repair, _ = documentation_helpers
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "guide.md").write_text("# Outside\n", encoding="utf-8")
    (root / "docs").symlink_to(outside, target_is_directory=True)

    result = repair.repair_markdown_structure("docs/guide.md", repo_root=root)

    assert not result.valid
    assert result.reason_code == "path_traversal"
    assert result.normalized_text is None


def test_repair_rejects_alias_to_disallowed_repo_surface(tmp_path, documentation_helpers):
    repair, _ = documentation_helpers
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "raw/processed").mkdir(parents=True)
    disallowed = root / "raw/processed/source.md"
    disallowed.write_text("# Source\n", encoding="utf-8")
    (root / "docs/guide.md").symlink_to(disallowed)

    result = repair.repair_markdown_structure("docs/guide.md", repo_root=root)

    assert not result.valid
    assert result.reason_code == "path_not_allowlisted"
    assert result.normalized_text is None


def test_repair_accepts_alias_within_allowed_surface(tmp_path, documentation_helpers):
    repair, _ = documentation_helpers
    (tmp_path / "docs").mkdir()
    real = tmp_path / "docs/real.md"
    real.write_text("# Real\n", encoding="utf-8")
    (tmp_path / "docs/alias.md").symlink_to(real)

    result = repair.repair_markdown_structure("docs/alias.md", repo_root=tmp_path)

    assert result.valid
    assert result.path == "docs/alias.md"
    assert result.normalized_text == "# Real\n"
    assert not result.changed


@pytest.mark.parametrize("root_kind", ["canonical", "relative", "parent-components", "symlink"])
def test_batch_preserves_valid_relative_links_and_root_spellings(
    tmp_path, documentation_helpers, monkeypatch, root_kind
):
    _, batch = documentation_helpers
    root = tmp_path / "repo"
    (root / "docs/nested").mkdir(parents=True)
    (root / "docs/target.md").write_text("# Target\n", encoding="utf-8")
    original = "# Guide\n\n[Parent](../target.md)\n[Root](/docs/target.md)\n[Implicit](../target)\n"
    guide = root / "docs/nested/guide.md"
    guide.write_text(original, encoding="utf-8")
    if root_kind == "relative":
        monkeypatch.chdir(tmp_path)
        supplied_root = Path("repo")
    elif root_kind == "parent-components":
        supplied_root = root / "docs/.."
    elif root_kind == "symlink":
        supplied_root = tmp_path / "alias"
        supplied_root.symlink_to(root, target_is_directory=True)
    else:
        supplied_root = root

    result = batch.validate_doc_batch(("docs/nested/guide.md",), repo_root=supplied_root)

    assert result.valid
    assert result.results[0].reason_code == "ok"
    assert guide.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("target", ["target.md", "missing.md", "loop.md"])
def test_batch_handles_local_symlink_targets_without_escaping(tmp_path, documentation_helpers, target):
    _, batch = documentation_helpers
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/target.md").write_text("# Target\n", encoding="utf-8")
    (tmp_path / "docs/loop.md").symlink_to("loop.md")
    (tmp_path / "docs/alias.md").symlink_to(target)
    (tmp_path / "docs/guide.md").write_text("# Guide\n\n[Alias](alias.md)\n", encoding="utf-8")

    result = batch.validate_doc_batch(("docs/guide.md",), repo_root=tmp_path)

    assert result.valid == (target == "target.md")
    expected = {
        "target.md": {"ok"},
        "missing.md": {"missing_link"},
        # Path.resolve(strict=False) may preserve or reject loops by Python version.
        "loop.md": {"invalid_path", "missing_link"},
    }
    assert result.results[0].reason_code in expected[target]


@pytest.mark.parametrize("target", ["missing.md", "loop.md"])
def test_repair_fails_closed_on_unresolvable_source(tmp_path, documentation_helpers, target):
    repair, _ = documentation_helpers
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/loop.md").symlink_to("loop.md")
    (tmp_path / "docs/guide.md").symlink_to(target)

    result = repair.repair_markdown_structure("docs/guide.md", repo_root=tmp_path)

    assert not result.valid
    assert result.reason_code == "invalid_path"
    assert result.normalized_text is None


@pytest.mark.parametrize("root_kind", ["missing", "file", "symlink-loop"])
def test_batch_fails_closed_on_invalid_root(tmp_path, documentation_helpers, root_kind):
    _, batch = documentation_helpers
    root = tmp_path / "repo"
    if root_kind == "file":
        root.write_text("not a directory", encoding="utf-8")
    elif root_kind == "symlink-loop":
        root.symlink_to("repo", target_is_directory=True)

    result = batch.validate_doc_batch(("docs/guide.md",), repo_root=root)

    assert not result.valid
    assert result.reason_code == "batch_invalid"
    assert result.results[0].reason_code == "invalid_path"
