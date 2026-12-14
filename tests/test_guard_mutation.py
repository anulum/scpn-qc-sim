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
