"""Setuptools-scm discovery factories for the vcs_versioning.discover_workdir group.

Provides egg-info based fallback discovery for setuptools builds.

``PKG-INFO`` discovery moved to :mod:`vcs_versioning._fallback_workdir` --
it is standard sdist metadata, not a setuptools artifact (:issue:`1507`).
``discover_pkginfo`` stays re-exported here so entry points recorded by an
older install keep resolving.
"""

from __future__ import annotations

import logging

from pathlib import Path

from vcs_versioning._config import Configuration
from vcs_versioning._fallback_workdir import MetadataWorkdir
from vcs_versioning._fallback_workdir import discover_pkginfo as discover_pkginfo
from vcs_versioning._integration import data_from_mime
from vcs_versioning._scm_metadata import SCM_VERSION_FILENAME

log = logging.getLogger(__name__)


def _read_identity(directory: Path) -> tuple[str | None, str | None] | None:
    """Name and version from the ``PKG-INFO`` in *directory*, if there is one."""
    pkginfo = directory / "PKG-INFO"
    if not pkginfo.is_file():
        return None
    data = data_from_mime(pkginfo)
    return data.get("Name"), data.get("Version")


def _find_nested_egg_info(path: Path) -> Path | None:
    """Find the egg-info of the sdist at *path* below its root.

    setuptools puts egg-info in ``package_dir[""]``, which it has not resolved
    yet when the version is inferred, so the directory has to be searched for.
    Only sdists are searched, and only an egg-info with the sdist's own name
    and version matches, which rules out vendored projects and leftovers.
    """
    identity = _read_identity(path)
    if identity is None:
        return None
    for version_json in sorted(path.rglob(f"*.egg-info/{SCM_VERSION_FILENAME}")):
        if _read_identity(version_json.parent) == identity:
            return version_json.parent
    return None


def discover_egg_info_metadata(
    path: Path, *, config: Configuration
) -> MetadataWorkdir | None:
    """Probe *path* for ``*.egg-info/scm_version.json``.

    An unpacked sdist is also searched below its root (:issue:`1595`).

    Returns a ``MetadataWorkdir`` reading version data + file list from
    egg-info, or ``None`` if no suitable egg-info directory is found.
    """
    for candidate in path.iterdir() if path.is_dir() else []:
        if candidate.is_dir() and candidate.name.endswith(".egg-info"):
            version_json = candidate / SCM_VERSION_FILENAME
            if version_json.is_file():
                log.debug("found egg-info metadata at %s", candidate)
                return MetadataWorkdir(path=path, metadata_dir=candidate)

    nested = _find_nested_egg_info(path)
    if nested is not None:
        log.debug("found nested egg-info metadata at %s", nested)
        return MetadataWorkdir(path=path, metadata_dir=nested)
    return None
