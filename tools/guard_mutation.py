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
moved by one. A mutant replaces exactly that operator's token in the original text, so
comments and line numbers stay; its syntax tree is checked against the intended one.

The index is exported once. A tracked file whose checkout bytes differ from it is refused,
and inventory, plan, baselines and mutants all use that snapshot; the checkout is never
written. Every tracked source module is discovered independently: a guarded module missing
from the hand-written expectations, or listed twice, is refused.

Each module's tests first run unmutated, alone, in fixed order and without fail-fast, with
inherited pytest options and plugin paths removed. A small plugin records the collection,
the plugin set, every phase, the digest of the module actually imported and the exit status;
the record must be complete and in order. The unmutated run must import the unmutated module
and pass at least one test call.

The outcome is fail-closed. A mutant is killed only when it was the module imported and a
test call that passed unmutated genuinely fails, with every other phase unchanged. A
surviving mutant, and any error, timeout, strict unexpected pass, setup or teardown failure,
changed collection, new skip or incomplete record, fails the gate, and so does a run with no
mutants or with guards that differ from the hand-written expectations. A mutant counts as
equivalent only through a reviewed allowlist entry bound to its id, its module's digest and
its own digest; an entry whose digests no longer match is refused as stale. The report binds
each verdict to those digests and to the digest of its event record.
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import os
import re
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
MUTANT_TIMEOUT = 1800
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
    isolated: bool = True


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


_OPERATOR_TEXT: dict[type[ast.cmpop], str] = {
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.In: "in",
    ast.NotIn: "not in",
}
_OPERATOR_TOKEN: dict[type[ast.cmpop], re.Pattern[bytes]] = {
    ast.Lt: re.compile(rb"<(?!=)"),
    ast.LtE: re.compile(rb"<="),
    ast.Gt: re.compile(rb">(?!=)"),
    ast.GtE: re.compile(rb">="),
    ast.Eq: re.compile(rb"=="),
    ast.NotEq: re.compile(rb"!="),
    ast.In: re.compile(rb"(?<![\w])in(?![\w])"),
    ast.NotIn: re.compile(rb"(?<![\w])not\s+in(?![\w])"),
}
_BOOL_TOKEN: dict[type[ast.boolop], re.Pattern[bytes]] = {
    ast.And: re.compile(rb"(?<![\w])and(?![\w])"),
    ast.Or: re.compile(rb"(?<![\w])or(?![\w])"),
}
_COMMENT = re.compile(rb"#[^\n]*")


class _NotIsolated(ValueError):
    """The operator could not be replaced as exactly one token of the original source."""


def _line_starts(data: bytes) -> list[int]:
    starts = [0, 0]
    starts.extend(index + 1 for index, byte in enumerate(data) if byte == 0x0A)
    return starts


def _start(starts: list[int], node: ast.expr) -> int:
    return starts[node.lineno] + node.col_offset


def _end(starts: list[int], node: ast.expr) -> int:
    # A parsed expression always carries its end position.
    return starts[cast(int, node.end_lineno)] + cast(int, node.end_col_offset)


def _one_token(data: bytes, start: int, end: int, pattern: re.Pattern[bytes]) -> tuple[int, int]:
    """Return the span of the only operator token between two operands, comments masked."""
    segment = _COMMENT.sub(lambda match: b" " * len(match[0]), data[start:end])
    found = list(pattern.finditer(segment))
    if len(found) != 1:
        raise _NotIsolated(f"expected one operator token, found {len(found)}")
    return start + found[0].start(), start + found[0].end()


def _splice(source: str, guard: ast.If, operator: str) -> str:
    """Return ``source`` with exactly the operator's token replaced; comments and lines stay."""
    data = source.encode("utf-8")
    starts = _line_starts(data)
    if operator == "remove":
        span = (_start(starts, guard.test), _end(starts, guard.test))
        # Keep every line break of the condition, so that no line after it moves; a condition over
        # several lines keeps its breaks inside parentheses, where they are valid.
        breaks = b"".join(re.findall(rb"\\?\n", data[span[0] : span[1]]))
        text = b"(False" + breaks + b")" if breaks else b"False"
    else:
        kind, _, change = operator.partition(":")
        if kind.startswith("boolop"):
            operation = [n for n in ast.walk(guard.test) if isinstance(n, ast.BoolOp)][
                int(kind.removeprefix("boolop"))
            ]
            pattern, text = (
                (_BOOL_TOKEN[ast.And], b"or")
                if isinstance(operation.op, ast.And)
                else (_BOOL_TOKEN[ast.Or], b"and")
            )
            spans = [
                _one_token(data, _end(starts, left), _start(starts, right), pattern)
                for left, right in zip(operation.values, operation.values[1:], strict=False)
            ]
            for begin, finish in reversed(spans):
                data = data[:begin] + text + data[finish:]
            return data.decode("utf-8")
        index, position = (
            int(part) for part in kind.removeprefix(kind.rstrip("0123456789.")).split(".")
        )
        compare = [n for n in ast.walk(guard.test) if isinstance(n, ast.Compare)][index]
        if kind.startswith("compare"):
            left = compare.left if position == 0 else compare.comparators[position - 1]
            right = compare.comparators[position]
            current = type(compare.ops[position])
            span = _one_token(
                data, _end(starts, left), _start(starts, right), _OPERATOR_TOKEN[current]
            )
            text = _OPERATOR_TEXT[_SWAPS[current]].encode("ascii")
        else:
            literal = [
                n for n in ast.walk(compare) if isinstance(n, ast.Constant) and type(n.value) is int
            ][position]
            span = (_start(starts, literal), _end(starts, literal))
            text = str(cast(int, literal.value) + (1 if change == "+1" else -1)).encode("ascii")
    return (data[: span[0]] + text + data[span[1] :]).decode("utf-8")


def _normal(source: str) -> str:
    return ast.dump(ast.parse(ast.unparse(ast.parse(source))))


def generate_mutants(path: str, source: str) -> list[Mutant]:
    """Return every mutant of one module, each differing from the source in one operator token.

    A mutant replaces exactly the token of its operator in the original text, so comments, line
    numbers and every other byte stay as they are. Its syntax tree is then compared with the tree
    the operator should produce; a mutant that cannot be made that way is marked not isolated, and
    the gate counts it as an error, never as a kill.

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
            expected = ast.dump(ast.parse(ast.unparse(ast.fix_missing_locations(mutated))))
            try:
                text = _splice(source, node, operator)
                isolated = _normal(text) == expected
            except (_NotIsolated, SyntaxError, ValueError, IndexError):
                text, isolated = source, False
            mutants.append(
                Mutant(
                    mutant_id=f"{path}::{guard.function}#{guard.ordinal}::{operator}",
                    path=path,
                    line=guard.line,
                    operator=operator,
                    source=text,
                    isolated=isolated,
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


PLUGIN = """\"\"\"Record collection, effective selection, plugins, phases and the imported target, one JSON line each.\"\"\"

import hashlib
import json
import os
import sys
import unittest
from pathlib import Path

import pytest

_DESELECTED = []
_ITEMS = []
_HISTORY = []
_TRACE = []
_CONFIG = []
_RAISED = {}


def _write(event):
    with open(os.environ["GUARD_MUTATION_EVENTS"], "a", encoding="utf-8") as stream:
        stream.write(json.dumps(event, sort_keys=True) + "\\n")


def _relative(name):
    return name.replace(str(Path(__file__).resolve().parent), "<plugin>").replace(str(Path.cwd()), "<root>")


def _name(name, plugin):
    # A plugin is its name, its state and its definition: the class, or the module and its file; never an address.
    label = None if plugin is not None and name == str(id(plugin)) else _relative(name)
    if plugin is None:
        return json.dumps([label, "blocked"])
    kind = type(plugin)
    if kind is type(sys):
        source = getattr(plugin, "__file__", None)
        return json.dumps([label, "module", plugin.__name__, _relative(str(source)) if source else None])
    return json.dumps([label, "object", kind.__module__, kind.__qualname__])


def pytest_collectreport(report):
    if report.failed:
        _write({"event": "collect_failed", "id": report.nodeid})


def pytest_deselected(items):
    _DESELECTED.extend(item.nodeid for item in items)


def pytest_itemcollected(item):
    _ITEMS.append(item.nodeid)


def pytest_plugin_registered(plugin, manager):
    _HISTORY.append(_name(str(manager.get_name(plugin)), plugin))


def pytest_configure(config):
    _CONFIG.append(config)


def _active(config):
    return "|".join(_name(str(name), plugin) for name, plugin in config.pluginmanager.list_name_plugin())


def _registered(config):
    return [_name(str(name), plugin) for name, plugin in config.pluginmanager.list_name_plugin()]


def pytest_collection_finish(session):
    config = session.config
    final = {item.nodeid for item in session.items}
    missing = {name for name in _ITEMS if name not in final}
    _write({"event": "collected", "ids": [item.nodeid for item in session.items], "deselected": sorted({*_DESELECTED, *missing})})
    distributions = sorted({f"{d.project_name}=={d.version}" for _, d in config.pluginmanager.list_plugin_distinfo()})
    registered = _registered(config)
    arguments = [a for a in config.invocation_params.args if not str(a).startswith("--basetemp")]
    options = {
        "args": [_relative(str(a)) for a in arguments],
        "addopts": [str(a) for a in config.getini("addopts")],
        "keyword": str(config.option.keyword or ""),
        "markexpr": str(config.option.markexpr or ""),
        "deselect": [str(a) for a in (config.option.deselect or [])],
    }
    _write({"event": "environment", "plugins": distributions, "registered": registered, "options": options, "python": sys.version})


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_makereport(item, call):
    if call.when == "call":
        if call.excinfo is None:
            _RAISED[item.nodeid] = None
        elif call.excinfo.errisinstance((pytest.skip.Exception, pytest.xfail.Exception, unittest.SkipTest)):
            _RAISED[item.nodeid] = "outcome"
        else:
            _RAISED[item.nodeid] = "failure"


def pytest_runtest_logreport(report):
    raised = _RAISED.get(report.nodeid)
    if hasattr(report, "wasxfail"):
        outcome = "xfail" if report.skipped else "xpass"
    elif report.failed and str(report.longrepr).startswith("[XPASS(strict)]"):
        outcome = "xpass_strict"
    elif report.when == "call" and (
        (report.failed and raised != "failure")
        or (report.passed and raised is not None)
        or (report.skipped and raised != "outcome")
    ):
        outcome = "rewritten"
    else:
        outcome = report.outcome
    _TRACE.append(f"{report.when} {report.nodeid}: {_active(_CONFIG[0])}")
    _write({"event": "phase", "id": report.nodeid, "when": report.when, "outcome": outcome})


def pytest_sessionfinish(session, exitstatus):
    target = (Path.cwd() / os.environ["GUARD_MUTATION_TARGET"]).resolve()
    imported = None
    for module in list(sys.modules.values()):
        name = getattr(module, "__file__", None)
        if name and Path(name).resolve() == target:
            imported = hashlib.sha256(target.read_bytes()).hexdigest()
            break
    trace = [*(f"registered {name}" for name in _HISTORY), *_TRACE, f"end: {_active(session.config)}"]
    _write({"event": "target", "sha256": imported, "registered": trace})
    _write({"event": "finished", "status": int(exitstatus)})
"""
PLUGIN_MODULE = "_guard_mutation_events"
_OUTCOMES: dict[str, frozenset[str]] = {
    "setup": frozenset({"passed", "failed", "skipped", "xfail"}),
    "call": frozenset(
        {"passed", "failed", "skipped", "xfail", "xpass", "xpass_strict", "rewritten"}
    ),
    "teardown": frozenset({"passed", "failed"}),
}
_SHAPES: dict[str, frozenset[str]] = {
    "collected": frozenset({"event", "ids", "deselected"}),
    "environment": frozenset({"event", "plugins", "registered", "options", "python"}),
    "phase": frozenset({"event", "id", "when", "outcome"}),
    "target": frozenset({"event", "sha256", "registered"}),
    "finished": frozenset({"event", "status"}),
}


@dataclass(frozen=True)
class Run:
    """What one pytest child did, read from a complete and ordered record.

    ``complete`` is false for a record that is not exactly: one collection with its deselected
    cases, the environment (plugin distributions, registered plugins, effective options, Python),
    every collected case's phases in collection order, the imported target and one finish whose
    status is the exit code.
    """

    returncode: int
    collected: tuple[str, ...]
    phases: tuple[tuple[str, str, str], ...]
    complete: bool
    target: str | None = None
    plugins: tuple[str, ...] = ()
    digest: str = ""
    deselected: tuple[str, ...] = ()
    environment: str = ""


class _Malformed(ValueError):
    """The event record is not exactly the documented shape and order."""


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise _Malformed("duplicate key")
    return record


def _record(line: str) -> dict[str, object]:
    record = json.loads(line, object_pairs_hook=_unique)
    if not isinstance(record, dict) or record.get("event") not in _SHAPES:
        raise _Malformed("unknown record")
    if set(record) != _SHAPES[str(record["event"])]:
        raise _Malformed("fields")
    return record


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _case_phases(phases: list[tuple[str, str, str]], collected: tuple[str, ...]) -> None:
    """Require each collected case's phases, contiguous, in collection order, with allowed outcomes.

    A case whose setup passed has exactly setup, call and teardown; a case whose setup did not
    pass (skipped, expected failure or failed) has exactly setup and teardown, never a call.
    """
    position = 0
    for name in collected:
        run: list[tuple[str, str, str]] = []
        while position < len(phases) and phases[position][0] == name:
            run.append(phases[position])
            position += 1
        if not all(when in _OUTCOMES and outcome in _OUTCOMES[when] for _, when, outcome in run):
            raise _Malformed(f"outcome of {name}")
        steps = [when for _, when, _ in run]
        passed_setup = bool(run) and run[0][2] == "passed"
        if steps != (["setup", "call", "teardown"] if passed_setup else ["setup", "teardown"]):
            raise _Malformed(f"phases of {name}")
    if position != len(phases):
        raise _Malformed("phases outside the collection")


def _parse(records: list[dict[str, object]], returncode: int) -> tuple[object, ...]:
    kinds = [str(record["event"]) for record in records]
    if (
        len(kinds) < 4
        or kinds[:2] != ["collected", "environment"]
        or kinds[-2:] != ["target", "finished"]
        or any(kind != "phase" for kind in kinds[2:-2])
    ):
        raise _Malformed("order")
    ids, deselected, environment = records[0]["ids"], records[0]["deselected"], records[1]
    if not _strings(ids) or len(set(cast(list[str], ids))) != len(cast(list[str], ids)):
        raise _Malformed("collection")
    if not _strings(deselected) or not _strings(environment["plugins"]):
        raise _Malformed("collection")
    if not _strings(environment["registered"]) or not isinstance(environment["options"], dict):
        raise _Malformed("environment")
    phases = [(r["id"], r["when"], r["outcome"]) for r in records[2:-2]]
    if not all(
        isinstance(n, str) and isinstance(w, str) and isinstance(o, str) for n, w, o in phases
    ):
        raise _Malformed("phase values")
    collected = tuple(cast(list[str], ids))
    typed = [(str(n), str(w), str(o)) for n, w, o in phases]
    _case_phases(typed, collected)
    target, status = records[-2]["sha256"], records[-1]["status"]
    if (
        (target is not None and not isinstance(target, str))
        or type(status) is not int
        or status != returncode
    ):
        raise _Malformed("finish")
    registered_end = records[-2]["registered"]
    if not _strings(registered_end):
        raise _Malformed("target")
    return (
        collected,
        tuple(typed),
        target,
        environment,
        tuple(cast(list[str], deselected)),
        registered_end,
    )


def _read_run(returncode: int, path: Path) -> Run | None:
    """Read one child's record; None when unreadable, incomplete when not exactly in order."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    try:
        parsed = _parse([_record(line) for line in text.splitlines()], returncode)
    except (_Malformed, ValueError):
        return Run(returncode, (), (), False, digest=digest)
    collected, phases, target, environment, deselected, registered_end = parsed
    environment_record = {**cast(dict[str, object], environment), "registered_end": registered_end}
    return Run(
        returncode,
        cast(tuple[str, ...], collected),
        cast(tuple[tuple[str, str, str], ...], phases),
        True,
        cast(str | None, target),
        tuple(cast(list[str], environment_record["plugins"])),
        digest,
        cast(tuple[str, ...], deselected),
        json.dumps(environment_record, sort_keys=True),
    )


def _child_environment(plugin: Path, events: Path, target: str) -> dict[str, str]:
    """Return the child's environment: inherited options and plugin paths removed, ours set."""
    removed = {"PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"}
    environment = {key: value for key, value in os.environ.items() if key not in removed}
    environment.update(
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=str(plugin),
        GUARD_MUTATION_EVENTS=str(events),
        GUARD_MUTATION_TARGET=target,
    )
    return environment


def _command(python: Path, work: Path, tests: Sequence[str]) -> list[str]:
    """Return the exact pytest invocation: no fail-fast, fixed order, our plugin, no cache."""
    return [
        str(python),
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-p",
        "no:randomly",
        "-p",
        PLUGIN_MODULE,
        f"--basetemp={work / 'basetemp'}",
        *tests,
    ]


def _run_tests(
    python: Path, tree: Path, tests: Sequence[str], work: Path, target: str
) -> Run | None:
    """Run the declared tests in fixed order without fail-fast, recording everything in order."""
    plugin = work / "plugin"
    events = work / "events.jsonl"
    try:
        plugin.mkdir(parents=True)
        (plugin / f"{PLUGIN_MODULE}.py").write_text(PLUGIN, encoding="utf-8")
        returncode, _ = run_child(
            _command(python, work, tests),
            cwd=tree,
            timeout=MUTANT_TIMEOUT,
            environment=_child_environment(plugin, events, target),
        )
    except (ChildUnavailableError, OSError):
        return None
    return _read_run(returncode, events)


def baseline_admitted(run: Run | None, source_sha256: str) -> bool:
    """Return whether an unmutated run is a usable reference.

    It must be complete, exit zero, deselect nothing, have imported exactly the unmutated target,
    and contain at least one call that passed with every outcome an ordinary one; skips and
    expected failures are allowed beside that, never alone.
    """
    return (
        run is not None
        and run.complete
        and run.returncode == 0
        and not run.deselected
        and run.target == source_sha256
        and any(when == "call" and outcome == "passed" for _, when, outcome in run.phases)
        and all(outcome in ("passed", "skipped", "xfail") for _, _, outcome in run.phases)
    )


def classify(run: Run | None, pristine: Run, mutant_sha256: str) -> str:
    """Classify a mutant run against the unmutated run of the same test selection.

    KILLED needs a complete record of the same collection, deselection, environment and phases,
    the mutant imported, at least one call that passed unmutated and now failed by raising, every
    other phase unchanged and exit status 1. SURVIVED needs every phase unchanged and exit status
    0. Anything else, a report rewritten by a hook, a strict unexpected pass, a setup or teardown
    failure, a new skip, a changed plugin set or option, a module that was not the mutant, or a
    record out of order, is an ERROR and can never count as a kill or a survivor.
    """
    if run is None or not run.complete or run.collected != pristine.collected:
        return "ERROR"
    if run.target != mutant_sha256 or [p[:2] for p in run.phases] != [
        p[:2] for p in pristine.phases
    ]:
        return "ERROR"
    if run.environment != pristine.environment or run.deselected != pristine.deselected:
        return "ERROR"
    killed = False
    for (_, when, outcome), (_, _, reference) in zip(run.phases, pristine.phases, strict=True):
        if when == "call" and outcome == "failed" and reference == "passed":
            killed = True
        elif outcome != reference:
            return "ERROR"
    if killed:
        return "KILLED" if run.returncode == 1 else "ERROR"
    return "SURVIVED" if run.returncode == 0 else "ERROR"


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


_HEX64 = re.compile(r"[0-9a-f]{64}")


def _equivalents(value: object) -> dict[str, dict[str, object]] | BoundaryIssue:
    """Read the reviewed allowlist; every entry binds one mutant by id and by both digests."""
    entries = value.get("equivalents") if isinstance(value, dict) else None
    if not isinstance(entries, list):
        return BoundaryIssue(EQUIVALENTS, "equivalents_invalid", 4)
    result: dict[str, dict[str, object]] = {}
    for entry in entries:
        if not (
            isinstance(entry, dict)
            and set(entry)
            == {"mutant_id", "justification", "reviewer", "source_sha256", "mutant_sha256"}
            and all(isinstance(entry[key], str) and entry[key].strip() for key in entry)
            and all(_HEX64.fullmatch(entry[key]) for key in ("source_sha256", "mutant_sha256"))
            and entry["mutant_id"] not in result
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


def _inventory(
    snapshot: Path, root: Path, expected: list[str]
) -> tuple[list[BoundaryIssue], list[str]]:
    """Discover every tracked source module independently of the expectations, read from the snapshot.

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
            guarded = bool(enumerate_guards((snapshot / path).read_text(encoding="utf-8")))
        except (OSError, UnicodeError, SyntaxError, ValueError):
            issues.append(BoundaryIssue(path, "module_unavailable", 3))
            continue
        if not guarded:
            unguarded.append(path)
        elif path not in expected:
            issues.append(BoundaryIssue(path, "module_not_expected"))
    return issues, unguarded


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Planned:
    """One mutant with the test selection that must notice it and its module's source digest."""

    mutant: Mutant
    tests: tuple[str, ...]
    source_sha256: str

    @property
    def selection(self) -> tuple[str, tuple[str, ...]]:
        """The module and tests whose unmutated run is this mutant's reference."""
        return self.mutant.path, self.tests


def _plan(
    snapshot: Path, modules: list[dict[str, object]]
) -> tuple[list[BoundaryIssue], list[Planned]]:
    """Check each expected module's guards against its hand-written counts and list its mutants."""
    issues: list[BoundaryIssue] = []
    planned: list[Planned] = []
    for module in modules:
        path = str(module["path"])
        listed = module["tests"]
        tests = tuple(str(name) for name in listed) if isinstance(listed, list) else ()
        expected = _expected_counts(module)
        try:
            source = (snapshot / path).read_text(encoding="utf-8")
            guards = enumerate_guards(source)
        except (OSError, UnicodeError, SyntaxError, ValueError):
            issues.append(BoundaryIssue(path, "module_unavailable", 3))
            continue
        found = Counter((guard.function, guard.kind) for guard in guards)
        if expected is None or found != expected:
            issues.append(BoundaryIssue(path, "guard_expectations_differ"))
        digest = _sha256(source)
        planned.extend(Planned(mutant, tests, digest) for mutant in generate_mutants(path, source))
    return issues, planned


def _stale(
    planned: list[Planned], equivalents: dict[str, dict[str, object]]
) -> list[BoundaryIssue]:
    """Refuse an allowlist entry for no mutant, or one whose source or mutant digest changed."""
    by_id = {item.mutant.mutant_id: item for item in planned}
    issues: list[BoundaryIssue] = []
    for name, entry in sorted(equivalents.items()):
        item = by_id.get(name)
        if item is None:
            issues.append(BoundaryIssue(name, "equivalent_unknown"))
        elif entry["source_sha256"] != item.source_sha256 or entry["mutant_sha256"] != _sha256(
            item.mutant.source
        ):
            issues.append(BoundaryIssue(name, "equivalent_stale"))
    return issues


def _drift(root: Path, snapshot: Path) -> list[BoundaryIssue]:
    """Refuse tracked files whose checkout bytes differ from the index the run uses."""
    tracked = tracked_files(root)
    if isinstance(tracked, InventoryIssue):
        return [BoundaryIssue("git", "git_query_unavailable", 3)]

    def content(path: Path) -> bytes | None:
        return path.read_bytes() if path.is_file() and not path.is_symlink() else None

    return [
        BoundaryIssue(name, "worktree_differs_from_index")
        for name in sorted(tracked)
        if content(root / name) != content(snapshot / name)
    ]


def _snapshot_digest(snapshot: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in snapshot.rglob("*") if p.is_file() and not p.is_symlink()):
        name = path.relative_to(snapshot).as_posix()
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _baselines(
    interpreter: Path, work: Path, planned: list[Planned]
) -> dict[tuple[str, tuple[str, ...]], Run] | BoundaryIssue:
    """Run each module's selection unmutated, alone, exactly as its mutants will run."""
    runs: dict[tuple[str, tuple[str, ...]], Run] = {}
    sources = {item.selection: item.source_sha256 for item in planned}
    for index, ((path, tests), digest) in enumerate(sorted(sources.items())):
        copy_root = work / f"baseline-{index}"
        try:
            shutil.copytree(work / "snapshot", copy_root, symlinks=True)
        except OSError:
            return BoundaryIssue("baseline", "baseline_unavailable", 3)
        run = _run_tests(interpreter, copy_root, tests, work / f"baseline-run-{index}", path)
        if run is None or not baseline_admitted(run, digest):
            return BoundaryIssue(f"{path}: {' '.join(tests)}", "baseline_failed")
        runs[(path, tests)] = run
    return runs


def _inputs(
    snapshot: Path,
) -> tuple[list[dict[str, object]], dict[str, dict[str, object]]] | BoundaryIssue:
    expectations = _load(snapshot, EXPECTATIONS)
    allowlist = _load(snapshot, EQUIVALENTS)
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
    interpreter: Path, work: Path, workers: int | None, planned: list[Planned]
) -> list[tuple[Planned, Run | None]]:
    def execute(item: tuple[int, Planned]) -> tuple[Planned, Run | None]:
        index, entry = item
        if not entry.mutant.isolated:
            return entry, None
        copy_root = work / f"mutant-{index}"
        run: Run | None = None
        try:
            compile(entry.mutant.source, entry.mutant.path, "exec")
            shutil.copytree(work / "snapshot", copy_root, symlinks=True)
            (copy_root / entry.mutant.path).write_text(entry.mutant.source, encoding="utf-8")
            run = _run_tests(
                interpreter, copy_root, entry.tests, work / f"run-{index}", entry.mutant.path
            )
        except (SyntaxError, ValueError, OSError):
            run = None
        shutil.rmtree(copy_root, ignore_errors=True)
        shutil.rmtree(work / f"run-{index}", ignore_errors=True)
        return entry, run

    count = workers if workers is not None else min(8, os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=max(1, count)) as pool:
        return list(pool.map(execute, enumerate(planned)))


def _killers(run: Run, pristine: Run) -> list[str]:
    """Name the test calls that passed unmutated and failed with the mutant."""
    return [
        name
        for (name, when, outcome), (_, _, reference) in zip(
            run.phases, pristine.phases, strict=False
        )
        if when == "call" and outcome == "failed" and reference == "passed"
    ]


def _report(
    results: list[tuple[Planned, Run | None]],
    baselines: dict[tuple[str, tuple[str, ...]], Run],
    equivalents: dict[str, dict[str, object]],
    unguarded: list[str],
) -> tuple[list[BoundaryIssue], dict[str, object]]:
    issues: list[BoundaryIssue] = []
    report: list[dict[str, object]] = []
    for entry, run in results:
        mutant, pristine = entry.mutant, baselines[entry.selection]
        mutant_sha256 = _sha256(mutant.source)
        outcome = classify(run, pristine, mutant_sha256) if mutant.isolated else "ERROR"
        if outcome == "SURVIVED" and mutant.mutant_id in equivalents:
            outcome = "EQUIVALENT"
        report.append(
            {
                "mutant_id": mutant.mutant_id,
                "line": mutant.line,
                "outcome": outcome,
                "isolated": mutant.isolated,
                "source_sha256": entry.source_sha256,
                "mutant_sha256": mutant_sha256,
                "events_sha256": run.digest if run is not None else None,
                "failing": _killers(run, pristine)
                if run is not None and outcome == "KILLED"
                else [],
                "exemption": (
                    {
                        key: equivalents[mutant.mutant_id][key]
                        for key in ("reviewer", "justification")
                    }
                    if outcome == "EQUIVALENT"
                    else None
                ),
            }
        )
        if outcome == "SURVIVED":
            issues.append(BoundaryIssue(mutant.mutant_id, "mutant_survived"))
        elif outcome == "ERROR":
            issues.append(BoundaryIssue(mutant.mutant_id, "mutant_error"))
    report.sort(key=lambda row: str(row["mutant_id"]))
    verdicts = [{key: row[key] for key in ("mutant_id", "line", "outcome")} for row in report]
    encoded = json.dumps(verdicts, sort_keys=True, separators=(",", ":")).encode("utf-8")
    selections = [
        {
            "module": path,
            "tests": list(tests),
            "collected": list(run.collected),
            "events_sha256": run.digest,
            "environment_sha256": hashlib.sha256(run.environment.encode("utf-8")).hexdigest(),
            "command": _command(Path("<python>"), Path("<work>"), tests),
        }
        for (path, tests), run in sorted(baselines.items())
    ]
    plugins = sorted({plugin for run in baselines.values() for plugin in run.plugins})
    facts: dict[str, object] = {
        "mutants": len(report),
        "outcomes": dict(sorted(Counter(str(row["outcome"]) for row in report).items())),
        "report_sha256": hashlib.sha256(encoded).hexdigest(),
        "report": report,
        "selections": selections,
        "plugins": plugins,
        "modules_without_guards": unguarded,
    }
    return issues, facts


def _prepare(
    root: Path, work: Path
) -> tuple[list[BoundaryIssue], list[Planned], dict[str, dict[str, object]], list[str]]:
    """Export the index once, refuse drift, and plan everything from that one snapshot."""
    snapshot = work / "snapshot"
    exported = export_index(root, snapshot)
    if exported is not None:
        return [exported], [], {}, []
    drift = _drift(root, snapshot)
    if drift:
        return drift, [], {}, []
    inputs = _inputs(snapshot)
    if isinstance(inputs, BoundaryIssue):
        return [inputs], [], {}, []
    modules, equivalents = inputs
    issues, unguarded = _inventory(snapshot, root, [str(module["path"]) for module in modules])
    planned_issues, planned = _plan(snapshot, modules)
    issues.extend(planned_issues)
    if not planned:
        issues.append(BoundaryIssue("mutants", "no_mutants"))
    issues.extend(_stale(planned, equivalents))
    return issues, planned, equivalents, unguarded


GIT = "/usr/bin/git"
MANIFEST_VERSION = 1


def _git(root: Path, *arguments: str) -> str | None:
    """Return a Git query's output, or None when Git cannot answer."""
    try:
        returncode, output = run_child([GIT, *arguments], cwd=root, timeout=300)
    except ChildUnavailableError:
        return None
    return output.decode("utf-8").strip() if returncode == 0 else None


def _identity(root: Path) -> dict[str, str | None] | BoundaryIssue:
    """Return the index tree the run is bound to and the revision; a repository without commits has none."""
    tree = _git(root, "write-tree")
    if tree is None:
        return BoundaryIssue("git", "git_query_unavailable", 3)
    return {"revision": _git(root, "rev-parse", "--verify", "-q", "HEAD"), "index_tree": tree}


def run_mutation(
    root: Path, *, python: Path | None = None, workers: int | None = None
) -> tuple[tuple[BoundaryIssue, ...], dict[str, object]]:
    """Run every mutant of every expected module and classify the outcomes.

    The index tree is pinned and exported once; a tracked file whose checkout bytes differ from
    it is refused, and inventory, plan, baselines and mutants all use that snapshot. After the
    run, the index tree and the checkout are checked again; any change refuses the result.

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
        Every diagnosis, and the per-mutant report with its versioned evidence manifest.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (BoundaryIssue("invocation", "invalid_root", 4),), {}
    root = admitted
    interpreter = root / PYTHON if python is None else python
    base = outside_temporary(root)
    if isinstance(base, BoundaryIssue):
        return (base,), {}
    before = _tree_digest(root)
    if isinstance(before, BoundaryIssue):
        return (before,), {}
    identity = _identity(root)
    if isinstance(identity, BoundaryIssue):
        return (identity,), {}
    with tempfile.TemporaryDirectory(prefix="guard-mutation-", dir=base) as temporary:
        work = Path(temporary)
        issues, planned, equivalents, unguarded = _prepare(root, work)
        if issues:
            return tuple(issues), {}
        snapshot_sha256 = _snapshot_digest(work / "snapshot")
        baselines = _baselines(interpreter, work, planned)
        if isinstance(baselines, BoundaryIssue):
            return (baselines,), {}
        results = _execute(interpreter, work, workers, planned)
        after = _drift(root, work / "snapshot")
    issues, facts = _report(results, baselines, equivalents, unguarded)
    facts.update(
        manifest_version=MANIFEST_VERSION,
        revision=identity["revision"],
        index_tree=identity["index_tree"],
        snapshot_sha256=snapshot_sha256,
        tool_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        interpreter=str(interpreter),
    )
    issues.extend(after)
    if _tree_digest(root) != before or _identity(root) != identity:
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
