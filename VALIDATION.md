<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# Validation

This checkout's repository foundation is under qualification. Another repository's tests or coverage do not qualify it.

**Not qualified here:**

- any registered record schema;
- any Hamiltonian evolution, trajectory or solver comparison;
- parity with SCPN Quantum Control.

## Maintained scope

The Python repository controls and their dedicated tests are enrolled in:

- Ruff linting and formatting;
- strict mypy;
- native NumPy-style documentation;
- statement and branch coverage.

**Coverage target:** full meaningful coverage of every maintained source file.

**Test surface:** each repository control exposes a public entry point tested on both success and refusal paths.

## Thermal line

`scpn_qc_sim.thermal_line`, run as `scpn-qc-sim thermal-line predict`, predicts the mean thermal photon occupation after each stage of a matched passive line.

**What its tests establish** (`tests/test_thermal_line.py`, `tests/test_command.py`):

- two 20 dB stages reproduce the three-bath solution expanded independently in 50-digit decimal arithmetic, at the source, after the first stage and at the chip, to a relative tolerance of 1e-13;
- the same stages wired in reverse leave more than forty times the occupation at the chip;
- a cold attenuator divides the occupation by its loss, a lossless stage passes it, a stage at the incoming temperature leaves it unchanged, and a 0 K source gives zero;
- the ranges are exact at their bounds: 1 MHz to 1 THz, 0 K to 400 K, 0 dB to 200 dB and 64 stages, with the neighbouring floating-point values refused;
- booleans, text, non-finite numbers and malformed or repeated stage identifiers are refused for their stated reason, and the command then exits 2 without printing a document;
- every prediction satisfies the schema `scpn_qc_sim.passive_line_prediction.v1`, whose packaged copy is byte-identical to the repository's, and a changed prediction does not.

**Limits.** The reference is analytic. No comparison with a measurement is made; that needs calibrated input-referred noise thermometry for the same wiring revision and cooldown.

**Installed artefact.** The preflight builds the wheel offline from the hash-locked environment, installs it in a fresh environment outside the checkout and runs the command from the installed package. It also checks that two builds from separate exports are byte-identical, and that removing or weakening any decision guard of the package makes a test fail.

## Local and CI entry points

- **Environment:** the selected interpreter and hash-locked dependencies in [Contributing](CONTRIBUTING.md).
- **Named make targets:** inspect their declared local scopes only.
- **Full runs:** full `make ci` and `make preflight` belong in CI or in an admitted pre-push environment.
- **Partial preflight:** records omitted checks as not run and never clears whole-repository acceptance.
- **Public CI:** runs on public material only.

## Evidence limits

- **Closed-form models.** A prediction holds only under the model's stated assumptions and says nothing about a particular device.
- **Workflows.** A static workflow policy check is not hosted execution.

**The maintained repository controls do not establish:**

- domain correctness;
- a release or DOI;
- hosted acceptance.
