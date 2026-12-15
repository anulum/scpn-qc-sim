# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — repository facts of the shared foundation tools
"""Read the facts that make the shared foundation tools this repository's own.

The shared tools are one release, identical in every repository. What differs between
repositories is data: the repository's name, its scope, the folders that hold its code, the
schedule of its weekly Scorecard run, and the digests and sizes of the receipts the tools pin. That
data lives in ``tools/foundation.toml`` beside the tools, and nowhere else. It is read once, when
a tool is imported, and checked completely: an unknown table or key, a missing one, a wrong type
or a malformed digest refuses the whole file, so that no tool runs on a partial fact.

>>> facts = parse_facts(SAMPLE)
>>> facts.name, facts.scope, facts.scorecard_cron
('EXAMPLE', 'local_scaffold', '13 4 * * 1')
>>> facts.rejection_variable
'EXAMPLE_REJECTION_PYTHON'
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

FACTS_FILE = "tools/foundation.toml"
SCOPES = ("local_scaffold", "implemented_capability")
CODE_FOLDERS = ("src", "tools", "tests")
DIGEST = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*")
RECEIPT = re.compile(r"[a-z][a-z0-9-]*\.json")
CRON = re.compile(r"([1-5]?[0-9]) (1?[0-9]|2[0-3]) \* \* [0-6]")
#: The tables and keys of the facts file, each with the type its value must have.
LAYOUT: dict[str, dict[str, type]] = {
    "repository": {"name": str, "scope": str, "code_paths": list},
    "schedule": {"scorecard_cron": str},
}
SAMPLE = """
[repository]
name = "EXAMPLE"
scope = "local_scaffold"
code_paths = ["tools", "tests"]

[schedule]
scorecard_cron = "13 4 * * 1"

[pins]
"workflow-provenance.json" = "{digest}"

[sizes]
"workflow-provenance.json" = 1
""".replace("{digest}", "0" * 64)


class FactsError(ValueError):
    """Refuse a facts file that is unreadable, incomplete or malformed; the message names the table and key."""


@dataclass(frozen=True)
class Facts:
    """The repository facts of the shared foundation tools.

    Parameters
    ----------
    name : str
        The repository's name in capitals, as in its source headers.
    scope : str
        ``local_scaffold`` before a capability is implemented, ``implemented_capability`` after.
    code_paths : tuple of str
        The folders that hold code, in the order ``src``, ``tools``, ``tests``.
    scorecard_cron : str
        Schedule of the weekly Scorecard run (minute, hour, any day of month and month, one weekday),
        spread between repositories.
    pins : dict
        SHA-256 of each pinned receipt, by repository-relative name.
    sizes : dict
        Size in bytes of each receipt read with a size bound, by name.
    """

    name: str
    scope: str
    code_paths: tuple[str, ...]
    scorecard_cron: str
    pins: dict[str, str]
    sizes: dict[str, int]

    @property
    def rejection_variable(self) -> str:
        """Name the environment variable that selects the unsupported-runtime fixture."""
        return self.name.replace("-", "_") + "_REJECTION_PYTHON"

    def pin(self, receipt: str) -> str:
        """Return the pinned SHA-256 of ``receipt``.

        Parameters
        ----------
        receipt : str
            Repository-relative receipt name.

        Returns
        -------
        str
            The pinned digest.

        Raises
        ------
        FactsError
            If the receipt is not pinned.
        """
        if receipt not in self.pins:
            raise FactsError(f"pins: {receipt} is not pinned")
        return self.pins[receipt]

    def size(self, receipt: str) -> int:
        """Return the pinned size of ``receipt`` in bytes.

        Parameters
        ----------
        receipt : str
            Repository-relative receipt name.

        Returns
        -------
        int
            The pinned size.

        Raises
        ------
        FactsError
            If the receipt has no pinned size.
        """
        if receipt not in self.sizes:
            raise FactsError(f"sizes: {receipt} has no pinned size")
        return self.sizes[receipt]


def _table(document: dict[str, object], name: str) -> dict[str, object]:
    value = document.get(name)
    if not isinstance(value, dict):
        raise FactsError(f"{name}: missing table")
    return value


def _fields(document: dict[str, object]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for table, keys in LAYOUT.items():
        values = _table(document, table)
        if set(values) != set(keys):
            raise FactsError(f"{table}: keys must be exactly {sorted(keys)}")
        for key, kind in keys.items():
            value = values[key]
            if type(value) is not kind:
                raise FactsError(f"{table}.{key}: expected {kind.__name__}")
            fields[key] = value
    return fields


def _receipts(document: dict[str, object], table: str, valid: type) -> dict[str, object]:
    values = _table(document, table)
    for name, value in values.items():
        if not RECEIPT.fullmatch(name):
            raise FactsError(f"{table}: {name!r} is not a receipt name")
        if type(value) is not valid:
            raise FactsError(f"{table}.{name}: expected {valid.__name__}")
    return values


def parse_facts(text: str) -> Facts:
    """Parse and check the text of a facts file.

    Parameters
    ----------
    text : str
        The TOML text.

    Returns
    -------
    Facts
        The checked facts.

    Raises
    ------
    FactsError
        If the text is not TOML or any fact is missing, unknown or malformed.

    Examples
    --------
    >>> parse_facts(SAMPLE.replace("13 4", "60 4"))
    Traceback (most recent call last):
    ...
    foundation_facts.FactsError: schedule.scorecard_cron: expected "minute hour * * weekday"
    """
    try:
        document: dict[str, object] = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise FactsError(f"not TOML: {error}") from error
    if set(document) != {*LAYOUT, "pins", "sizes"}:
        raise FactsError(f"tables must be exactly {sorted({*LAYOUT, 'pins', 'sizes'})}")
    fields = _fields(document)
    name, scope, paths, cron = (
        fields["name"],
        fields["scope"],
        fields["code_paths"],
        fields["scorecard_cron"],
    )
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise FactsError("repository.name: expected a name in capitals and hyphens")
    if scope not in SCOPES:
        raise FactsError(f"repository.scope: expected one of {list(SCOPES)}")
    if not isinstance(paths, list) or paths != [f for f in CODE_FOLDERS if f in paths] or not paths:
        raise FactsError(
            f"repository.code_paths: expected a nonempty ordered subset of {list(CODE_FOLDERS)}"
        )
    if not isinstance(cron, str) or not CRON.fullmatch(cron):
        raise FactsError('schedule.scorecard_cron: expected "minute hour * * weekday"')
    pins = _receipts(document, "pins", str)
    if not all(isinstance(value, str) and DIGEST.fullmatch(value) for value in pins.values()):
        raise FactsError("pins: every pin must be a lowercase SHA-256")
    sizes = _receipts(document, "sizes", int)
    if not all(isinstance(value, int) and value > 0 for value in sizes.values()):
        raise FactsError("sizes: every size must be a positive integer")
    return Facts(
        name=name,
        scope=str(scope),
        code_paths=tuple(str(path) for path in paths),
        scorecard_cron=cron,
        pins={str(key): str(value) for key, value in pins.items()},
        sizes={str(key): int(str(value)) for key, value in sizes.items()},
    )


def load_facts(root: Path) -> Facts:
    """Read and check the facts file of the checkout at ``root``.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.

    Returns
    -------
    Facts
        The checked facts.

    Raises
    ------
    FactsError
        If the file is unreadable or any fact is malformed.
    """
    path = root / FACTS_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise FactsError(f"{FACTS_FILE}: unreadable") from error
    return parse_facts(text)


#: The facts of the repository that holds this copy of the tools.
FACTS = load_facts(Path(__file__).resolve().parents[1])
