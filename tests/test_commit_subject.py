# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — commit subject behaviour
"""Exercise the commit-subject check through its public function, its CLI and the configured hook pattern."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from check_commit_subject import check_commit_subject, main

SOURCE = Path(__file__).resolve().parents[1]


def _pattern() -> str:
    """Return the pattern exactly as the commit-msg hook configures it."""
    config = yaml.safe_load((SOURCE / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = [
        h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "conventional-subject"
    ]
    assert len(hooks) == 1 and hooks[0]["stages"] == ["commit-msg"]
    args = hooks[0]["args"]
    assert args[0] == "--pattern"
    return str(args[1])


def _message(tmp_path: Path, text: str | bytes) -> Path:
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return path


@pytest.mark.parametrize(
    "subject",
    [
        "feat: add the first record schema",
        "fix(docs): link the threat model",
        "chore!: drop the preview banner",
        "security: pin the hardening action",
    ],
)
def test_conventional_subjects_pass(tmp_path: Path, subject: str) -> None:
    """Accept typed subjects, with or without a scope and the breaking-change mark."""
    message = _message(tmp_path, subject + "\n\nBody text.\n\nSeat: 0000\n")
    assert check_commit_subject(message, _pattern()).exit_code == 0


@pytest.mark.parametrize(
    "subject",
    [
        "Add the record schema",
        "feat:missing space",
        "Feat: capitalised type",
        "wip: unfinished",
        "feat(): empty",
    ],
)
def test_other_subjects_are_refused(tmp_path: Path, subject: str) -> None:
    """Refuse an untyped, malformed, capitalised, unknown or empty-scope subject."""
    report = check_commit_subject(_message(tmp_path, subject + "\n"), _pattern())
    assert report.as_dict()["reasons"] == [{"path": "message", "code": "subject_not_conventional"}]
    assert report.exit_code == 2


@pytest.mark.parametrize(
    ("content", "code"),
    [
        ("\n\nfeat: late subject\n", "subject_empty"),
        (b"\xff\xfe", "message_not_utf8"),
        (b"f" * 65_537, "message_too_large"),
    ],
)
def test_empty_undecodable_and_oversized_messages_are_refused(
    tmp_path: Path, content: str | bytes, code: str
) -> None:
    """Refuse a message whose first line is empty, that is not UTF-8 or that exceeds the bound."""
    report = check_commit_subject(_message(tmp_path, content), _pattern())
    assert {issue.code for issue in report.reasons} == {code}


def test_unreadable_message_and_invalid_pattern(tmp_path: Path) -> None:
    """Report an unreadable message as unavailable and a broken pattern as invalid."""
    missing = check_commit_subject(tmp_path / "absent", _pattern())
    assert (missing.exit_code, missing.as_dict()["status"]) == (3, "unavailable")
    broken = check_commit_subject(_message(tmp_path, "feat: x\n"), "(")
    assert (broken.exit_code, broken.as_dict()["status"]) == (4, "invalid")


def test_public_cli_and_report_streams(tmp_path: Path) -> None:
    """Exercise the real CLI, its JSON and plain reports, bad arguments and an unusable stream."""
    message = _message(tmp_path, "docs: explain the bus factor\n")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--parallel-mode",
            "--branch",
            "--source=tools",
            str(SOURCE / "tools/check_commit_subject.py"),
            "--pattern",
            _pattern(),
            "--json",
            str(message),
        ],
        cwd=SOURCE,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "pass"
    plain = io.StringIO()
    assert main(["--pattern", _pattern(), str(message)], stdout=plain) == 0
    assert plain.getvalue() == "Commit subject: pass\n"
    assert main(["--help"], stdout=io.StringIO()) == 0
    assert main(["--unknown"], stdout=io.StringIO()) == 4
    closed = io.StringIO()
    closed.close()
    assert main(["--pattern", _pattern(), str(message)], stdout=closed) == 3


def test_plain_install_runs_the_hook_beside_an_existing_commit_msg_hook(tmp_path: Path) -> None:
    """A plain pre-commit install keeps an existing commit-msg hook and runs both on every commit."""
    config = yaml.safe_load((SOURCE / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    assert config["default_install_hook_types"] == ["pre-commit", "commit-msg"]
    assert config["default_stages"] == ["pre-commit"]
    hook = next(
        h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "conventional-subject"
    )
    repository = tmp_path / "repository"
    (repository / "tools").mkdir(parents=True)
    (repository / ".venv/bin").mkdir(parents=True)
    (repository / ".venv/bin/python").symlink_to(sys.executable)
    shutil.copy2(
        SOURCE / "tools/check_commit_subject.py", repository / "tools/check_commit_subject.py"
    )
    stage_probe = {
        "id": "stage-probe",
        "name": "Stage probe",
        "language": "system",
        "always_run": True,
        "pass_filenames": False,
        "entry": "sh -c 'echo ran >> \"$(git rev-parse --git-dir)/stage-probe-runs\"'",
    }
    local = {
        "default_install_hook_types": config["default_install_hook_types"],
        "default_stages": config["default_stages"],
        "repos": [{"repo": "local", "hooks": [hook, stage_probe]}],
    }
    (repository / ".pre-commit-config.yaml").write_text(yaml.safe_dump(local), encoding="utf-8")
    env = {
        **os.environ,
        "PRE_COMMIT_HOME": str(tmp_path / "pre-commit-home"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
    }

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repository), *args],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
            env=env,
        )

    assert git("init", "-q", "-b", "main").returncode == 0
    for key, value in (
        ("user.name", "Hook Test"),
        ("user.email", "hook-test@example.invalid"),
        ("commit.gpgsign", "false"),
    ):
        assert git("config", key, value).returncode == 0
    existing = repository / ".git/hooks/commit-msg"
    existing.write_text(
        '#!/bin/sh\necho ran >> "$(git rev-parse --git-dir)/existing-hook-runs"\n', encoding="utf-8"
    )
    existing.chmod(0o755)
    installed = subprocess.run(
        [sys.executable, "-m", "pre_commit", "install"],
        cwd=repository,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
        env=env,
    )
    assert installed.returncode == 0, installed.stderr
    assert "commit-msg" in installed.stdout
    assert git("add", "-A").returncode == 0
    accepted = git("commit", "-q", "-m", "docs: record the plain install")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    refused = git("commit", "-q", "--allow-empty", "-m", "Record the plain install")
    assert refused.returncode != 0
    assert "Conventional commit subject" in refused.stdout + refused.stderr
    assert (repository / ".git/existing-hook-runs").read_text(encoding="utf-8").splitlines() == [
        "ran",
        "ran",
    ]
    # A hook without stages runs once per commit, at the pre-commit stage, not again at commit-msg.
    assert (repository / ".git/stage-probe-runs").read_text(encoding="utf-8").splitlines() == [
        "ran",
        "ran",
    ]
