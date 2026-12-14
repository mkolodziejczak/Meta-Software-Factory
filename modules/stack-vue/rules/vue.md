# Vue standards

Applies to Vue 3 code (Vite, Nuxt, or a component library). The TypeScript/JavaScript rules also
apply. A Vue 2 or Options API codebase keeps its style: follow the codebase
(`knowledge/conventions.md`) and do not mix styles in one component.

## Components
- Single-file components with `<script setup>` (with `lang="ts"` when the project uses
  TypeScript) and the Composition API for new code.
- Multi-word component names (`OrderList`, not `List`); PascalCase file names and PascalCase in
  templates. One component per file.
- Props are a contract: declare them with types (`defineProps<{ … }>()`) and defaults
  (`withDefaults`), never mutate them. Child-to-parent communication goes through typed
  `defineEmits`; two-way binding through `defineModel` / `v-model`.
- Keep templates declarative: move logic beyond a simple expression into `computed` properties or
  functions. No `v-if` and `v-for` on the same element; give `v-for` a stable `:key` from the data.
- Small components with a single responsibility; use slots for composition instead of many
  configuration props.

## Reactivity
- `ref` for primitives and values you replace; `reactive` only for objects you mutate in place.
  Destructuring a `reactive` object or props loses reactivity: use `toRefs`, or access via
  `props.x`.
- Derive with `computed` instead of copying into state with a watcher. `computed` getters are pure:
  no side effects, no async.
- `watch`/`watchEffect` are for side effects (fetching, storage, imperative APIs). Watch the
  specific source; use `{ immediate }` or `{ deep }` deliberately. Clean up with the `onCleanup`
  argument or `onUnmounted`.
- Large immutable data (lists from the server you never mutate) can use `shallowRef` to avoid
  deep proxying.

## Composables and stores
- Reusable stateful logic goes into `useX` composables in `composables/`; they return refs and
  functions, and register their own cleanup.
- Shared state lives in Pinia stores (setup-style stores for new code), one store per domain.
  Keep server data in a data-fetching layer or the store's actions, with loading and error state.
- Do not reach into another component's internals with template refs when props/events would do.

## Routing and data
- Use the router's lazy-loaded route components for anything heavy. Guards for auth checks on the
  client are convenience; the server still enforces access.
- Filters, tabs and pagination live in the route query so reloads and links keep them.
- Abort or ignore stale requests when parameters change quickly.

## Forms
- `v-model` with modifiers (`.trim`, `.number`) on inputs; validate on the client for feedback
  and again on the server. Disable submit while pending; show errors at the field.

## Accessibility and styling
- Semantic HTML: buttons for actions, links for navigation, labels for every input, visible
  focus, keyboard support for custom widgets, accessible names for icon buttons.
- Use the project's styling approach (scoped styles, CSS Modules, Tailwind, a component library)
  and its tokens; avoid `!important` and deep selectors into child components.
- `v-html` only with sanitised content; never with user input.

## Testing
- Vue Test Utils or Testing Library for Vue with the project's runner (usually Vitest). Mount the
  component, interact as a user (`await user.click(...)` or `await wrapper.trigger(...)`), and
  assert on rendered output and emitted events, not on internal refs.
- `await` DOM updates (`nextTick`, `flushPromises`, `findBy…`) instead of timers.
- Provide real Pinia (`createTestingPinia` only when you need to stub actions) and a real router
  where the component depends on them; mock the network at the boundary (MSW).
- End-to-end tests in a real browser for critical journeys (Playwright or the project's tool).

## Tooling and pitfalls
- Type-check templates with `vue-tsc --noEmit` (plain `tsc` does not read `.vue` files). Lint with
  eslint-plugin-vue in the project's configuration.
- Losing reactivity by destructuring; replacing a `reactive` object wholesale; forgetting `.value`
  in script (templates unwrap automatically).
- Mutating props, or objects inside props, from the child.
- Watchers that set the state they watch (loops); async `computed`.
- Nuxt: code in `setup` runs on the server too; guard browser-only APIs and use the framework's
  data helpers so data is not fetched twice.

## Before you finish
- [ ] `vue-tsc --noEmit` and lint clean for the files you touched
- [ ] Props typed and never mutated; events declared
- [ ] Component tests assert on rendered behaviour and pass
