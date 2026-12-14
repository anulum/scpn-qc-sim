# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — real workflow job contracts
"""Mutate actual maintained workflow jobs through the public job-policy API."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from workflow_rules import (
    CI_JOBS,
    HARDEN_STEP,
    WorkflowReport,
    check_ci_jobs,
    check_job_policy,
)

ROOT = Path(__file__).resolve().parents[1]


def _job(filename: str) -> dict[str, object]:
    document = yaml.safe_load((ROOT / ".github/workflows" / filename).read_text())
    job: dict[str, object] = document["jobs"]["validation"]
    return job


@pytest.mark.parametrize(
    "filename",
    [
        "pre-commit.yml",
        "docs.yml",
        "security-audit.yml",
        "codeql.yml",
        "sbom.yml",
    ],
)
def test_actual_complete_job_roles_and_selected_actions_are_admitted(filename: str) -> None:
    """Check every real required source job rather than a hand-written minimal job."""
    assert check_job_policy(".github/workflows/" + filename, _job(filename)) == []


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("env", {}, "job_scope_unclassified"),
        ("env", "not-an-object", "job_environment_not_selected"),
        ("timeout-minutes", 0, "job_timeout_unbounded"),
        ("timeout-minutes", True, "job_timeout_unbounded"),
        ("timeout-minutes", 31, "job_timeout_unbounded"),
        ("runs-on", "self-hosted", "runner_not_selected"),
        ("permissions", {"contents": "write"}, "job_permissions_not_read_only"),
        ("continue-on-error", True, "job_failure_hidden"),
        ("unknown-field", True, "job_fields_not_selected"),
        ("strategy", {}, "matrix_cancels_evidence"),
        ("strategy", "bad", "matrix_not_selected"),
        ("steps", [], "steps_not_selected"),
        ("steps", "bad", "steps_not_selected"),
        ("steps", [{}] * 21, "steps_not_selected"),
        ("steps", [None], "step_not_object"),
        ("if", "false", "required_job_can_skip"),
    ],
)
def test_real_job_field_failures_are_located_without_weakening_other_controls(
    field: str,
    value: object,
    code: str,
) -> None:
    """Reject unclassified scope, privilege, hidden failure and unbounded job mutations."""
    job = _job("security-audit.yml")
    job[field] = value
    reasons = check_job_policy(".github/workflows/security-audit.yml", job)
    assert code in {x.code for x in reasons}


def test_job_object_and_trusted_workflow_location_are_required() -> None:
    """Return authored errors for an unavailable job object or unselected workflow name."""
    assert (
        check_job_policy(".github/workflows/security-audit.yml", None)[0].code == "job_not_object"
    )
    assert check_job_policy("another.yml", {})[0].path == "workflow_policy"


def test_one_selected_matrix_preserves_evidence_and_cannot_add_environments() -> None:
    """Admit only the selected baseline row with fail-fast disabled."""
    job = _job("docs.yml")
    job["strategy"] = {"fail-fast": False, "matrix": {"python-version": ["3.13.16"]}}
    assert check_job_policy(".github/workflows/docs.yml", job) == []
    job["strategy"] = {"fail-fast": False, "matrix": {"python-version": ["3.13.16", "3.14"]}}
    assert "matrix_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/docs.yml", job)
    }


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("if", "false", "step_can_skip_required_work"),
        ("continue-on-error", False, "step_fields_not_selected"),
        ("shell", "sh", "step_shell_not_selected"),
        ("run", "true", "step_operation_ambiguous"),
        ("uses", "actions/checkout@v7", "action_or_inputs_not_selected"),
        ("with", None, "action_or_inputs_not_selected"),
        ("env", {"OTHER": "value"}, "action_environment_not_selected"),
        ("unknown-field", 1, "step_fields_not_selected"),
    ],
)
def test_actual_step_admission_refuses_conditional_ambiguous_and_unselected_operations(
    field: str,
    value: object,
    code: str,
) -> None:
    """Exercise real checkout-step mutations through the complete job boundary."""
    job = _job("docs.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    step = steps[1]
    assert isinstance(step, dict)
    step[field] = value
    assert code in {x.code for x in check_job_policy(".github/workflows/docs.yml", job)}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("version", "latest"),
        ("checksum", "0" * 64),
        ("python-version", "3.12.14"),
        ("python-arch", "aarch64"),
        ("cache-local-path", "/tmp/cache"),
        ("save-cache", True),
        ("enable-cache", False),
        ("download-from-astral-mirror", True),
        ("cache-dependency-glob", "*.py"),
        ("unexpected", "input"),
    ],
)
def test_uv_tool_cache_and_interpreter_selection_cannot_drift(key: str, value: object) -> None:
    """Refuse each actual setup input independently, keeping the remaining job intact."""
    job = _job("security-audit.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    settings = steps[3]["with"]
    settings[key] = value
    assert "action_or_inputs_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/security-audit.yml", job)
    }


def test_required_commands_actions_order_and_environments_are_not_replaceable() -> None:
    """Keep the real operation sequence and command-specific runtime fixture."""
    original = _job("security-audit.yml")
    job = copy.deepcopy(original)
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[-1]["run"] = "true"
    codes = {x.code for x in check_job_policy(".github/workflows/security-audit.yml", job)}
    assert {"required_surface_omitted", "operation_sequence_not_selected"} <= codes
    job = copy.deepcopy(original)
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[-1]["env"] = {"SCPN_QC_SIM_REJECTION_PYTHON": "unknown"}
    assert "command_environment_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/security-audit.yml", job)
    }
    job = _job("docs.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[1]["with"]["persist-credentials"] = True
    assert "action_or_inputs_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/docs.yml", job)
    }


def test_real_codeql_analysis_cannot_be_dropped_or_published() -> None:
    """Retain the actual init/query execution and explicit no-upload settings."""
    job = _job("codeql.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[-1]["with"]["upload"] = "always"
    assert "action_or_inputs_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/codeql.yml", job)
    }
    steps.pop()
    assert "codeql_analysis_omitted" in {
        x.code for x in check_job_policy(".github/workflows/codeql.yml", job)
    }


def _publication() -> dict[str, object]:
    document = yaml.safe_load((ROOT / ".github/workflows/scorecard.yml").read_text())
    job: dict[str, object] = document["jobs"]["publication"]
    return job


def _publication_codes(job: object) -> set[str]:
    reasons = check_job_policy(".github/workflows/scorecard.yml", job)
    return {x.code for x in reasons}


def test_actual_publication_job_is_the_single_identity_token_exception() -> None:
    """Admit the real Scorecard publication job exactly as maintained."""
    assert _publication_codes(_publication()) == set()


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("env", {"CI_JOB_CLASS": "publication"}, "publication_job_fields_not_selected"),
        ("container", "ubuntu:24.04", "publication_job_fields_not_selected"),
        ("timeout-minutes", 0, "job_timeout_unbounded"),
        ("timeout-minutes", True, "job_timeout_unbounded"),
        ("runs-on", "self-hosted", "runner_not_selected"),
        ("permissions", {"contents": "read"}, "publication_permissions_not_selected"),
        (
            "permissions",
            {"contents": "read", "id-token": "write", "security-events": "write"},
            "publication_permissions_not_selected",
        ),
        ("if", "true", "publication_scope_changed"),
    ],
)
def test_publication_job_field_mutations_are_refused(field: str, value: object, code: str) -> None:
    """Refuse a job environment, a container, unbounded time, another runner, other authority or scope."""
    job = _publication()
    job[field] = value
    assert code in _publication_codes(job)


@pytest.mark.parametrize(
    ("index", "key", "value"),
    [
        (1, "uses", "ossf/scorecard-action@v2.6.0"),
        (
            1,
            "uses",
            "docker://ghcr.io/ossf/scorecard-action@sha256:"
            "7a62770a1e88f3bcaed20cbf9a57206c6531eb77653e415ca3c3c6e8d140877b",
        ),
        (1, "env", {"INPUT_PUBLISH_RESULTS": "true"}),
        (1, "if", "false"),
        (0, "with", {"persist-credentials": True, "fetch-depth": 0}),
        (0, "run", "true"),
    ],
)
def test_publication_step_mutations_are_refused(index: int, key: str, value: object) -> None:
    """Refuse a renamed or image-referenced action, a step environment, a skip and a run step."""
    job = _publication()
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[index][key] = value
    assert "publication_steps_not_selected" in _publication_codes(job)


@pytest.mark.parametrize(
    ("key", "value"),
    [("publish_results", False), ("fail_on_publish_error", False), ("results_format", "sarif")],
)
def test_publication_inputs_are_exact(key: str, value: object) -> None:
    """Refuse turning publication off, hiding a rejected result or changing the result format."""
    job = _publication()
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[2]["with"][key] = value
    assert "publication_steps_not_selected" in _publication_codes(job)


def test_publication_job_cannot_gain_or_lose_a_step() -> None:
    """Refuse an added upload step and a missing Scorecard step."""
    job = _publication()
    steps = job["steps"]
    assert isinstance(steps, list)
    steps.append(
        {
            "name": "Upload",
            "uses": "github/codeql-action/upload-sarif@819595899d1cfe1cc8699600736abce75d59edb3",
            "with": {"sarif_file": "scorecard-results.json"},
        }
    )
    assert "publication_steps_not_selected" in _publication_codes(job)
    del steps[2:]
    assert "publication_steps_not_selected" in _publication_codes(job)


def test_publication_action_and_identity_token_are_refused_in_read_only_jobs() -> None:
    """Keep the publishing action and its identity token out of the six read-only workflows."""
    publication_steps = _publication()["steps"]
    assert isinstance(publication_steps, list)
    job = _job("docs.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    steps.append(copy.deepcopy(publication_steps[2]))
    codes = {x.code for x in check_job_policy(".github/workflows/docs.yml", job)}
    assert "action_or_inputs_not_selected" in codes
    job = _job("docs.yml")
    job["permissions"] = {"contents": "read", "id-token": "write"}
    codes = {x.code for x in check_job_policy(".github/workflows/docs.yml", job)}
    assert "job_permissions_not_read_only" in codes


@pytest.mark.parametrize(
    "replacement",
    [
        "",
        "--build-constraints requirements-rejection.txt ",
        "--build-constraints /tmp/build-constraints.txt ",
    ],
)
def test_source_build_constraints_cannot_be_omitted_or_replaced(replacement: str) -> None:
    """Refuse a real bootstrap job that stops enforcing the selected build graph.

    Parameters
    ----------
    replacement : str
        Missing or alternate constraint selection in an otherwise valid job.
    """
    job = _job("security-audit.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    command = steps[4]["run"]
    steps[4]["run"] = command.replace("--build-constraints requirements-dev.txt ", replacement)
    assert "operation_sequence_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/security-audit.yml", job)
    }


def _ci_jobs() -> dict[str, object]:
    document = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    jobs: dict[str, object] = document["jobs"]
    return jobs


def _ci_codes(jobs: dict[str, object]) -> set[str]:
    return {x.code for x in check_ci_jobs(".github/workflows/ci.yml", jobs)}


def test_actual_sharded_correctness_jobs_meet_their_exact_contract() -> None:
    """Admit the real plan, checks, shard, combine, record and aggregate jobs as maintained."""
    assert _ci_codes(_ci_jobs()) == set()
    report = WorkflowReport(tuple(check_ci_jobs(".github/workflows/ci.yml", {})))
    assert report.exit_code == 2 and report.as_dict()["status"] == "refused"
    assert len(report.reasons) == len(CI_JOBS) == 6
    validation = _ci_jobs()["validation"]
    assert check_job_policy(".github/workflows/ci.yml", validation)[0].code == (
        "workflow_name_not_selected"
    )


@pytest.mark.parametrize(
    ("job_id", "field", "value"),
    [
        ("plan", "outputs", {}),
        ("validation", "permissions", {"contents": "write"}),
        ("validation", "continue-on-error", True),
        ("shard", "strategy", {"fail-fast": False, "matrix": {"shard": [0, 1, 2]}}),
        ("shard", "strategy", {"fail-fast": True, "matrix": {"shard": [0, 1, 2, 3]}}),
        ("combine", "needs", ["plan", "shard"]),
        ("record", "if", "$" + "{{ always() }}"),
        ("gate", "if", "$" + "{{ success() }}"),
        ("gate", "needs", ["plan", "validation", "shard", "combine"]),
    ],
)
def test_sharded_job_field_mutations_are_refused(job_id: str, field: str, value: object) -> None:
    """Refuse changed outputs, authority, hidden failure, matrix, needs and conditions."""
    jobs = _ci_jobs()
    job = jobs[job_id]
    assert isinstance(job, dict)
    job[field] = value
    assert _ci_codes(jobs) == {job_id + "_job_contract_changed"}


@pytest.mark.parametrize(
    ("job_id", "index", "key", "value"),
    [
        ("plan", 5, "key", "shard-timings-coverage"),
        ("plan", 7, "if-no-files-found", "warn"),
        ("validation", 8, "include-hidden-files", False),
        ("shard", 7, "digest-mismatch", "ignore"),
        ("shard", 9, "retention-days", 90),
        ("combine", 7, "pattern", "shard-report-*"),
        ("combine", 7, "pattern", "shard-report-" + "$" + "{{ github.run_attempt }}-*"),
        ("record", 8, "key", "shard-timings-coverage"),
    ],
)
def test_sharded_action_input_mutations_are_refused(
    job_id: str, index: int, key: str, value: object
) -> None:
    """Refuse an unpinned cache key, a hidden missing file, a skipped digest check and others."""
    jobs = _ci_jobs()
    job = jobs[job_id]
    assert isinstance(job, dict)
    job["steps"][index]["with"][key] = value
    assert _ci_codes(jobs) == {job_id + "_job_contract_changed"}


def test_every_job_of_every_workflow_starts_by_hardening_the_runner() -> None:
    """Hold every job, including the publication and aggregate jobs, to the hardening first step."""
    for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
        document = yaml.safe_load(path.read_text())
        for job in document["jobs"].values():
            assert job["steps"][0] == HARDEN_STEP, path.name


@pytest.mark.parametrize(
    "inputs",
    [{"egress-policy": "none"}, {}, {"egress-policy": "audit", "disable-sudo": "true"}],
)
def test_hardening_inputs_cannot_drift(inputs: dict[str, object]) -> None:
    """Refuse a hardening step whose egress policy is changed, missing or extended."""
    job = _job("docs.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    steps[0]["with"] = inputs
    assert "action_or_inputs_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/docs.yml", job)
    }


@pytest.mark.parametrize(
    "inputs",
    [
        {"fail-on-severity": "critical", "comment-summary-in-pr": "never"},
        {"fail-on-severity": "low"},
        {"fail-on-severity": "low", "comment-summary-in-pr": "always"},
    ],
)
def test_dependency_review_inputs_cannot_drift(inputs: dict[str, object]) -> None:
    """Refuse a review that tolerates more severity, posts comments or changes its inputs."""
    job = _job("dependency-review.yml")
    steps = job["steps"]
    assert isinstance(steps, list)
    assert check_job_policy(".github/workflows/dependency-review.yml", job) == []
    steps[2]["with"] = inputs
    assert "action_or_inputs_not_selected" in {
        x.code for x in check_job_policy(".github/workflows/dependency-review.yml", job)
    }


def test_sharded_commands_and_the_aggregate_are_exact() -> None:
    """Refuse another shard command, its environment and an aggregate that accepts less."""
    jobs = _ci_jobs()
    shard = jobs["shard"]
    gate = jobs["gate"]
    assert isinstance(shard, dict) and isinstance(gate, dict)
    shard["steps"][8]["env"]["SHARD"] = "0"
    gate["steps"][1]["run"] = 'test "$COMBINE_RESULT" = success'
    assert _ci_codes(jobs) == {"shard_job_contract_changed", "gate_job_contract_changed"}
