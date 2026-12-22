# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — dead-code report tests
"""Tests of the dead-code report: findings never fail it, tool failures always do."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dead_code_report import MIN_CONFIDENCE, main, report

ROOT = Path(__file__).resolve().parents[1]


def _root(tmp_path: Path) -> Path:
    """Build a checkout with empty source folders and the real vulture of this environment."""
    for name in ("src", "tools", "tests"):
        (tmp_path / name).mkdir()
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "vulture").symlink_to(ROOT / ".venv" / "bin" / "vulture")
    return tmp_path


def _run(arguments: list[str]) -> tuple[int, dict[str, object]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    document: dict[str, object] = json.loads(stream.getvalue())
    return code, document


def test_the_repository_report_is_readable() -> None:
    """The report of this checkout completes, whatever it finds."""
    code, document = _run(["--root", str(ROOT), "--json"])
    assert (code, document["status"]) == (0, "report")
    findings = document["findings"]
    assert isinstance(findings, list)
    assert document["count"] == len(findings)


def test_a_planted_unused_function_is_reported_and_does_not_fail(tmp_path: Path) -> None:
    """An unused function is a finding with its path, line and confidence; the exit stays zero."""
    root = _root(tmp_path)
    (root / "src" / "planted.py").write_text(
        "def used() -> int:\n    return 1\n\n\ndef never_called() -> int:\n    return used()\n",
        encoding="utf-8",
    )
    result = report(root)
    assert result["status"] == "report"
    assert result["findings"] == [
        {
            "path": "src/planted.py",
            "line": 5,
            "message": "unused function 'never_called'",
            "confidence": MIN_CONFIDENCE,
        }
    ]
    code, document = _run(["--root", str(root)])
    assert (code, document["count"]) == (0, 1)


def test_a_clean_tree_reports_nothing(tmp_path: Path) -> None:
    """No finding: an empty report, exit zero."""
    root = _root(tmp_path)
    assert report(root) == {"status": "report", "count": 0, "findings": []}


@pytest.mark.parametrize(
    ("name", "source", "reason"),
    [
        ("broken.py", "def broken(:\n", "vulture did not complete"),
        ("a:b.py", "def never_called():\n    pass\n", "unparsed vulture output"),
    ],
)
def test_a_tool_failure_exits_two(tmp_path: Path, name: str, source: str, reason: str) -> None:
    """Refuse a real vulture run that fails on a file, and one whose finding has no readable path."""
    root = _root(tmp_path)
    (root / "src" / name).write_text(source, encoding="utf-8")
    code, document = _run(["--root", str(root)])
    assert (code, document) == (2, {"status": "error", "reason": reason})


def test_a_missing_tool_exits_two(tmp_path: Path) -> None:
    """Without the executable the lane refuses instead of reporting nothing."""
    code, document = _run(["--root", str(tmp_path)])
    assert (code, document) == (2, {"status": "error", "reason": "vulture unavailable"})


def test_module_runs_as_a_script() -> None:
    """``python tools/dead_code_report.py`` exits with the entry point's code."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(ROOT / "tools" / "dead_code_report.py"),
            "--root",
            str(ROOT),
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "report"
