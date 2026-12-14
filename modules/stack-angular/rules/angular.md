# Angular standards

Applies to Angular applications and libraries. The TypeScript rules also apply. Check the
Angular version in `package.json` first: older codebases use NgModules and pure RxJS; follow the
codebase (`knowledge/conventions.md`) and do not mix styles within a feature.

## Workspace and layout
- Use the Angular CLI for builds, tests and generation (`ng build`, `ng test`, `ng generate`) so
  files follow the workspace's schematics and configuration.
- Organise by feature (`orders/` with its components, services, routes, tests), with `core/`
  (app-wide singletons, interceptors) and `shared/` (reusable presentational pieces) kept small.
- File names in kebab-case with the type suffix the project uses (`order-list.component.ts`).
- Keep `strict` TypeScript and `strictTemplates` on; do not relax them to compile.

## Components
- Standalone components for new code (the default in current versions), importing exactly what
  their template uses.
- `ChangeDetectionStrategy.OnPush` for new components; feed them immutable inputs, signals or
  observables through the `async` pipe.
- Inputs and outputs are the component's contract: use `input()`, `input.required()`, `output()`
  and `model()` in current versions (or typed `@Input`/`@Output` in older code). Never mutate
  input objects.
- Presentational components receive data and emit events; container or routed components talk to
  services. Keep templates declarative: move logic into the class or a pure pipe.
- New control flow (`@if`, `@for` with `track`, `@switch`) in current versions; always track by
  a stable id.

## State: signals and RxJS
- Signals for synchronous component and service state: `signal`, `computed` for derived values,
  `effect` only for side effects that must sync with something outside Angular.
- RxJS for asynchronous streams and composition (HTTP, websockets, debounced input). Convert at
  the edge with `toSignal`/`toObservable`.
- Every subscription ends: prefer the `async` pipe or `toSignal`; otherwise `takeUntilDestroyed()`.
  No nested `subscribe` calls: use `switchMap` (cancel previous), `concatMap` (queue),
  `mergeMap` (parallel) or `exhaustMap` (ignore while busy) deliberately.
- Keep shared state in services (`providedIn: 'root'`) or the project's store (NgRx, signal
  store). Do not put business logic in components.

## Services, DI and HTTP
- Inject with `inject()` (or constructor injection where the codebase uses it). Provide services at
  the narrowest scope that works.
- `HttpClient` calls live in data services that return typed observables; validate responses that
  cross a trust boundary. Cross-cutting concerns (auth headers, error mapping, retries) go into
  functional interceptors.
- Handle errors in the service with `catchError`, map them to user-facing messages in one place,
  and never swallow them silently.

## Forms and routing
- Typed reactive forms (`FormGroup<{…}>`, `nonNullable` controls) for anything beyond a trivial
  input; validators are pure functions and also enforced on the server.
- Lazy-load feature routes (`loadComponent`, `loadChildren`). Functional guards and resolvers;
  client-side guards are UX, the server enforces access.

## Security, performance, accessibility
- Rely on Angular's sanitisation; `bypassSecurityTrust…` only with sanitised, trusted content and
  a comment. Never build templates from user input.
- `@defer` or lazy routes for heavy parts; `NgOptimizedImage` for images; avoid functions called
  in templates that do real work (use `computed` or pure pipes).
- Semantic HTML, labels for every control, keyboard support and visible focus; use the CDK's a11y
  tools (focus trap, live announcer) for custom widgets.

## Testing
- Component tests with `TestBed` (or Angular Testing Library) using the real template: interact
  through the DOM and assert on rendered output and emitted outputs, not on private fields.
- Use the real service graph where cheap; replace HTTP with `provideHttpClientTesting` and
  `HttpTestingController`, asserting the request and flushing realistic responses.
- Await stability (`fixture.whenStable()`, `findBy…`) or use `fakeAsync`/`tick` deliberately; no
  real timers.
- Services and pure functions get plain unit tests; critical journeys get browser e2e tests
  (Playwright, Cypress or the project's tool) against a served build.

## Pitfalls
- Forgotten subscriptions (memory leaks, duplicated requests); `subscribe` inside `subscribe`.
- Mutating `OnPush` inputs in place so the view does not update.
- `ExpressionChangedAfterItHasBeenChecked`: state changed during change detection; derive it with
  `computed` or set it earlier, never hide it with `setTimeout`.
- Importing a whole shared module everywhere instead of the standalone pieces needed.

## Before you finish
- [ ] `ng build` (strict templates) and `ng lint` clean, tests pass (`ng test` in headless mode)
- [ ] No leaking subscriptions; new components `OnPush`
- [ ] Tests drive the component through its template
