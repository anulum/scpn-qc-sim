<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — command reference
-->

# The scpn-qc-sim command

The package installs one command, named after the project. Each implemented capability with a command is one subcommand group with one action:

```text
scpn-qc-sim thermal-line predict --frequency-hz HZ --source-k K [--stage ID K DB ...]
scpn-qc-sim --help
```

Everything after the action goes unchanged to that capability, which prints one JSON document and chooses the exit code: 0 when the prediction is written and 2 when a value or the arguments are inadmissible, with the reason on standard error. A missing or unknown group, or another action, is an invalid invocation and exits 4 with a JSON report. The capability also runs as a module: `python -m scpn_qc_sim.thermal_line`. See the [thermal line reference](thermal-line.md) and the [guide](../thermal-line.md).

::: scpn_qc_sim.command
