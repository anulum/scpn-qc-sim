# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — installed-artefact boundary
"""Build the wheel offline, install it outside the checkout and exercise what users install.

The build uses the hash-locked backend already installed in ``.venv``, so nothing is
fetched. The wheel goes into a fresh environment in a temporary directory outside the
checkout, with no dependencies and no index. Every check then runs in an isolated child
interpreter whose working directory is outside the checkout and whose environment has no
``PYTHONPATH``, and it proves that the package was imported from the installed location.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import tomllib
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from check_repository_metadata import CAPABILITIES
from command_runner import ChildUnavailableError, run_child
from repository_policy import InventoryIssue, admit_root

GATE = "wheel_boundary"
#: A fixed build date: 1980-01-01, the earliest ZIP timestamp, never the wall clock.
SOURCE_DATE_EPOCH = 315532800
UV = ".venv/bin/uv"
PYTHON = ".venv/bin/python"
CASES = "tools/wheel_boundary_cases.json"
MAX_REPORT_BYTES = 1_048_576
CHILD_TIMEOUT = 300.0
_PROBE = """
import importlib, importlib.metadata as md, json, sys, sysconfig
from pathlib import Path
spec = json.loads(sys.argv[1])
package = importlib.import_module(spec["import_name"])
purelib = Path(sysconfig.get_path("purelib")).resolve()
modules = {}
for name in spec["modules"]:
    module = importlib.import_module(name)
    modules[name] = {
        "all": sorted(getattr(module, "__all__", [])),
        "installed": Path(module.__file__).resolve().is_relative_to(purelib),
    }
scripts = sorted(e.name for e in md.distribution(spec["distribution"]).entry_points if e.group == "console_scripts")
print(json.dumps({
    "installed": Path(package.__file__).resolve().is_relative_to(purelib),
    "version": getattr(package, "__version__", None),
    "metadata_version": md.version(spec["distribution"]),
    "modules": modules,
    "scripts": scripts,
}, sort_keys=True))
"""


@dataclass(frozen=True)
class BoundaryIssue:
    """Locate one boundary refusal without echoing child output.

    Parameters
    ----------
    path : str
        The wheel member, case or step concerned.
    code : str
        Fixed diagnostic identifier.
    exit_code : int
        Refusal (2), unavailable tool or input (3) or invalid invocation (4).
    """

    path: str
    code: str
    exit_code: int = 2


@dataclass(frozen=True)
class Project:
    """The packaging facts selected by ``pyproject.toml``."""

    distribution: str
    import_name: str
    version: str
    requires_python: str
    license_expression: str
    scripts: tuple[str, ...]


def read_project(root: Path) -> Project | BoundaryIssue:
    """Read the packaging facts the wheel must reproduce.

    Parameters
    ----------
    root : pathlib.Path
        An admitted repository root.

    Returns
    -------
    Project or BoundaryIssue
        The selected facts, or a refusal when ``pyproject.toml`` lacks them.
    """
    try:
        data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        project = data["project"]
        distribution = str(project["name"])
        return Project(
            distribution=distribution,
            import_name=distribution.replace("-", "_"),
            version=str(project["version"]),
            requires_python=str(project["requires-python"]),
            license_expression=str(project["license"]),
            scripts=tuple(sorted(project.get("scripts", {}))),
        )
    except (OSError, UnicodeError, tomllib.TOMLDecodeError, KeyError, TypeError):
        return BoundaryIssue("pyproject.toml", "project_metadata_unavailable", 3)


def outside_temporary(root: Path) -> Path | BoundaryIssue:
    """Return the temporary base, refusing one inside the checkout.

    Parameters
    ----------
    root : pathlib.Path
        The admitted checkout.

    Returns
    -------
    pathlib.Path or BoundaryIssue
        The resolved temporary base, or ``temporary_inside_checkout``.
    """
    base = Path(tempfile.gettempdir()).resolve()
    if base == root or base.is_relative_to(root):
        return BoundaryIssue("TMPDIR", "temporary_inside_checkout")
    return base


def build_wheel(root: Path, source: Path, output: Path, cache: Path) -> Path | BoundaryIssue:
    """Build one wheel from ``source`` offline with the hash-locked backend.

    Parameters
    ----------
    root : pathlib.Path
        The checkout whose ``.venv`` holds the locked uv, interpreter and backend.
    source : pathlib.Path
        The project directory to build.
    output : pathlib.Path
        An empty directory for the wheel.
    cache : pathlib.Path
        A private uv cache directory.

    Returns
    -------
    pathlib.Path or BoundaryIssue
        The single built wheel, or a refusal.
    """
    command = [
        str(root / UV),
        "build",
        "--wheel",
        "--offline",
        "--no-config",
        "--no-build-isolation",
        "--python",
        str(root / PYTHON),
        "--out-dir",
        str(output),
        str(source),
    ]
    environment = _environment(cache)
    environment["SOURCE_DATE_EPOCH"] = str(SOURCE_DATE_EPOCH)
    try:
        returncode, _ = run_child(command, cwd=source, timeout=300, environment=environment)
    except ChildUnavailableError:
        return BoundaryIssue("build", "build_unavailable", 3)
    wheels = sorted(output.glob("*.whl"))
    if returncode != 0 or len(wheels) != 1:
        return BoundaryIssue("build", "wheel_build_failed")
    return wheels[0]


def _environment(cache: Path) -> dict[str, str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV"}
        and not key.startswith("UV_")
    }
    environment["UV_CACHE_DIR"] = str(cache)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def _record_issues(archive: zipfile.ZipFile, record_name: str) -> list[BoundaryIssue]:
    issues: list[BoundaryIssue] = []
    rows = list(csv.reader(io.StringIO(archive.read(record_name).decode("utf-8"))))
    listed = {row[0] for row in rows if row}
    if listed != set(archive.namelist()):
        issues.append(BoundaryIssue(record_name, "record_incomplete"))
    for row in rows:
        if len(row) != 3:
            issues.append(BoundaryIssue(record_name, "record_malformed"))
            continue
        name, digest, size = row
        if name == record_name:
            continue
        data = archive.read(name) if name in archive.namelist() else b""
        expected = (
            "sha256="
            + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        )
        if digest != expected or size != str(len(data)):
            issues.append(BoundaryIssue(name, "record_digest_mismatch"))
    return issues


def inspect_wheel(
    wheel: Path, project: Project, package_files: frozenset[str]
) -> tuple[BoundaryIssue, ...]:
    """Check wheel members, metadata and the record against the selected project.

    Parameters
    ----------
    wheel : pathlib.Path
        The built wheel.
    project : Project
        The selected packaging facts.
    package_files : frozenset of str
        Tracked files under ``src/<import_name>/``, relative to ``src``.

    Returns
    -------
    tuple of BoundaryIssue
        Every member outside the package and its metadata, every missing or
        unexpected package file, every metadata field that differs and every
        record entry that does not verify.
    """
    dist_info = f"{project.import_name}-{project.version}.dist-info/"
    try:
        archive = zipfile.ZipFile(wheel)
    except (OSError, zipfile.BadZipFile):
        return (BoundaryIssue(wheel.name, "wheel_unreadable"),)
    with archive:
        names = set(archive.namelist())
        issues = [
            BoundaryIssue(name, "member_outside_package")
            for name in sorted(names)
            if not name.startswith((project.import_name + "/", dist_info))
        ]
        packaged = {name for name in names if name.startswith(project.import_name + "/")}
        if packaged != set(package_files):
            issues.append(BoundaryIssue(project.import_name, "package_files_differ"))
        for required in (
            f"{project.import_name}/py.typed",
            dist_info + "licenses/LICENSES/AGPL-3.0-or-later.txt",
            dist_info + "licenses/NOTICE.md",
        ):
            if required not in names:
                issues.append(BoundaryIssue(required, "required_member_missing"))
        if dist_info + "METADATA" not in names or dist_info + "RECORD" not in names:
            return (*issues, BoundaryIssue(dist_info, "metadata_missing"))
        metadata = archive.read(dist_info + "METADATA").decode("utf-8").split("\n\n", 1)[0]
        fields: dict[str, str] = {}
        for line in metadata.splitlines():
            key, _, value = line.partition(": ")
            fields.setdefault(key, value)
        for key, expected in (
            ("Name", project.distribution),
            ("Version", project.version),
            ("Requires-Python", project.requires_python),
            ("License-Expression", project.license_expression),
        ):
            if fields.get(key) != expected:
                issues.append(
                    BoundaryIssue(
                        dist_info + "METADATA", "metadata_" + key.lower().replace("-", "_")
                    )
                )
        issues.extend(_record_issues(archive, dist_info + "RECORD"))
    return tuple(issues)


def _install(root: Path, wheel: Path, environment_dir: Path, cache: Path) -> Path | BoundaryIssue:
    environment = _environment(cache)
    python = environment_dir / "bin" / "python"
    for command in (
        [
            str(root / UV),
            "venv",
            "--offline",
            "--no-config",
            "--python",
            str(root / PYTHON),
            str(environment_dir),
        ],
        [
            str(root / UV),
            "pip",
            "install",
            "--offline",
            "--no-config",
            "--no-index",
            "--no-deps",
            "--python",
            str(python),
            str(wheel),
        ],
    ):
        try:
            returncode, _ = run_child(
                command, cwd=environment_dir.parent, timeout=300, environment=environment
            )
        except ChildUnavailableError:
            return BoundaryIssue("install", "install_unavailable", 3)
        if returncode != 0:
            return BoundaryIssue("install", "wheel_install_failed")
    return python


def _child(
    command: Sequence[str], work: Path, cache: Path, timeout: float
) -> tuple[int, object] | BoundaryIssue:
    with tempfile.TemporaryFile() as stdout:
        try:
            returncode, _ = run_child(
                command, cwd=work, timeout=timeout, environment=_environment(cache), stdout=stdout
            )
        except ChildUnavailableError:
            return BoundaryIssue("child", "child_unavailable", 3)
        stdout.seek(0)
        raw = stdout.read(MAX_REPORT_BYTES + 1)
    try:
        return returncode, json.loads(raw)
    except ValueError:
        return returncode, None


def _declared(entry: Mapping[str, object]) -> list[str]:
    declared = entry.get("public_entry_points")
    return sorted(str(item) for item in declared) if isinstance(declared, list) else []


def _population_issues(probe: object, project: Project) -> list[BoundaryIssue]:
    if not isinstance(probe, dict):
        return [BoundaryIssue("probe", "probe_report_invalid")]
    issues: list[BoundaryIssue] = []
    if probe.get("installed") is not True:
        issues.append(BoundaryIssue(project.import_name, "imported_outside_installation"))
    if probe.get("version") != project.version or probe.get("metadata_version") != project.version:
        issues.append(BoundaryIssue(project.import_name, "installed_version_differs"))
    if probe.get("scripts") != list(project.scripts):
        issues.append(BoundaryIssue("console_scripts", "installed_scripts_differ"))
    modules = probe.get("modules")
    modules = modules if isinstance(modules, dict) else {}
    for entry in CAPABILITIES:
        name = str(entry["module"])
        found = modules.get(name)
        if not isinstance(found, dict) or found.get("installed") is not True:
            issues.append(BoundaryIssue(name, "imported_outside_installation"))
        elif found.get("all") != _declared(entry):
            issues.append(BoundaryIssue(name, "installed_exports_differ"))
    return issues


def _case_issues(
    case: Mapping[str, object],
    environment_dir: Path,
    work: Path,
    cache: Path,
    project: Project,
    timeout: float,
) -> list[BoundaryIssue]:
    name = str(case.get("name"))
    argv = case.get("argv")
    files = case.get("files")
    expected = case.get("report")
    if (
        not isinstance(argv, list)
        or not argv
        or argv[0] not in project.scripts
        or not isinstance(files, dict)
        or not isinstance(expected, dict)
        or type(case.get("exit")) is not int
    ):
        return [BoundaryIssue(name, "case_invalid", 4)]
    directory = work / name
    directory.mkdir()
    for relative, text in sorted(files.items()):
        (directory / str(relative)).write_text(str(text), encoding="utf-8")
    result = _child(
        [str(environment_dir / "bin" / str(argv[0])), *map(str, argv[1:])],
        directory,
        cache,
        timeout,
    )
    if isinstance(result, BoundaryIssue):
        return [result]
    returncode, report = result
    if returncode != case["exit"]:
        return [BoundaryIssue(name, "case_exit_differs")]
    if not isinstance(report, dict) or any(
        report.get(key) != value for key, value in expected.items()
    ):
        return [BoundaryIssue(name, "case_report_differs")]
    return []


def _package_files(root: Path, project: Project) -> frozenset[str]:
    base = root / "src"
    return frozenset(
        path.relative_to(base).as_posix()
        for path in (base / project.import_name).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )


def _lock_names(root: Path) -> frozenset[str]:
    names: set[str] = set()
    for line in (root / "requirements-dev.txt").read_text(encoding="utf-8").splitlines():
        match = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)==", line)
        if match:
            names.add(re.sub(r"[-_.]+", "-", match.group(1)).lower())
    return frozenset(names)


def check_boundary(
    root: Path, *, child_timeout: float = CHILD_TIMEOUT
) -> tuple[tuple[BoundaryIssue, ...], dict[str, object]]:
    """Run the whole installed-artefact boundary.

    Parameters
    ----------
    root : pathlib.Path
        The caller-selected checkout.
    child_timeout : float
        Seconds after which the probe or one case of the installed package is stopped and
        reported as unavailable.

    Returns
    -------
    tuple
        Every diagnosis, and facts about the wheel that was checked.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (BoundaryIssue("invocation", "invalid_root", 4),), {}
    root = admitted
    project = read_project(root)
    if isinstance(project, BoundaryIssue):
        return (project,), {}
    base = outside_temporary(root)
    if isinstance(base, BoundaryIssue):
        return (base,), {}
    try:
        cases = json.loads((root / CASES).read_text(encoding="utf-8"))["cases"]
        locked = _lock_names(root)
    except (OSError, UnicodeError, ValueError, KeyError, TypeError):
        return (BoundaryIssue(CASES, "boundary_inputs_unavailable", 3),), {}
    issues: list[BoundaryIssue] = []
    if project.import_name.replace("_", "-") in locked:
        issues.append(BoundaryIssue("requirements-dev.txt", "distribution_name_collides"))
    with tempfile.TemporaryDirectory(prefix="wheel-boundary-", dir=base) as temporary:
        work = Path(temporary)
        cache = work / "uv-cache"
        (work / "dist").mkdir()
        wheel = build_wheel(root, root, work / "dist", cache)
        if isinstance(wheel, BoundaryIssue):
            return (*issues, wheel), {}
        facts: dict[str, object] = {
            "wheel": wheel.name,
            "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        }
        issues.extend(inspect_wheel(wheel, project, _package_files(root, project)))
        python = _install(root, wheel, work / "environment", cache)
        if isinstance(python, BoundaryIssue):
            return (*issues, python), facts
        (work / "cases").mkdir()
        spec = {
            "import_name": project.import_name,
            "distribution": project.distribution,
            "modules": [str(entry["module"]) for entry in CAPABILITIES],
        }
        probe = _child(
            [str(python), "-I", "-c", _PROBE, json.dumps(spec)],
            work / "cases",
            cache,
            child_timeout,
        )
        if isinstance(probe, BoundaryIssue):
            issues.append(probe)
        else:
            issues.extend(_population_issues(probe[1] if probe[0] == 0 else None, project))
        if not isinstance(cases, list) or not cases:
            issues.append(BoundaryIssue(CASES, "no_boundary_cases"))
        else:
            for case in cases:
                if isinstance(case, dict):
                    issues.extend(
                        _case_issues(
                            case,
                            work / "environment",
                            work / "cases",
                            cache,
                            project,
                            child_timeout,
                        )
                    )
                else:
                    issues.append(BoundaryIssue(CASES, "case_invalid", 4))
            facts["cases"] = len(cases)
    return tuple(issues), facts


class _Arguments(argparse.Namespace):
    root: str
    json: bool


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run the boundary and print one report.

    Parameters
    ----------
    argv : list of str or None
        Explicit arguments, or the process arguments.
    output : text stream or None
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        Zero when every check holds, 2 for a refusal, 3 for an unavailable tool
        or input and 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    try:
        args, unknown = parser.parse_known_args(argv, namespace=_Arguments())
    except argparse.ArgumentError:
        issues: tuple[BoundaryIssue, ...] = (BoundaryIssue("invocation", "invalid_arguments", 4),)
        facts: dict[str, object] = {}
    else:
        if unknown:
            issues, facts = (BoundaryIssue("invocation", "unknown_arguments", 4),), {}
        else:
            issues, facts = check_boundary(Path(args.root))
    exit_code = max((issue.exit_code for issue in issues), default=0)
    document = {
        "gate": GATE,
        "scope": "installed_wheel_boundary",
        "status": {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}[exit_code],
        "reasons": [{"path": issue.path, "code": issue.code} for issue in issues],
        **facts,
    }
    try:
        destination = sys.stdout if output is None else output
        destination.write(json.dumps(document, sort_keys=True, indent=2) + "\n")
        destination.flush()
    except (OSError, ValueError):
        return max(3, exit_code)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
