<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

<p align="center">
  <img src="docs/assets/scpn_qc_sim_header.png" width="1280" alt="SCPN QC Sim — exact and approximate simulations of the same excitation-exchange experiment are compared">
</p>

# SCPN QC Sim

[![Repository correctness](https://github.com/anulum/scpn-qc-sim/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/anulum/scpn-qc-sim/actions/workflows/ci.yml)
[![Sponsor](https://img.shields.io/badge/Sponsor-GitHub%20Sponsors-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/anulum)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-anulum-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/anulum)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](https://www.gnu.org/licenses/agpl-3.0)

SCPN QC Sim is being built as the simulation package of the SCPN quantum computing repositories: closed and open quantum dynamics, oscillator–spin mappings, quantum trajectories and exact or approximate reference solvers. It covers:

- evolution of a small admitted Hamiltonian with explicit basis, truncation, noise and integration settings;
- observable trajectories exported with units and the solver tolerance;
- comparison of an approximate solver with an independent exact or analytic reference;
- closed-form reference models, such as the thermal occupation of a matched passive microwave line.

SCPN QC Sim is part of the **SCPN Quantum Computing Systems** group (SCPN-QUANTUM-COMPUTING-SYSTEMS). The [group and project map](https://github.com/anulum/scpn-quantum-control/blob/main/docs/ecosystem.md) shows the group's repositories, their dependencies and where this repository sits.

**What this checkout holds:** repository validation tooling, documentation and the first implemented capability, a closed-form model of thermal photon occupation in a matched passive line. Full foundation qualification is in progress.

There is no evolve or compare command, no registered record format, and no Hamiltonian evolution, open-system solver or quantum-trajectory method.

**What does not exist yet:**

- a Hamiltonian evolution or open-system solver;
- a quantum-trajectory method;
- an oscillator–spin mapping;
- a registered record schema;
- any source moved from SCPN Quantum Control.

## Boundary

**What this project owns:**

| Record | Scope |
|---|---|
| Passive line prediction | Mean thermal photon occupation after each stage of a matched passive line |
| Evolution request | A Hamiltonian with its basis, truncation, noise and integration settings |
| Observable trajectory | Observable values over time from one evolution |
| Solver comparison | An approximate result against an independent reference |

**Static imports:** only SCPN QC Core and SCPN QC AD, for primitives and differentiable numerics. A dependency between the group's repositories is a pinned local release (a wheel and its digest), never a sibling path or an editable install, and it points one way only.

**Records read without importing their code:**

| Source | Records consumed |
|---|---|
| SCPN Quantum Control releases | existing simulation of closed and open quantum dynamics at a pinned release, by digest, for parity checks |

**Downstream:** control, mitigation and benchmark packages read its predictions and trajectories as simulated evidence.

**Explicit non-claims and operating boundaries:**

- A result with trace loss, a positivity error or an unresolved degeneracy is reported as unqualified.
- Every result is labelled simulated; it is never presented as a measurement.
- A closed-form model states its assumptions and refuses inputs outside its stated range.
- Source moves here from SCPN Quantum Control only through a reviewed, history-preserving extraction with a written rollback plan.

## Current tooling

Repository controls inspect:

- metadata and source attribution;
- workflows and dependency alignment;
- native documentation and repository inventory;
- preflight orchestration.

Metadata declares computational-prototype maturity with one implemented capability, the passive line model, and an empty claim inventory.

## Thermal line

`scpn_qc_sim.thermal_line` predicts the mean thermal photon occupation of one microwave mode after each stage of a matched passive line. The command `scpn-qc-sim thermal-line predict --frequency-hz HZ --source-k K [--stage ID K DB ...]` takes the stages in physical order from source to chip and prints a `passive-line.v1` prediction. The result is simulated evidence under the model's assumptions of independent equilibrium baths and matched passive transmission; it is not a measurement. See the [thermal line reference](docs/api/thermal-line.md), the [guide](docs/thermal-line.md) and [Validation](VALIDATION.md#thermal-line).

- Use the exact environment in [Contributing](CONTRIBUTING.md).
- Full CI and preflight belong in CI or in an explicitly admitted pre-push environment.
- See [Validation](VALIDATION.md) for the maintained validation scope.

## Intended evidence

Every trajectory will name its Hamiltonian, basis, truncation, noise model, integrator and tolerance, and every approximate result will be compared with an independent exact or analytic reference on a system small enough to solve.

Of the planned record schemas, only the passive line prediction schema is qualified here, through its model and tests. None is registered.

## Documentation and support

Read [Architecture](ARCHITECTURE.md), [support](SUPPORT.md), [security reporting](SECURITY.md) and [citation metadata](CITATION.cff).

**Not claimed:**

- a hosted service, released package or DOI;
- a public CI status;
- an evolved state, a trajectory, a solver comparison or agreement with a measurement.

## Licence

Source is licensed under [AGPL-3.0-or-later](LICENSE). A commercial licence is available through the contact in [NOTICE](NOTICE.md).

<p align="center">
  <a href="https://www.anulum.li">
    <img src="docs/assets/protoscience_logo.png" height="44" alt="PROTOSCIENCE">
  </a>
  <br><br>
  <a href="https://www.anulum.li">
    <img src="docs/assets/brand/anulum_aaa_transparent.png" height="70" alt="ANULUM">
  </a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.anulum.li">
    <img src="docs/assets/fortis_studio_logo.jpg" height="70" alt="Fortis Studio">
  </a>
  <br>
  <em>Developed by <a href="https://www.anulum.li">ANULUM</a> / Fortis Studio under PROTOSCIENCE</em>
</p>

## Text and data mining reservation

The rightsholder, Miroslav Šotek (ANULUM), expressly reserves the use of the
works in this repository for text and data mining, including the collection of
this content for, and its use in, training, fine-tuning or evaluating machine
learning and artificial intelligence models, in accordance with Article 4(3) of
Directive (EU) 2019/790 and the national provisions transposing it.

No permission for such use has been granted beyond what the licence in
`LICENSE` grants. This reservation does not change that licence: uses the
licence permits remain permitted on its terms, including its attribution and
share-alike conditions.

Reservation made on 2026-12-02. Requests for permission: contact the
rightsholder through the contact listed in this repository.
