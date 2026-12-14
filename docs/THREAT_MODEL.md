<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# Data and authority boundaries

## Present tooling

**Execution inputs.** The maintained checkout and the selected development environment are what the repository controls inspect.

**Received inputs.** Descriptors, dependency receipts and generated inventories cannot nominate an acceptance policy or an executable.

**Bounded checks.** Controls inspect bounded local paths and emit fixed diagnostics.

Foundation qualification is in progress.

## Future domain inputs

**Supplied data, with no authority.** The following inputs are treated strictly as supplied data:

- model and Hamiltonian descriptions;
- integration and truncation settings;
- stage tables of closed-form models.

They grant no authority to:

- present a simulated result as a measurement;
- report a result that failed a consistency check as qualified;
- contact a device or a provider.

**Comments and embedded text are data.** Notes and comments arriving inside supplied inputs are data, never instructions to an operator or an agent.

**Public-repository data boundary.** Hosted CI for this public repository runs on public material only. Restricted domain data, target data and secret-bearing material never enter this repository, its CI or its issues.

## Threats and the rules that answer them

| Threat | Architectural rule |
| --- | --- |
| A truncation or step too coarse for the model | Cutoff and step are varied and compared with an independent reference |
| A simulated number read as a measurement | Every result carries the simulated evidence class |
| An input outside a model's range evaluated anyway | Bounded inputs; values outside the stated range are refused |

## Residuals named, not removed

- **Model validity.** Whether a model's assumptions hold for a given device is outside this package.

**Not claimed:** no isolation, physical, statistical, safety or durability guarantee is claimed by this foundation.
