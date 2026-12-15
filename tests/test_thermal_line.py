# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — matched passive microwave line tests
"""Tests of the passive line model: reference values, exact bounds, refusals and the schema."""

from __future__ import annotations

import io
import json
import math
import re
import runpy
import sys
from decimal import Decimal, localcontext
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from jsonschema.protocols import Validator

from scpn_qc_sim import thermal_line
from scpn_qc_sim.thermal_line import SCHEMA_ID, main, predict_occupation

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "schemas" / f"{SCHEMA_ID}.schema.json"
ARGUMENTS = [
    *("--frequency-hz", "5e9", "--source-k", "300"),
    *("--stage", "fourK", "4", "20", "--stage", "mxc", "0.02", "20"),
]


def _run(arguments: list[str]) -> tuple[int, str]:
    stream = io.StringIO()
    return main(arguments, output=stream), stream.getvalue()


def _reason(field: str, lower: float, upper: float) -> str:
    return re.escape(f"{field} must be a finite number in [{lower}, {upper}]")


def _bose(temperature_k: str) -> Decimal:
    energy = Decimal("6.62607015e-34") * Decimal("5e9") / Decimal("1.380649e-23")
    return 1 / ((energy / Decimal(temperature_k)).exp() - 1)


def test_entry_point_matches_the_expanded_three_bath_reference() -> None:
    """Two 20 dB stages equal the three-bath solution expanded in 50-digit arithmetic."""
    code, text = _run(ARGUMENTS)
    row = json.loads(text)
    with localcontext() as context:
        context.prec = 50
        source, warm, cold = (_bose(k) for k in ("300", "4", ".02"))
        after_first = (source + 99 * warm) / 100
        expected = (source + 99 * warm + 9900 * cold) / 10000
    assert code == 0
    assert text == json.dumps(row, sort_keys=True) + "\n"
    assert (row["profile"], row["evidence"]) == ("passive-line.v1", "simulated")
    assert (row["frequency_hz"], row["source_k"]) == (5e9, 300.0)
    assert [stage["stage"] for stage in row["stages"]] == ["fourK", "mxc"]
    assert [stage["temperature_k"] for stage in row["stages"]] == [4.0, 0.02]
    assert [stage["power_loss_db"] for stage in row["stages"]] == [20.0, 20.0]
    assert math.isclose(row["source_occupation"], float(source), rel_tol=1e-13)
    assert math.isclose(row["stages"][0]["occupation"], float(after_first), rel_tol=1e-13)
    assert math.isclose(row["chip_occupation"], float(expected), rel_tol=1e-13)
    assert row["stages"][1]["occupation"] == row["chip_occupation"]


def test_stage_order_is_physical() -> None:
    """The same stages wired in reverse leave far more photons at the chip."""
    forward = predict_occupation(5e9, 300, [("fourK", 4, 20), ("mxc", 0.02, 20)])
    reverse = predict_occupation(5e9, 300, [("mxc", 0.02, 20), ("fourK", 4, 20)])
    assert reverse["chip_occupation"] > 40 * forward["chip_occupation"]


def test_loss_equilibrium_and_vacuum_limits() -> None:
    """A cold attenuator divides, a lossless stage passes and an equal bath changes nothing."""
    occupation = predict_occupation(5e9, 4, [])["chip_occupation"]
    assert occupation > 0
    for bath, loss, expected in (
        (0, 10, occupation / 10),
        (400, 0, occupation),
        (4, 43, occupation),
    ):
        row = predict_occupation(5e9, 4, [("stage", bath, loss)])
        assert math.isclose(row["chip_occupation"], expected, rel_tol=1e-14)
    empty = predict_occupation(5e9, 0, [])
    assert (empty["source_occupation"], empty["chip_occupation"], empty["stages"]) == (0.0, 0.0, [])
    assert predict_occupation(1e12, 5e-324, [])["chip_occupation"] == 0
    assert predict_occupation(5e9, 1, [])["chip_occupation"] > 0


def test_frequency_range_is_exact() -> None:
    """1 MHz and 1 THz are admitted; the neighbouring floats outside are refused."""
    assert math.isfinite(predict_occupation(1e6, 400, [])["chip_occupation"])
    assert predict_occupation(1e12, 400, [])["frequency_hz"] == 1e12
    assert predict_occupation(5_000_000_000, 4, [])["frequency_hz"] == 5e9
    for value in (math.nextafter(1e6, 0), math.nextafter(1e12, math.inf), 0, math.nan, math.inf):
        with pytest.raises(ValueError, match=_reason("frequency_hz", 1e6, 1e12)):
            predict_occupation(value, 300, [])


@pytest.mark.parametrize(
    "value", [math.nextafter(0, -1), math.nextafter(400, math.inf), math.nan, True, "4"]
)
def test_temperatures_outside_the_range_are_refused(value: Any) -> None:
    """A source or stage temperature outside 0 to 400 K, or not a number, is refused."""
    with pytest.raises(ValueError, match=_reason("source_k", 0, 400)):
        predict_occupation(5e9, value, [])
    with pytest.raises(ValueError, match=_reason("temperature_k", 0, 400)):
        predict_occupation(5e9, 0, [("A", value, 1)])


def test_temperature_and_loss_bounds_are_admitted() -> None:
    """0 K, 400 K, 0 dB and 200 dB are admitted exactly."""
    row = predict_occupation(5e9, 400, [("A", 0, 200), ("B", 400, 0)])
    assert [(stage["temperature_k"], stage["power_loss_db"]) for stage in row["stages"]] == [
        (0.0, 200.0),
        (400.0, 0.0),
    ]
    assert row["source_k"] == 400.0


@pytest.mark.parametrize(
    "value", [math.nextafter(0, -1), math.nextafter(200, math.inf), math.inf, False]
)
def test_losses_outside_the_range_are_refused(value: Any) -> None:
    """A stage loss outside 0 to 200 dB, or not a number, is refused."""
    with pytest.raises(ValueError, match=_reason("power_loss_db", 0, 200)):
        predict_occupation(5e9, 0, [("A", 4, value)])


def test_stage_count_limit_is_exact() -> None:
    """64 stages are admitted and the 65th is refused."""
    row = predict_occupation(5e9, 0, [(f"S{i}", 0, 200) for i in range(64)])
    assert len(row["stages"]) == 64
    with pytest.raises(ValueError, match="the profile supports at most 64 stages"):
        predict_occupation(5e9, 0, [(f"S{i}", 4, 1) for i in range(65)])


def test_stage_identifiers_are_unique_bounded_names() -> None:
    """An identifier is 1 to 64 characters starting with a letter, and is used once."""
    names = ["a", "a" * 64, "Stage_1.b-c"]
    row = predict_occupation(5e9, 0, [(name, 4, 1) for name in names])
    assert [stage["stage"] for stage in row["stages"]] == names
    invalid: list[Any] = ["", "a" * 65, "1a", "bad id", 7, None]
    for name in invalid:
        with pytest.raises(ValueError, match="expected a unique stage identifier"):
            predict_occupation(5e9, 0, [(name, 4, 1)])
    with pytest.raises(ValueError, match="expected a unique stage identifier"):
        predict_occupation(5e9, 0, [("A", 4, 1), ("B", 4, 1), ("A", 4, 1)])


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        (
            ["--frequency-hz", "5e9", "--source-k", "300", "--stage", "A", "0.02", "-1"],
            "power_loss_db must be",
        ),
        (["--frequency-hz", "5e9", "--source-k", "nan"], "source_k must be"),
        (
            ["--frequency-hz", "5e9", "--source-k", "300", "--stage", "A", "cold", "1"],
            "could not convert",
        ),
        (["--frequency-hz", "5e9"], "--source-k"),
        (["--freq", "5e9", "--source-k", "300"], "--frequency-hz"),
    ],
)
def test_entry_point_refuses_through_the_argument_parser(
    arguments: list[str], reason: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """An inadmissible value or a malformed invocation exits 2, the reason on standard error."""
    stream = io.StringIO()
    with pytest.raises(SystemExit) as raised:
        main(arguments, output=stream)
    captured = capsys.readouterr()
    assert raised.value.code == 2
    assert (stream.getvalue(), captured.out) == ("", "")
    assert reason in captured.err
    assert "scpn-qc-sim thermal-line predict" in captured.err


def test_entry_point_defaults_to_the_process_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without arguments the entry point reads the process arguments and standard output."""
    monkeypatch.setattr(sys, "argv", ["thermal_line", *ARGUMENTS])
    assert main() == 0
    assert capsys.readouterr().out == _run(ARGUMENTS)[1]


def test_module_runs_as_a_script(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``python -m scpn_qc_sim.thermal_line`` exits with the entry point's code."""
    monkeypatch.setattr(sys, "argv", ["thermal_line", *ARGUMENTS])
    monkeypatch.delitem(sys.modules, thermal_line.__name__)
    with pytest.raises(SystemExit) as raised:
        runpy.run_module(thermal_line.__name__, run_name="__main__")
    assert raised.value.code == 0
    assert capsys.readouterr().out == _run(ARGUMENTS)[1]


def _validator() -> Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema["$id"] == SCHEMA_ID
    return Draft202012Validator(schema)


def _prediction() -> dict[str, Any]:
    row: dict[str, Any] = json.loads(_run(ARGUMENTS)[1])
    return row


def test_packaged_schema_equals_repository_schema() -> None:
    """Keep the packaged schema byte-identical to the repository's schema."""
    packaged = resources.files("scpn_qc_sim").joinpath(
        "schemas/passive_line_prediction.v1.schema.json"
    )
    assert packaged.read_bytes() == SCHEMA_PATH.read_bytes()


def test_every_prediction_satisfies_the_schema() -> None:
    """Predictions at the bounds, with no stage and with 64 stages validate."""
    validator = _validator()
    assert list(validator.iter_errors(_prediction())) == []
    rows = (
        predict_occupation(1e6, 400, []),
        predict_occupation(1e12, 0, [("a" * 64, 400, 200)]),
        predict_occupation(5e9, 300, [(f"S{i}", 0, 0) for i in range(64)]),
    )
    for row in rows:
        assert list(validator.iter_errors(json.loads(json.dumps(row)))) == []


@pytest.mark.parametrize(
    "change",
    [
        {"profile": "passive-line.v2"},
        {"evidence": "measured"},
        {"frequency_hz": 999999.0},
        {"frequency_hz": 1.1e12},
        {"source_k": 401},
        {"source_occupation": -1e-9},
        {"chip_occupation": "0"},
        {"stages": [{"stage": "bad id", "temperature_k": 4, "power_loss_db": 1, "occupation": 0}]},
        {"stages": [{"stage": "A", "temperature_k": 401, "power_loss_db": 1, "occupation": 0}]},
        {"stages": [{"stage": "A", "temperature_k": 4, "power_loss_db": 201, "occupation": 0}]},
        {"stages": [{"stage": "A", "temperature_k": 4, "power_loss_db": 1}]},
        {
            "stages": [
                {"stage": f"S{i}", "temperature_k": 4, "power_loss_db": 1, "occupation": 0}
                for i in range(65)
            ]
        },
        {"extra": 1},
    ],
)
def test_the_schema_refuses_a_changed_prediction(change: dict[str, Any]) -> None:
    """A prediction with a changed constant, bound, stage or field does not satisfy the schema."""
    row = _prediction()
    assert list(_validator().iter_errors({**row, **change})) != []
    without = {key: value for key, value in row.items() if key != "stages"}
    assert list(_validator().iter_errors(without)) != []
