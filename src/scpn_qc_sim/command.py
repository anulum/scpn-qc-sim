# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — command
"""Run the ``scpn-qc-sim`` command: one entry point, one subcommand group per capability.

The command carries the project's name. The first group predicts the thermal photon
occupation at the output of a matched passive line:

.. code-block:: text

    scpn-qc-sim thermal-line predict --frequency-hz HZ --source-k K [--stage ID K DB ...]

Everything after the action goes unchanged to the capability's own entry point,
:func:`scpn_qc_sim.thermal_line.main`, which writes the prediction and chooses the exit code.
The capability also runs as a module: ``python -m scpn_qc_sim.thermal_line ...``.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from typing import TextIO

from scpn_qc_sim import thermal_line

__all__ = ["main"]

_GROUPS: dict[str, tuple[str, Callable[..., int]]] = {
    "thermal-line": ("predict", thermal_line.main)
}

_USAGE = (
    "usage: scpn-qc-sim GROUP ACTION ARGUMENTS\n"
    "groups:\n"
    "  thermal-line  predict --frequency-hz HZ --source-k K [--stage ID K DB ...]\n"
    "Run 'scpn-qc-sim GROUP ACTION --help' for a group's usage.\n"
    "Exit 0 prediction written, 2 inadmissible value or arguments, 4 invalid invocation.\n"
)


def main(argv: Sequence[str] | None = None, *, output: TextIO | None = None) -> int:
    """Run one subcommand group and return its exit code.

    Parameters
    ----------
    argv : sequence of str or None, optional
        The group name, its action and that action's arguments, for example
        ``thermal-line predict --frequency-hz 5e9 --source-k 300``. Defaults to the
        process arguments. ``--help`` prints the groups.
    output : text stream or None, optional
        Report destination, defaulting to standard output. It is passed on to the group.

    Returns
    -------
    int
        The group's exit code. 4, with a JSON ``invalid_invocation`` report, when no
        known group and action are named. Help exits zero.

    Examples
    --------
    >>> import io
    >>> stream = io.StringIO()
    >>> main(["thermal-line", "predict", "--frequency-hz", "5e9", "--source-k", "0"], output=stream)
    0
    >>> main(["thermal-line", "evolve"], output=stream)
    4
    >>> stream.getvalue().splitlines()[-1]
    '{"code": "invalid_arguments", "status": "invalid_invocation"}'
    """
    stream = sys.stdout if output is None else output
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments in (["--help"], ["-h"]):
        stream.write(_USAGE)
        return 0
    group = _GROUPS.get(arguments[0]) if arguments else None
    if group is None or arguments[1:2] != [group[0]]:
        report = {"code": "invalid_arguments", "status": "invalid_invocation"}
        stream.write(json.dumps(report, sort_keys=True, ensure_ascii=False) + "\n")
        return 4
    return group[1](arguments[2:], output=stream)
