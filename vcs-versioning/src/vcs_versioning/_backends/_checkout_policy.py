"""Apply the ``on.*`` levels to what a backend found (:issue:`1506`).

Every condition that holds is reported at its own level, and the build fails
once, naming every failing condition.  Nothing shadows anything, so there is
no precedence between conditions to get wrong.
"""

from __future__ import annotations

import dataclasses
import warnings
from collections.abc import Iterable
from typing import TYPE_CHECKING

from .._config import Severity
from ._scm_workdir import config_location, report_once

if TYPE_CHECKING:
    from .._config import Configuration


@dataclasses.dataclass(frozen=True)
class Finding:
    condition: str
    level: Severity
    message: str
    log_only: bool = False
    """Warn through the log instead of ``warnings.warn``.

    A tagless repository is common in tests and fresh projects, where a
    Python warning would turn into an error under ``-W error``.
    """


def level_for(chosen: Severity | None, default: Severity) -> Severity:
    return default if chosen is None else chosen


MISSING_TAG_DIAGNOSTIC = (
    "no version tag found in {path}, so the version was invented from {base} and"
    " does not correspond to any release.\n"
    "  {hint}\n"
    "Set fallback_version to choose the version, or on.missing_tag ="
    ' "ignore" in {location} to silence this.'
)

NO_TAGS_HINT = (
    'Tag a release, or fetch tags with "git fetch --tags" or scm.git.fetch = ["tags"].'
)


def unmatched_tags_hint(match: str) -> str:
    """Hint for a repository that has tags, none of which matched."""
    return (
        f"The repository has tags, but none match {match!r};"
        " check tag.prefix and tag.strict."
    )


def missing_tag(config: Configuration, path: object, hint: str | None) -> Finding:
    """The finding for a tag lookup that came up empty.

    An unset level stays quiet when ``fallback_version`` is set: that is the
    user saying no tag is expected.  An explicit level applies regardless.
    """
    default = Severity.IGNORE if config.fallback_version is not None else Severity.WARN
    message = MISSING_TAG_DIAGNOSTIC.format(
        path=path,
        base=config.fallback_version or "0.0",
        hint=hint or NO_TAGS_HINT,
        location=config_location(config),
    )
    return Finding(
        "missing_tag", level_for(config.on.missing_tag, default), message, True
    )


def with_note(findings: Iterable[Finding], note: str) -> list[Finding]:
    """Append *note* to every finding, such as why a repair did not help."""
    return [dataclasses.replace(f, message=f"{f.message}\n  {note}") for f in findings]


def at_most_warn(finding: Finding) -> Finding:
    """Lower a failing finding to a warning; others are unchanged."""
    if finding.level is Severity.FAIL:
        return dataclasses.replace(finding, level=Severity.WARN)
    return finding


NO_CHECKOUT_HINT = (
    "There is no checkout and no stored version metadata, so the version is the"
    " configured fallback_version."
)

STORED_NO_TAG_HINT = (
    "The stored version metadata says the build that wrote it found no tag;"
    " rebuild the sdist from a tagged checkout."
)


def report(findings: Iterable[Finding]) -> None:
    """Warn, or fail once naming every failing condition.

    When the build fails anyway, the warnings go into the error rather than
    out ahead of it, so ``-W error`` cannot turn one of them into the reported
    cause.
    """
    raised = [f for f in findings if f.level is not Severity.IGNORE]
    failures = [f for f in raised if f.level is Severity.FAIL]
    if failures:
        also = [f for f in raised if f.level is Severity.WARN]
        lines = [f.message for f in failures]
        lines += [f"Also: {f.message}" for f in also]
        raise ValueError("\n".join(lines))
    for finding in raised:
        if finding.log_only:
            report_once(f"{finding.condition}:{finding.message}", "%s", finding.message)
        else:
            warnings.warn(finding.message, stacklevel=3)
