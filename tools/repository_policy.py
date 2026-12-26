# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — repository inventory
"""Define the bounded initial repository cohort and safe inventory diagnostics."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

REQUIRED_PATHS = frozenset(
    (
        ".editorconfig",
        ".gitattributes",
        ".github/CODEOWNERS",
        ".github/FUNDING.yml",
        ".github/ISSUE_TEMPLATE/bug_report.yml",
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/ISSUE_TEMPLATE/feature_request.yml",
        ".github/dependabot.yml",
        ".github/pull_request_template.md",
        ".github/workflows/ci.yml",
        ".github/workflows/codeql.yml",
        ".github/workflows/docs.yml",
        ".github/workflows/pre-commit.yml",
        ".github/workflows/sbom.yml",
        ".github/workflows/scorecard.yml",
        ".github/workflows/security-audit.yml",
        ".gitignore",
        ".pre-commit-config.yaml",
        ".zenodo.json",
        "ARCHITECTURE.md",
        "CHANGELOG.md",
        "CITATION.cff",
        "CODE_OF_CONDUCT.md",
        "CONTRIBUTING.md",
        "CONTRIBUTORS.md",
        "GOVERNANCE.md",
        "LICENSE",
        "LICENSES",
        "Makefile",
        "NOTICE.md",
        "README.md",
        "REUSE.toml",
        "ROADMAP.md",
        "SECURITY.md",
        "SUPPORT.md",
        "VALIDATION.md",
        "docs/ARCHITECTURE.md",
        "docs/THREAT_MODEL.md",
        "docs/adr/0001-repository-boundary.md",
        "pyproject.toml",
        "requirements-dev.txt",
        "tests",
        "tools/preflight.py",
        "repository-domain.json",
        "schemas/repository-domain.schema.json",
        "capability-inventory.json",
        "mkdocs.yml",
        "tools/check_repository_metadata.py",
        "tools/check_source_provenance.py",
        "tools/check_workflow_policy.py",
        "tools/check_dependency_alignment.py",
        "tools/check_documentation.py",
        "tools/check_repository_inventory.py",
        "docs/assets/anulum_logo.png",
        "docs/assets/anulum_logo_company.jpg",
        "docs/assets/brand/PROTOSCIENCE.svg",
        "docs/assets/brand/PROTOSCIENCE_transparent.png",
        "docs/assets/brand/SCPN-QCS_emblem_color.svg",
        "docs/assets/brand/SCPN-QCS_emblem_color_2048.png",
        "docs/assets/brand/SCPN-QCS_emblem_white.svg",
        "docs/assets/brand/SCPN-QCS_emblem_white_2048.png",
        "docs/assets/brand/SCPN-QCS_logo_color.svg",
        "docs/assets/brand/SCPN-QCS_logo_color_2048.png",
        "docs/assets/brand/SCPN-QCS_logo_white.svg",
        "docs/assets/brand/SCPN-QCS_logo_white_2048.png",
        "docs/assets/brand/anulum_aaa.svg",
        "docs/assets/brand/anulum_aaa_transparent.png",
        "docs/assets/fortis_studio_logo.jpg",
        "docs/assets/scpn_qc_sim_header.png",
        "docs/assets/protoscience_logo.png",
        "repository-domain.json.license",
        "schemas/repository-domain.schema.json.license",
        "capability-inventory.json.license",
        ".zenodo.json.license",
        "requirements-dev.in",
        "dependency-provenance.json",
        "dependency-provenance.json.license",
        "docs/index.md",
        "docs/validation-tooling.md",
        "tests/test_repository_metadata.py",
        "tests/test_source_provenance.py",
        "tests/test_workflow_policy.py",
        "tests/test_dependency_alignment.py",
        "tests/test_documentation.py",
        "tests/test_repository_inventory.py",
        "tests/test_preflight.py",
        "tools/capability_grounding.py",
        "tools/wheel_boundary.py",
        "tools/repro_build.py",
        "tools/release_check.py",
        "tools/guard_mutation.py",
        "tools/guard_mutation_equivalents.json",
        "tools/guard_mutation_equivalents.json.license",
        "tests/test_capability_grounding.py",
        "tests/test_wheel_boundary.py",
        "tests/test_repro_build.py",
        "tests/test_release_check.py",
        "tests/test_guard_mutation.py",
        "docs/api/command.md",
        "docs/api/thermal-line.md",
        "docs/thermal-line.md",
        "schemas/scpn_qc_sim.passive_line_prediction.v1.schema.json",
        "schemas/scpn_qc_sim.passive_line_prediction.v1.schema.json.license",
        "src/scpn_qc_sim/__init__.py",
        "src/scpn_qc_sim/command.py",
        "src/scpn_qc_sim/py.typed",
        "src/scpn_qc_sim/schemas/passive_line_prediction.v1.schema.json",
        "src/scpn_qc_sim/schemas/passive_line_prediction.v1.schema.json.license",
        "src/scpn_qc_sim/thermal_line.py",
        "tests/test_command.py",
        "tests/test_thermal_line.py",
        "tools/guard_mutation_expectations.json",
        "tools/guard_mutation_expectations.json.license",
        "tools/wheel_boundary_cases.json",
        "tools/wheel_boundary_cases.json.license",
    )
)
PUBLIC_PATHS = REQUIRED_PATHS | frozenset(
    (
        "LICENSES/AGPL-3.0-or-later.txt",
        "LICENSES/LicenseRef-Owner-Supplied-Emblem.txt",
        "tools/native-licences/lychee/LICENSE-MIT",
        "tools/native-licences/osv-scanner/LICENSE",
        "native-tool-provenance.json",
        "native-tool-provenance.json.license",
        "requirements-rejection.in",
        "requirements-rejection.txt",
        "tests/test_command_runner.py",
        "tests/test_documentation_html.py",
        "tests/test_documentation_policy.py",
        "tests/test_documentation_hooks.py",
        "tests/test_native_tools.py",
        "tests/test_preflight_checks.py",
        "tests/test_repository_git.py",
        "tests/test_repository_policy.py",
        "tests/test_repository_tree.py",
        "tests/test_workflow_rules.py",
        "tests/test_workflow_yaml.py",
        "tools/bootstrap_native_tools.py",
        "tools/command_runner.py",
        "tools/documentation_html.py",
        "tools/documentation_policy.py",
        "tools/documentation_hooks.py",
        "tools/preflight_checks.py",
        "tools/repository_git.py",
        "tools/repository_policy.py",
        "tools/repository_tree.py",
        "tools/workflow_rules.py",
        "tools/workflow_yaml.py",
        "tools/ci_shards.py",
        "tools/shard_observations.py",
        "tests/test_ci_shards.py",
        "tests/test_shard_observations.py",
        "codemeta.json",
        "codemeta.json.license",
        "tests/test_codemeta.py",
        "tools/check_commit_subject.py",
        "tests/test_commit_subject.py",
        ".github/workflows/dependency-review.yml",
        ".github/workflows/publish.yml",
        ".devcontainer/devcontainer.json",
        ".devcontainer/devcontainer.json.license",
        "MAINTAINERS.md",
        "SECURITY-INSIGHTS.yml",
        "tests/test_security_insights.py",
        ".yamllint.yml",
        "changelog.d/README.md",
        ".vale.ini",
        ".vale/styles/House/Promotional.yml",
        ".vale/styles/House/British.yml",
        ".semgrep.yml",
        "tests/test_semgrep.py",
        "tools/check_accessibility.py",
        "tests/test_accessibility.py",
        "docs/assets/stylesheets/accessibility.css",
        "tools/dead_code_report.py",
        "tests/test_dead_code_report.py",
        "tests/test_practice_lanes.py",
        "tools/foundation.toml",
        "tools/foundation_facts.py",
        "tools/foundation_pins.py",
        "tools/check_shared_tools.py",
        "tools/shared-tools.json",
        "tools/shared-tools.json.license",
        "tests/test_foundation_facts.py",
        "tests/test_foundation_pins.py",
        "tests/test_check_shared_tools.py",
        "tests/test_release_rules.py",
        "workflow-provenance.json",
        "workflow-provenance.json.license",
    )
)

SELECTED_CONFIGURATION = {
    ".gitignore": "48dc25a4f49fb419a9a24b15076b692c90b49d89a102ea02eb60ce48d0b22ad5",
    ".gitattributes": "e7f7bd801ba7d6a855b1f2c70161640c5c84946524963485842f4c4f8fea4ad6",
    ".github/dependabot.yml": "654e745a4300f77ff1ebed44fd6ff60e6d7b39848cb4f01010645e348bf47fc8",
}
DIRECTORIES = frozenset({"LICENSES", "tests"})
EXCLUDED = frozenset(
    {
        ".git",
        ".venv",
        ".tool-cache",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "site",
        "dist",
        "build",
        "node_modules",
        "target",
        "docs/internal",
    }
)
FORBIDDEN_NAMES = frozenset(
    {
        ".coordination",
        "04_ARCANE_SAPIENCE",
        "agentic-shared",
        "agentic_project_memory",
        "agentic_group_memory",
        "AGENTS.md",
        "CLAUDE.md",
        "CODEX.md",
        "GEMINI.md",
        "GROK.md",
        "KIMI.md",
        "CREDENTIALS.md",
        "BACKUP",
        "ARCHIVE",
    }
)
MAX_FILE_BYTES = 4_194_304
MAX_ENTRIES = 512


@dataclass(frozen=True)
class InventoryIssue:
    """Locate an inventory diagnosis without exposing received contents.

    Parameters
    ----------
    path : str
        Repository-relative input or fixed operation name.
    code : str
        Authored diagnosis.
    exit_code : int
        Refusal, unavailability or invocation/configuration failure.
    """

    path: str
    code: str
    exit_code: int = 2


@dataclass(frozen=True)
class InventoryReport:
    """Describe generation or independent complete-tree inspection.

    Parameters
    ----------
    reasons : tuple of InventoryIssue
        All fixed diagnoses, in deterministic order.
    operation : str
        Generate or verify; generation never qualifies the complete tree.
    """

    reasons: tuple[InventoryIssue, ...]
    operation: str

    @property
    def exit_code(self) -> int:
        """Return configuration, availability, refusal, then success precedence."""
        return max((x.exit_code for x in self.reasons), default=0)

    def as_dict(self) -> dict[str, object]:
        """Return only the requested repository-infrastructure result."""
        return {
            "gate": "repository_inventory",
            "scope": (
                "validated_metadata_generation"
                if self.operation == "generate"
                else "initial_repository_tree_and_index"
            ),
            "operation": self.operation,
            "status": {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}[self.exit_code],
            "reasons": [{"path": x.path, "code": x.code} for x in self.reasons],
        }


def admit_root(root: Path) -> Path | InventoryIssue:
    """Normalize a caller root and refuse invalid names or linked ancestors.

    Parameters
    ----------
    root : pathlib.Path
        Caller-selected checkout.

    Returns
    -------
    pathlib.Path or InventoryIssue
        Absolute lexical path, or a controlled diagnostic.
    """
    try:
        str(root).encode("utf-8")
        if "\0" in str(root):
            raise ValueError("invalid name")
        root = Path(os.path.abspath(root))
        if any(p.is_symlink() for p in (root, *root.parents)):
            return InventoryIssue("repository_root", "root_link_refused")
    except (UnicodeError, ValueError):
        return InventoryIssue("invocation", "invalid_root", 4)
    return root


def read_inventory_input(root: Path, name: str) -> bytes | InventoryIssue:
    """Read one fixed regular input without following a linked parent.

    Parameters
    ----------
    root : pathlib.Path
        Admitted absolute repository.
    name : str
        Maintained relative input name, never a received path selector.

    Returns
    -------
    bytes or InventoryIssue
        At most four MiB, or a fixed located diagnosis.
    """
    path = root / name
    if any(p.is_symlink() for p in (path, *path.parents)):
        return InventoryIssue(name, "input_link_refused")
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            return InventoryIssue(name, "input_not_regular")
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
    except OSError:
        return InventoryIssue(name, "input_unavailable", 3)
    if len(data) > MAX_FILE_BYTES:
        return InventoryIssue(name, "input_limit_exceeded")
    return data


def inspect_repository_configuration(root: Path) -> tuple[InventoryIssue, ...]:
    """Verify selected initial ignore, file-attribute and update-policy bytes.

    Parameters
    ----------
    root : pathlib.Path
        Caller-selected checkout; no received configuration chooses policy.

    Returns
    -------
    tuple of InventoryIssue
        Every unavailable or unselected configuration input. Exact ignore-byte
        selection complements native probes, which alone cannot establish the
        ignore result for every possible private filename.
    """
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return (admitted,)
    reasons: list[InventoryIssue] = []
    for name, digest in SELECTED_CONFIGURATION.items():
        raw = read_inventory_input(admitted, name)
        if isinstance(raw, InventoryIssue):
            reasons.append(raw)
        elif hashlib.sha256(raw).hexdigest() != digest:
            reasons.append(InventoryIssue(name, "configuration_not_selected"))
    return tuple(reasons)
