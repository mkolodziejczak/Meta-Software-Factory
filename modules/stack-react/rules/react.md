# React standards

Applies to React code, in JavaScript or TypeScript, in any setup (Vite, Next.js, React Native
web, a design system). The TypeScript/JavaScript rules also apply. Where the codebase
consistently does otherwise, follow the codebase (`knowledge/conventions.md`).

## Components
- Function components and hooks only. One component per file for anything non-trivial; name the
  file after the component.
- Single responsibility: if describing it needs "and", split it. Keep props few (under ~7) and
  typed (TypeScript types or the project's prop validation). Booleans read `isOpen`/`hasError`;
  callbacks are `onX` as props and `handleX` inside.
- Compose with `children` and small pieces instead of configuration props and deep conditionals.
- Separate data from presentation where it helps testing: a container that fetches and a view
  that renders props.
- Keys in lists are stable ids from the data, never array indexes when items can move.

## State
- Keep state as local as possible; lift it only to the nearest common parent that needs it.
- Derive instead of storing: values computable from props or other state are computed during
  render (with `useMemo` only when measurably expensive), not mirrored into state.
- Server data is cache, not state: use the project's data library (TanStack Query, SWR, RTK
  Query, the framework's loaders) rather than `useEffect` + `useState` fetch code.
- Global client state (context, Zustand, Redux) only for truly app-wide values. Contexts that
  change often re-render every consumer; split them or use a store.
- URL state (filters, tabs, pagination) belongs in the URL so it survives reloads and sharing.
- Never mutate state; create new objects and arrays.

## Effects
- An effect synchronises with something outside React (subscriptions, timers, the DOM, a
  non-React widget). It is not for deriving data or reacting to events; do that in the event
  handler.
- Declare every dependency the effect reads (the hooks lint rule is authoritative); do not
  silence it. If the dependency list is wrong, restructure the code.
- Every effect that subscribes, starts a timer or a request cleans up (unsubscribe, clear,
  `AbortController`). Effects run twice in development strict mode on purpose: code must survive it.
- Rules of hooks: call hooks at the top level of components and custom hooks only, never in
  conditions or loops. Extract repeated hook logic into `useX` custom hooks.

## Forms and events
- Use the project's form approach (controlled inputs, React Hook Form, framework actions)
  consistently. Validate on the client for feedback and again on the server for truth.
- Disable or guard submit while pending; show errors next to the field and announce them.

## Performance
- Measure before optimising (React DevTools profiler). `memo`, `useMemo` and `useCallback` are
  for measured problems or stable identities passed to memoised children, not by default.
- Virtualise long lists; lazy-load heavy routes and components (`lazy` + `Suspense`).
- Avoid creating components inside other components (it remounts them every render).

## Accessibility
- Semantic elements first: `<button>` for actions, `<a href>` for navigation, `<label>` for every
  input, landmarks and one `<h1>` per page. ARIA only where HTML has no element for it.
- Everything works with the keyboard, focus is visible, dialogs trap and restore focus, Escape
  closes them. Icon-only buttons have an accessible name.
- Contrast at least 4.5:1 for text; never convey meaning by colour alone; respect
  `prefers-reduced-motion`.

## Styling
- Identify the project's styling approach (CSS Modules, Tailwind, CSS-in-JS, a component
  library) and use only that. Use design tokens or theme values, not hard-coded colours and sizes.

## Error handling
- Error boundaries around routes and independent widgets, with a useful fallback. Loading, empty
  and error states are designed, not afterthoughts.
- Never render untrusted HTML; `dangerouslySetInnerHTML` only with sanitised input and a comment.

## Testing
- React Testing Library (with the project's runner) for components: render, interact with
  `user-event`, assert on what the user perceives. Query by role and accessible name
  (`getByRole("button", { name: "Save" })`), then label and text; test ids last.
- Do not test implementation details (state values, hook internals, class names, snapshot dumps
  of whole trees). If a refactor that keeps behaviour breaks the test, the test was wrong.
- Use `findBy…`/`waitFor` for async UI, never timers. Mock the network at the boundary (MSW),
  not the data hooks.
- Critical user journeys get an end-to-end test in a real browser (Playwright or the project's
  tool) against the running app.

## Before you finish
- [ ] Hooks lint rule clean; no suppressed dependency warnings
- [ ] Loading, empty and error states handled; keyboard and screen-reader usable
- [ ] Component tests assert on user-visible behaviour and pass
