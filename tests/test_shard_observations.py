# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — test observations of one CI shard
"""Record the phases of real pytest sessions through the shard observation plugin."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]


def test_each_phase_is_recorded_with_its_defining_file(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Write one line per phase, naming the defining file, the outcome and the duration."""
    pytester.makeini("[pytest]\n")
    pytester.makepyfile(
        test_sample=(
            "import pytest\n\n\ndef test_pass():\n    pass\n\n\n"
            "@pytest.mark.skip\ndef test_skip():\n    pass\n\n\n"
            "def test_fail():\n    assert False\n"
        )
    )
    target = tmp_path / "nested/observations.jsonl"
    result = pytester.runpytest("-p", "shard_observations", f"--shard-observations={target}")
    result.assert_outcomes(passed=1, skipped=1, failed=1)
    head, selection, collected, *lines, finished = target.read_text().splitlines()
    rows = [json.loads(line) for line in lines]
    assert json.loads(selection) == {
        "selection": {
            "deselect": [],
            "keyword": "",
            "markexpr": "",
            "last_failed": False,
            "failed_first": False,
            "max_fail": 0,
        }
    }
    assert sorted(name.split("::")[1] for name in json.loads(collected)["collected"]) == [
        "test_fail",
        "test_pass",
        "test_skip",
    ]
    assert json.loads(finished) == {"finished": 1}
    assert {(row["nodeid"].split("::")[1], row["when"], row["outcome"]) for row in rows} >= {
        ("test_pass", "call", "passed"),
        ("test_skip", "setup", "skipped"),
        ("test_fail", "call", "failed"),
    }
    assert {row["file"] for row in rows} == {"test_sample.py"}
    assert all(row["duration"] >= 0 for row in rows)


def test_without_the_option_nothing_is_recorded(pytester: pytest.Pytester) -> None:
    """Load the plugin without an observation file and leave no observations behind."""
    pytester.makeini("[pytest]\n")
    pytester.makepyfile(test_sample="def test_pass():\n    pass\n")
    result = pytester.runpytest("-p", "shard_observations")
    result.assert_outcomes(passed=1)
    assert not list(pytester.path.rglob("*.jsonl"))


def test_a_relative_path_survives_a_test_that_changes_directory(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Keep recording when a test changes the working directory after the session started."""
    pytester.makeini("[pytest]\n")
    pytester.makepyfile(
        test_moves=(
            "import os\n\n\ndef test_move(tmp_path):\n    os.chdir(tmp_path)\n\n\n"
            "def test_after():\n    pass\n"
        )
    )
    result = pytester.runpytest("-p", "shard_observations", "--shard-observations=relative.jsonl")
    result.assert_outcomes(passed=2)
    rows = (pytester.path / "relative.jsonl").read_text().splitlines()
    assert len(rows) == 10
    assert "profile" in json.loads(rows[0])


def test_the_first_line_is_the_interpreter_profile(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Open the observations with the optimisation level, assertion mode, versions and plugins."""
    pytester.makeini("[pytest]\n")
    pytester.makepyfile(test_sample="def test_pass():\n    pass\n")
    target = tmp_path / "observations.jsonl"
    result = pytester.runpytest("-p", "shard_observations", f"--shard-observations={target}")
    result.assert_outcomes(passed=1)
    profile = json.loads(target.read_text().splitlines()[0])["profile"]
    assert profile["python_optimize"] == sys.flags.optimize == 0
    assert profile["assert_mode"] == "rewrite"
    assert profile["python"] == platform.python_version()
    assert profile["pytest"] == pytest.__version__
    plugins = profile["plugins"]
    assert isinstance(plugins, list) and plugins == sorted(plugins)
    assert all(isinstance(item, str) and "==" in item for item in plugins)


def test_the_suite_turns_the_optimised_interpreter_warning_into_an_error(
    pytestconfig: pytest.Config,
) -> None:
    """Keep the configured filter that makes an optimised run refuse."""
    assert "error::pytest.PytestConfigWarning" in pytestconfig.getini("filterwarnings")


def test_an_optimised_interpreter_is_refused_and_a_normal_one_passes(tmp_path: Path) -> None:
    """Run a passing test under python -O and normally, with the same warning filter."""
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nfilterwarnings =\n    error::pytest.PytestConfigWarning\n"
    )
    (tmp_path / "test_probe.py").write_text("def test_pass():\n    pass\n")
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_probe.py"]
    optimised = subprocess.run(
        [sys.executable, "-O", *command[1:]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    normal = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, check=False)
    assert optimised.returncode != 0
    assert "PytestConfigWarning" in optimised.stdout + optimised.stderr
    assert normal.returncode == 0


def test_narrowing_options_are_recorded(pytester: pytest.Pytester, tmp_path: Path) -> None:
    """State a deselection, a keyword, a marker expression and stop-at-first-failure."""
    pytester.makeini("[pytest]\n")
    pytester.makepyfile(test_sample="def test_pass():\n    pass\n\n\ndef test_other():\n    pass\n")
    target = tmp_path / "observations.jsonl"
    result = pytester.runpytest(
        "-p",
        "shard_observations",
        f"--shard-observations={target}",
        "--deselect=test_sample.py::test_other",
        "-k",
        "pass",
        "-m",
        "not slow",
        "-x",
    )
    result.assert_outcomes(passed=1)
    selection = json.loads(target.read_text().splitlines()[1])["selection"]
    assert selection["deselect"] == ["test_sample.py::test_other"]
    assert (selection["keyword"], selection["markexpr"], selection["max_fail"]) == (
        "pass",
        "not slow",
        1,
    )
