# Rust standards

Applies to every crate in this project. Follow the edition, MSRV, error crates and async runtime
the workspace already uses.

## Layout
- A Cargo workspace (`[workspace]` in the root `Cargo.toml`) for more than one crate; shared
  dependency versions in `[workspace.dependencies]`, shared lints in `[workspace.lints]`.
- Thin binaries: `src/main.rs` parses config/arguments and calls into `src/lib.rs`, so the logic is
  testable and reusable.
- Modules by domain (`orders/`, `billing/`), not by kind. Keep `pub` surface minimal: `pub(crate)`
  by default, re-export the intended API from `lib.rs`.
- Commit `Cargo.lock` for binaries and services. Set `rust-version` when you rely on new features.

## Types and ownership
- Make invalid states unrepresentable: enums over boolean flags, newtypes over bare `String`/`u64`
  for ids and units (`struct UserId(Uuid)`), constructors that validate.
- Borrow in parameters (`&str`, `&[T]`, `impl AsRef<Path>`), own in struct fields. Return owned
  values unless a borrow is natural.
- Clone deliberately: a `.clone()` to silence the borrow checker is a design smell; restructure
  (split borrows, scope the borrow, pass ownership) first.
- Derive what is cheap and meaningful (`Debug`, `Clone`, `PartialEq`, `Eq`, `Hash`, `Default`);
  implement `Display` for user-facing types.
- Prefer iterators and combinators where they read clearly; a plain `for` loop is fine.

## Errors
- Libraries: a typed error enum per crate or module (`thiserror`), with variants a caller can act
  on. Applications: `anyhow` (or the project's choice) with `.context("what we were doing")`.
- Propagate with `?`. No `unwrap()`/`expect()` in production paths except for true invariants,
  and then `expect("why this cannot fail")`.
- Never panic on bad input from outside (requests, files, environment); return an error.
- Do not lose the source: wrap with `#[from]`/`#[source]` or `.context`, never `map_err(|_| ...)`
  that discards the original.

## Async and concurrency
- One runtime (usually Tokio). Never block inside async code: file/CPU-heavy work goes to
  `spawn_blocking` or a dedicated thread.
- Do not hold a `std::sync::Mutex` guard across `.await`; use the runtime's mutex or restructure.
- Every spawned task has an owner that awaits or cancels it (`JoinSet`, cancellation tokens);
  shut down gracefully on signals.
- Shared state: `Arc<...>` plus the narrowest lock; prefer message passing (channels) for
  ownership transfer.
- Bounded channels and timeouts on all network I/O.

## Unsafe
- No `unsafe` unless the task requires it. Each `unsafe` block has a `// SAFETY:` comment stating
  the invariant that makes it sound, and is wrapped in a safe API.

## Services
- Configuration from the environment/files parsed once at startup into a typed struct; fail fast
  with a clear message.
- Structured logging/tracing (`tracing`) with spans per request; never log secrets.
- Database access through the project's layer (`sqlx` with compile-time checked queries, Diesel,
  SeaORM); parameterised queries only; migrations versioned in the repo.

## Testing
- **Unit tests** in a `#[cfg(test)] mod tests` next to the code, for private logic.
- **Integration tests** in `tests/` exercise the crate's public API exactly as a user would; for a
  service, start the real router (e.g. `axum::Router` driven with `tower::ServiceExt::oneshot`, or
  a server on an ephemeral port) against a real test database.
  ```rust
  #[tokio::test]
  async fn creating_an_order_returns_201_and_persists_it() {
      let app = test_app().await;               // real router, seeded test DB
      let res = app.post("/orders", json!({"sku": "A1", "qty": 2})).await;
      assert_eq!(res.status(), StatusCode::CREATED);
      assert_eq!(app.orders().await.len(), 1);
  }
  ```
- **Doc tests** for public functions show intended use and keep examples compiling.
- Property tests (`proptest`) for parsers, encoders and invariants; snapshot tests (`insta`) for
  large structured output, reviewed deliberately.
- Tests are independent and parallel-safe: unique temp dirs (`tempfile`), unique DB schemas or
  transactions per test, no fixed ports.
- Test errors too: assert on the error variant (`matches!(err, Error::NotFound(_))`), not on a
  message string.

## Tooling
```bash
cargo fmt --all                                   # format (CI: --check)
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-features                         # unit, integration and doc tests
cargo nextest run                                 # if the project uses nextest
cargo audit / cargo deny check                    # dependency advisories and licences, if configured
```
- Fix clippy findings rather than `#[allow]`; an allow needs a comment with the reason and the
  narrowest scope.

## Pitfalls
- `unwrap()` on `Option`/`Result` from external data; integer overflow on casts (`as` truncates;
  use `try_from`).
- Holding locks or `RefCell` borrows longer than needed; deadlocks across `.await`.
- Feature flags that only compile in some combinations: test with the combinations CI builds.
- Exposing dependency types in your public API ties your semver to theirs.
- Large `Box<dyn Error>` everywhere in a library: callers cannot match on it.
