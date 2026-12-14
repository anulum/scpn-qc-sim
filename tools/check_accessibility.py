# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — built-site accessibility check
"""Check every page of the built documentation site with axe-core in a headless browser."""

from __future__ import annotations

import argparse
import asyncio
import functools
import json
import os
import sys
import threading
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, TextIO

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

SITE = ".tool-cache/site"
AXE = ".tool-cache/native/bin/axe-core"
TAGS = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa")
MAX_PAGES = 512


@dataclass(frozen=True)
class AccessibilityIssue:
    """Name one accessibility refusal by page and axe rule, without page content.

    Parameters
    ----------
    path : str
        Site-relative page, or a fixed input name.
    code : str
        The axe rule identifier, or an authored diagnostic identifier.
    exit_code : int
        Refusal (2), unavailable input (3), or invalid invocation (4).
    """

    path: str
    code: str
    exit_code: int = 2


@dataclass(frozen=True)
class AccessibilityReport:
    """Retain every page-level WCAG violation found in the built site.

    Parameters
    ----------
    reasons : tuple of AccessibilityIssue
        Every violation or input diagnosis.
    pages : int
        Number of pages checked.
    """

    reasons: tuple[AccessibilityIssue, ...]
    pages: int

    @property
    def exit_code(self) -> int:
        """Return invocation, availability, refusal, then success precedence."""
        return max((issue.exit_code for issue in self.reasons), default=0)

    def as_dict(self) -> dict[str, object]:
        """Return the named report."""
        return {
            "gate": "accessibility",
            "scope": "built_documentation_site",
            "standard": list(TAGS),
            "pages": self.pages,
            "status": {0: "pass", 2: "refused", 3: "unavailable", 4: "invalid"}[self.exit_code],
            "reasons": [{"path": issue.path, "code": issue.code} for issue in self.reasons],
        }


class _QuietHandler(SimpleHTTPRequestHandler):
    """Serve the built site without writing a request log."""

    def log_message(self, format: str, *args: Any) -> None:
        """Discard the request log line; the report names every finding."""


async def _scan(
    base: str, site: Path, pages: list[Path], axe: str, channel: str
) -> set[AccessibilityIssue] | AccessibilityIssue:
    """Run axe-core on every served page; return the violations, or why the browser did not start."""
    async with async_playwright() as playwright:
        try:
            # Chrome places a socket in its temporary directory and a socket path is limited to
            # about 100 bytes, so the browser uses the platform's default temporary directory
            # rather than a caller's long TMPDIR.
            browser = await playwright.chromium.launch(
                channel=channel,
                headless=True,
                env={key: value for key, value in os.environ.items() if key != "TMPDIR"},
            )
        except PlaywrightError:
            return AccessibilityIssue("browser", "browser_unavailable", 3)
        page = await browser.new_page()
        found: set[AccessibilityIssue] = set()
        for html in pages:
            relative = html.relative_to(site).as_posix()
            await page.goto(base + relative)
            await page.add_script_tag(content=axe)
            result = await page.evaluate(
                "async tags => await axe.run(document, {runOnly: {type: 'tag', values: tags}})",
                list(TAGS),
            )
            for violation in result["violations"]:
                found.add(AccessibilityIssue(relative, str(violation["id"])))
        await browser.close()
        return found


def check_accessibility(root: Path, *, channel: str = "chrome") -> AccessibilityReport:
    """Serve the built site on loopback and run axe-core on every page in a headless browser.

    Every WCAG 2.0, 2.1 and 2.2 A or AA violation refuses, whatever its impact.

    Parameters
    ----------
    root : pathlib.Path
        Checkout whose ``.tool-cache/site`` holds the built site and whose selected native
        files hold axe-core.
    channel : str, default "chrome"
        Browser channel; the installed Chrome is used, so no browser is downloaded.

    Returns
    -------
    AccessibilityReport
        One reason per page and violated rule, or an input diagnosis.
    """
    site = root / SITE
    pages = sorted(site.rglob("*.html")) if site.is_dir() else []
    if not pages:
        return AccessibilityReport((AccessibilityIssue(SITE, "site_unavailable", 3),), 0)
    if len(pages) > MAX_PAGES:
        return AccessibilityReport((AccessibilityIssue(SITE, "page_limit_exceeded"),), len(pages))
    try:
        axe = (root / AXE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return AccessibilityReport((AccessibilityIssue(AXE, "axe_unavailable", 3),), len(pages))
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(_QuietHandler, directory=str(site))
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    try:
        outcome = asyncio.run(_scan(base, site, pages, axe, channel))
    finally:
        server.shutdown()
        server.server_close()
    if isinstance(outcome, AccessibilityIssue):
        return AccessibilityReport((outcome,), len(pages))
    reasons = outcome
    return AccessibilityReport(tuple(sorted(reasons, key=lambda x: (x.path, x.code))), len(pages))


def main(argv: list[str] | None = None, *, stdout: TextIO | None = None) -> int:
    """Run the accessibility check over the built site.

    Parameters
    ----------
    argv : list of str or None
        Explicit arguments; None reads the process arguments.
    stdout : typing.TextIO or None
        Report stream; None uses the process standard output.

    Returns
    -------
    int
        Zero when every page passes, 2 for violations, 3 for unavailable input
        and 4 for an invalid invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 4
    report = check_accessibility(args.root.absolute())
    document = report.as_dict()
    text = (
        json.dumps(document, indent=2) if args.json else "Accessibility: " + str(document["status"])
    )
    try:
        output = sys.stdout if stdout is None else stdout
        output.write(text + "\n")
        output.flush()
    except (OSError, ValueError):
        return max(report.exit_code, 3)
    return report.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
