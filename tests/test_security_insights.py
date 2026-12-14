# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — security insights structure
"""Hold SECURITY-INSIGHTS.yml to the fields and value forms of Security Insights 2.2.0 that it uses."""

from __future__ import annotations

import datetime
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
URL = re.compile(r"^https?://[^\s]+$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
STATUSES = {
    "active",
    "abandoned",
    "concept",
    "inactive",
    "moved",
    "suspended",
    "unsupported",
    "WIP",
}
TOOL_TYPES = {"fuzzing", "container", "secret", "SCA", "SAST", "other"}


def _document() -> dict[str, dict[str, object]]:
    loaded = yaml.safe_load((ROOT / "SECURITY-INSIGHTS.yml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def _contact(value: object) -> None:
    assert isinstance(value, dict)
    assert isinstance(value["name"], str) and value["primary"] in (True, False)
    assert EMAIL.match(str(value["email"]))


def test_header_dates_version_and_url() -> None:
    """The header names schema 2.2.0, ISO dates and the file's own URL."""
    header = _document()["header"]
    assert header["schema-version"] == "2.2.0"
    for key in ("last-updated", "last-reviewed"):
        datetime.date.fromisoformat(str(header[key]))
    assert str(header["url"]).endswith("/SECURITY-INSIGHTS.yml") and URL.match(str(header["url"]))


def test_project_contacts_and_reporting() -> None:
    """The project names its administrator, repository and private reporting route."""
    project = _document()["project"]
    administrators = project["administrators"]
    assert isinstance(administrators, list) and administrators
    for contact in administrators:
        _contact(contact)
    reporting = project["vulnerability-reporting"]
    assert isinstance(reporting, dict)
    assert reporting["reports-accepted"] is True and reporting["bug-bounty-available"] is False
    _contact(reporting["contact"])
    assert URL.match(str(reporting["policy"]))


def test_repository_status_licence_and_tools() -> None:
    """The repository status, licence and every declared tool use the schema's value forms."""
    repository = _document()["repository"]
    assert repository["status"] in STATUSES
    assert repository["license"] == {
        "url": "https://github.com/anulum/scpn-qc-sim/blob/main/LICENSE",
        "expression": "AGPL-3.0-or-later",
    }
    security = repository["security"]
    assert isinstance(security, dict)
    tools = security["tools"]
    assert isinstance(tools, list) and tools
    for tool in tools:
        assert tool["type"] in TOOL_TYPES and tool["rulesets"]
        assert set(tool["integration"]) == {"adhoc", "ci", "release"}
        assert tool["results"] == {}
