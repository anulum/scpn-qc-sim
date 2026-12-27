# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — preflight orchestration
"""Run only maintained finite commands and retain their actual scoped outcomes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from check_repository_metadata import REPOSITORY_NAME
from command_runner import ChildUnavailableError, run_child
from repository_policy import (
    DIRECTORIES,
    PUBLIC_PATHS,
    InventoryIssue,
    admit_root,
    read_inventory_input,
)

PYTHON = ".venv/bin/python"


@dataclass(frozen=True)
class Check:
    """Select one maintained command without using received executable names.

    Parameters
    ----------
    name : str
        Stable check identifier.
    command : tuple of str
        Source-selected command and arguments.
    timeout : int
        Maximum direct-child lifetime in seconds.
    gate : str or None
        Exact JSON guard identifier, or None for a native exit-only command.
    """

    name: str
    command: tuple[str, ...]
    timeout: int
    gate: str | None = None


CHECKS = (
    Check(
        "repository-metadata",
        (PYTHON, "tools/check_repository_metadata.py", "--json"),
        600,
        "repository_metadata",
    ),
    Check(
        "source-provenance",
        (PYTHON, "tools/check_source_provenance.py", "--json"),
        600,
        "source_provenance",
    ),
    Check(
        "workflow-policy",
        (PYTHON, "tools/check_workflow_policy.py", "--json"),
        600,
        "workflow_policy",
    ),
    Check(
        "dependency-alignment",
        (PYTHON, "tools/check_dependency_alignment.py", "--json"),
        600,
        "dependency_alignment",
    ),
    Check(
        "native-tools", (PYTHON, "tools/bootstrap_native_tools.py", "--json"), 600, "native_tools"
    ),
    Check("shared-tools", (PYTHON, "tools/check_shared_tools.py", "--json"), 600, "shared_tools"),
    Check(
        "foundation-pins", (PYTHON, "tools/foundation_pins.py", "--check"), 600, "foundation_pins"
    ),
    Check(
        "repository-inventory",
        (PYTHON, "tools/check_repository_inventory.py", "--json"),
        600,
        "repository_inventory",
    ),
    Check("ruff", (".venv/bin/ruff", "check", "src", "tools", "tests"), 600),
    Check("format", (".venv/bin/ruff", "format", "--check", "src", "tools", "tests"), 600),
    Check("mypy", (".venv/bin/mypy", "--strict", "src", "tools", "tests"), 600),
    Check("reuse", (".venv/bin/reuse", "--no-multiprocessing", "lint"), 600),
    Check("documentation", ("/usr/bin/make", "docs"), 600),
    Check("links", ("/usr/bin/make", "links"), 600),
    Check("accessibility", ("/usr/bin/make", "accessibility"), 600),
    Check("style", ("/usr/bin/make", "style"), 600),
    Check("bandit", (".venv/bin/bandit", "-r", "src", "tools", "-q"), 600),
    Check("types-second", ("/usr/bin/make", "types-second"), 600),
    Check("import-contracts", ("/usr/bin/make", "import-contracts"), 600),
    Check("dependency-declarations", ("/usr/bin/make", "dependency-declarations"), 600),
    Check("complexity", ("/usr/bin/make", "complexity"), 600),
    Check("doctests", ("/usr/bin/make", "doctests"), 600),
    Check("semgrep", ("/usr/bin/make", "semgrep"), 600),
    Check(
        "gitleaks",
        (
            ".tool-cache/native/bin/gitleaks",
            "dir",
            ".",
            "--no-banner",
            "--redact",
            "--ignore-gitleaks-allow",
            "--gitleaks-ignore-path",
            "/dev/null",
            "--timeout",
            "30",
        ),
        600,
    ),
    Check("actionlint", (".tool-cache/native/bin/actionlint", "-color", "-shellcheck="), 600),
    Check(
        "zizmor",
        (
            ".venv/bin/zizmor",
            "--offline",
            "--no-config",
            "--no-ignores",
            "--strict-collection",
            ".github/workflows",
        ),
        600,
    ),
    Check("dependency-audits", ("/usr/bin/make", "dependency-audits"), 600),
    Check("sbom", ("/usr/bin/make", "sbom"), 600),
    Check("tests", ("/usr/bin/make", "test-ci"), 7200),
    Check("wheel-boundary", (PYTHON, "tools/wheel_boundary.py", "--json"), 600, "wheel_boundary"),
    Check("repro-build", (PYTHON, "tools/repro_build.py", "--json"), 600, "repro_build"),
    Check("guard-mutation", (PYTHON, "tools/guard_mutation.py", "--json"), 14400, "guard_mutation"),
)


AUXILIARY_CHECKS = (Check("source-spdx", (".venv/bin/reuse", "spdx"), 60),)
#: Checks that build, install or mutate outside the checkout keep the caller's temporary
#: directory, because the per-check directory lies inside the checkout's cache. The tests
#: belong here because they exercise the same tools.
OUTSIDE_CHECKOUT_CHECKS = frozenset({"tests", "wheel-boundary", "repro-build", "guard-mutation"})


def outside_temporary_directory(root: Path) -> str:
    """Return a temporary directory outside the checkout for the outside-checkout checks.

    Parameters
    ----------
    root : pathlib.Path
        The admitted checkout.

    Returns
    -------
    str
        The caller's temporary directory when it lies outside the checkout. When it lies
        inside, as a CI workflow's private cache does, the runner's own temporary directory
        (``RUNNER_TEMP``) if one is provided and lies outside the checkout too. Otherwise the
        caller's directory unchanged, so that the tools refuse it as
        ``temporary_inside_checkout`` instead of guessing.
    """
    checkout = root.resolve()
    configured = Path(tempfile.gettempdir()).resolve()
    if not configured.is_relative_to(checkout):
        return str(configured)
    runner = os.environ.get("RUNNER_TEMP")
    if runner and not Path(runner).resolve().is_relative_to(checkout):
        return runner
    return str(configured)


@dataclass(frozen=True)
class CheckResult:
    """Retain a real check outcome without printing child output or exceptions.

    Parameters
    ----------
    name : str
        Source-selected check identifier.
    status : str
        Pass, refused, unavailable, invalid or not_run.
    exit_code : int
        Controlled 0/2/3/4 meaning; not_run uses refusal.
    code : str
        Fixed reason for the actual result.
    stdout_sha256 : str or None
        Actual bounded stdout digest, when the child completed.
    """

    name: str
    status: str
    exit_code: int
    code: str
    stdout_sha256: str | None = None

    def as_dict(self) -> dict[str, object]:
        """Return a diagnostic check record, never its private log."""
        return {
            "name": self.name,
            "status": self.status,
            "exit_code": self.exit_code,
            "code": self.code,
            "stdout_sha256": self.stdout_sha256,
        }


def run_check(root: Path, name: str) -> CheckResult:
    """Execute one source-selected check with finite private child logs.

    Parameters
    ----------
    root : pathlib.Path
        Checkout containing its selected actual tooling environment.
    name : str
        Exact maintained check name; never an executable or argument selector.

    Returns
    -------
    CheckResult
        Actual direct-child outcome, or fixed configuration/unavailability
        refusal. Completed native output is bounded to one MiB per stream.

    Notes
    -----
    Logs are temporary files in the checkout's cache; no child text reaches the
    caller. The single process launcher, command_runner.run_child, waits for its
    direct child, including its timeout cleanup. Each launched tool remains responsible for its own descendants.
    This does not attest descendant cleanup or a system-wide resource ceiling.
    """
    selected = next((x for x in (*CHECKS, *AUXILIARY_CHECKS) if x.name == name), None)
    if selected is None:
        return CheckResult("invocation", "invalid", 4, "unknown_check")
    admitted = admit_root(root)
    if isinstance(admitted, InventoryIssue):
        return CheckResult(name, "invalid", 4, "invalid_root")
    root = admitted
    cache = root / ".tool-cache" / "preflight"
    if isinstance(admit_root(cache), InventoryIssue):
        return CheckResult(name, "refused", 2, "cache_link_refused")
    try:
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="check-", dir=cache) as temporary:
            directory = Path(temporary)
            environment = {
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
                "TMPDIR": str(directory),
                "XDG_CACHE_HOME": str(root / ".tool-cache"),
                "PRE_COMMIT_HOME": str(root / ".tool-cache" / "pre-commit"),
            }
            if name in OUTSIDE_CHECKOUT_CHECKS:
                environment["TMPDIR"] = outside_temporary_directory(root)
            command = selected.command
            working_directory = root
            if name in {"gitleaks", "source-spdx"}:
                projection = directory / REPOSITORY_NAME
                projection.mkdir()
                for relative in sorted(PUBLIC_PATHS - DIRECTORIES):
                    data = read_inventory_input(root, relative)
                    if isinstance(data, InventoryIssue):
                        return CheckResult(
                            name,
                            {2: "refused", 3: "unavailable", 4: "invalid"}[data.exit_code],
                            data.exit_code,
                            "source_projection_refused",
                        )
                    target = projection / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                command = tuple(str(projection) if x == "." else x for x in command)
                environment.pop("GITLEAKS_CONFIG", None)
                environment.pop("GITLEAKS_CONFIG_TOML", None)
                if name == "source-spdx":
                    command = (
                        str(root / command[0]),
                        "--no-multiprocessing",
                        "--root",
                        str(projection),
                        *command[1:],
                    )
                    working_directory = projection
            with (
                (directory / "stdout").open("w+b") as stdout,
                (directory / "stderr").open("w+b") as stderr,
            ):
                returncode, _ = run_child(
                    command,
                    cwd=working_directory,
                    environment=environment,
                    stdout=stdout,
                    stderr=stderr,
                    timeout=selected.timeout,
                )
                stdout.seek(0)
                raw = stdout.read(1_048_577)
                stderr.seek(0, 2)
                if len(raw) > 1_048_576 or stderr.tell() > 1_048_576:
                    return CheckResult(name, "refused", 2, "child_output_limit")
                if name == "source-spdx" and returncode == 0:
                    destination = root / ".tool-cache/reports/source.spdx"
                    if isinstance(admit_root(destination), InventoryIssue):
                        return CheckResult(name, "refused", 2, "source_output_link_refused")
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(raw)
    except (OSError, ChildUnavailableError):
        return CheckResult(name, "unavailable", 3, "required_check_unavailable")
    digest = hashlib.sha256(raw).hexdigest()
    exit_code = 0 if returncode == 0 else 2
    if selected.gate is not None:
        try:
            document: object = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            return CheckResult(name, "refused", 2, "invalid_child_report", digest)
        if (
            not isinstance(document, dict)
            or document.get("gate") != selected.gate
            or document.get("status")
            != {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}.get(returncode)
            or not isinstance(document.get("reasons"), list)
            or bool(document["reasons"]) != (returncode != 0)
        ):
            return CheckResult(name, "refused", 2, "invalid_child_report", digest)
        exit_code = returncode
    return CheckResult(
        name,
        {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}[exit_code],
        exit_code,
        "check_passed" if exit_code == 0 else "check_failed",
        digest,
    )


class _Arguments(argparse.Namespace):
    root: str
    check: str
    json: bool


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run one named infrastructure check without clearing the full preflight.

    Parameters
    ----------
    argv : list of str or None
        Explicit command arguments or the current process arguments.
    output : text stream or None
        Destination for the scoped report; standard output by default.

    Returns
    -------
    int
        The named check's controlled 0/2/3/4 result. No omitted check is qualified.
    """
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    parser.add_argument("--root", default=".")
    parser.add_argument("--check", default="")
    parser.add_argument("--json", action="store_true")
    try:
        args, unknown = parser.parse_known_args(argv, namespace=_Arguments())
    except argparse.ArgumentError:
        result = CheckResult("invocation", "invalid", 4, "invalid_arguments")
    else:
        result = (
            CheckResult("invocation", "invalid", 4, "unknown_arguments")
            if unknown
            else run_check(Path(args.root), args.check)
        )
    document = {
        "gate": "preflight_check",
        "scope": "single_named_infrastructure_check",
        **result.as_dict(),
    }
    try:
        destination = sys.stdout if output is None else output
        destination.write(json.dumps(document, sort_keys=True, indent=2) + "\n")
        destination.flush()
    except (OSError, ValueError):
        return max(3, result.exit_code)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
