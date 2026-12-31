# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — repository facts of the shared foundation tools
"""Read the repository's facts and refuse every partial or malformed facts file."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

import foundation_facts
from foundation_facts import FACTS, SAMPLE, FactsError, load_facts, parse_facts

ROOT = Path(__file__).resolve().parents[1]


def test_the_repository_facts_are_complete_and_pin_existing_receipts() -> None:
    """Load this repository's own facts; every pinned receipt exists."""
    assert FACTS == load_facts(ROOT)
    assert FACTS.scope in foundation_facts.SCOPES
    assert all((ROOT / name).is_file() for name in (*FACTS.pins, *FACTS.sizes))
    assert FACTS.rejection_variable.endswith("_REJECTION_PYTHON")


def test_a_sample_reads_back_every_fact() -> None:
    """Parse the documented sample into its facts."""
    facts = parse_facts(SAMPLE)
    assert facts.code_paths == ("tools", "tests")
    assert facts.pin("workflow-provenance.json") == "0" * 64
    assert facts.size("workflow-provenance.json") == 1
    assert facts.rejection_variable == "EXAMPLE_REJECTION_PYTHON"


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda s: s + "\n[extra]\n", "tables must be exactly"),
        (
            lambda s: s.replace('[schedule]\nscorecard_cron = "13 4 * * 1"\n', ""),
            "tables must be exactly",
        ),
        (
            lambda s: s.replace("[repository]", "repository = 1\n[ignored]"),
            "tables must be exactly",
        ),
        (
            lambda s: s.replace('scope = "local_scaffold"', 'scope = "local_scaffold"\nextra = 1'),
            "keys must be exactly",
        ),
        (
            lambda s: s.replace('scorecard_cron = "13 4 * * 1"', "scorecard_cron = 13"),
            "expected str",
        ),
        (lambda s: s.replace("13 4 * * 1", "60 4 * * 1"), "minute hour"),
        (lambda s: s.replace("13 4 * * 1", "13 24 * * 1"), "minute hour"),
        (lambda s: s.replace("13 4 * * 1", "13 4 1 * 1"), "minute hour"),
        (lambda s: s.replace('name = "EXAMPLE"', 'name = "example"'), "expected a name"),
        (lambda s: s.replace('scope = "local_scaffold"', 'scope = "other"'), "expected one of"),
        (lambda s: s.replace('["tools", "tests"]', '["tests", "tools"]'), "ordered subset"),
        (lambda s: s.replace('["tools", "tests"]', "[]"), "ordered subset"),
        (lambda s: s.replace('["tools", "tests"]', '["docs"]'), "ordered subset"),
        (lambda s: s.replace("0" * 64, "0" * 63), "lowercase SHA-256"),
        (lambda s: s.replace(f'"{"0" * 64}"', "1"), "expected str"),
        (
            lambda s: s.replace('"workflow-provenance.json" = 1', '"workflow-provenance.json" = 0'),
            "positive integer",
        ),
        (
            lambda s: s.replace(
                '"workflow-provenance.json" = 1', '"workflow-provenance.json" = "1"'
            ),
            "expected int",
        ),
        (
            lambda s: s.replace('"workflow-provenance.json" = 1', '"Receipt.JSON" = 1'),
            "not a receipt name",
        ),
        (lambda s: s.replace("[pins]", "pins = 1\n[other]"), "tables must be exactly"),
        (lambda s: "[[", "not TOML"),
    ],
)
def test_partial_or_malformed_facts_are_refused(change: Callable[[str], str], reason: str) -> None:
    """Refuse an unknown or missing table or key, a wrong type and every malformed value."""
    assert callable(change)
    with pytest.raises(FactsError, match=reason):
        parse_facts(change(SAMPLE))


def test_a_missing_table_value_and_unknown_receipts_are_refused() -> None:
    """Refuse a table given as a value, and a receipt without a pin or a size."""
    with pytest.raises(FactsError, match="missing table"):
        foundation_facts._table({"repository": 1}, "repository")
    facts = parse_facts(SAMPLE)
    with pytest.raises(FactsError, match="is not pinned"):
        facts.pin("other.json")
    with pytest.raises(FactsError, match="no pinned size"):
        facts.size("other.json")


def test_an_unreadable_facts_file_is_refused(tmp_path: Path) -> None:
    """Refuse a checkout without a facts file and one whose facts are not UTF-8."""
    with pytest.raises(FactsError, match="unreadable"):
        load_facts(tmp_path)
    (tmp_path / "tools").mkdir()
    (tmp_path / foundation_facts.FACTS_FILE).write_bytes(b"\xff")
    with pytest.raises(FactsError, match="unreadable"):
        load_facts(tmp_path)
