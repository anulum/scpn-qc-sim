# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — release tag check tests
"""Tests of the release tag check against real Git repositories."""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from release_check import main
from repro_build import export_index
from workflow_rules import RELEASE_ENVIRONMENT, RELEASE_JOBS, RELEASE_WHEEL_CHECK

ROOT = Path(__file__).resolve().parents[1]
GIT = "/usr/bin/git"
VERSION_LINE = re.compile(r'(?m)^((?:__version__|version) = )"[^"]+"$')
IDENTITY = ["-c", "user.name=release-check", "-c", "user.email=release-check@invalid"]


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(
        [GIT, *IDENTITY, *arguments], cwd=root, check=True, timeout=300, capture_output=True
    )


def _repository(root: Path, version: object = "1.2.0", *, on_main: bool = True) -> Path:
    """Make a repository whose HEAD holds ``version``, on main or on a side commit."""
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    value = json.dumps(version) if isinstance(version, str) else "1"
    (root / "pyproject.toml").write_text(f'[project]\nname = "demo"\nversion = {value}\n')
    _git(root, "add", "pyproject.toml")
    _git(root, "commit", "-q", "-m", "release")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    if not on_main:
        (root / "extra").write_text("unreviewed")
        _git(root, "add", "extra")
        _git(root, "commit", "-q", "-m", "side")
    return root


def _report(arguments: list[str]) -> tuple[int, dict[str, object]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    return code, json.loads(stream.getvalue())


def _codes(report: dict[str, object]) -> list[str]:
    reasons = report["reasons"]
    assert isinstance(reasons, list)
    return [str(reason["code"]) for reason in reasons]


def test_a_tag_naming_the_version_of_a_commit_on_main_is_released(tmp_path: Path) -> None:
    """Admit v1.2.0 for version 1.2.0 at a commit that main contains."""
    root = _repository(tmp_path / "repo")
    code, report = _report(["--root", str(root), "--json", "--tag", "v1.2.0"])
    assert (code, report["status"], report["version"], _codes(report)) == (0, "pass", "1.2.0", [])


@pytest.mark.parametrize(
    ("version", "on_main", "tag", "codes"),
    [
        ("1.2.0", True, "v1.2.1", ["tag_differs_from_version"]),
        ("1.2.0", True, "1.2.0", ["tag_differs_from_version"]),
        ("1.2.0.dev0", True, "v1.2.0.dev0", ["version_not_a_release"]),
        ("1.2.0+local", True, "v1.2.0+local", ["version_not_a_release"]),
        ("1.2.0", False, "v1.2.0", ["commit_not_on_main"]),
        (1, True, "v1", ["version_unavailable"]),
    ],
    ids=["other_version", "no_prefix", "development", "local", "off_main", "not_text"],
)
def test_a_tag_that_cannot_be_released_is_refused(
    tmp_path: Path, version: object, on_main: bool, tag: str, codes: list[str]
) -> None:
    """Refuse a tag that differs from the version, a non-release version and a commit off main."""
    root = _repository(tmp_path / "repo", version, on_main=on_main)
    code, report = _report(["--root", str(root), "--json", "--tag", tag])
    assert (code, report["status"], _codes(report)) == (2, "refused", codes)


def test_a_missing_project_or_main_is_refused(tmp_path: Path) -> None:
    """Refuse a checkout without a readable project, without main, or that is not there at all."""
    root = tmp_path / "bare"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "pyproject.toml").write_text("[tool.other]\n")
    code, report = _report(["--root", str(root), "--json", "--tag", "v1"])
    assert (code, _codes(report)) == (2, ["version_unavailable", "main_unavailable"])
    code, report = _report(["--root", str(tmp_path / "absent"), "--json", "--tag", "v1"])
    assert (code, _codes(report)) == (2, ["version_unavailable", "main_unavailable"])


def _run_tool(root: Path, *arguments: str, tag: str) -> tuple[int, dict[str, object]]:
    """Run the check as the workflow does: a script whose environment carries the pushed tag."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(ROOT / "tools" / "release_check.py"),
            "--root",
            str(root),
            *arguments,
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "RELEASE_TAG": tag},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.stdout, result.stderr
    return result.returncode, json.loads(result.stdout)


def test_the_workflow_environment_names_the_tag(tmp_path: Path) -> None:
    """Read the tag from RELEASE_TAG, let an argument override it, and refuse an empty one."""
    root = _repository(tmp_path / "repo")
    code, report = _run_tool(root, "--json", tag="v1.2.0")
    assert (code, report["status"], report["tag"]) == (0, "pass", "v1.2.0")
    code, report = _run_tool(root, "--json", "--tag", "v9.9.9", tag="v1.2.0")
    assert (code, report["tag"], _codes(report)) == (2, "v9.9.9", ["tag_differs_from_version"])
    code, report = _run_tool(root, "--json", tag="")
    assert (code, report["status"], _codes(report)) == (4, "invalid", ["tag_or_arguments_invalid"])


@pytest.mark.parametrize("arguments", [["--unknown", "--tag", "v1.2.0"], ["--tag"]])
def test_invalid_arguments_are_refused(tmp_path: Path, arguments: list[str]) -> None:
    """Refuse an unknown argument and a tag option without its value."""
    root = _repository(tmp_path / "repo")
    code, report = _report(["--root", str(root), *arguments])
    assert (code, report["status"], _codes(report)) == (4, "invalid", ["tag_or_arguments_invalid"])


def _release(tmp_path: Path, tag: str) -> tuple[Path, list[int]]:
    """Run the build job's own commands, in its own environment, on a tagged copy of this project.

    The copy holds the files of this checkout's index at version 1.0.0, committed on main. Only the
    step that installs the locked tools is replaced, by a link to this checkout's environment.
    """
    checkout = tmp_path / "checkout"
    assert export_index(ROOT, checkout) is None
    for path in (checkout / "pyproject.toml", *checkout.glob("src/*/__init__.py")):
        text, count = VERSION_LINE.subn(r'\g<1>"1.0.0"', path.read_text(encoding="utf-8"))
        assert count == 1, path.name
        path.write_text(text, encoding="utf-8")
    _git(checkout, "init", "-q", "-b", "main")
    _git(checkout, "add", "--all", "--force")
    _git(checkout, "commit", "-q", "-m", "release")
    _git(checkout, "update-ref", "refs/remotes/origin/main", "HEAD")
    (checkout / ".venv").symlink_to(ROOT / ".venv")
    runner = tmp_path / "runner"
    runner.mkdir()
    environment = {
        name: str(value).replace("$" + "{{ github.workspace }}", str(checkout))
        for name, value in RELEASE_ENVIRONMENT.items()
    }
    steps = RELEASE_JOBS["build"]["steps"]
    assert isinstance(steps, list)
    commands = [step["run"] for step in steps if "run" in step and "uv venv" not in step["run"]]
    statuses: list[int] = []
    for command in commands:
        completed = subprocess.run(
            ["/usr/bin/bash", "-e", "-o", "pipefail", "-c", command],
            cwd=checkout,
            env={**os.environ, **environment, "RUNNER_TEMP": str(runner), "RELEASE_TAG": tag},
            capture_output=True,
            check=False,
            timeout=300,
        )
        statuses.append(completed.returncode)
        if completed.returncode != 0:
            break
    return checkout, statuses


def test_the_release_chain_turns_a_tag_into_exactly_one_wheel(tmp_path: Path) -> None:
    """Carry a tag through every build command to the one wheel the publishing job admits."""
    checkout, statuses = _release(tmp_path, "v1.0.0")
    assert statuses == [0, 0, 0]
    guard = ["/usr/bin/bash", "-e", "-o", "pipefail", "-c", RELEASE_WHEEL_CHECK]
    assert subprocess.run(guard, cwd=checkout, check=False, timeout=300).returncode == 0
    (wheel,) = (checkout / "dist").iterdir()
    assert "-1.0.0-" in wheel.name


def test_the_release_chain_stops_at_a_wrong_tag(tmp_path: Path) -> None:
    """Build nothing when the tag names another version."""
    checkout, statuses = _release(tmp_path, "v1.0.1")
    assert statuses[:-1] == [0] and statuses[-1] != 0
    assert not (checkout / "dist").exists()
