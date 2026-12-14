<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# Repository architecture

## Current executable tooling

**What it contains:** the repository's metadata, source-provenance, workflow, dependency-alignment, documentation, inventory and preflight controls.

**What each control does:** it inspects its fixed, declared local scope.

**What received metadata cannot do:** select another acceptance policy or grant domain authority.

Foundation qualification is in progress.

## Intended domain boundaries

| Record | Responsibility | Required evidence |
| --- | --- | --- |
| Passive line prediction | Mean thermal photon occupation after each stage of a matched passive line | Inputs, stage order and the simulated evidence class stated |
| Evolution request | A Hamiltonian with its basis, truncation, noise and integration settings | Every setting explicit; nothing defaulted silently |
| Observable trajectory | Observable values over time from one evolution | Units, solver and tolerance stated |
| Solver comparison | An approximate result against an independent reference | Cutoff and step varied; disagreement reported |

## Isolation

- **Offline.** Models are evaluated from their inputs; no device, provider or network is contacted.
- **Dependencies.** A dependency between the group's repositories is a pinned local release (a wheel and its digest), never a sibling path or an editable install, and it points one way only.

## Planned record schemas

- `scpn_qc_sim.passive_line_prediction.v1`
- `scpn_qc_sim.evolution_request.v1`
- `scpn_qc_sim.observable_trajectory.v1`
- `scpn_qc_sim.solver_comparison.v1`

These are planned identifiers. None of them is registered or qualified here.

Read [validation tooling](validation-tooling.md) for the executable repository interfaces.
