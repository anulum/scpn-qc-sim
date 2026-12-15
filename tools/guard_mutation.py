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

Every tracked source module is discovered independently: a guarded module missing from the
hand-written expectations, or listed twice, is refused. Each distinct test selection first
runs unmutated, alone and in fixed order, and must pass; its collection and every phase
outcome are recorded through a small pytest plugin and become the reference for its
mutants.

The outcome is fail-closed. A mutant is killed only when a test call that passed unmutated
fails, with the same collection and every other phase unchanged. A surviving mutant, and
any error, timeout, setup or teardown failure, changed collection, new skip or incomplete
record, fails the gate, and so does a run with no mutants or with guards that differ from
the hand-written expectations. A mutant counts as equivalent only through a reviewed
allowlist entry.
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


PLUGIN = '''"""Record pytest collection and every test phase for guard mutation, one JSON object per line."""

import json
import os


def _write(event):
    with open(os.environ["GUARD_MUTATION_EVENTS"], "a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, sort_keys=True) + "\\n")


def pytest_collectreport(report):
    if report.failed:
        _write({"event": "collect_failed", "id": report.nodeid})


def pytest_collection_finish(session):
    _write({"event": "collected", "ids": [item.nodeid for item in session.items]})


def pytest_runtest_logreport(report):
    outcome = "xfail" if hasattr(report, "wasxfail") else report.outcome
    _write({"event": "phase", "id": report.nodeid, "when": report.when, "outcome": outcome})


def pytest_sessionfinish(session, exitstatus):
    _write({"event": "finished", "status": int(exitstatus)})
'''
PLUGIN_MODULE = "_guard_mutation_events"


@dataclass(frozen=True)
class Run:
    """What one pytest child did: exit code, collected cases and every phase outcome in order."""

    returncode: int
    collected: tuple[str, ...]
    phases: tuple[tuple[str, str, str], ...]
    complete: bool


def _events(path: Path) -> list[dict[str, object]] | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines]
    except (OSError, UnicodeError, ValueError):
        return None
    return [event for event in events if isinstance(event, dict)]


def _read_run(returncode: int, path: Path) -> Run | None:
    events = _events(path)
    if events is None:
        return None
    collected: tuple[str, ...] = ()
    phases: list[tuple[str, str, str]] = []
    complete = True
    finished = False
    for event in events:
        kind = event.get("event")
        if kind == "collected" and isinstance(event.get("ids"), list):
            collected = tuple(str(name) for name in cast(list[object], event["ids"]))
        elif kind == "phase":
            phases.append((str(event.get("id")), str(event.get("when")), str(event.get("outcome"))))
        elif kind == "finished":
            finished = True
        else:
            complete = False
    return Run(returncode, collected, tuple(phases), complete and finished)


def _run_tests(python: Path, tree: Path, tests: Sequence[str], work: Path) -> Run | None:
    """Run the declared tests in fixed order, recording collection and every phase."""
    plugin = work / "plugin"
    events = work / "events.jsonl"
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP"}
    }
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    environment["PYTHONPATH"] = str(plugin)
    environment["GUARD_MUTATION_EVENTS"] = str(events)
    command = [
        str(python),
        "-m",
        "pytest",
        "-q",
        "-x",
        "-p",
        "no:cacheprovider",
        "-p",
        "no:randomly",
        "-p",
        PLUGIN_MODULE,
        f"--basetemp={work / 'basetemp'}",
        *tests,
    ]
    try:
        plugin.mkdir(parents=True)
        (plugin / f"{PLUGIN_MODULE}.py").write_text(PLUGIN, encoding="utf-8")
        returncode, _ = run_child(
            command, cwd=tree, timeout=MUTANT_TIMEOUT, environment=environment
        )
    except (ChildUnavailableError, OSError):
        return None
    return _read_run(returncode, events)


def baseline_admitted(run: Run | None) -> bool:
    """Return whether an unmutated run collected cases and passed every phase it ran."""
    return (
        run is not None
        and run.complete
        and run.returncode == 0
        and bool(run.collected)
        and all(outcome in ("passed", "skipped") for _, _, outcome in run.phases)
    )


def classify(run: Run | None, pristine: Run) -> str:
    """Classify a mutant run against the unmutated run of the same test selection.

    A mutant is KILLED only when a test call that passed unmutated now fails, with the same
    collection and every other phase as before. It SURVIVED only when every phase repeats the
    unmutated outcome. Anything else, a setup or teardown failure, a changed collection, a new
    skip or an incomplete record, is an ERROR and can never count as a kill.
    """
    if run is None or not run.complete or run.collected != pristine.collected:
        return "ERROR"
    expected = {(name, when): outcome for name, when, outcome in pristine.phases}
    killed = False
    for name, when, outcome in run.phases:
        reference = expected.get((name, when))
        if when == "call" and outcome == "failed" and reference == "passed":
            killed = True
        elif outcome != reference:
            return "ERROR"
    if killed:
        return "KILLED" if run.returncode == 1 else "ERROR"
    if run.returncode == 0 and len(run.phases) == len(pristine.phases):
        return "SURVIVED"
    return "ERROR"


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


def _inventory(root: Path, expected: list[str]) -> tuple[list[BoundaryIssue], list[str]]:
    """Discover every tracked source module independently of the expectations.

    A guarded module missing from the expectations, and a module listed twice, are refused;
    tracked modules without guards are returned so that the report names them.
    """
    tracked = tracked_files(root)
    if isinstance(tracked, InventoryIssue):
        return [BoundaryIssue("git", "git_query_unavailable", 3)], []
    issues = [
        BoundaryIssue(path, "module_duplicated")
        for path, times in sorted(Counter(expected).items())
        if times > 1
    ]
    unguarded: list[str] = []
    for path in sorted(
        name for name in tracked if name.startswith("src/") and name.endswith(".py")
    ):
        try:
            guarded = bool(enumerate_guards((root / path).read_text(encoding="utf-8")))
        except (OSError, UnicodeError, SyntaxError, ValueError):
            issues.append(BoundaryIssue(path, "module_unavailable", 3))
            continue
        if not guarded:
            unguarded.append(path)
        elif path not in expected:
            issues.append(BoundaryIssue(path, "module_not_expected"))
    return issues, unguarded


def _plan(
    root: Path, modules: list[dict[str, object]]
) -> tuple[list[BoundaryIssue], list[tuple[Mutant, tuple[str, ...]]]]:
    """Check each expected module's guards against its hand-written counts and list its mutants."""
    issues: list[BoundaryIssue] = []
    planned: list[tuple[Mutant, tuple[str, ...]]] = []
    for module in modules:
        path = str(module["path"])
        listed = module["tests"]
        tests = tuple(str(name) for name in listed) if isinstance(listed, list) else ()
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
    return issues, planned


def _baselines(
    interpreter: Path, pristine: Path, work: Path, selections: list[tuple[str, ...]]
) -> dict[tuple[str, ...], Run] | BoundaryIssue:
    """Run each distinct test selection unmutated, alone, exactly as its mutants will run."""
    runs: dict[tuple[str, ...], Run] = {}
    for index, selection in enumerate(selections):
        copy_root = work / f"baseline-{index}"
        try:
            shutil.copytree(pristine, copy_root, symlinks=True)
        except OSError:
            return BoundaryIssue("baseline", "baseline_unavailable", 3)
        run = _run_tests(interpreter, copy_root, selection, work / f"baseline-run-{index}")
        if run is None or not baseline_admitted(run):
            return BoundaryIssue(" ".join(selection), "baseline_failed")
        runs[selection] = run
    return runs


def _inputs(
    root: Path,
) -> tuple[list[dict[str, object]], dict[str, dict[str, object]]] | BoundaryIssue:
    expectations = _load(root, EXPECTATIONS)
    allowlist = _load(root, EQUIVALENTS)
    for loaded in (expectations, allowlist):
        if isinstance(loaded, BoundaryIssue):
            return loaded
    modules = _modules(expectations)
    if isinstance(modules, BoundaryIssue):
        return modules
    equivalents = _equivalents(allowlist)
    if isinstance(equivalents, BoundaryIssue):
        return equivalents
    return modules, equivalents


def _execute(
    interpreter: Path,
    work: Path,
    workers: int | None,
    planned: list[tuple[Mutant, tuple[str, ...]]],
) -> list[tuple[Mutant, tuple[str, ...], Run | None]]:
    pristine = work / "pristine"

    def execute(
        item: tuple[int, tuple[Mutant, tuple[str, ...]]],
    ) -> tuple[Mutant, tuple[str, ...], Run | None]:
        index, (mutant, tests) = item
        copy_root = work / f"mutant-{index}"
        run: Run | None = None
        try:
            compile(mutant.source, mutant.path, "exec")
            shutil.copytree(pristine, copy_root, symlinks=True)
            (copy_root / mutant.path).write_text(mutant.source, encoding="utf-8")
            run = _run_tests(interpreter, copy_root, tests, work / f"run-{index}")
        except (SyntaxError, ValueError, OSError):
            run = None
        shutil.rmtree(copy_root, ignore_errors=True)
        shutil.rmtree(work / f"run-{index}", ignore_errors=True)
        return mutant, tests, run

    count = workers if workers is not None else min(8, os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=max(1, count)) as pool:
        return list(pool.map(execute, enumerate(planned)))


def _report(
    results: list[tuple[Mutant, tuple[str, ...], Run | None]],
    baselines: dict[tuple[str, ...], Run],
    equivalents: dict[str, dict[str, object]],
    unguarded: list[str],
) -> tuple[list[BoundaryIssue], dict[str, object]]:
    issues: list[BoundaryIssue] = []
    report: list[dict[str, object]] = []
    for mutant, tests, run in results:
        outcome = classify(run, baselines[tests])
        if outcome == "SURVIVED" and mutant.mutant_id in equivalents:
            outcome = "EQUIVALENT"
        report.append({"mutant_id": mutant.mutant_id, "line": mutant.line, "outcome": outcome})
        if outcome == "SURVIVED":
            issues.append(BoundaryIssue(mutant.mutant_id, "mutant_survived"))
        elif outcome == "ERROR":
            issues.append(BoundaryIssue(mutant.mutant_id, "mutant_error"))
    report.sort(key=lambda entry: str(entry["mutant_id"]))
    encoded = json.dumps(report, sort_keys=True, separators=(",", ":")).encode("utf-8")
    selections = [
        {"tests": list(tests), "collected": list(run.collected)}
        for tests, run in sorted(baselines.items())
    ]
    facts: dict[str, object] = {
        "mutants": len(report),
        "outcomes": dict(sorted(Counter(str(entry["outcome"]) for entry in report).items())),
        "report_sha256": hashlib.sha256(encoded).hexdigest(),
        "report": report,
        "selections": selections,
        "modules_without_guards": unguarded,
    }
    return issues, facts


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
    inputs = _inputs(root)
    if isinstance(inputs, BoundaryIssue):
        return (inputs,), {}
    modules, equivalents = inputs
    before = _tree_digest(root)
    if isinstance(before, BoundaryIssue):
        return (before,), {}
    issues, unguarded = _inventory(root, [str(module["path"]) for module in modules])
    planned_issues, planned = _plan(root, modules)
    issues.extend(planned_issues)
    if not planned:
        issues.append(BoundaryIssue("mutants", "no_mutants"))
    unknown = sorted(set(equivalents) - {mutant.mutant_id for mutant, _ in planned})
    issues.extend(BoundaryIssue(name, "equivalent_unknown") for name in unknown)
    if issues:
        return tuple(issues), {}
    with tempfile.TemporaryDirectory(prefix="guard-mutation-", dir=base) as temporary:
        work = Path(temporary)
        exported = export_index(root, work / "pristine")
        if exported is not None:
            return (exported,), {}
        selections = sorted({tests for _, tests in planned})
        baselines = _baselines(interpreter, work / "pristine", work, selections)
        if isinstance(baselines, BoundaryIssue):
            return (baselines,), {}
        results = _execute(interpreter, work, workers, planned)
    issues, facts = _report(results, baselines, equivalents, unguarded)
    if _tree_digest(root) != before:
        issues.append(BoundaryIssue("working_tree", "working_tree_changed"))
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
