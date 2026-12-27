# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — matched passive microwave line
"""Mean thermal photon occupation at the output of a passive matched line."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections.abc import Iterable, Sequence
from typing import TextIO, TypedDict

__all__ = ["LineResult", "StageResult", "main", "predict_occupation"]

#: Identifier of the JSON Schema of the prediction, hosted in ``schemas/`` and packaged.
SCHEMA_ID = "scpn_qc_sim.passive_line_prediction.v1"

PLANCK_OVER_BOLTZMANN = 6.62607015e-34 / 1.380649e-23  # kelvin seconds (SI)
STAGE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")


class StageResult(TypedDict):
    """One stage of the line with the occupation at its output."""

    stage: str
    temperature_k: float
    power_loss_db: float
    occupation: float


class LineResult(TypedDict):
    """The ``passive-line.v1`` prediction: the inputs and the occupation after each stage."""

    profile: str
    evidence: str
    frequency_hz: float
    source_k: float
    source_occupation: float
    stages: list[StageResult]
    chip_occupation: float


def _bounded(value: float, lower: float, upper: float, field: str) -> float:
    if type(value) not in (int, float) or not lower <= value <= upper:
        raise ValueError(f"{field} must be a finite number in [{lower}, {upper}]")
    return float(value)


def _bath(frequency_hz: float, temperature_k: float) -> float:
    if temperature_k == 0:
        return 0.0
    exponent = -PLANCK_OVER_BOLTZMANN * frequency_hz / temperature_k
    return math.exp(exponent) / -math.expm1(exponent)


def predict_occupation(
    frequency_hz: float,
    source_k: float,
    stages: Iterable[tuple[object, float, float]],
) -> LineResult:
    """Propagate normally ordered occupation from source to chip at one frequency.

    Each stage supplies its identifier, bath temperature in kelvin and power
    loss in decibels. The profile assumes independent thermal baths and a
    matched, passive single-mode channel at each stage.

    Parameters
    ----------
    frequency_hz : float
        Mode frequency in hertz, from 1 MHz to 1 THz inclusive.
    source_k : float
        Temperature of the source bath in kelvin, from 0 to 400 inclusive.
    stages : iterable of (object, float, float)
        Stages in physical order from source to chip, at most 64: a unique identifier,
        the bath temperature in kelvin (0 to 400) and the power loss in decibels (0 to 200).
        The identifier is checked at run time, so a value read from a file or a command line
        that is not a string is refused rather than trusted.

    Returns
    -------
    LineResult
        The assumed inputs, the occupation after each stage and the occupation at the chip,
        labelled as simulated evidence.

    Raises
    ------
    ValueError
        If a value is not a finite number within its range, a stage identifier is
        malformed or repeated, or more than 64 stages are given.

    Examples
    --------
    A 300 K source behind one 20 dB attenuator at 4 K, at 5 GHz:

    >>> result = predict_occupation(5e9, 300, [("fourK", 4, 20)])
    >>> result["evidence"], [stage["stage"] for stage in result["stages"]]
    ('simulated', ['fourK'])
    >>> round(result["source_occupation"], 2), round(result["chip_occupation"], 4)
    (1249.7, 28.5095)

    A source at 0 K carries no photons, and a lossless stage changes nothing:

    >>> predict_occupation(5e9, 0, [("A", 4, 0)])["chip_occupation"]
    0.0
    """
    frequency_hz = _bounded(frequency_hz, 1e6, 1e12, "frequency_hz")
    source_k = _bounded(source_k, 0, 400, "source_k")
    source = _bath(frequency_hz, source_k)
    photons = source
    seen: set[str] = set()
    trace: list[StageResult] = []
    for name, temperature_k, loss_db in stages:
        if len(seen) == 64:
            raise ValueError("the profile supports at most 64 stages")
        if not isinstance(name, str) or not STAGE_ID.fullmatch(name) or name in seen:
            raise ValueError("expected a unique stage identifier")
        seen.add(name)
        temperature_k = _bounded(temperature_k, 0, 400, "temperature_k")
        loss_db = _bounded(loss_db, 0, 200, "power_loss_db")
        log_transmission = -math.log(10) * loss_db / 10
        photons = math.exp(log_transmission) * photons - math.expm1(log_transmission) * _bath(
            frequency_hz, temperature_k
        )
        trace.append(
            StageResult(
                stage=name, temperature_k=temperature_k, power_loss_db=loss_db, occupation=photons
            )
        )
    return LineResult(
        profile="passive-line.v1",
        evidence="simulated",
        frequency_hz=frequency_hz,
        source_k=source_k,
        source_occupation=source,
        stages=trace,
        chip_occupation=photons,
    )


def main(argv: Sequence[str] | None = None, *, output: TextIO | None = None) -> int:
    """Print one prediction using explicit source-to-chip stage order.

    Parameters
    ----------
    argv : sequence of str or None, optional
        ``--frequency-hz HZ --source-k K [--stage ID K DB ...]``, the stages in physical
        order from source to chip. Defaults to the process arguments.
    output : text stream or None, optional
        Report destination, defaulting to standard output.

    Returns
    -------
    int
        0 with the prediction. An inadmissible value or a malformed invocation exits 2
        through the argument parser, with the reason on standard error.

    Examples
    --------
    >>> import io, json
    >>> stream = io.StringIO()
    >>> main(["--frequency-hz", "5e9", "--source-k", "0", "--stage", "A", "4", "0"], output=stream)
    0
    >>> json.loads(stream.getvalue())["chip_occupation"]
    0.0
    """
    stream = sys.stdout if output is None else output
    parser = argparse.ArgumentParser(
        prog="scpn-qc-sim thermal-line predict", description=__doc__, allow_abbrev=False
    )
    parser.add_argument("--frequency-hz", type=float, required=True)
    parser.add_argument("--source-k", type=float, required=True)
    parser.add_argument("--stage", nargs=3, action="append", default=[], metavar=("ID", "K", "DB"))
    args = parser.parse_args(argv)
    try:
        stages = [(name, float(k), float(db)) for name, k, db in args.stage]
    except ValueError:
        parser.error("the temperature and the loss of a stage must be numbers")
    try:
        result = predict_occupation(args.frequency_hz, args.source_k, stages)
    except ValueError as error:
        parser.error(str(error))
    stream.write(json.dumps(result, sort_keys=True, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
