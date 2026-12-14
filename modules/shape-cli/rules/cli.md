# Command-line tool standards

Applies to command-line tools. A CLI is used by people at a terminal and by scripts; both need it
to be predictable. Its commands, flags, output and exit codes are a public interface. Stack rules
add the language's argument-parsing and packaging idioms.

## Commands and flags

- Follow the conventions of the project's argument parser and the platform: `tool <command>
  [subcommand] [flags] [args]`, long flags `--dry-run`, short aliases only for frequent flags
  (`-v`, `-o`, `-f`), `--` ends flag parsing.
- Names are verbs for actions (`create`, `list`, `delete`) and consistent across commands: the
  same flag means the same thing everywhere (`--output`, `--force`, `--quiet`, `--verbose`).
- Every command and flag has help text; `--help` and `-h` work on every command and exit 0;
  `--version` prints the version. Help shows usage, a one-line description and an example.
- Required inputs are positional arguments or clearly required flags; the error for a missing one
  names it and shows usage.
- Destructive commands ask for confirmation when interactive and require an explicit `--yes`/
  `--force` when not; offer `--dry-run` where the effect is large.
- Renaming or removing a command or flag breaks scripts: keep the old name as a hidden alias with
  a deprecation warning on stderr.

## Output

- **stdout is for data, stderr is for everything else** (progress, warnings, errors, prompts).
  A user must be able to pipe stdout into another program without diagnostics mixed in.
- Human output by default; a machine-readable format on request (`--output json` or `--json`)
  with a stable schema. Never require scraping the human output.
- Detect whether stdout/stderr is a terminal: colours, spinners and progress bars only on a TTY,
  and honour `NO_COLOR` and `--no-color`. Non-TTY output is plain and line-oriented.
- Quiet by default for success in scripts (`--quiet` suppresses non-essential output, `--verbose`
  adds detail). Never print debug noise without a flag.
- Line endings and encoding: write UTF-8, newline-terminated lines; do not assume the terminal
  width.

## Exit codes

- `0` success, non-zero failure. Use a small, documented set: e.g. `1` general failure, `2`
  usage error (bad flags/arguments), and specific codes only when scripts need to distinguish
  conditions (not found, conflict). Never exit 0 after printing an error.
- Partial failure (some items failed) is a failure unless a flag says otherwise; report which
  items failed.
- Exceptions never escape as raw stack traces to users: catch at the top level, print a concise
  message on stderr (`tool: cannot read config.yaml: permission denied`), exit non-zero. Show the
  trace with `--verbose`/a debug env var.

## Errors people can act on

- Say what failed, why, and what to do: name the file, the flag, the value. Suggest the closest
  valid command or flag on a typo.
- Validate all inputs before doing any work; fail before half-applying a change. Where a command
  changes many things, make it resumable or transactional.

## Interactivity

- Never prompt when stdin is not a TTY: fail with a message naming the flag that supplies the
  value. Every prompt has a flag equivalent so the command can run unattended (CI, scripts).
- Read secrets from a prompt with echo off, a file, or stdin, never from a command-line argument
  (visible in process lists and shell history).
- Long operations show progress on stderr on a TTY and can be interrupted.

## Configuration and environment

- Precedence, highest first: flags → environment variables → project config file → user config
  file → defaults. Document it and implement it in one place.
- Config and data in the platform's standard locations (XDG on Linux, the user's application data
  folders on macOS and Windows), never hard-coded home paths.
- Environment variables are prefixed with the tool's name (`TOOL_TOKEN`).

## Robustness and portability

- Handle `SIGINT`/Ctrl-C: stop promptly, clean up temp files and child processes, exit with 130.
  Write files atomically (write to a temp file, then rename) so an interruption never leaves a
  corrupt file.
- Paths: use the language's path functions, never string concatenation with `/`; handle spaces
  and non-ASCII characters; accept both separators on Windows.
- Spawn subprocesses with argument arrays, never through a shell string built from input.
- Do not assume a particular shell, locale or terminal. Test on every OS the tool supports.
- Fast startup: avoid heavy imports or network calls before they are needed; no network access
  for `--help` and `--version`.

## Testing

- Most logic lives in functions tested directly; the CLI layer is thin (parse → call → format).
- **Behavioural tests run the CLI the way a user does**: invoke the real entry point (in-process
  runner or the built binary) with arguments, environment, stdin and a temporary working
  directory, and assert on stdout, stderr and the exit code separately, plus files produced.
- Cover per command: success, usage errors (exit 2 and a helpful message), each documented
  failure exit code, `--help`, the machine-readable output (parse it, do not string-match), and
  non-TTY behaviour.
- Golden-file tests for human output are fine when they are easy to update deliberately and are
  reviewed when they change.
- Never touch the real user config or home directory in tests: point config locations at a temp
  directory via flags or environment.

## Checklist

- [ ] Data on stdout, diagnostics on stderr; JSON output stable
- [ ] Documented exit codes; errors are concise and actionable
- [ ] No prompts without a TTY; every prompt has a flag
- [ ] Help text for new commands/flags; old names still work
- [ ] Ctrl-C handled; files written atomically; paths portable
- [ ] Tests invoke the CLI and check stdout, stderr and exit code
