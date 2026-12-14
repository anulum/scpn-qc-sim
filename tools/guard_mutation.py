# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — guard mutation
"""Weaken every decision guard of the package and require a test to notice.

A decision guard is an ``if`` statement whose body leaves the normal path with ``raise``,
``return``, ``break`` or ``continue``. Each guard yields mutants: the guard removed, each
comparison flipped at its boundary (``<``/``<=``, ``>``/``>=``, ``==``/``!=``,
``in``/``not in``), each ``and``/``or`` swapped and each integer literal of a comparison
moved by one. Every mutant runs the module's declared tests in its own copy of the
tracked tree outside the checkout; the checkout itself is never written.

The outcome is fail-closed. Only a test failure kills a mutant. A surviving mutant, and
any error, timeout or collection problem, fails the gate, and so does a run with no
mutants or with guards that differ from the hand-written expectations. A mutant counts as
equivalent only through a reviewed allowlist entry.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO, cast

from capability_grounding import tracked_files
from command_runner import ChildUnavailableError, run_child
from repository_policy import InventoryIssue, admit_root
from repro_build import export_index
from wheel_boundary import BoundaryIssue, outside_temporary

GATE = "guard_mutation"
EXPECTATIONS = "tools/guard_mutation_expectations.json"
EQUIVALENTS = "tools/guard_mutation_equivalents.json"
PYTHON = ".venv/bin/python"
MUTANT_TIMEOUT = 300
_EXITS = {ast.Raise: "raise", ast.Return: "return", ast.Break: "break", ast.Continue: "continue"}
_SWAPS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
}


@dataclass(frozen=True)
class Guard:
    """One decision guard: its enclosing function, exit kind, ordinal and line."""

    function: str
    kind: str
    ordinal: int
    line: int


@dataclass(frozen=True)
class Mutant:
    """One weakened guard and the module source that carries it."""

    mutant_id: str
    path: str
    line: int
    operator: str
    source: str


def _guard_kind(node: ast.If) -> str | None:
    for statement in node.body:
        for exit_type, kind in _EXITS.items():
            if isinstance(statement, exit_type):
                return kind
    return None


def _walk_guards(tree: ast.Module) -> Iterator[tuple[str, ast.If]]:
    stack: list[tuple[str, ast.AST]] = [("<module>", tree)]
    while stack:
        scope, node = stack.pop()
        children = list(ast.iter_child_nodes(node))
        if isinstance(node, ast.If) and _guard_kind(node) is not None:
            yield scope, node
        for child in reversed(children):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = child.name if scope == "<module>" else f"{scope}.{child.name}"
                stack.append((inner, child))
            else:
                stack.append((scope, child))


def enumerate_guards(source: str) -> list[Guard]:
    """Return every decision guard of a module in source order.

    Parameters
    ----------
    source : str
        Module source; it is parsed, never executed.

    Returns
    -------
    list of Guard
        One entry per guard, numbered per enclosing function.
    """
    ordinals: Counter[str] = Counter()
    guards: list[Guard] = []
    for scope, node in _walk_guards(ast.parse(source)):
        kind = _guard_kind(node)
        guards.append(Guard(scope, str(kind), ordinals[scope], node.lineno))
        ordinals[scope] += 1
    return guards


def _operators(guard: ast.If) -> list[str]:
    operators = ["remove"]
    compares = [node for node in ast.walk(guard.test) if isinstance(node, ast.Compare)]
    for index, compare in enumerate(compares):
        for position, operator in enumerate(compare.ops):
            replacement = _SWAPS.get(type(operator))
            if replacement is not None:
                operators.append(
                    f"compare{index}.{position}:{type(operator).__name__}->{replacement.__name__}"
                )
        literals = [
            node
            for node in ast.walk(compare)
            if isinstance(node, ast.Constant) and type(node.value) is int
        ]
        for position in range(len(literals)):
            operators.extend((f"literal{index}.{position}:+1", f"literal{index}.{position}:-1"))
    bools = [node for node in ast.walk(guard.test) if isinstance(node, ast.BoolOp)]
    for index, operation in enumerate(bools):
        target = "Or" if isinstance(operation.op, ast.And) else "And"
        operators.append(f"boolop{index}:{type(operation.op).__name__}->{target}")
    return operators


def _apply(guard: ast.If, operator: str) -> None:
    if operator == "remove":
        guard.test = ast.Constant(value=False)
        return
    kind, _, change = operator.partition(":")
    if kind.startswith("compare"):
        index, position = (int(part) for part in kind.removeprefix("compare").split("."))
        compare = [node for node in ast.walk(guard.test) if isinstance(node, ast.Compare)][index]
        compare.ops[position] = _SWAPS[type(compare.ops[position])]()
    elif kind.startswith("literal"):
        index, position = (int(part) for part in kind.removeprefix("literal").split("."))
        compare = [node for node in ast.walk(guard.test) if isinstance(node, ast.Compare)][index]
        literal = [
            node
            for node in ast.walk(compare)
            if isinstance(node, ast.Constant) and type(node.value) is int
        ][position]
        literal.value = cast(int, literal.value) + (1 if change == "+1" else -1)
    else:
        operation = [node for node in ast.walk(guard.test) if isinstance(node, ast.BoolOp)][
            int(kind.removeprefix("boolop"))
        ]
        operation.op = ast.Or() if isinstance(operation.op, ast.And) else ast.And()


def generate_mutants(path: str, source: str) -> list[Mutant]:
    """Return every mutant of one module.

    Parameters
    ----------
    path : str
        Repository-relative module path, used in mutant identifiers.
    source : str
        The module source.

    Returns
    -------
    list of Mutant
        Mutants in guard and operator order, each with its mutated source.
    """
    tree = ast.parse(source)
    guards = enumerate_guards(source)
    nodes = [node for _, node in _walk_guards(tree)]
    mutants: list[Mutant] = []
    for position, (guard, node) in enumerate(zip(guards, nodes, strict=True)):
        for operator in _operators(node):
            mutated = copy.deepcopy(tree)
            target = [candidate for _, candidate in _walk_guards(mutated)][position]
            _apply(target, operator)
            mutants.append(
                Mutant(
                    mutant_id=f"{path}::{guard.function}#{guard.ordinal}::{operator}",
                    path=path,
                    line=guard.line,
                    operator=operator,
                    source=ast.unparse(ast.fix_missing_locations(mutated)),
                )
            )
    return mutants


def _tree_digest(root: Path) -> str | BoundaryIssue:
    tracked = tracked_files(root)
    if isinstance(tracked, InventoryIssue):
        return BoundaryIssue("git", "git_query_unavailable", 3)
    digest = hashlib.sha256()
    for name in sorted(tracked):
        path = root / name
        data = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


def _run_tests(python: Path, tree: Path, tests: Sequence[str], basetemp: Path) -> str:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"}
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [
        str(python),
        "-m",
        "pytest",
        "-q",
        "-x",
        "-p",
        "no:cacheprovider",
        f"--basetemp={basetemp}",
        *tests,
    ]
    try:
        returncode, _ = run_child(
            command, cwd=tree, timeout=MUTANT_TIMEOUT, environment=environment
        )
    except ChildUnavailableError:
        return "ERROR"
    return {0: "SURVIVED", 1: "KILLED"}.get(returncode, "ERROR")


def _load(root: Path, name: str) -> object | BoundaryIssue:
    try:
        value: object = json.loads((root / name).read_text(encoding="utf-8"))
        return value
    except (OSError, UnicodeError, ValueError):
        return BoundaryIssue(name, "mutation_inputs_unavailable", 3)


def _modules(expectations: object) -> list[dict[str, object]] | BoundaryIssue:
    modules = expectations.get("modules") if isinstance(expectations, dict) else None
    if (
        not isinstance(modules, list)
        or not modules
        or not all(
            isinstance(module, dict)
            and isinstance(module.get("path"), str)
            and isinstance(module.get("tests"), list)
            and module["tests"]
            and isinstance(module.get("guards"), list)
            for module in modules
        )
    ):
        return BoundaryIssue(EXPECTATIONS, "expectations_invalid", 4)
    return modules


def _equivalents(value: object) -> dict[str, dict[str, object]] | BoundaryIssue:
    entries = value.get("equivalents") if isinstance(value, dict) else None
    if not isinstance(entries, list):
        return BoundaryIssue(EQUIVALENTS, "equivalents_invalid", 4)
    result: dict[str, dict[str, object]] = {}
    for entry in entries:
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("mutant_id"), str)
            and isinstance(entry.get("justification"), str)
            and entry["justification"].strip()
            and isinstance(entry.get("reviewer"), str)
            and entry["reviewer"].strip()
        ):
            return BoundaryIssue(EQUIVALENTS, "equivalents_invalid", 4)
        result[entry["mutant_id"]] = entry
    return result


def _expected_counts(module: dict[str, object]) -> Counter[tuple[str, str]] | None:
    counts: Counter[tuple[str, str]] = Counter()
    guards = module["guards"]
    for item in guards if isinstance(guards, list) else []:
        if not (
            isinstance(item, dict)
            and isinstance(item.get("function"), str)
            and isinstance(item.get("kind"), str)
            and type(item.get("count")) is int
            and item["count"] > 0
        ):
            return None
        counts[(item["function"], item["kind"])] += item["count"]
    return counts


def run_mutation(
    root: Path, *, python: Path | None = None, workers: int | None = None
) -> tuple[tuple[BoundaryIssue, ...], dict[str, object]]:
    """Run every mutant of every expected module and classify the outcomes.

    Parameters
    ----------
    root : pathlib.Path
        The caller-selected checkout.
    python : pathlib.Path or None
        The interpreter that runs the tests; ``.venv/bin/python`` of the checkout
        by default.
    workers : int or None
        Concurrent mutants; at most eight by default.

    Returns
    -------
    tuple
        Every diagnosis, and the per-mutant report with its digest.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (BoundaryIssue("invocation", "invalid_root", 4),), {}
    root = admitted
    interpreter = root / PYTHON if python is None else python
    base = outside_temporary(root)
    if isinstance(base, BoundaryIssue):
        return (base,), {}
    expectations = _load(root, EXPECTATIONS)
    allowlist = _load(root, EQUIVALENTS)
    for loaded in (expectations, allowlist):
        if isinstance(loaded, BoundaryIssue):
            return (loaded,), {}
    modules = _modules(expectations)
    if isinstance(modules, BoundaryIssue):
        return (modules,), {}
    equivalents = _equivalents(allowlist)
    if isinstance(equivalents, BoundaryIssue):
        return (equivalents,), {}
    before = _tree_digest(root)
    if isinstance(before, BoundaryIssue):
        return (before,), {}
    issues: list[BoundaryIssue] = []
    planned: list[tuple[Mutant, list[str]]] = []
    for module in modules:
        path = str(module["path"])
        listed = module["tests"]
        tests = [str(name) for name in listed] if isinstance(listed, list) else []
        expected = _expected_counts(module)
        try:
            source = (root / path).read_text(encoding="utf-8")
            guards = enumerate_guards(source)
        except (OSError, UnicodeError, SyntaxError, ValueError):
            issues.append(BoundaryIssue(path, "module_unavailable", 3))
            continue
        found = Counter((guard.function, guard.kind) for guard in guards)
        if expected is None or found != expected:
            issues.append(BoundaryIssue(path, "guard_expectations_differ"))
        planned.extend((mutant, tests) for mutant in generate_mutants(path, source))
    if not planned:
        issues.append(BoundaryIssue("mutants", "no_mutants"))
    unknown = sorted(set(equivalents) - {mutant.mutant_id for mutant, _ in planned})
    issues.extend(BoundaryIssue(name, "equivalent_unknown") for name in unknown)
    if issues:
        return tuple(issues), {}
    with tempfile.TemporaryDirectory(prefix="guard-mutation-", dir=base) as temporary:
        work = Path(temporary)
        pristine = work / "pristine"
        exported = export_index(root, pristine)
        if exported is not None:
            return (exported,), {}
        baseline_tests = sorted({name for _, tests in planned for name in tests})
        baseline = work / "baseline"
        try:
            shutil.copytree(pristine, baseline, symlinks=True)
        except OSError:
            return (BoundaryIssue("baseline", "baseline_unavailable", 3),), {}
        if (
            _run_tests(interpreter, baseline, baseline_tests, work / "basetemp-baseline")
            != "SURVIVED"
        ):
            return (BoundaryIssue("baseline", "baseline_failed"),), {}

        def execute(item: tuple[int, tuple[Mutant, list[str]]]) -> tuple[Mutant, str]:
            index, (mutant, tests) = item
            copy_root = work / f"mutant-{index}"
            try:
                compile(mutant.source, mutant.path, "exec")
                shutil.copytree(pristine, copy_root, symlinks=True)
                (copy_root / mutant.path).write_text(mutant.source, encoding="utf-8")
                outcome = _run_tests(interpreter, copy_root, tests, work / f"basetemp-{index}")
            except (SyntaxError, ValueError, OSError):
                outcome = "ERROR"
            shutil.rmtree(copy_root, ignore_errors=True)
            shutil.rmtree(work / f"basetemp-{index}", ignore_errors=True)
            return mutant, outcome

        count = workers if workers is not None else min(8, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=max(1, count)) as pool:
            results = list(pool.map(execute, enumerate(planned)))
    after = _tree_digest(root)
    if after != before:
        issues.append(BoundaryIssue("working_tree", "working_tree_changed"))
    report: list[dict[str, object]] = []
    for mutant, outcome in results:
        if outcome == "SURVIVED" and mutant.mutant_id in equivalents:
            outcome = "EQUIVALENT"
        report.append({"mutant_id": mutant.mutant_id, "line": mutant.line, "outcome": outcome})
        if outcome == "SURVIVED":
            issues.append(BoundaryIssue(mutant.mutant_id, "mutant_survived"))
        elif outcome == "ERROR":
            issues.append(BoundaryIssue(mutant.mutant_id, "mutant_error"))
    report.sort(key=lambda entry: str(entry["mutant_id"]))
    encoded = json.dumps(report, sort_keys=True, separators=(",", ":")).encode("utf-8")
    facts: dict[str, object] = {
        "mutants": len(report),
        "outcomes": dict(sorted(Counter(str(entry["outcome"]) for entry in report).items())),
        "report_sha256": hashlib.sha256(encoded).hexdigest(),
        "report": report,
    }
    return tuple(issues), facts


class _Arguments(argparse.Namespace):
    root: str
    json: bool


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run guard mutation and print one report.

    Parameters
    ----------
    argv : list of str or None
        Explicit arguments, or the process arguments.
    output : text stream or None
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        Zero when every mutant is killed or a reviewed equivalent, 2 for a
        refusal, 3 for an unavailable input and 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    try:
        args, unknown = parser.parse_known_args(argv, namespace=_Arguments())
    except argparse.ArgumentError:
        issues: tuple[BoundaryIssue, ...] = (BoundaryIssue("invocation", "invalid_arguments", 4),)
        facts: dict[str, object] = {}
    else:
        if unknown:
            issues, facts = (BoundaryIssue("invocation", "unknown_arguments", 4),), {}
        else:
            issues, facts = run_mutation(Path(args.root))
    exit_code = max((issue.exit_code for issue in issues), default=0)
    document = {
        "gate": GATE,
        "status": {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}[exit_code],
        "reasons": [{"path": issue.path, "code": issue.code} for issue in issues],
        **facts,
    }
    try:
        destination = sys.stdout if output is None else output
        destination.write(json.dumps(document, sort_keys=True, indent=2) + "\n")
        destination.flush()
    except (OSError, ValueError):
        return max(3, exit_code)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
