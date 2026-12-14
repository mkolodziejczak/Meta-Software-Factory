# PHP standards

Applies to every PHP package and application here. Follow the framework (Laravel, Symfony, …),
PHP version and conventions the project already uses.

## Basics
- Supported PHP version only (8.2+ for new code); declare it in `composer.json` (`"php": "^8.2"`).
- `declare(strict_types=1);` at the top of every new file.
- Composer for everything: PSR-4 autoloading (`"App\\": "src/"`), no manual `require` of classes,
  commit `composer.lock` for applications. Production installs use `--no-dev`.
- PSR-12 / PER coding style through the project's formatter; one class per file, file name =
  class name.

## Types and design
- Type every parameter, return and property (`?Type`, union types, `never`, `void`); `mixed` only
  at true boundaries. Use PHPDoc generics (`@return list<Order>`) where native types cannot say it.
- Immutable value objects with `readonly` properties/classes and named constructors; enums
  (backed enums) instead of string/int constants.
- Constructor injection through the framework container; no service locators or global state;
  `final` classes by default unless designed for extension.
- Keep controllers thin: validate input, call an application service, map the result to a response.

## Errors
- Exceptions, not `false`/`null` error codes. Domain-specific exception classes; catch specific
  types; never an empty `catch`.
- Convert errors to exceptions (frameworks do; plain scripts set an error handler). Never use `@`
  to suppress errors.
- One central handler maps exceptions to responses/log entries; users never see stack traces
  (`display_errors=Off` in production).

## Security
- SQL only through the query builder/ORM or prepared statements with bound parameters; never
  concatenate input into SQL, shell commands (`escapeshellarg` if you must shell out) or file paths.
- Escape output for its context (template engines auto-escape; never disable it for user data).
- Validate every request (framework validators/form requests); mass-assignment protection on.
- CSRF protection on state-changing forms; `password_hash`/`password_verify`; secrets from the
  environment, never committed.
- Do not `unserialize()` untrusted data; use JSON.

## Data
- Migrations in the repo, reversible, one change each; never edit a deployed migration.
- Avoid N+1 queries (eager loading); paginate lists; transactions for multi-write operations.
- Dates with `DateTimeImmutable` and explicit time zones; inject a clock for testability.

## Testing
- PHPUnit (or Pest, if the project uses it) under `tests/`, split `Unit` and `Feature`/`Integration`.
- **Feature tests** drive the real HTTP kernel (Laravel `$this->postJson(...)`, Symfony
  `WebTestCase` client) against a real test database (refreshed per test) and assert on response
  and resulting state:
  ```php
  public function test_creating_an_order_returns_201_and_stores_it(): void
  {
      $response = $this->postJson('/api/orders', ['sku' => 'A1', 'qty' => 2]);
      $response->assertCreated()->assertJsonPath('data.qty', 2);
      $this->assertDatabaseHas('orders', ['sku' => 'A1', 'qty' => 2]);
  }
  ```
  Pest equivalent: `it('stores the order', function () { ... });`.
- **Unit tests** for domain logic and value objects without the framework booted.
- Fake external services at their boundary (HTTP client fakes, queue/mail fakes); do not mock the
  class under test or the ORM.
- Data providers / datasets for input variations; test validation failures and authorisation
  denials, not only the happy path.

## Tooling
```bash
composer install
vendor/bin/phpunit            # or vendor/bin/pest, or the framework's test command
vendor/bin/phpstan analyse    # static analysis at the project's level (Psalm if used instead)
vendor/bin/php-cs-fixer fix   # or vendor/bin/pint / phpcbf, whatever the project uses
composer audit                # known vulnerable dependencies
```
- Raise the PHPStan level over time; new code passes the configured level without new baseline
  entries. Do not add to the baseline to make a check pass.

## Pitfalls
- Loose comparisons (`==`, `in_array` without `true`) with mixed types; use `===`.
- Floats for money (use integer minor units or a decimal library).
- Relying on array ordering/keys after `array_filter` (re-index with `array_values`).
- Long-running workers (queues, Octane/RoadRunner) leaking state between requests through statics.
- Time zones: server default vs application setting; store UTC.
