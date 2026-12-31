# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — workflow job and action rules
"""Selected job roles, action contracts and controlled workflow reports."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from foundation_facts import FACTS

PROVENANCE_SHA256 = FACTS.pin("workflow-provenance.json")
ROLES = {
    "ci.yml": "correctness",
    "pre-commit.yml": "hook-parity",
    "docs.yml": "documentation",
    "security-audit.yml": "audit",
    "codeql.yml": "analysis",
    "sbom.yml": "inventory",
    "scorecard.yml": "publication",
    "dependency-review.yml": "review",
}
HARDEN_RUNNER = "step-security/harden-runner@2729a7c62761011636927c1fdd6ae297c79cf96c"
HARDEN_INPUTS: dict[str, object] = {"egress-policy": "audit"}
HARDEN_STEP: dict[str, object] = {
    "name": "Harden the runner and record its egress",
    "uses": HARDEN_RUNNER,
    "with": HARDEN_INPUTS,
}
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
DEPENDENCY_REVIEW = (
    # A release tag can move. The job must use the reviewed action commit.
    "actions/dependency-review-action@bbc44d14a204704ccc493733616cd1e93a0321ec"
)
DEPENDENCY_REVIEW_INPUTS: dict[str, object] = {
    "fail-on-severity": "low",
    "comment-summary-in-pr": "never",
}
SETUP_UV = "astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951"
CODEQL_INIT = "github/codeql-action/init@536ab0cf61cdc964bbc218ac93b5274e7c297b2c"
CODEQL_ANALYZE = "github/codeql-action/analyze@536ab0cf61cdc964bbc218ac93b5274e7c297b2c"
PUBLICATION_ACTION = "ossf/scorecard-action@23f22cd43608bae7a1f1fa2603d7314dee9538a5"
PUBLICATION_SCOPE = "$" + "{{ github.event.repository.private == false }}"
PUBLICATION_TRIGGERS: dict[str, object] = {
    "push": {"branches": ["main"]},
    "schedule": [{"cron": FACTS.scorecard_cron}],
}
PUBLICATION_STEPS: list[dict[str, object]] = [
    HARDEN_STEP,
    {
        "name": "Read the exact source",
        "uses": CHECKOUT,
        "with": {"persist-credentials": False, "fetch-depth": 0},
    },
    {
        "name": "Analyse and publish the Scorecard result",
        "uses": PUBLICATION_ACTION,
        "with": {
            "results_file": "scorecard-results.json",
            "results_format": "json",
            "publish_results": True,
            "fail_on_publish_error": True,
        },
    },
]
UV_CHECKSUM = "5ef099434875a9c9178db4c6d058b829f9b0619aaf9258ee38dec848acc216b9"
MAX_BYTES = 262_144


BASE_OPERATIONS: list[tuple[str, str]] = [
    ("uses", HARDEN_RUNNER),
    ("uses", "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"),
    (
        "run",
        "mkdir -p .tool-cache/tmp .tool-cache/uv-cache .tool-cache/pre-commit .tool-cache/reports",
    ),
    ("uses", "astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951"),
    (
        "run",
        "uv venv --python 3.13.18 .venv\nuv pip sync --require-hashes --build-constraints requirements-dev.txt --python .venv/bin/python requirements-dev.txt",
    ),
]

APPROVED_OPERATIONS: dict[str, list[tuple[str, str]]] = {
    "codeql.yml": [
        *BASE_OPERATIONS,
        (
            "run",
            "mkdir -p .tool-cache/codeql\ncurl --fail --location --proto '=https' --tlsv1.2 --retry 8 --retry-all-errors --retry-max-time 240 --max-time 300 --output .tool-cache/codeql/bundle.tar.gz https://github.com/github/codeql-action/releases/download/codeql-bundle-v2.27.7/codeql-bundle-linux64.tar.gz\nsha256sum --check --strict <<'CHECKSUM'\n3305b7323394d5a0e31b1804bdb6869ecb79417d14b8a7d1ae66e5fdc347ff60  .tool-cache/codeql/bundle.tar.gz\nCHECKSUM\ntest \"$(wc -c < .tool-cache/codeql/bundle.tar.gz)\" -eq 696161987",
        ),
        ("uses", "github/codeql-action/init@536ab0cf61cdc964bbc218ac93b5274e7c297b2c"),
        (
            "uses",
            "github/codeql-action/analyze@536ab0cf61cdc964bbc218ac93b5274e7c297b2c",
        ),
    ],
    "docs.yml": [
        *BASE_OPERATIONS,
        ("run", "make native-tools"),
        ("run", "make links"),
        ("run", "make accessibility"),
    ],
    "dependency-review.yml": [*BASE_OPERATIONS[:2], ("uses", DEPENDENCY_REVIEW)],
    "pre-commit.yml": [
        *BASE_OPERATIONS,
        ("run", "make native-tools"),
        ("run", "make hook-check"),
    ],
    "sbom.yml": [*BASE_OPERATIONS, ("run", "make native-tools"), ("run", "make sbom")],
    "security-audit.yml": [
        *BASE_OPERATIONS,
        ("run", "make native-tools"),
        ("run", "make source-audit"),
    ],
}


CACHE_RESTORE = "actions/cache/restore@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
CACHE_SAVE = "actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
UPLOAD_ARTIFACT = "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9"
DOWNLOAD_ARTIFACT = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
SHARD_COUNT = 4
SETUP_UV_INPUTS: dict[str, object] = {
    "version": "0.14.0",
    "checksum": UV_CHECKSUM,
    "python-version": "3.13.18",
    "python-arch": "x86_64",
    "enable-cache": True,
    "save-cache": False,
    "cache-local-path": ".tool-cache/uv-cache",
    "cache-dependency-glob": "requirements-dev.txt\nrequirements-rejection.txt\npyproject.toml",
    "download-from-astral-mirror": False,
}
REJECTION_FIXTURE = (
    "uv venv --python 3.12.16 .tool-cache/python-rejection\n"
    "uv pip sync --require-hashes --python .tool-cache/python-rejection/bin/python "
    "requirements-rejection.txt"
)


def _expression(text: str) -> str:
    return "$" + "{{ " + text + " }}"


def _job_environment(job_class: str) -> dict[str, object]:
    return {
        "CI_JOB_CLASS": job_class,
        "CI_SOURCE_SCOPE": "maintained-python-and-repository",
    }


def _upload(name: str, artifact: str, path: str) -> dict[str, object]:
    return {
        "name": name,
        "uses": UPLOAD_ARTIFACT,
        "with": {
            "name": artifact,
            "path": path,
            "if-no-files-found": "error",
            "retention-days": 7,
            "include-hidden-files": True,
        },
    }


_REJECTION_ENVIRONMENT = {
    FACTS.rejection_variable: _expression("github.workspace")
    + "/.tool-cache/python-rejection/bin/python"
}
_SETUP_STEPS: list[dict[str, object]] = [
    HARDEN_STEP,
    {
        "name": "Read the exact source",
        "uses": CHECKOUT,
        "with": {"persist-credentials": False, "fetch-depth": 0},
    },
    {"name": "Prepare local cache directories", "run": BASE_OPERATIONS[2][1]},
    {
        "name": "Select the verified uv release",
        "uses": SETUP_UV,
        "with": SETUP_UV_INPUTS,
    },
    {"name": "Create the actual tooling environment", "run": BASE_OPERATIONS[4][1]},
]
_RUNTIME_STEPS: list[dict[str, object]] = [
    {
        "name": "Provision the real unsupported-runtime fixture",
        "run": REJECTION_FIXTURE,
    },
    {"name": "Verify native executable identities", "run": "make native-tools"},
]
_TIMING_PREFIX = (
    "shard-timings-coverage-"
    + _expression(
        "hashFiles('requirements-dev.txt', 'requirements-rejection.txt', 'pyproject.toml')"
    )
    + "-"
)
_TIMING_KEY = (
    _TIMING_PREFIX
    + _expression("github.run_id")
    + "-"
    # A retry keeps its run ID. Its attempt distinguishes the new sample.
    + _expression("github.run_attempt")
)
_RUN = _expression("github.run_id") + "-" + _expression("github.run_attempt")
_DOWNLOAD_PLAN: dict[str, object] = {
    "name": "Receive the shard plan",
    "uses": DOWNLOAD_ARTIFACT,
    "with": {
        "artifact-ids": _expression("needs.plan.outputs.plan-id"),
        "path": ".tool-cache/shard-plan",
        "merge-multiple": True,
        "digest-mismatch": "error",
    },
}
_DOWNLOAD_REPORTS: dict[str, object] = {
    "name": "Receive every shard report of this attempt",
    "uses": DOWNLOAD_ARTIFACT,
    "with": {
        "pattern": "shard-report-" + _RUN + "-*",
        "path": ".tool-cache/shard-reports",
        "digest-mismatch": "error",
    },
}
_MAIN_PUSH = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
_RUN_ENVIRONMENT = {
    "RUN_ID": _expression("github.run_id"),
    "RUN_ATTEMPT": _expression("github.run_attempt"),
}
_GATE_COMMAND = (
    'test "$PLAN_RESULT" = success\n'
    'test "$VALIDATION_RESULT" = success\n'
    'test "$SHARD_RESULT" = success\n'
    'test "$COMBINE_RESULT" = success\n'
    'if test "$RECORD_REQUIRED" = true; then test "$RECORD_RESULT" = success; '
    'else test "$RECORD_RESULT" = skipped; fi'
)
CI_JOBS: dict[str, dict[str, object]] = {
    "plan": {
        "name": "Shard plan",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 10,
        "outputs": {"plan-id": _expression("steps.plan-upload.outputs.artifact-id")},
        "env": _job_environment("plan"),
        "steps": [
            *_SETUP_STEPS,
            {
                "name": "Restore the measured module durations",
                "uses": CACHE_RESTORE,
                "with": {
                    "path": ".tool-cache/shard-timings",
                    "key": _TIMING_KEY,
                    "restore-keys": _TIMING_PREFIX,
                },
            },
            {"name": "Plan duration-balanced test shards", "run": "make shard-plan"},
            {
                "id": "plan-upload",
                **_upload(
                    "Hand the plan to every shard",
                    "shard-plan-" + _RUN,
                    ".tool-cache/shard-plan/",
                ),
            },
        ],
    },
    "validation": {
        "name": "Repository checks",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 20,
        "outputs": {
            "report-id": _expression("steps.checks-upload.outputs.artifact-id"),
        },
        "env": _job_environment("correctness"),
        "steps": [
            *_SETUP_STEPS,
            *_RUNTIME_STEPS,
            {
                "name": "Run every repository check except the sharded tests",
                "run": "make ci-checks",
                "env": _REJECTION_ENVIRONMENT,
            },
            {
                "id": "checks-upload",
                **_upload(
                    "Hand the check report to the combine job",
                    "checks-report-" + _RUN,
                    ".tool-cache/checks-report/",
                ),
            },
        ],
    },
    "shard": {
        "name": "Test shard " + _expression("matrix.shard"),
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 20,
        "needs": ["plan"],
        "strategy": {"fail-fast": False, "matrix": {"shard": list(range(SHARD_COUNT))}},
        "env": _job_environment("test-shard"),
        "steps": [
            *_SETUP_STEPS,
            *_RUNTIME_STEPS,
            _DOWNLOAD_PLAN,
            {
                "name": "Run exactly this shard's planned modules",
                "run": "make test-shard",
                "env": {"SHARD": _expression("matrix.shard"), **_REJECTION_ENVIRONMENT},
            },
            _upload(
                "Hand the observations and coverage data to the combine job",
                "shard-report-" + _RUN + "-" + _expression("matrix.shard"),
                ".tool-cache/shard-report/",
            ),
        ],
    },
    "combine": {
        "name": "Combined correctness",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 10,
        "needs": ["plan", "validation", "shard"],
        "env": _job_environment("combine"),
        "steps": [
            *_SETUP_STEPS,
            _DOWNLOAD_PLAN,
            {
                "name": "Receive the check report",
                "uses": DOWNLOAD_ARTIFACT,
                "with": {
                    "artifact-ids": _expression("needs.validation.outputs.report-id"),
                    "path": ".tool-cache/checks-report",
                    "merge-multiple": True,
                    "digest-mismatch": "error",
                },
            },
            _DOWNLOAD_REPORTS,
            {
                "name": "Verify every shard and combine coverage once",
                "run": "make shard-combine",
                "env": _RUN_ENVIRONMENT,
            },
        ],
    },
    "record": {
        "name": "Record module durations",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 10,
        "needs": ["plan", "combine"],
        "if": _expression(_MAIN_PUSH),
        "env": _job_environment("record"),
        "steps": [
            *_SETUP_STEPS,
            _DOWNLOAD_PLAN,
            _DOWNLOAD_REPORTS,
            {
                "name": "Fold the verified durations into the timing record",
                "run": "make shard-record",
                "env": _RUN_ENVIRONMENT,
            },
            {
                "name": "Save the timing record from main",
                "uses": CACHE_SAVE,
                "with": {"path": ".tool-cache/shard-timings", "key": _TIMING_KEY},
            },
        ],
    },
    "gate": {
        "name": "Required correctness result",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 2,
        "needs": ["plan", "validation", "shard", "combine", "record"],
        "if": _expression("always()"),
        "env": {
            "CI_JOB_CLASS": "aggregate",
            "CI_SOURCE_SCOPE": "required-job-results",
            "PLAN_RESULT": _expression("needs.plan.result"),
            "VALIDATION_RESULT": _expression("needs.validation.result"),
            "SHARD_RESULT": _expression("needs.shard.result"),
            "COMBINE_RESULT": _expression("needs.combine.result"),
            "RECORD_RESULT": _expression("needs.record.result"),
            "RECORD_REQUIRED": _expression(_MAIN_PUSH),
        },
        "steps": [
            HARDEN_STEP,
            {"name": "Require every real result", "run": _GATE_COMMAND},
        ],
    },
}


# The release workflow exists only in a repository that defines a distribution. It builds the wheel
# without any credential, twice from independent exports, checks that the tag names the version on
# main, and hands the one verified wheel to the publishing job, the only job with an identity token,
# which runs in the protected "pypi" environment and uploads with attestations.
RELEASE_WORKFLOW = "publish.yml"
PYPI_PUBLISH = "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
RELEASE_TRIGGERS: dict[str, object] = {"push": {"tags": ["v*"]}}
# The download action lists every artefact for an empty ID and accepts a list of IDs, so the
# publishing job admits exactly one positive decimal ID before it downloads, and exactly one regular
# wheel afterwards: no link, no directory, no second file.
RELEASE_ID_CHECK = '[[ "$DIST_ID" =~ ^[1-9][0-9]*$ ]]'
RELEASE_WHEEL_CHECK = "\n".join(
    [
        "shopt -s nullglob dotglob",
        "files=(dist/*)",
        "[[ ${#files[@]} == 1 ]]",
        '[[ -f "${files[0]}" && ! -L "${files[0]}" && "${files[0]}" == *.whl ]]',
    ]
)
RELEASE_DEFAULTS: dict[str, object] = {"run": {"shell": "bash"}}
RELEASE_ENVIRONMENT: dict[str, object] = {
    "PYTHONDONTWRITEBYTECODE": "1",
    "UV_LINK_MODE": "hardlink",
    "UV_CACHE_DIR": _expression("github.workspace") + "/.tool-cache/uv-cache",
    "TMPDIR": _expression("github.workspace") + "/.tool-cache/tmp",
    "PRE_COMMIT_HOME": _expression("github.workspace") + "/.tool-cache/pre-commit",
}
# The release build restores no cache: a cache another workflow saved could otherwise reach the
# published wheel.
RELEASE_SETUP_STEPS: list[dict[str, object]] = [
    *_SETUP_STEPS[:3],
    {
        "name": "Select the verified uv release without any cache",
        "uses": SETUP_UV,
        "with": {
            "version": SETUP_UV_INPUTS["version"],
            "checksum": UV_CHECKSUM,
            "python-version": SETUP_UV_INPUTS["python-version"],
            "python-arch": SETUP_UV_INPUTS["python-arch"],
            "enable-cache": False,
            "download-from-astral-mirror": False,
        },
    },
    _SETUP_STEPS[4],
]
RELEASE_JOBS: dict[str, dict[str, object]] = {
    "build": {
        "name": "Build and verify the release wheel",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 20,
        "permissions": {"contents": "read"},
        "outputs": {"dist-id": _expression("steps.dist-upload.outputs.artifact-id")},
        "env": _job_environment("release-build"),
        "steps": [
            *RELEASE_SETUP_STEPS,
            {
                "name": "Require the tag to name the version of a commit on main",
                "run": "make release-check",
                "env": {"RELEASE_TAG": _expression("github.ref_name")},
            },
            {
                "name": "Build the wheel twice and require identical bytes",
                "run": "make release-build",
            },
            {
                "id": "dist-upload",
                "name": "Hand the verified wheel to the publishing job",
                "uses": UPLOAD_ARTIFACT,
                "with": {
                    "name": "release-dist-" + _RUN,
                    "path": "dist/",
                    "if-no-files-found": "error",
                    "retention-days": 30,
                    "include-hidden-files": False,
                },
            },
        ],
    },
    "publish": {
        "name": "Publish the verified wheel to PyPI",
        "runs-on": "ubuntu-24.04",
        "timeout-minutes": 10,
        "needs": ["build"],
        "environment": "pypi",
        "permissions": {"contents": "read", "id-token": "write"},
        "steps": [
            HARDEN_STEP,
            {
                "name": "Require one upload ID",
                "env": {"DIST_ID": _expression("needs.build.outputs.dist-id")},
                "run": RELEASE_ID_CHECK,
            },
            {
                "name": "Receive exactly the verified wheel",
                "uses": DOWNLOAD_ARTIFACT,
                "with": {
                    "artifact-ids": _expression("needs.build.outputs.dist-id"),
                    "path": "dist",
                    "digest-mismatch": "error",
                },
            },
            {"name": "Require a single regular wheel", "run": RELEASE_WHEEL_CHECK},
            {
                "name": "Upload with trusted publishing and attestations",
                "uses": PYPI_PUBLISH,
                "with": {"packages-dir": "dist/", "attestations": True},
            },
        ],
    },
}


@dataclass(frozen=True)
class WorkflowIssue:
    """Locate a controlled workflow-policy diagnostic.

    Parameters
    ----------
    path : str
        Fixed repository-relative input name.
    code : str
        Authored diagnostic identifier.
    exit_code : int
        Refusal (2), unavailable input (3), or invalid invocation (4).
    """

    path: str
    code: str
    exit_code: int = 2


@dataclass(frozen=True)
class WorkflowReport:
    """Retain all structural and selected-source workflow diagnoses.

    Parameters
    ----------
    reasons : tuple of WorkflowIssue
        Every observed diagnosis, without received content or absolute paths.
    """

    reasons: tuple[WorkflowIssue, ...]

    @property
    def exit_code(self) -> int:
        """Return configuration, unavailable input, refusal, then success precedence."""
        return max((x.exit_code for x in self.reasons), default=0)

    def as_dict(self) -> dict[str, object]:
        """Return the named workflow-policy report without an execution verdict."""
        return {
            "gate": "workflow_policy",
            "scope": FACTS.scope,
            "status": {
                0: "pass",
                2: "refused",
                3: "unavailable",
                4: "invalid",
            }[self.exit_code],
            "reasons": [{"path": x.path, "code": x.code} for x in self.reasons],
        }


def _action_valid(action: str, inputs: object) -> bool:
    if not isinstance(inputs, dict):
        return False
    if action == HARDEN_RUNNER:
        return inputs == HARDEN_INPUTS
    if action == DEPENDENCY_REVIEW:
        return inputs == DEPENDENCY_REVIEW_INPUTS
    if action == CHECKOUT:
        return inputs == {"persist-credentials": False, "fetch-depth": 0}
    if action == SETUP_UV:
        return inputs == SETUP_UV_INPUTS
    if action == CODEQL_INIT:
        return inputs == {
            "languages": "python",
            "build-mode": "none",
            "tools": ".tool-cache/codeql/bundle.tar.gz",
            "config": "\n".join(
                ["paths:", *(f"  - {path}" for path in FACTS.code_paths)],
            ),
            "ram": 4096,
            "threads": 2,
        }
    if action == CODEQL_ANALYZE:
        return inputs == {
            "upload": "never",
            "upload-database": False,
            "output": ".tool-cache/reports/codeql",
            "skip-queries": False,
            "ram": 4096,
            "threads": 2,
        }
    return False


def check_publication_workflow(
    name: str,
    value: dict[object, object],
) -> list[WorkflowIssue]:
    """Inspect the top level of the one publication workflow.

    Publishing a Scorecard result needs an identity token, and the Scorecard
    service accepts a publishing workflow only without top-level environment
    variables or defaults and without workflow-level write permissions. This
    workflow is therefore held to its exact fields, triggers and empty
    top-level authority instead of the read-only workflow contract.

    Parameters
    ----------
    name : str
        Trusted repository-relative workflow name.
    value : dict
        Received YAML workflow object.

    Returns
    -------
    list of WorkflowIssue
        Every observed top-level violation.
    """
    reasons: list[WorkflowIssue] = []
    if set(value) != {"name", "on", "permissions", "jobs"}:
        reasons.append(WorkflowIssue(name, "publication_workflow_fields_not_selected"))
    if value.get("on") != PUBLICATION_TRIGGERS:
        reasons.append(WorkflowIssue(name, "publication_triggers_not_selected"))
    if value.get("permissions") != {}:
        reasons.append(WorkflowIssue(name, "workflow_permissions_not_empty"))
    return reasons


def _publication_job_issues(
    name: str,
    job: dict[object, object],
) -> list[WorkflowIssue]:
    """Hold the publication job, the only one with an identity token, to its exact shape."""
    reasons: list[WorkflowIssue] = []
    if set(job) != {"name", "runs-on", "timeout-minutes", "if", "permissions", "steps"}:
        reasons.append(WorkflowIssue(name, "publication_job_fields_not_selected"))
    timeout = job.get("timeout-minutes")
    if type(timeout) is not int or not 1 <= timeout <= 30:
        reasons.append(WorkflowIssue(name, "job_timeout_unbounded"))
    if job.get("runs-on") != "ubuntu-24.04":
        reasons.append(WorkflowIssue(name, "runner_not_selected"))
    if job.get("permissions") != {"contents": "read", "id-token": "write"}:
        reasons.append(WorkflowIssue(name, "publication_permissions_not_selected"))
    if job.get("if") != PUBLICATION_SCOPE:
        reasons.append(WorkflowIssue(name, "publication_scope_changed"))
    if job.get("steps") != PUBLICATION_STEPS:
        reasons.append(WorkflowIssue(name, "publication_steps_not_selected"))
    return reasons


def check_release_workflow(
    name: str,
    value: dict[object, object],
) -> list[WorkflowIssue]:
    """Hold the release workflow to its exact fields, trigger, empty top-level authority and jobs.

    Parameters
    ----------
    name : str
        Trusted repository-relative workflow name.
    value : dict
        Received YAML workflow object.

    Returns
    -------
    list of WorkflowIssue
        Every observed violation, one per differing field or job.
    """
    reasons: list[WorkflowIssue] = []
    if set(value) != {"name", "on", "permissions", "defaults", "env", "jobs"}:
        reasons.append(WorkflowIssue(name, "release_workflow_fields_not_selected"))
    if (
        value.get("defaults") != RELEASE_DEFAULTS
        # A change in either field produces the same tooling diagnostic.
        or value.get("env") != RELEASE_ENVIRONMENT
    ):
        reasons.append(WorkflowIssue(name, "tooling_environment_not_selected"))
    if value.get("on") != RELEASE_TRIGGERS:
        reasons.append(WorkflowIssue(name, "release_triggers_not_selected"))
    if value.get("permissions") != {}:
        reasons.append(WorkflowIssue(name, "workflow_permissions_not_empty"))
    jobs = value.get("jobs")
    if not isinstance(jobs, dict) or set(jobs) != set(RELEASE_JOBS):
        return [*reasons, WorkflowIssue(name, "job_set_not_classified")]
    reasons.extend(
        WorkflowIssue(name, job_id + "_job_contract_changed")
        for job_id, job in RELEASE_JOBS.items()
        if jobs[job_id] != job
    )
    return reasons


def check_ci_jobs(name: str, jobs: dict[str, object]) -> list[WorkflowIssue]:
    """Hold every job of the sharded correctness workflow to its exact contract.

    The correctness workflow plans the test shards, runs the repository checks
    beside them, combines and verifies their evidence, records their durations
    from main and aggregates every result. Each job is compared with its exact
    selected definition, so any changed field, step, input, needs, condition or
    matrix refuses.

    Parameters
    ----------
    name : str
        Trusted repository-relative workflow name.
    jobs : dict
        Received YAML jobs object.

    Returns
    -------
    list of WorkflowIssue
        One located reason per job that differs from its contract.
    """
    return [
        WorkflowIssue(name, job_id + "_job_contract_changed")
        for job_id, job in CI_JOBS.items()
        if jobs.get(job_id) != job
    ]


def _job_scope_issues(name: str, job: dict[object, object]) -> list[WorkflowIssue]:
    """Check the selected fields and source classification."""
    reasons: list[WorkflowIssue] = []
    allowed_job_keys = {
        "name",
        "runs-on",
        "timeout-minutes",
        "env",
        "steps",
        "permissions",
        "continue-on-error",
        "strategy",
        "if",
        "needs",
    }
    if set(job) - allowed_job_keys:
        reasons.append(WorkflowIssue(name, "job_fields_not_selected"))
    env = job.get("env")
    expected_env_keys = {"CI_JOB_CLASS", "CI_SOURCE_SCOPE"}
    if not isinstance(env, dict) or set(env) != expected_env_keys:
        reasons.append(WorkflowIssue(name, "job_environment_not_selected"))
    role = ROLES[Path(name).name]
    if (
        not isinstance(env, dict)
        or env.get("CI_JOB_CLASS") != role
        or env.get("CI_SOURCE_SCOPE") != "maintained-python-and-repository"
    ):
        reasons.append(WorkflowIssue(name, "job_scope_unclassified"))
    return reasons


def _execution_issues(name: str, job: dict[object, object]) -> list[WorkflowIssue]:
    """Check runner, time, permissions and matrix failure policy."""
    reasons: list[WorkflowIssue] = []
    timeout = job.get("timeout-minutes")
    if type(timeout) is not int or not 1 <= timeout <= 30:
        reasons.append(WorkflowIssue(name, "job_timeout_unbounded"))
    if job.get("runs-on") != "ubuntu-24.04":
        reasons.append(WorkflowIssue(name, "runner_not_selected"))
    if "permissions" in job and job["permissions"] != {"contents": "read"}:
        reasons.append(WorkflowIssue(name, "job_permissions_not_read_only"))
    if job.get("continue-on-error", False) is not False:
        reasons.append(WorkflowIssue(name, "job_failure_hidden"))
    if "strategy" in job:
        strategy = job["strategy"]
        if not isinstance(strategy, dict) or strategy.get("fail-fast") is not False:
            reasons.append(WorkflowIssue(name, "matrix_cancels_evidence"))
        if strategy != {"fail-fast": False, "matrix": {"python-version": ["3.13.18"]}}:
            reasons.append(WorkflowIssue(name, "matrix_not_selected"))
    return reasons


def _step_issues(
    name: str, step: dict[object, object], operations: list[tuple[str, str]]
) -> list[WorkflowIssue]:
    """Record one unambiguous operation and report violations in policy order."""
    reasons: list[WorkflowIssue] = []
    if set(step) - {"name", "id", "uses", "with", "run", "env", "shell"}:
        reasons.append(WorkflowIssue(name, "step_fields_not_selected"))
    if "shell" in step and step["shell"] != "bash":
        reasons.append(WorkflowIssue(name, "step_shell_not_selected"))
    if any(key in step for key in ("if", "continue-on-error")):
        reasons.append(WorkflowIssue(name, "step_can_skip_required_work"))
    action = step.get("uses")
    command = step.get("run")
    if isinstance(action, str) and command is None:
        operations.append(("uses", action))
        if "env" in step:
            reasons.append(WorkflowIssue(name, "action_environment_not_selected"))
        elif not _action_valid(action, step.get("with")):
            reasons.append(WorkflowIssue(name, "action_or_inputs_not_selected"))
    elif isinstance(command, str) and action is None:
        operations.append(("run", command))
        if step.get("env") is not None or "with" in step:
            reasons.append(WorkflowIssue(name, "command_environment_not_selected"))
    else:
        reasons.append(WorkflowIssue(name, "step_operation_ambiguous"))
    return reasons


def _operation_issues(
    name: str,
    operations: list[tuple[str, str]],
) -> list[WorkflowIssue]:
    """Compare the ordered operations and required checks for the workflow."""
    reasons: list[WorkflowIssue] = []
    actions = {value for kind, value in operations if kind == "uses"}
    runs = {value for kind, value in operations if kind == "run"}
    if operations != APPROVED_OPERATIONS[Path(name).name]:
        reasons.append(WorkflowIssue(name, "operation_sequence_not_selected"))
    required = {
        "pre-commit.yml": {"make hook-check", "make native-tools"},
        "docs.yml": {"make native-tools", "make links", "make accessibility"},
        "security-audit.yml": {"make source-audit", "make native-tools"},
        "sbom.yml": {"make sbom", "make native-tools"},
        "codeql.yml": set(),
        "dependency-review.yml": set(),
    }[Path(name).name]
    if CHECKOUT not in actions or not required.issubset(runs):
        reasons.append(WorkflowIssue(name, "required_surface_omitted"))
    if Path(name).name == "codeql.yml" and (
        CODEQL_INIT not in actions or CODEQL_ANALYZE not in actions
    ):
        reasons.append(WorkflowIssue(name, "codeql_analysis_omitted"))
    return reasons


def check_job_policy(name: str, job: object) -> list[WorkflowIssue]:
    """Inspect one complete job against its selected role and bounded operations.

    Parameters
    ----------
    name : str
        Trusted repository-relative required workflow name.
    job : object
        Received YAML job object of one of the seven workflows other than the
        correctness workflow, whose jobs have their exact contract.

    Returns
    -------
    list of WorkflowIssue
        Every observed job/step/source-policy violation.
    """
    if name not in {
        # The correctness workflow has a separate job contract.
        ".github/workflows/" + filename
        for filename in ROLES
        if filename != "ci.yml"
    }:
        return [WorkflowIssue("workflow_policy", "workflow_name_not_selected")]
    if not isinstance(job, dict):
        return [WorkflowIssue(name, "job_not_object")]
    if ROLES[Path(name).name] == "publication":
        return _publication_job_issues(name, job)
    reasons = _job_scope_issues(name, job)
    reasons.extend(_execution_issues(name, job))
    steps = job.get("steps")
    if not isinstance(steps, list) or not steps or len(steps) > 20:
        return [*reasons, WorkflowIssue(name, "steps_not_selected")]
    operations: list[tuple[str, str]] = []
    for step in steps:
        if not isinstance(step, dict):
            reasons.append(WorkflowIssue(name, "step_not_object"))
            continue
        reasons.extend(_step_issues(name, step, operations))
    reasons.extend(_operation_issues(name, operations))
    if "if" in job:
        reasons.append(WorkflowIssue(name, "required_job_can_skip"))
    return reasons
