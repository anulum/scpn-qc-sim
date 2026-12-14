<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# SCPN QC Sim

SCPN QC Sim is being built as the simulation package of the SCPN quantum computing repositories, with explicit model settings, independent reference solvers and simulated evidence labelled as such. Its current executable surface is repository validation tooling and a closed-form model of thermal photon occupation in a matched passive line, run as `scpn-qc-sim thermal-line predict`. It has no evolve or compare command, no registered record format and no dynamics solver.

An input outside a model's stated range is refused, and a result that fails a consistency check is reported as unqualified.

SCPN QC Sim is part of the **SCPN Quantum Computing Systems** group (SCPN-QUANTUM-COMPUTING-SYSTEMS). The [group and project map](https://github.com/anulum/scpn-quantum-control/blob/main/docs/ecosystem.md) shows the group's repositories, their dependencies and where this repository sits.

Read [Architecture](ARCHITECTURE.md), [validation tooling](validation-tooling.md), [data boundaries](THREAT_MODEL.md) and the [repository boundary decision](adr/0001-repository-boundary.md).
