# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — test observations of one CI shard
"""Record each test phase of a shard as one JSON line for the combine job.

Loaded with ``-p shard_observations --shard-observations=PATH``. The first line is
the shard's interpreter profile: the optimisation level, pytest's assertion mode,
the Python and pytest versions and the loaded plugin distributions. Each further
line names the node id, the file that defines the test, the phase, the outcome and
the duration. The defining file is the one pytest reports for the test function
itself, so a test re-exported into a module of the shard from another module is
attributed to the module that defines it, and the combine job refuses it as outside
the batch. Without the option the plugin records nothing.
"""

from __future__ import annotations

import json
import platform
import sys
from pathlib import Path

import pytest


def interpreter_profile(config: pytest.Config) -> dict[str, object]:
    """Describe the interpreter and test runner that execute the shard's assertions.

    Parameters
    ----------
    config : pytest.Config
        The session's configuration.

    Returns
    -------
    dict
        ``python_optimize`` (``sys.flags.optimize``), ``assert_mode`` (pytest's
        ``--assert`` mode), ``python`` and ``pytest`` versions and the sorted
        ``name==version`` list of plugin distributions pytest loaded.
    """
    plugins = sorted(
        {
            f"{dist.project_name}=={dist.version}"
            for _, dist in config.pluginmanager.list_plugin_distinfo()
        }
    )
    return {
        "python_optimize": sys.flags.optimize,
        "assert_mode": config.getoption("assertmode"),
        "python": platform.python_version(),
        "pytest": pytest.__version__,
        "plugins": plugins,
    }


class ShardRecorder:
    """Write the shard's profile, then one JSON line for every test phase report.

    Parameters
    ----------
    path : pathlib.Path
        Observation file; created holding only the profile line when the recorder
        starts. It is held as an absolute path, because tests may change the working
        directory.
    profile : dict
        The interpreter profile written as the first line.
    """

    def __init__(self, path: Path, profile: dict[str, object]) -> None:
        self.path = path.absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"profile": profile}, sort_keys=True) + "\n", encoding="utf-8"
        )

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Write the report's node id, defining file, phase, outcome and duration.

        Parameters
        ----------
        report : pytest.TestReport
            The report of one setup, call or teardown phase.
        """
        line = json.dumps(
            {
                "nodeid": report.nodeid,
                "file": report.location[0],
                "when": report.when,
                "outcome": report.outcome,
                "duration": report.duration,
            },
            sort_keys=True,
        )
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")


def pytest_addoption(parser: pytest.Parser) -> None:
    """Declare the file that receives the shard's observations.

    Parameters
    ----------
    parser : pytest.Parser
        The session's option parser.
    """
    parser.addoption(
        "--shard-observations",
        metavar="PATH",
        default=None,
        help="Write the interpreter profile and one JSON line per test phase to PATH.",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the recorder when an observation file is named.

    Parameters
    ----------
    config : pytest.Config
        The session's configuration.
    """
    path = config.getoption("--shard-observations")
    if path is not None:
        recorder = ShardRecorder(Path(path), interpreter_profile(config))
        config.pluginmanager.register(recorder, "shard-recorder")
