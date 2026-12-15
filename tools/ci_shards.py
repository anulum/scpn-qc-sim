# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — duration-balanced CI test shards
"""Plan, verify and record the duration-balanced test shards of the CI coverage lane.

Every test module under ``tests/`` runs in exactly one shard. Recorded durations only
order the assignment; they never add, drop or select a module.

- ``plan`` reads the timing record restored from the last successful main run. A
  module without a record weighs the median of the recorded modules; a recorded module
  that no longer exists is ignored. Modules go longest first to the least-loaded shard.
  Without a record the plan is a deterministic round robin over the sorted modules
  (the cold plan). Malformed or non-finite timing data refuses before any test starts.
- ``verify`` proves the plan covers the current modules, each in exactly one nonempty
  shard; with ``--shard`` it also requires that shard index to be planned.
- ``verify-matrix`` proves the workflow's shard matrix is exactly ``0 .. count - 1``.
- ``combine`` states full acceptance only after it verifies the evidence identity:
  the repository checks ran in the sharded scope and passed; every shard observed
  exactly its planned modules, each test once, with no failure, error or skip; no
  observation came from a module outside the shard's batch; and every shard opened its
  observations with the same normal interpreter profile (no optimisation, pytest's
  assertion rewriting), which the combined result states.
- ``record`` folds the verified observations into the per-module timing record.

The plan warns when its projected slowest shard exceeds the target duration, naming
the shard count that would fit and every module that exceeds the target on its own.
"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from preflight_checks import CHECKS
from workflow_rules import WorkflowIssue
from workflow_yaml import load_workflow_yaml

PLAN_SCHEMA = "ci_shards.plan.v1"
TIMINGS_SCHEMA = "ci_shards.timings.v1"
LANE = "coverage"
TARGET_SECONDS = 60.0
MAX_INPUT_BYTES = 4_194_304
CHECKS_SCOPE = "full_preflight_without_tests"
PHASES = {"setup", "call", "teardown"}
PROFILE_KEYS = {"python_optimize", "assert_mode", "python", "pytest", "plugins"}
NORMAL_ASSERT_MODE = "rewrite"
NEUTRAL_SELECTION: dict[str, object] = {
    "deselect": [],
    "keyword": "",
    "markexpr": "",
    "last_failed": False,
    "failed_first": False,
    "max_fail": 0,
}
LIFECYCLE = [("setup", "passed"), ("call", "passed"), ("teardown", "passed")]


class ShardRefusal(Exception):
    """Carry one controlled refusal with its located reason.

    Parameters
    ----------
    path : str
        Fixed input name the reason belongs to.
    code : str
        Authored diagnostic identifier.
    exit_code : int
        Refusal (2), unavailable input (3) or invalid invocation (4).
    """

    def __init__(self, path: str, code: str, exit_code: int = 2) -> None:
        super().__init__(path, code)
        self.path = path
        self.code = code
        self.exit_code = exit_code


@dataclass(frozen=True)
class Observation:
    """One test phase a shard observed.

    Parameters
    ----------
    nodeid : str
        Pytest node id.
    file : str
        Repository-relative file that defines the test.
    when : str
        Setup, call or teardown.
    outcome : str
        Passed, failed or skipped.
    duration : float
        Seconds the phase took.
    """

    nodeid: str
    file: str
    when: str
    outcome: str
    duration: float


def collected_modules(root: Path) -> list[str]:
    """Return the sorted repository-relative test modules pytest collects.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.

    Returns
    -------
    list of str
        Every ``tests/**/test_*.py`` file, outside caches, as a POSIX path.
    """
    base = root / "tests"
    if not base.is_dir():
        raise ShardRefusal("tests", "test_directory_unavailable", 3)
    return sorted(
        path.relative_to(root).as_posix()
        for path in base.rglob("test_*.py")
        if "__pycache__" not in path.parts and path.is_file() and not path.is_symlink()
    )


def _read_bytes(path: Path, name: str) -> bytes:
    try:
        if path.is_symlink():
            raise ShardRefusal(name, "input_link_refused")
        with path.open("rb") as stream:
            data = stream.read(MAX_INPUT_BYTES + 1)
    except OSError as error:
        raise ShardRefusal(name, "input_unavailable", 3) from error
    if len(data) > MAX_INPUT_BYTES:
        raise ShardRefusal(name, "input_limit_exceeded")
    return data


def _read_json(path: Path, name: str) -> object:
    try:
        return json.loads(_read_bytes(path, name).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ShardRefusal(name, "input_not_json") from error


def _finite_seconds(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def load_timings(path: Path) -> dict[str, float] | None:
    """Read the restored timing record, or None when the cache had none.

    Parameters
    ----------
    path : pathlib.Path
        Timing record restored from the cache.

    Returns
    -------
    dict of str to float or None
        Recorded seconds per module, or None for a cache miss.
    """
    if not path.exists() and not path.is_symlink():
        return None
    document = _read_json(path, "timings")
    if (
        not isinstance(document, dict)
        or set(document) != {"schema", "lane", "modules"}
        or document["schema"] != TIMINGS_SCHEMA
        or document["lane"] != LANE
        or not isinstance(document["modules"], dict)
        or not all(
            isinstance(name, str) and _finite_seconds(seconds)
            for name, seconds in document["modules"].items()
        )
    ):
        raise ShardRefusal("timings", "timings_malformed")
    return {name: float(seconds) for name, seconds in document["modules"].items()}


def assign(weights: dict[str, float], count: int) -> list[list[str]]:
    """Assign modules longest first to the least-loaded shard.

    Parameters
    ----------
    weights : dict of str to float
        Projected seconds per module.
    count : int
        Number of shards.

    Returns
    -------
    list of list of str
        Each shard's modules, sorted; ties go to the lower module name and shard index.
    """
    heap = [(0.0, index) for index in range(count)]
    shards: list[list[str]] = [[] for _ in range(count)]
    for name in sorted(weights, key=lambda item: (-weights[item], item)):
        load, index = heapq.heappop(heap)
        shards[index].append(name)
        heapq.heappush(heap, (load + weights[name], index))
    return [sorted(shard) for shard in shards]


def _projected(shards: list[list[str]], weights: dict[str, float]) -> list[float]:
    return [round(sum(weights[name] for name in shard), 3) for shard in shards]


def growth_warnings(weights: dict[str, float], count: int) -> list[str]:
    """Name the shard count that would fit the target and every oversized module.

    Parameters
    ----------
    weights : dict of str to float
        Projected seconds per module.
    count : int
        The planned number of shards.

    Returns
    -------
    list of str
        GitHub warning lines, empty when the slowest shard fits the target.
    """
    if max(_projected(assign(weights, count), weights)) <= TARGET_SECONDS:
        return []
    fitting = next(
        (
            n
            for n in range(count + 1, len(weights) + 1)
            if max(_projected(assign(weights, n), weights)) <= TARGET_SECONDS
        ),
        None,
    )
    lines = [
        f"::warning title=CI shards::The slowest of {count} shards exceeds {TARGET_SECONDS:g} s; "
        + (
            f"{fitting} shards would fit."
            if fitting is not None
            else "no shard count fits, because a module exceeds the target on its own."
        )
    ]
    lines += [
        f"::warning title=CI shards::{name} takes {seconds:g} s on its own."
        for name, seconds in sorted(weights.items())
        if seconds > TARGET_SECONDS
    ]
    return lines


def plan(root: Path, count: int, timings: Path, output: Path) -> dict[str, object]:
    """Write one shard plan for the current modules and verify it.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    count : int
        Number of shards.
    timings : pathlib.Path
        Timing record restored from the cache; absent for a cold plan.
    output : pathlib.Path
        New directory receiving ``plan.json`` and one ``shard-<k>.txt`` per shard.

    Returns
    -------
    dict
        The plan document, with its growth warnings.
    """
    modules = collected_modules(root)
    if not 1 <= count <= len(modules):
        raise ShardRefusal("plan", "shard_count_not_admissible", 4)
    recorded = load_timings(timings)
    if recorded is None:
        shards = [sorted(modules[index::count]) for index in range(count)]
        weights = dict.fromkeys(modules, 1.0)
        mode = "cold"
        digest = None
    else:
        known = [recorded[name] for name in modules if name in recorded]
        median = statistics.median(known) if known else 1.0
        weights = {name: recorded.get(name, median) for name in modules}
        shards = assign(weights, count)
        mode = "measured"
        digest = hashlib.sha256(_read_bytes(timings, "timings")).hexdigest()
    document: dict[str, object] = {
        "schema": PLAN_SCHEMA,
        "lane": LANE,
        "mode": mode,
        "count": count,
        "timings_sha256": digest,
        "projected_seconds": _projected(shards, weights) if mode == "measured" else None,
        "shards": shards,
        "warnings": growth_warnings(weights, count) if mode == "measured" else [],
    }
    try:
        output.mkdir(parents=True)
    except OSError as error:
        raise ShardRefusal("plan", "plan_output_unavailable", 3) from error
    (output / "plan.json").write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    for index, shard in enumerate(shards):
        (output / f"shard-{index}.txt").write_text("\n".join(shard) + "\n", encoding="utf-8")
    verify_plan(root, output)
    return document


def verify_plan(root: Path, plan_dir: Path, shard: int | None = None) -> list[list[str]]:
    """Prove the plan covers the current modules, each in exactly one nonempty shard.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    plan_dir : pathlib.Path
        Directory holding ``plan.json`` and the shard lists.
    shard : int or None
        A shard index that must be planned, when given.

    Returns
    -------
    list of list of str
        The planned shards.
    """
    document = _read_json(plan_dir / "plan.json", "plan")
    if (
        not isinstance(document, dict)
        or document.get("schema") != PLAN_SCHEMA
        or document.get("lane") != LANE
        or type(document.get("count")) is not int
        or not isinstance(document.get("shards"), list)
        or not all(
            isinstance(item, list) and item and all(isinstance(name, str) for name in item)
            for item in document["shards"]
        )
        or len(document["shards"]) != document["count"]
    ):
        raise ShardRefusal("plan", "plan_malformed")
    shards: list[list[str]] = document["shards"]
    planned = [name for item in shards for name in item]
    if len(planned) != len(set(planned)):
        raise ShardRefusal("plan", "module_planned_twice")
    if sorted(planned) != collected_modules(root):
        raise ShardRefusal("plan", "plan_does_not_cover_the_modules")
    for index, item in enumerate(shards):
        listed = _read_bytes(plan_dir / f"shard-{index}.txt", f"shard-{index}.txt")
        if listed != ("\n".join(item) + "\n").encode("utf-8"):
            raise ShardRefusal(f"shard-{index}.txt", "shard_list_differs_from_plan")
    if shard is not None and not 0 <= shard < len(shards):
        raise ShardRefusal("plan", "shard_not_planned", 4)
    return shards


def verify_matrix(root: Path, count: int) -> None:
    """Prove the workflow's shard matrix is exactly ``0 .. count - 1``.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    count : int
        The planned number of shards.
    """
    name = ".github/workflows/ci.yml"
    value = load_workflow_yaml(_read_bytes(root / name, name), name)
    if isinstance(value, WorkflowIssue):
        raise ShardRefusal(name, value.code)
    item: object = value
    for key in ("jobs", "shard", "strategy", "matrix", "shard"):
        item = item.get(key) if isinstance(item, dict) else None
    if item != list(range(count)):
        raise ShardRefusal(name, "shard_matrix_not_planned")


def _profile(line: str, name: str) -> dict[str, object]:
    try:
        row = json.loads(line)
    except ValueError as error:
        raise ShardRefusal(name, "observations_malformed") from error
    if not isinstance(row, dict) or "profile" not in row:
        raise ShardRefusal(name, "shard_profile_missing")
    profile = row["profile"]
    if (
        set(row) != {"profile"}
        or not isinstance(profile, dict)
        or set(profile) != PROFILE_KEYS
        or type(profile["python_optimize"]) is not int
        or not all(isinstance(profile[key], str) for key in ("assert_mode", "python", "pytest"))
        or not isinstance(profile["plugins"], list)
        or not all(isinstance(item, str) for item in profile["plugins"])
    ):
        raise ShardRefusal(name, "observations_malformed")
    return profile


@dataclass(frozen=True)
class ShardStream:
    """Everything one shard recorded: profile, selection, collection, phases and exit status.

    Parameters
    ----------
    profile : dict
        The interpreter profile.
    selection : dict
        The options that could narrow the run, as pytest resolved them.
    collected : list of str
        Node ids pytest collected, in order.
    rows : list of Observation
        Every phase report.
    finished : int
        The session's exit status.
    """

    profile: dict[str, object]
    selection: dict[str, object]
    collected: list[str]
    rows: list[Observation]
    finished: int


def _single(line: str, key: str, name: str) -> object:
    try:
        row = json.loads(line)
    except ValueError as error:
        raise ShardRefusal(name, "observations_malformed") from error
    if not isinstance(row, dict) or set(row) != {key}:
        raise ShardRefusal(name, "observations_malformed")
    return row[key]


def _selection(line: str, name: str) -> dict[str, object]:
    value = _single(line, "selection", name)
    if (
        not isinstance(value, dict)
        or set(value) != set(NEUTRAL_SELECTION)
        or not isinstance(value["deselect"], list)
        or not all(isinstance(item, str) for item in value["deselect"])
        or not all(isinstance(value[key], str) for key in ("keyword", "markexpr"))
        or not all(type(value[key]) is bool for key in ("last_failed", "failed_first"))
        or type(value["max_fail"]) is not int
    ):
        raise ShardRefusal(name, "observations_malformed")
    return value


def _collected(line: str, name: str) -> list[str]:
    value = _single(line, "collected", name)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ShardRefusal(name, "observations_malformed")
    return value


def _finished(line: str, name: str) -> int:
    try:
        value = _single(line, "finished", name)
    except ShardRefusal as error:
        raise ShardRefusal(name, "shard_not_finished") from error
    if type(value) is not int:
        raise ShardRefusal(name, "observations_malformed")
    return value


def _observations(path: Path, name: str) -> ShardStream:
    try:
        text = _read_bytes(path, name).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ShardRefusal(name, "observations_malformed") from error
    lines = text.splitlines()
    if not lines:
        raise ShardRefusal(name, "shard_profile_missing")
    profile = _profile(lines[0], name)
    if len(lines) < 4:
        raise ShardRefusal(name, "shard_not_finished")
    selection = _selection(lines[1], name)
    collected = _collected(lines[2], name)
    finished = _finished(lines[-1], name)
    rows: list[Observation] = []
    for line in lines[3:-1]:
        try:
            row = json.loads(line)
        except ValueError as error:
            raise ShardRefusal(name, "observations_malformed") from error
        if (
            not isinstance(row, dict)
            or set(row) != {"nodeid", "file", "when", "outcome", "duration"}
            or not isinstance(row["nodeid"], str)
            or not isinstance(row["file"], str)
            or row["when"] not in PHASES
            or row["outcome"] not in {"passed", "failed", "skipped"}
            or not _finite_seconds(row["duration"])
        ):
            raise ShardRefusal(name, "observations_malformed")
        rows.append(Observation(**row))
    return ShardStream(profile, selection, collected, rows, finished)


def _lifecycle(name: str, stream: ShardStream) -> None:
    """Require exactly one passed setup, call and teardown, in order, for every collected case."""
    if len(stream.collected) != len(set(stream.collected)):
        raise ShardRefusal(name, "duplicate_collection")
    phases: dict[str, list[tuple[str, str]]] = {}
    for row in stream.rows:
        if row.nodeid not in phases and row.nodeid not in stream.collected:
            raise ShardRefusal(name, "observation_not_collected")
        phases.setdefault(row.nodeid, []).append((row.when, row.outcome))
    for nodeid in stream.collected:
        if phases.get(nodeid) != LIFECYCLE:
            raise ShardRefusal(name, "case_lifecycle_incomplete")


def verify_shards(
    root: Path, plan_dir: Path, reports: Path, run_id: int, attempt: int
) -> tuple[list[list[str]], list[list[Observation]], dict[str, object]]:
    """Prove every shard ran exactly its planned modules and every collected case completely.

    Every shard's observations must open with an interpreter profile. A shard without
    one, a shard run optimised or without pytest's assertion rewriting, and shards
    whose profiles differ are refused. A shard must finish with exit status zero and
    run with no narrowing option; every case it collected belongs to its batch, is
    and has exactly one passed setup, call and teardown, in
    that order; and no phase is reported for a case it did not collect.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    plan_dir : pathlib.Path
        Directory holding the plan.
    reports : pathlib.Path
        Directory holding one ``shard-report-<run_id>-<attempt>-<k>`` directory per shard.
    run_id : int
        The workflow run whose reports are combined.
    attempt : int
        The run attempt whose reports are combined.

    Returns
    -------
    tuple
        The planned shards, each shard's observations and their common profile.
    """
    shards = verify_plan(root, plan_dir)
    expected = {f"shard-report-{run_id}-{attempt}-{index}" for index in range(len(shards))}
    try:
        present = {path.name for path in reports.iterdir()}
    except OSError as error:
        raise ShardRefusal("reports", "shard_reports_unavailable", 3) from error
    if present != expected:
        raise ShardRefusal("reports", "shard_report_set_not_planned")
    observed: list[list[Observation]] = []
    profiles: list[dict[str, object]] = []
    for index, batch in enumerate(shards):
        name = f"shard-report-{run_id}-{attempt}-{index}"
        stream = _observations(reports / name / "observations.jsonl", name)
        profile, rows = stream.profile, stream.rows
        if stream.finished != 0:
            raise ShardRefusal(name, "shard_not_finished")
        if stream.selection != NEUTRAL_SELECTION:
            raise ShardRefusal(name, "shard_selection_narrowed")
        if any(nodeid.split("::")[0] not in batch for nodeid in stream.collected):
            raise ShardRefusal(name, "collection_outside_batch")

        if profile["python_optimize"] != 0 or profile["assert_mode"] != NORMAL_ASSERT_MODE:
            raise ShardRefusal(name, "shard_profile_abnormal")
        if profiles and profile != profiles[0]:
            raise ShardRefusal(name, "shard_profiles_disagree")
        profiles.append(profile)
        if any(row.file not in batch for row in rows):
            raise ShardRefusal(name, "observation_outside_batch")
        if any(row.outcome == "failed" for row in rows):
            raise ShardRefusal(name, "test_failed")
        if any(row.outcome == "skipped" for row in rows):
            raise ShardRefusal(name, "test_skipped")
        calls = [row.nodeid for row in rows if row.when == "call"]
        if len(calls) != len(set(calls)):
            raise ShardRefusal(name, "duplicate_observation")
        _lifecycle(name, stream)
        if {row.file for row in rows if row.when == "call"} != set(batch):
            raise ShardRefusal(name, "planned_module_not_observed")
        observed.append(rows)
    return shards, observed, profiles[0]


def verify_checks_report(path: Path) -> None:
    """Prove the repository checks ran in the sharded scope and every one passed.

    Every check but ``tests`` must state ``pass`` with ``check_passed`` and the integer
    exit code zero; ``tests`` must state ``deferred`` with ``deferred_to_test_shards``
    and exit code zero. A result that contradicts itself is refused.

    Parameters
    ----------
    path : pathlib.Path
        The checks job's preflight report.
    """
    document = _read_json(path, "checks")
    names = [check.name for check in CHECKS]
    if (
        not isinstance(document, dict)
        or document.get("gate") != "preflight"
        or document.get("scope") != CHECKS_SCOPE
        or document.get("status") != "pass"
        or not isinstance(document.get("checks"), list)
        or [item.get("name") if isinstance(item, dict) else None for item in document["checks"]]
        != names
    ):
        raise ShardRefusal("checks", "checks_report_not_selected")
    for item in document["checks"]:
        deferred = item["name"] == "tests"
        status, code = (
            ("deferred", "deferred_to_test_shards") if deferred else ("pass", "check_passed")
        )
        exit_code = item.get("exit_code")
        if (
            item.get("status") != status
            or item.get("code") != code
            or type(exit_code) is not int
            or exit_code != 0
        ):
            raise ShardRefusal("checks", "check_not_passed")


def combine(
    root: Path, plan_dir: Path, reports: Path, checks: Path, run_id: int, attempt: int
) -> dict[str, object]:
    """Verify the checks report and every shard before full acceptance is stated.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    plan_dir : pathlib.Path
        Directory holding the plan.
    reports : pathlib.Path
        Directory holding the shard reports.
    checks : pathlib.Path
        The checks job's preflight report.
    run_id : int
        The workflow run whose reports are combined.
    attempt : int
        The run attempt whose reports are combined.

    Returns
    -------
    dict
        Counts of the verified shards, modules and test observations, and the common
        interpreter profile.
    """
    verify_checks_report(checks)
    shards, observed, profile = verify_shards(root, plan_dir, reports, run_id, attempt)
    return {
        "shards": len(shards),
        "modules": sum(len(item) for item in shards),
        "tests": sum(1 for rows in observed for row in rows if row.when == "call"),
        "profile": profile,
    }


def record(
    root: Path, plan_dir: Path, reports: Path, run_id: int, attempt: int, output: Path
) -> None:
    """Fold the verified observations into the per-module timing record.

    Parameters
    ----------
    root : pathlib.Path
        Repository checkout.
    plan_dir : pathlib.Path
        Directory holding the plan.
    reports : pathlib.Path
        Directory holding the shard reports.
    run_id : int
        The workflow run whose reports are recorded.
    attempt : int
        The run attempt whose reports are recorded.
    output : pathlib.Path
        Timing record to write for the cache.
    """
    _, observed, _ = verify_shards(root, plan_dir, reports, run_id, attempt)
    seconds: dict[str, float] = {}
    for rows in observed:
        for row in rows:
            seconds[row.file] = seconds.get(row.file, 0.0) + row.duration
    document = {
        "schema": TIMINGS_SCHEMA,
        "lane": LANE,
        "modules": {name: round(value, 3) for name, value in sorted(seconds.items())},
    }
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        raise ShardRefusal("record", "record_output_unavailable", 3) from error


class _Arguments(argparse.Namespace):
    command: str
    root: str
    count: int
    timings: str
    output: str
    plan: str
    reports: str
    checks: str
    run_id: int
    attempt: int
    shard: int | None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, exit_on_error=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "verify", "verify-matrix", "combine", "record"):
        command = commands.add_parser(name, exit_on_error=False)
        command.add_argument("--root", default=".")
        if name in {"plan", "verify-matrix"}:
            command.add_argument("--count", type=int, required=True)
        if name == "plan":
            command.add_argument("--timings", required=True)
            command.add_argument("--output", required=True)
        if name in {"verify", "combine", "record"}:
            command.add_argument("--plan", required=True)
        if name == "verify":
            command.add_argument("--shard", type=int, default=None)
        if name in {"combine", "record"}:
            command.add_argument("--reports", required=True)
            command.add_argument("--run-id", type=int, required=True)
            command.add_argument("--attempt", type=int, required=True)
        if name == "combine":
            command.add_argument("--checks", required=True)
        if name == "record":
            command.add_argument("--output", required=True)
    return parser


def _run(args: _Arguments) -> dict[str, object]:
    root = Path(args.root)
    if args.command == "plan":
        return plan(root, args.count, Path(args.timings), Path(args.output))
    if args.command == "verify":
        return {"shards": len(verify_plan(root, Path(args.plan), args.shard))}
    if args.command == "verify-matrix":
        verify_matrix(root, args.count)
        return {"shards": args.count}
    if args.command == "combine":
        return combine(
            root, Path(args.plan), Path(args.reports), Path(args.checks), args.run_id, args.attempt
        )
    record(root, Path(args.plan), Path(args.reports), args.run_id, args.attempt, Path(args.output))
    return {}


def main(argv: list[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run one shard command and write its scoped JSON report.

    Parameters
    ----------
    argv : list of str or None
        Command arguments, or the current process arguments.
    output : text stream or None
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        Zero on success, 2 for refusal, 3 for unavailable input or output and 4 for
        invalid invocation. Help is informational.
    """
    document: dict[str, object]
    try:
        args, unknown = _parser().parse_known_args(argv, namespace=_Arguments())
    except argparse.ArgumentError:
        unknown = ["invalid_arguments"]
    if unknown:
        document = {"gate": "ci_shards", "status": "invalid", "reasons": ["invalid_arguments"]}
        code = 4
    else:
        try:
            result = _run(args)
        except ShardRefusal as refusal:
            code = refusal.exit_code
            document = {
                "gate": "ci_shards",
                "command": args.command,
                "status": {2: "refused", 3: "unavailable", 4: "invalid"}[code],
                "reasons": [{"path": refusal.path, "code": refusal.code}],
            }
        else:
            code = 0
            document = {"gate": "ci_shards", "command": args.command, "status": "pass", **result}
    text = json.dumps(document, sort_keys=True, indent=2) + "\n"
    warnings = document.get("warnings")
    if isinstance(warnings, list) and warnings:
        text = "".join(str(line) + "\n" for line in warnings) + text
    destination = sys.stdout if output is None else output
    try:
        destination.write(text)
        destination.flush()
    except (OSError, ValueError):
        return max(3, code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
