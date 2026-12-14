# JavaScript standards

Applies to every JavaScript surface (Node services, browser code, tooling). Framework rules add
to these. Where the codebase consistently does otherwise, follow the codebase
(`knowledge/conventions.md`).

## Package manager and scripts
- Detect the manager from the lock file (`pnpm-lock.yaml` → pnpm, `yarn.lock` → yarn,
  `bun.lockb`/`bun.lock` → bun, `package-lock.json` → npm) and never mix managers.
- Install from the lock file (`npm ci`, `pnpm install --frozen-lockfile`). Commit lock file
  changes together with the `package.json` change that caused them.
- The project's `package.json` scripts (`test`, `lint`, `build`, `start`) are the commands to
  run. Check `engines` and `.nvmrc`/`.node-version` for the supported Node version.

## Modules and language
- Use the module system the package declares (`"type": "module"` → ESM `import`/`export`;
  otherwise CommonJS). Do not mix `require` and `import` in one package without a reason.
- `const` by default, `let` when reassigned, never `var`. Strict equality (`===`) always.
- `??` and `?.` instead of `||` and `&&` chains when `0`, `""` or `false` are valid values.
- Small pure functions; no mutation of arguments. Copy with spread, `structuredClone`, or the
  non-mutating array methods (`toSorted`, `toSpliced`, `with`).
- Node built-ins with the `node:` prefix. Group by feature, not by technical layer, unless the
  project already does otherwise.

## Types without TypeScript
- Validate data at every boundary (request bodies, `JSON.parse`, environment, storage, third-party
  responses) with the project's schema library or explicit checks; trust nothing inside that has
  not passed one.
- Where the project uses JSDoc types and `// @ts-check` or `checkJs`, keep them accurate: annotate
  exported functions with `@param` and `@returns`, and keep the type check clean.

## Errors and async
- Throw `Error` (or subclasses) with a message and `cause`; never throw strings or objects.
- Every promise is awaited, returned or handled. An unhandled rejection crashes modern Node; a
  floating promise hides failures. `async` functions in `forEach` do not wait: use `for…of` or
  `Promise.all`.
- Run independent work concurrently with `Promise.all`/`allSettled`; bound concurrency for large
  inputs. Put timeouts on network calls (`AbortSignal.timeout(ms)`).
- Never block the event loop: no synchronous file or crypto calls in request paths, no large
  CPU loops without moving them to a worker.
- Clean up what you start: timers, intervals, event listeners, streams, child processes.

## Node services
- Read configuration once at startup, validate it, and fail fast with a clear message when
  something is missing. No secrets in code or logs.
- Parameterised queries only; never build SQL, shell commands or HTML from strings with user input
  (`child_process.execFile` with an argv array, not `exec`).
- Use a structured logger with levels instead of `console.log` in service code.
- Handle `SIGTERM`: stop accepting work, finish in-flight requests, close connections.

## Browser code
- No `innerHTML` with untrusted data; use `textContent` or the framework's escaping.
- Feature-detect rather than sniff user agents. Respect the project's supported browsers list.

## Testing
- Use the project's runner (vitest, jest, `node:test`, mocha). Tests drive public behaviour:
  call the exported function, send a real HTTP request to the app in-process (supertest or the
  framework's inject), render the component, and assert on the observable result.
- Mock only what you do not own: network (MSW or a local fake server), time (fake timers),
  randomness. Never assert on implementation details or mock the unit under test.
- Every test arranges its own state; no reliance on order or shared mutable data. Clean up
  servers and timers in `afterEach`.
- Wait for conditions (`await` the promise, `waitFor`, polling with a timeout), never fixed sleeps.

## Lint and format
- Use the project's ESLint (or Biome) and Prettier configuration. Fix errors in the code you
  touched; do not reformat unrelated files.
- No `eslint-disable` without the rule name and a reason on the same line.

## Pitfalls
- `this` lost when passing methods as callbacks; use arrow functions or bind.
- `parseInt` without a radix; `Number("")` is `0`; `typeof null === "object"`.
- Floating-point money; date parsing of non-ISO strings varies by runtime; months are 0-based.
- `Array.prototype.sort` compares strings and mutates in place.
- Default-exported anonymous functions make stack traces and refactors harder; name them.
- Closures over loop variables declared with `var`.

## Before you finish
- [ ] Tests pass through the project's script; new behaviour has behavioural tests
- [ ] Lint clean on changed files; no floating promises or unhandled errors
- [ ] Input validated at the boundaries you touched
- [ ] Lock file updated with the project's manager if dependencies changed
