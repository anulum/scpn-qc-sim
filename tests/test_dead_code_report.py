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
import runpy
import sys
from pathlib import Path

import pytest

import dead_code_report
from dead_code_report import MIN_CONFIDENCE, main, report

ROOT = Path(__file__).resolve().parents[1]


def _root(tmp_path: Path, vulture: str | None) -> Path:
    """Build a checkout whose ``.venv/bin/vulture`` is ``vulture`` (a script) or the real tool."""
    for name in ("src", "tools", "tests"):
        (tmp_path / name).mkdir()
    bin_dir = tmp_path / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    target = bin_dir / "vulture"
    if vulture is None:
        target.symlink_to(ROOT / ".venv" / "bin" / "vulture")
    else:
        target.write_text("#!/bin/sh\n" + vulture, encoding="utf-8")
        target.chmod(0o755)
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
    root = _root(tmp_path, None)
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
    root = _root(tmp_path, None)
    assert report(root) == {"status": "report", "count": 0, "findings": []}


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        ("exit 1\n", "vulture did not complete"),
        ("echo 'not a finding'\nexit 3\n", "unparsed vulture output"),
    ],
)
def test_a_tool_failure_exits_two(tmp_path: Path, script: str, reason: str) -> None:
    """Another exit status or an unreadable line is a failure of the lane, not a report."""
    code, document = _run(["--root", str(_root(tmp_path, script))])
    assert (code, document) == (2, {"status": "error", "reason": reason})


def test_a_missing_tool_exits_two(tmp_path: Path) -> None:
    """Without the executable the lane refuses instead of reporting nothing."""
    code, document = _run(["--root", str(tmp_path)])
    assert (code, document) == (2, {"status": "error", "reason": "vulture unavailable"})


def test_module_runs_as_a_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``python tools/dead_code_report.py`` exits with the entry point's code."""
    monkeypatch.setattr(sys, "argv", ["dead_code_report", "--root", str(ROOT)])
    monkeypatch.delitem(sys.modules, dead_code_report.__name__)
    with pytest.raises(SystemExit) as raised:
        runpy.run_module(dead_code_report.__name__, run_name="__main__")
    assert raised.value.code == 0
    assert json.loads(capsys.readouterr().out)["status"] == "report"
