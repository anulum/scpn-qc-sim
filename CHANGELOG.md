<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
SCPN-QC-SIM — repository foundation
-->

# Changelog

<!-- towncrier release notes start -->

## [Unreleased] - 2026-12-02

### Added

- The tests of the repository tools and of the entry points no longer replace a function, a stream or a program. They
  run the real tools on real repositories, packages, file names and processes with one thing broken: a project that
  does not build, install or import, an index Git cannot read, two files that pin each other, a mutant that does not
  compile. The installed-wheel check takes the time limit of one installed process as a parameter, and every test a
  reviewed equivalent mutant cites must exist. The shared foundation tools are release 0.2.2, whose release workflow
  contract now has its own test.
- Release workflow. A pushed tag `v<version>` builds the wheel without any credential, after `make release-check`
  confirms the tag names the final version of a commit on `main`; `make release-build` checks the wheel boundary and
  delivers the wheel only when two independent builds are byte-identical. The publishing job runs in the protected
  `pypi` environment and uploads exactly that wheel with trusted publishing and attestations. The shared foundation
  tools 0.2.1 hold the workflow to its exact contract, required in every repository that defines a distribution.
- The reproducible-wheel tests use real Git repositories, real builds and real processes in place of replaced
  functions: a build that records its own path, one that fails, an index of links only and a closed report stream.
- Repository foundation at architecture-only maturity: identity and legal texts, governance, architecture and threat model, native documentation, the seven repository validation controls, the single process launcher and seven bounded workflows. It replaces the construction preview of 2026-12-02.
- Four planned record schemas, declared by name only; none is registered or qualified.
- CI runs the tests in four duration-balanced shards beside the repository checks. A plan job assigns every test module to exactly one shard, longest first, from the durations recorded on main; a combine job states full acceptance only after it verifies that each shard ran exactly its planned modules, each test once, with no failure or skip, and that the shards' raw coverage combines to 100 %.
- Each test shard's observations open with the interpreter profile: the optimisation level, pytest's assertion mode, the Python and pytest versions and the loaded plugins. The combine job refuses a missing, malformed, optimised, non-rewriting or disagreeing profile.
- The Scorecard workflow publishes its result to the OpenSSF Scorecard service from one job, the single exception to the read-only workflow rule: it holds an identity token besides read access to the contents.
- The first implemented capability, the passive line model `scpn_qc_sim.thermal_line`, run as `scpn-qc-sim thermal-line predict`. It predicts the mean thermal photon occupation after each stage of a matched passive microwave line at one frequency and refuses values outside its stated ranges. The model keeps its arguments, its prediction bytes and its module invocation. The prediction schema `scpn_qc_sim.passive_line_prediction.v1` is qualified, and the repository moves to computational-prototype maturity.
- Three preflight checks at the installed-artefact boundary: an offline wheel build installed and exercised outside the checkout, a two-export reproducible-build comparison, and guard mutation of the package against hand-written expectations.

### Fixed

- The thermal line command names a stage temperature or loss that is no number with a fixed reason.

### Changed

- `NOTICE.md` and `README.md` date the text and data mining reservation 14 December 2026, the day it was first
  stated in this repository.
- The development locks take `pymdown-extensions` 14.1 (GHSA-f37v-jhx3-fwrv, GHSA-rqp6-q632-qw36,
  GHSA-prvm-5m5m-wh9v, GHSA-w87c-rh4m-rw6g), `coverage` 7.18.1, `tomlrt` 2.4.1, `types-Markdown` 3.11.5.20261229,
  `types-PyYAML` 6.0.12.20261230, `types-jsonschema` 4.26.0.20261230, `python-debian` 1.2.0, `zizmor` 1.34.0 and
  `webcolors` 26.12.1.
- Each dependency edge in `dependency-provenance.json` names the version that the lock selects; a test compares them.
- The wheel holds `NOTICE.md`.
- The offline link check opens `index.html` for an address that ends in a folder.
- A child process that gets no input reads an empty one instead of the input of the caller.
- `repository-domain.json` and its schema no longer hold the field `validation_profile`.
- Time limits of the tests and of the repository checks are at least 300 and 600 seconds.
- The development tools, the workflow actions and the native tools move to their newest compatible releases, among them
  uv 0.14.0, ruff 0.17.8, mypy 2.5.0, Vale 3.33.1, OSV-Scanner 2.8.1 and CodeQL 2.27.7. The development environment
  uses CPython 3.13.18; the supported range is unchanged. The shared foundation tools are release 0.3.1. Vale 3.33.1
  also reports matches that releases since 3.30.0 could miss.
- The CodeQL workflow compares the bundle it downloads with the byte count in the receipt. A test binds the download to
  the version, the digest and the byte count of the receipt.
- The licence texts of lychee and OSV-Scanner, which their releases leave out, lie in `tools/native-licences` and are no
  longer downloaded. Digest and size are checked as before.
- Every pinned download is repeated up to eight times over about four minutes after a server fault or a broken connection.
  Digest and size are checked as before.
- Dependabot opens no version pull requests here. Its alerts stay enabled.
- The source-provenance check accepts headers and sidecar records that end in any year from 2026 to the current UTC
  year, the same year in both copyright lines. Before, it accepted only 2026.
- Guard mutation removes a guard condition that spans several lines inside parentheses, so the mutant
  stays valid code and keeps every line in place. The validation documentation now states that skips
  and expected failures beside a passing call are part of the reference, and that the module digest is
  taken from the file at the end of the run, not from the code the import executed.
- Guard mutation v2. Each mutant changes one token in place, so comment and layout edits are never
  mutants. The run reads the committed index and fails when the checkout differs or changes. The
  unmutated reference records every collected and deselected test, each phase outcome, the plugins
  registered and active at every phase, each by its class or module, and the imported module digest.
  A mutant is killed only by a test call failure with everything else unchanged. Skips, expected
  failures, rewritten reports and plugins that come, go or change definition are errors, never kills.
  Allowlist entries carry the module and mutant digests.
- The receipt-pinning tools (workflow rules, dependency alignment, native tool bootstrap) are now one shared
  release, identical in every foundation; this repository's own data moved to `tools/foundation.toml`. Two new
  preflight checks prove that the shared files are exactly their release (`shared-tools`) and that every pinned
  receipt digest and size holds (`foundation-pins`); pins are brought to their fixed point by the repository's own
  `tools/foundation_pins.py`.
- Combining the CI test shards now requires complete evidence for every case. Each shard records the options
  that could narrow its run, every collected case and its exit status. The combine and record jobs refuse a shard
  that did not finish cleanly or ran with a deselection, keyword, marker, last-failed, failed-first or
  maximum-failure option, and any collected case without exactly one passed setup, call and teardown in that
  order, as well as a phase of a case that was not collected. The checks report must state pass, check_passed and
  exit code zero for every check, and only the tests may be deferred to the shards. Previously a missing case, a
  missing teardown, swapped phases or a check that contradicted itself could still combine to 100 % coverage.
- Guard mutation is requalified. Every tracked source module is discovered, and a guarded module
  missing from the expectations, or listed twice, is refused. Each test selection must pass unmutated
  on its own before its mutants run. A mutant counts as killed only when a test call that passed
  unmutated fails with the same collection and every other phase unchanged; a setup or teardown
  failure, a new skip or a changed collection is an error, never a kill. The tests run in fixed
  order. Planted controls for each of these cases fail the earlier rule and pass the new one.
- The implemented capability is checked by the practice lanes of the repository standard: a second strict
  type checker, an exhaustive import-layer contract, declared dependencies, complexity ceilings, doctests
  of every public module, a test suite in random order with every warning an error, and a dead-code report
  for review. Each blocking lane is a make target and a preflight check, and a test plants one violation
  per lane.
- `predict_occupation` accepts any value as a stage identifier in its signature, as it already did at run
  time: the identifier is checked and a value that is not a valid name is refused. Its stage and line results
  are built with their typed constructors.
- `src` joins every code gate: Ruff, formatting, strict mypy, Bandit, the hooks, the documentation renderer, coverage and the CodeQL analysis scope. The descriptor schema gains a closed capability entry and the monotone maturity invariant, the inventory grounds each capability in tracked files, and preflight reports the requirement set that applies.
- Development tools move to ruff 0.17.7, playwright 1.66.0, types-Markdown 3.11.4.20261206, types-PyYAML
  6.0.12.20261206 and uv 0.13.14, in the direct pins, the hash lock and the dependency receipt. CI selects uv
  0.13.14 by its release digest, the development container starts from the image of that release, and CodeQL
  runs `github/codeql-action` v4.39.6 by commit. The workflow receipt records each selection.
- The brand marks take version 2 of the shared brand kit: the ANULUM company logo, the Fortis Studio logo and the PNG marks in `docs/assets/brand/` carry the shared house metadata set and name no editing tool; their decoded pixels are unchanged. The ANULUM logo, the Fortis Studio logo and the ANULUM company logo are now licensed under LicenseRef-Owner-Supplied-Emblem, like the other brand marks.
