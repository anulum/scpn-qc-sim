<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — matched passive microwave line
-->

# Thermal photons through a matched passive line

`scpn_qc_sim.thermal_line` predicts the mean thermal photon occupation of one microwave mode after each stage of a passive line, from the source to the chip. It is a closed-form model at a single frequency.

## Run it

Give the frequency, the source temperature and the stages in physical order from source to chip. Each stage takes an identifier, its bath temperature in kelvin and its power loss in decibels:

```sh
scpn-qc-sim thermal-line predict --frequency-hz 5e9 --source-k 300 \
  --stage fourK 4 20 --stage mxc 0.02 20
```

The command prints one JSON document with profile `passive-line.v1`: the assumed inputs, the occupation after each stage and the occupation at the chip. `python -m scpn_qc_sim.thermal_line` with the same arguments prints the same document. The evidence class is always `simulated`.

## The model

A stage with power loss *L* in decibels transmits the fraction η = 10^(−*L*/10) of the incoming occupation and adds (1 − η) times the equilibrium Bose–Einstein occupation of its own bath at the mode frequency. A bath at 0 K contributes no photons. The source starts the line at the equilibrium occupation of its temperature.

The order of the stages matters: the same attenuators wired in reverse leave many more thermal photons at the chip.

## Admitted inputs

- frequency from 1 MHz to 1 THz;
- source and stage temperatures from 0 K to 400 K;
- loss per stage from 0 dB to 200 dB;
- at most 64 stages, each with a unique identifier of 1 to 64 letters, digits, dots, hyphens or underscores, starting with a letter.

A value outside its range, a non-finite number or a repeated identifier is refused: the command exits 2 with the reason on standard error and prints no document.

## Assumptions and limits

The model assumes independent equilibrium baths and matched, passive, single-mode transmission at every stage. Reflections, conductive heat loads, amplifiers and coherent signals need separate models. The caller supplies the cable inventory, the calibration and their provenance; the model does not know whether they describe a real line. A comparison with a facility still requires calibrated input-referred noise thermometry for the same wiring revision and cooldown.
