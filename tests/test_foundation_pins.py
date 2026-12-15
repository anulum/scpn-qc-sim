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
import subprocess
from pathlib import Path

import pytest

import foundation_pins
from command_runner import ChildUnavailableError
from foundation_facts import SAMPLE
from foundation_pins import PinError, holders, main, repin, sha256, stale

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
    _git(root, "-c", "user.name=t", "-c", "user.email=t@invalid", "add", "-A")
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
    return root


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


def test_an_ambiguous_or_cyclic_pin_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refuse a digest shared by two files that now differ, and pins that never settle."""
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
    monkeypatch.setattr(foundation_pins, "MAX_PASSES", 0)
    with pytest.raises(PinError, match="did not settle"):
        repin(root, tracked, {})
    code, report = _report(["--root", str(root), "--write"])
    assert (code, report["status"]) == (2, "refused")


def test_unavailable_inputs_and_invalid_invocations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Report unreadable facts, an unavailable Git and an invalid invocation."""
    assert _report(["--root", str(tmp_path), "--check"])[0] == 3
    assert _report(["--check", "--write"])[0] == 4
    assert _report([])[0] == 4
    root = _checkout(tmp_path / "repo")

    def unavailable(*arguments: object, **keywords: object) -> object:
        raise ChildUnavailableError("git")

    monkeypatch.setattr(foundation_pins, "run_child", unavailable)
    assert _report(["--root", str(root), "--write"])[0] == 3
    monkeypatch.setattr(foundation_pins, "run_child", lambda *a, **k: (128, b""))
    assert _report(["--root", str(root), "--write"])[0] == 3


def test_an_untracked_head_file_has_no_earlier_digest(tmp_path: Path) -> None:
    """Treat a file that is new since HEAD as one without earlier digests."""
    root = _checkout(tmp_path / "repo")
    (root / "tools/new.py").write_text("NEW = 1\n", encoding="utf-8")
    _git(root, "add", "tools/new.py")
    history = foundation_pins._head_digests(root, ["tools/new.py", "tools/holder.py"])
    assert history["tools/new.py"] == set()
    assert len(history["tools/holder.py"]) == 1


def test_the_command_runs_as_its_own_process() -> None:
    """Run the pin check of this checkout as a script, under coverage."""
    import os
    import sys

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
