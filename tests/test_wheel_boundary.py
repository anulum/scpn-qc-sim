# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — installed-artefact boundary behaviour
"""Run the actual boundary, and refuse each wheel, install, probe and case failure."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import wheel_boundary
from check_repository_metadata import CAPABILITIES
from wheel_boundary import (
    BoundaryIssue,
    Project,
    build_wheel,
    check_boundary,
    inspect_wheel,
    main,
    outside_temporary,
    read_project,
)

ROOT = Path(__file__).resolve().parents[1]
#: The project table, read independently of the tool under test.
SELECTED: dict[str, Any] = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]
PROJECT = Project("example-pkg", "example_pkg", "1.0", ">=3.13", "AGPL-3.0-or-later", ("example",))
DIST = "example_pkg-1.0.dist-info/"
PACKAGE = frozenset({"example_pkg/__init__.py", "example_pkg/py.typed"})


def _metadata(**changes: str) -> bytes:
    fields = {
        "Metadata-Version": "2.4",
        "Name": "example-pkg",
        "Version": "1.0",
        "Requires-Python": ">=3.13",
        "License-Expression": "AGPL-3.0-or-later",
        **changes,
    }
    return (
        "\n".join(f"{key}: {value}" for key, value in fields.items()) + "\n\nBody: not a field\n"
    ).encode()


def make_wheel(
    path: Path, members: dict[str, bytes] | None = None, *, rows: list[list[str]] | None = None
) -> Path:
    """Write a wheel whose record verifies unless ``rows`` replaces it."""
    if members is None:
        members = {
            "example_pkg/__init__.py": b"",
            "example_pkg/py.typed": b"",
            DIST + "METADATA": _metadata(),
            DIST + "licenses/LICENSES/AGPL-3.0-or-later.txt": b"licence",
        }
    if rows is None:
        rows = [
            [
                name,
                "sha256="
                + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode(),
                str(len(data)),
            ]
            for name, data in members.items()
        ]
        rows.append([DIST + "RECORD", "", ""])
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
        archive.writestr(DIST + "RECORD", "".join(",".join(row) + "\n" for row in rows))
    return path


@pytest.fixture
def outside_base(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Use a temporary base outside the checkout, even when pytest's own base lies inside it."""
    base = Path(tempfile.mkdtemp(prefix="wheel-boundary-tests-")).resolve()
    assert not base.is_relative_to(ROOT), "TMPDIR must lie outside the checkout"
    monkeypatch.setattr("tempfile.tempdir", str(base))
    yield base
    shutil.rmtree(base, ignore_errors=True)


def _codes(issues: tuple[BoundaryIssue, ...]) -> set[str]:
    return {issue.code for issue in issues}


def _report(arguments: list[str]) -> tuple[int, dict[str, Any]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    return code, json.loads(stream.getvalue())


def test_actual_boundary_passes() -> None:
    """Build, install and exercise the actual wheel outside the checkout."""
    code, report = _report(["--root", str(ROOT), "--json"])
    assert code == 0, report
    assert report["gate"] == "wheel_boundary"
    assert report["reasons"] == []
    assert report["cases"] == len(json.loads((ROOT / wheel_boundary.CASES).read_text())["cases"])
    assert (
        report["wheel"]
        == f"{SELECTED['name'].replace('-', '_')}-{SELECTED['version']}-py3-none-any.whl"
    )


def test_read_project(tmp_path: Path) -> None:
    """Read the selected facts and refuse a project without them."""
    project = read_project(ROOT)
    assert isinstance(project, Project)
    assert (project.distribution, project.import_name) == (
        SELECTED["name"],
        SELECTED["name"].replace("-", "_"),
    )
    assert project.scripts == tuple(sorted(SELECTED["scripts"]))
    assert read_project(tmp_path) == BoundaryIssue(
        "pyproject.toml", "project_metadata_unavailable", 3
    )
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\n')
    assert read_project(tmp_path) == BoundaryIssue(
        "pyproject.toml", "project_metadata_unavailable", 3
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x-y"\nversion = "1"\nrequires-python = ">=3"\nlicense = "MIT"\n'
    )
    plain = read_project(tmp_path)
    assert isinstance(plain, Project)
    assert plain.scripts == ()


def test_outside_temporary(outside_base: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Accept a base outside the checkout and refuse the checkout or a directory inside it."""
    assert outside_temporary(ROOT) == outside_base
    for inside in (ROOT, ROOT / ".tool-cache"):
        monkeypatch.setattr("tempfile.tempdir", str(inside))
        assert outside_temporary(ROOT) == BoundaryIssue("TMPDIR", "temporary_inside_checkout")


def test_valid_and_unreadable_wheels(tmp_path: Path) -> None:
    """Accept a consistent wheel and refuse a file that is not one."""
    assert inspect_wheel(make_wheel(tmp_path / "ok.whl"), PROJECT, PACKAGE) == ()
    bad = tmp_path / "bad.whl"
    bad.write_bytes(b"not a zip")
    assert _codes(inspect_wheel(bad, PROJECT, PACKAGE)) == {"wheel_unreadable"}


def test_wheel_member_and_metadata_refusals(tmp_path: Path) -> None:
    """Refuse stray members, missing files, missing metadata and each differing field."""
    members = {
        "example_pkg/__init__.py": b"",
        "tools/leak.py": b"",
        DIST + "METADATA": _metadata(
            Name="other", Version="2", **{"Requires-Python": ">=3.12", "License-Expression": "MIT"}
        ),
    }
    codes = _codes(inspect_wheel(make_wheel(tmp_path / "a.whl", members), PROJECT, PACKAGE))
    assert {
        "member_outside_package",
        "package_files_differ",
        "required_member_missing",
        "metadata_name",
        "metadata_version",
        "metadata_requires_python",
        "metadata_license_expression",
    } <= codes
    missing = make_wheel(tmp_path / "b.whl", {"example_pkg/__init__.py": b""})
    assert "metadata_missing" in _codes(inspect_wheel(missing, PROJECT, PACKAGE))


def test_record_refusals(tmp_path: Path) -> None:
    """Refuse an incomplete, malformed or wrong record."""
    members = {
        "example_pkg/__init__.py": b"x",
        "example_pkg/py.typed": b"",
        DIST + "METADATA": _metadata(),
        DIST + "licenses/LICENSES/AGPL-3.0-or-later.txt": b"licence",
    }
    rows = [
        ["example_pkg/__init__.py", "sha256=wrong", "1"],
        ["example_pkg/py.typed", "only-two"],
        ["example_pkg/absent.py", "sha256=", "0"],
        [DIST + "RECORD", "", ""],
        [],
    ]
    codes = _codes(
        inspect_wheel(make_wheel(tmp_path / "r.whl", members, rows=rows), PROJECT, PACKAGE)
    )
    assert {"record_incomplete", "record_malformed", "record_digest_mismatch"} <= codes


def _executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body + "\n")
    path.chmod(0o755)
    return path


def test_build_failures(tmp_path: Path) -> None:
    """Report an unavailable builder, a failing builder and a builder that makes no wheel."""
    output = tmp_path / "dist"
    output.mkdir()
    assert build_wheel(tmp_path, tmp_path, output, tmp_path / "cache") == BoundaryIssue(
        "build", "build_unavailable", 3
    )
    _executable(tmp_path / ".venv/bin/uv", "exit 1")
    assert build_wheel(tmp_path, tmp_path, output, tmp_path / "cache") == BoundaryIssue(
        "build", "wheel_build_failed"
    )
    _executable(tmp_path / ".venv/bin/uv", "exit 0")
    assert build_wheel(tmp_path, tmp_path, output, tmp_path / "cache") == BoundaryIssue(
        "build", "wheel_build_failed"
    )


def test_install_failures(tmp_path: Path) -> None:
    """Report an unavailable installer and a failing installation."""
    environment = tmp_path / "environment"
    wheel = tmp_path / "x.whl"
    assert wheel_boundary._install(
        tmp_path, wheel, environment, tmp_path / "cache"
    ) == BoundaryIssue("install", "install_unavailable", 3)
    _executable(tmp_path / ".venv/bin/uv", "exit 1")
    assert wheel_boundary._install(
        tmp_path, wheel, environment, tmp_path / "cache"
    ) == BoundaryIssue("install", "wheel_install_failed")


def test_child_reports(tmp_path: Path) -> None:
    """Parse a JSON report, keep a non-JSON report as absent and report an unavailable child."""
    script = _executable(tmp_path / "bin/tool", 'echo \'{"status": "verified"}\'; exit 0')
    assert wheel_boundary._child([str(script)], tmp_path, tmp_path / "cache") == (
        0,
        {"status": "verified"},
    )
    plain = _executable(tmp_path / "bin/plain", "echo plain; exit 5")
    assert wheel_boundary._child([str(plain)], tmp_path, tmp_path / "cache") == (5, None)
    assert wheel_boundary._child(
        [str(tmp_path / "absent")], tmp_path, tmp_path / "cache"
    ) == BoundaryIssue("child", "child_unavailable", 3)


def _probe(**changes: Any) -> dict[str, Any]:
    probe: dict[str, Any] = {
        "installed": True,
        "version": "1.0",
        "metadata_version": "1.0",
        "scripts": ["example"],
        "modules": {
            str(entry["module"]): {"installed": True, "all": wheel_boundary._declared(entry)}
            for entry in CAPABILITIES
        },
    }
    probe.update(changes)
    return probe


def test_population_refusals() -> None:
    """Refuse an invalid probe, an import from elsewhere and each differing population."""
    module = str(CAPABILITIES[0]["module"])
    issues = wheel_boundary._population_issues
    assert issues(_probe(), PROJECT) == []
    assert [x.code for x in issues(None, PROJECT)] == ["probe_report_invalid"]
    assert [x.code for x in issues(_probe(installed=False), PROJECT)] == [
        "imported_outside_installation"
    ]
    assert [x.code for x in issues(_probe(version="2"), PROJECT)] == ["installed_version_differs"]
    assert [x.code for x in issues(_probe(scripts=[]), PROJECT)] == ["installed_scripts_differ"]
    assert [x.code for x in issues(_probe(modules=[]), PROJECT)] == [
        "imported_outside_installation"
    ] * len(CAPABILITIES)
    stray = _probe(modules={**_probe()["modules"], module: {"installed": False, "all": []}})
    assert [x.code for x in issues(stray, PROJECT)] == ["imported_outside_installation"]
    differs = _probe(modules={**_probe()["modules"], module: {"installed": True, "all": ["other"]}})
    assert [x.code for x in issues(differs, PROJECT)] == ["installed_exports_differ"]
    assert wheel_boundary._declared({"public_entry_points": "main"}) == []


def test_case_refusals(tmp_path: Path) -> None:
    """Refuse malformed cases, a differing exit, a differing report and an unavailable command."""
    environment = tmp_path / "environment"
    _executable(environment / "bin/example", 'echo \'{"status": "verified", "rows": 1}\'; exit 0')
    work = tmp_path / "cases"
    work.mkdir()
    good = {
        "name": "good",
        "argv": ["example", "verify", "c.json"],
        "files": {"c.json": "{}"},
        "exit": 0,
        "report": {"status": "verified"},
    }

    def run(case: dict[str, Any]) -> list[str]:
        return [
            x.code
            for x in wheel_boundary._case_issues(
                case, environment, work, tmp_path / "cache", PROJECT
            )
        ]

    assert run(good) == []
    for broken in (
        {**good, "name": "a", "argv": []},
        {**good, "name": "b", "argv": ["other"]},
        {**good, "name": "c", "files": []},
        {**good, "name": "d", "report": []},
        {**good, "name": "e", "exit": "0"},
    ):
        assert run(broken) == ["case_invalid"]
    assert run({**good, "name": "f", "exit": 2}) == ["case_exit_differs"]
    assert run({**good, "name": "g", "report": {"rows": 2}}) == ["case_report_differs"]
    missing = Project(
        "example-pkg", "example_pkg", "1.0", ">=3.13", "AGPL-3.0-or-later", ("example", "absent")
    )
    case = {**good, "name": "h", "argv": ["absent"]}
    assert [
        x.code
        for x in wheel_boundary._case_issues(case, environment, work, tmp_path / "cache", missing)
    ] == ["child_unavailable"]


def test_lock_names() -> None:
    """Read normalised distribution names from the actual lock."""
    names = wheel_boundary._lock_names(ROOT)
    assert "poetry-core" in names
    assert SELECTED["name"] not in names


def test_boundary_refusals_before_building(
    tmp_path: Path, outside_base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse an invalid root, a missing project, an inside temporary base and missing cases."""
    assert check_boundary(Path("bad\0root")) == (
        (BoundaryIssue("invocation", "invalid_root", 4),),
        {},
    )
    assert check_boundary(tmp_path)[0] == (
        BoundaryIssue("pyproject.toml", "project_metadata_unavailable", 3),
    )
    monkeypatch.setattr("tempfile.tempdir", str(ROOT / ".tool-cache"))
    assert check_boundary(ROOT)[0] == (BoundaryIssue("TMPDIR", "temporary_inside_checkout"),)
    monkeypatch.setattr("tempfile.tempdir", str(outside_base))
    monkeypatch.setattr(wheel_boundary, "CASES", "tools/absent.json")
    assert check_boundary(ROOT)[0] == (
        BoundaryIssue("tools/absent.json", "boundary_inputs_unavailable", 3),
    )


def test_boundary_stops_at_build_and_install(
    tmp_path: Path, outside_base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep a name collision, and stop at a failed build or a failed installation."""
    monkeypatch.setattr(wheel_boundary, "_lock_names", lambda root: frozenset({SELECTED["name"]}))
    failed = BoundaryIssue("build", "wheel_build_failed")
    monkeypatch.setattr(wheel_boundary, "build_wheel", lambda *_: failed)
    assert check_boundary(ROOT)[0] == (
        BoundaryIssue("requirements-dev.txt", "distribution_name_collides"),
        failed,
    )

    def build(root: Path, source: Path, output: Path, cache: Path) -> Path:
        return make_wheel(output / "x.whl")

    monkeypatch.setattr(wheel_boundary, "build_wheel", build)
    refused = BoundaryIssue("install", "wheel_install_failed")
    monkeypatch.setattr(wheel_boundary, "_install", lambda *_: refused)
    issues, facts = check_boundary(ROOT)
    assert issues[-1] == refused
    assert facts["wheel"] == "x.whl"


def test_boundary_probe_and_case_failures(
    tmp_path: Path, outside_base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report an unavailable or failing probe, an empty case list and a malformed case."""
    monkeypatch.setattr(
        wheel_boundary,
        "build_wheel",
        lambda root, source, output, cache: make_wheel(output / "x.whl"),
    )
    monkeypatch.setattr(wheel_boundary, "_install", lambda *_: tmp_path / "python")
    monkeypatch.setattr(
        wheel_boundary, "_child", lambda *_: BoundaryIssue("child", "child_unavailable", 3)
    )
    cases = tmp_path / "cases.json"
    cases.write_text(json.dumps({"cases": []}))
    monkeypatch.setattr(wheel_boundary, "CASES", str(cases))
    codes = _codes(check_boundary(ROOT)[0])
    assert {"child_unavailable", "no_boundary_cases"} <= codes
    monkeypatch.setattr(wheel_boundary, "_child", lambda *_: (1, {"installed": True}))
    cases.write_text(json.dumps({"cases": [1]}))
    issues, facts = check_boundary(ROOT)
    assert {"probe_report_invalid", "case_invalid"} <= _codes(issues)
    assert facts["cases"] == 1


@pytest.mark.parametrize(
    ("arguments", "code"), [(["--root"], "invalid_arguments"), (["--unknown"], "unknown_arguments")]
)
def test_invalid_invocations(arguments: list[str], code: str) -> None:
    """Report invalid and unknown arguments as invalid invocations."""
    assert _report(arguments) == (
        4,
        {
            "gate": "wheel_boundary",
            "scope": "installed_wheel_boundary",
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
    monkeypatch.setattr(wheel_boundary, "check_boundary", lambda root: ((), {}))
    monkeypatch.setattr("sys.argv", ["wheel_boundary.py", "--json"])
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
            str(ROOT / "tools" / "wheel_boundary.py"),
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
