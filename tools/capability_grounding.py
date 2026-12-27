# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — capability grounding in the tracked tree
"""Ground every declared capability in tracked files without importing repository code.

A declared capability must point at real things: a tracked module under ``src``, public
names that the module defines and exports, schemas that the repository byte-hosts, tracked
test modules, a heading in ``VALIDATION.md`` and tracked source in its coverage scope.
"""

from __future__ import annotations

import ast
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path

from command_runner import ChildUnavailableError, run_child
from repository_policy import InventoryIssue, admit_root

MAX_GIT_BYTES = 1_048_576
MAX_SOURCE_BYTES = 1_048_576
_HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$")


def heading_slug(text: str) -> str:
    """Return the anchor that the default Markdown table of contents gives a heading.

    Parameters
    ----------
    text : str
        Plain heading text; backticks and asterisks are removed first.

    Returns
    -------
    str
        ASCII-folded, lowercased text without punctuation, with runs of spaces
        and hyphens joined by one hyphen.
    """
    value = text.replace("`", "").replace("*", "")
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^\w\s-]", "", value).strip().lower()
    return re.sub(r"[-\s]+", "-", value)


def tracked_files(root: Path) -> frozenset[str] | InventoryIssue:
    """Return the paths in the Git index, read without contacting any remote.

    Parameters
    ----------
    root : pathlib.Path
        An admitted repository root.

    Returns
    -------
    frozenset of str or InventoryIssue
        Tracked repository-relative paths, or an unavailability diagnosis.
    """
    try:
        returncode, raw = run_child(
            [
                "/usr/bin/git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "ls-files",
                "--cached",
                "-z",
            ],
            cwd=root,
            timeout=300,
        )
        text = raw.decode("utf-8", errors="strict")
    except (ChildUnavailableError, UnicodeError):
        return InventoryIssue("git", "git_query_unavailable", 3)
    if returncode != 0 or len(raw) > MAX_GIT_BYTES:
        return InventoryIssue("git", "git_query_unavailable", 3)
    return frozenset(text.split("\0")) - {""}


def _read(root: Path, name: str) -> str | None:
    path = root / name
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            data = stream.read(MAX_SOURCE_BYTES + 1)
        if len(data) > MAX_SOURCE_BYTES:
            return None
        return data.decode("utf-8")
    except (OSError, UnicodeError):
        return None


def module_interface(source: str) -> tuple[frozenset[str], tuple[str, ...] | None] | None:
    """Return a module's top-level definitions and its literal ``__all__``.

    Parameters
    ----------
    source : str
        Module source text; it is parsed, never executed.

    Returns
    -------
    tuple or None
        The names of top-level functions and classes, and ``__all__`` as a tuple
        of strings when it is one literal list or tuple of strings, else None.
        None overall when the source does not parse.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    definitions = frozenset(
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    )
    exported: tuple[str, ...] | None = None
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and [getattr(target, "id", None) for target in node.targets] == ["__all__"]
            and isinstance(node.value, ast.List | ast.Tuple)
            and all(
                isinstance(item, ast.Constant) and isinstance(item.value, str)
                for item in node.value.elts
            )
        ):
            exported = tuple(
                str(item.value) for item in node.value.elts if isinstance(item, ast.Constant)
            )
    return definitions, exported


def _schema_ids(root: Path, tracked: frozenset[str]) -> frozenset[str]:
    found: set[str] = set()
    for name in sorted(tracked):
        if name.startswith("schemas/") and name.endswith(".schema.json"):
            text = _read(root, name)
            try:
                value = json.loads(text) if text is not None else None
            except ValueError:
                value = None
            if isinstance(value, dict) and isinstance(value.get("$id"), str):
                found.add(value["$id"])
    return frozenset(found)


def _anchors(root: Path) -> frozenset[str]:
    text = _read(root, "VALIDATION.md") or ""
    fenced = False
    anchors: set[str] = set()
    for line in text.splitlines():
        if line.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        match = None if fenced else _HEADING.match(line)
        if match is not None:
            anchors.add(heading_slug(match.group(1)))
    return frozenset(anchors)


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(str(item) for item in value)
    return ()


def inspect_capability_grounding(
    root: Path, capabilities: Sequence[Mapping[str, object]]
) -> tuple[InventoryIssue, ...]:
    """Check each declared capability against the tracked repository tree.

    Parameters
    ----------
    root : pathlib.Path
        Caller-selected repository root.
    capabilities : sequence of mapping
        The source-selected capability entries.

    Returns
    -------
    tuple of InventoryIssue
        One diagnosis per unmet grounding rule, located at the capability.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (admitted,)
    if not capabilities:
        return ()
    tracked = tracked_files(admitted)
    if isinstance(tracked, InventoryIssue):
        return (tracked,)
    hosted = _schema_ids(admitted, tracked)
    anchors = _anchors(admitted)
    reasons: list[InventoryIssue] = []
    for entry in capabilities:
        where = f"capability:{entry.get('capability_id')}"
        module = str(entry.get("module", ""))
        path = "src/" + module.replace(".", "/") + ".py"
        source = _read(admitted, path) if path in tracked else None
        interface = module_interface(source) if source is not None else None
        declared = _strings(entry.get("public_entry_points"))
        if interface is None:
            reasons.append(InventoryIssue(where, "capability_module_untracked"))
        else:
            definitions, exported = interface
            if any(name not in definitions for name in declared):
                reasons.append(InventoryIssue(where, "capability_entry_point_undefined"))
            if exported is None or sorted(exported) != sorted(declared):
                reasons.append(InventoryIssue(where, "capability_exports_differ"))
        if any(item not in hosted for item in _strings(entry.get("schema_ids_qualified"))):
            reasons.append(InventoryIssue(where, "capability_schema_unhosted"))
        evidence = entry.get("evidence")
        evidence = evidence if isinstance(evidence, Mapping) else {}
        tests = _strings(evidence.get("test_modules"))
        if not tests or any(name not in tracked for name in tests):
            reasons.append(InventoryIssue(where, "capability_test_untracked"))
        if evidence.get("validation_anchor") not in anchors:
            reasons.append(InventoryIssue(where, "capability_anchor_missing"))
        scope = str(evidence.get("coverage_scope", ""))
        if not any(name.startswith(scope + "/") and name.endswith(".py") for name in tracked):
            reasons.append(InventoryIssue(where, "capability_scope_empty"))
    return tuple(reasons)
