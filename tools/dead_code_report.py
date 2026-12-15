# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — dead-code report
"""Write the vulture dead-code report of the package, tools and tests for review.

The report is a review lane: it never fails because of a finding and never removes anything.
Each finding is triaged by a person, because unused code may be unfinished wiring. Only a
failure of the tool itself, or output this module cannot read, exits non-zero.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import TextIO

from command_runner import ChildUnavailableError, run_child

__all__ = ["main", "report"]

#: One vulture finding: path, line, message and confidence.
FINDING = re.compile(
    r"^(?P<path>[^:\n]+):(?P<line>\d+): (?P<message>.+) \((?P<confidence>\d+)% confidence\)$"
)
#: vulture exits 0 without findings and 3 with findings; any other status is a tool failure.
REPORTED = frozenset({0, 3})
#: The lowest confidence reported; lower values are mostly names reached only by reflection.
MIN_CONFIDENCE = 60


def report(root: Path) -> dict[str, object]:
    """Run vulture over the package, tools and tests of ``root`` and parse its findings.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout holding ``.venv/bin/vulture``, ``src``, ``tools`` and ``tests``.

    Returns
    -------
    dict
        ``{"status": "report", "count": n, "findings": [...]}`` with one entry per finding
        (path, line, message, confidence), or ``{"status": "error", "reason": ...}`` when
        vulture did not complete or printed a line that is not a finding.
    """
    command = (
        str(root / ".venv/bin/vulture"),
        "src",
        "tools",
        "tests",
        "--min-confidence",
        str(MIN_CONFIDENCE),
    )
    try:
        code, output = run_child(command, cwd=root, timeout=120)
    except ChildUnavailableError:
        return {"status": "error", "reason": "vulture unavailable"}
    if code not in REPORTED:
        return {"status": "error", "reason": "vulture did not complete"}
    findings: list[dict[str, object]] = []
    for line in output.decode("utf-8").splitlines():
        found = FINDING.match(line)
        if found is None:
            return {"status": "error", "reason": "unparsed vulture output"}
        findings.append(
            {
                "path": found["path"],
                "line": int(found["line"]),
                "message": found["message"],
                "confidence": int(found["confidence"]),
            }
        )
    return {"status": "report", "count": len(findings), "findings": findings}


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Print the dead-code report as one JSON document.

    Parameters
    ----------
    argv : list of str or None, optional
        ``[--root PATH] [--json]``. Defaults to the process arguments.
    output : text stream or None, optional
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        0 with a report, whatever it contains; 2 when vulture failed or its output could not
        be read.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument(
        "--json", action="store_true", help="accepted for symmetry; JSON is the only form"
    )
    args = parser.parse_args(argv)
    result = report(args.root.resolve())
    stream = sys.stdout if output is None else output
    stream.write(json.dumps(result, sort_keys=True) + "\n")
    return 0 if result["status"] == "report" else 2


if __name__ == "__main__":
    sys.exit(main())
