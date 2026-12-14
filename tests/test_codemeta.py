# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — software metadata agreement
"""Hold the CodeMeta record to the citation and archive metadata it restates."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_codemeta_restates_the_citation_and_archive_metadata() -> None:
    """Name, description, keywords, licence, repository and author agree across the three records."""
    codemeta = json.loads((ROOT / "codemeta.json").read_text(encoding="utf-8"))
    zenodo = json.loads((ROOT / ".zenodo.json").read_text(encoding="utf-8"))
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    assert codemeta["@context"] == "https://w3id.org/codemeta/3.0"
    assert codemeta["name"] == citation["title"] == zenodo["title"]
    assert codemeta["description"] == zenodo["description"]
    assert codemeta["keywords"] == zenodo["keywords"]
    assert codemeta["license"].endswith("/" + citation["license"])
    assert citation["license"] == zenodo["license"] == "AGPL-3.0-or-later"
    assert codemeta["codeRepository"] == "https://github.com/anulum/scpn-qc-sim"
    author = codemeta["author"][0]
    assert author["id"] == citation["authors"][0]["orcid"]
    assert (author["givenName"], author["familyName"]) == (
        citation["authors"][0]["given-names"],
        citation["authors"][0]["family-names"],
    )
