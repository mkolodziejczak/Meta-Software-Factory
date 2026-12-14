# Go standards

Applies to every Go surface (a folder with `go.mod`). Follow what the codebase already does
where it differs from this file and is consistent; record real deviations in your report.

## Tooling (run before you say done)

```bash
gofmt -l .                 # must print nothing; fix with gofmt -w (or goimports -w)
go vet ./...               # the factory's gate runs this after implement/fix steps
go test ./...              # the suite; add -race for anything concurrent
go test -run 'TestName' ./path/to/pkg   # one test while iterating
golangci-lint run          # when the repo has a .golangci.yml: follow its config, do not loosen it
go mod tidy                # after adding or removing imports; commit go.mod and go.sum together
```

Use the Go version in `go.mod` (`go` and `toolchain` lines). Do not raise it as a side effect.

## Layout

- `cmd/<app>/main.go`: thin; parse config, wire dependencies, start. No business logic.
- `internal/…`: everything not meant for other modules. Default to `internal/`.
- `pkg/` only when the repo already uses it or code is truly meant to be imported by others.
- Package by domain (`internal/orders`, `internal/billing`), not by layer (`models`, `utils`).
  No `util`, `common`, `helpers` packages: name the package for what it provides.
- Package names: short, lowercase, singular, no underscores (`order`, `httpx`). Do not stutter:
  `order.Service`, not `order.OrderService`.

## Naming and style

- Exported identifiers: `PascalCase`; unexported: `camelCase`. Acronyms keep their case
  (`userID`, `HTTPServer`, `parseURL`).
- Interfaces are small and defined by the consumer, next to the code that uses them. One-method
  interfaces get `-er` names (`Notifier`). Accept interfaces, return concrete types.
- Doc comments on every exported identifier, starting with its name.
- Struct literals with field names. Zero values should be useful; constructors (`NewX`) only when
  invariants need establishing.
- Keep functions short and flat: return early on errors, avoid `else` after `return`.

## Errors

- Never discard an error (`_ = f()` only with a comment explaining why it is safe).
- Wrap with context as it travels up: `fmt.Errorf("load order %s: %w", id, err)`. Lowercase, no
  trailing punctuation, no "failed to" prefix chains.
- Sentinel errors (`var ErrNotFound = errors.New("order not found")`) or typed errors for
  conditions callers act on; check with `errors.Is` / `errors.As`, never string comparison.
- Handle an error once: either log it or return it, not both.
- `panic` only for programmer errors at init time. Never across package boundaries; HTTP servers
  recover per request.
- Map domain errors to transport errors at the edge (one function translating to HTTP status or
  gRPC code), not throughout the code.

## Context, concurrency, resources

- `ctx context.Context` is the first parameter of anything that does I/O or may block. Never
  store it in a struct; never pass `nil` (use `context.TODO()` while refactoring).
- Every goroutine has an owner and an exit: a cancelled context, a closed channel, or a
  `sync.WaitGroup`/`errgroup.Group`. Prefer `errgroup` for fan-out with error propagation.
- Protect shared state with a mutex or confine it to one goroutine; document which. Run
  `go test -race` on concurrent code.
- `defer` cleanup right after acquiring (`defer rows.Close()`, `defer resp.Body.Close()`), and
  check `rows.Err()` after iterating.
- Timeouts on every outbound call: an `http.Client` with `Timeout`, contexts with deadlines for
  DB and RPC calls. Never use `http.DefaultClient` for production calls.

## HTTP services and data

- Handlers decode, validate, call a service, encode. Business rules live in the service.
- Validate input at the boundary; return 400/422 with a stable error body, never a raw error
  string from the database or a stack trace.
- SQL: parameterised queries only (`$1`/`?`), never string concatenation. Transactions for
  multi-write operations; always `defer tx.Rollback()` (no-op after commit).
- Configuration from environment/flags parsed once in `main`, passed down as a struct.
- Structured logging (`log/slog` or the project's logger) with request ids; never log secrets.

## Testing

- Standard `testing` package; follow the repo's assertion library if it has one (e.g. testify),
  do not introduce a new one.
- Table-driven tests with `t.Run(tc.name, …)` for variations of one behaviour; `t.Parallel()`
  where tests share nothing.
- Behavioural tests drive the real entry point: `httptest.NewServer(router)` or
  `httptest.NewRecorder()` against the actual router with real middleware, a real (ephemeral)
  database when the code under test talks to one. Assert on status, body and resulting state.
- Fake at the process boundary (external HTTP APIs via `httptest.Server`, clocks via an
  injected `func() time.Time`), not your own packages.
- `t.Helper()` in helpers, `t.Cleanup()` for teardown, `t.TempDir()` for files.
- Golden files under `testdata/`, updated with an explicit `-update` flag.
- No `time.Sleep` to wait for things: poll with a deadline, or synchronise on channels.

## Pitfalls

- Loop variable capture in goroutines/closures on Go < 1.22 (check `go.mod`).
- Nil map writes panic; nil slices are fine. A nil pointer stored in an interface is not `nil`.
- `defer` in a loop runs at function end, not per iteration: extract a function.
- `json` silently ignores unknown and unexported fields; use `DisallowUnknownFields` where input
  must be strict. Field tags must match the API contract exactly.
- Slices share backing arrays: `append` to a sub-slice can overwrite the original.
- Ranging over a map has random order: sort keys when output must be stable.
- Unbuffered channel sends with no receiver leak goroutines; always provide a cancellation path.
