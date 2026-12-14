# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# SCPN-QC-SIM — render original repository policies
"""Include maintained root policies in the native documentation file collection."""

from __future__ import annotations

from pathlib import Path

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.structure.files import File, Files

from documentation_policy import RENDERED_ROOT_DOCUMENTS, DocumentationIssue, _read


def on_files(files: Files, *, config: MkDocsConfig) -> Files:
    """Render selected policies from their original repository files.

    Parameters
    ----------
    files : mkdocs.structure.files.Files
        Native collection produced from the configured documentation directory.
    config : mkdocs.config.defaults.MkDocsConfig
        Loaded native configuration whose path identifies the repository root.

    Returns
    -------
    mkdocs.structure.files.Files
        The same collection with fixed root policy sources added, without
        copying their content or admitting arbitrary repository files.

    Raises
    ------
    mkdocs.exceptions.PluginError
        A policy is unavailable, linked, oversized or has a colliding route.
    """
    root = Path(config.config_file_path).parent
    for name in sorted(RENDERED_ROOT_DOCUMENTS):
        if files.get_file_from_path(name) is not None:
            raise PluginError(f"Repository policy route already exists: {name}")
        source = _read(root, name)
        if isinstance(source, DocumentationIssue):
            raise PluginError(f"Repository policy unavailable: {name} ({source.code})")
        files.append(File(name, str(root), config.site_dir, config.use_directory_urls))
    return files


def _pages(entries: object) -> list[tuple[int, str, str]]:
    """Flatten a native navigation configuration into depth, title and source path."""
    found: list[tuple[int, str, str]] = []
    pending: list[tuple[int, object]] = [
        (0, item) for item in reversed(entries if isinstance(entries, list) else [])
    ]
    while pending:
        depth, item = pending.pop()
        if not isinstance(item, dict):
            continue
        for title, value in item.items():
            if isinstance(value, str):
                found.append((depth, str(title), value))
            else:
                found.append((depth, str(title), ""))
                pending.extend(
                    (depth + 1, child)
                    for child in reversed(value if isinstance(value, list) else [])
                )
    return found


def on_post_build(*, config: MkDocsConfig) -> None:
    """Write ``llms.txt``, a plain index of the built site for language-model readers.

    The file follows the llms.txt convention: the site name as the title, the
    site description as a quotation, then every navigation page as a Markdown
    link to its built route, nested as the navigation is. It is generated at
    every build from the same configuration, so it cannot drift from the site.

    Parameters
    ----------
    config : mkdocs.config.defaults.MkDocsConfig
        Loaded native configuration of the finished build.
    """
    lines = ["# " + config.site_name, ""]
    if config.site_description:
        lines += ["> " + config.site_description, ""]
    lines += ["## Documentation", ""]
    for depth, title, path in _pages(config.nav):
        indent = "  " * depth
        if path:
            route = (
                File(path, config.docs_dir, config.site_dir, config.use_directory_urls).url or "./"
            )
            lines.append(f"{indent}- [{title}]({route})")
        else:
            lines.append(f"{indent}- {title}")
    Path(config.site_dir, "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
