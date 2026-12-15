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

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import guard_mutation
from capability_grounding import tracked_files
from guard_mutation import Mutant, enumerate_guards, generate_mutants, main, run_mutation
from repository_policy import InventoryIssue
from wheel_boundary import BoundaryIssue

ROOT = Path(__file__).resolve().parents[1]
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
    subprocess.run(["/usr/bin/git", "init", "-q", "-b", "main"], cwd=root, check=True, timeout=30)
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=root, check=True, timeout=30)
    return root


@pytest.fixture
def outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Use a temporary base outside every fixture repository."""
    base = tmp_path / "temporary"
    base.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(base))
    return tmp_path / "repository"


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
    assert "if item in key and (not item):" in mutants["boolop0:Or->And7"]
    assert "item >= 4" in mutants["literal1.0:+19"]
    assert "key < 2" in mutants["compare0.0:LtE->Lt12"]


def test_strong_tests_kill_every_mutant(outside: Path) -> None:
    """Pass when every mutant is killed, with the default worker count."""
    issues, facts = run_mutation(make_repository(outside), python=PYTHON)
    assert issues == ()
    assert facts["mutants"] == 12
    assert facts["outcomes"] == {"KILLED": 12}
    assert len(str(facts["report_sha256"])) == 64


def test_negative_control_weak_tests_fail_the_gate(outside: Path) -> None:
    """Refuse surviving mutants of deliberately weak tests."""
    issues, facts = run_mutation(make_repository(outside, WEAK), python=PYTHON, workers=4)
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
    allow = [
        {
            "mutant_id": survivor,
            "justification": "check(10) is untested here",
            "reviewer": "fixture",
        }
    ]
    issues, facts = run_mutation(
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


def _write(root: Path, name: str, value: object) -> None:
    (root / name).write_text(json.dumps(value), encoding="utf-8")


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
    assert _codes(run_mutation(repository, python=PYTHON)) == {"mutation_inputs_unavailable"}
    _write(repository, guard_mutation.EQUIVALENTS, {"equivalents": []})
    (repository / "src/pkg/mod.py").unlink()
    assert _codes(run_mutation(repository, python=PYTHON)) == {"module_unavailable", "no_mutants"}


def test_error_outcomes_fail_the_gate(outside: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Count a mutant that does not compile and a failed copy as errors, never as kills."""
    repository = make_repository(outside)
    broken = Mutant(
        "src/pkg/mod.py::check#0::remove", "src/pkg/mod.py", 2, "remove", "def check(:\n"
    )
    monkeypatch.setattr(guard_mutation, "generate_mutants", lambda path, source: [broken])
    assert _codes(run_mutation(repository, python=PYTHON)) == {"mutant_error"}
    working = Mutant("src/pkg/mod.py::check#0::remove", "src/pkg/mod.py", 2, "remove", MODULE)
    monkeypatch.setattr(guard_mutation, "generate_mutants", lambda path, source: [working])
    real_copy = shutil.copytree

    def copy_failing_for_mutants(*arguments: Any, **keywords: Any) -> Any:
        if Path(arguments[1]).name.startswith("mutant-"):
            raise OSError("copy failed")
        return real_copy(*arguments, **keywords)

    monkeypatch.setattr(shutil, "copytree", copy_failing_for_mutants)
    assert _codes(run_mutation(repository, python=PYTHON)) == {"mutant_error"}

    def copy_failing_always(*arguments: Any, **keywords: Any) -> Any:
        raise OSError("copy failed")

    monkeypatch.setattr(shutil, "copytree", copy_failing_always)
    assert _codes(run_mutation(repository, python=PYTHON)) == {"baseline_unavailable"}


def test_working_tree_change_and_tree_digest(
    outside: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse a run during which the checkout changed, and digest absent tracked files."""
    repository = make_repository(outside)
    digests = iter(["before", "after"])
    monkeypatch.setattr(guard_mutation, "_tree_digest", lambda root: next(digests))
    assert "working_tree_changed" in _codes(run_mutation(repository, python=PYTHON))
    monkeypatch.undo()
    first = guard_mutation._tree_digest(repository)
    (repository / "tests/test_mod.py").unlink()
    assert guard_mutation._tree_digest(repository) not in (first, None)


def test_refusals_before_running(outside: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse an invalid root, an inside temporary base, an unreadable index and a failed export."""
    assert _codes(run_mutation(Path("bad\0root"), python=PYTHON)) == {"invalid_root"}
    repository = make_repository(outside)
    monkeypatch.setattr("tempfile.tempdir", str(repository / "inside"))
    (repository / "inside").mkdir()
    assert _codes(run_mutation(repository, python=PYTHON)) == {"temporary_inside_checkout"}
    monkeypatch.setattr("tempfile.tempdir", str(outside.parent / "temporary"))
    monkeypatch.setattr(
        guard_mutation,
        "tracked_files",
        lambda root: InventoryIssue("git", "git_query_unavailable", 3),
    )
    assert _codes(run_mutation(repository, python=PYTHON)) == {"git_query_unavailable"}
    monkeypatch.undo()
    monkeypatch.setattr("tempfile.tempdir", str(outside.parent / "temporary"))
    failed = BoundaryIssue("git", "export_failed")
    monkeypatch.setattr(guard_mutation, "export_index", lambda root, target: failed)
    assert run_mutation(repository, python=PYTHON) == ((failed,), {})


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


def test_command_reports_and_process_arguments(
    outside: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Report a refusal through the command, an unwritable output, and the process arguments."""

    class Broken(io.StringIO):
        def write(self, text: str) -> int:
            raise OSError("closed")

    assert main(["--unknown"], output=Broken()) == 4
    monkeypatch.setattr(
        guard_mutation,
        "run_mutation",
        lambda root: ((BoundaryIssue("m", "mutant_survived"),), {"mutants": 1}),
    )
    monkeypatch.setattr("sys.argv", ["guard_mutation.py", "--json"])
    assert main() == 2
    assert json.loads(capsys.readouterr().out)["reasons"] == [
        {"path": "m", "code": "mutant_survived"}
    ]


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
        timeout=60,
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
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=repository, check=True, timeout=30)
    return repository


def test_every_selection_passes_alone_and_names_unguarded_modules(outside: Path) -> None:
    """Pass two independent selections and report a tracked module without guards."""
    repository = _two_modules(
        outside, listed=[SECOND_MODULE], extra={"src/pkg/plain.py": "VALUE = 1\n"}
    )
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=repository, check=True, timeout=30)
    issues, facts = run_mutation(repository, python=PYTHON, workers=4)
    assert issues == ()
    assert facts["outcomes"] == {"KILLED": 16}
    assert facts["modules_without_guards"] == ["src/pkg/__init__.py", "src/pkg/plain.py"]
    assert facts["selections"] == [
        {"tests": ["tests/test_mod.py"], "collected": ["tests/test_mod.py::test_check"]},
        {"tests": ["tests/test_other.py"], "collected": ["tests/test_other.py::test_other"]},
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
    issues, facts = run_mutation(omitted, python=PYTHON)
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
    subprocess.run(["/usr/bin/git", "add", "-A"], cwd=repository, check=True, timeout=30)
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
    issues, facts = run_mutation(repository, python=PYTHON, workers=4)
    report = facts["report"]
    assert isinstance(report, list)
    boundary = [entry for entry in report if entry["mutant_id"].endswith("compare0.0:Gt->GtE")]
    assert [entry["outcome"] for entry in boundary] == ["ERROR"]
    assert "mutant_error" in {issue.code for issue in issues}


RUN = guard_mutation.Run(
    0, ("t::a",), (("t::a", "setup", "passed"), ("t::a", "call", "passed")), True
)


@pytest.mark.parametrize(
    ("run", "outcome"),
    [
        (None, "ERROR"),
        (guard_mutation.Run(0, ("t::a",), RUN.phases, False), "ERROR"),
        (guard_mutation.Run(0, ("t::b",), RUN.phases, True), "ERROR"),
        (RUN, "SURVIVED"),
        (guard_mutation.Run(0, ("t::a",), RUN.phases[:1], True), "ERROR"),
        (guard_mutation.Run(1, ("t::a",), RUN.phases, True), "ERROR"),
        (
            guard_mutation.Run(1, ("t::a",), (RUN.phases[0], ("t::a", "call", "failed")), True),
            "KILLED",
        ),
        (
            guard_mutation.Run(2, ("t::a",), (RUN.phases[0], ("t::a", "call", "failed")), True),
            "ERROR",
        ),
        (
            guard_mutation.Run(1, ("t::a",), (("t::a", "setup", "failed"),), True),
            "ERROR",
        ),
    ],
)
def test_classification(run: guard_mutation.Run | None, outcome: str) -> None:
    """Kill only on a call failure that passed unmutated with everything else unchanged."""
    assert guard_mutation.classify(run, RUN) == outcome


@pytest.mark.parametrize(
    ("run", "admitted"),
    [
        (None, False),
        (RUN, True),
        (guard_mutation.Run(0, (), (), True), False),
        (guard_mutation.Run(0, ("t::a",), (("t::a", "call", "failed"),), True), False),
        (guard_mutation.Run(5, ("t::a",), RUN.phases, True), False),
        (guard_mutation.Run(0, ("t::a",), RUN.phases, False), False),
    ],
)
def test_baseline_admission(run: guard_mutation.Run | None, admitted: bool) -> None:
    """Admit only a complete, passing unmutated run that collected cases."""
    assert guard_mutation.baseline_admitted(run) is admitted


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        (
            [
                {"event": "collected", "ids": ["t::a"]},
                {"event": "phase", "id": "t::a", "when": "call", "outcome": "passed"},
                {"event": "finished", "status": 0},
                [],
            ],
            guard_mutation.Run(0, ("t::a",), (("t::a", "call", "passed"),), True),
        ),
        ([{"event": "collected", "ids": ["t::a"]}], guard_mutation.Run(0, ("t::a",), (), False)),
        (
            [{"event": "collect_failed", "id": "t"}, {"event": "finished", "status": 2}],
            guard_mutation.Run(0, (), (), False),
        ),
    ],
)
def test_event_records(tmp_path: Path, lines: list[object], expected: guard_mutation.Run) -> None:
    """Read collection and phases; a collection failure or a missing finish is incomplete."""
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert guard_mutation._read_run(0, path) == expected


def test_unreadable_records_and_plugin_failure(tmp_path: Path) -> None:
    """Treat an unreadable record and a plugin that cannot be written as no run at all."""
    (tmp_path / "events.jsonl").write_text("{broken\n", encoding="utf-8")
    assert guard_mutation._read_run(0, tmp_path / "events.jsonl") is None
    assert guard_mutation._read_run(0, tmp_path / "absent.jsonl") is None
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "plugin").write_text("not a folder", encoding="utf-8")
    assert guard_mutation._run_tests(PYTHON, tmp_path, ["t.py"], tmp_path / "work") is None


def test_inventory_needs_git(outside: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Report an unavailable git query during module discovery."""
    repository = make_repository(outside)
    unavailable = iter([False, True])

    def tracked(root: Path) -> Any:
        """Answer the tree digest, then fail the discovery query."""
        if next(unavailable):
            return InventoryIssue("git", "git_query_unavailable", 3)
        return tracked_files(root)

    monkeypatch.setattr(guard_mutation, "tracked_files", tracked)
    assert _codes(run_mutation(repository, python=PYTHON)) == {"git_query_unavailable"}
