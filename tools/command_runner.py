# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — bounded process launcher
"""Launch one source-selected argument vector as a bounded direct child, without a shell.

This module is the repository's only process launcher. The repository controls pass it argument
vectors chosen by repository source, never by received input. Its two scanner exceptions are
documented here and nowhere else in the maintained tools.
"""

from __future__ import annotations

import subprocess  # nosec B404  # The repository's single reviewed process launcher.
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import BinaryIO


class ChildUnavailableError(Exception):
    """The child could not be started, or it did not finish within its timeout."""


def run_child(
    command: Sequence[str],
    *,
    cwd: Path,
    timeout: float,
    environment: Mapping[str, str] | None = None,
    input_bytes: bytes | None = None,
    stdout: BinaryIO | None = None,
    stderr: BinaryIO | None = None,
) -> tuple[int, bytes]:
    """Run ``command`` once as a direct child and wait for it.

    Parameters
    ----------
    command : collections.abc.Sequence of str
        Source-selected argument vector; the first element is the executable. No shell is used.
    cwd : pathlib.Path
        Working directory of the child.
    timeout : float
        Seconds after which the child is stopped and the call refused.
    environment : collections.abc.Mapping of str to str, optional
        Complete child environment; the parent's environment when omitted.
    input_bytes : bytes, optional
        Bytes written to the child's standard input. Without them the child reads an empty input,
        never that of the caller.
    stdout : typing.BinaryIO, optional
        File receiving standard output. When omitted, standard output is captured and returned.
    stderr : typing.BinaryIO, optional
        File receiving standard error. When omitted, standard error is captured and discarded.

    Returns
    -------
    tuple of int and bytes
        The child's exit status, and its captured standard output when ``stdout`` was omitted;
        otherwise empty bytes.

    Raises
    ------
    ChildUnavailableError
        If the child cannot be started or exceeds ``timeout``. The message names only the
        failure class, never native error text.

    Notes
    -----
    The call waits for its direct child, including timeout cleanup. Each launched tool remains
    responsible for its own descendants; no descendant cleanup or system-wide resource ceiling is
    attested.
    """
    try:
        result = subprocess.run(  # nosec B603  # Source-selected argument vectors only; no shell.
            list(command),
            cwd=cwd,
            env=None if environment is None else dict(environment),
            input=input_bytes,
            stdin=subprocess.DEVNULL if input_bytes is None else None,
            stdout=subprocess.PIPE if stdout is None else stdout,
            stderr=subprocess.PIPE if stderr is None else stderr,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ChildUnavailableError(type(error).__name__) from error
    return result.returncode, (result.stdout if stdout is None else b"")
