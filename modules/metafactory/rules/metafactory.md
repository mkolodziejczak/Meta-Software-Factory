# Working on the metafactory

- The repository has three parts: `kernel/` (engine + studio every factory runs), `modules/` (the
  catalog), `metafactory/` (the `msf` generator). `docs/DESIGN.md` and `docs/MODULES.md` are the
  contracts; change them when you change the behaviour they describe.
- Generated factories are private to their projects. Never copy a factory's knowledge, code or
  names into the catalog; improvements come back only through a reviewed harvest.
- Every catalog change is verified by generating a factory that uses it, not by reading it.
- Bump `version` in module.yaml (and kernel/VERSION for kernel changes) on every change: upgrades
  use content hashes, people use versions.
