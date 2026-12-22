# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — accessibility behaviour
"""Run the accessibility check on real fixture sites and on the built site, in the installed Chrome."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from check_accessibility import AXE, MAX_PAGES, SITE, AccessibilityIssue, main
from check_accessibility import check_accessibility as run_check

SOURCE = Path(__file__).resolve().parents[1]
CLEAN = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Clean</title></head>'
    "<body><main><h1>Clean</h1><p>Text.</p></main></body></html>"
)
UNLABELLED = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Image</title></head>'
    '<body><main><h1>Image</h1><img src="missing.png"></main></body></html>'
)


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """Supply a checkout with the selected axe-core file and an empty site directory."""
    root = tmp_path / "checkout"
    (root / SITE).mkdir(parents=True)
    (root / AXE).parent.mkdir(parents=True)
    shutil.copyfile(SOURCE / AXE, root / AXE)
    return root


def _page(root: Path, name: str, html: str) -> None:
    path = root / SITE / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")


def test_clean_page_passes_and_violation_refuses_by_page_and_rule(checkout: Path) -> None:
    """A clean page passes; an image without a text alternative refuses on its own page."""
    _page(checkout, "index.html", CLEAN)
    report = run_check(checkout)
    assert (report.exit_code, report.pages) == (0, 1)
    _page(checkout, "nested/image.html", UNLABELLED)
    refused = run_check(checkout)
    assert refused.exit_code == 2 and refused.as_dict()["status"] == "refused"
    assert AccessibilityIssue("nested/image.html", "image-alt") in refused.reasons
    assert all(reason.path == "nested/image.html" for reason in refused.reasons)


def test_missing_inputs_and_browser_are_unavailable(checkout: Path, tmp_path: Path) -> None:
    """A missing site, a missing axe-core and an unusable browser channel each report unavailable."""
    assert run_check(tmp_path / "absent").as_dict()["reasons"] == [
        {"path": SITE, "code": "site_unavailable"}
    ]
    _page(checkout, "index.html", CLEAN)
    assert run_check(checkout, channel="no-such-channel").as_dict()["reasons"] == [
        {"path": "browser", "code": "browser_unavailable"}
    ]
    (checkout / AXE).unlink()
    report = run_check(checkout)
    assert (report.exit_code, report.as_dict()["reasons"]) == (
        3,
        [{"path": AXE, "code": "axe_unavailable"}],
    )


def test_a_long_caller_temporary_directory_does_not_stop_the_browser(
    checkout: Path, tmp_path: Path
) -> None:
    """The browser starts even when the caller's TMPDIR is longer than a socket path may be."""
    long = tmp_path / ("t" * 60) / ("m" * 60) / ("p" * 60)
    long.mkdir(parents=True)
    _page(checkout, "index.html", CLEAN)
    result = subprocess.run(
        [
            sys.executable,
            str(SOURCE / "tools" / "check_accessibility.py"),
            "--root",
            str(checkout),
            "--json",
        ],
        cwd=SOURCE,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(long)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "pass"


def test_page_limit_refuses_before_any_browser_starts(checkout: Path) -> None:
    """A site one page above the bound refuses without serving it; its missing axe-core is never read."""
    for number in range(MAX_PAGES + 1):
        _page(checkout, f"{number}.html", CLEAN)
    (checkout / AXE).unlink()
    assert run_check(checkout).as_dict()["reasons"] == [
        {"path": SITE, "code": "page_limit_exceeded"}
    ]
    (checkout / SITE / "0.html").unlink()
    assert run_check(checkout).as_dict()["reasons"] == [{"path": AXE, "code": "axe_unavailable"}]


def test_the_built_site_passes() -> None:
    """Every page of the real built documentation site meets WCAG 2.2 A and AA as axe-core checks it."""
    report = run_check(SOURCE)
    assert report.pages > 0
    assert report.exit_code == 0, report.as_dict()


def test_public_cli_and_report_streams(checkout: Path) -> None:
    """Exercise the real CLI, JSON and plain output, bad arguments and an unusable stream."""
    _page(checkout, "index.html", CLEAN)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--parallel-mode",
            "--branch",
            "--source=tools",
            str(SOURCE / "tools/check_accessibility.py"),
            "--root",
            str(checkout),
            "--json",
        ],
        cwd=SOURCE,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "pass"
    plain = io.StringIO()
    assert main(["--root", str(checkout)], stdout=plain) == 0
    assert plain.getvalue() == "Accessibility: pass\n"
    assert main(["--help"], stdout=io.StringIO()) == 0
    assert main(["--unknown"], stdout=io.StringIO()) == 4
    closed = io.StringIO()
    closed.close()
    assert main(["--root", str(checkout)], stdout=closed) == 3
