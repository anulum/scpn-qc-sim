# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — reproducible wheel comparison
"""Build the wheel from two independent exports and require byte-identical results.

Both exports hold only the files in the Git index, so untracked files never enter. They
sit at two paths of different lengths outside the checkout, and every modification time
of the second export is shifted by an hour. A leaked path, timestamp or stray file
therefore changes the second wheel. The scope is honest: this pure-Python wheel, for this
interpreter and platform, with no claim for the source distribution or other platforms.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TextIO

from command_runner import ChildUnavailableError, run_child
from repository_policy import InventoryIssue, admit_root
from wheel_boundary import (
    SOURCE_DATE_EPOCH,
    UV,
    BoundaryIssue,
    build_wheel,
    outside_temporary,
)

GATE = "repro_build"
MTIME_SHIFT_SECONDS = 3600


def export_index(root: Path, target: Path) -> BoundaryIssue | None:
    """Export the files in the Git index of ``root`` into the new directory ``target``.

    Parameters
    ----------
    root : pathlib.Path
        The admitted checkout.
    target : pathlib.Path
        A directory that does not exist yet.

    Returns
    -------
    BoundaryIssue or None
        A refusal when Git is unavailable or the export fails.
    """
    command = [
        "/usr/bin/git",
        "--no-optional-locks",
        "-c",
        "core.fsmonitor=false",
        "checkout-index",
        "--all",
        "--prefix=" + str(target) + "/",
    ]
    try:
        returncode, _ = run_child(command, cwd=root, timeout=300)
    except ChildUnavailableError:
        return BoundaryIssue("git", "export_unavailable", 3)
    if returncode != 0 or not target.is_dir():
        return BoundaryIssue("git", "export_failed")
    return None


def shift_mtimes(directory: Path, seconds: int) -> int:
    """Shift the modification time of every file below ``directory``.

    Parameters
    ----------
    directory : pathlib.Path
        An export directory.
    seconds : int
        The shift to add.

    Returns
    -------
    int
        The number of files shifted.
    """
    count = 0
    for path in sorted(directory.rglob("*")):
        if path.is_file() and not path.is_symlink():
            status = path.stat()
            os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + seconds * 1_000_000_000))
            count += 1
    return count


def _versions(root: Path) -> dict[str, str]:
    pins = (root / "requirements-dev.txt").read_text(encoding="utf-8")
    match = re.search(r"^poetry-core==([^\s\\]+)", pins, re.MULTILINE)
    try:
        _, raw = run_child([str(root / UV), "--version"], cwd=root, timeout=300)
        uv = raw.decode("utf-8").split()[1]
    except (ChildUnavailableError, UnicodeError, IndexError):
        uv = "unavailable"
    return {
        "poetry_core": match.group(1) if match else "unavailable",
        "uv": uv,
    }


def compare_builds(
    root: Path, dist: Path | None = None
) -> tuple[tuple[BoundaryIssue, ...], dict[str, object]]:
    """Build from two perturbed exports, compare the wheels and optionally deliver the first.

    Parameters
    ----------
    root : pathlib.Path
        The caller-selected checkout.
    dist : pathlib.Path or None
        A new or empty directory that receives the wheel, only when both builds are identical.

    Returns
    -------
    tuple
        Every diagnosis, and the recorded digest with its named inputs.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (BoundaryIssue("invocation", "invalid_root", 4),), {}
    root = admitted
    base = outside_temporary(root)
    if isinstance(base, BoundaryIssue):
        return (base,), {}
    with tempfile.TemporaryDirectory(prefix="repro-build-", dir=base) as temporary:
        work = Path(temporary)
        first = work / "a"
        second = work / "second-export-at-a-longer-path"
        digests: list[str] = []
        wheels: list[Path] = []
        for index, export in enumerate((first, second)):
            issue = export_index(root, export)
            if issue is not None:
                return (issue,), {}
            if index == 1 and shift_mtimes(export, MTIME_SHIFT_SECONDS) == 0:
                return (BoundaryIssue("export", "export_empty"),), {}
            output = work / f"dist-{index}"
            output.mkdir()
            wheel = build_wheel(root, export, output, work / f"cache-{index}")
            if isinstance(wheel, BoundaryIssue):
                return (wheel,), {}
            digests.append(hashlib.sha256(wheel.read_bytes()).hexdigest())
            wheels.append(wheel)
        if dist is not None and digests[0] == digests[1]:
            delivered = _deliver(wheels[0], dist)
            if isinstance(delivered, BoundaryIssue):
                return (delivered,), {}
    facts: dict[str, object] = {
        "wheel_sha256": digests[0],
        "inputs": {
            "source_date_epoch": SOURCE_DATE_EPOCH,
            "python": platform.python_version(),
            "platform": f"{platform.system()}-{platform.machine()}",
            **_versions(root),
        },
        "scope": "pure-Python wheel for this interpreter and platform; no sdist or other-platform claim",
    }
    if digests[0] != digests[1]:
        facts["second_wheel_sha256"] = digests[1]
        return (BoundaryIssue("wheel", "wheel_not_reproducible"),), facts
    return (), facts


def _deliver(wheel: Path, dist: Path) -> BoundaryIssue | None:
    """Copy the verified wheel into the new or empty directory ``dist``, the only file there."""
    try:
        dist.mkdir(parents=True, exist_ok=True)
        if any(dist.iterdir()):
            return BoundaryIssue("dist", "dist_not_empty")
        shutil.copyfile(wheel, dist / wheel.name)
    except OSError:
        return BoundaryIssue("dist", "dist_unavailable", 3)
    return None


class _Arguments(argparse.Namespace):
    root: str
    json: bool
    dist: str | None


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run the comparison and print one report.

    Parameters
    ----------
    argv : list of str or None
        Explicit arguments, or the process arguments.
    output : text stream or None
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        Zero for identical wheels, 2 for a refusal, 3 for an unavailable tool
        and 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--dist", default=None)
    try:
        args, unknown = parser.parse_known_args(argv, namespace=_Arguments())
    except argparse.ArgumentError:
        issues: tuple[BoundaryIssue, ...] = (BoundaryIssue("invocation", "invalid_arguments", 4),)
        facts: dict[str, object] = {}
    else:
        if unknown:
            issues, facts = (BoundaryIssue("invocation", "unknown_arguments", 4),), {}
        else:
            dist = None if args.dist is None else Path(args.dist)
            issues, facts = compare_builds(Path(args.root), dist)
    exit_code = max((issue.exit_code for issue in issues), default=0)
    document = {
        "gate": GATE,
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
