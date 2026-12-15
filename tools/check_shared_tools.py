# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — the shared foundation tools are exactly their release
"""Prove that every shared foundation tool in this repository is exactly the release it names.

``tools/shared-tools.json`` names the release (its version and source) and the SHA-256 of each
of its files as released. A file is compared after one normalisation: the repository's name in
line 7 of its header is put back to the release's placeholder, since that line is the only one a
release lets a repository own. Everything the repository may change lives in
``tools/foundation.toml``; an edit anywhere else in a shared file is refused, as is a missing
file, an extra entry, or a manifest that is not exactly the documented shape.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import TextIO

from foundation_facts import FactsError, load_facts

GATE = "shared_tools"
MANIFEST = "tools/shared-tools.json"
PLACEHOLDER = "{REPOSITORY_NAME}"
VERSION = re.compile(r"\d+\.\d+\.\d+")
DIGEST = re.compile(r"[0-9a-f]{64}")
SHARED = re.compile(r"(?:tools|tests)/[a-z0-9_]+\.py")


def normalised(text: str, name: str) -> str:
    r"""Return ``text`` with the repository's name in header line 7 put back to the placeholder.

    Parameters
    ----------
    text : str
        A shared file as the repository holds it.
    name : str
        The repository's name from its facts.

    Returns
    -------
    str
        The file as the release holds it, when nothing else was edited.

    Examples
    --------
    >>> normalised("1\n2\n3\n4\n5\n6\n# EXAMPLE — tool\nbody\n", "EXAMPLE").splitlines()[6]
    '# {REPOSITORY_NAME} — tool'
    """
    lines = text.split("\n")
    if len(lines) > 6 and lines[6].startswith(f"# {name} — "):
        lines[6] = f"# {PLACEHOLDER} — " + lines[6][len(f"# {name} — ") :]
    return "\n".join(lines)


def _manifest(root: Path) -> dict[str, object]:
    try:
        document = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def check(root: Path) -> tuple[int, list[dict[str, str]], dict[str, object]]:
    """Compare every shared file with the release its manifest names.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.

    Returns
    -------
    tuple
        Exit code (0 pass, 2 refused, 3 unavailable), the reasons, and the release named.
    """
    try:
        name = load_facts(root).name
    except FactsError as error:
        return 3, [{"path": "tools/foundation.toml", "code": str(error)}], {}
    document = _manifest(root)
    files = document.get("files")
    if (
        set(document) != {"release", "source", "files"}
        or not isinstance(document["release"], str)
        or not VERSION.fullmatch(document["release"])
        or not isinstance(document["source"], str)
        or not isinstance(files, dict)
        or not files
        or not all(isinstance(k, str) and SHARED.fullmatch(k) for k in files)
        or not all(isinstance(v, str) and DIGEST.fullmatch(v) for v in files.values())
    ):
        return 3, [{"path": MANIFEST, "code": "manifest_malformed"}], {}
    reasons: list[dict[str, str]] = []
    for path, digest in sorted(files.items()):
        try:
            text = (root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            reasons.append({"path": path, "code": "shared_file_missing"})
            continue
        if hashlib.sha256(normalised(text, name).encode("utf-8")).hexdigest() != digest:
            reasons.append({"path": path, "code": "shared_file_differs_from_release"})
    release = {"release": document["release"], "source": document["source"], "files": len(files)}
    return (2 if reasons else 0), reasons, release


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Check the shared tools and print one JSON report.

    Parameters
    ----------
    argv : list of str or None
        ``--root PATH`` and ``--json``.
    output : text stream or None
        Report destination, standard output by default.

    Returns
    -------
    int
        0 when every shared file is exactly the release, 2 when one differs or is missing, 3
        when the facts or the manifest are unreadable, 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    try:
        args, unknown = parser.parse_known_args(argv)
    except argparse.ArgumentError:
        args, unknown = None, ["invalid"]
    if args is None or unknown:
        code, reasons = 4, [{"path": "invocation", "code": "invalid_arguments"}]
        release: dict[str, object] = {}
    else:
        code, reasons, release = check(Path(args.root))
    status = {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}[code]
    report = {"gate": GATE, "status": status, "reasons": reasons, **release}
    destination = sys.stdout if output is None else output
    destination.write(json.dumps(report, sort_keys=True, indent=2) + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
