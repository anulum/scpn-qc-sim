# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — reproducible wheel behaviour
"""Build the actual wheel twice from perturbed exports, and refuse each failure mode."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import repro_build
from command_runner import ChildUnavailableError
from repro_build import compare_builds, export_index, main, shift_mtimes
from wheel_boundary import SOURCE_DATE_EPOCH, BoundaryIssue

ROOT = Path(__file__).resolve().parents[1]


def _report(arguments: list[str]) -> tuple[int, dict[str, object]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    return code, json.loads(stream.getvalue())


def test_actual_wheel_is_reproducible() -> None:
    """Build byte-identical wheels from two perturbed exports of the actual index."""
    code, report = _report(["--root", str(ROOT), "--json"])
    assert code == 0, report
    assert report["gate"] == "repro_build"
    assert report["status"] == "pass"
    assert report["reasons"] == []
    inputs = report["inputs"]
    assert isinstance(inputs, dict)
    assert inputs["source_date_epoch"] == SOURCE_DATE_EPOCH
    assert inputs["poetry_core"] == "2.5.0"
    assert len(str(report["wheel_sha256"])) == 64


def test_shift_mtimes(tmp_path: Path) -> None:
    """Shift every regular file and skip links."""
    (tmp_path / "a").write_text("a")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "c").write_text("c")
    (tmp_path / "link").symlink_to(tmp_path / "a")
    before = (tmp_path / "a").stat().st_mtime_ns
    assert shift_mtimes(tmp_path, 3600) == 2
    assert (tmp_path / "a").stat().st_mtime_ns == before + 3_600_000_000_000
    assert shift_mtimes(tmp_path / "b" / "missing-dir", 1) == 0


def test_export_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse an export when Git fails and report it unavailable when Git cannot start."""
    subprocess.run(
        ["/usr/bin/git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True, timeout=30
    )
    (tmp_path / "existing").mkdir()
    (tmp_path / "existing" / "file").write_text("x")
    issue = export_index(tmp_path, tmp_path / "unborn-export")
    assert issue == BoundaryIssue("git", "export_failed")

    def unavailable(*_: object, **__: object) -> tuple[int, bytes]:
        raise ChildUnavailableError("FileNotFoundError")

    monkeypatch.setattr(repro_build, "run_child", unavailable)
    assert export_index(tmp_path, tmp_path / "x") == BoundaryIssue("git", "export_unavailable", 3)


def test_versions_fall_back_to_unavailable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Record unavailable versions instead of guessing them."""
    (tmp_path / "requirements-dev.txt").write_text("ruff==1\n")

    def unavailable(*_: object, **__: object) -> tuple[int, bytes]:
        raise ChildUnavailableError("FileNotFoundError")

    monkeypatch.setattr(repro_build, "run_child", unavailable)
    assert repro_build._versions(tmp_path) == {"poetry_core": "unavailable", "uv": "unavailable"}


def test_refusals_before_building(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse an invalid root and a temporary directory inside the checkout."""
    assert compare_builds(Path("bad\0root"))[0] == (BoundaryIssue("invocation", "invalid_root", 4),)
    monkeypatch.setattr("tempfile.tempdir", str(ROOT / ".tool-cache"))
    assert compare_builds(ROOT)[0] == (BoundaryIssue("TMPDIR", "temporary_inside_checkout"),)


def test_empty_index_export_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse a comparison when the second export holds no files."""

    def build(root: Path, source: Path, output: Path, cache: Path) -> Path:
        wheel = output / "example.whl"
        wheel.write_bytes(b"wheel")
        return wheel

    monkeypatch.setattr(repro_build, "export_index", lambda root, target: target.mkdir())
    monkeypatch.setattr(repro_build, "build_wheel", build)
    assert compare_builds(ROOT)[0] == (BoundaryIssue("export", "export_empty"),)


def test_export_and_build_failures_stop_the_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop at the first failed export or build."""
    failure = BoundaryIssue("git", "export_failed")
    monkeypatch.setattr(repro_build, "export_index", lambda root, target: failure)
    assert compare_builds(ROOT)[0] == (failure,)

    def export(root: Path, target: Path) -> None:
        target.mkdir()
        (target / "file").write_text("x")

    monkeypatch.setattr(repro_build, "export_index", export)
    built = BoundaryIssue("build", "wheel_build_failed")
    monkeypatch.setattr(repro_build, "build_wheel", lambda *_: built)
    assert compare_builds(ROOT)[0] == (built,)


def test_different_wheels_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse two builds whose wheels differ and record both digests."""

    def export(root: Path, target: Path) -> None:
        target.mkdir()
        (target / "file").write_text("x")

    def build(root: Path, source: Path, output: Path, cache: Path) -> Path:
        wheel = output / "example.whl"
        wheel.write_bytes(source.name.encode())
        return wheel

    monkeypatch.setattr(repro_build, "export_index", export)
    monkeypatch.setattr(repro_build, "build_wheel", build)
    issues, facts = compare_builds(ROOT)
    assert issues == (BoundaryIssue("wheel", "wheel_not_reproducible"),)
    assert facts["wheel_sha256"] != facts["second_wheel_sha256"]


@pytest.mark.parametrize(
    ("arguments", "code"),
    [(["--root"], "invalid_arguments"), (["--unknown"], "unknown_arguments")],
)
def test_invalid_invocations(arguments: list[str], code: str) -> None:
    """Report invalid and unknown arguments as invalid invocations."""
    assert _report(arguments) == (
        4,
        {
            "gate": "repro_build",
            "status": "invalid",
            "reasons": [{"path": "invocation", "code": code}],
        },
    )


def test_unwritable_output_and_process_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Return unavailable when the report cannot be written, and read process arguments."""

    class Broken(io.StringIO):
        def write(self, text: str) -> int:
            raise OSError("closed")

    assert main(["--unknown"], output=Broken()) == 4
    monkeypatch.setattr(repro_build, "compare_builds", lambda root: ((), {}))
    monkeypatch.setattr("sys.argv", ["repro_build.py", "--json"])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["status"] == "pass"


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
            str(ROOT / "tools" / "repro_build.py"),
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
    assert json.loads(result.stdout)["reasons"] == [
        {"path": "invocation", "code": "unknown_arguments"}
    ]
