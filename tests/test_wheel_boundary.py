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
import time
import tomllib
import zipfile
from pathlib import Path
from typing import Any

import pytest

import wheel_boundary
from check_repository_metadata import CAPABILITIES
from repro_build import export_index
from wheel_boundary import (
    CASES,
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
BACKEND = 'build-backend = "changing"\nbackend-path = ["."]'
PACKAGE = frozenset({"example_pkg/__init__.py", "example_pkg/py.typed"})
#: The import name of the actual package and the modules of its capabilities.
PACKAGE_NAME = str(SELECTED["name"]).replace("-", "_")
MODULES = [str(entry["module"]) for entry in CAPABILITIES]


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


def _members() -> dict[str, bytes]:
    """Return the members of a complete wheel."""
    return {
        "example_pkg/__init__.py": b"",
        "example_pkg/py.typed": b"",
        DIST + "METADATA": _metadata(),
        DIST + "licenses/LICENSES/AGPL-3.0-or-later.txt": b"licence",
        DIST + "licenses/NOTICE.md": b"notice",
    }


def make_wheel(
    path: Path, members: dict[str, bytes] | None = None, *, rows: list[list[str]] | None = None
) -> Path:
    """Write a wheel whose record verifies unless ``rows`` replaces it."""
    if members is None:
        members = _members()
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


def _python(root: Path) -> Path:
    """Give ``root`` its own environment folder that uses this checkout's real uv and packages.

    Only links are created, so a test may remove one without touching the locked environment.
    """
    environment = root / ".venv"
    (environment / "bin").mkdir(parents=True)
    for name in ("bin/uv", "bin/python", "lib", "pyvenv.cfg"):
        (environment / name).symlink_to(ROOT / ".venv" / name)
    return environment


def _checkout(root: Path, cases: list[object] | None = None) -> Path:
    """Export this checkout's index into ``root``: the real project, ready to be broken in one place."""
    assert export_index(ROOT, root) is None
    _python(root)
    if cases is not None:
        (root / CASES).write_text(json.dumps({"cases": cases}), encoding="utf-8")
    return root


def _change(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (path.name, old)
    path.write_text(text.replace(old, new), encoding="utf-8")


def _initialiser(root: Path) -> Path:
    return root / "src" / PACKAGE_NAME / "__init__.py"


def _run_tool(*arguments: str, **environment: str) -> tuple[int, dict[str, Any]]:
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


def test_outside_temporary() -> None:
    """Accept a base outside the checkout and refuse the checkout itself or a directory inside it."""
    base = Path(tempfile.gettempdir()).resolve()
    assert outside_temporary(ROOT) == base
    for root in (base, base.parent):
        assert outside_temporary(root) == BoundaryIssue("TMPDIR", "temporary_inside_checkout")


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


@pytest.mark.parametrize(
    "name",
    [
        "example_pkg/py.typed",
        DIST + "licenses/LICENSES/AGPL-3.0-or-later.txt",
        DIST + "licenses/NOTICE.md",
    ],
)
def test_required_members(tmp_path: Path, name: str) -> None:
    """Refuse a wheel without its typing marker, its licence or its notice."""
    members = _members()
    del members[name]
    issues = inspect_wheel(make_wheel(tmp_path / "a.whl", members), PROJECT, PACKAGE)
    assert BoundaryIssue(name, "required_member_missing") in issues


def test_record_refusals(tmp_path: Path) -> None:
    """Refuse an incomplete, malformed or wrong record."""
    members = {
        "example_pkg/__init__.py": b"x",
        "example_pkg/py.typed": b"",
        DIST + "METADATA": _metadata(),
        DIST + "licenses/LICENSES/AGPL-3.0-or-later.txt": b"licence",
        DIST + "licenses/NOTICE.md": b"notice",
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


def test_build_failures(tmp_path: Path) -> None:
    """Report an absent builder, a project that does not build and a folder with a second wheel."""
    output = tmp_path / "dist"
    output.mkdir()
    source = tmp_path / "source"
    source.mkdir()
    assert build_wheel(source, source, output, tmp_path / "cache") == BoundaryIssue(
        "build", "build_unavailable", 3
    )
    failed = BoundaryIssue("build", "wheel_build_failed")
    assert build_wheel(ROOT, source, output, tmp_path / "cache") == failed
    make_wheel(output / "earlier.whl")
    assert build_wheel(ROOT, ROOT, output, tmp_path / "cache") == failed
    assert len(list(output.glob("*.whl"))) == 2


def test_a_wheel_this_interpreter_refuses_is_not_installed(tmp_path: Path) -> None:
    """Report a real installation that fails: the built project needs a later Python."""
    root = _checkout(tmp_path / "checkout")
    _change(root / "pyproject.toml", SELECTED["requires-python"], ">=3.99")
    issues, facts = check_boundary(root)
    assert issues == (BoundaryIssue("install", "wheel_install_failed"),)
    assert str(facts["wheel"]).endswith(".whl")


def _building(root: Path, *, before: str = "pass", after: str = "pass") -> None:
    """Let the project's own build run a statement before or after it builds the real wheel."""
    _change(root / "pyproject.toml", 'build-backend = "poetry.core.masonry.api"', BACKEND)
    (root / "changing.py").write_text(
        "from pathlib import Path\n\nfrom poetry.core.masonry import api\n\n\n"
        "def build_wheel(directory, config_settings=None, metadata_directory=None):\n"
        f"    {before}\n"
        "    name = api.build_wheel(directory, config_settings, metadata_directory)\n"
        f"    {after}\n"
        "    return name\n",
        encoding="utf-8",
    )


def test_an_installer_that_disappears_is_unavailable(tmp_path: Path) -> None:
    """Report an installer the project's own build removed after it had built the wheel."""
    root = _checkout(tmp_path / "checkout")
    _building(root, after='Path(".venv/bin/uv").unlink()')
    assert check_boundary(root)[0] == (BoundaryIssue("install", "install_unavailable", 3),)


def _module(root: Path) -> Path:
    return root / "src" / (MODULES[0].replace(".", "/") + ".py")


def _append(path: Path, text: str) -> None:
    with path.open("a", encoding="utf-8") as module:
        module.write(text)


def _refusals(root: Path) -> list[tuple[str, str]]:
    """Return what the boundary says about the installed package of a checkout without cases."""
    reasons = [(issue.path, issue.code) for issue in check_boundary(root)[0]]
    assert reasons.pop() == (CASES, "no_boundary_cases")
    return reasons


def test_an_installed_package_that_states_other_facts_is_refused(tmp_path: Path) -> None:
    """Refuse a real package whose own version and exports differ from the declared ones."""
    root = _checkout(tmp_path / "checkout", [])
    _append(_initialiser(root), '\n__version__ = "9.9"\n')
    _append(_module(root), '\n__all__ = [*__all__, "other"]\n')
    assert _refusals(root) == [
        (PACKAGE_NAME, "installed_version_differs"),
        (MODULES[0], "installed_exports_differ"),
    ]


def test_a_build_that_changes_the_project_is_refused(tmp_path: Path) -> None:
    """Refuse a real wheel whose build changed the version and the commands of the project."""
    root = _checkout(tmp_path / "checkout", [])
    version = f'version = "{SELECTED["version"]}"'
    scripts = "[project.scripts]\n"
    assert all(
        (root / "pyproject.toml").read_text().count(text) == 1 for text in (version, scripts)
    )
    changed = f"p.read_text().replace({version!r}, 'version = \"9.9\"')"
    changed += f".replace({scripts!r}, {scripts + 'other = "json:dumps"' + chr(10)!r})"
    _building(root, before=f'p = Path("pyproject.toml"); p.write_text({changed})')
    reasons = _refusals(root)
    assert (f"{PACKAGE_NAME}-{SELECTED['version']}.dist-info/", "metadata_missing") in reasons
    assert reasons[-2:] == [
        (PACKAGE_NAME, "installed_version_differs"),
        ("console_scripts", "installed_scripts_differ"),
    ]


def test_a_module_imported_from_elsewhere_is_refused(tmp_path: Path) -> None:
    """Refuse a real package that takes a capability's module from outside its installation."""
    root = _checkout(tmp_path / "checkout", [])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    shutil.copyfile(_module(root), elsewhere / _module(root).name)
    _append(_initialiser(root), f"\n__path__.insert(0, {str(elsewhere)!r})\n")
    assert _refusals(root) == [(MODULES[0], "imported_outside_installation")]


@pytest.mark.parametrize(
    ("report", "reasons"),
    [
        ("[]", [("probe", "probe_report_invalid")]),
        (
            '{"modules": []}',
            [
                (PACKAGE_NAME, "imported_outside_installation"),
                (PACKAGE_NAME, "installed_version_differs"),
                ("console_scripts", "installed_scripts_differ"),
                *[(module, "imported_outside_installation") for module in MODULES],
            ],
        ),
    ],
)
def test_a_package_that_writes_the_report_itself_is_refused(
    tmp_path: Path, report: str, reasons: list[tuple[str, str]]
) -> None:
    """Refuse a real package that prints a report of another shape and ends the probe."""
    root = _checkout(tmp_path / "checkout", [])
    _append(_initialiser(root), f"\nimport os\n\nos.write(1, {report.encode()!r})\nos._exit(0)\n")
    assert _refusals(root) == reasons


def test_a_right_report_from_a_failing_process_is_refused(tmp_path: Path) -> None:
    """Refuse the probe of a real package that reports the right facts but ends its process badly."""
    root = _checkout(tmp_path / "checkout", [])
    _append(
        _initialiser(root),
        "\nimport atexit\nimport os\nimport sys\n\n"
        "atexit.register(lambda: (sys.stdout.flush(), os._exit(3)))\n",
    )
    assert _refusals(root) == [("probe", "probe_report_invalid")]


def test_an_inventory_entry_without_a_list_declares_no_name() -> None:
    """Read the declared names of an entry only from a list."""
    assert wheel_boundary._declared({"public_entry_points": "main"}) == []


def test_case_refusals(tmp_path: Path) -> None:
    """Run real cases against the installed command and refuse each malformed or differing one."""
    actual = json.loads((ROOT / CASES).read_text(encoding="utf-8"))["cases"][0]
    command = actual["argv"][0]
    text = {
        "name": "text",
        "argv": [command, "--help"],
        "files": {"note.txt": "text"},
        "exit": 0,
        "report": {"a": 1},
    }
    malformed: list[object] = [
        1,
        {**actual, "name": "no-arguments", "argv": []},
        {**actual, "name": "other-command", "argv": ["other"]},
        {**actual, "name": "files-list", "files": []},
        {**actual, "name": "report-list", "report": []},
        {**actual, "name": "exit-text", "exit": "0"},
    ]
    differing = [
        {**actual, "name": "other-exit", "exit": 99},
        {**actual, "name": "other-report", "report": {"absent-field": 1}},
        text,
    ]
    issues, facts = check_boundary(
        _checkout(tmp_path / "checkout", [actual, *malformed, *differing])
    )
    assert [(issue.path, issue.code) for issue in issues] == [
        (CASES, "case_invalid"),
        ("no-arguments", "case_invalid"),
        ("other-command", "case_invalid"),
        ("files-list", "case_invalid"),
        ("report-list", "case_invalid"),
        ("exit-text", "case_invalid"),
        ("other-exit", "case_exit_differs"),
        ("other-report", "case_report_differs"),
        ("text", "case_report_differs"),
    ]
    assert facts["cases"] == 10


def test_lock_names() -> None:
    """Read normalised distribution names from the actual lock."""
    names = wheel_boundary._lock_names(ROOT)
    assert "poetry-core" in names
    assert SELECTED["name"] not in names


def test_boundary_refusals_before_building(tmp_path: Path) -> None:
    """Refuse an invalid root, a missing project, an inside temporary base and missing cases."""
    assert check_boundary(Path("bad\0root")) == (
        (BoundaryIssue("invocation", "invalid_root", 4),),
        {},
    )
    assert check_boundary(tmp_path)[0] == (
        BoundaryIssue("pyproject.toml", "project_metadata_unavailable", 3),
    )
    inner = ROOT / ".tool-cache" / "tmp"
    inner.mkdir(parents=True, exist_ok=True)
    code, report = _run_tool("--json", TMPDIR=str(inner))
    assert (code, report["reasons"]) == (
        2,
        [{"path": "TMPDIR", "code": "temporary_inside_checkout"}],
    )
    root = _checkout(tmp_path / "checkout")
    (root / CASES).unlink()
    assert check_boundary(root)[0] == (BoundaryIssue(CASES, "boundary_inputs_unavailable", 3),)


def test_boundary_keeps_a_name_collision_and_stops_at_the_build(tmp_path: Path) -> None:
    """Report a lock that already holds the project's name, and stop where its build fails."""
    root = _checkout(tmp_path / "checkout")
    with (root / "requirements-dev.txt").open("a", encoding="utf-8") as lock:
        lock.write(f"{SELECTED['name']}==1.0\n")
    shutil.rmtree(root / "src")
    assert check_boundary(root) == (
        (
            BoundaryIssue("requirements-dev.txt", "distribution_name_collides"),
            BoundaryIssue("build", "wheel_build_failed"),
        ),
        {},
    )


def test_an_installed_package_that_does_not_import_is_refused(tmp_path: Path) -> None:
    """Refuse the failed probe of a real package that raises on import, and an empty case list."""
    root = _checkout(tmp_path / "checkout", [])
    _append(_initialiser(root), '\nraise RuntimeError("not importable")\n')
    issues, facts = check_boundary(root)
    assert [(issue.path, issue.code) for issue in issues] == [
        ("probe", "probe_report_invalid"),
        (CASES, "no_boundary_cases"),
    ]
    assert "cases" not in facts


def test_an_installed_package_that_hangs_is_unavailable(tmp_path: Path) -> None:
    """Stop the probe and the case of a real package whose import never returns, both in time."""
    actual = json.loads((ROOT / CASES).read_text(encoding="utf-8"))["cases"][0]
    root = _checkout(tmp_path / "checkout", [actual])
    _append(_initialiser(root), "\nwhile True:\n    pass\n")
    started = time.monotonic()
    issues, facts = check_boundary(root, child_timeout=1.0)
    assert time.monotonic() - started < wheel_boundary.CHILD_TIMEOUT
    assert issues == (BoundaryIssue("child", "child_unavailable", 3),) * 2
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


def test_a_report_that_cannot_be_written_is_unavailable(tmp_path: Path) -> None:
    """Return unavailable when the report stream is closed, but never hide a worse status."""
    closed = io.StringIO()
    closed.close()
    root = _checkout(tmp_path / "checkout")
    shutil.rmtree(root / "src")
    assert main(["--root", str(root)], output=closed) == 3
    assert main(["--unknown"], output=closed) == 4


def test_command_runs_as_a_real_process() -> None:
    """Report unknown arguments from the real command."""
    code, report = _run_tool("--unknown")
    assert (code, report["status"]) == (4, "invalid")
