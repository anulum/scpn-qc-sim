# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — pinned digests and sizes of the shared foundation tools
"""Bring pins of a real Git checkout to their fixed point and refuse stale or ambiguous ones."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from foundation_facts import SAMPLE
from foundation_pins import MAX_PASSES, PinError, holders, main, repin, sha256, stale

ROOT = Path(__file__).resolve().parents[1]
GIT = "/usr/bin/git"


def _git(root: Path, *args: str) -> None:
    subprocess.run([GIT, *args], cwd=root, check=True, capture_output=True, timeout=60)


def _checkout(root: Path) -> Path:
    """Commit a receipt, a facts file pinning it and a tool holding the same pin."""
    (root / "tools").mkdir(parents=True)
    receipt = b'{"receipt": 1}\n'
    (root / "workflow-provenance.json").write_bytes(receipt)
    facts = SAMPLE.replace("0" * 64, sha256(receipt)).replace(
        '"workflow-provenance.json" = 1', f'"workflow-provenance.json" = {len(receipt)}'
    )
    (root / "tools/foundation.toml").write_text(facts, encoding="utf-8")
    (root / "tools/holder.py").write_text(f'PIN = "{sha256(receipt)}"\n', encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _commit(root)
    return root


def _commit(root: Path) -> None:
    _git(root, "add", "-A")
    _git(
        root,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-q",
        "-m",
        "fixture",
    )


def _report(arguments: list[str]) -> tuple[int, dict[str, object]]:
    stream = io.StringIO()
    code = main(arguments, output=stream)
    return code, json.loads(stream.getvalue())


def test_this_repository_s_pins_hold() -> None:
    """Report no stale pin in this checkout."""
    assert stale(ROOT) == []


def test_holders_are_tools_tests_receipts_and_facts() -> None:
    """Hold pins only in tools and tests one level deep, the receipts and the facts file."""
    tracked = [
        "tools/a.py",
        "tools/sub/b.py",
        "tests/test_c.py",
        "README.md",
        "dependency-provenance.json",
        "tools/foundation.toml",
        "tools/data.json",
    ]
    assert holders(tracked) == [
        "dependency-provenance.json",
        "tests/test_c.py",
        "tools/a.py",
        "tools/foundation.toml",
    ]


def test_a_changed_receipt_is_pinned_again_everywhere(tmp_path: Path) -> None:
    """Refuse a stale pin and size, then bring both holders and the size to the new receipt."""
    root = _checkout(tmp_path / "repo")
    (root / "workflow-provenance.json").write_bytes(b'{"receipt": 22}\n')
    code, report = _report(["--root", str(root), "--check"])
    assert code == 2
    assert report["reasons"] == [
        {"path": "workflow-provenance.json", "code": "pinned_digest_differs"},
        {"path": "workflow-provenance.json", "code": "pinned_size_differs"},
    ]
    code, report = _report(["--root", str(root), "--write"])
    assert (code, report["status"]) == (0, "pass")
    new = sha256(b'{"receipt": 22}\n')
    assert new in (root / "tools/holder.py").read_text()
    assert new in (root / "tools/foundation.toml").read_text()
    assert '"workflow-provenance.json" = 16' in (root / "tools/foundation.toml").read_text()
    assert _report(["--root", str(root), "--write"])[1]["changes"] == []


def test_a_missing_receipt_is_stale(tmp_path: Path) -> None:
    """Refuse pins of a receipt that no longer exists."""
    root = _checkout(tmp_path / "repo")
    (root / "workflow-provenance.json").unlink()
    assert {item["code"] for item in stale(root)} == {
        "pinned_digest_differs",
        "pinned_size_differs",
    }


def test_an_ambiguous_pin_is_refused(tmp_path: Path) -> None:
    """Refuse a digest that belonged to two files which now differ."""
    root = _checkout(tmp_path / "repo")
    old = sha256(b'{"receipt": 1}\n')
    (root / "tools/twin.json").write_bytes(b'{"receipt": 1}\n')
    (root / "workflow-provenance.json").write_bytes(b'{"receipt": 3}\n')
    tracked = [
        "tools/foundation.toml",
        "tools/holder.py",
        "tools/twin.json",
        "workflow-provenance.json",
    ]
    history = {name: {old} for name in tracked}
    with pytest.raises(PinError, match="belongs to files that now differ"):
        repin(root, tracked, history)


def test_two_files_that_pin_each_other_never_settle(tmp_path: Path) -> None:
    """Refuse a real cycle: each file pins the other, so every new pin changes the file it is in."""
    root = _checkout(tmp_path / "repo")
    first, second = root / "tools/first.py", root / "tools/second.py"
    first.write_text("FIRST = 1\n", encoding="utf-8")
    second.write_text(f'PIN = "{sha256(first.read_bytes())}"\n', encoding="utf-8")
    _commit(root)
    first.write_text(f'PIN = "{sha256(second.read_bytes())}"\n', encoding="utf-8")
    code, report = _report(["--root", str(root), "--write"])
    assert (code, report["status"]) == (2, "refused")
    assert report["reasons"] == [
        {"path": "pins", "code": f"the pins did not settle within {MAX_PASSES} passes"}
    ]


def test_unavailable_inputs_and_invalid_invocations(tmp_path: Path) -> None:
    """Report unreadable facts, a checkout Git cannot enter or read, and an invalid invocation."""
    assert _report(["--root", str(tmp_path), "--check"])[0] == 3
    assert _report(["--check", "--write"])[0] == 4
    assert _report([])[0] == 4
    unavailable = [{"path": "git", "code": "git_unavailable"}]
    code, report = _report(["--root", str(tmp_path / "absent"), "--write"])
    assert (code, report["reasons"]) == (3, unavailable)
    root = _checkout(tmp_path / "repo")
    shutil.rmtree(root / ".git")
    (root / ".git").write_text("gitdir: /nonexistent\n", encoding="utf-8")
    code, report = _report(["--root", str(root), "--write"])
    assert (code, report["reasons"]) == (3, unavailable)


def test_an_untracked_head_file_has_no_earlier_digest(tmp_path: Path) -> None:
    """Leave the pins beside a file that is new since HEAD alone.

    Git shows nothing for such a file at HEAD, and the digest of nothing is a real pin of an empty
    file, so it must not count as an earlier digest of the new one.
    """
    root = _checkout(tmp_path / "repo")
    (root / "tools/new.json").write_text("{}\n", encoding="utf-8")
    digest = sha256((root / "tools/new.json").read_bytes())
    pin = f'NEW = "{digest}"\nEMPTY = "{sha256(b"")}"\n'
    (root / "tools/pins_new.py").write_text(pin, encoding="utf-8")
    _git(root, "add", "tools/new.json", "tools/pins_new.py")
    code, report = _report(["--root", str(root), "--write"])
    assert (code, report["changes"]) == (0, [])
    assert (root / "tools/pins_new.py").read_text(encoding="utf-8") == pin


def test_the_command_runs_as_its_own_process() -> None:
    """Run the pin check of this checkout as a script, under coverage."""
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=tools",
            str(ROOT / "tools" / "foundation_pins.py"),
            "--root",
            str(ROOT),
            "--check",
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "pass"
