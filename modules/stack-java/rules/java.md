# Java standards

Applies to every Java module here. Follow the JDK version, build tool (Maven or Gradle),
framework and conventions the project already uses.

## Layout and build
- Standard layout: `src/main/java`, `src/main/resources`, `src/test/java`. Packages by feature
  (`com.example.orders`), not by layer only (`controllers`, `services` for everything).
- Use the build wrapper committed in the repo (`./mvnw`, `./gradlew`), never a globally installed
  version. Dependency versions in one place (BOM, `dependencyManagement`, version catalog).
- Multi-module builds: modules depend inwards (api → domain); no cycles.
- Target a current LTS JDK; set `--release` so the bytecode level is explicit.

## Language idioms
- `record` for immutable data carriers and DTOs; `sealed` interfaces + pattern matching `switch`
  for closed hierarchies; `var` only when the type is obvious from the right-hand side.
- Immutability by default: `final` fields, `List.of`/`Map.of` or defensive copies; no setters on
  domain objects without a reason.
- Null: never return `null` for collections (return empty); `Optional` as return type for
  "maybe absent", never as field or parameter. Validate parameters (`Objects.requireNonNull`) at
  public boundaries; use the project's nullness annotations if present.
- Naming: `PascalCase` types, `camelCase` members, `UPPER_SNAKE` constants; no Hungarian notation.
- Streams where they read clearly; loops where they are clearer. No side effects inside streams.
- `java.time` only (`Instant`, `LocalDate`, `Duration`); inject a `Clock` for testability.

## Exceptions
- Unchecked exceptions for programming errors and most domain failures; specific exception types
  that a handler can map (`OrderNotFoundException`). Checked exceptions only when the caller can
  really recover.
- Never swallow: no empty `catch`, no `catch (Exception e) { log; return null; }`. Wrap with
  context and the cause: `throw new StorageException("saving order " + id, e)`.
- try-with-resources for every `AutoCloseable`.
- One central handler (`@RestControllerAdvice`) maps exceptions to RFC 7807 problem details; no
  stack traces to clients.

## Concurrency
- Executors (or virtual threads on JDK 21+) instead of raw threads; shut them down.
- Immutable shared state or `java.util.concurrent` types; never `synchronized` around I/O
  blocks you do not need; document thread-safety of shared classes.
- Timeouts on every network call; `CompletableFuture` chains handle exceptions explicitly.

## Spring (when used)
- Constructor injection (single constructor, no `@Autowired` on fields); `@ConfigurationProperties`
  records with validation for configuration; secrets from the environment.
- Thin controllers: validate (`@Valid`), delegate to a service, map to DTOs. Never expose JPA
  entities from the API.
- `@Transactional` on service methods, not controllers; know that self-invocation bypasses the proxy.
- JPA: avoid N+1 (fetch joins/entity graphs), `open-in-view: false`, migrations with Flyway or
  Liquibase in the repo; parameterised queries only.

## Testing
- JUnit 5 + AssertJ (or the project's stack); Mockito only for narrow collaborators at the edge.
- **Unit tests** for domain logic with plain objects.
- **Slice/integration tests** for behaviour through the real stack: `@SpringBootTest` with
  `MockMvc`/`WebTestClient`/`TestRestTemplate`, real database via Testcontainers (not an in-memory
  database with different SQL semantics).
  ```java
  @Test
  void creatingAnOrderReturns201AndPersistsIt() throws Exception {
      mvc.perform(post("/orders").contentType(APPLICATION_JSON)
              .content("{\"sku\":\"A1\",\"qty\":2}"))
         .andExpect(status().isCreated())
         .andExpect(jsonPath("$.qty").value(2));
      assertThat(orders.findAll()).singleElement().extracting(Order::qty).isEqualTo(2);
  }
  ```
- Name tests for behaviour; `@ParameterizedTest` for input variations; test failure paths
  (validation, not found, forbidden).
- Tests independent: clean database per test (transactions or truncation), no ordering, a fixed
  `Clock`, no `Thread.sleep` (use Awaitility for async).

## Tooling
```bash
./mvnw verify            # or ./gradlew check: compile, tests, static checks configured in the build
./mvnw spotless:apply    # or ./gradlew spotlessApply: formatting (google-java-format / palantir)
```
- Static analysis as the build configures it: Checkstyle, Error Prone, SpotBugs, PMD. Fix findings
  rather than suppressing; a suppression names the reason.
- Dependency checks (OWASP dependency-check, Dependabot) where configured.

## Pitfalls
- `equals` without `hashCode`; mutable objects as map keys; `==` on strings or boxed numbers.
- `BigDecimal` constructed from `double`; floats for money.
- Lazy-loading outside a transaction (`LazyInitializationException`) or silently N+1 inside one.
- Catching `InterruptedException` without restoring the interrupt flag.
- Static mutable state shared across tests.
