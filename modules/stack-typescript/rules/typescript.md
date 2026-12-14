# TypeScript standards

Applies to every TypeScript surface (Node services, front ends, libraries). Framework rules
(React, Vue, Angular, Next.js) add to these. Where the codebase consistently does otherwise,
follow the codebase (`knowledge/conventions.md`).

## Package manager: detect, never mix
- `pnpm-lock.yaml` → pnpm, `yarn.lock` → yarn, `bun.lockb`/`bun.lock` → bun,
  `package-lock.json` → npm. No lock file: the `packageManager` field in `package.json`, else npm.
- Install with the lock file (`npm ci`, `pnpm install --frozen-lockfile`, …) and commit only the
  lock file of that manager. In a workspace (monorepo), add dependencies to the package that uses
  them, not the root.
- Read `package.json` scripts first: the project's `build`, `test`, `lint`, `typecheck` scripts
  are the commands to run, with the flags the project chose.

## Compiler settings
- `strict: true` stays on. Do not loosen `tsconfig` options (`strict`, `noImplicitAny`,
  `skipLibCheck` changes, `noUncheckedIndexedAccess`) to make code compile.
- Type-check with `tsc --noEmit` (or the project's `typecheck` script); bundlers such as Vite or
  esbuild strip types without checking them, so a green build is not a green type check.

## Types
- No `any`. Use `unknown` for values you have not validated and narrow them; use generics for
  code that is truly generic.
- Data from outside (HTTP bodies, `JSON.parse`, environment, storage, third-party APIs) is
  `unknown` until validated at the boundary, ideally with the project's schema library (zod,
  valibot, io-ts, class-validator) so the type is derived from the runtime check.
- Explicit return types on exported functions. `interface` for object shapes that may be
  extended, `type` for unions, intersections and mapped types.
- Model states with discriminated unions (`{ status: "loading" } | { status: "ok"; data: T }`)
  and handle them exhaustively (a `never` check in the `default` branch).
- Avoid non-null assertions (`!`) and `as` casts; when one is unavoidable, narrow first or
  comment why it is safe. `as const` and `satisfies` keep literal types without widening.
- Prefer `readonly` properties and `ReadonlyArray` for data that must not be mutated.

## Modules and layout
- ES modules; named exports over default exports (easier to find and rename). No barrel files
  that create import cycles or pull a whole package into every import.
- Group by feature (`orders/` with its handler, service, types, tests) rather than by technical
  layer, unless the project already does otherwise.
- Node built-ins with the `node:` prefix (`node:fs/promises`). Import order: built-ins,
  external, internal aliases, relative.
- File names follow the project (commonly kebab-case: `order-service.ts`).

## Errors and async
- Throw `Error` subclasses with a clear message and `cause` (`new Error("loading order", { cause: err })`);
  never throw strings or plain objects. In `catch (err)`, `err` is `unknown`: narrow before use.
- Never swallow errors. Every promise is awaited, returned, or explicitly handled; no floating
  promises (enable the lint rule when the project lints).
- Run independent async work concurrently (`Promise.all`, `Promise.allSettled`) instead of
  awaiting in a loop; bound concurrency for large lists.
- Put timeouts on network calls (`AbortSignal.timeout(ms)`); clean up timers, listeners and
  subscriptions.

## Testing
- Use the project's runner (vitest, jest, `node:test`, mocha). Tests are behavioural: call the
  exported function, the HTTP route (supertest or the framework's inject), or render the
  component, and assert on results the caller can observe.
- Mock only at boundaries you do not own (network via MSW or a fake server, clock via fake
  timers); do not mock the module under test or its internal collaborators.
- Each test sets up its own state; no shared mutable fixtures or order dependence.
- Type-level behaviour of a public API can be tested with `expectTypeOf` or `@ts-expect-error`.
- Run quietly while iterating (`--silent`, a dot reporter, `--bail`); run the full suite before
  you finish.

## Lint and format
- Use the project's ESLint (typescript-eslint) or Biome configuration and Prettier/Biome format.
  Format only files you change. No `eslint-disable` or `@ts-ignore` without a rule name and a
  reason; prefer `@ts-expect-error` so the suppression fails once it is no longer needed.

## Pitfalls
- `==` instead of `===`; truthiness checks that treat `0` and `""` as missing (use `??` and
  explicit comparisons).
- `Array.prototype.sort` sorts strings by default and mutates; use a comparator and copy
  (`toSorted`) where mutation is not intended.
- `JSON.parse` returns `any`; dates come back as strings.
- Floating point for money: use integer minor units or a decimal library.
- `enum` emits runtime code and numeric enums accept any number; prefer string-literal unions or
  `as const` objects unless the project uses enums.
- Path aliases in `tsconfig` need matching configuration in the bundler and test runner.

## Before you finish
- [ ] Type check clean (`tsc --noEmit` or the project's script)
- [ ] Lint and format clean on changed files; tests pass
- [ ] No new `any`, unchecked casts or floating promises
- [ ] Lock file of the project's package manager updated if dependencies changed
