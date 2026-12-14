# Full-stack standards

Applies when a backend and one or more clients (web, mobile, other services) are built together.
`backend.md`, `frontend.md` and `mobile.md` cover each surface; this file covers the seams between
them, which is where full-stack work usually breaks.

## The contract is the source of truth

- The API between server and clients is written down in a machine-readable contract: an OpenAPI
  document, protobuf/gRPC definitions, a GraphQL schema, or a shared typed package. Find which
  one this project uses (see `knowledge/project.md`) and treat it as the interface everyone
  builds against.
- Contract-first: when a feature needs an API change, change the contract first, then the
  server, then regenerate the clients, then change the clients. Do not let the server
  "become" the contract by accident.
- If the contract is generated from server code (annotations, framework introspection), the
  generation step is part of the change: run it and commit the result.
- Clients use **generated** code or the shared typed package for requests and response types.
  Never hand-edit generated files; never hand-write a second copy of a response type in a client.
- Field names, casing, nullability, enum values, date formats and error codes are identical in
  the contract, the server and every client. A mismatch here compiles and fails at runtime.

## Order of a cross-surface change

1. Update the contract (new endpoint, field, error code) and review it as an interface.
2. Implement and test it on the server (behavioural tests against the real router and database).
3. Regenerate every client from the updated contract; fix compile errors in the clients.
4. Implement the client behaviour, including its loading, empty and error states.
5. Exercise the whole path end to end: client → real server → real database and back.
6. In the report, list every surface touched and the regeneration commands run.

A feature that works on the server but has no client path, or a client screen against a mocked
API that does not exist, is not done.

## Compatibility with what is deployed

- Web clients and servers may deploy at different moments; mobile apps stay installed for months.
  The server must accept requests from every client version still supported.
- Safe changes: add an endpoint, add an optional request field, add a response field. Clients
  must ignore unknown response fields and tolerate unknown enum values.
- Unsafe changes (renaming, removing, changing a type or meaning, making a field required) need
  a versioned endpoint or an expand → migrate → contract sequence: ship the new shape alongside
  the old one, move every client, then remove the old one in a later change.
- Database migrations follow the same rule: compatible with the server code currently deployed.

## Shared semantics

- **Errors:** one error shape and a stable set of error codes, documented in the contract. Every
  client maps them to user-facing messages in one place; none of them parses `message` text.
- **Auth:** one mechanism across clients (session cookie, bearer tokens with refresh). Token
  refresh, expiry and logout behave the same everywhere; a `401` leads to re-authentication, a
  `403` to an explanation, never to a silent retry loop.
- **Validation:** the server is the authority. Clients validate for speed using the same rules
  (shared schema where possible) and show server validation errors on the right fields.
- **Time and money:** UTC timestamps in ISO-8601 on the wire, converted for display only in the
  client; money in minor units or decimal strings with an explicit currency.
- **Pagination and sorting:** one convention for all list endpoints, implemented once per client.

## Running the whole system locally

- There is one documented way to start the full system for development and tests (compose file,
  task runner, scripts): database, server with migrations and seed data, and each client pointed
  at that server. Use it; if it is missing or broken, say so in the report rather than testing
  clients against nothing.
- Configuration that differs per environment (API base URL, feature flags) comes from
  environment/config files, never hard-coded in client code.
- Seed data is deterministic so end-to-end tests can rely on it.

## Testing across surfaces

- Each surface keeps its own fast tests (server behavioural tests, client component tests with
  the network mocked at the HTTP boundary).
- **Contract tests** keep mocks honest: client mocks and fixtures are generated from, or validated
  against, the same contract the server is tested against.
- **End-to-end tests** for the main journeys drive a real client (browser or emulator) against
  the real server and database: create something in the client, check it persisted, see it
  reflected back. They cover at least one error path (validation error surfaced on the right
  field, an unauthorized action refused).
- When a client test fails because the server changed, fix the contract or the client; do not
  loosen the test.

## Checklist

- [ ] Contract updated first; server and every client agree with it
- [ ] Clients regenerated (commands listed in the report); no hand-edited generated code
- [ ] Change is compatible with deployed clients, or versioned
- [ ] Errors, auth and validation behave the same on every client
- [ ] End-to-end path exercised through the real server for each affected client
