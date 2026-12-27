# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — duration-balanced CI test shards
"""Plan, run, combine and record real shards of a small repository with real pytest sessions."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import ci_shards
from ci_shards import (
    ShardRefusal,
    assign,
    collected_modules,
    combine,
    growth_warnings,
    load_timings,
    main,
    plan,
    record,
    verify_checks_report,
    verify_matrix,
    verify_plan,
    verify_shards,
)
from preflight import PreflightReport
from preflight_checks import CHECKS, CheckResult

pytest_plugins = ["pytester"]

ROOT = Path(__file__).resolve().parents[1]
RUN_ID = 77
MODULES = {
    "tests/test_alpha": "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n",
    "tests/test_beta": "def test_three():\n    pass\n",
    "tests/test_gamma": "def test_four():\n    pass\n",
    "tests/nested/test_delta": "def test_five():\n    pass\n",
}


def _repository(pytester: pytest.Pytester) -> Path:
    pytester.makeini("[pytest]\n")
    pytester.makepyfile(**MODULES)
    return pytester.path


def _timings(path: Path, modules: dict[str, object]) -> Path:
    path.write_text(
        json.dumps({"schema": ci_shards.TIMINGS_SCHEMA, "lane": "coverage", "modules": modules})
    )
    return path


def _checks_report(path: Path, *, failed: str | None = None) -> Path:
    results = tuple(
        CheckResult(check.name, "deferred", 0, "deferred_to_test_shards")
        if check.name == "tests"
        else CheckResult(check.name, "pass", 0, "check_passed")
        for check in CHECKS
    )
    document = PreflightReport(results, without_tests=True).as_dict()
    checks = document["checks"]
    assert isinstance(checks, list)
    for item in checks:
        if item["name"] == failed:
            item["status"] = "refused"
    path.write_text(json.dumps(document))
    return path


def _run_shards(pytester: pytest.Pytester, plan_dir: Path, reports: Path, attempt: int) -> None:
    for index, batch in enumerate(verify_plan(pytester.path, plan_dir)):
        target = reports / f"shard-report-{RUN_ID}-{attempt}-{index}" / "observations.jsonl"
        result = pytester.runpytest(
            "-p", "shard_observations", f"--shard-observations={target}", *batch
        )
        assert result.ret == 0


def test_modules_are_the_collected_test_files_outside_caches(pytester: pytest.Pytester) -> None:
    """List every test module once, sorted, without caches or other files."""
    root = _repository(pytester)
    (root / "tests/__pycache__").mkdir()
    (root / "tests/__pycache__/test_cached.py").write_text("")
    (root / "tests/helper.py").write_text("")
    assert collected_modules(root) == [
        "tests/nested/test_delta.py",
        "tests/test_alpha.py",
        "tests/test_beta.py",
        "tests/test_gamma.py",
    ]
    with pytest.raises(ShardRefusal) as missing:
        collected_modules(root / "absent")
    assert (missing.value.code, missing.value.exit_code) == ("test_directory_unavailable", 3)


def test_longest_first_assignment_balances_the_load() -> None:
    """Assign the longest module first, each to the least-loaded shard."""
    weights = {"a": 9.0, "b": 5.0, "c": 4.0, "d": 3.0, "e": 1.0}
    assert assign(weights, 2) == [["a", "d"], ["b", "c", "e"]]
    assert assign({"x": 1.0, "y": 1.0}, 2) == [["x"], ["y"]]


def test_cold_plan_is_a_deterministic_round_robin(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Without a record, split the sorted modules round robin and announce the cold plan."""
    root = _repository(pytester)
    document = plan(root, 2, tmp_path / "absent.json", tmp_path / "plan")
    assert document["mode"] == "cold" and document["timings_sha256"] is None
    assert document["shards"] == [
        ["tests/nested/test_delta.py", "tests/test_beta.py"],
        ["tests/test_alpha.py", "tests/test_gamma.py"],
    ]
    assert (
        tmp_path / "plan/shard-1.txt"
    ).read_text() == "tests/test_alpha.py\ntests/test_gamma.py\n"


def test_measured_plan_uses_the_record_and_the_median_for_new_modules(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Weigh recorded modules by the record, unknown ones by its median, and drop removed ones."""
    root = _repository(pytester)
    timings = _timings(
        tmp_path / "timings.json",
        {"tests/test_alpha.py": 30, "tests/test_beta.py": 10.0, "tests/removed.py": 99.0},
    )
    document = plan(root, 2, timings, tmp_path / "plan")
    assert document["mode"] == "measured"
    assert document["projected_seconds"] == [40.0, 40.0]
    assert document["shards"] == [
        ["tests/test_alpha.py", "tests/test_beta.py"],
        ["tests/nested/test_delta.py", "tests/test_gamma.py"],
    ]
    assert document["warnings"] == []


def test_growth_warnings_name_the_fitting_count_and_oversized_modules() -> None:
    """Warn with the count that fits, or name the module no count can divide."""
    assert growth_warnings({"a": 30.0, "b": 30.0, "c": 30.0}, 3) == []
    fitting = growth_warnings({"a": 40.0, "b": 40.0, "c": 40.0}, 1)
    assert fitting == [
        "::warning title=CI shards::The slowest of 1 shards exceeds 60 s; 3 shards would fit."
    ]
    oversized = growth_warnings({"a": 90.0, "b": 1.0}, 1)
    assert oversized[0].endswith("because a module exceeds the target on its own.")
    assert oversized[1] == "::warning title=CI shards::a takes 90 s on its own."


@pytest.mark.parametrize(
    "document",
    [
        "[]",
        '{"schema": "other", "lane": "coverage", "modules": {}}',
        '{"schema": "ci_shards.timings.v1", "lane": "other", "modules": {}}',
        '{"schema": "ci_shards.timings.v1", "lane": "coverage", "modules": []}',
        '{"schema": "ci_shards.timings.v1", "lane": "coverage", "modules": {"a": NaN}}',
        '{"schema": "ci_shards.timings.v1", "lane": "coverage", "modules": {"a": -1}}',
        '{"schema": "ci_shards.timings.v1", "lane": "coverage", "modules": {"a": true}}',
        '{"schema": "ci_shards.timings.v1", "lane": "coverage", "modules": {"a": "1"}}',
        '{"schema": "ci_shards.timings.v1", "lane": "coverage", "modules": {}, "extra": 1}',
        "not json",
    ],
)
def test_malformed_or_non_finite_timings_refuse_before_any_test(
    tmp_path: Path, document: str
) -> None:
    """Refuse a record that is not the selected schema of finite non-negative seconds."""
    path = tmp_path / "timings.json"
    path.write_text(document)
    with pytest.raises(ShardRefusal) as refused:
        load_timings(path)
    assert refused.value.code in {"timings_malformed", "input_not_json"}


def test_inputs_refuse_links_absence_and_excess(tmp_path: Path) -> None:
    """Refuse linked, unavailable and oversized inputs with located reasons."""
    target = _timings(tmp_path / "timings.json", {})
    link = tmp_path / "link.json"
    link.symlink_to(target)
    with pytest.raises(ShardRefusal) as linked:
        load_timings(link)
    assert linked.value.code == "input_link_refused"
    with pytest.raises(ShardRefusal) as absent:
        verify_plan(tmp_path, tmp_path / "absent")
    assert (absent.value.code, absent.value.exit_code) == ("input_unavailable", 3)
    target.write_bytes(b" " * (ci_shards.MAX_INPUT_BYTES + 1))
    with pytest.raises(ShardRefusal) as excess:
        load_timings(target)
    assert excess.value.code == "input_limit_exceeded"


def test_plan_refuses_an_unadmissible_count_or_an_existing_output(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Refuse zero shards, more shards than modules and an existing output directory."""
    root = _repository(pytester)
    for count in (0, 5):
        with pytest.raises(ShardRefusal) as refused:
            plan(root, count, tmp_path / "absent.json", tmp_path / "plan")
        assert refused.value.code == "shard_count_not_admissible"
    (tmp_path / "plan").mkdir()
    with pytest.raises(ShardRefusal) as existing:
        plan(root, 2, tmp_path / "absent.json", tmp_path / "plan")
    assert existing.value.code == "plan_output_unavailable"


def test_plan_verification_refuses_every_inconsistency(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Refuse a malformed plan, a twice-planned or missing module and a differing list."""
    root = _repository(pytester)
    plan_dir = tmp_path / "plan"
    plan(root, 2, tmp_path / "absent.json", plan_dir)
    original = json.loads((plan_dir / "plan.json").read_text())
    assert verify_plan(root, plan_dir, 1) == original["shards"]
    with pytest.raises(ShardRefusal) as unplanned:
        verify_plan(root, plan_dir, 2)
    assert (unplanned.value.code, unplanned.value.exit_code) == ("shard_not_planned", 4)
    variants: list[tuple[dict[str, object], str]] = [
        ({**original, "count": 3}, "plan_malformed"),
        ({**original, "shards": [[], original["shards"][1]]}, "plan_malformed"),
        ({**original, "schema": "other"}, "plan_malformed"),
        (
            {**original, "shards": [original["shards"][0], original["shards"][0]]},
            "module_planned_twice",
        ),
        (
            {**original, "shards": [original["shards"][0], ["tests/test_alpha.py"]]},
            "plan_does_not_cover_the_modules",
        ),
    ]
    for document, code in variants:
        (plan_dir / "plan.json").write_text(json.dumps(document))
        with pytest.raises(ShardRefusal) as refused:
            verify_plan(root, plan_dir)
        assert refused.value.code == code
    (plan_dir / "plan.json").write_text(json.dumps(original))
    (plan_dir / "shard-0.txt").write_text("tests/test_beta.py\n")
    with pytest.raises(ShardRefusal) as differs:
        verify_plan(root, plan_dir)
    assert differs.value.code == "shard_list_differs_from_plan"


def test_the_actual_workflow_matrix_matches_the_selected_count(tmp_path: Path) -> None:
    """Admit the real matrix and refuse another count, a missing matrix and broken YAML."""
    verify_matrix(ROOT, 4)
    with pytest.raises(ShardRefusal) as other:
        verify_matrix(ROOT, 3)
    assert other.value.code == "shard_matrix_not_planned"
    workflow = tmp_path / ".github/workflows/ci.yml"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("jobs: {}\n")
    with pytest.raises(ShardRefusal) as missing:
        verify_matrix(tmp_path, 4)
    assert missing.value.code == "shard_matrix_not_planned"
    workflow.write_text("jobs: [\n")
    with pytest.raises(ShardRefusal) as broken:
        verify_matrix(tmp_path, 4)
    assert broken.value.path == ".github/workflows/ci.yml"


def test_each_shard_builds_the_documentation_site_its_tests_read() -> None:
    """Require the shard target to build the native site, which the serial preflight builds before its tests."""
    rules = [
        line
        for line in (ROOT / "Makefile").read_text().splitlines()
        if line.startswith("test-shard:")
    ]
    assert len(rules) == 1
    assert "docs" in rules[0].split(":", 1)[1].split()


def test_real_shards_combine_and_record(pytester: pytest.Pytester, tmp_path: Path) -> None:
    """Run each planned shard as a real pytest session, then combine and record them."""
    root = _repository(pytester)
    plan_dir = tmp_path / "plan"
    reports = tmp_path / "reports"
    plan(root, 2, tmp_path / "absent.json", plan_dir)
    _run_shards(pytester, plan_dir, reports, 1)
    checks = _checks_report(tmp_path / "checks.json")
    combined = combine(root, plan_dir, reports, checks, RUN_ID, 1)
    profile = combined.pop("profile")
    assert combined == {"shards": 2, "modules": 4, "tests": 5}
    assert isinstance(profile, dict) and profile["python_optimize"] == 0
    assert profile["assert_mode"] == "rewrite" and profile["pytest"] == pytest.__version__
    output = tmp_path / "timings/coverage.json"
    record(root, plan_dir, reports, RUN_ID, 1, output)
    recorded = load_timings(output)
    assert recorded is not None and sorted(recorded) == collected_modules(root)
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a directory")
    with pytest.raises(ShardRefusal) as unavailable:
        record(root, plan_dir, reports, RUN_ID, 1, blocked / "coverage.json")
    assert unavailable.value.code == "record_output_unavailable"


def test_shard_evidence_identity_is_verified(pytester: pytest.Pytester, tmp_path: Path) -> None:
    """Refuse missing reports, other attempts, foreign, failed, skipped or duplicate observations."""
    root = _repository(pytester)
    plan_dir = tmp_path / "plan"
    reports = tmp_path / "reports"
    plan(root, 2, tmp_path / "absent.json", plan_dir)
    with pytest.raises(ShardRefusal) as unavailable:
        verify_shards(root, plan_dir, reports, RUN_ID, 1)
    assert unavailable.value.code == "shard_reports_unavailable"
    _run_shards(pytester, plan_dir, reports, 1)
    with pytest.raises(ShardRefusal) as other_attempt:
        verify_shards(root, plan_dir, reports, RUN_ID, 2)
    assert other_attempt.value.code == "shard_report_set_not_planned"
    with pytest.raises(ShardRefusal) as other_run:
        verify_shards(root, plan_dir, reports, RUN_ID + 1, 1)
    assert other_run.value.code == "shard_report_set_not_planned"
    first = reports / f"shard-report-{RUN_ID}-1-0/observations.jsonl"
    second = reports / f"shard-report-{RUN_ID}-1-1/observations.jsonl"
    original = first.read_text()
    lines = original.splitlines()
    head = "\n".join(lines[:3])
    finished = lines[-1]
    body = "".join(line + "\n" for line in lines[3:-1])
    rows = [json.loads(line) for line in body.splitlines()]
    foreign = [{**rows[0], "file": "tests/test_alpha.py"}]
    variants = [
        ("\n".join(json.dumps(row) for row in foreign), "observation_outside_batch"),
        (json.dumps({**rows[0], "outcome": "failed"}), "test_failed"),
        (json.dumps({**rows[0], "outcome": "skipped"}), "test_skipped"),
        (body + body, "duplicate_observation"),
        ("", "case_lifecycle_incomplete"),
        ("not json\n", "observations_malformed"),
        (json.dumps({**rows[0], "when": "other"}), "observations_malformed"),
    ]
    for text, code in variants:
        phases = text.rstrip("\n") + "\n" if text else ""
        first.write_text(head + "\n" + phases + finished + "\n")
        with pytest.raises(ShardRefusal) as refused:
            verify_shards(root, plan_dir, reports, RUN_ID, 1)
        assert refused.value.code == code
    first.write_bytes(b"\xff")
    with pytest.raises(ShardRefusal) as undecodable:
        verify_shards(root, plan_dir, reports, RUN_ID, 1)
    assert undecodable.value.code == "observations_malformed"
    first.write_text(original)
    second_lines = second.read_text().splitlines()
    second.write_text("\n".join(second_lines[:-1]) + "\n" + body + second_lines[-1] + "\n")
    with pytest.raises(ShardRefusal) as across:
        verify_shards(root, plan_dir, reports, RUN_ID, 1)
    assert across.value.code == "observation_outside_batch"


def test_every_shard_opens_with_the_same_normal_profile(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Refuse a missing, malformed, optimised, non-rewriting or disagreeing shard profile."""
    root = _repository(pytester)
    plan_dir = tmp_path / "plan"
    reports = tmp_path / "reports"
    plan(root, 2, tmp_path / "absent.json", plan_dir)
    _run_shards(pytester, plan_dir, reports, 1)
    first = reports / f"shard-report-{RUN_ID}-1-0/observations.jsonl"
    second = reports / f"shard-report-{RUN_ID}-1-1/observations.jsonl"
    original = first.read_text()
    head, _, body = original.partition("\n")
    profile = json.loads(head)["profile"]

    def shaped(**changes: object) -> str:
        return json.dumps({"profile": {**profile, **changes}})

    variants = [
        (body, "shard_profile_missing"),
        ("", "shard_profile_missing"),
        ("not json", "observations_malformed"),
        (json.dumps({"profile": profile, "extra": 1}), "observations_malformed"),
        (json.dumps({"profile": [1]}), "observations_malformed"),
        (shaped(python_optimize=True), "observations_malformed"),
        (shaped(pytest=9), "observations_malformed"),
        (shaped(plugins="all"), "observations_malformed"),
        (shaped(plugins=[1]), "observations_malformed"),
        (json.dumps({"profile": {"python_optimize": 0}}), "observations_malformed"),
        (shaped(python_optimize=1), "shard_profile_abnormal"),
        (shaped(assert_mode="plain"), "shard_profile_abnormal"),
    ]
    for line, code in variants:
        first.write_text(line + "\n" + body if line and line != body else line)
        with pytest.raises(ShardRefusal) as refused:
            verify_shards(root, plan_dir, reports, RUN_ID, 1)
        assert refused.value.code == code
    first.write_text(original)
    second_head, _, second_body = second.read_text().partition("\n")
    second.write_text(shaped(pytest="0.0") + "\n" + second_body)
    with pytest.raises(ShardRefusal) as disagree:
        verify_shards(root, plan_dir, reports, RUN_ID, 1)
    assert disagree.value.code == "shard_profiles_disagree" and disagree.value.path.endswith("-1")
    assert json.loads(second_head)["profile"] == profile


def test_a_test_reexported_from_another_module_is_refused(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Attribute a re-exported test to its defining module, outside the shard's batch."""
    root = _repository(pytester)
    pytester.makepyfile(**{"tests/test_beta": "from test_alpha import test_one as test_borrowed\n"})
    plan_dir = tmp_path / "plan"
    reports = tmp_path / "reports"
    plan(root, 4, tmp_path / "absent.json", plan_dir)
    for index, batch in enumerate(verify_plan(root, plan_dir)):
        target = reports / f"shard-report-{RUN_ID}-1-{index}" / "observations.jsonl"
        pytester.runpytest("-p", "shard_observations", f"--shard-observations={target}", *batch)
    with pytest.raises(ShardRefusal) as refused:
        verify_shards(root, plan_dir, reports, RUN_ID, 1)
    assert refused.value.code == "observation_outside_batch"


def test_checks_report_must_be_the_sharded_scope_with_every_check_passed(tmp_path: Path) -> None:
    """Refuse another scope or gate, a missing check and any check that did not pass."""
    verify_checks_report(_checks_report(tmp_path / "pass.json"))
    with pytest.raises(ShardRefusal) as failed:
        verify_checks_report(_checks_report(tmp_path / "failed.json", failed=CHECKS[0].name))
    assert failed.value.code == "check_not_passed"
    full = json.loads((tmp_path / "pass.json").read_text())
    variants: list[object] = [
        {**full, "scope": "local_scaffold"},
        {**full, "checks": full["checks"][1:]},
        {**full, "checks": ["not an object", *full["checks"][1:]]},
        [],
    ]
    for document in variants:
        (tmp_path / "other.json").write_text(json.dumps(document))
        with pytest.raises(ShardRefusal) as refused:
            verify_checks_report(tmp_path / "other.json")
        assert refused.value.code == "checks_report_not_selected"


def test_checks_report_refuses_a_result_that_contradicts_itself(tmp_path: Path) -> None:
    """Refuse a pass with a failing exit code or code, and a deferral that is not the shards'."""
    full = json.loads(_checks_report(tmp_path / "pass.json").read_text())
    first = 0 if full["checks"][0]["name"] != "tests" else 1
    tests = next(index for index, item in enumerate(full["checks"]) if item["name"] == "tests")
    changes: list[tuple[int, dict[str, object]]] = [
        (first, {"exit_code": 2}),
        (first, {"exit_code": False}),
        (first, {"code": "check_failed"}),
        (first, {"exit_code": None}),
        (tests, {"code": "check_passed"}),
        (tests, {"exit_code": 1}),
    ]
    for index, change in changes:
        document = json.loads(json.dumps(full))
        document["checks"][index].update(change)
        (tmp_path / "contradiction.json").write_text(json.dumps(document))
        with pytest.raises(ShardRefusal) as refused:
            verify_checks_report(tmp_path / "contradiction.json")
        assert refused.value.code == "check_not_passed"


def _stream(path: Path) -> tuple[list[str], list[dict[str, object]], str]:
    lines = path.read_text().splitlines()
    return lines[:3], [json.loads(line) for line in lines[3:-1]], lines[-1]


def _write_stream(path: Path, head: list[str], rows: list[dict[str, object]], last: str) -> None:
    path.write_text("".join(line + "\n" for line in [*head, *map(json.dumps, rows), last]))


def test_every_collected_case_must_complete_once_in_order(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Refuse a missing case, a missing teardown, swapped phases and phases of an uncollected case."""
    root = _repository(pytester)
    plan_dir, reports = tmp_path / "plan", tmp_path / "reports"
    plan(root, 2, tmp_path / "absent.json", plan_dir)
    _run_shards(pytester, plan_dir, reports, 1)
    verify_shards(root, plan_dir, reports, RUN_ID, 1)
    target = reports / f"shard-report-{RUN_ID}-1-0/observations.jsonl"
    original = target.read_text()
    head, rows, last = _stream(target)
    collected = json.loads(head[2])["collected"]
    assert isinstance(collected, list) and len(collected) >= 2
    final = collected[-1]
    without_case = [row for row in rows if row["nodeid"] != final]
    without_teardown = [
        row for row in rows if not (row["nodeid"] == final and row["when"] == "teardown")
    ]
    swapped = [*rows]
    swapped[0], swapped[1] = swapped[1], swapped[0]
    stranger = [*rows, {**rows[0], "nodeid": f"{rows[0]['nodeid']}[other]"}]
    twice = [*head[:2], json.dumps({"collected": [*collected, collected[0]]})]
    variants = [
        (head, without_case, "case_lifecycle_incomplete"),
        (head, without_teardown, "case_lifecycle_incomplete"),
        (head, swapped, "case_lifecycle_incomplete"),
        (head, stranger, "observation_not_collected"),
        (twice, rows, "duplicate_collection"),
        ([*head[:2], json.dumps({"collected": []})], [], "planned_module_not_observed"),
    ]
    for lines, body, code in variants:
        _write_stream(target, lines, body, last)
        with pytest.raises(ShardRefusal) as refused:
            verify_shards(root, plan_dir, reports, RUN_ID, 1)
        assert refused.value.code == code
    target.write_text(original)


def test_a_shard_must_finish_unnarrowed_with_its_own_collection(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Refuse an unfinished or failed session, a narrowing option and a foreign collected case."""
    root = _repository(pytester)
    plan_dir, reports = tmp_path / "plan", tmp_path / "reports"
    plan(root, 2, tmp_path / "absent.json", plan_dir)
    _run_shards(pytester, plan_dir, reports, 1)
    target = reports / f"shard-report-{RUN_ID}-1-0/observations.jsonl"
    head, rows, last = _stream(target)
    selection = json.loads(head[1])["selection"]
    assert isinstance(selection, dict)
    profile = head[0]

    def selected(**changes: object) -> list[str]:
        return [profile, json.dumps({"selection": {**selection, **changes}}), head[2]]

    foreign = [profile, head[1], json.dumps({"collected": ["tests/test_elsewhere.py::test_x"]})]
    variants: list[tuple[list[str], str, str]] = [
        (head, json.dumps({"finished": 1}), "shard_not_finished"),
        (head, json.dumps(rows[-1]), "shard_not_finished"),
        (head, json.dumps({"finished": "0"}), "observations_malformed"),
        (selected(deselect=["tests/test_alpha.py::test_one"]), last, "shard_selection_narrowed"),
        (selected(keyword="one"), last, "shard_selection_narrowed"),
        (selected(max_fail=1), last, "shard_selection_narrowed"),
        (selected(max_fail="1"), last, "observations_malformed"),
        (selected(deselect=[1]), last, "observations_malformed"),
        (selected(extra=True), last, "observations_malformed"),
        (selected(last_failed="no"), last, "observations_malformed"),
        ([profile, json.dumps({"selection": []}), head[2]], last, "observations_malformed"),
        ([profile, head[1], json.dumps({"collected": [1]})], last, "observations_malformed"),
        ([profile, head[1], json.dumps({"collected": "x"})], last, "observations_malformed"),
        ([profile, head[1], "not json"], last, "observations_malformed"),
        ([profile, json.dumps({"other": 1}), head[2]], last, "observations_malformed"),
        (foreign, last, "collection_outside_batch"),
    ]
    for lines, final, code in variants:
        _write_stream(target, lines, rows, final)
        with pytest.raises(ShardRefusal) as refused:
            verify_shards(root, plan_dir, reports, RUN_ID, 1)
        assert refused.value.code == code
    target.write_text(profile + "\n" + head[1] + "\n")
    with pytest.raises(ShardRefusal) as short:
        verify_shards(root, plan_dir, reports, RUN_ID, 1)
    assert short.value.code == "shard_not_finished"


def test_cli_reports_every_command_and_refusal(pytester: pytest.Pytester, tmp_path: Path) -> None:
    """Exercise every command, refusals, invalid invocations and a closed output stream."""
    root = _repository(pytester)
    workflow = root / ".github/workflows/ci.yml"
    workflow.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / ".github/workflows/ci.yml", workflow)
    plan_dir, reports = tmp_path / "plan", tmp_path / "reports"
    timings = _timings(tmp_path / "timings.json", {"tests/test_alpha.py": 200.0})

    def run(*arguments: str) -> tuple[int, str]:
        stream = io.StringIO()
        code = main(list(arguments), output=stream)
        return code, stream.getvalue()

    code, text = run(
        "plan",
        "--root",
        str(root),
        "--count",
        "2",
        "--timings",
        str(timings),
        "--output",
        str(plan_dir),
    )
    assert code == 0 and text.startswith("::warning title=CI shards::")
    assert run("verify", "--root", str(root), "--plan", str(plan_dir), "--shard", "1")[0] == 0
    assert run("verify-matrix", "--root", str(root), "--count", "4")[0] == 0
    _run_shards(pytester, plan_dir, reports, 3)
    checks = _checks_report(tmp_path / "checks.json")
    code, text = run(
        "combine",
        "--root",
        str(root),
        "--plan",
        str(plan_dir),
        "--reports",
        str(reports),
        "--checks",
        str(checks),
        "--run-id",
        str(RUN_ID),
        "--attempt",
        "3",
    )
    assert code == 0 and json.loads(text)["tests"] == 5
    code, text = run(
        "record",
        "--root",
        str(root),
        "--plan",
        str(plan_dir),
        "--reports",
        str(reports),
        "--run-id",
        str(RUN_ID),
        "--attempt",
        "3",
        "--output",
        str(tmp_path / "record.json"),
    )
    assert code == 0 and json.loads(text)["status"] == "pass"
    code, text = run("verify", "--root", str(root), "--plan", str(tmp_path / "absent"))
    assert code == 3 and json.loads(text)["status"] == "unavailable"
    code, text = run("verify-matrix", "--root", str(root), "--count", "3")
    assert code == 2 and json.loads(text)["reasons"][0]["code"] == "shard_matrix_not_planned"
    for arguments in (
        ["plan"],
        ["unknown"],
        ["verify", "--plan", "p", "--extra"],
        ["verify-matrix", "--count", "x"],
    ):
        code, text = run(*arguments)
        assert code == 4 and json.loads(text)["status"] == "invalid"
    closed = io.StringIO()
    closed.close()
    assert main(["verify", "--root", str(root), "--plan", str(plan_dir)], output=closed) == 3
    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0


def test_the_native_command_runs_as_its_own_process() -> None:
    """Run the real command line under coverage against the actual workflow matrix."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(ROOT / "tools/ci_shards.py"),
            "verify-matrix",
            "--root",
            str(ROOT),
            "--count",
            "4",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert result.returncode == 0
    assert json.loads(result.stdout)["status"] == "pass"
