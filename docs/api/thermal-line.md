<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — thermal line reference
-->

# Thermal line

`scpn_qc_sim.thermal_line` propagates the mean thermal photon occupation of one mode through a source-to-chip sequence of matched passive stages.

```text
scpn-qc-sim thermal-line predict --frequency-hz HZ --source-k K [--stage ID K DB ...]
```

The prediction has profile `passive-line.v1`: the frequency and source temperature as read, the source occupation, one entry per stage with its occupation, and the occupation at the chip. Its structure is the JSON Schema `scpn_qc_sim.passive_line_prediction.v1`, hosted in `schemas/` and packaged with the module. The [guide](../thermal-line.md) states the model, its admitted inputs and its assumptions.

**Limits.** The result is simulated evidence about a model with independent equilibrium baths and matched passive transmission. It is not a measurement and says nothing about a particular line.

::: scpn_qc_sim.thermal_line
