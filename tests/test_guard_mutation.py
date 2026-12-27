# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — guard mutation behaviour
"""Mutate a small real package and prove that weak tests, errors and drift fail the gate.

The fixture package has two guards and thirteen mutants. Its strong tests kill every one;
its weak tests are the negative control that the gate must refuse.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

import pytest

import guard_mutation
from guard_mutation import enumerate_guards, generate_mutants, main, run_mutation
from wheel_boundary import BoundaryIssue

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "guard_mutation.py"
PYTHON = Path(sys.executable)
MODULE = """def check(value: int) -> str:
    if value < 0:
        raise ValueError("negative")
    if value > 10 and value != 99:
        return "big"
    return "ok"
"""
STRONG = """import pytest
from pkg.mod import check


def test_check() -> None:
    with pytest.raises(ValueError):
        check(-1)
    assert [check(v) for v in (0, 9, 10, 11, 99)] == ["ok", "ok", "ok", "big", "ok"]
"""
WEAK = """import pytest
from pkg.mod import check


def test_check() -> None:
    with pytest.raises(ValueError):
        check(-5)
    assert check(50) == "big"
"""
EXPECTED = [
    {"function": "check", "kind": "raise", "count": 1},
    {"function": "check", "kind": "return", "count": 1},
]


def make_repository(
    root: Path,
    tests: str = STRONG,
    *,
    guards: Any = None,
    equivalents: Any = None,
    module: str = MODULE,
) -> Path:
    """Create a small committed-index package with its expectations and allowlist."""
    files = {
        "pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["src"]\ntestpaths = ["tests"]\n',
        "src/pkg/__init__.py": "",
        "src/pkg/mod.py": module,
        "tests/test_mod.py": tests,
        guard_mutation.EXPECTATIONS: json.dumps(
            {
                "modules": [
                    {
                        "path": "src/pkg/mod.py",
                        "tests": ["tests/test_mod.py"],
                        "guards": EXPECTED if guards is None else guards,
                    }
                ]
            }
        ),
        guard_mutation.EQUIVALENTS: json.dumps(
            {"equivalents": [] if equivalents is None else equivalents}
        ),
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["/usr/bin/git", "init", "-q", "-b", "main"], cwd=root, check=True, timeout=300)
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=root, check=True, timeout=300)
    return root


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """Name a fixture repository; the caller's temporary base always lies outside it."""
    return tmp_path / "repository"


class GitGoesAway:
    """Let the real Git of one repository work for ``allowed`` processes, then act and break it.

    The repository's configuration includes a named pipe, so every Git process waits there until
    this class answers it. The first ``allowed`` processes read an empty include. While the next one
    waits, ``act`` runs once; that process and all later ones then read an invalid configuration
    and fail, unless ``act`` alone is wanted (``broken`` false). Nothing of the tool is replaced.
    """

    def __init__(
        self,
        root: Path,
        allowed: int,
        act: Callable[[], object] | None = None,
        *,
        broken: bool = True,
    ) -> None:
        self.pipe = root.parent / f"{root.name}-git-include"
        self.allowed, self.act, self.broken = allowed, act, broken
        self.processes: list[str] = []
        self.stopped = threading.Event()
        os.mkfifo(self.pipe)
        with (root / ".git" / "config").open("a", encoding="utf-8") as config:
            config.write(f"[include]\n\tpath = {self.pipe}\n")
        self.children = Path(f"/proc/self/task/{threading.get_native_id()}/children")
        self.server = threading.Thread(target=self._serve)

    def _serve(self) -> None:
        while True:
            # A Git process that already failed may close the pipe before it is answered again.
            with suppress(BrokenPipeError), self.pipe.open("wb", buffering=0) as answer:
                if self.stopped.is_set():
                    return
                self.processes += [
                    child
                    for child in self.children.read_text().split()
                    if child not in self.processes
                ]
                if len(self.processes) > self.allowed:
                    act, self.act = self.act, None
                    if act is not None:
                        act()
                    if self.broken:
                        answer.write(b"[broken\n")

    def __enter__(self) -> GitGoesAway:
        """Start answering the repository's Git processes."""
        self.server.start()
        return self

    def __exit__(self, *_: object) -> None:
        """Release a waiting server and end it."""
        self.stopped.set()
        reader = os.open(self.pipe, os.O_RDONLY | os.O_NONBLOCK)
        self.server.join(timeout=300)
        os.close(reader)
        assert not self.server.is_alive()


def _run_mutation(root: Path, **keywords: Any) -> tuple[tuple[BoundaryIssue, ...], dict[str, Any]]:
    """Run the gate and give its facts the loose type the assertions read them with."""
    issues, facts = run_mutation(root, **keywords)
    return issues, cast(dict[str, Any], facts)


def _codes(result: tuple[tuple[BoundaryIssue, ...], dict[str, object]]) -> set[str]:
    return {issue.code for issue in result[0]}


def test_enumeration_and_operators() -> None:
    """Number guards per scope and derive every operator family."""
    source = """
if FLAG:
    raise SystemExit
class Box:
    def get(self, items, key):
        for item in items:
            if item in key or not item:
                continue
            if item not in key and item >= 3:
                break
        def inner():
            if key <= 2:
                return 1
            if key:
                key.clear()
            if key is None:
                return 0
        return inner
"""
    guards = enumerate_guards(source)
    assert [(g.function, g.kind, g.ordinal) for g in guards] == [
        ("<module>", "raise", 0),
        ("Box.get", "continue", 0),
        ("Box.get", "break", 1),
        ("Box.get.inner", "return", 0),
        ("Box.get.inner", "return", 1),
    ]
    operators = [mutant.operator for mutant in generate_mutants("m.py", source)]
    assert operators == [
        "remove",
        "remove",
        "compare0.0:In->NotIn",
        "boolop0:Or->And",
        "remove",
        "compare0.0:NotIn->In",
        "compare1.0:GtE->Gt",
        "literal1.0:+1",
        "literal1.0:-1",
        "boolop0:And->Or",
        "remove",
        "compare0.0:LtE->Lt",
        "literal0.0:+1",
        "literal0.0:-1",
        "remove",
    ]
    mutants = {
        mutant.operator + str(mutant.line): mutant.source
        for mutant in generate_mutants("m.py", source)
    }
    assert "if False:\n    raise SystemExit" in mutants["remove2"]
    assert "if item not in key or not item:" in mutants["compare0.0:In->NotIn7"]
    assert "if item in key and not item:" in mutants["boolop0:Or->And7"]
    assert "item >= 4" in mutants["literal1.0:+19"]
    assert "key < 2" in mutants["compare0.0:LtE->Lt12"]


def test_strong_tests_kill_every_mutant(outside: Path) -> None:
    """Pass when every mutant is killed, with the default worker count."""
    issues, facts = _run_mutation(make_repository(outside), python=PYTHON)
    assert issues == ()
    assert facts["mutants"] == 12
    assert facts["outcomes"] == {"KILLED": 12}
    assert len(str(facts["report_sha256"])) == 64


def test_negative_control_weak_tests_fail_the_gate(outside: Path) -> None:
    """Refuse surviving mutants of deliberately weak tests."""
    issues, facts = _run_mutation(make_repository(outside, WEAK), python=PYTHON, workers=4)
    assert {issue.code for issue in issues} == {"mutant_survived"}
    outcomes = facts["outcomes"]
    assert isinstance(outcomes, dict)
    assert outcomes["SURVIVED"] >= 1


def test_reviewed_equivalent_is_accepted(outside: Path) -> None:
    """Accept a survivor only through a reviewed allowlist entry."""
    without_ten = STRONG.replace("(0, 9, 10, 11, 99)", "(0, 9, 11, 99)").replace(
        '"ok", "ok", "ok", "big"', '"ok", "ok", "big"'
    )
    survivor = "src/pkg/mod.py::check#1::compare0.0:Gt->GtE"
    allow = [_entry(survivor, "check(10) is untested here")]
    issues, facts = _run_mutation(
        make_repository(outside, without_ten, equivalents=allow), python=PYTHON, workers=4
    )
    report = facts["report"]
    assert isinstance(report, list)
    assert {entry["outcome"] for entry in report if entry["mutant_id"] == survivor} == {
        "EQUIVALENT"
    }
    assert not [issue for issue in issues if issue.path == survivor]


def test_baseline_failure_and_unavailable_interpreter(outside: Path) -> None:
    """Refuse a failing unmutated suite and an interpreter that cannot start."""
    failing = STRONG.replace('"big", "ok"]', '"big", "big"]')
    assert _codes(run_mutation(make_repository(outside, failing), python=PYTHON)) == {
        "baseline_failed"
    }
    assert _codes(run_mutation(outside, python=outside / "absent-python")) == {"baseline_failed"}


@pytest.mark.parametrize(
    ("guards", "code"),
    [
        ([{"function": "check", "kind": "raise", "count": 1}], "guard_expectations_differ"),
        ([{"function": "check", "kind": "raise", "count": 0}], "guard_expectations_differ"),
        (["check"], "guard_expectations_differ"),
        ("check", "expectations_invalid"),
    ],
)
def test_expectation_mismatch_is_refused(outside: Path, guards: Any, code: str) -> None:
    """Refuse guards that differ from the hand-written expectations."""
    assert _codes(run_mutation(make_repository(outside, guards=guards), python=PYTHON)) == {code}


def test_no_guards_is_a_vacuous_run(outside: Path) -> None:
    """Refuse a run with no mutants at all."""
    plain = "def check(value: int) -> str:\n    return 'ok'\n"
    repository = make_repository(
        outside, "def test_nothing() -> None:\n    pass\n", guards=[], module=plain
    )
    assert _codes(run_mutation(repository, python=PYTHON)) == {"no_mutants"}


def _stage(root: Path) -> None:
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=root, check=True, timeout=300)


def _write(root: Path, name: str, value: object) -> None:
    """Write a fixture file and stage it, so that the index the gate uses holds it."""
    (root / name).write_text(json.dumps(value), encoding="utf-8")
    _stage(root)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _entry(mutant_id: str, justification: str = "fixture", module: str = MODULE) -> dict[str, str]:
    """Return an allowlist entry bound to the mutant's id and both digests."""
    (mutant,) = [m for m in generate_mutants("src/pkg/mod.py", module) if m.mutant_id == mutant_id]
    return {
        "mutant_id": mutant_id,
        "justification": justification,
        "reviewer": "fixture",
        "source_sha256": _digest(module),
        "mutant_sha256": _digest(mutant.source),
    }


@pytest.mark.parametrize(
    ("name", "value", "code"),
    [
        (guard_mutation.EXPECTATIONS, {"modules": []}, "expectations_invalid"),
        (
            guard_mutation.EXPECTATIONS,
            {"modules": [{"path": "src/pkg/mod.py", "tests": [], "guards": []}]},
            "expectations_invalid",
        ),
        (guard_mutation.EXPECTATIONS, [], "expectations_invalid"),
        (guard_mutation.EQUIVALENTS, {"equivalents": {}}, "equivalents_invalid"),
        (
            guard_mutation.EQUIVALENTS,
            {"equivalents": [{"mutant_id": "x", "justification": " ", "reviewer": "r"}]},
            "equivalents_invalid",
        ),
        (
            guard_mutation.EQUIVALENTS,
            {"equivalents": [{"mutant_id": "x", "justification": "j", "reviewer": "r"}]},
            "equivalents_invalid",
        ),
        (
            guard_mutation.EQUIVALENTS,
            {
                "equivalents": [
                    {
                        "mutant_id": "x",
                        "justification": "j",
                        "reviewer": "r",
                        "source_sha256": "0" * 64,
                        "mutant_sha256": "0" * 64,
                    }
                ]
            },
            "equivalent_unknown",
        ),
        (guard_mutation.EQUIVALENTS, [], "equivalents_invalid"),
    ],
)
def test_invalid_inputs_are_refused(outside: Path, name: str, value: object, code: str) -> None:
    """Refuse malformed expectations, malformed allowlists and stale allowlist entries."""
    repository = make_repository(outside)
    _write(repository, name, value)
    assert _codes(run_mutation(repository, python=PYTHON)) == {code}


def test_unavailable_inputs(outside: Path) -> None:
    """Report missing inputs and a missing module as unavailable."""
    repository = make_repository(outside)
    (repository / guard_mutation.EQUIVALENTS).unlink()
    assert _codes(run_mutation(repository, python=PYTHON)) == {"worktree_differs_from_index"}
    _stage(repository)
    assert _codes(run_mutation(repository, python=PYTHON)) == {"mutation_inputs_unavailable"}
    _write(repository, guard_mutation.EQUIVALENTS, {"equivalents": []})
    (repository / "src/pkg/mod.py").unlink()
    _stage(repository)
    assert _codes(run_mutation(repository, python=PYTHON)) == {"module_unavailable", "no_mutants"}


WALRUS = """def check(value):
    if (found := value > 3):
        return "big"

    def inner():
        nonlocal found
        found = False

    inner()
    return "small"
"""


def test_a_mutant_that_does_not_compile_is_an_error(outside: Path) -> None:
    """Count as an error a mutant whose syntax tree parses but whose module cannot be compiled.

    Removing this condition removes the only binding of the name that ``nonlocal`` needs.
    """
    tests = (
        "from pkg.mod import check\n\n\ndef test_check() -> None:\n"
        "    assert check(4) == 'big' and check(3) == 'small' and check(5) == 'big'\n"
    )
    guards = [{"function": "check", "kind": "return", "count": 1}]
    repository = make_repository(outside, tests, module=WALRUS, guards=guards)
    issues, facts = _run_mutation(repository, python=PYTHON, workers=2)
    outcomes = {row["mutant_id"].rsplit("::", 1)[1]: row["outcome"] for row in facts["report"]}
    assert outcomes["remove"] == "ERROR"
    assert {"KILLED"} == {value for name, value in outcomes.items() if name != "remove"}
    assert _codes((issues, facts)) == {"mutant_error"}


def test_a_copy_that_cannot_be_made_is_never_a_kill(outside: Path) -> None:
    """Refuse a mutant, or a second module's baseline, whose folder the tests themselves occupy."""
    occupy = STRONG + (
        "\n\ndef test_occupy() -> None:\n    from pathlib import Path\n\n"
        "    (Path.cwd().parent / 'mutant-0').mkdir(exist_ok=True)\n"
    )
    issues, facts = _run_mutation(make_repository(outside, occupy), python=PYTHON)
    assert facts["outcomes"]["ERROR"] == 1
    assert _codes((issues, facts)) == {"mutant_error"}
    shutil.rmtree(outside)
    repository = make_repository(outside, occupy.replace("mutant-0", "baseline-1"))
    (repository / "src/pkg/other.py").write_text(MODULE, encoding="utf-8")
    other = STRONG.replace("pkg.mod", "pkg.other")
    (repository / "tests/test_other.py").write_text(other, encoding="utf-8")
    path = repository / guard_mutation.EXPECTATIONS
    expectations = json.loads(path.read_text(encoding="utf-8"))
    (entry,) = expectations["modules"]
    expectations["modules"].append(
        {**entry, "path": "src/pkg/other.py", "tests": ["tests/test_other.py"]}
    )
    _write(repository, guard_mutation.EXPECTATIONS, expectations)
    assert _codes(run_mutation(repository, python=PYTHON, workers=1)) == {"baseline_unavailable"}


def test_tests_that_change_the_checkout_refuse_the_result(outside: Path) -> None:
    """Refuse a run whose own tests rewrote a tracked file of the checkout it was started on."""
    change = STRONG + (
        "\n\ndef test_change() -> None:\n    from pathlib import Path\n\n"
        f"    Path({str(outside / 'src/pkg/__init__.py')!r}).write_text('CHANGED = 1\\n')\n"
    )
    issues, facts = _run_mutation(make_repository(outside, change), python=PYTHON)
    assert _codes((issues, facts)) == {"working_tree_changed", "worktree_differs_from_index"}
    assert set(facts["outcomes"]) == {"KILLED"}


def test_a_deleted_tracked_file_is_refused(outside: Path) -> None:
    """Digest a tracked file that is gone as absent, and refuse the checkout that lacks it."""
    repository = make_repository(outside)
    (repository / "tests/test_mod.py").unlink()
    assert run_mutation(repository, python=PYTHON) == (
        (BoundaryIssue("tests/test_mod.py", "worktree_differs_from_index"),),
        {},
    )


def test_refusals_before_running(outside: Path) -> None:
    """Refuse an invalid root, an inside temporary base, an unreadable index and a failed export."""
    assert _codes(run_mutation(Path("bad\0root"), python=PYTHON)) == {"invalid_root"}
    base = Path(tempfile.gettempdir()).resolve()
    assert _codes(run_mutation(base, python=PYTHON)) == {"temporary_inside_checkout"}
    repository = make_repository(outside)
    (repository / ".gitattributes").write_text("*.toml filter=absent\n", encoding="utf-8")
    _stage(repository)
    with (repository / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write('[filter "absent"]\n\tclean = cat\n\tsmudge = false\n\trequired = true\n')
    assert run_mutation(repository, python=PYTHON) == (
        (BoundaryIssue("git", "export_failed"),),
        {},
    )
    shutil.rmtree(repository / ".git")
    (repository / ".git").write_text("gitdir: /nonexistent\n", encoding="utf-8")
    assert _codes(run_mutation(repository, python=PYTHON)) == {"git_query_unavailable"}


def _report(arguments: list[str]) -> tuple[int, dict[str, Any]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    return code, json.loads(stream.getvalue())


@pytest.mark.parametrize(
    ("arguments", "code"), [(["--root"], "invalid_arguments"), (["--unknown"], "unknown_arguments")]
)
def test_invalid_invocations(arguments: list[str], code: str) -> None:
    """Report invalid and unknown arguments as invalid invocations."""
    assert _report(arguments) == (
        4,
        {
            "gate": "guard_mutation",
            "status": "invalid",
            "reasons": [{"path": "invocation", "code": code}],
        },
    )


def test_command_reports_a_survivor_and_a_closed_stream(outside: Path) -> None:
    """Report a real survivor through the command, and a report that cannot be written."""
    repository = make_repository(outside, WEAK)
    (repository / ".venv").symlink_to(ROOT / ".venv")
    stream = io.StringIO()
    assert main(["--root", str(repository), "--json"], output=stream) == 2
    document = json.loads(stream.getvalue())
    assert document["status"] == "refused"
    assert "mutant_survived" in {reason["code"] for reason in document["reasons"]}
    closed = io.StringIO()
    closed.close()
    assert main(["--root", str(outside.parent)], output=closed) == 3
    assert main(["--unknown"], output=closed) == 4


def test_command_runs_as_a_real_process() -> None:
    """Run the tool as a script in a child process under coverage."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(ROOT / "tools" / "guard_mutation.py"),
            "--unknown",
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 4, result.stderr
    assert json.loads(result.stdout)["status"] == "invalid"


# Requalification controls: each one is a way a weaker gate would certify an untested guard.

SECOND = """def other(value: int) -> str:
    if value < 0:
        return "negative"
    return "ok"
"""
SECOND_TESTS = """from pkg.other import other


def test_other() -> None:
    assert other(-1) == "negative"
    assert other(0) == "ok"
"""
SECOND_MODULE: dict[str, object] = {
    "path": "src/pkg/other.py",
    "tests": ["tests/test_other.py"],
    "guards": [{"function": "other", "kind": "return", "count": 1}],
}


def _two_modules(root: Path, *, listed: list[dict[str, object]], extra: dict[str, str]) -> Path:
    repository = make_repository(root)
    (repository / "src/pkg/other.py").write_text(SECOND, encoding="utf-8")
    (repository / "tests/test_other.py").write_text(SECOND_TESTS, encoding="utf-8")
    for name, text in extra.items():
        (repository / name).write_text(text, encoding="utf-8")
    first = {"path": "src/pkg/mod.py", "tests": ["tests/test_mod.py"], "guards": EXPECTED}
    _write(repository, guard_mutation.EXPECTATIONS, {"modules": [first, *listed]})
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=repository, check=True, timeout=300)
    return repository


def test_every_selection_passes_alone_and_names_unguarded_modules(outside: Path) -> None:
    """Pass two independent selections and report a tracked module without guards."""
    repository = _two_modules(
        outside, listed=[SECOND_MODULE], extra={"src/pkg/plain.py": "VALUE = 1\n"}
    )
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=repository, check=True, timeout=300)
    issues, facts = _run_mutation(repository, python=PYTHON, workers=4)
    assert issues == ()
    assert facts["outcomes"] == {"KILLED": 16}
    assert facts["modules_without_guards"] == ["src/pkg/__init__.py", "src/pkg/plain.py"]
    assert [
        {k: row[k] for k in ("module", "tests", "collected")} for row in facts["selections"]
    ] == [
        {
            "module": "src/pkg/mod.py",
            "tests": ["tests/test_mod.py"],
            "collected": ["tests/test_mod.py::test_check"],
        },
        {
            "module": "src/pkg/other.py",
            "tests": ["tests/test_other.py"],
            "collected": ["tests/test_other.py::test_other"],
        },
    ]


def test_coupled_selection_is_refused_at_its_own_baseline(outside: Path) -> None:
    """Refuse a selection that passes only beside other tests, before any mutant runs."""
    coupled = """import pytest


@pytest.fixture
def needs_company(request: pytest.FixtureRequest) -> None:
    assert len(request.session.items) >= 2


@pytest.fixture(autouse=True)
def _company(needs_company: None) -> None:
    pass
"""
    repository = _two_modules(outside, listed=[SECOND_MODULE], extra={"tests/conftest.py": coupled})
    assert _codes(run_mutation(repository, python=PYTHON)) == {"baseline_failed"}


def test_omitted_and_duplicated_modules_are_refused(outside: Path) -> None:
    """Refuse a guarded module missing from the expectations and a module listed twice."""
    omitted = _two_modules(outside, listed=[], extra={})
    issues, facts = _run_mutation(omitted, python=PYTHON)
    assert [(issue.path, issue.code) for issue in issues] == [
        ("src/pkg/other.py", "module_not_expected")
    ]
    assert facts == {}
    shutil.rmtree(omitted)
    twice = _two_modules(outside, listed=[SECOND_MODULE, SECOND_MODULE], extra={})
    assert _codes(run_mutation(twice, python=PYTHON)) == {"module_duplicated"}


def test_unparsable_source_module_is_unavailable(outside: Path) -> None:
    """Report a tracked source module that cannot be parsed."""
    repository = make_repository(outside)
    (repository / "src/pkg/broken.py").write_text("def broken(:\n", encoding="utf-8")
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=repository, check=True, timeout=300)
    assert _codes(run_mutation(repository, python=PYTHON)) == {"module_unavailable"}


@pytest.mark.parametrize(
    "tests",
    [
        pytest.param(
            WEAK
            + """

@pytest.fixture
def tidy() -> Any:
    yield
    assert check(10) == "ok"


def test_teardown(tidy: None) -> None:
    pass
""",
            id="teardown-failure",
        ),
        pytest.param(
            WEAK
            + """

def test_skip() -> None:
    if check(10) == "big":
        pytest.skip("mutant")
""",
            id="new-skip",
        ),
        pytest.param(
            WEAK
            + """

@pytest.mark.parametrize("case", ["big"] if check(10) == "big" else [])
def test_collection(case: str) -> None:
    pass
""",
            id="changed-collection",
        ),
    ],
)
def test_side_effects_of_a_mutant_are_errors_never_kills(outside: Path, tests: str) -> None:
    """Classify a teardown failure, a new skip and a changed collection as errors."""
    tests = tests.replace("import pytest\n", "from typing import Any\n\nimport pytest\n", 1)
    repository = make_repository(outside, tests)
    issues, facts = _run_mutation(repository, python=PYTHON, workers=4)
    report = facts["report"]
    assert isinstance(report, list)
    boundary = [entry for entry in report if entry["mutant_id"].endswith("compare0.0:Gt->GtE")]
    assert [entry["outcome"] for entry in boundary] == ["ERROR"]
    assert "mutant_error" in {issue.code for issue in issues}


def _rec(code: int, records: list[object], tmp_path: Path) -> guard_mutation.Run | None:
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return guard_mutation._read_run(code, path)


def _phase(name: str, when: str, outcome: str = "passed") -> dict[str, str]:
    return {"event": "phase", "id": name, "when": when, "outcome": outcome}


SOURCE_SHA = "a" * 64
MUTANT_SHA = "b" * 64
COLLECTED = {"event": "collected", "ids": ["a", "b"], "deselected": []}
ENVIRONMENT = {
    "event": "environment",
    "plugins": ["pytest-x==1"],
    "registered": ["main"],
    "options": {"args": []},
    "python": "3.13",
}
CASE_A = [_phase("a", w) for w in ("setup", "call", "teardown")]
CASE_B = [_phase("b", w) for w in ("setup", "call", "teardown")]
FAIL_A = [CASE_A[0], _phase("a", "call", "failed"), CASE_A[2]]


def _end(target: str | None, status: int) -> list[dict[str, object]]:
    return [
        {"event": "target", "sha256": target, "registered": ["main"]},
        {"event": "finished", "status": status},
    ]


# The ten event-protocol cases of the independent review, in this record format.
PROTOCOL: list[tuple[str, int, list[object], str]] = [
    ("complete", 0, [COLLECTED, ENVIRONMENT, *CASE_A, *CASE_B, *_end(MUTANT_SHA, 0)], "SURVIVED"),
    ("kill", 1, [COLLECTED, ENVIRONMENT, *FAIL_A, *CASE_B, *_end(MUTANT_SHA, 1)], "KILLED"),
    (
        "missing_finish",
        1,
        [COLLECTED, ENVIRONMENT, *FAIL_A, *CASE_B, *_end(MUTANT_SHA, 1)][:-1],
        "ERROR",
    ),
    ("wrong_status", 1, [COLLECTED, ENVIRONMENT, *FAIL_A, *CASE_B, *_end(MUTANT_SHA, 0)], "ERROR"),
    (
        "missing_teardown",
        1,
        [COLLECTED, ENVIRONMENT, *FAIL_A[:2], *CASE_B, *_end(MUTANT_SHA, 1)],
        "ERROR",
    ),
    (
        "missing_prefix",
        1,
        [
            COLLECTED,
            ENVIRONMENT,
            CASE_B[0],
            _phase("b", "call", "failed"),
            CASE_B[2],
            *_end(MUTANT_SHA, 1),
        ],
        "ERROR",
    ),
    (
        "duplicate_call",
        0,
        [COLLECTED, ENVIRONMENT, *CASE_A, CASE_B[0], CASE_B[0], CASE_B[2], *_end(MUTANT_SHA, 0)],
        "ERROR",
    ),
    ("wrong_order", 0, [COLLECTED, ENVIRONMENT, *CASE_B, *CASE_A, *_end(MUTANT_SHA, 0)], "ERROR"),
    (
        "trailing_array",
        0,
        [COLLECTED, ENVIRONMENT, *CASE_A, *CASE_B, *_end(MUTANT_SHA, 0), []],
        "ERROR",
    ),
    (
        "two_finishes",
        0,
        [
            COLLECTED,
            ENVIRONMENT,
            *CASE_A,
            *CASE_B,
            *_end(MUTANT_SHA, 0),
            {"event": "finished", "status": 0},
        ],
        "ERROR",
    ),
    (
        "not_the_mutant",
        1,
        [COLLECTED, ENVIRONMENT, *FAIL_A, *CASE_B, *_end(SOURCE_SHA, 1)],
        "ERROR",
    ),
    (
        "strict_xpass",
        1,
        [
            COLLECTED,
            ENVIRONMENT,
            CASE_A[0],
            _phase("a", "call", "xpass_strict"),
            CASE_A[2],
            *CASE_B,
            *_end(MUTANT_SHA, 1),
        ],
        "ERROR",
    ),
    (
        "new_skip",
        0,
        [
            COLLECTED,
            ENVIRONMENT,
            _phase("a", "setup", "skipped"),
            CASE_A[2],
            *CASE_B,
            *_end(MUTANT_SHA, 0),
        ],
        "ERROR",
    ),
    (
        "rewritten",
        1,
        [
            COLLECTED,
            ENVIRONMENT,
            CASE_A[0],
            _phase("a", "call", "rewritten"),
            CASE_A[2],
            *CASE_B,
            *_end(MUTANT_SHA, 1),
        ],
        "ERROR",
    ),
    (
        "plugin_drift",
        0,
        [
            COLLECTED,
            {**ENVIRONMENT, "registered": ["main", "conditional"]},
            *CASE_A,
            *CASE_B,
            *_end(MUTANT_SHA, 0),
        ],
        "ERROR",
    ),
    (
        "deselected",
        0,
        [{**COLLECTED, "deselected": ["c"]}, ENVIRONMENT, *CASE_A, *CASE_B, *_end(MUTANT_SHA, 0)],
        "ERROR",
    ),
    (
        "call_after_skipped_setup",
        0,
        [
            COLLECTED,
            ENVIRONMENT,
            _phase("a", "setup", "skipped"),
            CASE_A[1],
            CASE_A[2],
            *CASE_B,
            *_end(MUTANT_SHA, 0),
        ],
        "ERROR",
    ),
]


@pytest.mark.parametrize(
    ("name", "code", "records", "expected"), PROTOCOL, ids=[c[0] for c in PROTOCOL]
)
def test_event_protocol_and_classification(
    tmp_path: Path, name: str, code: int, records: list[object], expected: str
) -> None:
    """Classify only a complete, ordered record; every protocol fault is an error, never a kill."""
    reference = _rec(0, [COLLECTED, ENVIRONMENT, *CASE_A, *CASE_B, *_end(SOURCE_SHA, 0)], tmp_path)
    assert reference is not None and guard_mutation.baseline_admitted(reference, SOURCE_SHA)
    assert guard_mutation.classify(_rec(code, records, tmp_path), reference, MUTANT_SHA) == expected


@pytest.mark.parametrize(
    "line",
    [
        '{"event": "collected", "ids": ["a"], "ids": ["b"]}',
        '{"event": "other"}',
        '{"event": "phase", "id": "a"}',
        '{"event": "collected", "ids": ["a", "a"], "deselected": []}',
        '{"event": "collected", "ids": [1], "deselected": []}',
    ],
)
def test_malformed_records_are_incomplete(tmp_path: Path, line: str) -> None:
    """Refuse duplicate keys, unknown events, missing fields and a malformed collection."""
    path = tmp_path / "events.jsonl"
    rest = [ENVIRONMENT, *CASE_A, *_end(SOURCE_SHA, 0)]
    path.write_text(line + "\n" + "".join(json.dumps(r) + "\n" for r in rest), encoding="utf-8")
    run = guard_mutation._read_run(0, path)
    assert run is not None and not run.complete


def test_malformed_values_are_incomplete(tmp_path: Path) -> None:
    """Refuse an unknown phase, a non-string plugin list, a non-integer status and a stray phase."""
    variants: list[list[object]] = [
        [
            {"event": "collected", "ids": ["a"], "deselected": []},
            ENVIRONMENT,
            _phase("a", "other"),
            *_end(SOURCE_SHA, 0),
        ],
        [
            {"event": "collected", "ids": ["a"], "deselected": []},
            {**ENVIRONMENT, "plugins": [1]},
            *CASE_A,
            *_end(SOURCE_SHA, 0),
        ],
        [
            {"event": "collected", "ids": ["a"], "deselected": []},
            ENVIRONMENT,
            *CASE_A,
            {"event": "target", "sha256": 1, "registered": []},
            {"event": "finished", "status": 0},
        ],
        [
            {"event": "collected", "ids": ["a"], "deselected": []},
            ENVIRONMENT,
            *CASE_A,
            *CASE_B,
            *_end(SOURCE_SHA, 0),
        ],
        [
            {"event": "collected", "ids": "a", "deselected": []},
            ENVIRONMENT,
            *CASE_A,
            *_end(SOURCE_SHA, 0),
        ],
        [
            {"event": "collected", "ids": ["a"], "deselected": []},
            {**ENVIRONMENT, "plugins": "x"},
            *CASE_A,
            *_end(SOURCE_SHA, 0),
        ],
    ]
    one = {"event": "collected", "ids": ["a"], "deselected": []}
    variants += [
        [one, {**ENVIRONMENT, "registered": "x"}, *CASE_A, *_end(SOURCE_SHA, 0)],
        [
            one,
            ENVIRONMENT,
            *CASE_A,
            {"event": "target", "sha256": SOURCE_SHA, "registered": "x"},
            {"event": "finished", "status": 0},
        ],
        [one, {**ENVIRONMENT, "options": []}, *CASE_A, *_end(SOURCE_SHA, 0)],
        [
            one,
            ENVIRONMENT,
            {"event": "phase", "id": 1, "when": "setup", "outcome": "passed"},
            *_end(SOURCE_SHA, 0),
        ],
    ]
    for records in variants:
        run = _rec(0, records, tmp_path)
        assert run is not None and not run.complete


def test_unreadable_record_and_plugin_failure(tmp_path: Path) -> None:
    """Treat an unreadable record and a plugin that cannot be written as no run at all."""
    (tmp_path / "events.jsonl").write_bytes(b"\xff")
    assert guard_mutation._read_run(0, tmp_path / "events.jsonl") is None
    assert guard_mutation._read_run(0, tmp_path / "absent.jsonl") is None
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "plugin").write_text("not a folder", encoding="utf-8")
    assert guard_mutation._run_tests(PYTHON, tmp_path, ["t.py"], tmp_path / "work", "m.py") is None


@pytest.mark.parametrize(
    ("records", "code", "admitted"),
    [
        ([COLLECTED, ENVIRONMENT, *CASE_A, *CASE_B, *_end(SOURCE_SHA, 0)], 0, True),
        ([COLLECTED, ENVIRONMENT, *CASE_A, *CASE_B, *_end(None, 0)], 0, False),
        ([COLLECTED, ENVIRONMENT, *CASE_A, *CASE_B, *_end(MUTANT_SHA, 0)], 0, False),
        (
            [
                COLLECTED,
                ENVIRONMENT,
                _phase("a", "setup", "skipped"),
                CASE_A[2],
                _phase("b", "setup", "skipped"),
                CASE_B[2],
                *_end(SOURCE_SHA, 0),
            ],
            0,
            False,
        ),
        ([COLLECTED, ENVIRONMENT, *FAIL_A, *CASE_B, *_end(SOURCE_SHA, 1)], 1, False),
        (
            [
                {"event": "collected", "ids": [], "deselected": []},
                ENVIRONMENT,
                *_end(SOURCE_SHA, 5),
            ],
            5,
            False,
        ),
    ],
)
def test_baseline_admission(
    tmp_path: Path, records: list[object], code: int, admitted: bool
) -> None:
    """Admit only a complete passing run of the unmutated module with at least one passed call."""
    assert guard_mutation.baseline_admitted(_rec(code, records, tmp_path), SOURCE_SHA) is admitted
    assert guard_mutation.baseline_admitted(None, SOURCE_SHA) is False


# The real-runner scenarios of the independent review.
NOTED = """# package note
def check(value):
    if value:
        return 'yes'
    return 'no'
"""
NOTED_TEST = (
    "from pkg.mod import check\n\n\ndef test_guard() -> None:\n    assert check(False) == 'no'\n"
)
NOTED_GUARDS = [{"function": "check", "kind": "return", "count": 1}]


def _noted(root: Path, tests: str = NOTED_TEST, module: str = NOTED, **keywords: Any) -> Path:
    return make_repository(root, tests, module=module, guards=NOTED_GUARDS, **keywords)


def test_review_weak_and_strong(outside: Path) -> None:
    """Refuse the weak control's survivor; kill every mutant of the strong control."""
    assert "mutant_survived" in _codes(run_mutation(_noted(outside), python=PYTHON, workers=1))
    shutil.rmtree(outside)
    strong = NOTED_TEST + "    assert check(True) == 'yes'\n"
    issues, facts = _run_mutation(_noted(outside, strong), python=PYTHON, workers=1)
    assert issues == () and set(facts["outcomes"]) == {"KILLED"}


def test_review_index_mix_is_refused_before_planning(outside: Path) -> None:
    """Refuse a checkout whose module differs from the index instead of killing against it."""
    repository = _noted(outside, NOTED_TEST + "    assert check(True) == 'yes'\n")
    (repository / "src/pkg/mod.py").write_text(NOTED.replace("'no'", "'changed'"), encoding="utf-8")
    assert _codes(run_mutation(repository, python=PYTHON, workers=1)) == {
        "worktree_differs_from_index"
    }


def test_review_changed_source_fails_its_baseline(outside: Path) -> None:
    """Refuse a committed source its own tests reject, before any mutant."""
    repository = _noted(outside, module=NOTED.replace("'no'", "'changed'"))
    assert _codes(run_mutation(repository, python=PYTHON, workers=1)) == {"baseline_failed"}


def test_review_a_line_only_test_kills_nothing(outside: Path) -> None:
    """Keep comments and lines: a test that checks only a line number never kills a mutant."""
    line_only = "from pkg.mod import check\n\n\ndef test_guard() -> None:\n    assert check.__code__.co_firstlineno == 2\n"
    issues, facts = _run_mutation(_noted(outside, line_only), python=PYTHON, workers=1)
    assert "KILLED" not in facts["outcomes"]
    assert {issue.code for issue in issues} == {"mutant_survived"}
    shutil.rmtree(outside)
    normalized = _noted(outside, line_only, module=ast.unparse(ast.parse(NOTED)) + "\n")
    assert _codes(run_mutation(normalized, python=PYTHON, workers=1)) == {"baseline_failed"}


def test_review_inherited_options_and_skips_cannot_make_equivalents(outside: Path) -> None:
    """Ignore pytest options the caller's environment holds; refuse a wholly skipped selection."""
    strong = NOTED_TEST + "    assert check(True) == 'yes'\n"
    repository = _noted(outside, strong)
    (repository / ".venv").symlink_to(ROOT / ".venv")
    result = subprocess.run(
        [sys.executable, str(TOOL), "--root", str(repository), "--json"],
        cwd=ROOT,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTEST_ADDOPTS": "--collect-only",
            "PYTEST_PLUGINS": "absent_plugin",
        },
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert set(json.loads(result.stdout)["outcomes"]) == {"KILLED"}
    shutil.rmtree(outside)
    skipped = "import pytest\n\n\n@pytest.mark.skip(reason='missing dependency')\ndef test_guard() -> None:\n    pass\n"
    allow = [_entry(m.mutant_id, module=NOTED) for m in generate_mutants("src/pkg/mod.py", NOTED)]
    assert _codes(
        run_mutation(_noted(outside, skipped, equivalents=allow), python=PYTHON, workers=1)
    ) == {"baseline_failed"}


def test_review_strict_unexpected_pass_is_an_error(outside: Path) -> None:
    """Never count a strict unexpected pass, caused by the mutant through a marker, as a kill."""
    xpass = (
        "import pytest\n\nfrom pkg.mod import check\n\n\n"
        "def test_value() -> None:\n    assert check(False) == 'no'\n\n\n"
        "@pytest.mark.xfail(condition=check(True) != 'yes', strict=True, reason='known')\n"
        "def test_guard() -> None:\n    pass\n"
    )
    issues, facts = _run_mutation(_noted(outside, xpass), python=PYTHON, workers=1)
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == ["ERROR"]


def test_review_a_later_teardown_error_is_not_hidden(outside: Path) -> None:
    """Run every case without fail-fast, so that a teardown error after the failure is seen."""
    later = (
        "import pytest\n\nfrom pkg.mod import check\n\n\n"
        "def test_guard() -> None:\n    assert check(True) == 'yes'\n\n\n"
        "@pytest.fixture\ndef tidy() -> Any:\n    yield\n    assert check(True) == 'yes'\n\n\n"
        "def test_later(tidy: None) -> None:\n    pass\n"
    ).replace("import pytest\n", "from typing import Any\n\nimport pytest\n", 1)
    issues, facts = _run_mutation(_noted(outside, later), python=PYTHON, workers=1)
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == ["ERROR"]


def test_review_an_unimported_module_has_no_baseline(outside: Path) -> None:
    """Refuse a selection that never imports the module it is meant to test."""
    unrelated = "def test_guard() -> None:\n    assert True\n"
    assert _codes(run_mutation(_noted(outside, unrelated), python=PYTHON, workers=1)) == {
        "baseline_failed"
    }


def test_review_evidence_binds_each_verdict(outside: Path) -> None:
    """Report each verdict with its source, mutant and event digests and the failing case."""
    strong = NOTED_TEST + "    assert check(True) == 'yes'\n"
    issues, facts = _run_mutation(_noted(outside, strong), python=PYTHON, workers=1)
    row = facts["report"][0]
    assert row["source_sha256"] == _digest(NOTED) and row["isolated"] is True
    assert len(row["mutant_sha256"]) == len(row["events_sha256"]) == 64
    assert row["failing"] == ["tests/test_mod.py::test_guard"]
    assert len(facts["snapshot_sha256"]) == 64
    assert facts["selections"][0]["command"][-1] == "tests/test_mod.py"
    assert isinstance(facts["plugins"], list)


def test_a_stale_allowlist_entry_is_refused(outside: Path) -> None:
    """Refuse an allowlist entry whose recorded mutant digest is not the mutant's."""
    entry = _entry("src/pkg/mod.py::check#0::remove", module=NOTED)
    entry["mutant_sha256"] = "0" * 64
    assert _codes(run_mutation(_noted(outside, equivalents=[entry]), python=PYTHON, workers=1)) == {
        "equivalent_stale"
    }


# Two real conditions whose operator cannot be replaced as exactly one token: a line continuation
# inside ``not in``, and an ``or`` beside an ``and``, which as a second ``and`` would join it.
CONTINUED = "def check(value):\n    if value not \\\n        in 'ab':\n        return 'other'\n    return 'known'\n"
MIXED = "def check(a, b, c):\n    if a and b or c:\n        return 'yes'\n    return 'no'\n"


@pytest.mark.parametrize(
    ("source", "operator"),
    [(CONTINUED, "compare0.0:NotIn->In"), (MIXED, "boolop0:Or->And")],
    ids=["continued_operator", "joined_operator"],
)
def test_a_mutant_that_cannot_be_isolated_is_marked(source: str, operator: str) -> None:
    """Mark a mutant not isolated when no one-token replacement gives the intended tree."""
    mutants = {m.operator: m for m in generate_mutants("m.py", source)}
    assert not mutants[operator].isolated
    assert mutants["remove"].isolated


def test_a_mutant_that_is_not_isolated_is_an_error(outside: Path) -> None:
    """Count a mutant that is not isolated as an error, and spend no test run on it."""
    log = outside.parent / "runs.txt"
    tests = (
        "from pkg.mod import check\n\n\ndef test_check() -> None:\n"
        f"    with open({str(log)!r}, 'a') as log:\n        log.write('run\\n')\n"
        "    assert check('a') == 'known' and check('c') == 'other'\n"
    )
    guards = [{"function": "check", "kind": "return", "count": 1}]
    repository = make_repository(outside, tests, module=CONTINUED, guards=guards)
    issues, facts = _run_mutation(repository, python=PYTHON, workers=1)
    assert facts["outcomes"] == {"ERROR": 1, "KILLED": 1}
    assert _codes((issues, facts)) == {"mutant_error"}
    # One run of the unchanged module and one of the isolated mutant.
    assert log.read_text(encoding="utf-8") == "run\n" * 2


@pytest.mark.parametrize("allowed", [4, 5], ids=["drift_check", "module_discovery"])
def test_a_git_that_fails_during_the_run_is_unavailable(outside: Path, allowed: int) -> None:
    """Report Git unavailable when its configuration breaks after the index was exported."""
    repository = make_repository(outside)
    with GitGoesAway(repository, allowed) as git:
        assert _codes(run_mutation(repository, python=PYTHON)) == {"git_query_unavailable"}
    assert len(git.processes) == allowed + 1


# Real-runner cases of the second independent review.
HOOKED = (
    "from pkg.mod import check\n\n\ndef test_guard() -> None:\n    assert check(False) == 'no'\n"
)
REWRITE = """import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if call.when == "call" and call.excinfo is None:
        from pkg.mod import check

        if check(True) != "yes":
            report.outcome = "failed"
            report.longrepr = "policy report only"
"""
CONDITIONAL = """from pkg.mod import check


def pytest_configure(config):
    if check(True) != "yes":
        config.pluginmanager.register(object(), name="conditional")
"""


def _hooked(root: Path, conftest: str, **keywords: Any) -> Path:
    repository = _noted(root, HOOKED, **keywords)
    (repository / "tests/conftest.py").write_text(conftest, encoding="utf-8")
    _stage(repository)
    return repository


def _all_allowed() -> list[dict[str, str]]:
    return [_entry(m.mutant_id, module=NOTED) for m in generate_mutants("src/pkg/mod.py", NOTED)]


def test_review2_a_rewritten_report_is_never_a_kill(outside: Path) -> None:
    """Refuse a kill whose failed call raised nothing because a reporting hook rewrote it."""
    issues, facts = _run_mutation(_hooked(outside, REWRITE), python=PYTHON, workers=1)
    assert "KILLED" not in facts["outcomes"]
    assert "mutant_error" in {issue.code for issue in issues}


def test_review2_a_conditional_plugin_earns_no_exemption(outside: Path) -> None:
    """Never grant an exemption to a run whose registered plugins differ from the unmutated run."""
    repository = _hooked(outside, CONDITIONAL, equivalents=_all_allowed())
    issues, facts = _run_mutation(repository, python=PYTHON, workers=1)
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == ["ERROR"]


def test_review2_a_filtered_selection_has_no_baseline(outside: Path) -> None:
    """Refuse a selection that tracked options narrow, before any exemption is considered."""
    required = HOOKED + "\n\ndef test_required() -> None:\n    assert check(True) == 'yes'\n"
    repository = _noted(outside, required, equivalents=_all_allowed())
    with (repository / "pyproject.toml").open("a", encoding="utf-8") as stream:
        stream.write('addopts = "-k test_guard"\n')
    _stage(repository)
    assert _codes(run_mutation(repository, python=PYTHON, workers=1)) == {"baseline_failed"}


def test_review2_an_index_change_during_the_run_is_refused(outside: Path) -> None:
    """Refuse the result when the index changed during the run, even with the checkout restored."""
    module = outside / "src/pkg/mod.py"
    change = (
        NOTED_TEST
        + "    assert check(True) == 'yes'\n"
        + (
            "\n\ndef test_change() -> None:\n    import subprocess\n    from pathlib import Path\n\n"
            f"    module = Path({str(module)!r})\n    text = module.read_text()\n"
            "    module.write_text(text + '# new index\\n')\n"
            f"    subprocess.run(['/usr/bin/git', 'add', '-A'], cwd={str(outside)!r}, check=True)\n"
            "    module.write_text(text)\n"
        )
    )
    codes = _codes(run_mutation(_noted(outside, change), python=PYTHON, workers=1))
    assert module.read_text(encoding="utf-8") == NOTED
    assert "working_tree_changed" in codes


def test_review2_evidence_manifest(outside: Path) -> None:
    """Bind revision, index tree, tool, interpreter, each selection's command and environment."""
    strong = NOTED_TEST + "    assert check(True) == 'yes'\n"
    issues, facts = _run_mutation(_noted(outside, strong), python=PYTHON, workers=1)
    assert issues == ()
    assert facts["manifest_version"] == 1
    assert facts["revision"] is None and len(facts["index_tree"]) == 40
    assert len(facts["tool_sha256"]) == 64
    selection = facts["selections"][0]
    assert selection["command"][-1] == "tests/test_mod.py"
    assert len(selection["environment_sha256"]) == 64


def test_git_identity_unavailable(outside: Path) -> None:
    """Report an unavailable Git when the index tree cannot be read or the checkout moves away."""
    repository = _noted(outside)
    with GitGoesAway(repository, 1) as git:
        assert _codes(run_mutation(repository, python=PYTHON)) == {"git_query_unavailable"}
    assert len(git.processes) == 2
    shutil.rmtree(repository)
    git.pipe.unlink()
    repository = _noted(outside)
    away = outside.parent / "moved"
    with GitGoesAway(repository, 0, lambda: repository.rename(away), broken=False) as git:
        assert _codes(run_mutation(repository, python=PYTHON)) == {"git_query_unavailable"}
    assert len(git.processes) == 1


# Paired regressions of the third independent review.
SKIP_POLICY = """import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if call.when == "call" and report.skipped:
        report.outcome = "failed"
        report.longrepr = "skip disallowed by policy"
"""
LATE_PLUGIN = """from pkg.mod import check


def pytest_runtest_setup(item):
    if check(True) != "yes":
        item.config.pluginmanager.register(object(), name="late_conditional")
"""
SUBSET = """def pytest_collection_modifyitems(items):
    items[:] = [item for item in items if item.name != "test_required"]
"""


def test_review3_a_skip_rewritten_to_failure_is_never_a_kill(outside: Path) -> None:
    """Refuse a kill whose call only skipped and a hook reported it failed."""
    skipping = (
        HOOKED
        + "    if check(True) != 'yes':\n        import pytest\n\n        pytest.skip('not applicable')\n"
    )
    repository = _noted(outside, skipping)
    (repository / "tests/conftest.py").write_text(SKIP_POLICY, encoding="utf-8")
    _stage(repository)
    issues, facts = _run_mutation(repository, python=PYTHON, workers=1)
    assert "KILLED" not in facts["outcomes"]


def test_review3_a_plugin_registered_during_setup_earns_no_exemption(outside: Path) -> None:
    """Compare the plugins registered at the end of the session too, not only after collection."""
    issues, facts = _run_mutation(
        _hooked(outside, LATE_PLUGIN, equivalents=_all_allowed()), python=PYTHON, workers=1
    )
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == ["ERROR"]


def test_review3_a_silently_removed_case_has_no_baseline(outside: Path) -> None:
    """Refuse a selection whose collection hook drops a case without deselecting it."""
    required = HOOKED + "\n\ndef test_required() -> None:\n    assert check(True) == 'yes'\n"
    repository = _noted(outside, required, equivalents=_all_allowed())
    (repository / "tests/conftest.py").write_text(SUBSET, encoding="utf-8")
    _stage(repository)
    assert _codes(run_mutation(repository, python=PYTHON, workers=1)) == {"baseline_failed"}


# Paired regressions of the fourth independent review.
TEMPORARY = """from pkg.mod import check


def pytest_runtest_setup(item):
    if check(True) != "yes":
        item.config.pluginmanager.register(object(), name="during_case")


def pytest_runtest_teardown(item):
    if item.config.pluginmanager.hasplugin("during_case"):
        item.config.pluginmanager.unregister(name="during_case")
"""
OUTER = """import pytest


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_collection_modifyitems(items):
    items[:] = [item for item in items if item.name != "test_required"]
    yield
"""


def test_review4_a_standard_library_skip_rewritten_to_failure_is_never_a_kill(
    outside: Path,
) -> None:
    """Treat unittest.SkipTest as a skip: a hook reporting it failed earns no kill."""
    skipping = (
        HOOKED
        + "    if check(True) != 'yes':\n        from unittest import SkipTest\n\n        raise SkipTest('not applicable')\n"
    )
    repository = _noted(outside, skipping)
    (repository / "tests/conftest.py").write_text(SKIP_POLICY, encoding="utf-8")
    _stage(repository)
    issues, facts = _run_mutation(repository, python=PYTHON, workers=1)
    assert "KILLED" not in facts["outcomes"]


def test_review4_a_plugin_registered_only_for_a_while_earns_no_exemption(outside: Path) -> None:
    """Record every registration during the session, also one undone before it ends."""
    issues, facts = _run_mutation(
        _hooked(outside, TEMPORARY, equivalents=_all_allowed()), python=PYTHON, workers=1
    )
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == ["ERROR"]


def test_review4_a_case_dropped_by_an_outer_collection_wrapper_has_no_baseline(
    outside: Path,
) -> None:
    """Compare every collected item with the final roster, whatever order the wrappers run in."""
    required = HOOKED + "\n\ndef test_required() -> None:\n    assert check(True) == 'yes'\n"
    repository = _noted(outside, required, equivalents=_all_allowed())
    (repository / "tests/conftest.py").write_text(OUTER, encoding="utf-8")
    _stage(repository)
    assert _codes(run_mutation(repository, python=PYTHON, workers=1)) == {"baseline_failed"}


# Paired regressions of the fifth independent review.
def _registration(condition: str, observer: bool) -> str:
    """Return a conftest that registers a plugin and unregisters it at setup when ``condition`` holds."""
    plugin = "Observer()" if observer else "object()"
    observing = (
        "class Observer:\n    def pytest_runtest_call(self, item):\n        assert check(True) == 'yes'\n\n\n"
        if observer
        else ""
    )
    return (
        f"from pkg.mod import check\n\n\n{observing}def pytest_configure(config):\n"
        f"    config.pluginmanager.register({plugin}, name='case_observer')\n\n\n"
        f"def pytest_runtest_setup(item):\n    if {condition}:\n"
        "        item.config.pluginmanager.unregister(name='case_observer')\n"
    )


@pytest.mark.parametrize(
    ("condition", "observer", "expected"),
    [
        ("check(True) != 'yes'", False, "ERROR"),
        ("False", False, "EQUIVALENT"),
        ("check(True) != 'yes'", True, "ERROR"),
        ("False", True, "KILLED"),
    ],
    ids=["removed", "stable", "observer_removed", "observer_stable"],
)
def test_review5_a_plugin_unregistered_only_for_the_mutant_earns_no_exemption(
    outside: Path, condition: str, observer: bool, expected: str
) -> None:
    """Compare the ordered registrations and the active plugins at every phase and at the end."""
    issues, facts = _run_mutation(
        _hooked(outside, _registration(condition, observer), equivalents=_all_allowed()),
        python=PYTHON,
        workers=1,
    )
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == [expected]


# Paired regressions of the sixth independent review: the same plugin name with another definition.
IDENTITY = """import json
import math

from pkg.mod import check


class Observer:
    def pytest_runtest_call(self, item):
        assert check(True) == "yes"


class NoObserver:
    pass


def pytest_configure(config):
    config.pluginmanager.register({plugin}, name="case_observer")
"""


@pytest.mark.parametrize(
    ("plugin", "expected"),
    [
        ("NoObserver() if check(True) != 'yes' else Observer()", "ERROR"),
        ("Observer()", "KILLED"),
        ("json if check(True) != 'yes' else math", "ERROR"),
        ("math", "EQUIVALENT"),
    ],
    ids=["different_class", "same_class", "different_module", "same_module"],
)
def test_review6_a_plugin_name_bound_to_another_definition_earns_no_exemption(
    outside: Path, plugin: str, expected: str
) -> None:
    """Identify each plugin by its class, or its module and file, not by its name alone."""
    issues, facts = _run_mutation(
        _hooked(outside, IDENTITY.format(plugin=plugin), equivalents=_all_allowed()),
        python=PYTHON,
        workers=1,
    )
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == [expected]


# Paired regressions of the seventh independent review: an explicit numeric plugin name is a name.
LABELLED = """from pkg.mod import check


class Observer:
    def pytest_runtest_call(self, item):
        if item.config.pluginmanager.get_name(self) in ("101", "a"):
            assert check(True) == "yes"


def pytest_configure(config):
    config.pluginmanager.register(Observer(), name={identifier})
"""


@pytest.mark.parametrize(
    ("identifier", "expected"),
    [
        ("'102' if check(True) != 'yes' else '101'", "ERROR"),
        ("'101'", "KILLED"),
        ("None", "EQUIVALENT"),
        ("'b' if check(True) != 'yes' else 'a'", "ERROR"),
    ],
    ids=["numeric_change", "numeric_fixed", "automatic", "text_change"],
)
def test_review7_an_explicit_numeric_plugin_name_is_kept(
    outside: Path, identifier: str, expected: str
) -> None:
    """Treat only the name pytest derives from the object's id as anonymous."""
    issues, facts = _run_mutation(
        _hooked(outside, LABELLED.format(identifier=identifier), equivalents=_all_allowed()),
        python=PYTHON,
        workers=1,
    )
    removed = [row for row in facts["report"] if row["mutant_id"].endswith("::remove")]
    assert [row["outcome"] for row in removed] == [expected]


def test_a_condition_over_several_lines_is_removed_in_place() -> None:
    """Replace a multi-line condition with False inside parentheses and keep every line in place."""
    source = (
        "def check(value, other):\n"
        "    if value == 1 or any(\n"
        "        item == 2 for item in other\n"
        "    ):\n"
        "        raise ValueError('bad')\n"
        "    return value\n"
    )
    (removed,) = [m for m in generate_mutants("m.py", source) if m.operator == "remove"]
    assert removed.isolated
    assert removed.source.count("\n") == source.count("\n")
    assert "    if (False\n\n):\n" in removed.source


def test_every_certificate_an_accepted_equivalent_cites_exists() -> None:
    """Find each test that a reviewed equivalent of this repository names, in the file it names."""
    document = json.loads((ROOT / guard_mutation.EQUIVALENTS).read_text(encoding="utf-8"))
    cited = [
        certificate
        for entry in document["equivalents"]
        for certificate in re.findall(r"(tests/\w+\.py)::(\w+)", entry["justification"])
    ]
    assert [
        f"{file}::{name}"
        for file, name in cited
        if f"def {name}(" not in (ROOT / file).read_text(encoding="utf-8")
    ] == []
