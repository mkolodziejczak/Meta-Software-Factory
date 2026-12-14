# Swift / iOS standards

Applies to iOS apps and Swift packages here. Follow the UI toolkit (SwiftUI or UIKit), architecture,
minimum OS version and Swift language mode the project already uses.

## Project layout
- Feature code in Swift packages (local SPM packages per feature/core layer) with the app target
  as a thin composition root; packages depend inwards (Features → Core), never on each other.
- Dependencies through Swift Package Manager with pinned versions (`Package.resolved` committed).
- Configuration per build configuration (xcconfig files), not hard-coded; no secrets in the repo
  or the bundle.

## Swift idioms
- Value types (`struct`, `enum`) by default; `final class` when identity or reference semantics
  are needed. Protocols for boundaries you need to substitute, not for every type.
- `let` over `var`; `private`/`fileprivate` by default; `internal` is the module API, `public`
  only in packages that export it.
- Optionals handled with `guard let`/`if let`/`??`; no force unwrap (`!`) or `try!` outside tests
  and truly impossible cases (and then with a comment).
- Enums with associated values for states and results; exhaustive `switch` without `default` where
  the cases are yours.
- Naming per the Swift API Design Guidelines: clarity at the point of use, argument labels read as
  phrases, `isX`/`hasX` for booleans.

## Concurrency
- Swift concurrency (`async`/`await`, `Task`, actors) for new code; enable strict concurrency
  checking (Swift 6 mode or `-strict-concurrency=complete`) and fix the warnings rather than
  marking types `@unchecked Sendable`.
- UI state and view models are `@MainActor`; heavy work happens off the main actor.
- Structured concurrency: child tasks via `async let`/task groups; unstructured `Task {}` only with
  a stored handle that is cancelled when the owner goes away. Check `Task.isCancelled` /
  `try Task.checkCancellation()` in long work.
- No completion-handler pyramids in new code; wrap old APIs with `withCheckedThrowingContinuation`
  and resume exactly once.

## UI and state
- SwiftUI: views are small and stateless where possible; state owned by one place
  (`@State` for local view state, an `@Observable` model for screen state, injected via the
  environment or initialisers). Do not create models in a view `body`.
- Screens render loading, content, empty and error states explicitly.
- UIKit: keep view controllers thin; no networking or persistence in them.
- Accessibility: labels for images/icons, Dynamic Type, VoiceOver order, contrast, hit targets
  ≥ 44pt. Localise user-visible strings (String Catalogs).

## Errors, networking, data
- Typed errors (`enum NetworkError: Error`) mapped at the boundary to user-facing messages; never
  silently `try?` an operation whose failure the user should see.
- `URLSession` with async APIs, timeouts, status-code checks, `Codable` models decoded at the
  boundary; one API client, injected.
- Persistence through the project's choice (SwiftData, Core Data, GRDB); migrations tested;
  Keychain for credentials, never `UserDefaults`.

## Testing
- **Swift Testing** (`@Test`, `#expect`, parameterised tests) for new tests where the toolchain
  supports it; XCTest where the project uses it. Both may coexist.
- Test view models and services through their public API with fakes for the network/persistence
  boundary (protocol-based injection, or `URLProtocol` stubs for the real `URLSession` stack):
  ```swift
  @Test func showsErrorWhenLoadingFails() async {
      let model = OrdersModel(api: FailingOrdersAPI())
      await model.load()
      #expect(model.state == .failed(.offline))
  }
  ```
- `async` tests await the real work; use `confirmation` / expectations with timeouts, never
  `sleep`.
- **UI tests** (XCUITest) for a few critical flows, driven by accessibility identifiers and launch
  arguments that point the app at a stubbed or seeded backend.
- Snapshot tests only with fixed devices, locales and appearance; update snapshots deliberately.

## Tooling
```bash
xcodebuild -scheme App -destination 'platform=iOS Simulator,name=<device>' build test
swift build && swift test            # for Swift packages
swiftlint                            # lint (if configured; --strict in CI)
swift-format lint -r . / swiftformat --lint .   # whichever the project uses
```
- Building and testing need Xcode on macOS. Use the scheme and destination Configure recorded.
- Warnings are treated as errors for new code; do not disable a lint rule inline without a reason.

## Pitfalls
- Retain cycles in closures (`[weak self]` where the closure outlives the call) and in delegates
  (`weak var delegate`).
- Updating UI off the main actor; data races hidden by disabled concurrency checks.
- Force unwrapping decoded or user-provided data.
- Doing work in `body` or `init` of SwiftUI views (they are recreated often).
- Differences between Debug and Release (optimisation, entitlements, ATS): test a Release build
  of anything security- or performance-sensitive.
