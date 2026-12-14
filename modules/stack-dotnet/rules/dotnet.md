# .NET (C#) standards

Applies to every .NET project here. Follow the target framework, nullable settings, test
framework and architecture the solution already uses.

## Solution layout
- One solution; projects by responsibility: `src/<App>.Api`, `src/<App>.Domain`,
  `src/<App>.Infrastructure`, `tests/<App>.UnitTests`, `tests/<App>.IntegrationTests`.
  Dependencies point inwards (Api → Domain, Infrastructure → Domain; Domain depends on nothing).
- Shared build settings in `Directory.Build.props` (`<Nullable>enable</Nullable>`,
  `<ImplicitUsings>enable</ImplicitUsings>`, `<TreatWarningsAsErrors>` where adopted, analyzers);
  package versions in `Directory.Packages.props` (central package management) when present.
- File-scoped namespaces matching the folder; one public type per file.

## Language
- Nullable reference types on; no `!` (null-forgiving) without a reason. Validate inputs with
  `ArgumentNullException.ThrowIfNull` / `ArgumentException.ThrowIfNullOrEmpty` at public boundaries.
- `record`/`record struct` for immutable data and DTOs; `init` setters; `required` members.
- Pattern matching and switch expressions for branching on type/state.
- Naming: `PascalCase` types/members, `camelCase` locals/parameters, `_camelCase` private fields,
  `I` prefix for interfaces, `Async` suffix for async methods.
- LINQ for clarity, not cleverness; watch for multiple enumeration and accidental client-side
  evaluation in EF queries.

## Async
- Async all the way: `async Task`/`ValueTask`, never `.Result`/`.Wait()`/`GetAwaiter().GetResult()`
  in app code (deadlocks, thread-pool starvation). No `async void` except event handlers.
- Pass `CancellationToken` through every async call chain from the request down to I/O.
- `ConfigureAwait(false)` in libraries; not needed in ASP.NET Core app code.

## Dependency injection and configuration
- Constructor injection; register services in extension methods per feature
  (`services.AddOrders()`). Respect lifetimes: never inject a scoped service (e.g. `DbContext`)
  into a singleton.
- Options pattern (`IOptions<T>` with validation `ValidateDataAnnotations().ValidateOnStart()`);
  secrets from user-secrets/environment/vault, never in `appsettings.json` in the repo.
- `IHttpClientFactory` / typed clients; never `new HttpClient()` per call.
- Use `TimeProvider` (or an injected clock) instead of `DateTime.Now` so time is testable.

## Errors
- Exceptions for exceptional conditions; expected outcomes (not found, validation failed) as
  results or specific exception types mapped once, centrally, to HTTP responses.
- ASP.NET Core: problem details (`AddProblemDetails`, an `IExceptionHandler`) for errors; no stack
  traces or internal messages to clients.
- Catch specific exceptions; never `catch (Exception) { }`. Log with structured templates
  (`logger.LogWarning("Order {OrderId} rejected", id)`), not string interpolation.

## APIs and data
- Validate requests at the boundary (FluentValidation or data annotations); correct status codes;
  `TypedResults` in minimal APIs or `ActionResult<T>` in controllers.
- EF Core: migrations in the repo, reviewed SQL for destructive ones; `AsNoTracking` for reads;
  project to DTOs with `Select`; avoid N+1 (`Include` deliberately); parameterised raw SQL only
  (`FromSql` with interpolation, never string concatenation).
- AuthN/AuthZ via policies; authorise every endpoint explicitly (fallback policy requires auth).

## Testing
- xUnit (or the solution's framework) with FluentAssertions/Shouldly when present.
- **Unit tests** for domain logic: no mocks of the type under test, fakes for its ports.
- **Integration tests** for APIs with `WebApplicationFactory<Program>`: the real pipeline
  (routing, middleware, validation, serialisation, DI), real database via Testcontainers or the
  project's test database, replacing only external services.
  ```csharp
  public class OrdersApiTests(ApiFactory factory) : IClassFixture<ApiFactory>
  {
      [Fact]
      public async Task Creating_an_order_returns_201_and_it_can_be_read_back()
      {
          var client = factory.CreateClient();
          var created = await client.PostAsJsonAsync("/orders", new { sku = "A1", qty = 2 });
          created.StatusCode.Should().Be(HttpStatusCode.Created);
          var order = await client.GetFromJsonAsync<OrderDto>(created.Headers.Location);
          order!.Qty.Should().Be(2);
      }
  }
  ```
- Test names say behaviour; one behaviour per test; `[Theory]` + `[InlineData]` for cases.
- Isolate tests: fresh database per test class or transaction rollback (Respawn), no shared
  mutable statics, `FakeTimeProvider` for time.

## Tooling
```bash
dotnet build -warnaserror           # compile with analyzers, warnings fail
dotnet test                          # all test projects
dotnet format --verify-no-changes    # formatting and code-style (CI)
dotnet list package --vulnerable     # vulnerable dependencies
```
- Keep `.editorconfig` as the style source; enable the .NET analyzers
  (`<AnalysisLevel>latest-recommended</AnalysisLevel>`); suppress a rule only with a justification.

## Pitfalls
- Sync-over-async, `async void`, forgotten `await` (warning CS4014 is an error, treat it so).
- Captive dependencies (scoped in singleton), `DbContext` shared across threads.
- `DateTime` without kind; use `DateTimeOffset` for instants.
- Large object graphs serialised with cycles; returning EF entities from APIs instead of DTOs.
- Swallowed `OperationCanceledException` turning cancellations into 500s.
