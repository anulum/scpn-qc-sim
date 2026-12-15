# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — practice lane tests
"""Every blocking practice lane refuses a planted violation and accepts the corrected code.

Each test runs the lane's real tool from the repository environment, with the repository's own
setting where one exists, on a small temporary package. A lane whose tool or setting accepts
everything therefore fails this module.
"""

from __future__ import annotations

import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".venv" / "bin"
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
MAKEFILE = (ROOT / "Makefile").read_text(encoding="utf-8")


def _run(arguments: list[str], cwd: Path, **environment: str) -> subprocess.CompletedProcess[str]:
    # No bytecode cache: a test rewrites a module within the same second, and a cached copy would be reused.
    env = {
        "PATH": f"{BIN}:/usr/bin:/bin",
        "HOME": str(cwd),
        "PYTHONDONTWRITEBYTECODE": "1",
        **environment,
    }
    return subprocess.run(
        arguments, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=300
    )


def _package(tmp_path: Path, modules: dict[str, str]) -> Path:
    package = tmp_path / "lanepkg"
    package.mkdir()
    (package / "__init__.py").write_text('"""Planted package."""\n', encoding="utf-8")
    for name, text in modules.items():
        (package / f"{name}.py").write_text(text, encoding="utf-8")
    return package


def _branches(count: int) -> str:
    body = "".join(
        f"    if value == {index}:\n        return {index}\n" for index in range(count - 1)
    )
    return f'def chosen(value: int) -> int:\n    """Return a branch."""\n{body}    return -1\n'


def test_the_package_ceiling_is_ten() -> None:
    """The Makefile holds the design's package ceiling of ten."""
    assert re.findall(r"max-complexity=(\d+) src\n", MAKEFILE) == ["10"]


def test_complexity_lane_refuses_a_function_above_the_ceiling(tmp_path: Path) -> None:
    """The McCabe rule with the package ceiling refuses ceiling + 1 and accepts the ceiling."""
    ceiling = int(re.findall(r"max-complexity=(\d+) src\n", MAKEFILE)[0])
    command = [
        str(BIN / "ruff"),
        "check",
        "--no-cache",
        "--select",
        "C901",
        "--config",
        f"lint.mccabe.max-complexity={ceiling}",
        "module.py",
    ]
    (tmp_path / "module.py").write_text(_branches(ceiling + 1), encoding="utf-8")
    refused = _run(command, tmp_path)
    assert refused.returncode == 1
    assert "C901" in refused.stdout
    (tmp_path / "module.py").write_text(_branches(ceiling), encoding="utf-8")
    assert _run(command, tmp_path).returncode == 0


def test_second_type_checker_refuses_an_untyped_function(tmp_path: Path) -> None:
    """The second type checker in the repository's mode refuses a function without annotations."""
    settings = dict(PYPROJECT["tool"]["basedpyright"])
    assert settings["typeCheckingMode"] == "strict"
    _package(tmp_path, {"module": 'def twice(value):\n    """Double."""\n    return value * 2\n'})
    config = {key: settings[key] for key in ("pythonVersion", "pythonPlatform", "typeCheckingMode")}
    (tmp_path / "pyproject.toml").write_text(
        "[tool.basedpyright]\n" + "".join(f'{key} = "{value}"\n' for key, value in config.items()),
        encoding="utf-8",
    )
    refused = _run([str(BIN / "basedpyright"), "lanepkg"], tmp_path)
    assert refused.returncode == 1
    assert "reportMissingParameterType" in refused.stdout
    (tmp_path / "lanepkg" / "module.py").write_text(
        'def twice(value: int) -> int:\n    """Double."""\n    return value * 2\n', encoding="utf-8"
    )
    assert _run([str(BIN / "basedpyright"), "lanepkg"], tmp_path).returncode == 0


def _contract(tmp_path: Path, layers: list[str]) -> Path:
    contract = PYPROJECT["tool"]["importlinter"]["contracts"][0]
    assert (contract["type"], contract["exhaustive"], contract["layers"][0]) == (
        "layers",
        True,
        "command",
    )
    quoted = ", ".join(f'"{layer}"' for layer in layers)
    path = tmp_path / "contract.toml"
    path.write_text(
        '[tool.importlinter]\nroot_package = "lanepkg"\n\n[[tool.importlinter.contracts]]\n'
        f'name = "planted"\ntype = "layers"\ncontainers = ["lanepkg"]\nexhaustive = true\nlayers = [{quoted}]\n',
        encoding="utf-8",
    )
    return path


def test_import_contract_refuses_a_reversed_import(tmp_path: Path) -> None:
    """A capability that imports the command breaks the layers contract."""
    package = _package(tmp_path, {"command": "from lanepkg import capability\n", "capability": ""})
    contract = _contract(tmp_path, ["command", "capability"])
    command = [str(BIN / "lint-imports"), "--config", str(contract), "--no-cache"]
    assert _run(command, tmp_path, PYTHONPATH=str(tmp_path)).returncode == 0
    (package / "capability.py").write_text("from lanepkg import command\n", encoding="utf-8")
    refused = _run(command, tmp_path, PYTHONPATH=str(tmp_path))
    assert refused.returncode == 1
    assert "BROKEN" in refused.stdout


def test_import_contract_refuses_an_undeclared_module(tmp_path: Path) -> None:
    """The contract is exhaustive: a new module outside every layer breaks it."""
    _package(
        tmp_path, {"command": "from lanepkg import capability\n", "capability": "", "extra": ""}
    )
    contract = _contract(tmp_path, ["command", "capability"])
    refused = _run(
        [str(BIN / "lint-imports"), "--config", str(contract), "--no-cache"],
        tmp_path,
        PYTHONPATH=str(tmp_path),
    )
    assert refused.returncode == 1
    assert "lanepkg.extra" in refused.stdout


def test_dependency_declarations_refuse_an_undeclared_import(tmp_path: Path) -> None:
    """An import of an installed distribution that the project does not declare is refused."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "lanepkg"\nversion = "0"\ndependencies = []\n\n'
        '[tool.deptry]\nknown_first_party = ["lanepkg"]\n',
        encoding="utf-8",
    )
    package = _package(tmp_path, {"module": "import json\n"})
    assert _run([str(BIN / "deptry"), "lanepkg"], tmp_path).returncode == 0
    (package / "module.py").write_text("import jsonschema\n", encoding="utf-8")
    refused = _run([str(BIN / "deptry"), "lanepkg"], tmp_path)
    assert refused.returncode == 1
    assert "jsonschema" in refused.stdout + refused.stderr


def test_doctest_lane_refuses_a_wrong_example(tmp_path: Path) -> None:
    """A documented example whose output is wrong fails the doctest run."""
    package = _package(
        tmp_path,
        {
            "module": 'def one() -> int:\n    """One.\n\n    >>> one()\n    1\n    """\n    return 1\n'
        },
    )
    command = [
        str(BIN / "python"),
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:randomly",
        "-p",
        "no:cacheprovider",
        "--doctest-modules",
        str(package),
    ]
    assert _run(command, tmp_path).returncode == 0
    (package / "module.py").write_text(
        'def one() -> int:\n    """One.\n\n    >>> one()\n    2\n    """\n    return 1\n',
        encoding="utf-8",
    )
    assert _run(command, tmp_path).returncode == 1


def test_the_package_documents_examples_for_every_public_module() -> None:
    """Every public module of the package carries at least one runnable example."""
    package = next(p for p in (ROOT / "src").iterdir() if (p / "__init__.py").is_file())
    modules = [p for p in package.glob("*.py") if not p.name.startswith("_")]
    assert modules
    for module in modules:
        assert ">>> " in module.read_text(encoding="utf-8"), module.name


def test_random_order_is_active_in_this_run(pytestconfig: pytest.Config) -> None:
    """pytest-randomly is loaded for the suite unless a run disables it on purpose."""
    disabled = "no:randomly" in os.environ.get("PYTEST_ADDOPTS", "")
    assert pytestconfig.pluginmanager.hasplugin("randomly") or disabled
