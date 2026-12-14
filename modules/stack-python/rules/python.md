# Python standards

Applies to every Python surface. Where the codebase already does something differently and
consistently, follow the codebase (`knowledge/conventions.md`) and note the difference.

## Tooling: detect, never mix
- Find the project's tool before running anything: `uv.lock` → uv (`uv run …`, `uv add …`);
  `poetry.lock` → poetry; `pdm.lock` → pdm; `Pipfile.lock` → pipenv; `requirements*.txt` only →
  pip in the project's virtualenv. Use the same tool for installing, running and testing.
- Never install into the global interpreter. Run tools from the project environment so the
  versions match the lock file.
- Dependencies live in `pyproject.toml` (or the project's existing manifest). Add one only when
  the task needs it, pin as the project pins, and update the lock file with the project's tool.
- Respect `requires-python`. Do not use syntax newer than the lowest supported version.

## Layout
- Package code under `src/<package>/` or `<package>/`, whichever the project uses; tests under
  `tests/` mirroring the package. No logic in `__init__.py` beyond re-exports.
- One module = one responsibility. Entry points (CLI, web app factory, worker) are thin and
  delegate to importable functions, so tests can call the same code without a process.
- Configuration comes from the environment or a config file read once at startup into a typed
  object, never from module-level `os.environ` reads scattered through the code.

## Types and style
- Type hints on every public function and method; modern syntax: `list[int]`, `dict[str, X]`,
  `X | None`, `collections.abc.Iterable`. Avoid `Any`; use `Protocol`, `TypedDict`, generics.
- Model data with `dataclasses` (or the project's pydantic/attrs) instead of loose dicts once a
  shape has more than two fields or crosses a module boundary.
- Validate external data at the boundary (request bodies, files, environment, third-party API
  responses) and pass typed objects inward.
- `pathlib.Path` over `os.path`; f-strings over `%`/`format`; `enumerate`/`zip` over index math.
- Docstrings: one line for most functions; more only for non-obvious behaviour. Comments explain
  why, never what.

## Errors and logging
- Catch specific exceptions only. No bare `except:`; `except Exception` only at a top-level
  boundary (request handler, worker loop) that logs and converts the error.
- Raise domain exceptions (`class OrderNotFound(LookupError)`) rather than returning `None` or
  error codes. Chain with `raise … from exc` to keep the cause.
- Never swallow an exception silently. Log with context, then re-raise or handle completely.
- Use `logging` (module-level `logger = logging.getLogger(__name__)`), not `print`, in library
  and service code. Lazy formatting: `logger.info("loaded %s rows", n)`. No secrets in logs.
- Resources in context managers (`with open(...)`, `with session:`), including locks and
  temporary directories.

## Async
- Do not call blocking I/O (`requests`, `time.sleep`, sync DB drivers, heavy CPU) inside `async`
  code; use the async client or `asyncio.to_thread`.
- Every created task is awaited or tracked; keep references to background tasks. Use timeouts
  (`asyncio.timeout`) on network calls.

## Testing with pytest
- Tests are behavioural: call the public function, endpoint or CLI and assert on the result,
  the persisted state or the output, never on private attributes or source text.
- Use the framework's test client (`TestClient`, Django `Client`, Flask `test_client`) against
  the real app with a real (ephemeral) database when the project has one; mock only what you do
  not own and cannot run (third-party HTTP, payment providers), at the boundary.
- Fixtures for setup, `tmp_path` for files, `monkeypatch` for environment; no test depends on
  another's order or leftovers. Parametrise cases with `@pytest.mark.parametrize`.
- Assert the specific outcome (`assert resp.status_code == 404` and the error body), and use
  `pytest.raises(Exc, match=...)` for errors.
- Time and randomness are injected or frozen, never slept around. Wait for conditions with a
  timeout, not `sleep`.
- Run quietly: `pytest -q` (through the project's tool), `-x` while iterating; add `-v`/`-s` only
  to debug one test.

## Lint, format, type check
- Use what the project configures (ruff, black, isort, flake8, mypy, pyright). With no
  configuration, ruff for lint and format is the default for new code.
- Format and lint before you finish: e.g. `ruff format .` and `ruff check .`; type-check with the
  configured checker. Do not reformat files you did not otherwise change.
- Never silence a finding with `# noqa` / `# type: ignore` without a specific code and a reason.

## Pitfalls
- Mutable default arguments (`def f(x=[])`): use `None` and create inside.
- Late-binding closures in loops; shadowing built-ins (`list`, `id`, `type`).
- Naive vs aware datetimes: store and compare in UTC with `datetime.now(timezone.utc)`.
- `float` for money: use `Decimal`. Comparing with `is` instead of `==` for values.
- Import-time side effects (connecting to a DB, reading env) make modules untestable.
- Circular imports usually mean a module does two jobs; split it rather than importing inside
  functions.
- Building SQL or shell commands with string formatting: use parameters and argv lists
  (`subprocess.run([...])`, never `shell=True` with input).

## Before you finish
- [ ] Tests pass through the project's runner; new behaviour has behavioural tests
- [ ] Lint, format and type check clean on the files you touched
- [ ] Public functions typed; no bare `except`, no silenced errors
- [ ] Dependencies added with the project's tool, lock file updated
