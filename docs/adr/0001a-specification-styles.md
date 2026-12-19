# 0001a: Ways to specify the behaviour, compared

- Status: background to [0001](0001-checkout-conditions.md)
- Issue: [pypa/setuptools-scm#1506](https://github.com/pypa/setuptools-scm/issues/1506)

*Written by Claude Fable 5.2 (research) and Claude Opus 5.5 (this condensed
record) via Claude Code for setuptools-scm maintainers and contributors; I
prompted it, it did the work, I read it.*

Eight styles were compared for saying what happens when the checkout is not in
the shape version inference needs.  Each was tried on the same needs:

1. a release job must never publish a fallback version;
2. a developer machine stays quiet;
3. a shallow CI clone fetches history only when it matters;
4. a whole policy is set from the CI environment;
5. one condition is relaxed without touching the `distance_scope` guard.

The examples below show need 1 and need 3.

## The styles

**A. Action-on-condition flags**, today's `scm.git.pre_parse`, extended to a
list.

```toml
[tool.setuptools_scm.scm.git]
pre_parse = ["fail_on_shallow", "fail_on_missing_tag"]
pre_parse = "fetch_on_shallow"
```

The hook name is wrong for a check that runs after describe.  A list needs
conflict rules (`fail_on_shallow` next to `fetch_on_shallow`), and every
condition multiplies the enum by every verb.

**B. `on.<condition> = "<action>"`**, the first attempt on #1506.

```toml
[tool.setuptools_scm.on]
missing_tag = "fail"
shallow = "fetch"
```

Reads and validates well.  But `fetch` sits in the severity slot, so the level
after a fetch has no spelling, and a documented default of `"warn"` was untrue
in two situations.

**C. Lint levels with groups**, as in Cargo `[lints]` and Ruff rule selection.

```toml
[tool.setuptools_scm.lints]
history = "fail"   # group: shallow + missing-tag
```

There is no slot for a remedy.  Groups need a precedence rule against their
members: Cargo uses an explicit `priority`, and Ruff uses specificity.  An
open-ended group also changes meaning when a release adds a condition.

**D. Ordered filter list**, as in pytest `filterwarnings` and `PYTHONWARNINGS`.

```toml
[tool.setuptools_scm]
diagnostics = ["fail", "ignore:missing-submodules"]
```

Appending entries from the environment layers naturally.  The costs are a
micro-syntax inside strings and an order dependence that prior art itself
disagrees on: pytest's last match wins, while the `warnings` filter list puts
the first match first.  "Later entry wins" is also the opposite of "an
explicit fail is never downgraded".

**E. Named preset plus overrides**, as in mypy `--strict` and TypeScript
`strict`.

```toml
[tool.setuptools_scm.on]
profile = "strict"
```

Both tools document that the preset grows over time.  A type checker is pinned
in a lockfile, but a build backend in `build-system.requires` usually is not,
so a growing preset makes old tags of a project unbuildable.

**F. Severity table plus a separate remedy key** (chosen, see 0001).

```toml
[tool.setuptools_scm.on]
missing_tag = "fail"

[tool.setuptools_scm.scm.git]
fetch = ["unshallow"]
```

An intermediate form kept the remedy beside the level,
`on.shallow = { level = "fail", fix = "unshallow" }`.  It was dropped once the
combination turned out to mean nothing useful.  With a fix set, an explicit
level applies only when the fix failed, or when the fix was skipped as
unnecessary, in which case it contradicts the fix.  A separate key also answers
"may this build use the network" in one place.

**G. Level-keyed lists**, as in Ruff `select`/`ignore`.

```toml
[tool.setuptools_scm.on]
fail = ["missing-tag", "shallow"]
fix = ["shallow"]
```

Presence is choice, and a duplicate is a detectable error.  But answering
"what happens on shallow?" means scanning every list, and condition names
become string values that editors and schemas cannot check.

**H. Version-scheme chain entries**, as dirty trees are handled today with
`local_scheme = ["fail-on-uncommitted-changes", ...]`.

```toml
[tool.setuptools_scm]
version_scheme = ["fail-on-missing-tag", "guess-next-dev"]
```

This needs no new key.  It runs after the version exists, so it can neither
fetch nor guard a scoped count.  It complements a policy table rather than
replacing one; `ScmVersion.tag_found` makes it possible.

## Comparison

| | A | B | C | D | E | F | G | H |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Chosen vs default | list presence | needs `None` | group ambiguous | wildcard ambiguous | preset ambiguous | `None`, typed | list presence | n/a |
| Two keys, one condition | conflict check | impossible | precedence rule | order | preset vs key | impossible | error | none |
| Severity vs remedy | fused | fused | no remedy | fused | hidden | separate | separate | no remedy |
| New condition later | enum grows | inert key | changes groups | changes wildcards | changes preset | inert key | inert name | new entry point |
| Migration from `pre_parse` | none | 1:1 | 1:1 + names | 1:1 strings | lossy | 1:1 | 1:1 | partial |

## Prior art

- Cargo `[lints]`: a string is shorthand for `{ level, priority }`.  The
  [RFC](https://rust-lang.github.io/rfcs/3389-manifest-lint.html) rejected
  relying on TOML key order.
- [rustc lint levels](https://doc.rust-lang.org/rustc/lints/levels.html):
  the last flag wins, except that `forbid` cannot be lowered, and `--cap-lints`
  sets a maximum.
- [Ruff rule selection](https://docs.astral.sh/ruff/linter/#rule-selection):
  the more specific selector wins, and the command line outranks
  `pyproject.toml`.
- [pytest filterwarnings](https://docs.pytest.org/en/stable/how-to/capture-warnings.html)
  and [Python warnings](https://docs.python.org/3/library/warnings.html):
  opposite orders for the same idea.
- [mypy `--strict`](https://mypy.readthedocs.io/en/stable/command_line.html)
  and [TypeScript `strict`](https://www.typescriptlang.org/tsconfig/strict.html):
  presets that grow over time.
- [versioningit](https://versioningit.readthedocs.io/en/stable/configuration.html):
  no tag is an error unless `default-tag` is set.

## Git behaviour the fetch repairs rely on

These were checked against local throwaway repositories:

| Clone made with | `fetch --unshallow` | `fetch --tags` | `fetch --unshallow --tags` |
| --- | --- | --- | --- |
| `fetch --no-tags --depth=1` (as actions/checkout does) | history and tags, via auto-follow | tags, unreachable from `HEAD` | history and tags |
| `git clone --depth=1 --no-tags` | history, no tags (`tagOpt=--no-tags`) | tags, unreachable from `HEAD` | history and tags |

The first row simulates actions/checkout and was not checked against its actual
commands.  `git fetch` with no remote configured exits 0.
