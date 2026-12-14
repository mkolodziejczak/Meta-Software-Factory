# Mobile app standards

Applies to iOS and Android apps, native or cross-platform. Stack rules (`flutter.md`,
`kotlin-android.md`, `swift-ios.md`) add the idioms; this file is the shape.

## Architecture and state

- Layers: UI (screens, widgets/views) → state holders (view models, blocs, controllers) →
  repositories → data sources (API client, local database). UI never calls the network or the
  database directly.
- State flows one way: the state holder exposes immutable UI state; the UI renders it and sends
  events back. One source of truth per piece of data.
- Every screen models its states explicitly: loading, content, empty, error (with retry), and
  offline where relevant. No screen can get stuck on a spinner.
- Navigation is centralised (one router/graph), supports deep links where the app has them, and
  survives process death: restore the screen and its inputs, not just the route.
- Dependency injection (constructor injection or the project's container) so screens and state
  holders can be tested with fakes.

## Networking on real devices

- Assume the network is slow, flaky or absent. Every call has a timeout, errors are mapped to
  user-meaningful states, and retries are bounded with backoff (only for idempotent requests).
- Use the generated or shared API client. When the backend contract changes, regenerate the
  client; never hand-edit generated code.
- Tolerant parsing: unknown fields and unknown enum values must not crash the app (servers
  evolve faster than installed apps). Missing optional fields have defaults.
- Pagination for lists; never download unbounded collections.
- Cancel requests tied to a screen when it goes away.

## Offline and local data

- Decide per feature: online-only (clear offline message), cached read (show stale data with an
  indicator), or offline-first (local writes queued and synced). Write the decision down.
- Local database schema changes need migrations, tested from every shipped schema version.
  Never wipe user data to "fix" a migration.
- Queued writes are idempotent on the server (client-generated ids or idempotency keys) and
  resolve conflicts deliberately.

## Lifecycle, permissions, platform

- Handle background/foreground transitions, configuration changes (rotation, dark mode, font
  size) and low-memory kills without losing user input.
- Ask for permissions in context, at the moment the feature needs them, with an explanation;
  handle denial and "don't ask again" gracefully with a path to settings. Request the minimum.
- Respect platform conventions (back navigation on Android, swipe-back and safe areas on iOS);
  test on both platforms when the app ships on both.
- Background work uses the platform's scheduler (WorkManager, BGTaskScheduler, or the framework
  equivalent), not timers that die with the process.

## Security and privacy

- Secrets and tokens in the platform's secure storage (Keychain, Keystore-backed storage), never
  in plain preferences, files, logs or source. Anything compiled into the app is public: no API
  secrets in the binary.
- HTTPS only; certificate pinning only if the project does it and has a rotation plan.
- Do not log personal data or tokens, including in crash reports and analytics.
- Validate deep link parameters like any untrusted input.

## Accessibility

- Every interactive element has an accessibility label; images are labelled or marked
  decorative; touch targets at least 44 pt (iOS) / 48 dp (Android).
- Support dynamic type / font scaling without truncating essential text; check contrast; never
  rely on colour alone; respect reduce-motion settings.
- Screen reader order matches visual order; custom controls expose their role and state.

## Performance

- Never block the main/UI thread with I/O, JSON parsing of large payloads or database work.
- Lists are lazy/recycled; images are downsampled to display size and cached.
- Watch app start time: defer non-essential initialisation. Watch app size when adding
  dependencies.
- Battery: no polling where push or platform scheduling works; batch network work.

## Compatibility and release

- Installed app versions live for months. Backend changes must stay compatible with every
  supported app version; use feature flags or minimum-version checks for breaking changes.
- Respect the project's minimum OS versions; guard newer APIs with availability checks.
- Version name/code (build number) bumps follow the project's scheme; never reuse a build
  number. Signing keys and store credentials never enter the repository.

## Testing

- **Unit tests** for state holders and repositories with fake data sources: given an event,
  assert the emitted UI states in order, including loading and error.
- **Widget/component tests** render real screens with fake repositories and interact by visible
  text, semantics labels or keys: tap, type, scroll, then assert what the user sees. Cover the
  content, empty, error and loading states of every new screen.
- **UI/integration tests** on an emulator or simulator for the main journeys (launch, sign-in,
  core flow), against a local or seeded backend. Wait for conditions, never fixed sleeps.
- Test on small and large screens, with large font settings, and in dark mode for screens you
  change.
- Local database migrations get tests from older schema versions.

## Checklist

- [ ] Screen states explicit: loading, content, empty, error (+ offline)
- [ ] No I/O on the main thread; requests cancelled with their screen
- [ ] Tolerant parsing; API client regenerated, not hand-edited
- [ ] Secrets in secure storage; no personal data in logs
- [ ] Accessible labels, font scaling, touch target sizes
- [ ] Compatible with installed app versions
- [ ] State-holder unit tests, widget tests for new screens, run on an emulator/simulator
