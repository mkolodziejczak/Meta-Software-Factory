# Backend standards

Applies to services, APIs, workers and anything that owns data. Stack-specific rules (e.g.
`go.md`, `python.md`) add the idioms; this file is the shape. Where the codebase already has a
consistent convention (error envelope, URL style, pagination), follow it.

## API design

- **Resources, not verbs.** `GET /orders`, `POST /orders`, `GET /orders/{id}`,
  `PATCH /orders/{id}`, `DELETE /orders/{id}`. Plural nouns, nesting at most two levels
  (`/orders/{id}/items`). Actions that are not CRUD get a sub-resource (`POST /orders/{id}/cancel`).
- **Status codes mean something.** `200` read/update, `201` create (with `Location`), `204` no
  body, `400` malformed, `401` not authenticated, `403` not allowed, `404` absent (also for
  resources the caller may not know exist), `409` conflict/state violation, `422` validation,
  `429` rate limited, `500` bug, `503` dependency down. Never `200` with an error in the body.
- **One error shape** for the whole API, e.g. `{"error": {"code": "order_not_found",
  "message": "…", "details": {…}}}`. `code` is stable and machine-readable; clients branch on it,
  never on `message`.
- **Pagination** on every list endpoint from day one (cursor-based for large or changing sets,
  `limit` with a server-side maximum). Filtering and sorting via query parameters with an
  allow-list of fields.
- **Idempotency.** `PUT`/`DELETE` are idempotent. Creation endpoints that clients may retry accept
  an idempotency key. Webhook and queue consumers tolerate duplicate delivery.
- **Contract first.** If the service publishes an OpenAPI/protobuf/GraphQL schema, the schema
  and the implementation change together, in the same change, and generated clients are
  regenerated (never hand-edited).
- **Compatibility.** Additive changes only on a published API: new optional fields, new
  endpoints. Renames, removals and type changes need a new version or a deprecation period.
- Timestamps in UTC, ISO-8601 on the wire. Money as integer minor units or decimal strings,
  never floats. IDs opaque to clients.

## Validation and boundaries

- Validate every input at the edge (types, ranges, lengths, formats, enums) and reject early
  with `400`/`422` and field-level details. Business invariants are enforced again in the domain
  layer, not only in the handler.
- Limit request body size, page size, upload size, and query complexity.
- Handlers are thin: decode → validate → call a service → map the result. Business logic never
  lives in handlers, ORM models or SQL triggers nobody can see.
- Never leak internals in responses: no stack traces, SQL errors, file paths, or library names.
  Log them with a correlation id and return that id.

## Data and persistence

- **Parameterised queries only.** Never build SQL, shell commands or queries for any store by
  concatenating input.
- **Transactions** for multi-write operations and read-then-write sequences (with row locks or
  optimistic versioning where concurrent updates are possible).
- **No N+1.** Load related rows in one query (join or batched `IN`), select only the columns you
  need, filter and paginate in the database.
- **Integrity in the schema:** primary keys, foreign keys with explicit `ON DELETE`, `NOT NULL`,
  unique constraints, check constraints. The application is not the only writer forever.
- Types: decimals for money, timestamps with time zone, UUID/bigint ids, JSON columns only for
  genuinely schemaless data. Index foreign keys and columns used in `WHERE`/`JOIN`/`ORDER BY`.
- **Migrations:** one change per migration, reversible (a working down step or a documented
  forward-fix), never edit a migration that has run anywhere shared. They must work with the
  code currently deployed: add column (nullable or with default) → deploy code → backfill →
  constrain; remove usage in code before dropping a column. Data backfills are separate,
  batched and idempotent.

## Security

- Every route is authenticated unless it is deliberately public, and every handler checks
  **authorization on the specific resource** (object-level: can *this* user see *this* order?).
  Tests cover the denied case.
- Secrets come from the environment or a secret store, never the repository, logs or error
  messages. No default credentials.
- Hash passwords with a slow KDF (argon2id, bcrypt, scrypt). Compare secrets in constant time.
- Outbound requests to user-supplied URLs are an SSRF risk: allow-list hosts.
- Deserialise only into explicit types; reject unknown fields where input must be strict.
- CORS: explicit origins, never `*` with credentials. Rate-limit authentication and expensive
  endpoints.

## Reliability and performance

- Timeouts on every outbound call (database, HTTP, queue), retries only for idempotent operations
  with exponential backoff and jitter, and a bounded number of attempts.
- Long work goes to a background job, not a request. Jobs are idempotent and resumable.
- Health endpoints: liveness (process up) and readiness (dependencies reachable) separately.
- Graceful shutdown: stop accepting, drain in-flight requests, close pools.
- Cache only with an explicit invalidation story and TTL.

## Observability

- Structured logs (key/value or JSON) with a request/correlation id on every line; one log line
  per handled error, at the layer that handles it. Never log secrets, tokens or full personal data.
- Metrics for request rate, error rate and latency per route; traces across service calls when
  the project has tracing.

## Testing a service

- **Behavioural tests drive the real router** in-process (with real middleware: auth, validation,
  error mapping) against a **real ephemeral database** with migrations applied, not mocks of your
  own repository layer. Assert on status code, response body, and the resulting state.
- Cover per endpoint: the happy path, validation failures, not found, unauthorized and forbidden,
  conflicts, and pagination boundaries.
- Fake only what you do not own and cannot run (third-party APIs, payment providers, email):
  a local fake server or a recorded contract, behind the same client interface production uses.
- Migrations are tested: apply on an empty database and on a copy of the previous schema with
  data; run the down step where one exists.
- Each test sets up its own data and does not depend on order; use transactions rolled back per
  test or unique ids per test.

## Checklist

- [ ] Correct status codes and the project's single error shape
- [ ] Input validated at the edge; authorization checked per resource
- [ ] Queries parameterised; no N+1; transactions where needed
- [ ] Migration reversible and compatible with the running code
- [ ] Contract/schema and generated clients updated in the same change
- [ ] Behavioural tests for success and every error class, against a real database
