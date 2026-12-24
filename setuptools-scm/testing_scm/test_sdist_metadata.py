"""Tests for SCM metadata in egg-info and egg-info discovery.

Verifies that scm_version.json and scm_file_list.json can be written
to egg-info and discovered by the egg-info factory.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from vcs_versioning._config import Configuration
from vcs_versioning._fallback_workdir import MetadataWorkdir
from vcs_versioning._scm_metadata import ScmVersionData
from vcs_versioning._scm_metadata import read_scm_file_list
from vcs_versioning._scm_metadata import read_scm_version_data
from vcs_versioning._scm_metadata import write_scm_file_list
from vcs_versioning._scm_metadata import write_scm_version_data
from vcs_versioning._worktree_discovery import discover_workdir


class TestEggInfoDiscovery:
    def test_discover_egg_info_metadata(self, tmp_path: Path) -> None:
        from setuptools_scm._integration._discover import discover_egg_info_metadata

        egg_info = tmp_path / "mypkg.egg-info"
        egg_info.mkdir()
        data = ScmVersionData(
            tag="1.0.0",
            distance=0,
            node="gabc1234",
            dirty=False,
            branch="main",
            node_date="2024-01-15",
        )
        write_scm_version_data(egg_info, data)
        write_scm_file_list(egg_info, ["src/__init__.py"])

        config = Configuration()
        result = discover_egg_info_metadata(tmp_path, config=config)
        assert result is not None
        assert isinstance(result, MetadataWorkdir)
        assert result.metadata_dir == egg_info

    def test_discover_egg_info_no_metadata(self, tmp_path: Path) -> None:
        from setuptools_scm._integration._discover import discover_egg_info_metadata

        egg_info = tmp_path / "mypkg.egg-info"
        egg_info.mkdir()
        # No scm_version.json -> should return None

        config = Configuration()
        result = discover_egg_info_metadata(tmp_path, config=config)
        assert result is None

    def test_discover_egg_info_empty_dir(self, tmp_path: Path) -> None:
        from setuptools_scm._integration._discover import discover_egg_info_metadata

        config = Configuration()
        result = discover_egg_info_metadata(tmp_path, config=config)
        assert result is None

    def test_metadata_workdir_reads_from_egg_info(self, tmp_path: Path) -> None:
        egg_info = tmp_path / "mypkg.egg-info"
        egg_info.mkdir()
        data = ScmVersionData(
            tag="2.5.1",
            distance=7,
            node="gdef5678",
            dirty=True,
            branch="develop",
            node_date="2024-03-20",
        )
        write_scm_version_data(egg_info, data)
        write_scm_file_list(egg_info, ["mypkg/__init__.py", "mypkg/core.py"])

        config = Configuration()
        wd = MetadataWorkdir(path=tmp_path, metadata_dir=egg_info, _config=config)

        version = wd.get_scm_version()
        assert version is not None
        assert str(version.tag) == "2.5.1"
        assert version.distance == 7
        assert version.dirty is True

        files = wd.list_tracked_files()
        assert files == ["mypkg/__init__.py", "mypkg/core.py"]


class TestNestedEggInfoDiscovery:
    """Below the root, only an sdist's own egg-info counts (#1595)."""

    PKG_INFO = "Metadata-Version: 2.1\nName: mypkg\nVersion: 1.0.0\n"

    @staticmethod
    def _write_egg_info(directory: Path, pkg_info: str) -> Path:
        directory.mkdir(parents=True)
        (directory / "PKG-INFO").write_text(pkg_info, encoding="utf-8")
        write_scm_version_data(
            directory,
            ScmVersionData(
                tag="1.0.0",
                distance=0,
                node="gabc1234",
                dirty=False,
                branch="main",
                node_date=None,
            ),
        )
        return directory

    @pytest.mark.issue(1595)
    @pytest.mark.parametrize("package_root", ["src", "lib", "python/src"])
    def test_found_in_any_package_root(self, tmp_path: Path, package_root: str) -> None:
        from setuptools_scm._integration._discover import discover_egg_info_metadata

        (tmp_path / "PKG-INFO").write_text(self.PKG_INFO, encoding="utf-8")
        egg_info = self._write_egg_info(
            tmp_path / package_root / "mypkg.egg-info", self.PKG_INFO
        )
        result = discover_egg_info_metadata(tmp_path, config=Configuration())
        assert result is not None
        assert result.path == tmp_path
        assert result.metadata_dir == egg_info

    @pytest.mark.issue(1595)
    @pytest.mark.parametrize(
        "other", [("mypkg", "vendored"), ("1.0.0", "0.9")], ids=["name", "version"]
    )
    def test_foreign_egg_info_is_ignored(
        self, tmp_path: Path, other: tuple[str, str]
    ) -> None:
        from setuptools_scm._integration._discover import discover_egg_info_metadata

        (tmp_path / "PKG-INFO").write_text(self.PKG_INFO, encoding="utf-8")
        self._write_egg_info(
            tmp_path / "src" / "other.egg-info", self.PKG_INFO.replace(*other)
        )
        assert discover_egg_info_metadata(tmp_path, config=Configuration()) is None

    @pytest.mark.issue(1595)
    def test_leftover_in_a_working_tree_is_ignored(self, tmp_path: Path) -> None:
        from setuptools_scm._integration._discover import discover_egg_info_metadata

        self._write_egg_info(tmp_path / "src" / "mypkg.egg-info", self.PKG_INFO)
        assert discover_egg_info_metadata(tmp_path, config=Configuration()) is None


class TestScmMetadataRoundTrip:
    def test_write_and_read_version_data(self, tmp_path: Path) -> None:
        data = ScmVersionData(
            tag="3.0.0rc1",
            distance=0,
            node=None,
            dirty=False,
            branch=None,
            node_date=None,
        )
        write_scm_version_data(tmp_path, data)
        result = read_scm_version_data(tmp_path)
        assert result is not None
        assert result.tag == "3.0.0rc1"
        assert result.distance == 0
        assert result.node is None

    def test_write_and_read_file_list(self, tmp_path: Path) -> None:
        files = ["a.py", "b/c.py", "d/e/f.py"]
        write_scm_file_list(tmp_path, files)
        result = read_scm_file_list(tmp_path)
        assert result == files


class TestFallbackCandidatePriority:
    @pytest.mark.issue(1507)
    def test_egg_info_metadata_wins_over_pkginfo(self, tmp_path: Path) -> None:
        """Richer metadata must win regardless of entry point order.

        A setuptools-scm built sdist carries both a root PKG-INFO and
        ``*.egg-info/scm_version.json``.  The two factories ship from
        different distributions -- pkginfo from vcs-versioning, egg-info
        from setuptools-scm -- so entry point iteration order cannot
        decide this.  The test lives here because it needs the egg-info
        entry point setuptools-scm registers (#1512).
        """
        (tmp_path / "PKG-INFO").write_text(
            "Metadata-Version: 2.1\nName: pkg\nVersion: 1.0.0\n",
            encoding="utf-8",
        )
        egg_info = tmp_path / "pkg.egg-info"
        egg_info.mkdir()
        write_scm_version_data(
            egg_info,
            ScmVersionData(
                tag="1.0.0",
                distance=3,
                node="gdeadbee",
                dirty=False,
                branch="main",
                node_date=None,
            ),
        )
        write_scm_file_list(egg_info, ["pkg/__init__.py"])

        config = Configuration(relative_to=str(tmp_path / "pyproject.toml"))
        result = discover_workdir(config)
        assert isinstance(result, MetadataWorkdir)
        version = result.get_scm_version()
        assert version is not None
        assert version.distance == 3
        assert result.list_tracked_files() == ["pkg/__init__.py"]


@pytest.mark.issue(1212)
def test_scm_search_failed_predicate() -> None:
    """Only a known-failed SCM search suppresses the legacy file finders."""
    from setuptools_scm._integration.egg_info import _scm_search_failed

    # inference never ran -- nothing is known, finders must still probe
    assert _scm_search_failed(None) is False
