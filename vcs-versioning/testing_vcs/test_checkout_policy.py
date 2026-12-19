"""``on.*`` levels and ``scm.git.fetch`` repairs (:issue:`1506`)."""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

import pytest
from vcs_versioning import Configuration, _fallbacks
from vcs_versioning._backends import _git, _hg
from vcs_versioning._config import (
    GitConfiguration,
    OnConfiguration,
    ScmConfiguration,
    Severity,
)
from vcs_versioning._fallback_workdir import MetadataWorkdir, StaticWorkdir
from vcs_versioning._overrides import read_toml_overrides
from vcs_versioning._run_cmd import run
from vcs_versioning._scm_metadata import ScmVersionData, write_scm_version_data
from vcs_versioning._scm_version import ScmVersion
from vcs_versioning.test_api import DebugMode, WorkDir

pytestmark = pytest.mark.issue(1506)


@pytest.fixture
def wd(wd: WorkDir, monkeypatch: pytest.MonkeyPatch, debug_mode: DebugMode) -> WorkDir:
    debug_mode.disable()
    wd.setup_git(monkeypatch)
    debug_mode.enable()
    return wd


@pytest.fixture
def upstream(wd: WorkDir) -> WorkDir:
    """Five commits, ``v1.0`` on the second: three commits below HEAD."""
    wd.commit_testfile()
    wd.commit_testfile()
    wd("git tag v1.0")
    for _ in range(3):
        wd.commit_testfile()
    return wd


def clone(upstream: WorkDir, target: Path, *args: str) -> Path:
    # --depth needs a file:// URL to produce a shallow clone at all
    run(
        ["git", "clone", "-q", *args, upstream.cwd.as_uri(), str(target)],
        target.parent,
        check=True,
    )
    return target


def config(
    *, fetch: list[str] | None = None, fallback_version: str | None = None, **on: str
) -> Configuration:
    git = GitConfiguration(fetch=[_git.GitFetch(f) for f in fetch or []])
    return Configuration(
        on=OnConfiguration.from_data(on),
        scm=ScmConfiguration(git=git),
        fallback_version=fallback_version,
    )


def parse(path: Path, cfg: Configuration) -> ScmVersion:
    version = _git.parse(str(path), cfg)
    assert version is not None
    return version


def is_shallow(path: Path) -> bool:
    return (path / ".git" / "shallow").is_file()


class TestConfiguration:
    def test_levels_parse_and_unset_stays_none(self) -> None:
        on = OnConfiguration.from_data({"missing_tag": "fail", "shallow": "ignore"})
        assert on.missing_tag is Severity.FAIL
        assert on.shallow is Severity.IGNORE
        assert on.shallow_distance is None

    def test_unknown_condition_names_the_valid_ones(self) -> None:
        with pytest.raises(
            ValueError, match="shalow.*Valid conditions are: missing_tag"
        ):
            OnConfiguration.from_data({"shalow": "fail"})

    def test_fetch_is_not_a_level(self) -> None:
        with pytest.raises(ValueError, match="on.shallow must be one of"):
            OnConfiguration.from_data({"shallow": "fetch"})

    def test_git_fetch_must_be_a_list(self) -> None:
        with pytest.raises(ValueError, match="scm.git.fetch must be a list"):
            Configuration.from_data(".", {"scm": {"git": {"fetch": "unshallow"}}})

    def test_from_data_reads_both_tables(self) -> None:
        cfg = Configuration.from_data(
            ".",
            {"on": {"missing_tag": "fail"}, "scm": {"git": {"fetch": ["tags"]}}},
        )
        assert cfg.on.missing_tag is Severity.FAIL
        assert cfg.scm.git.fetch == [_git.GitFetch.TAGS]

    def test_environment_override_carries_on(self) -> None:
        env = {"VCS_VERSIONING_OVERRIDES_FOR_PKG": '{on.missing_tag = "fail"}'}
        overrides = read_toml_overrides("pkg", env=env, tool_names=("VCS_VERSIONING",))
        assert overrides == {"on": {"missing_tag": "fail"}}


class TestMissingTag:
    def test_default_warns_in_the_log(
        self, wd: WorkDir, caplog: pytest.LogCaptureFixture
    ) -> None:
        wd.commit_testfile()
        with caplog.at_level(logging.WARNING):
            version = parse(wd.cwd, config())
        assert not version.tag_found
        assert "no version tag found" in caplog.text

    def test_fallback_version_quiets_the_default(
        self, wd: WorkDir, caplog: pytest.LogCaptureFixture
    ) -> None:
        wd.commit_testfile()
        with caplog.at_level(logging.WARNING):
            parse(wd.cwd, config(fallback_version="2.0"))
        assert "no version tag found" not in caplog.text

    def test_explicit_fail_outranks_fallback_version(self, wd: WorkDir) -> None:
        wd.commit_testfile()
        with pytest.raises(ValueError, match="no version tag found"):
            parse(wd.cwd, config(missing_tag="fail", fallback_version="2.0"))

    def test_hint_names_tags_that_did_not_match(self, wd: WorkDir) -> None:
        wd.commit_testfile()
        wd("git tag release-candidate")
        with pytest.raises(ValueError, match="has tags, but none match"):
            parse(wd.cwd, config(missing_tag="fail"))


class TestShallow:
    def test_default_is_quiet_when_describe_found_a_tag(
        self, upstream: WorkDir, tmp_path: Path, recwarn: pytest.WarningsRecorder
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "4")
        assert is_shallow(shallow)
        version = parse(shallow, config())
        assert version.tag_found
        assert version.distance == 3
        assert not [w for w in recwarn if "shallow" in str(w.message)]

    def test_explicit_warn_reports_even_with_a_tag(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "4")
        with pytest.warns(UserWarning, match="is shallow"):
            parse(shallow, config(shallow="warn"))

    def test_explicit_fail_applies_on_an_exact_tag(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "1", "--branch", "v1.0")
        with pytest.raises(ValueError, match="is shallow"):
            parse(shallow, config(shallow="fail"))

    def test_failures_are_reported_together(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "1")
        with pytest.raises(ValueError, match="(?s)no version tag found.*is shallow"):
            parse(shallow, config(missing_tag="fail", shallow="fail"))

    def test_warnings_fold_into_the_failure(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "1")
        with pytest.raises(
            ValueError, match="(?s)no version tag found.*Also: .*is shallow"
        ):
            parse(shallow, config(missing_tag="fail"))


class TestFetch:
    def test_unshallow_only_when_describe_failed(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "4")
        parse(shallow, config(fetch=["unshallow"]))
        assert is_shallow(shallow), "fetched although describe found the tag"

    def test_unshallow_recovers_the_tag(
        self, upstream: WorkDir, tmp_path: Path, recwarn: pytest.WarningsRecorder
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "1")
        version = parse(shallow, config(fetch=["unshallow"]))
        assert not is_shallow(shallow)
        assert version.tag_found
        assert version.distance == 3
        assert not [w for w in recwarn if "shallow" in str(w.message)]

    def test_tags_overrides_a_no_tags_clone(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        full = clone(upstream, tmp_path / "c", "--no-tags")
        version = parse(full, config(fetch=["tags"]))
        assert version.tag_found

    def test_unshallow_alone_misses_tags_of_a_no_tags_clone(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        """``git clone --no-tags`` saves tagOpt, so the unshallow stays tagless."""
        shallow = clone(upstream, tmp_path / "c", "--depth", "1", "--no-tags")
        version = parse(shallow, config(fetch=["unshallow"], missing_tag="ignore"))
        assert not version.tag_found

    def test_unshallow_and_tags_combine(
        self, upstream: WorkDir, tmp_path: Path
    ) -> None:
        shallow = clone(upstream, tmp_path / "c", "--depth", "1", "--no-tags")
        version = parse(shallow, config(fetch=["unshallow", "tags"]))
        assert not is_shallow(shallow)
        assert version.tag_found

    def test_a_failed_fetch_applies_the_level(
        self, wd: WorkDir, tmp_path: Path
    ) -> None:
        """An unreachable remote: the level decides, not the subprocess."""
        wd.commit_testfile()
        wd(["git", "remote", "add", "origin", (tmp_path / "gone").as_uri()])
        with pytest.raises(ValueError, match="(?s)no version tag found.*fetch failed"):
            parse(wd.cwd, config(fetch=["tags"], missing_tag="fail"))

    def test_a_failed_fetch_does_not_warn_past_an_ignore(
        self, wd: WorkDir, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        wd.commit_testfile()
        wd(["git", "remote", "add", "origin", (tmp_path / "gone").as_uri()])
        with caplog.at_level(logging.WARNING):
            parse(wd.cwd, config(fetch=["tags"], missing_tag="ignore"))
        assert warnings_logged(caplog) == []

    def test_a_failed_fetch_still_uses_the_tags_it_got(
        self, upstream: WorkDir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """git can exit non-zero after updating some tags."""
        full = clone(upstream, tmp_path / "c", "--no-tags")
        fetch = _git.GitWorkdir.fetch

        def partial(self: _git.GitWorkdir, *, unshallow: bool, tags: bool) -> str:
            fetch(self, unshallow=unshallow, tags=tags)
            return "git fetch --tags failed: would clobber existing tag"

        monkeypatch.setattr(_git.GitWorkdir, "fetch", partial)
        version = parse(full, config(fetch=["tags"], missing_tag="fail"))
        assert version.tag_found

    def test_a_fetch_timeout_applies_the_level(
        self, wd: WorkDir, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A stalled remote must not abort a repair the build only may attempt."""
        wd.commit_testfile()
        run_git = _git.GitWorkdir.run_git

        def stalled(self: _git.GitWorkdir, args: Sequence[str], **kw: object) -> object:
            if args[0] == "fetch":
                raise subprocess.TimeoutExpired(["git", *args], 240)
            return run_git(self, args, **kw)  # type: ignore[arg-type]

        monkeypatch.setattr(_git.GitWorkdir, "run_git", stalled)
        with pytest.raises(ValueError, match="(?s)no version tag found.*timed out"):
            parse(wd.cwd, config(fetch=["tags"], missing_tag="fail"))


def warnings_logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


class TestMercurial:
    def test_a_rejected_tag_is_not_found(self, tmp_path: Path) -> None:
        """The return for "only .hgtags changed since the tag" kept the default."""
        hg = WorkDir(tmp_path).setup_hg()
        hg.commit_testfile()
        hg("hg tag 1.0")
        cfg = Configuration(root=str(tmp_path))
        cfg.tag.regex = re.compile(r"^release-(?P<version>.+)$")
        cfg.on = OnConfiguration(missing_tag=Severity.FAIL)
        with pytest.raises(ValueError, match="no version tag found"):
            _hg.parse(str(tmp_path), cfg)

    def test_parse_applies_missing_tag(self, tmp_path: Path) -> None:
        """The exported parse() must not skip the check get_scm_version() makes."""
        hg = WorkDir(tmp_path).setup_hg()
        hg.commit_testfile()
        cfg = Configuration(
            root=str(tmp_path), on=OnConfiguration(missing_tag=Severity.FAIL)
        )
        with pytest.raises(ValueError, match="no version tag found"):
            _hg.parse(str(tmp_path), cfg)


class TestStoredMetadata:
    """An sdist carries the version but not the checkout it came from."""

    def stored(
        self, tmp_path: Path, *, tag_found: bool, missing_tag: str | None = None
    ) -> MetadataWorkdir:
        data = ScmVersionData(
            tag="0.0",
            distance=3,
            node="gabc1234",
            dirty=False,
            branch=None,
            node_date=None,
            tag_found=tag_found,
        )
        write_scm_version_data(tmp_path, data)
        cfg = config() if missing_tag is None else config(missing_tag=missing_tag)
        return MetadataWorkdir(tmp_path, cfg)

    def test_an_explicit_fail_rejects_a_stored_missing_tag(
        self, tmp_path: Path
    ) -> None:
        """A release job building wheels from a tagless sdist must not publish."""
        workdir = self.stored(tmp_path, tag_found=False, missing_tag="fail")
        with pytest.raises(ValueError, match="stored version metadata"):
            workdir.get_scm_version()

    def test_a_stored_missing_tag_warns_by_default(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            version = self.stored(tmp_path, tag_found=False).get_scm_version()
        assert version is not None
        assert not version.tag_found
        assert any("no version tag found" in m for m in warnings_logged(caplog))

    def test_a_stored_tag_says_nothing(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            self.stored(tmp_path, tag_found=True, missing_tag="fail").get_scm_version()
        assert warnings_logged(caplog) == []


class TestConfiguredFallbackIsNotATag:
    def test_static_workdir(self, tmp_path: Path) -> None:
        version = StaticWorkdir(
            tmp_path, config(fallback_version="1.2")
        ).get_scm_version()
        assert version is not None
        assert not version.tag_found

    def test_legacy_fallback(self, tmp_path: Path) -> None:
        version = _fallbacks.fallback_version(tmp_path, config(fallback_version="1.2"))
        assert version is not None
        assert not version.tag_found

    def test_an_explicit_level_applies_without_a_checkout(self, tmp_path: Path) -> None:
        """A release job run outside a checkout must not publish the fallback."""
        cfg = config(fallback_version="1.2", missing_tag="fail")
        with pytest.raises(ValueError, match="invented from 1.2"):
            StaticWorkdir(tmp_path, cfg).get_scm_version()
        with pytest.raises(ValueError, match="invented from 1.2"):
            _fallbacks.fallback_version(tmp_path, cfg)

    def test_parentdir_name_counts_as_a_release(self, tmp_path: Path) -> None:
        release = tmp_path / "proj-1.2"
        release.mkdir()
        cfg = Configuration(parentdir_prefix_version="proj-")
        version = StaticWorkdir(release, cfg).get_scm_version()
        assert version is not None
        assert version.tag_found


class TestScmVersionConstructor:
    def test_time_keeps_its_position(self) -> None:
        """tag_found is last so positional callers passing time keep working."""
        when = datetime(2020, 1, 1, tzinfo=timezone.utc)
        cfg = Configuration()
        version = ScmVersion(
            cfg.version_cls("1.0"), cfg, 0, None, False, False, None, None, when
        )
        assert version.time == when
        assert version.tag_found


class TestMissingSubmodules:
    @pytest.fixture
    def declared(self, wd: WorkDir) -> WorkDir:
        wd.write(".gitmodules", '[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n')
        wd("git add .gitmodules")
        wd.commit()
        wd("git tag v1.0")
        return wd

    def test_default_ignores(self, declared: WorkDir) -> None:
        assert parse(declared.cwd, config()).tag_found

    def test_explicit_fail(self, declared: WorkDir) -> None:
        with pytest.raises(ValueError, match="not initialized"):
            parse(declared.cwd, config(missing_submodules="fail"))

    def test_ignore_skips_the_status_query(
        self, declared: WorkDir, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An ignored level cannot change the outcome, so no subprocess for it."""

        def unexpected(self: _git.GitWorkdir) -> str | None:
            raise AssertionError("submodule status queried at level ignore")

        monkeypatch.setattr(_git.GitWorkdir, "uninitialized_submodules", unexpected)
        assert parse(declared.cwd, config()).tag_found
