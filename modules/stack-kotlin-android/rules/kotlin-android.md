# Kotlin / Android standards

Applies to Android apps and Kotlin modules here. Follow the architecture, UI toolkit (Compose or
Views), DI framework and module structure the project already uses.

## Project layout
- Gradle modules by feature and layer (`:app`, `:feature:orders`, `:core:data`, `:core:ui`);
  dependencies point inwards; no feature depends on another feature directly.
- Dependency versions in the version catalog (`gradle/libs.versions.toml`); shared build logic in
  convention plugins, not copy-pasted `build.gradle.kts` blocks.
- Use the committed Gradle wrapper (`./gradlew`). Keep `minSdk`/`targetSdk`/`compileSdk` in one place.

## Kotlin idioms
- Immutable by default: `val`, `data class` with `copy`, read-only collection types in APIs.
- `sealed interface` for UI states, results and events; exhaustive `when` without `else`.
- Null safety: no `!!` in production code; model absence with nullable types and handle it.
- Extension functions for readability, not to hide side effects; scope functions sparingly.
- Naming per Kotlin conventions; `PascalCase` composables that emit UI, `camelCase` ones that return values.

## Architecture and state
- UI → ViewModel → (use cases) → repositories → data sources. The ViewModel exposes one
  `StateFlow<UiState>` (and one-off events via a channel or state flags); the UI only renders it
  and sends intents.
- Repositories are the single source of truth (local database first, network refreshes it) and
  expose `Flow`s; they map DTOs and entities to domain models.
- Survive configuration changes and process death: state in the ViewModel, `SavedStateHandle` for
  what must survive process death.
- Dependency injection through the project's framework (Hilt/Koin/manual); no service locators in
  composables.

## Compose (when used)
- Stateless composables taking state and callbacks (state hoisting); a thin stateful wrapper wires
  the ViewModel. Pass a `Modifier` parameter as the first optional parameter.
- Collect flows with `collectAsStateWithLifecycle()`; side effects only in `LaunchedEffect`,
  `DisposableEffect` with correct keys.
- Stable, immutable parameters to avoid recomposition; `remember`/`derivedStateOf` for expensive work;
  `key` for list items (`LazyColumn(items, key = { it.id })`).
- Accessibility: `contentDescription` for meaningful images, semantics for custom controls,
  touch targets ≥ 48dp, support font scaling and dark theme.

## Coroutines, errors, data
- Structured concurrency: `viewModelScope`/`lifecycleScope`; never `GlobalScope`. Inject
  dispatchers (`Dispatchers.IO` behind an interface) for testability.
- Never block the main thread: I/O and parsing on background dispatchers; StrictMode in debug.
- Do not catch `CancellationException` (rethrow it if you catch `Exception`).
- Map exceptions at the repository boundary to domain errors; the UI shows loading, content,
  empty and error states with a retry.
- Networking (Retrofit/Ktor) with timeouts and typed models (kotlinx.serialization/Moshi); Room
  with migrations tested; secrets never in the APK source.

## Testing
- **Local JVM tests** (JUnit 4/5 or Kotest) for ViewModels, use cases, repositories: real classes
  with fakes for data sources, `runTest` with a `StandardTestDispatcher`, `Turbine` to assert
  on flows.
  ```kotlin
  @Test fun `shows error state when loading fails`() = runTest {
      val vm = OrdersViewModel(FakeOrdersRepository(failWith = IOException()))
      vm.state.test {
          assertThat(awaitItem()).isEqualTo(UiState.Loading)
          assertThat(awaitItem()).isInstanceOf(UiState.Error::class.java)
      }
  }
  ```
- **Compose UI tests** (`createComposeRule`/`createAndroidComposeRule`) drive screens by what the
  user sees: `onNodeWithText`, `onNodeWithContentDescription`, test tags only when there is no
  user-visible handle. Robolectric runs them on the JVM where the project uses it.
- **Instrumented tests** (`androidTest`) for database migrations, platform integration and a few
  critical end-to-end flows; use idling resources / `waitUntil`, never `Thread.sleep`.
- Fakes over mocks; MockK only for narrow collaborators. Test failure paths and process-death
  restoration for important screens.

## Tooling
```bash
./gradlew assembleDebug                 # build
./gradlew testDebugUnitTest             # local JVM tests
./gradlew connectedDebugAndroidTest     # instrumented tests (needs a device/emulator)
./gradlew lint                          # Android lint
./gradlew detekt ktlintCheck            # if configured (or spotlessCheck)
```
- New code adds no new lint/detekt findings; do not grow the baseline files to pass a check.

## Pitfalls
- Leaking `Context`/`Activity` into ViewModels or singletons (use application context).
- Collecting flows without lifecycle awareness; work continuing in the background.
- Hard-coded strings and dimensions (use resources; support RTL and localisation).
- Runtime permissions not handled for denial and "don't ask again".
- R8/ProGuard stripping serialised models or reflection targets in release builds only: test a
  release build before calling a feature done.
