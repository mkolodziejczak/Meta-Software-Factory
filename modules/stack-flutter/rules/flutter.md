# Flutter / Dart standards

Applies to every Dart package and Flutter app in this project. Where the codebase already settled
a question (state management library, folder layout, code generation), follow it.

## Project layout
- `lib/` holds the code, `test/` the unit and widget tests, `integration_test/` the on-device
  flows. Mirror `lib/` paths in `test/` (`lib/src/cart/cart_model.dart` →
  `test/cart/cart_model_test.dart`).
- Organise by feature (`lib/features/cart/{data,domain,ui}`), not by type (`lib/widgets`,
  `lib/models` for everything). Shared code goes in `lib/core/` or a local package.
- Public API of a package is what `lib/<package>.dart` exports; implementation lives in `lib/src/`.
- Pin the SDK range in `pubspec.yaml` and commit `pubspec.lock` for apps (not for libraries).

## Dart idioms
- Sound null safety: no `!` unless you can say why the value cannot be null right there; prefer
  early returns, `??`, pattern matching and `late final` only with guaranteed initialisation.
- Immutable data: `final` fields, `const` constructors, `copyWith`. Equality through the project's
  choice (records, `equatable`, `freezed`); never hand-roll a half-correct `==` without `hashCode`.
- Prefer sealed classes plus `switch` expressions for states and results, so the compiler finds
  every unhandled case.
- Names: `UpperCamelCase` types, `lowerCamelCase` members, `snake_case` files, `_private`.
- No logic in `build()` beyond mapping state to widgets: no I/O, no heavy computation, no
  creating controllers.

## Widgets and state
- Small widgets with one responsibility; extract a widget class (not a helper method returning a
  widget) when a subtree is reused or rebuilds on its own.
- `const` widgets wherever possible; it is the cheapest rebuild optimisation.
- State lives with its owner: ephemeral UI state in a `StatefulWidget`, app/feature state in the
  project's state solution (Riverpod, Bloc, Provider…). Do not introduce a second one.
- Every controller, stream subscription, `AnimationController`, `TextEditingController`,
  `FocusNode` created in `initState` is disposed in `dispose`.
- After an `await` in a `State`, check `mounted` (or `context.mounted`) before using `context`.
- Keys: give list items stable `ValueKey`s from domain ids, never indexes, when items reorder.
- Navigation and routes through the project's router; deep links and back behaviour must work.

## Async, errors, data
- Every `Future` is awaited, returned, or explicitly `unawaited(...)` with a reason; the
  `unawaited_futures` lint stays on.
- Catch specific exceptions at the boundary (repository, API client) and map them to domain
  failures; the UI renders loading, data, empty and error states explicitly.
- Never swallow an error with an empty `catch`. Log with context and surface it.
- Network/JSON: typed models with generated or tested `fromJson`/`toJson`; validate at the
  boundary; never pass raw `Map<String, dynamic>` through the app.
- Generated code (`build_runner`, OpenAPI clients, l10n): regenerate with the project's command
  after changing a source; do not hand-edit `*.g.dart` / `*.freezed.dart`.
- Platform specifics (permissions, Info.plist / AndroidManifest entries) change together with the
  Dart code that needs them.

## Testing
- **Unit tests** (`package:test` / `flutter_test`) for models, repositories, state classes: drive
  the public API and assert on resulting state, not on internals.
- **Widget tests** for every screen and non-trivial widget: pump the real widget with its real
  state layer and fake only the outermost boundary (HTTP client, repository, platform channel).
  ```dart
  testWidgets('shows an error and a retry button when loading fails', (tester) async {
    await tester.pumpWidget(App(repository: FailingCartRepository()));
    await tester.pumpAndSettle();
    expect(find.text('Could not load your cart'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, 'Retry'));
    await tester.pump();
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
  });
  ```
- Find widgets by what the user sees (text, semantics label, role) or stable `Key`s; not by
  widget tree position.
- `pumpAndSettle` hangs on infinite animations; use `pump(duration)` there. Never `sleep`.
- Fakes over mocks for repositories; `mocktail`/`mockito` only for narrow collaborators.
- **Integration tests** (`integration_test/`) for critical end-to-end flows on a device or
  emulator; keep them few and deterministic (seeded backend, fixed clock).
- Golden tests only with fixed fonts and device size; regenerate goldens deliberately, never to
  make a red test green.

## Tooling
```bash
dart format .                      # format (CI: dart format --set-exit-if-changed .)
flutter analyze                    # analyzer with the project's analysis_options.yaml
flutter test                       # unit + widget tests
flutter test integration_test      # on a device/emulator
dart run build_runner build --delete-conflicting-outputs   # when the project generates code
```
- `analysis_options.yaml` includes `flutter_lints` or `very_good_analysis` (or the project's
  set); do not silence a lint with `// ignore:` without a comment saying why.

## Pitfalls
- `setState` after `dispose` (async callback without `mounted` check).
- Rebuilding a whole screen on every keystroke because state sits too high.
- `MediaQuery`/`Theme` lookups in `initState` (use `didChangeDependencies`).
- Unbounded `ListView` inside a `Column` (needs `Expanded` or `shrinkWrap` with care); use
  builders for long lists.
- Blocking the UI isolate with JSON parsing of large payloads (use `compute`/isolates).
- Hard-coded strings and sizes: user-visible text goes through localisation; layouts respect
  text scaling and small screens.
