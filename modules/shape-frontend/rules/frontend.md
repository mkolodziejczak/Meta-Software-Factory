# Frontend standards

Applies to web user interfaces. Framework rules (`react.md`, `vue.md`, `angular.md`, …) add the
idioms; this file is the shape. Identify the project's existing choices first (component
library, styling approach, state and data libraries, test tools) and stay inside them.

## Components

- **Single responsibility.** If you need "and" to describe a component, split it. Split also
  when it passes a few hundred lines, mixes data fetching with layout, or is hard to test.
- **Presentational vs. container.** Components that render take data and callbacks as props;
  components that fetch or orchestrate hold no styling of their own. This keeps most of the UI
  testable without a network.
- Props: few (more than ~7 means the component does too much), typed, with sensible defaults.
  Booleans named `isX`/`hasX`; event props `onX`, internal handlers `handleX`.
- Reuse the project's design-system components before writing new ones. A new primitive
  (button, modal, input) needs a reason.

## State

- Keep state as local as possible; lift it only when two siblings need it. Prop-drilling three or
  more levels → composition or context/store.
- **Server state is not client state.** Use the project's data library (query cache, store,
  service) for anything fetched; do not copy fetched data into local state and let it go stale.
- Derive, do not duplicate: compute values from existing state instead of storing them twice.
- URL is state: filters, tabs, pagination and selected items that a user would bookmark or share
  live in the route/query string.

## Data and every UI state

- Every view that loads data renders four states deliberately: **loading** (skeleton or
  spinner, no layout jump), **empty** (explains and offers the next action), **error** (says what
  failed and offers retry; never a blank screen or raw error text), and **success**.
- Cancel or ignore stale requests when inputs change (race conditions on fast typing).
- Optimistic updates only with a rollback on failure.
- Talk to the backend through the generated or shared API client, never ad-hoc `fetch` calls
  scattered through components with hand-typed response shapes.

## Forms

- Every input has a visible `<label>` (placeholder is not a label). Errors appear next to the
  field, are announced to assistive technology, and say how to fix the value.
- Validate on the client for speed, and treat the server's validation errors as the truth:
  map them back to fields.
- Disable or guard the submit button while submitting; prevent double submission.
- Keep user input on failure; never clear a form because the request failed.

## Accessibility (WCAG 2.2 AA is the floor)

- Semantic HTML first: `<button>` for actions, `<a href>` for navigation, `<nav>`, `<main>`,
  `<header>`, lists for lists, tables for tabular data. ARIA only when no native element exists,
  and then the full pattern (role, state, keyboard).
- Everything works with the keyboard: logical tab order, Enter/Space activate, Escape closes
  dialogs and menus, focus is trapped inside modals and returned to the trigger on close.
  Focus is always visible.
- Icon-only buttons have an accessible name. Informative images have `alt` text; decorative
  images `alt=""`.
- Text contrast at least 4.5:1 (3:1 for large text and UI boundaries). Never convey meaning by
  colour alone.
- One `<h1>` per page, no skipped heading levels. Dynamic updates that matter are announced
  (`aria-live="polite"`). Respect `prefers-reduced-motion`.

## Layout and styling

- Mobile-first, fluid layouts (`max-width`, grid `minmax`, flex wrap) with the project's
  breakpoints. Touch targets at least 44×44 px. Body text at least 16 px.
- One styling approach — the one the project uses (utility classes, CSS modules, CSS-in-JS,
  BEM). Never mix them. Use design tokens (colours, spacing, radii, type scale) instead of
  literal values. `!important` means the approach is being fought; fix the cause.
- Test at narrow (~360 px) and wide widths; long text, translations and missing images must not
  break layout.

## Performance

- Budget what ships: code-split by route, lazy-load heavy, rarely used parts, avoid importing a
  whole library for one function. Check bundle size when adding a dependency.
- Images: right size and format, `width`/`height` set (no layout shift), lazy below the fold.
- Avoid unnecessary re-renders of large lists; virtualise lists of hundreds of rows.
- No blocking work on the main thread on input; debounce expensive handlers.

## Security

- Never inject HTML from data (`innerHTML` and its framework equivalents) unless it is sanitised
  with a vetted sanitiser. Framework escaping is the default; do not bypass it.
- No secrets in frontend code or build-time env vars exposed to the client: everything shipped is
  public.
- Tokens: prefer httpOnly cookies managed by the backend; never put long-lived tokens in
  `localStorage`. Use the project's CSRF mechanism for cookie-authenticated mutations.
- Validate redirects (`?next=`) against an allow-list of internal paths.

## Testing

- **Component tests** render the component and interact the way a user does: find elements by
  role, label and visible text (not CSS classes or test ids, unless nothing else is stable),
  click and type, assert on what the user then sees. Mock the network at the HTTP boundary
  (request interception), not your own modules.
- **End-to-end tests** (Playwright or the project's tool) drive the real app in a browser against
  a real or seeded backend for the main user journeys: sign-in, the core workflow, error paths.
  Wait on conditions (element visible, request finished), never fixed sleeps.
- Every new view gets at least: renders the success state, the empty state, the error state, and
  one meaningful interaction.
- Snapshot tests are not behavioural tests; do not add them as proof a feature works.
- Run an automated accessibility check (e.g. axe) in component or e2e tests where the project
  supports it.

## Checklist

- [ ] Uses existing components, styling approach and data client
- [ ] Loading, empty, error and success states all handled
- [ ] Keyboard operable, labelled, visible focus, sufficient contrast
- [ ] Works at narrow and wide widths
- [ ] No unsanitised HTML, no secrets in the bundle
- [ ] Component tests by role/label; e2e for changed user journeys; seen in a real browser
