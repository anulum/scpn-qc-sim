# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — real process-launcher behaviour
"""Exercise the single process launcher with real children."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from command_runner import ChildUnavailableError, run_child

ROOT = Path(__file__).resolve().parents[1]
ECHO = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read()); sys.stderr.write('noise')"


def test_captured_output_and_status_are_returned(tmp_path: Path) -> None:
    """Standard input reaches the child; captured output and status come back; stderr is dropped."""
    code, out = run_child(
        [sys.executable, "-c", ECHO], cwd=tmp_path, timeout=300, input_bytes=b"a\0b"
    )
    assert (code, out) == (0, b"a\0b")
    code, out = run_child([sys.executable, "-c", "raise SystemExit(5)"], cwd=tmp_path, timeout=300)
    assert (code, out) == (5, b"")


def test_child_without_input_never_reads_the_input_of_its_caller(tmp_path: Path) -> None:
    """A real caller with waiting input starts a child without any; the child reads nothing."""
    caller = (
        "import sys; from pathlib import Path; from command_runner import run_child; "
        "count = 'import sys; print(len(sys.stdin.read()))'; "
        "print(run_child([sys.executable, '-c', count], cwd=Path('.'), timeout=300))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", caller],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(ROOT / "tools")},
        input="six ch",
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert (completed.returncode, completed.stdout) == (0, "(0, b'0\\n')\n"), completed.stderr


def test_file_streams_receive_output_and_nothing_is_returned(tmp_path: Path) -> None:
    """With caller files, output goes to the files and the returned bytes are empty."""
    with (tmp_path / "out").open("w+b") as out, (tmp_path / "err").open("w+b") as err:
        code, data = run_child(
            [sys.executable, "-c", ECHO],
            cwd=tmp_path,
            timeout=300,
            input_bytes=b"x",
            stdout=out,
            stderr=err,
        )
    assert (code, data) == (0, b"")
    assert (tmp_path / "out").read_bytes() == b"x"
    assert (tmp_path / "err").read_bytes() == b"noise"


def test_environment_is_complete_and_working_directory_is_used(tmp_path: Path) -> None:
    """A given environment replaces the parent's; the child runs in the given directory."""
    script = (
        "import os; print(os.environ.get('ONLY', '-'), os.environ.get('HOME', '-'), os.getcwd())"
    )
    code, out = run_child(
        [sys.executable, "-c", script], cwd=tmp_path, timeout=300, environment={"ONLY": "1"}
    )
    assert code == 0 and out.decode().split() == ["1", "-", str(tmp_path)]


@pytest.mark.parametrize(
    ("command", "failure"),
    [
        (["/nonexistent/executable"], "FileNotFoundError"),
        ([sys.executable, "-c", "import time; time.sleep(30)"], "TimeoutExpired"),
    ],
)
def test_start_failure_and_timeout_are_one_exception_without_native_text(
    tmp_path: Path, command: list[str], failure: str
) -> None:
    """A child that cannot start or overruns raises the single exception, naming only its class."""
    with pytest.raises(ChildUnavailableError) as raised:
        run_child(command, cwd=tmp_path, timeout=0.5)
    assert str(raised.value) == failure


def test_no_other_maintained_tool_imports_the_process_module() -> None:
    """Only the launcher imports the standard process module, so its exceptions are the only ones."""
    importers = []
    for path in sorted((ROOT / "tools").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        names |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        if "subprocess" in names:
            importers.append(path.name)
    assert importers == ["command_runner.py"]
