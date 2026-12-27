# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — release tag check
"""Require a release tag to name the final version of a commit that is on main.

The release workflow runs this before it builds anything. The tag must be ``v`` followed by
the exact version in ``pyproject.toml``; that version must be a final or pre-release, never a
development or local one; and the checked-out commit must be reachable from the fetched
``main`` branch, so a tag on an unreviewed commit is never published.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import TextIO

from command_runner import ChildUnavailableError, run_child

GATE = "release_check"
GIT = "/usr/bin/git"
MAIN = "refs/remotes/origin/main"
RELEASE_VERSION = re.compile(r"\d+(?:\.\d+)*(?:(?:a|b|rc)\d+)?(?:\.post\d+)?")


def _version(root: Path) -> str | None:
    try:
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    except (OSError, UnicodeError, tomllib.TOMLDecodeError, KeyError, TypeError):
        return None
    version = project.get("version") if isinstance(project, dict) else None
    return version if isinstance(version, str) else None


def check_release(root: Path, tag: str) -> tuple[list[dict[str, str]], dict[str, object]]:
    """Check ``tag`` against the project version and the main branch of ``root``.

    Parameters
    ----------
    root : pathlib.Path
        The checkout of the tagged commit, with the main branch fetched.
    tag : str
        The pushed tag name.

    Returns
    -------
    tuple
        Every reason the release is refused, as path and code, and the observed facts.
    """
    reasons: list[dict[str, str]] = []
    version = _version(root)
    facts: dict[str, object] = {"tag": tag, "version": version}
    if version is None:
        reasons.append({"path": "pyproject.toml", "code": "version_unavailable"})
    elif tag != "v" + version:
        reasons.append({"path": "tag", "code": "tag_differs_from_version"})
    if version is not None and RELEASE_VERSION.fullmatch(version) is None:
        reasons.append({"path": "pyproject.toml", "code": "version_not_a_release"})
    try:
        returncode, _ = run_child(
            [GIT, "merge-base", "--is-ancestor", "HEAD", MAIN], cwd=root, timeout=300
        )
    except ChildUnavailableError:
        returncode = -1
    if returncode == 1:
        reasons.append({"path": "git", "code": "commit_not_on_main"})
    elif returncode != 0:
        reasons.append({"path": "git", "code": "main_unavailable"})
    return reasons, facts


class _Arguments(argparse.Namespace):
    root: str
    json: bool
    tag: str | None


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run the check and print one report.

    Parameters
    ----------
    argv : list of str or None
        Explicit arguments, or the process arguments.
    output : text stream or None
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        Zero when the tag may be released, 2 for a refusal and 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--tag", default=None)
    try:
        args, unknown = parser.parse_known_args(argv, namespace=_Arguments())
    except argparse.ArgumentError:
        args, unknown = _Arguments(), ["invalid"]
    tag = "" if unknown else args.tag if args.tag is not None else os.environ.get("RELEASE_TAG", "")
    reasons: list[dict[str, str]] = [{"path": "invocation", "code": "tag_or_arguments_invalid"}]
    facts: dict[str, object] = {}
    exit_code = 4
    if tag:
        reasons, facts = check_release(Path(args.root), tag)
        exit_code = 2 if reasons else 0
    document = {
        "gate": GATE,
        "status": {0: "pass", 2: "refused", 4: "invalid"}[exit_code],
        "reasons": reasons,
        **facts,
    }
    destination = sys.stdout if output is None else output
    destination.write(json.dumps(document, sort_keys=True, indent=2) + "\n")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
