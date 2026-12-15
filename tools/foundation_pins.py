# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — pinned digests and sizes of the shared foundation tools
"""Bring every pinned digest and receipt size of the repository to a fixed point.

A pin is the SHA-256 of a tracked file written into another file, the pin holder: a tool or a
test, a receipt, or the facts file ``tools/foundation.toml``. When a pinned file changes, every
holder of one of its earlier digests must take the new digest, and since holders are pinned too,
the replacement repeats until nothing changes. Receipt sizes in the facts file are set to the
receipts' sizes in the same loop.

``--check`` only reports: it exits 2 when a pin or size differs from the file it pins. ``--write``
brings the pins to the fixed point; it needs the earlier digests of the files that changed, which
it takes from Git's ``HEAD``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from command_runner import ChildUnavailableError, run_child
from foundation_facts import FACTS_FILE, FactsError, load_facts

GATE = "foundation_pins"
DIGEST = re.compile(r"[0-9a-f]{64}")
RECEIPTS = ("dependency-provenance.json", "workflow-provenance.json", "native-tool-provenance.json")
MAX_PASSES = 10
SIZE_LINE = re.compile(r'(?m)^"(?P<name>[a-z][a-z0-9-]*\.json)" = (?P<size>\d+)$')


class PinError(ValueError):
    """Refuse a pin that cannot be resolved; the message names the holder."""


def sha256(data: bytes) -> str:
    """Return the lowercase SHA-256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def holders(tracked: Sequence[str]) -> list[str]:
    """Return the tracked files that may hold pins.

    Parameters
    ----------
    tracked : sequence of str
        The repository's tracked files.

    Returns
    -------
    list of str
        Tools and tests one level deep, the receipts and the facts file, sorted.
    """
    return sorted(
        name
        for name in tracked
        if (name.startswith(("tools/", "tests/")) and name.count("/") == 1 and name.endswith(".py"))
        or name in RECEIPTS
        or name == FACTS_FILE
    )


def _set_sizes(root: Path) -> list[str]:
    path = root / FACTS_FILE
    text = path.read_text(encoding="utf-8")
    log: list[str] = []

    def size(match: re.Match[str]) -> str:
        current = (root / match["name"]).stat().st_size
        if int(match["size"]) != current:
            log.append(f"{FACTS_FILE}: {match['name']} size {match['size']} -> {current}")
        return f'"{match["name"]}" = {current}'

    new = SIZE_LINE.sub(size, text)
    if new != text:
        path.write_text(new, encoding="utf-8")
    return log


def _owners(history: dict[str, set[str]], current: dict[str, str]) -> dict[str, set[str]]:
    owners: dict[str, set[str]] = {}
    for name, olds in history.items():
        for old in olds - {current[name]}:
            owners.setdefault(old, set()).add(current[name])
    for digest in set(current.values()) & set(owners):
        owners[digest].add(digest)
    return owners


def _replace(root: Path, holder: str, owners: dict[str, set[str]], log: list[str]) -> bool:
    data = (root / holder).read_text(encoding="utf-8")
    new = data
    for old in sorted(set(DIGEST.findall(data)) & set(owners)):
        if len(owners[old]) != 1:
            raise PinError(f"{holder}: pin {old[:12]} belongs to files that now differ")
        (now,) = owners[old]
        new = new.replace(old, now)
        log.append(f"{holder}: {old[:12]} -> {now[:12]}")
    if new == data:
        return False
    (root / holder).write_text(new, encoding="utf-8")
    return True


def repin(root: Path, tracked: Sequence[str], history: dict[str, set[str]]) -> list[str]:
    """Bring every pin and receipt size to the current files.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    tracked : sequence of str
        Its tracked files.
    history : dict
        Each tracked file's earlier digests; extended in place.

    Returns
    -------
    list of str
        One line per replacement.

    Raises
    ------
    PinError
        If an earlier digest belongs to files that now differ, or the pins do not settle within
        :data:`MAX_PASSES` passes.
    """
    log: list[str] = []
    pin_holders = holders(tracked)
    for number in range(1, MAX_PASSES + 1):
        changed = bool(sizes := _set_sizes(root))
        log.extend(f"pass {number}: {line}" for line in sizes)
        current = {name: sha256((root / name).read_bytes()) for name in tracked}
        owners = _owners(history, current)
        replaced: list[str] = []
        for holder in pin_holders:
            changed = _replace(root, holder, owners, replaced) or changed
        log.extend(f"pass {number}: {line}" for line in replaced)
        for name, digest in current.items():
            history.setdefault(name, set()).add(digest)
        if not changed:
            return log
    raise PinError(f"the pins did not settle within {MAX_PASSES} passes")


def stale(root: Path) -> list[dict[str, str]]:
    """Return every receipt whose pinned digest or size differs from the receipt itself.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.

    Returns
    -------
    list of dict
        One reason per stale pin, empty when every pin holds.
    """
    facts = load_facts(root)
    reasons: list[dict[str, str]] = []
    for name, digest in sorted(facts.pins.items()):
        path = root / name
        if not path.is_file() or sha256(path.read_bytes()) != digest:
            reasons.append({"path": name, "code": "pinned_digest_differs"})
    for name, size in sorted(facts.sizes.items()):
        path = root / name
        if not path.is_file() or path.stat().st_size != size:
            reasons.append({"path": name, "code": "pinned_size_differs"})
    return reasons


GIT = "/usr/bin/git"


def _tracked(root: Path) -> list[str]:
    returncode, output = run_child([GIT, "ls-files", "-z"], cwd=root, timeout=60)
    if returncode != 0:
        raise ChildUnavailableError("git")
    return [name for name in output.decode("utf-8").split("\0") if name]


def _head_digests(root: Path, tracked: Sequence[str]) -> dict[str, set[str]]:
    history: dict[str, set[str]] = {}
    for name in tracked:
        returncode, shown = run_child([GIT, "show", f"HEAD:{name}"], cwd=root, timeout=60)
        history[name] = {sha256(shown)} if returncode == 0 else set()
    return history


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Check or write the pins and print one JSON report.

    Parameters
    ----------
    argv : list of str or None
        ``--root PATH`` and one of ``--check`` or ``--write``.
    output : text stream or None
        Report destination, standard output by default.

    Returns
    -------
    int
        0 when every pin holds or was brought to the fixed point, 2 for a stale pin or an
        unresolvable one, 3 for unreadable facts or Git, 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    report: dict[str, object] = {"gate": GATE}
    try:
        args = parser.parse_args(argv)
        root = Path(args.root)
        if args.write:
            tracked = _tracked(root)
            report["changes"] = repin(root, tracked, _head_digests(root, tracked))
        reasons = stale(root)
        code = 2 if reasons else 0
        report.update({"status": "refused" if reasons else "pass", "reasons": reasons})
    except (argparse.ArgumentError, SystemExit):
        code = 4
        report.update(
            {"status": "invalid", "reasons": [{"path": "invocation", "code": "invalid_arguments"}]}
        )
    except FactsError as error:
        code = 3
        report.update(
            {"status": "unavailable", "reasons": [{"path": FACTS_FILE, "code": str(error)}]}
        )
    except PinError as error:
        code = 2
        report.update({"status": "refused", "reasons": [{"path": "pins", "code": str(error)}]})
    except (OSError, ChildUnavailableError):
        code = 3
        report.update(
            {"status": "unavailable", "reasons": [{"path": "git", "code": "git_unavailable"}]}
        )
    destination = sys.stdout if output is None else output
    destination.write(json.dumps(report, sort_keys=True, indent=2) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
