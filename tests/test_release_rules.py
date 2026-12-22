# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — release workflow contract of the shared foundation tools
"""Hold a release workflow to its contract, and the contract to what it must guarantee.

The workflow is written as YAML and read back by the repository's own loader. The two shell checks
of the publishing job run in a real shell, the second one on real files.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

import workflow_rules as rules
from workflow_yaml import load_workflow_yaml

NAME = ".github/workflows/" + rules.RELEASE_WORKFLOW


def _workflow(**changes: object) -> dict[Any, Any]:
    """Write a release workflow, with ``changes`` to its fields, and read it back."""
    fields = {
        "name": "Release",
        "on": rules.RELEASE_TRIGGERS,
        "permissions": {},
        "defaults": rules.RELEASE_DEFAULTS,
        "env": rules.RELEASE_ENVIRONMENT,
        "jobs": rules.RELEASE_JOBS,
        **changes,
    }
    # Through JSON first, so that steps two jobs share are written twice and not as YAML aliases.
    text = yaml.safe_dump(json.loads(json.dumps(fields)), sort_keys=False)
    value = load_workflow_yaml(text.encode("utf-8"), NAME)
    assert isinstance(value, dict)
    return value


def _codes(value: dict[Any, Any]) -> list[str]:
    issues = rules.check_release_workflow(NAME, value)
    assert {issue.path for issue in issues} <= {NAME}
    return [issue.code for issue in issues]


def _steps(job: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow()["jobs"][job]["steps"]
    return steps


def test_a_workflow_that_meets_the_contract_passes() -> None:
    """Accept the exact workflow after it went through YAML and back."""
    assert _codes(_workflow()) == []


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"concurrency": {"group": "release"}}, "release_workflow_fields_not_selected"),
        ({"defaults": {"run": {"shell": "sh"}}}, "tooling_environment_not_selected"),
        ({"env": {}}, "tooling_environment_not_selected"),
        ({"on": {"push": {"branches": ["main"]}}}, "release_triggers_not_selected"),
        ({"permissions": {"contents": "read"}}, "workflow_permissions_not_empty"),
        ({"jobs": []}, "job_set_not_classified"),
        ({"jobs": {"build": {}}}, "job_set_not_classified"),
    ],
)
def test_a_changed_field_is_refused(changes: dict[str, object], code: str) -> None:
    """Refuse one changed, added or missing part of the workflow with its own reason."""
    assert _codes(_workflow(**changes)) == [code]


@pytest.mark.parametrize("job", ["build", "publish"])
def test_a_changed_job_is_refused_by_its_name(job: str) -> None:
    """Refuse a job that gains one step, and name only that job."""
    value = _workflow()
    value["jobs"][job]["steps"].append({"name": "One more step", "run": "true"})
    assert _codes(value) == [f"{job}_job_contract_changed"]


def test_only_the_publishing_job_holds_an_identity() -> None:
    """Give the identity token to the job in the protected environment and to no other."""
    jobs = _workflow()["jobs"]
    assert jobs["build"]["permissions"] == {"contents": "read"}
    assert "environment" not in jobs["build"]
    assert jobs["publish"]["permissions"] == {"contents": "read", "id-token": "write"}
    assert (jobs["publish"]["environment"], jobs["publish"]["needs"]) == ("pypi", ["build"])


def test_the_contract_reads_no_secret_and_pins_every_action() -> None:
    """Name no secret or password, restore no cache and pin each action to a full commit."""
    text = json.dumps(_workflow()).lower()
    assert "secrets." not in text and "password" not in text
    steps = [*_steps("build"), *_steps("publish")]
    actions = [step["uses"] for step in steps if "uses" in step]
    assert len(actions) == 7
    assert [action for action in actions if not re.search(r"@[0-9a-f]{40}$", action)] == []
    (cache,) = [step["with"] for step in steps if "enable-cache" in step.get("with", {})]
    assert cache["enable-cache"] is False


def _shell(name: str, directory: Path, **environment: str) -> int:
    """Run the named check of the publishing job as the runner would; return its exit code."""
    (script,) = [step["run"] for step in _steps("publish") if step["name"] == name]
    command = ["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script]
    return subprocess.run(
        command, cwd=directory, env=environment, capture_output=True, timeout=30, check=False
    ).returncode


@pytest.mark.parametrize(
    ("identifier", "accepted"),
    [("7", True), ("", False), ("0", False), ("7,8", False), ("7\n8", False), ("x", False)],
)
def test_exactly_one_upload_id_is_admitted(tmp_path: Path, identifier: str, accepted: bool) -> None:
    """Admit one positive decimal ID; an empty one would make the download take everything."""
    code = _shell("Require one upload ID", tmp_path, DIST_ID=identifier)
    assert (code == 0) is accepted


@pytest.mark.parametrize(
    ("names", "accepted"),
    [
        (["a.whl"], True),
        ([], False),
        (["a.whl", "b.whl"], False),
        (["a.whl", ".hidden"], False),
        (["a.tar.gz"], False),
        (["folder.whl/inner"], False),
    ],
)
def test_exactly_one_regular_wheel_is_admitted(
    tmp_path: Path, names: list[str], accepted: bool
) -> None:
    """Admit one regular wheel and nothing beside it, hidden or not."""
    (tmp_path / "dist").mkdir()
    for name in names:
        path = tmp_path / "dist" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"content")
    assert (_shell("Require a single regular wheel", tmp_path) == 0) is accepted


def test_a_linked_wheel_is_refused(tmp_path: Path) -> None:
    """Refuse a wheel that is a link to a file elsewhere."""
    (tmp_path / "dist").mkdir()
    (tmp_path / "real.whl").write_bytes(b"content")
    (tmp_path / "dist/a.whl").symlink_to(tmp_path / "real.whl")
    assert _shell("Require a single regular wheel", tmp_path) != 0
