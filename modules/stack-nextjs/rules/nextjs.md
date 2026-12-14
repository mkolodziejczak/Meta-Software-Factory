# Next.js standards

Applies to Next.js applications. The React and TypeScript/JavaScript rules also apply. Check
which router the project uses: the App Router (`app/`) is the default for new code; a Pages
Router (`pages/`) codebase keeps its patterns. Follow the codebase
(`knowledge/conventions.md`) and check the Next.js version before using newer APIs.

## Layout (App Router)
- Routes are folders under `app/` with `page.tsx`; shared UI in `layout.tsx`; `loading.tsx`,
  `error.tsx` and `not-found.tsx` give every segment real loading, error and missing states.
- Route groups `(group)` organise without changing URLs; private folders `_components` keep
  non-route files next to the route that uses them. Shared code lives outside `app/` (for example
  `lib/`, `components/`), following the project.
- API endpoints are route handlers (`app/**/route.ts`) only when something outside the app calls
  them; the app's own mutations use server actions or the project's data layer.

## Server and client components
- Components are server components by default. Add `"use client"` only to the smallest leaf that
  needs state, effects, event handlers or browser APIs; pass server-fetched data down as props.
- Props crossing into a client component must be serialisable (no functions except server
  actions, no class instances).
- Never import server-only code (database clients, secrets, file system) into a client component;
  mark such modules with `import "server-only"`.
- Environment variables: only `NEXT_PUBLIC_*` reach the browser, and they are inlined at build
  time. Everything else is server-only; never prefix a secret with `NEXT_PUBLIC_`.

## Data fetching and caching
- Fetch on the server, in the component or a data function, close to where data is used; run
  independent fetches in parallel (`Promise.all`) to avoid waterfalls.
- Know the caching model of the project's Next.js version: whether `fetch` and route segments are
  cached by default, and how the project opts in or out (`cache`, `revalidate`, `dynamic`,
  `"use cache"`). State the intended freshness explicitly for every data source.
- After a mutation, revalidate what changed (`revalidatePath`, `revalidateTag`) or redirect; do
  not rely on the client to refetch.
- Stream slow parts with `Suspense` boundaries instead of blocking the whole page.

## Server actions and route handlers
- Server actions are public HTTP endpoints. In every action: authenticate, authorise the specific
  resource, validate the input with a schema, and return typed results or errors. Never trust ids
  or prices sent from the client.
- Route handlers validate input, set correct status codes, and never leak stack traces.
- Middleware is for cheap request-level concerns (redirects, headers, coarse auth checks); real
  authorisation happens next to the data access.

## Rendering, metadata and performance
- Use `generateMetadata`/`metadata` for titles and social tags; `next/image` with sizes for
  images; `next/font` for fonts; `next/link` for internal navigation.
- Keep client bundles small: heavy client-only libraries behind `next/dynamic`; avoid making a
  whole layout a client component.
- Static where possible (`generateStaticParams`), dynamic where the data requires it; know which
  one each route is (the build output says).

## Errors
- `error.tsx` boundaries per segment with a retry; `notFound()` and `redirect()` from the
  server instead of rendering empty pages. Log server errors with context, show users a safe
  message.

## Testing
- Unit and component tests with the project's runner and React Testing Library for client
  components and pure functions. Async server components are best covered end to end.
- Test server actions and route handlers as functions or HTTP endpoints with real validation and a
  test database where the project has one.
- Critical journeys get Playwright (or the project's tool) tests against a production build
  (`next build` then `next start`), not only the dev server, because caching and rendering differ.

## Pitfalls
- `"use client"` at the top of a layout or page, turning the whole tree into client code.
- Hydration mismatches from `Date.now()`, `Math.random()`, locale formatting or browser-only
  checks during render; compute these on the client after mount or pass them from the server.
- Stale data after mutations because nothing was revalidated; data cached that should be per user.
- Reading cookies or headers makes a route dynamic; doing it in a shared layout makes every page
  dynamic.
- Secrets leaking through `NEXT_PUBLIC_` or through props passed to client components.

## Before you finish
- [ ] `next build` succeeds (type check and lint included) and the affected routes behave in a
      production build
- [ ] Every server action and route handler authenticates, authorises and validates
- [ ] Client components are leaves; no server-only code imported into them
