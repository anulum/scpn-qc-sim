# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — real complete workflow input boundary
"""Exercise the public workflow policy against actual repository inputs and CLI."""

from __future__ import annotations

import copy
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from check_repository_metadata import LIFECYCLE, REPOSITORY_NAME, SCOPE
from check_workflow_policy import main, validate_workflow_policy
from workflow_rules import RELEASE_ID_CHECK, RELEASE_WHEEL_CHECK

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools/check_workflow_policy.py"


@pytest.fixture
def candidate(tmp_path: Path) -> Path:
    """Copy the actual maintained source cohort without private data or native environments."""
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=300,
    )
    for raw in result.stdout.split(b"\0"):
        if raw:
            name = raw.decode()
            target = tmp_path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
    return tmp_path


def _api(root: Path, expected: int) -> list[object]:
    report = validate_workflow_policy(root)
    assert report.exit_code == expected, report.as_dict()
    document = report.as_dict()
    assert document["gate"] == "workflow_policy"
    assert document["scope"] == SCOPE
    assert document["status"] == {0: "pass", 2: "refused", 3: "unavailable"}[expected]
    assert str(root) not in json.dumps(document)
    assert "executed" not in document and "qualified" not in document
    reasons = document["reasons"]
    assert isinstance(reasons, list)
    return reasons


def _invoke(root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(SOURCE),
            "--root",
            str(root),
            *arguments,
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def test_real_workflow_definitions_and_native_cli_are_stable_and_read_only(candidate: Path) -> None:
    """Accept all real input files without implying native-tool, Make or hosted execution."""
    inputs = [
        candidate / "workflow-provenance.json",
        *sorted((candidate / ".github/workflows").glob("*.yml")),
    ]
    before = {p: p.read_bytes() for p in inputs}
    assert _api(candidate, 0) == []
    first = _invoke(candidate, "--json")
    second = _invoke(candidate, "--json")
    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout
    assert json.loads(first.stdout)["reasons"] == []
    assert {p: p.read_bytes() for p in inputs} == before


@pytest.mark.parametrize(
    "name",
    ["workflow-provenance.json", ".github/workflows/ci.yml", ".github/workflows/codeql.yml"],
)
def test_each_required_source_input_is_not_optional(candidate: Path, name: str) -> None:
    """Locate unavailable actual files without treating an incomplete source population as pass."""
    (candidate / name).unlink()
    assert {"path": name, "code": "required_input_unavailable"} in _api(candidate, 3)


@pytest.mark.parametrize("name", ["workflow-provenance.json", ".github/workflows/ci.yml"])
def test_input_byte_limits_and_source_links_refuse(candidate: Path, name: str) -> None:
    """Apply finite reads and ordinary source-alias refusal at the public file boundary."""
    path = candidate / name
    original = path.read_bytes()
    path.write_bytes(b" " * 262_145)
    assert {"path": name, "code": "input_limit_exceeded"} in _api(candidate, 2)
    path.unlink()
    target = candidate / ".tool-cache/selected-input"
    target.parent.mkdir()
    target.write_bytes(original)
    path.symlink_to(target)
    assert {"path": name, "code": "workflow_link_refused"} in _api(candidate, 2)


def test_received_provenance_cannot_select_its_own_action_policy(candidate: Path) -> None:
    """Refuse a changed declaration independently of the supplied workflows."""
    path = candidate / "workflow-provenance.json"
    document = json.loads(path.read_text())
    document["source_actions"] = []
    path.write_text(json.dumps(document))
    assert {"path": "workflow-provenance.json", "code": "source_receipt_not_selected"} in _api(
        candidate, 2
    )


@pytest.mark.parametrize("data", [b"", b"[]", b"jobs: [", b"\xff", b"on: {}\non: {}"])
def test_malformed_or_nonobject_workflow_source_refuses(candidate: Path, data: bytes) -> None:
    """Preserve actual YAML parse and workflow-shape refusals."""
    (candidate / ".github/workflows/ci.yml").write_bytes(data)
    assert _api(candidate, 2)


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("on", {"push": {"paths": ["src/**"]}}, "required_trigger_surface_filtered"),
        ("on", {"pull_request_target": {}}, "required_trigger_surface_filtered"),
        ("permissions", {"contents": "write"}, "permissions_not_read_only"),
        ("concurrency", None, "concurrency_not_selected"),
        ("defaults", {"run": {"shell": "sh"}}, "shell_defaults_not_selected"),
        ("env", {"UV_LINK_MODE": "copy"}, "tooling_environment_not_selected"),
        ("jobs", [], "jobs_not_object"),
        ("unknown", True, "workflow_fields_not_selected"),
    ],
)
def test_real_workflow_top_level_policy_mutations_are_independently_refused(
    candidate: Path,
    field: str,
    value: object,
    code: str,
) -> None:
    """Keep run-always triggers, read-only authority and the selected toolchain environment."""
    path = candidate / ".github/workflows/ci.yml"
    document = yaml.safe_load(path.read_text())
    document[field] = value
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    assert {"path": ".github/workflows/ci.yml", "code": code} in _api(candidate, 2)


def test_unknown_workflows_and_jobs_cannot_silently_escape_classification(candidate: Path) -> None:
    """Refuse actual extra source files and job populations without echoing their values."""
    path = candidate / ".github/workflows/ci.yml"
    document = yaml.safe_load(path.read_text())
    document["jobs"]["unclassified"] = copy.deepcopy(document["jobs"]["validation"])
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    assert {"path": ".github/workflows/ci.yml", "code": "job_set_not_classified"} in _api(
        candidate, 2
    )
    extra = candidate / ".github/workflows/extra.yaml"
    extra.write_bytes(path.read_bytes())
    assert {"path": ".github/workflows", "code": "workflow_set_not_classified"} in _api(
        candidate, 2
    )


def test_secret_context_is_semantic_and_not_a_comment_substring(candidate: Path) -> None:
    """Inspect actual parsed expressions while allowing an ordinary explanatory comment."""
    path = candidate / ".github/workflows/docs.yml"
    path.write_text(path.read_text() + "\n# No secrets.VALUE dependency is used.\n")
    assert _api(candidate, 0) == []
    document = yaml.safe_load(path.read_text())
    document["name"] = "$" + "{{ secrets.PRIVATE_VALUE }}"
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    assert {
        "path": ".github/workflows/docs.yml",
        "code": "secret_dependent_workflow_refused",
    } in _api(candidate, 2)


def test_unavailable_root_keeps_workflow_and_analysis_availability_visible(tmp_path: Path) -> None:
    """Do not promote an empty inaccessible source tree to successful static analysis."""
    reasons = _api(tmp_path / "absent", 3)
    assert {"path": ".github/workflows", "code": "workflow_directory_unavailable"} in reasons
    assert {"path": "source_tree", "code": "analysis_source_unavailable"} in reasons


def test_codeql_scope_enrols_actual_new_languages_and_python_locations(candidate: Path) -> None:
    """Detect newly committed analysis surfaces instead of trusting an unchanged declared matrix."""
    root_python = candidate / "application.py"
    root_python.write_bytes((candidate / "tools/check_repository_metadata.py").read_bytes())
    assert {"path": "source_tree", "code": "python_analysis_scope_omitted"} in _api(candidate, 2)
    root_python.unlink()
    native = candidate / "src/counterpart.rs"
    native.parent.mkdir(exist_ok=True)
    native.write_text("new analysis surface")
    assert {"path": "source_tree", "code": "analysis_language_not_selected"} in _api(candidate, 2)


def test_actual_caches_and_private_sources_do_not_enter_the_analysis_scope(candidate: Path) -> None:
    """Use the same declared finite source exclusions without claiming publication inspection."""
    for relative in [
        ".tool-cache/environment/module.py",
        "docs/internal/review.py",
        "tools/__pycache__/ignored.py",
    ]:
        path = candidate / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("outside this declared source cohort")
    assert _api(candidate, 0) == []


def test_cli_human_help_invocation_and_real_report_streams(candidate: Path, tmp_path: Path) -> None:
    """Exercise the native CLI and actual report-output failure semantics."""
    result = _invoke(candidate)
    assert result.returncode == 0 and result.stdout == "workflow_policy: pass\n"
    for arguments in [("--root",), ("--unknown",)]:
        invalid = _invoke(candidate, "--json", *arguments)
        assert invalid.returncode == 4
        assert json.loads(invalid.stdout)["status"] == "invalid"
    help_result = _invoke(candidate, "--help")
    assert help_result.returncode == 0 and "Repository root" in help_result.stdout
    output = io.StringIO()
    assert main(["--root", str(candidate), "--json"], output=output) == 0
    assert json.loads(output.getvalue())["reasons"] == []
    output.close()
    assert main(["--root", str(candidate)], output=output) == 3
    destination = tmp_path / "report.txt"
    destination.write_text("preserved")
    with destination.open("r") as readonly:
        assert main(["--root", str(candidate)], output=readonly) == 3
        assert main(["--unknown"], output=readonly) == 4
    assert destination.read_text() == "preserved"


@pytest.mark.parametrize("value", ["bad\0root", "\ud800"])
def test_invalid_root_name_is_reported_by_api_and_cli(value: str) -> None:
    """Refuse unsupported root names through the actual API and command dispatcher."""
    report = validate_workflow_policy(Path(value))
    assert report.exit_code == 4
    assert report.as_dict()["reasons"] == [{"path": "invocation", "code": "invalid_root"}]
    output = io.StringIO()
    assert main(["--root", value, "--json"], output=output) == 4
    assert json.loads(output.getvalue())["status"] == "invalid"


def test_codeql_download_states_every_fact_of_its_receipt() -> None:
    """Bind the CodeQL download to the version, the digest and the byte count of its receipt."""
    receipt = json.loads((ROOT / "workflow-provenance.json").read_text(encoding="utf-8"))
    bundle = receipt["codeql_bundle"]
    workflow = yaml.safe_load((ROOT / ".github/workflows/codeql.yml").read_text(encoding="utf-8"))
    commands = [step.get("run", "") for job in workflow["jobs"].values() for step in job["steps"]]
    (download,) = [command for command in commands if "codeql-bundle" in command]
    digest = bundle["github_release_digest"].removeprefix("sha256:")
    assert f"/codeql-bundle-v{bundle['version']}/{bundle['archive']}\n" in download
    assert f"\n{digest}  .tool-cache/codeql/bundle.tar.gz\n" in download
    assert download.rstrip().endswith(f" -eq {bundle['bytes']}")


def test_every_pinned_download_repeats_after_a_passing_fault() -> None:
    """Require the bounded repetition, and the refusal of an error page, in each download."""
    sources = [ROOT / "Makefile", *sorted((ROOT / ".github/workflows").glob("*.yml"))]
    lines = [line for source in sources for line in source.read_text(encoding="utf-8").splitlines()]
    downloads = [line for line in lines if "curl " in line]
    assert len(downloads) == 7
    for download in downloads:
        assert " --fail " in download
        assert " --retry 8 --retry-all-errors --retry-max-time 240 --max-time " in download


def test_selected_workflow_receipt_states_the_repository_lifecycle() -> None:
    """Bind the selected workflow receipt to the descriptor's repository and lifecycle."""
    receipt = json.loads((ROOT / "workflow-provenance.json").read_text(encoding="utf-8"))
    assert receipt["repository_name"] == REPOSITORY_NAME
    assert receipt["lifecycle"] == LIFECYCLE


def _publication_workflow(candidate: Path) -> tuple[Path, dict[str, object]]:
    path = candidate / ".github/workflows/scorecard.yml"
    document: dict[str, object] = yaml.safe_load(path.read_text())
    return path, document


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("env", {"PYTHONDONTWRITEBYTECODE": "1"}, "publication_workflow_fields_not_selected"),
        ("defaults", {"run": {"shell": "bash"}}, "publication_workflow_fields_not_selected"),
        ("on", {"push": {}}, "publication_triggers_not_selected"),
        ("permissions", {"contents": "read"}, "workflow_permissions_not_empty"),
        ("permissions", {"id-token": "write"}, "workflow_permissions_not_empty"),
        ("jobs", {"validation": {}}, "job_set_not_classified"),
    ],
)
def test_publication_workflow_top_level_mutations_are_refused(
    candidate: Path,
    field: str,
    value: object,
    code: str,
) -> None:
    """Hold the publication workflow to no environment, no defaults, its triggers and no authority."""
    path, document = _publication_workflow(candidate)
    document[field] = value
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    assert {"path": ".github/workflows/scorecard.yml", "code": code} in _api(candidate, 2)


def test_publication_workflow_cannot_run_for_pull_requests(candidate: Path) -> None:
    """Refuse a pull-request trigger beside the selected push and schedule triggers."""
    path, document = _publication_workflow(candidate)
    triggers = document["on"]
    assert isinstance(triggers, dict)
    triggers["pull_request"] = {}
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    reasons = _api(candidate, 2)
    assert {
        "path": ".github/workflows/scorecard.yml",
        "code": "publication_triggers_not_selected",
    } in reasons


@pytest.mark.parametrize(
    "triggers", [{"push": {}, "pull_request": {}}, {"pull_request_target": {}}]
)
def test_dependency_review_runs_only_on_pull_requests(candidate: Path, triggers: object) -> None:
    """Refuse a review that also runs on push or on the privileged pull_request_target event."""
    assert _api(candidate, 0) == []
    path = candidate / ".github/workflows/dependency-review.yml"
    text = path.read_text(encoding="utf-8")
    replaced = text.replace("'on':\n  pull_request: {}\n", "'on': " + json.dumps(triggers) + "\n")
    assert replaced != text
    path.unlink()
    path.write_text(replaced, encoding="utf-8")
    assert {
        "path": ".github/workflows/dependency-review.yml",
        "code": "required_trigger_surface_filtered",
    } in _api(candidate, 2)


RELEASE = ".github/workflows/publish.yml"


def _release_workflow(candidate: Path) -> tuple[Path, dict[str, object]]:
    path = candidate / RELEASE
    document: dict[str, object] = yaml.safe_load(path.read_text())
    return path, document


def test_a_distribution_requires_the_release_workflow(candidate: Path) -> None:
    """Refuse a repository that defines a distribution but has no release workflow."""
    (candidate / RELEASE).unlink()
    reasons = _api(candidate, 3)
    assert {"path": ".github/workflows", "code": "workflow_set_not_classified"} in reasons
    assert {"path": RELEASE, "code": "required_input_unavailable"} in reasons


@pytest.mark.parametrize(
    "pyproject",
    [None, "[tool.other]\nname = 'none'\n", "[project\n"],
    ids=["absent", "no_project", "malformed"],
)
def test_a_release_workflow_without_a_distribution_is_unclassified(
    candidate: Path, pyproject: str | None
) -> None:
    """Refuse a release workflow where no distribution is defined; accept its absence there."""
    target = candidate / "pyproject.toml"
    if pyproject is None:
        target.unlink()
    else:
        target.write_text(pyproject)
    reasons = _api(candidate, 2)
    assert {"path": ".github/workflows", "code": "workflow_set_not_classified"} in reasons
    (candidate / RELEASE).unlink()
    assert {"path": ".github/workflows", "code": "workflow_set_not_classified"} not in [
        reason for reason in _api(candidate, validate_workflow_policy(candidate).exit_code)
    ]


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("concurrency", {"group": "release"}, "release_workflow_fields_not_selected"),
        ("on", {"push": {"branches": ["main"]}}, "release_triggers_not_selected"),
        (
            "on",
            {"push": {"tags": ["v*"]}, "workflow_dispatch": {}},
            "release_triggers_not_selected",
        ),
        ("permissions", {"contents": "read"}, "workflow_permissions_not_empty"),
        ("env", {"PYTHONDONTWRITEBYTECODE": "1"}, "tooling_environment_not_selected"),
        ("defaults", {"run": {"shell": "sh"}}, "tooling_environment_not_selected"),
        ("jobs", {"build": {}}, "job_set_not_classified"),
        ("jobs", [], "job_set_not_classified"),
    ],
)
def test_release_workflow_top_level_mutations_are_refused(
    candidate: Path, field: str, value: object, code: str
) -> None:
    """Hold the release workflow to its fields, tag trigger, empty authority and environment."""
    path, document = _release_workflow(candidate)
    document[field] = value
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    assert {"path": RELEASE, "code": code} in _api(candidate, 2)


@pytest.mark.parametrize(
    ("job", "field", "value", "code"),
    [
        ("publish", "environment", "staging", "publish_job_contract_changed"),
        (
            "publish",
            "permissions",
            {"contents": "write", "id-token": "write"},
            "publish_job_contract_changed",
        ),
        (
            "build",
            "permissions",
            {"contents": "read", "id-token": "write"},
            "build_job_contract_changed",
        ),
        ("build", "timeout-minutes", 120, "build_job_contract_changed"),
    ],
)
def test_release_job_mutations_are_refused(
    candidate: Path, job: str, field: str, value: object, code: str
) -> None:
    """Refuse any change to either release job, above all to who may publish and with what authority."""
    path, document = _release_workflow(candidate)
    jobs = document["jobs"]
    assert isinstance(jobs, dict)
    jobs[job][field] = value
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    assert {"path": RELEASE, "code": code} in _api(candidate, 2)


def test_a_release_workflow_that_reads_a_secret_is_refused(candidate: Path) -> None:
    """Refuse a password beside trusted publishing, however the job contract is judged."""
    path, document = _release_workflow(candidate)
    jobs = document["jobs"]
    assert isinstance(jobs, dict)
    jobs["publish"]["steps"][-1]["with"]["password"] = "$" + "{{ secrets.PYPI_TOKEN }}"
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    reasons = _api(candidate, 2)
    assert {"path": RELEASE, "code": "secret_dependent_workflow_refused"} in reasons
    assert {"path": RELEASE, "code": "publish_job_contract_changed"} in reasons


@pytest.mark.parametrize(
    ("data", "code"), [(b"- one\n- two\n", "workflow_not_object"), (b"a: [", None)]
)
def test_a_malformed_release_workflow_is_refused(
    candidate: Path, data: bytes, code: str | None
) -> None:
    """Refuse a release workflow that is not one YAML object."""
    (candidate / RELEASE).write_bytes(data)
    reasons = _api(candidate, 2)
    paths = [reason for reason in reasons if isinstance(reason, dict) and reason["path"] == RELEASE]
    assert paths and (code is None or {"path": RELEASE, "code": code} in paths)


def _bash(script: str, cwd: Path, environment: dict[str, str] | None = None) -> int:
    """Run one release-job command as the runner does, with bash, and return its status."""
    return subprocess.run(
        ["/usr/bin/bash", "-e", "-o", "pipefail", "-c", script],
        cwd=cwd,
        env={"PATH": "/usr/bin:/bin", **(environment or {})},
        capture_output=True,
        check=False,
        timeout=300,
    ).returncode


@pytest.mark.parametrize(
    ("value", "admitted"),
    [
        ("1", True),
        ("4521873360", True),
        ("", False),
        ("0", False),
        ("01", False),
        ("-1", False),
        ("1,2", False),
        ("1 2", False),
        ("1\n2", False),
        ("12a", False),
        ("\u0661", False),
    ],
    ids=[
        "one",
        "large",
        "empty",
        "zero",
        "leading_zero",
        "negative",
        "list",
        "spaced",
        "lines",
        "suffix",
        "arabic_digit",
    ],
)
def test_the_publishing_job_admits_exactly_one_upload_id(
    tmp_path: Path, value: str, admitted: bool
) -> None:
    """Admit one positive decimal artefact ID before download; the downloader would list or merge others."""
    assert (_bash(RELEASE_ID_CHECK, tmp_path, {"DIST_ID": value}) == 0) is admitted


def _wheel(directory: Path, name: str = "demo-1.0.0-py3-none-any.whl") -> Path:
    directory.mkdir(exist_ok=True)
    path = directory / name
    path.write_bytes(b"wheel")
    return path


@pytest.mark.parametrize(
    "layout",
    ["empty", "two_wheels", "wheel_and_hidden", "source_archive", "directory", "link", "nested"],
)
def test_the_publishing_job_admits_exactly_one_regular_wheel(tmp_path: Path, layout: str) -> None:
    """Refuse anything but one regular wheel file in dist/: no second, hidden, linked or nested entry."""
    dist = tmp_path / "dist"
    assert _bash(RELEASE_WHEEL_CHECK, tmp_path) != 0
    _wheel(dist)
    assert _bash(RELEASE_WHEEL_CHECK, tmp_path) == 0
    shutil.rmtree(dist)
    dist.mkdir()
    if layout == "two_wheels":
        _wheel(dist)
        _wheel(dist, "demo-1.0.1-py3-none-any.whl")
    elif layout == "wheel_and_hidden":
        _wheel(dist)
        (dist / ".extra").write_bytes(b"x")
    elif layout == "source_archive":
        (dist / "demo-1.0.0.tar.gz").write_bytes(b"sdist")
    elif layout == "directory":
        (dist / "demo-1.0.0-py3-none-any.whl").mkdir()
    elif layout == "link":
        target = _wheel(tmp_path / "elsewhere")
        (dist / target.name).symlink_to(target)
    elif layout == "nested":
        _wheel(dist / "inner")
    assert _bash(RELEASE_WHEEL_CHECK, tmp_path) != 0
