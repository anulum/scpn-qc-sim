# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — selected native executable bootstrap
"""Install and verify source-selected native tool files without executing them."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TextIO, cast

from foundation_facts import FACTS

PROVENANCE_SHA256 = FACTS.pin("native-tool-provenance.json")


@dataclass(frozen=True)
class NativeTool:
    """Name one selected native tool and the exact files it installs.

    Parameters
    ----------
    name : str
        Executable name under ``.tool-cache/native/bin``.
    archive : str
        Downloaded file: a gzip tar archive, or the executable itself.
    archive_size : int
        Exact size of the downloaded file in bytes.
    archive_sha256 : str
        Selected SHA-256 digest of the downloaded file.
    binary_member : str
        Archive member of the executable; empty when the download is the executable.
    binary_size : int
        Exact size of the installed executable in bytes.
    binary_sha256 : str
        Selected SHA-256 digest of the installed executable.
    licence : str
        Installed licence file name, also its archive member when it is in the archive.
    licence_size : int
        Exact size of the licence text in bytes.
    licence_sha256 : str
        Selected SHA-256 digest of the licence text.
    licence_download : str
        Separately downloaded licence file; empty when the licence is an archive member.
    """

    name: str
    archive: str
    archive_size: int
    archive_sha256: str
    binary_member: str
    binary_size: int
    binary_sha256: str
    licence: str
    licence_size: int
    licence_sha256: str
    licence_download: str = ""


TOOLS: tuple[NativeTool, ...] = (
    NativeTool(
        "actionlint",
        "actionlint_1.7.12_linux_amd64.tar.gz",
        2353908,
        "8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8",
        "actionlint",
        6074530,
        "c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4",
        "LICENSE.txt",
        1067,
        "03a26b06d224380a02bf100e05fff3b2dfc71b14d4e2fa685ec9963a87563c22",
    ),
    NativeTool(
        "gitleaks",
        "gitleaks_8.30.1_linux_x64.tar.gz",
        8230402,
        "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
        "gitleaks",
        21958840,
        "88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509",
        "LICENSE",
        1069,
        "e3884b252b3bfc045e55be43a34d1e80da070bc6f804ac95bf4660e97d62ebc6",
    ),
    NativeTool(
        "lychee",
        "lychee-x86_64-unknown-linux-gnu.tar.gz",
        7626970,
        "1f4e0ef7f6554a6ed33dd7ac144fb2e1bbed98598e7af973042fc5cd43951c9a",
        "lychee-x86_64-unknown-linux-gnu/lychee",
        19827680,
        "87e6e75195df5753f08c53b5c0a13694b8328edd8df009914ae9e29b5000162d",
        "LICENSE-MIT",
        1079,
        "7175e5dd1db3111bbab4e5bafcab2544780452bb6ca8f347b0187446498630d1",
        "lychee_0.24.2_LICENSE-MIT",
    ),
    NativeTool(
        "osv-scanner",
        "osv-scanner_2.8.1_linux_amd64",
        62931104,
        "57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f",
        "",
        62931104,
        "57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f",
        "LICENSE",
        11358,
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        "osv-scanner_2.8.1_LICENSE",
    ),
    NativeTool(
        "vale",
        "vale_3.33.1_Linux_64-bit.tar.gz",
        13979977,
        "72ea3b5b3fd73a06c036e30327feba0d0f90b76bb0921164be389f3feeea6bf1",
        "vale",
        32968864,
        "5d0bdcb875d7e50d332ac533ee0140c1a7a498a6673646196951f9c343f7746b",
        "LICENSE",
        1068,
        "29a16197c8d01cafcacbd9c1774b66b28d7c0f15a6aceed88e4e8068ea398470",
    ),
    NativeTool(
        "axe-core",
        "axe-core-4.14.1.tgz",
        708405,
        "e6b0ce02b84d892e2e33e403485e7f3d6c29e2be6df65daf44d89ba564139745",
        "package/axe.min.js",
        653780,
        "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c",
        "package/LICENSE",
        15921,
        "af175b9d96ee93c21a036152e1b905b0b95304d4ae8c2c921c7609100ba8df7e",
    ),
)


@dataclass(frozen=True)
class NativeToolIssue:
    """Describe a selected native file failure without received text.

    Parameters
    ----------
    path : str
        Fixed repository-relative file or tool name.
    code : str
        Authored diagnostic identifier.
    exit_code : int
        Refusal (2), unavailable input/output (3), or invalid invocation (4).
    """

    path: str
    code: str
    exit_code: int = 2


@dataclass(frozen=True)
class NativeToolReport:
    """Report native file installation or verification, without execution claims.

    Parameters
    ----------
    reasons : tuple of NativeToolIssue
        All controlled input and output diagnoses.
    installed : bool
        Whether the caller requested installation of missing selected files.
    """

    reasons: tuple[NativeToolIssue, ...]
    installed: bool = False

    @property
    def exit_code(self) -> int:
        """Return configuration, availability, refusal, then success precedence."""
        return max((issue.exit_code for issue in self.reasons), default=0)

    def as_dict(self) -> dict[str, object]:
        """Return a deterministic report describing only selected file identity."""
        return {
            "gate": "native_tools",
            "scope": "selected_native_files",
            "operation": "install" if self.installed else "verify",
            "status": {
                0: "pass",
                2: "refused",
                3: "unavailable",
                4: "invalid",
            }[self.exit_code],
            "reasons": [
                {
                    "path": issue.path,
                    "code": issue.code,
                }
                for issue in self.reasons
            ],
        }


def _linked(root: Path, path: Path) -> bool:
    current = path
    while current != root:
        if current.is_symlink():
            return True
        current = current.parent
    return root.is_symlink()


def _read(root: Path, name: str, size: int) -> bytes | NativeToolIssue:
    path = root / name
    if _linked(root, path):
        return NativeToolIssue(name, "native_path_link_refused")
    try:
        with path.open("rb") as stream:
            data = stream.read(size + 1)
    except OSError:
        return NativeToolIssue(name, "native_file_unavailable", 3)
    if len(data) != size:
        return NativeToolIssue(name, "native_file_size_not_selected")
    return data


def _downloads(root: Path, tool: NativeTool) -> tuple[bytes, bytes] | NativeToolIssue:
    """Admit the archive and any separate licence before writing either target."""
    archive = _read(
        root,
        ".tool-cache/native-downloads/" + tool.archive,
        tool.archive_size,
    )
    if isinstance(archive, NativeToolIssue):
        return archive
    if hashlib.sha256(archive).hexdigest() != tool.archive_sha256:
        return NativeToolIssue(tool.name, "native_archive_not_selected")
    if not tool.licence_download:
        return archive, b""
    licence = _read(
        root,
        ".tool-cache/native-downloads/" + tool.licence_download,
        tool.licence_size,
    )
    if isinstance(licence, NativeToolIssue):
        return licence
    if hashlib.sha256(licence).hexdigest() != tool.licence_sha256:
        return NativeToolIssue(tool.name, "native_archive_not_selected")
    return archive, licence


def _payload(
    tool: NativeTool, binary: bool, size: int, archive_data: bytes, licence_data: bytes
) -> bytes:
    """Read only the selected member or use its separately verified download."""
    if binary and not tool.binary_member:
        return archive_data
    if not binary and tool.licence_download:
        return licence_data
    member = tool.binary_member if binary else tool.licence
    with tarfile.open(fileobj=io.BytesIO(archive_data), mode="r:gz") as archive:
        stream = cast(BinaryIO, archive.extractfile(member))
        return stream.read(size + 1)


def _verify_targets(
    root: Path, tool: NativeTool, downloads: tuple[bytes, bytes] | None
) -> list[NativeToolIssue]:
    """Install missing targets only with admitted downloads, then check both files."""
    reasons: list[NativeToolIssue] = []
    targets = (
        (
            ".tool-cache/native/bin/" + tool.name,
            True,
            tool.binary_size,
            tool.binary_sha256,
            0o755,
        ),
        (
            ".tool-cache/native/licences/" + tool.name + "/" + tool.licence,
            False,
            tool.licence_size,
            tool.licence_sha256,
            0o644,
        ),
    )
    for name, binary, size, digest, mode in targets:
        path = root / name
        if _linked(root, path):
            reasons.append(NativeToolIssue(name, "native_path_link_refused"))
            continue
        if downloads is not None and not path.exists():
            data = _payload(tool, binary, size, *downloads)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as output:
                    output.write(data)
                path.chmod(mode)
            except OSError:
                reasons.append(NativeToolIssue(name, "native_output_unavailable", 3))
                continue
        current = _read(root, name, size)
        if isinstance(current, NativeToolIssue):
            reasons.append(current)
        elif hashlib.sha256(current).hexdigest() != digest:
            reasons.append(NativeToolIssue(name, "native_file_not_selected"))
        elif mode == 0o755 and not os.access(path, os.X_OK):
            reasons.append(NativeToolIssue(name, "native_file_not_executable"))
    return reasons


def bootstrap_native_tools(root: Path, *, install: bool = False) -> NativeToolReport:
    """Verify selected files or install missing ones from exact local archives.

    Parameters
    ----------
    root : pathlib.Path
        Source checkout containing the selected provenance receipt. The fixed
        archive and installation locations are under its own .tool-cache.
    install : bool, default False
        Permit writing missing binary/licence files after complete archive
        verification. Existing files are checked and never overwritten.

    Returns
    -------
    NativeToolReport
        File-identity results only. No network request, archive-wide extraction,
        subprocess, host-tool fallback or native audit is performed.
        Invalid UTF-8 or NUL-containing roots refuse before any installation.
    """
    try:
        str(root).encode("utf-8")
        if "\0" in str(root):
            raise ValueError("invalid root")
    except ValueError:
        return NativeToolReport(
            (NativeToolIssue("invocation", "invalid_root", 4),),
            install,
        )
    reasons: list[NativeToolIssue] = []
    receipt = _read(
        root,
        "native-tool-provenance.json",
        FACTS.size("native-tool-provenance.json"),
    )
    if isinstance(receipt, NativeToolIssue):
        return NativeToolReport((receipt,), install)
    if hashlib.sha256(receipt).hexdigest() != PROVENANCE_SHA256:
        return NativeToolReport(
            (
                NativeToolIssue(
                    "native-tool-provenance.json",
                    "native_receipt_not_selected",
                ),
            ),
            install,
        )
    for tool in TOOLS:
        downloads = _downloads(root, tool) if install else None
        if isinstance(downloads, NativeToolIssue):
            reasons.append(downloads)
            continue
        reasons.extend(_verify_targets(root, tool, downloads))
    return NativeToolReport(tuple(reasons), install)


def main(argv: list[str] | None = None, *, stdout: TextIO | None = None) -> int:
    """Run the native file bootstrap using bounded, fixed-text diagnostics.

    Parameters
    ----------
    argv : list of str or None
        Explicit command arguments; None reads process arguments.
    stdout : typing.TextIO or None
        Caller report stream; None uses the process standard output.

    Returns
    -------
    int
        Zero only for successful named file verification or installation;
        2 for refused files, 3 for unavailable files/output, 4 for invocation.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 4
    report = bootstrap_native_tools(args.root.absolute(), install=args.install)
    document = report.as_dict()
    text = (
        json.dumps(document, indent=2, ensure_ascii=True)
        if args.json
        else "Native file identity: " + str(document["status"])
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
