# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — repository inventory
"""Inspect the actual Git root, branch, remote, index and private-path ignores."""

from __future__ import annotations

from pathlib import Path

from check_repository_metadata import PUBLIC_REMOTE
from command_runner import ChildUnavailableError, run_child
from repository_policy import EXCLUDED, PUBLIC_PATHS, InventoryIssue, admit_root

PRIVATE_PROBES = ("docs/internal/probe.md", "docs/internal/nested/probe.json")
MAX_GIT_BYTES = 1_048_576
#: The only remote URLs accepted: the canonical public remote, with or without the ".git" suffix.
ACCEPTED_REMOTE_URLS = frozenset({PUBLIC_REMOTE, PUBLIC_REMOTE + ".git"})


def inspect_repository_git(root: Path) -> tuple[InventoryIssue, ...]:
    """Run bounded read-only Git queries without revealing native error text.

    Parameters
    ----------
    root : pathlib.Path
        Caller-selected checkout. Its branch is main, or HEAD is detached as in a
        hosted pull-request checkout; any other named branch is refused. It has no
        remote, or exactly one remote named origin at the canonical public remote.

    Returns
    -------
    tuple of InventoryIssue
        Root, branch, remote, tracked-publication and private-ignore diagnoses.
        An unborn main is valid; a containing parent repository is not.

    Notes
    -----
    Git is a required host executable. This does not qualify its binary build,
    repository history, hooks, remote transport or hosted settings, and it
    reads the configured remote URL without contacting the remote.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (admitted,)
    root = admitted
    reasons: list[InventoryIssue] = []
    commands: tuple[tuple[str, ...], ...] = (
        ("rev-parse", "--show-toplevel"),
        ("symbolic-ref", "-q", "--short", "HEAD"),
        ("remote", "-v"),
        ("ls-files", "--cached", "-z"),
        ("check-ignore", "--no-index", "-z", "--stdin"),
    )
    outputs: list[str] = []
    for arguments in commands:
        try:
            returncode, raw = run_child(
                ["/usr/bin/git", "--no-optional-locks", "-c", "core.fsmonitor=false", *arguments],
                cwd=root,
                input_bytes=("\0".join(PRIVATE_PROBES) + "\0").encode("utf-8"),
                timeout=300,
            )
            stdout = raw.decode("utf-8", errors="strict")
        except (ChildUnavailableError, UnicodeError):
            return (*reasons, InventoryIssue("git", "git_query_unavailable", 3))
        if len(raw) > MAX_GIT_BYTES:
            return (*reasons, InventoryIssue("git", "git_output_limit"))
        detached = arguments[0] == "symbolic-ref" and returncode == 1
        if returncode != 0 and arguments[0] != "check-ignore" and not detached:
            return (*reasons, InventoryIssue("git", "git_query_unavailable", 3))
        outputs.append(stdout)
    if outputs[0].rstrip("\n") != str(root):
        reasons.append(InventoryIssue("git", "not_repository_root"))
    branch = outputs[1].rstrip("\n")
    if branch and branch != "main":
        reasons.append(InventoryIssue("git", "branch_not_main"))
    remotes = {tuple(line.split("\t", 1)) for line in outputs[2].splitlines()}
    if any(
        len(entry) != 2
        or entry[0] != "origin"
        or entry[1].rsplit(" ", 1)[0] not in ACCEPTED_REMOTE_URLS
        for entry in remotes
    ):
        reasons.append(InventoryIssue("git", "remote_not_canonical"))
    for name in sorted(set(outputs[3].split("\0")) - {""}):
        if name not in PUBLIC_PATHS or any(
            name == item or name.startswith(item + "/") for item in EXCLUDED
        ):
            reasons.append(InventoryIssue("git_index", "unapproved_tracked_path"))
    if set(outputs[4].split("\0")) - {""} != set(PRIVATE_PROBES):
        reasons.append(InventoryIssue(".gitignore", "private_paths_not_ignored"))
    return tuple(reasons)
