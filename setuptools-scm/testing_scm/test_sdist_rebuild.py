"""A wheel built from an sdist must have the sdist's version (#1595)."""

from __future__ import annotations

import sys
import tarfile
import zipfile

from pathlib import Path
from textwrap import dedent

import pytest

from vcs_versioning._run_cmd import run
from vcs_versioning.test_api import WorkDir

pytestmark = pytest.mark.issue(1595)

PYPROJECT = dedent("""\
    [build-system]
    requires = ["setuptools>=61", "setuptools-scm"]
    build-backend = "setuptools.build_meta"

    [project]
    name = "demo-pkg"
    dynamic = ["version"]

    [tool.setuptools.packages.find]
    where = ["{root}"]
    include = ["demo_pkg*"]

    [tool.setuptools_scm]
    version_file = "{root}/demo_pkg/_version.py"
""")

ARCHIVAL = """\
node: 1234567890123456789012345678901234567890
node-date: 2026-12-01T00:00:00+00:00
describe-name: v1.0.0-3-g1234567
"""


@pytest.fixture(params=[".", "src", "lib"], ids=["flat", "src", "lib"])
def project(
    request: pytest.FixtureRequest, wd: WorkDir, monkeypatch: pytest.MonkeyPatch
) -> WorkDir:
    wd.setup_git(monkeypatch)
    wd.write("pyproject.toml", PYPROJECT.format(root=request.param))
    wd.write(".gitignore", "*.egg-info\n_version.py\ndist\n")
    wd.write(f"{request.param}/demo_pkg/__init__.py", "")
    wd.add_and_commit()
    wd.create_tag("v1.0.0")
    return wd


def _build(kind: str, cwd: Path) -> Path:
    code = (
        f"from setuptools import build_meta as b; print('OUT', b.build_{kind}('dist'))"
    )
    (cwd / "dist").mkdir(exist_ok=True)
    result = run([sys.executable, "-c", code], cwd)
    assert result.returncode == 0, f"{result.stdout}\n{result.stderr}"
    name = next(x for x in result.stdout.splitlines() if x.startswith("OUT "))
    return cwd / "dist" / name[len("OUT ") :]


def _unpack(sdist: Path, target: Path) -> Path:
    with tarfile.open(sdist) as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(target, filter="data")
        else:
            tar.extractall(target)
    (unpacked,) = target.iterdir()
    return unpacked


def _version_and_commit(wheel: Path) -> tuple[str, str | None]:
    with zipfile.ZipFile(wheel) as whl:
        namespace: dict[str, str | None] = {}
        exec(whl.read("demo_pkg/_version.py").decode(), namespace)
    version = namespace["version"]
    assert version is not None
    assert wheel.name.startswith(f"demo_pkg-{version}-")
    return version, namespace["commit_id"]


def _sdist_version(sdist: Path) -> str:
    return sdist.name[len("demo_pkg-") : -len(".tar.gz")]


def test_commit_id_survives_repeated_sdists(project: WorkDir, tmp_path: Path) -> None:
    project.commit_testfile()
    first = _build("sdist", project.cwd)
    second = _build("sdist", _unpack(first, tmp_path / "first"))
    wheel = _build("wheel", _unpack(second, tmp_path / "second"))

    version, commit = _version_and_commit(wheel)
    assert version == _sdist_version(first) == _sdist_version(second)
    assert commit is not None
    assert commit in version


def test_dirty_version_keeps_its_date(
    project: WorkDir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write("pyproject.toml", (project.cwd / "pyproject.toml").read_text() + "\n")
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
    sdist = _build("sdist", project.cwd)
    assert _sdist_version(sdist).endswith(".d20231114")

    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1800000000")
    wheel = _build("wheel", _unpack(sdist, tmp_path / "sdist"))
    assert _version_and_commit(wheel)[0] == _sdist_version(sdist)


def test_pretended_version_beats_an_earlier_build(
    project: WorkDir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.commit_testfile()
    _build("sdist", project.cwd)
    assert list(project.cwd.rglob("scm_version.json"))

    with monkeypatch.context() as mp:
        mp.setenv("SETUPTOOLS_SCM_PRETEND_VERSION", "2.0")
        sdist = _build("sdist", project.cwd)
    unpacked = _unpack(sdist, tmp_path / "sdist")

    assert not list(unpacked.rglob("scm_version.json"))
    assert _version_and_commit(_build("wheel", unpacked)) == ("2.0", None)


def test_pretended_version_beats_git_archival(
    project: WorkDir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project.write(".git_archival.txt", ARCHIVAL)
    project.add_and_commit()
    with monkeypatch.context() as mp:
        mp.setenv("SETUPTOOLS_SCM_PRETEND_VERSION", "2.0")
        sdist = _build("sdist", project.cwd)

    wheel = _build("wheel", _unpack(sdist, tmp_path / "sdist"))
    assert _version_and_commit(wheel) == ("2.0", "g1234567")
