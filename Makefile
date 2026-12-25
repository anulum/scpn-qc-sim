# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — repository identity and validation foundation

.PHONY: accessibility docs links licence metadata source-provenance
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

docs: .venv/bin/mkdocs
	.venv/bin/python tools/check_documentation.py --root . --configuration-only --json
	.venv/bin/mkdocs build --strict --clean --config-file mkdocs.yml
	.venv/bin/python tools/check_documentation.py --root . --json

accessibility: docs
	.venv/bin/python tools/check_accessibility.py --root . --json

links: docs
	.tool-cache/native/bin/lychee --offline --include-fragments --no-progress --root-dir $(CURDIR)/.tool-cache/site .tool-cache/site

licence: .venv/bin/reuse
	.venv/bin/reuse --no-multiprocessing lint

metadata: .venv/bin/python
	.venv/bin/python tools/check_repository_metadata.py --root . --json

source-provenance: .venv/bin/python
	.venv/bin/python tools/check_source_provenance.py --root . --json

.PHONY: native-tools native-tools-check

native-tools-check: .venv/bin/python
	.venv/bin/python tools/bootstrap_native_tools.py --root . --json

native-tools: .venv/bin/python .tool-cache/native-downloads/actionlint_1.7.12_linux_amd64.tar.gz .tool-cache/native-downloads/gitleaks_8.30.1_linux_x64.tar.gz .tool-cache/native-downloads/lychee-x86_64-unknown-linux-gnu.tar.gz .tool-cache/native-downloads/lychee_0.24.2_LICENSE-MIT .tool-cache/native-downloads/osv-scanner_2.8.1_linux_amd64 .tool-cache/native-downloads/osv-scanner_2.8.1_LICENSE .tool-cache/native-downloads/vale_3.33.1_Linux_64-bit.tar.gz .tool-cache/native-downloads/axe-core-4.14.1.tgz
	.venv/bin/python tools/bootstrap_native_tools.py --root . --install --json

.tool-cache/native-downloads/actionlint_1.7.12_linux_amd64.tar.gz:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 90 --max-filesize 2353908 --output $@.part https://github.com/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' '8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/gitleaks_8.30.1_linux_x64.tar.gz:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 90 --max-filesize 8230402 --output $@.part https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' '551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/lychee-x86_64-unknown-linux-gnu.tar.gz:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 300 --max-filesize 7626970 --output $@.part https://github.com/lycheeverse/lychee/releases/download/lychee-v0.24.2/lychee-x86_64-unknown-linux-gnu.tar.gz || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' '1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/lychee_0.24.2_LICENSE-MIT:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 300 --max-filesize 1079 --output $@.part https://raw.githubusercontent.com/lycheeverse/lychee/2bba271688c1abb1503097a064e6c3bc1d1b6a9b/LICENSE-MIT || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' '7175e5dd1db3111bbab4e5bafcab2544780452bb6ca8f347b0187446498630d1' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/osv-scanner_2.8.1_linux_amd64:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 300 --max-filesize 62931104 --output $@.part https://github.com/google/osv-scanner/releases/download/v2.8.1/osv-scanner_linux_amd64 || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' '57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/osv-scanner_2.8.1_LICENSE:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 300 --max-filesize 11358 --output $@.part https://raw.githubusercontent.com/google/osv-scanner/1ee9155198d8701459969e99cf07c9520a7f2111/LICENSE || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/vale_3.33.1_Linux_64-bit.tar.gz:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 300 --max-filesize 13979977 --output $@.part https://github.com/errata-ai/vale/releases/download/v3.33.1/vale_3.33.1_Linux_64-bit.tar.gz || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' '72ea3b5b3fd73a06c036e30327feba0d0f90b76bb0921164be389f3feeea6bf1' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.tool-cache/native-downloads/axe-core-4.14.1.tgz:
	mkdir -p .tool-cache/native-downloads
	curl --fail --location --proto '=https' --tlsv1.2 --retry 4 --retry-all-errors --retry-max-time 120 --max-time 300 --max-filesize 708405 --output $@.part https://registry.npmjs.org/axe-core/-/axe-core-4.14.1.tgz || { rm -f -- $@.part; exit 1; }
	printf '%s  %s\n' 'e6b0ce02b84d892e2e33e403485e7f3d6c29e2be6df65daf44d89ba564139745' '$@.part' | sha256sum --check --strict || { rm -f -- $@.part; exit 1; }
	mv $@.part $@

.PHONY: semgrep

SEMGREP_IMAGE := semgrep/semgrep@sha256:6b9720fe4840fd9469f9189ce61a8cfa5ff6200c786e7ef5a822c3ec58f880c8

semgrep:
	docker run --rm --network none --user "$$(id -u):$$(id -g)" -e HOME=/tmp -e SEMGREP_ENABLE_VERSION_CHECK=0 -e SEMGREP_SEND_METRICS=off -v "$(CURDIR)/tools:/src/tools:ro" -v "$(CURDIR)/tests:/src/tests:ro" -v "$(CURDIR)/.semgrep.yml:/src/.semgrep.yml:ro" -w /src $(SEMGREP_IMAGE) semgrep scan --oss-only --config /src/.semgrep.yml --error --metrics off --disable-version-check --quiet tools tests

.PHONY: style

style: .venv/bin/python
	git ls-files -z | xargs -0 .venv/bin/typos --force-exclude
	git ls-files -z '*.yml' '*.yaml' | xargs -0 .venv/bin/yamllint --strict
	git ls-files -z '*.md' | xargs -0 .venv/bin/pymarkdown scan
	git ls-files -z '*.md' | xargs -0 .tool-cache/native/bin/vale --config .vale.ini --no-wrap
	git ls-files -z '*.toml' | xargs -0 .venv/bin/toml-sort --check
	.venv/bin/towncrier build --draft --version check > /dev/null

.PHONY: practice-lanes types-second import-contracts dependency-declarations complexity doctests dead-code-report

practice-lanes: types-second import-contracts dependency-declarations complexity doctests

types-second: .venv/bin/basedpyright
	.venv/bin/basedpyright --warnings

import-contracts: .venv/bin/lint-imports
	PYTHONPATH=src .venv/bin/lint-imports --no-cache

dependency-declarations: .venv/bin/deptry
	.venv/bin/deptry src

complexity: .venv/bin/ruff
	.venv/bin/ruff check --no-cache --select C901 --config lint.mccabe.max-complexity=10 src
	.venv/bin/ruff check --no-cache --select C901 --config lint.mccabe.max-complexity=36 tools tests

doctests: .venv/bin/python
	.venv/bin/python -m pytest -q -p no:randomly -p no:cacheprovider --doctest-modules --basetemp=.tool-cache/doctests src/scpn_qc_sim

dead-code-report: .venv/bin/vulture
	mkdir -p .tool-cache/reports
	.venv/bin/python tools/dead_code_report.py --json > .tool-cache/reports/dead-code.json

.PHONY: dependencies

dependencies: .venv/bin/python
	.venv/bin/python tools/check_dependency_alignment.py --root . --json

.PHONY: workflows inventory preflight ci hook-check source-audit dependency-audits sbom test-ci

workflows: .venv/bin/python
	.venv/bin/python tools/check_workflow_policy.py --root . --json

inventory: .venv/bin/python
	.venv/bin/python tools/check_repository_inventory.py --root . --mode verify --json

preflight: .venv/bin/python
	.venv/bin/python tools/preflight.py --root . --json

ci: preflight

hook-check: .venv/bin/pre-commit
	.venv/bin/pre-commit run --all-files --show-diff-on-failure

dependency-audits: .venv/bin/pip-audit
	.venv/bin/pip-audit --strict --require-hashes --no-deps --disable-pip --cache-dir .tool-cache/pip-audit --progress-spinner off --timeout 15 -r requirements-dev.txt
	.venv/bin/pip-audit --strict --require-hashes --no-deps --disable-pip --cache-dir .tool-cache/pip-audit --progress-spinner off --timeout 15 -r requirements-rejection.txt
	.tool-cache/native/bin/osv-scanner scan source --lockfile requirements.txt:requirements-dev.txt --lockfile requirements.txt:requirements-rejection.txt

source-audit: dependencies source-provenance workflows native-tools-check .venv/bin/bandit .venv/bin/zizmor
	.venv/bin/python tools/preflight_checks.py --root . --check gitleaks --json
	.venv/bin/bandit -r src tools -q
	$(MAKE) semgrep
	.tool-cache/native/bin/actionlint -color -shellcheck=
	.venv/bin/zizmor --offline --no-config --no-ignores --strict-collection .github/workflows
	$(MAKE) dependency-audits

sbom: dependencies .venv/bin/cyclonedx-py .venv/bin/reuse
	mkdir -p .tool-cache/reports
	.venv/bin/cyclonedx-py environment .venv/bin/python --output-reproducible --output-format JSON --output-file .tool-cache/reports/tooling.cdx.json
	.venv/bin/python tools/preflight_checks.py --root . --check source-spdx --json

# The capability tests build, install and mutate outside the checkout. A CI workflow keeps its temporary
# directory inside the checkout's cache, so the test targets take the directory the preflight gives its checks.
OUTSIDE_TMPDIR = $(shell .venv/bin/python -I -c "import sys; sys.path.insert(0, 'tools'); from pathlib import Path; import preflight_checks; print(preflight_checks.outside_temporary_directory(Path('.').resolve()))")

test-ci: .venv/bin/python
	mkdir -p .tool-cache/ci-coverage .tool-cache/reports
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage erase
	TMPDIR="$(OUTSIDE_TMPDIR)" COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage run --branch --parallel-mode -m pytest -q --basetemp=.tool-cache/ci-tests
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage combine .tool-cache/ci-coverage
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage report --fail-under=100
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage json -o .tool-cache/reports/coverage.json

.PHONY: ci-checks shard-plan test-shard shard-combine shard-record

SHARD_COUNT := 4

ci-checks: .venv/bin/python
	mkdir -p .tool-cache/checks-report
	.venv/bin/python tools/preflight.py --root . --profile implemented-capability --without-tests --json | tee .tool-cache/checks-report/preflight.json

shard-plan: .venv/bin/python
	.venv/bin/python tools/ci_shards.py verify-matrix --root . --count $(SHARD_COUNT)
	.venv/bin/python tools/ci_shards.py plan --root . --count $(SHARD_COUNT) --timings .tool-cache/shard-timings/coverage.json --output .tool-cache/shard-plan

test-shard: .venv/bin/python docs
	.venv/bin/python tools/ci_shards.py verify --root . --plan .tool-cache/shard-plan --shard "$(SHARD)"
	mkdir -p .tool-cache/shard-report/coverage
	COVERAGE_FILE=$(CURDIR)/.tool-cache/shard-report/coverage/data .venv/bin/python -m coverage erase
	TMPDIR="$(OUTSIDE_TMPDIR)" COVERAGE_FILE=$(CURDIR)/.tool-cache/shard-report/coverage/data .venv/bin/python -m coverage run --branch --parallel-mode -m pytest -q -p shard_observations --shard-observations=.tool-cache/shard-report/observations.jsonl --basetemp=.tool-cache/ci-tests $$(cat .tool-cache/shard-plan/shard-$(SHARD).txt)

shard-combine: .venv/bin/python
	.venv/bin/python tools/ci_shards.py combine --root . --plan .tool-cache/shard-plan --reports .tool-cache/shard-reports --checks .tool-cache/checks-report/preflight.json --run-id "$(RUN_ID)" --attempt "$(RUN_ATTEMPT)"
	mkdir -p .tool-cache/ci-coverage .tool-cache/reports
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage erase
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage combine .tool-cache/shard-reports/shard-report-$(RUN_ID)-$(RUN_ATTEMPT)-*/coverage
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage report --fail-under=100
	COVERAGE_FILE=$(CURDIR)/.tool-cache/ci-coverage/data .venv/bin/python -m coverage json -o .tool-cache/reports/coverage.json

shard-record: .venv/bin/python
	.venv/bin/python tools/ci_shards.py record --root . --plan .tool-cache/shard-plan --reports .tool-cache/shard-reports --run-id "$(RUN_ID)" --attempt "$(RUN_ATTEMPT)" --output .tool-cache/shard-timings/coverage.json

.PHONY: release-check release-build

# The release workflow runs these on a pushed tag: the tag must name the final version of a
# commit on main, and the wheel is built twice from the index, checked against its boundary
# and delivered alone into dist/ only when both builds are byte-identical.
# The builds need a temporary directory outside the checkout, which the workflow's own is not.
release-check: .venv/bin/python
	.venv/bin/python tools/release_check.py --json

release-build: .venv/bin/python
	TMPDIR="$(OUTSIDE_TMPDIR)" .venv/bin/python tools/wheel_boundary.py --json
	TMPDIR="$(OUTSIDE_TMPDIR)" .venv/bin/python tools/repro_build.py --json --dist dist
