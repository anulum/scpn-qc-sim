# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — the shared foundation tools are exactly their release
"""Accept the release exactly as released and refuse any edit, gap or malformed manifest."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import check_shared_tools
from check_shared_tools import MANIFEST, check, main, normalised
from foundation_facts import FACTS, SAMPLE

ROOT = Path(__file__).resolve().parents[1]
TOOL = "# SPDX\n2\n3\n4\n5\n6\n# {REPOSITORY_NAME} — a tool\nVALUE = 1\n"


def _release(root: Path, files: dict[str, str] | None = None) -> Path:
    """Write facts, one shared file in the repository's form and a manifest of its release."""
    (root / "tools").mkdir(parents=True)
    (root / "tools/foundation.toml").write_text(SAMPLE, encoding="utf-8")
    (root / "tools/a_tool.py").write_text(
        TOOL.replace("{REPOSITORY_NAME}", "EXAMPLE"), encoding="utf-8"
    )
    digest = hashlib.sha256(TOOL.encode("utf-8")).hexdigest()
    manifest = {
        "release": "0.1.0",
        "source": "example",
        "files": files or {"tools/a_tool.py": digest},
    }
    (root / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    return root


def _report(arguments: list[str]) -> tuple[int, dict[str, object]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    return code, json.loads(stream.getvalue())


def test_this_repository_holds_exactly_its_release() -> None:
    """Pass this checkout's own shared tools against its manifest."""
    code, reasons, release = check(ROOT)
    assert (code, reasons) == (0, [])
    assert release["files"] == len(json.loads((ROOT / MANIFEST).read_text())["files"])
    assert FACTS.name in (ROOT / "tools/check_shared_tools.py").read_text().splitlines()[6]


def test_only_the_header_name_is_the_repository_s_own(tmp_path: Path) -> None:
    """Accept the release in the repository's name; refuse an edit anywhere else."""
    root = _release(tmp_path / "repo")
    assert check(root)[:2] == (0, [])
    path = root / "tools/a_tool.py"
    path.write_text(path.read_text().replace("VALUE = 1", "VALUE = 2"), encoding="utf-8")
    assert check(root)[:2] == (
        2,
        [{"path": "tools/a_tool.py", "code": "shared_file_differs_from_release"}],
    )
    path.write_text(TOOL.replace("{REPOSITORY_NAME}", "OTHER"), encoding="utf-8")
    assert check(root)[0] == 2
    path.unlink()
    assert check(root)[:2] == (2, [{"path": "tools/a_tool.py", "code": "shared_file_missing"}])


def test_a_short_file_is_compared_unchanged() -> None:
    """Leave a file without a seventh header line as it is."""
    assert normalised("one line\n", "EXAMPLE") == "one line\n"


@pytest.mark.parametrize(
    "manifest",
    [
        {"release": "0.1", "source": "s", "files": {"tools/a_tool.py": "0" * 64}},
        {"release": "0.1.0", "source": 1, "files": {"tools/a_tool.py": "0" * 64}},
        {"release": "0.1.0", "source": "s", "files": {}},
        {"release": "0.1.0", "source": "s", "files": {"docs/a.md": "0" * 64}},
        {"release": "0.1.0", "source": "s", "files": {"tools/a_tool.py": "0"}},
        {"release": "0.1.0", "source": "s", "files": {"tools/a_tool.py": "0" * 64}, "extra": 1},
        [],
    ],
)
def test_a_malformed_manifest_is_unavailable(tmp_path: Path, manifest: object) -> None:
    """Refuse a manifest of any other shape than the documented one."""
    root = _release(tmp_path / "repo")
    (root / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    assert check(root)[:2] == (3, [{"path": MANIFEST, "code": "manifest_malformed"}])


def test_unreadable_facts_and_manifest(tmp_path: Path) -> None:
    """Report missing facts, and a manifest that is not JSON, as unavailable."""
    assert check(tmp_path)[0] == 3
    root = _release(tmp_path / "repo")
    (root / MANIFEST).write_text("{", encoding="utf-8")
    assert check(root)[0] == 3


def test_the_command_reports_and_refuses_invalid_invocations(tmp_path: Path) -> None:
    """Report through the command; refuse unknown and malformed arguments."""
    root = _release(tmp_path / "repo")
    code, report = _report(["--root", str(root), "--json"])
    assert (code, report["status"], report["release"]) == (0, "pass", "0.1.0")
    assert _report(["--unknown"])[0] == 4
    assert _report(["--root"])[0] == 4


def test_the_command_runs_as_its_own_process() -> None:
    """Run the check of this checkout as a script, under coverage."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(ROOT / "tools" / "check_shared_tools.py"),
            "--root",
            str(ROOT),
            "--json",
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["gate"] == check_shared_tools.GATE
