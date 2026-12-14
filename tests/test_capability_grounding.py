# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — capability grounding behaviour
"""Ground the actual capability, and refuse each ungrounded declaration in a real Git tree."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from capability_grounding import (
    MAX_SOURCE_BYTES,
    heading_slug,
    inspect_capability_grounding,
    module_interface,
)
from check_repository_metadata import CAPABILITIES

ROOT = Path(__file__).resolve().parents[1]
MODULE = '''"""A module."""

__all__ = ["Alpha", "beta"]


class Alpha:
    """A class."""


def beta() -> None:
    """A function."""
'''
ENTRY: dict[str, Any] = {
    "capability_id": "example",
    "module": "pkg.mod",
    "public_entry_points": ["Alpha", "beta"],
    "schema_ids_qualified": ["pkg.example.v1"],
    "evidence": {
        "validation_anchor": "example-capability",
        "test_modules": ["tests/test_mod.py"],
        "coverage_scope": "src/pkg",
    },
    "maturity": "computational_prototype",
}


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(
        ["/usr/bin/git", *arguments], cwd=root, check=True, capture_output=True, timeout=30
    )


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Create a small real Git tree whose capability is grounded."""
    files = {
        "src/pkg/__init__.py": '"""Package."""\n',
        "src/pkg/mod.py": MODULE,
        "tests/test_mod.py": '"""Tests."""\n',
        "schemas/pkg.example.v1.schema.json": json.dumps({"$id": "pkg.example.v1"}),
        "schemas/broken.schema.json": "{",
        "schemas/plain.schema.json": json.dumps({"type": "object"}),
        "VALIDATION.md": "# Validation\n\n```text\n# Not a heading\n```\n\n## Example `capability` ##\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    return tmp_path


def test_actual_capability_is_grounded() -> None:
    """Ground every selected capability of this repository in its tracked tree."""
    assert CAPABILITIES
    assert inspect_capability_grounding(ROOT, CAPABILITIES) == ()


def test_grounded_fixture_and_empty_inventory(tree: Path) -> None:
    """Accept a grounded fixture and treat an empty inventory as nothing to ground."""
    assert inspect_capability_grounding(tree, [ENTRY]) == ()
    assert inspect_capability_grounding(tree, []) == ()


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("Units-and-windows catalogue", "units-and-windows-catalogue"),
        ("Example `capability`", "example-capability"),
        ("Ünïcode *heading*", "unicode-heading"),
        ("Spaces  and -- dashes!", "spaces-and-dashes"),
    ],
)
def test_heading_slug(text: str, slug: str) -> None:
    """Derive anchors as the default Markdown table of contents does."""
    assert heading_slug(text) == slug


def test_module_interface() -> None:
    """Read definitions and a literal __all__ without executing the module."""
    assert module_interface(MODULE) == (frozenset({"Alpha", "beta"}), ("Alpha", "beta"))
    assert module_interface("__all__ = ('a',)\ndef a(): pass\n") == (frozenset({"a"}), ("a",))
    assert module_interface("__all__ = names()\n") == (frozenset(), None)
    assert module_interface("__all__ = [1]\n") == (frozenset(), None)
    assert module_interface("x, __all__ = 1, []\n") == (frozenset(), None)
    assert module_interface("def broken(:\n") is None


def _mutated(change: Any) -> list[dict[str, Any]]:
    entry = copy.deepcopy(ENTRY)
    change(entry)
    return [entry]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda e: e.update(module="pkg.absent"), "capability_module_untracked"),
        (
            lambda e: e.update(public_entry_points=["Alpha", "beta", "gamma"]),
            "capability_entry_point_undefined",
        ),
        (lambda e: e.update(public_entry_points=["Alpha"]), "capability_exports_differ"),
        (lambda e: e.update(schema_ids_qualified=["pkg.other.v1"]), "capability_schema_unhosted"),
        (
            lambda e: e["evidence"].update(test_modules=["tests/test_absent.py"]),
            "capability_test_untracked",
        ),
        (lambda e: e["evidence"].update(test_modules=[]), "capability_test_untracked"),
        (lambda e: e.update(evidence="none"), "capability_test_untracked"),
        (
            lambda e: e["evidence"].update(validation_anchor="not-a-heading"),
            "capability_anchor_missing",
        ),
        (lambda e: e["evidence"].update(coverage_scope="src/other"), "capability_scope_empty"),
    ],
)
def test_ungrounded_declarations_refuse(tree: Path, change: Any, code: str) -> None:
    """Refuse each declaration that points at nothing real."""
    codes = {issue.code for issue in inspect_capability_grounding(tree, _mutated(change))}
    assert code in codes
    assert all(
        issue.path == "capability:example"
        for issue in inspect_capability_grounding(tree, _mutated(change))
    )


def test_untracked_linked_and_oversize_modules_refuse(tree: Path) -> None:
    """Refuse an untracked module, a linked module and a module beyond the size bound."""
    (tree / "src/pkg/untracked.py").write_text(MODULE, encoding="utf-8")
    untracked = _mutated(lambda e: e.update(module="pkg.untracked"))
    assert "capability_module_untracked" in {
        x.code for x in inspect_capability_grounding(tree, untracked)
    }
    (tree / "src/pkg/mod.py").unlink()
    (tree / "src/pkg/mod.py").symlink_to(tree / "src/pkg/untracked.py")
    assert "capability_module_untracked" in {
        x.code for x in inspect_capability_grounding(tree, [ENTRY])
    }
    (tree / "src/pkg/mod.py").unlink()
    (tree / "src/pkg/mod.py").write_text("#" * (MAX_SOURCE_BYTES + 1), encoding="utf-8")
    assert "capability_module_untracked" in {
        x.code for x in inspect_capability_grounding(tree, [ENTRY])
    }
    (tree / "src/pkg/mod.py").write_bytes(b"\xff")
    assert "capability_module_untracked" in {
        x.code for x in inspect_capability_grounding(tree, [ENTRY])
    }


def test_missing_validation_document_has_no_anchors(tree: Path) -> None:
    """Treat a missing Validation document as having no anchors."""
    (tree / "VALIDATION.md").unlink()
    assert {x.code for x in inspect_capability_grounding(tree, [ENTRY])} == {
        "capability_anchor_missing"
    }


def test_invalid_and_linked_roots(tmp_path: Path) -> None:
    """Refuse an invalid root name and a linked root."""
    assert [x.code for x in inspect_capability_grounding(Path("bad\0root"), [ENTRY])] == [
        "invalid_root"
    ]
    link = tmp_path / "link"
    link.symlink_to(tmp_path)
    assert [x.code for x in inspect_capability_grounding(link, [ENTRY])] == ["root_link_refused"]


@pytest.mark.parametrize("outcome", ["unavailable", "failed", "oversize", "undecodable"])
def test_git_index_unavailable(tree: Path, monkeypatch: pytest.MonkeyPatch, outcome: str) -> None:
    """Report an unavailable index when Git cannot start, fails or answers out of bounds."""
    import capability_grounding
    from command_runner import ChildUnavailableError

    def child(*_: object, **__: object) -> tuple[int, bytes]:
        if outcome == "unavailable":
            raise ChildUnavailableError("FileNotFoundError")
        if outcome == "failed":
            return 128, b""
        if outcome == "oversize":
            return 0, b"x" * (capability_grounding.MAX_GIT_BYTES + 1)
        return 0, b"\xff"

    monkeypatch.setattr(capability_grounding, "run_child", child)
    assert [x.code for x in inspect_capability_grounding(tree, [ENTRY])] == [
        "git_query_unavailable"
    ]
