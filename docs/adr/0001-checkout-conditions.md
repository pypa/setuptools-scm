# 0001: Checkout conditions and fetch repairs

- Status: accepted, 2026-12-13
- Issue: [pypa/setuptools-scm#1506](https://github.com/pypa/setuptools-scm/issues/1506)
- Background: [0001a: Ways to specify the behaviour, compared](0001a-specification-styles.md)

*Written by Claude Opus 5.5 via Claude Code for setuptools-scm maintainers and
contributors; I prompted it, it did the work, I read it.*

## Context

Some checkouts cannot give an exact version: no tag is reachable, the clone is
shallow, submodules are missing.  Before this decision each case had one fixed
behaviour:

- A missing tag silently produced `0.0` plus distance, or `fallback_version`.
- `scm.git.pre_parse` held a single hook name (`warn_on_shallow`,
  `fail_on_shallow`, `fetch_on_shallow`, `fail_on_missing_submodules`).
  One slot meant two conditions could not both be configured: choosing
  `fail_on_missing_submodules` switched off the shallow warning.
- The hook ran before `git describe`, so it could not know whether a tag was
  found, and every shallow hook carried an exception for `HEAD` exactly on a
  tag ([pypa/setuptools-scm#1241](https://github.com/pypa/setuptools-scm/issues/1241)).
- The `distance_scope` guard on shallow clones was a hard error with no
  setting.
- `fetch_on_shallow` raised the subprocess error when the fetch failed, and no
  repair existed for missing tags.

`fetch_on_shallow` fuses five separable things into one word:

- **condition**: a fact about the checkout, such as "shallow";
- **impact**: whether that fact changes the version;
- **severity**: what the user wants said about it;
- **remedy**: an operation that may remove the condition;
- **provenance**: whether the severity was chosen or defaulted.

The decision gives severity and remedy their own keys and types provenance as
"unset".

## Decision

```toml
[tool.setuptools_scm.on]           # what to report: "ignore" | "warn" | "fail"
missing_tag        = "fail"
shallow            = "warn"
shallow_distance   = "fail"
missing_submodules = "warn"

[tool.setuptools_scm.scm.git]      # what a build may repair over the network
fetch = ["unshallow", "tags"]
```

**Levels are severity only.**  A condition left out is unset, which is a
state of its own (`Severity | None`), not a spelling of its default.  The
defaults depend on impact; an explicit level applies whenever the condition
holds.

| Condition | Default when unset |
| --- | --- |
| `missing_tag` | warn in the build log; ignore when `fallback_version` is set |
| `shallow` | warn when describe found no tag, otherwise ignore |
| `shallow_distance` | fail; `HEAD` exactly on a tag is exempt |
| `missing_submodules` | ignore |

An explicit `on.missing_tag` outranks `fallback_version`: a release job can
demand a real tag even in a project that configures a fallback for
development checkouts.

**`shallow_distance` is its own condition.**  If `on.shallow` governed the
`distance_scope` guard, `on.shallow = "warn"` would make a tagged shallow
clone louder and a scoped count softer at the same time.  A separate key
means no single line moves in two directions.

**Remedies live in `scm.git.fetch`** and run only when they would change the
answer: `"unshallow"` when describe found no tag on a shallow clone, or before
a `distance_scope` count; `"tags"` when describe found no tag.  A shallow CI
clone that already reaches its tag pays no network round-trip.  With both
entries a single `git fetch --unshallow --tags` runs, because tags fetched into
a shallow history are unreachable from `HEAD`, and `git clone --no-tags`
records `tagOpt=--no-tags` on the remote, so an unshallow alone brings no tags
there.

**Levels judge the state the remedy leaves.**  A failed fetch does not raise.
The condition that is still there is reported at its level, and the message
names the failed fetch.  A network-less build is never broken by a repair it
was only allowed to attempt.

**Findings are collected and reported once.**  Every condition that holds is
evaluated independently.  If any is `fail`, the build raises one error that
names each failure and lists the warnings as "Also:" lines; otherwise each
warning is emitted.  No precedence rule between conditions is needed, and
under `-W error` a warning cannot preempt the real failure.

**`scm.git.pre_parse` is deprecated** with a `DeprecationWarning`.  While it is
set it keeps its exact old behaviour, including the exact-tag exception the
old Read the Docs recipe relied on, and it takes over the shallow check from
the `on.shallow` default.  An explicit `on.shallow` still applies on top.

| `pre_parse` | replacement |
| --- | --- |
| `"warn_on_shallow"` | nothing, the default |
| `"fail_on_shallow"` | `on.shallow = "fail"` |
| `"fetch_on_shallow"` | `scm.git.fetch = ["unshallow"]` |
| `"fail_on_missing_submodules"` | `on.missing_submodules = "fail"` |

## Consequences

- An unconfigured shallow clone no longer warns when describe found a tag.
- An sdist records whether its version came from a tag.  Building from an
  sdist whose metadata says it did not reports `missing_tag` at the configured
  level, so a release job building wheels from that sdist fails under an
  explicit `fail`.  Unset, it warns, or stays quiet with `fallback_version`.
  The cost falls on redistributors rebuilding a development sdist whose
  upstream sets `fail`: they cannot repair the checkout, and must override
  the level, for example through `SETUPTOOLS_SCM_OVERRIDES_FOR_<DIST>`.
- Tagless repositories now warn in the build log by default.  The warning goes
  through logging, not `warnings.warn`, so test suites running with
  `-W error` keep passing on tagless fixtures.  Shallow clones still use
  `warnings.warn`, as before.
- `on` is accepted in `SETUPTOOLS_SCM_OVERRIDES*`, but the override replaces
  the whole `on` table, as it already does for any nested table.  An override
  must repeat every condition it means to keep.
- Unknown conditions and unknown levels are `ValueError`s that list the valid
  names.  A `pyproject.toml` that sets `on` fails on releases that predate it,
  with a `TypeError`; the environment override is dropped there with a warning
  instead.
- A repository with no matching tag upstream fetches on every build when
  `"tags"` or `"unshallow"` is configured, since nothing local tells "not
  fetched" from "does not exist".  This is accepted because fetching is opt-in.

## Not decided here

- Per-key merging of nested tables in `SETUPTOOLS_SCM_OVERRIDES*`.
- A single strict switch or preset.  Neither exists; a preset that grows with
  new conditions would make old tags of a project unbuildable, because the
  build backend is usually not pinned.
- Whether other diagnostics join the `on` table, such as the file finder
  meeting an unsupported VCS
  ([pypa/setuptools-scm#1404](https://github.com/pypa/setuptools-scm/issues/1404)).
  That code path has no configuration object, so it would need the
  environment channel.
- A `"default"` spelling that lets an override reset a key to unset.
