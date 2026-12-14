# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — Semgrep contract and rules
"""Hold the Semgrep run to its pinned, offline contract and run the local rules on real fixtures."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

SOURCE = Path(__file__).resolve().parents[1]
RULE_IDS = {
    "no-shell-true",
    "no-eval-or-exec",
    "no-unsafe-yaml-load",
    "no-pickle",
    "no-insecure-temp-name",
    "no-os-system",
}


def _image() -> str:
    match = re.search(
        r"^SEMGREP_IMAGE := (\S+)$", (SOURCE / "Makefile").read_text(encoding="utf-8"), re.M
    )
    assert match is not None
    return match.group(1)


def test_semgrep_target_is_pinned_offline_and_read_only() -> None:
    """The image is selected by digest and the container has no network and only read-only inputs."""
    assert re.fullmatch(r"semgrep/semgrep@sha256:[0-9a-f]{64}", _image())
    recipe = (
        (SOURCE / "Makefile")
        .read_text(encoding="utf-8")
        .split("\nsemgrep:", 1)[1]
        .split("\n\n", 1)[0]
    )
    assert "--network none" in recipe and "--metrics off" in recipe and "--error" in recipe
    assert all(mount.endswith(":ro") for mount in re.findall(r'-v "([^"]+)"', recipe))


def test_rules_are_local_and_blocking() -> None:
    """Every rule is local, Python-only and at error severity; no registry configuration is used."""
    rules = yaml.safe_load((SOURCE / ".semgrep.yml").read_text(encoding="utf-8"))["rules"]
    assert {rule["id"] for rule in rules} == RULE_IDS
    assert all(rule["severity"] == "ERROR" and rule["languages"] == ["python"] for rule in rules)


def test_rules_refuse_each_planted_pattern_and_admit_the_safe_forms(tmp_path: Path) -> None:
    """Run the pinned container offline on one unsafe and one safe fixture and compare the findings."""
    (tmp_path / "unsafe.py").write_text(
        "import os, pickle, subprocess, tempfile, yaml\n"
        'subprocess.run("ls", shell=True)\n'
        'eval("1")\n'
        'yaml.load("a: 1")\n'
        'pickle.loads(b"")\n'
        "tempfile.mktemp()\n"
        'os.system("ls")\n',
        encoding="utf-8",
    )
    (tmp_path / "safe.py").write_text(
        "import subprocess, tempfile, yaml\n"
        'subprocess.run(["ls"], check=False)\n'
        'yaml.load("a: 1", Loader=yaml.SafeLoader)\n'
        "tempfile.mkstemp()\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "-e",
            "HOME=/tmp",
            "-e",
            "SEMGREP_SEND_METRICS=off",
            "-v",
            f"{tmp_path}:/src/fixtures:ro",
            "-v",
            f"{SOURCE / '.semgrep.yml'}:/src/.semgrep.yml:ro",
            "-w",
            "/src",
            _image(),
            "semgrep",
            "scan",
            "--oss-only",
            "--config",
            "/src/.semgrep.yml",
            "--error",
            "--metrics",
            "off",
            "--disable-version-check",
            "--json",
            "fixtures",
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    findings = json.loads(result.stdout)["results"]
    assert {Path(f["path"]).name for f in findings} == {"unsafe.py"}
    assert {f["check_id"].rsplit(".", 1)[-1] for f in findings} == RULE_IDS
