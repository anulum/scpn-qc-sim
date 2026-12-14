<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# Architecture

## Current executable surface

The checkout contains:

- repository validation tooling;
- dedicated tests;
- workflow definitions;
- native documentation.

One domain component of SCPN QC Sim is implemented: the passive line model `scpn_qc_sim.thermal_line`. The metadata lists it as the only capability and its prediction schema as the only qualified record format; the claim inventory is empty.

## Intended data flow

1. **Admit.** A model is read with its basis, truncation, noise and integration settings, and inputs outside the stated range are refused.
2. **Evolve.** The model is evolved, or a closed-form reference is evaluated.
3. **Check.** Trace, positivity and convergence in cutoff and step are checked against an independent reference.
4. **Report.** Results are written with units, tolerance and the simulated evidence class.

## Ownership

**This project owns** the planned SCPN QC Sim records and their boundary rules.

**Owned elsewhere:**

| Responsibility | Owner |
|---|---|
| pulse and control design | SCPN QC Control |
| analysis of measured data | SCPN QC Analysis |
| noise-model verification | Noise Model Witness |

## Interpretation

- **Simulated evidence.** A prediction is a statement about a model under its assumptions, not about a device.
- **Unqualified results.** A result that fails a consistency check is reported as unqualified, never silently repaired.

Read [the documentation architecture](docs/ARCHITECTURE.md) for the planned records, domain rules and schema identifiers.
