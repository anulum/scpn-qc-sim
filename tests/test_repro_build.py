# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — reproducible wheel behaviour
"""Build the actual wheel twice from perturbed exports, and refuse each failure mode."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from repro_build import compare_builds, main, shift_mtimes
from wheel_boundary import SOURCE_DATE_EPOCH, BoundaryIssue
from workflow_rules import RELEASE_WHEEL_CHECK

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


# A real build backend that lives in the project it builds, so a fixture project needs no installed
# backend. ``{action}`` is what the fixture's build does besides writing its one-file wheel.
BACKEND = """import pathlib
import zipfile


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    content = "wheel"
    {action}
    name = "demo-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(pathlib.Path(wheel_directory) / name, "w") as archive:
        archive.writestr(zipfile.ZipInfo("demo.py"), content)
    return name
"""
PROJECT = """[project]
name = "demo"
version = "1.0.0"

[build-system]
requires = []
build-backend = "backend"
backend-path = ["."]
"""


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["/usr/bin/git", *arguments], cwd=root, check=True, timeout=300)


def _project(root: Path, action: str = "pass", *, linked: bool = False) -> Path:
    """Stage a buildable project whose checkout uses this checkout's real uv and interpreter.

    With ``linked`` the index holds only symbolic links to the project's files.
    """
    root.mkdir()
    files = root.parent / "files" if linked else root
    files.mkdir(exist_ok=True)
    (files / "pyproject.toml").write_text(PROJECT)
    (files / "backend.py").write_text(BACKEND.format(action=action))
    if linked:
        for name in ("pyproject.toml", "backend.py"):
            (root / name).symlink_to(files / name)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "pyproject.toml", "backend.py")
    (root / "requirements-dev.txt").write_text("ruff==1\n")
    environment = root / ".venv" / "bin"
    environment.mkdir(parents=True)
    for name in ("uv", "python"):
        (environment / name).symlink_to(ROOT / ".venv" / "bin" / name)
    return root


def _run_tool(*arguments: str, **environment: str) -> tuple[int, dict[str, object]]:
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
            *arguments,
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **environment},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.stdout, result.stderr
    return result.returncode, json.loads(result.stdout)


def test_a_checkout_that_git_cannot_export_is_refused(tmp_path: Path) -> None:
    """Refuse a directory without an index, an index without files, and an absent checkout."""
    plain = tmp_path / "plain"
    plain.mkdir()
    assert compare_builds(plain) == ((BoundaryIssue("git", "export_failed"),), {})
    _git(plain, "init", "-q", "-b", "main")
    assert compare_builds(plain) == ((BoundaryIssue("git", "export_failed"),), {})
    unavailable = BoundaryIssue("git", "export_unavailable", 3)
    assert compare_builds(tmp_path / "absent") == ((unavailable,), {})


def test_an_invalid_root_and_an_inner_temporary_directory_are_refused() -> None:
    """Refuse a root no path can name, and a temporary directory inside the checkout."""
    assert compare_builds(Path("bad\0root"))[0] == (BoundaryIssue("invocation", "invalid_root", 4),)
    inner = ROOT / ".tool-cache" / "tmp"
    inner.mkdir(parents=True, exist_ok=True)
    code, report = _run_tool("--json", TMPDIR=str(inner))
    assert code == 2
    assert report["reasons"] == [{"path": "TMPDIR", "code": "temporary_inside_checkout"}]


def test_a_project_that_does_not_build_stops_the_comparison(tmp_path: Path) -> None:
    """Stop at the first build when the backend raises, and when the checkout has no uv."""
    broken = _project(tmp_path / "broken", 'raise RuntimeError("the build fails")')
    assert compare_builds(broken) == ((BoundaryIssue("build", "wheel_build_failed"),), {})
    (broken / ".venv" / "bin" / "uv").unlink()
    assert compare_builds(broken) == ((BoundaryIssue("build", "build_unavailable", 3),), {})


def test_an_index_of_links_only_is_refused(tmp_path: Path) -> None:
    """Refuse a project whose index holds only links: its second export has no file to shift."""
    linked = _project(tmp_path / "linked", linked=True)
    assert compare_builds(linked) == ((BoundaryIssue("export", "export_empty"),), {})


def test_a_wheel_that_records_its_build_path_is_refused(tmp_path: Path) -> None:
    """Refuse a real build that writes its own directory into the wheel, and deliver nothing."""
    leaking = _project(tmp_path / "leaking", "content = str(pathlib.Path.cwd())")
    dist = tmp_path / "dist"
    issues, facts = compare_builds(leaking, dist)
    assert issues == (BoundaryIssue("wheel", "wheel_not_reproducible"),)
    assert facts["wheel_sha256"] != facts["second_wheel_sha256"]
    assert not dist.exists()


def test_versions_that_cannot_be_read_are_recorded_as_unavailable(tmp_path: Path) -> None:
    """Record an unpinned backend, and a uv that the build itself removed, as unavailable."""
    root = tmp_path / "vanishing"
    remove = (
        'if pathlib.Path.cwd().name.startswith("second"): '
        f"pathlib.Path({str(root / '.venv' / 'bin' / 'uv')!r}).unlink()"
    )
    issues, facts = compare_builds(_project(root, remove))
    assert issues == ()
    inputs = facts["inputs"]
    assert isinstance(inputs, dict)
    assert (inputs["poetry_core"], inputs["uv"]) == ("unavailable", "unavailable")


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


def test_a_report_that_cannot_be_written_is_unavailable(tmp_path: Path) -> None:
    """Return unavailable when the report stream is closed, but never hide a worse status."""
    closed = io.StringIO()
    closed.close()
    assert main(["--root", str(tmp_path)], output=closed) == 3
    assert main(["--unknown"], output=closed) == 4


def test_command_runs_as_a_real_process() -> None:
    """Report unknown arguments from the real command."""
    code, report = _run_tool("--unknown")
    assert code == 4
    assert report["reasons"] == [{"path": "invocation", "code": "unknown_arguments"}]


def test_the_verified_wheel_is_delivered_alone(tmp_path: Path) -> None:
    """Deliver the identical wheel into a new directory, byte for byte the compared one."""
    dist = tmp_path / "dist"
    code, report = _report(["--root", str(ROOT), "--json", "--dist", str(dist)])
    assert code == 0, report
    (wheel,) = dist.iterdir()
    assert wheel.suffix == ".whl"
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == report["wheel_sha256"]
    guard = ["/usr/bin/bash", "-e", "-o", "pipefail", "-c", RELEASE_WHEEL_CHECK]
    assert subprocess.run(guard, cwd=tmp_path, check=False, timeout=300).returncode == 0


def test_a_used_or_unusable_dist_directory_is_refused(tmp_path: Path) -> None:
    """Refuse a dist directory that already holds a file, and one that cannot be a directory."""
    used = tmp_path / "used"
    used.mkdir()
    (used / "old.whl").write_bytes(b"old")
    code, report = _report(["--root", str(ROOT), "--json", "--dist", str(used)])
    assert (code, report["reasons"]) == (2, [{"path": "dist", "code": "dist_not_empty"}])
    assert [path.name for path in used.iterdir()] == ["old.whl"]
    blocked = tmp_path / "file"
    blocked.write_bytes(b"")
    code, report = _report(["--root", str(ROOT), "--json", "--dist", str(blocked)])
    assert (code, report["reasons"]) == (3, [{"path": "dist", "code": "dist_unavailable"}])
