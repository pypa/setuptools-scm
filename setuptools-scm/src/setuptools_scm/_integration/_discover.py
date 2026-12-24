"""Setuptools-scm discovery factories for the vcs_versioning.discover_workdir group.

Provides egg-info based fallback discovery for setuptools builds.

``PKG-INFO`` discovery moved to :mod:`vcs_versioning._fallback_workdir` --
it is standard sdist metadata, not a setuptools artifact (:issue:`1507`).
``discover_pkginfo`` stays re-exported here so entry points recorded by an
older install keep resolving.
"""

from __future__ import annotations

import logging

from collections.abc import Iterator
from pathlib import Path

from vcs_versioning._config import Configuration
from vcs_versioning._fallback_workdir import MetadataWorkdir
from vcs_versioning._fallback_workdir import discover_pkginfo as discover_pkginfo
from vcs_versioning._scm_metadata import SCM_VERSION_FILENAME

log = logging.getLogger(__name__)


def _egg_info_parents(path: Path) -> Iterator[Path]:
    """Yield the directories that can hold this project's ``*.egg-info``.

    setuptools writes ``<name>.egg-info`` next to the packages it builds, so
    a ``src`` layout puts it under ``src/`` instead of the project root
    (:issue:`1595`).  The project root is probed first so its metadata keeps
    winning when both exist.
    """
    yield path
    src = path / "src"
    if src.is_dir():
        yield src


def discover_egg_info_metadata(
    path: Path, *, config: Configuration
) -> MetadataWorkdir | None:
    """Probe *path* for ``*.egg-info/scm_version.json``.

    Returns a ``MetadataWorkdir`` reading version data + file list from
    egg-info, or ``None`` if no suitable egg-info directory is found.
    """
    for parent in _egg_info_parents(path):
        if not parent.is_dir():
            continue
        for candidate in parent.iterdir():
            if candidate.is_dir() and candidate.name.endswith(".egg-info"):
                version_json = candidate / SCM_VERSION_FILENAME
                if version_json.is_file():
                    log.debug("found egg-info metadata at %s", candidate)
                    return MetadataWorkdir(path=path, metadata_dir=candidate)
    return None
