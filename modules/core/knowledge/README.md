# Project knowledge

What this factory knows about its project. **Configure** writes it (Runs → Give it work →
pipeline *Configure*, or `uv run factory run configure` from `engine/`), and every agent reads it
before touching code. Edit it freely; Configure only overwrites what it re-learns.

- `project.md`: what the project is, its surfaces, commands, test substrate, known gaps
- `conventions.md`: how this codebase is written, with examples
- `build_status.json`: per-surface build/test/e2e/smoke commands the gates execute
- `baseline.json`: tests already failing before the factory changed anything
- `configured.json`: when Configure last ran
