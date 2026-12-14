# Factory kernel

The engine (Python, `engine/`) and studio (React, `studio/`) that both the metafactory and every
generated software factory are built on. Forked from Swarm Studio — see [UPSTREAM.md](UPSTREAM.md)
and, for the full feature description inherited from it, [docs/swarm-studio-README.md](docs/swarm-studio-README.md).
How the kernel fits into the metafactory: [../docs/DESIGN.md](../docs/DESIGN.md).

```bash
cd engine
uv sync --extra dev
uv run pytest -q                 # engine test suite
uv run factory serve             # http://127.0.0.1:8710, serves the built studio

cd ../studio
npm install && npm run build     # or `npm run dev` for hot reload on :5173
```

Requirements: Python 3.12+ with uv, Node 18+, and at least one coding-agent CLI on PATH
(Claude Code, Codex CLI, GitHub Copilot CLI or Pi).
