# Library and SDK standards

Applies to packages, SDKs and modules that other code imports. The people who depend on a
library cannot see its internals and cannot update in lockstep with it, so the public API is a
promise. Stack rules add the language's packaging idioms.

## The public API is deliberate

- Know exactly what is public: exported names, their signatures, types, default values,
  thrown/returned errors, observable behaviour, configuration keys, CLI flags and file formats the
  library reads or writes. Everything else is private and marked as such by the language's
  mechanism (unexported names, `internal` packages, `_private` modules, non-exported entry points).
- Export the minimum. It is easy to make something public later and very expensive to take it
  back. New helpers start private.
- Small, orthogonal, hard-to-misuse surfaces: required arguments explicit, options in an options
  object/struct with safe defaults, no boolean parameters whose meaning is unclear at the call
  site, no "mode" strings where an enum or separate function is clearer.
- Accept the most general input type you need and return specific types. Do not expose types from
  your dependencies in your public signatures unless that is the point of the library; it couples
  your callers to that dependency's versions.
- No global mutable state; no side effects on import (no network, no files, no logging setup,
  no monkey-patching). Configuration is passed in, not read implicitly from the environment,
  except where the library's documented contract says so.
- Thread/async safety is documented for every public type.

## Errors for callers

- Errors are part of the API. Callers must be able to distinguish the conditions they handle
  (not found, invalid input, conflict, transient failure) by type or code, not by message text.
- Never crash or exit the host process; never print to stdout/stderr. Use the language's
  logging facility at debug level, or a logger the caller injects.
- Validate arguments at the public boundary with errors that name the argument and the expected
  value. Fail fast on misuse.
- Wrap underlying errors with context but keep the cause reachable.

## Versioning and compatibility

- Semantic versioning: **patch** = bug fix with no API change, **minor** = backward-compatible
  addition, **major** = anything that can break a caller.
- Breaking includes more than removals: renaming, changing a signature or default, narrowing
  accepted input, widening returned values in typed languages, changing error types, changing
  behaviour callers rely on, raising the minimum runtime/language version, and adding a required
  dependency.
- Deprecate before removing: mark it deprecated (language annotation + docs + changelog), point
  to the replacement, keep it working for at least one minor release, remove only in a major.
- A breaking change is never made as a side effect. It needs a reason, a migration note, and the
  person's approval (`swarm ask user "…" --kind approval`).
- Do not bump the version number yourself unless the task says so; state the required bump in
  the report.

## Dependencies and runtimes

- Every dependency is a cost every caller pays. Prefer the standard library; add a dependency only
  for substantial value, with a permissive compatible licence and an active maintainer.
- Use wide version ranges for runtime dependencies (what you actually need), pinned versions
  only for development tooling. Never pin a transitive dependency for callers.
- Support the runtimes/language versions stated in the manifest; test against the oldest and
  newest supported. Do not use newer language features than the minimum allows.
- Keep the published package lean: no tests, fixtures, or build artefacts in the distribution
  unless the ecosystem expects them.

## Documentation

- Every public item has reference documentation: what it does, parameters, return value, errors,
  and an example for the non-obvious ones.
- The README has installation, a minimal working example, and links to the full docs. Examples in
  docs compile/run (doc tests, example tests, or an examples folder that CI builds).
- `CHANGELOG` entry for every user-visible change, written for callers ("`parse` now accepts …"),
  grouped as Added / Changed / Deprecated / Removed / Fixed / Security.

## Testing

- Test through the **public API**, as a caller would. Tests that reach into private internals
  break on refactoring and prove nothing about what callers see.
- Cover documented behaviour, edge cases (empty input, maximum sizes, unicode, concurrency where
  supported) and every documented error condition.
- Keep a compatibility test: a small consumer that uses the public API the way documented
  examples do. If it needs changing, the change is breaking.
- Examples in the documentation are executed in CI.
- Where the ecosystem supports it, check the public API surface mechanically (API report/diff
  tools, exported-symbol checks) and treat an unexpected diff as a failure.
- Property-based or fuzz tests for parsers, encoders and anything taking untrusted input.

## Checklist

- [ ] Public surface minimal and intentional; private things are private
- [ ] Errors distinguishable by type/code; no printing, no exiting the process
- [ ] Semver impact stated; breaking changes approved, deprecated first, migration note written
- [ ] No unnecessary new dependency; minimum runtime unchanged or approved
- [ ] Reference docs and changelog updated; examples run
- [ ] Tests through the public API, including error conditions
