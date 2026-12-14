<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# Decision: keep reference simulation in SCPN QC Sim

## Context

Simulation code spread across control, mitigation and benchmark packages makes it hard to see which model, truncation and tolerance produced a number, and whether an independent reference agrees. A dedicated package keeps those settings explicit and the comparison visible.

## Decision

**What SCPN QC Sim owns:**

- passive line prediction;
- evolution request;
- observable trajectory;
- solver comparison.

**What it imports:** only SCPN QC Core and SCPN QC AD, for primitives and differentiable numerics.

**Owned elsewhere:**

| Responsibility | Owner |
|---|---|
| pulse and control design | SCPN QC Control |
| analysis of measured data | SCPN QC Analysis |
| noise-model verification | Noise Model Witness |

## Consequences

**What can be qualified now:** repository governance and validation tooling, before domain code exists.

**What it cannot qualify:** unimplemented schemas, checks or records.

**Architectural consequences:**

- Every result names its model settings and its evidence class.
- Other packages read simulated results and do not carry their own solvers.
- A dependency between the group's repositories is a pinned local release (a wheel and its digest), never a sibling path or an editable install, and it points one way only.
