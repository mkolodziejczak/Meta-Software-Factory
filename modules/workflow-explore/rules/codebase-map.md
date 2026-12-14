# Codebase map

This factory can hold a map of the code in `knowledge/codebase/`, written by the Explore pipeline.

## Before you plan, locate or change code
- When `knowledge/codebase/REPO_MAP.md` exists, read it first (compact symbol index), then
  `knowledge/codebase/ARCHITECTURE.md` (how the system fits together, and which partition README
  covers which area). Then read only the partition README (`knowledge/codebase/partitions/<id>.md`)
  for the area you work in, then the source.
- Use the map to narrow your search, never as proof. Before you rely on a file, symbol or
  signature it names, open the source and confirm it.

## Staleness
- `knowledge/codebase/freshness.json` records the git commit each repository was mapped at. The
  gate `gates/explore_freshness.py` (run it with `python` from the factory folder) says whether
  the map is stale and which partitions changed since.
- In a stale partition, trust the source over the map. If you find the map wrong in a way that
  would mislead the next agent, say so in your report so someone re-runs Explore.
- Never edit `knowledge/codebase/` by hand; it is regenerated as a whole.
