# Backlog

When your run has a backlog (a standing agent's, or a team's with memory), the open items are
shown to you at the start. Keep it true; the next run starts from it.

```bash
swarm backlog list
swarm backlog add "Short imperative title" --detail "why, where, what done looks like"
swarm backlog update <item-id> --status doing
swarm backlog update <item-id> --status blocked --blocked-by <other-id> --note "what is missing"
swarm backlog done <item-id> --note "what was done, where"
```

## Rules

1. **Pick up what the run is for.** Mark the items this run works on `doing`; leave the rest.
2. **Close only what is done and verified.** `done` means the change exists, builds and its
   tests pass. Partly done stays open with a note saying what is left.
3. **Add what you discover, do not fix everything you see.** A bug, a missing test or a
   follow-up outside this run's task becomes an item with enough detail for a stranger to act on
   (where, what, why it matters). Then carry on with your task.
4. **No duplicates.** Search the list first; update an existing item instead of adding a twin.
5. **Blocked is explicit.** Say what blocks it: another item (`--blocked-by`) or a decision
   that belongs to the person (then also ask with `swarm ask user`).
6. **Dates belong to the person.** You may suggest a due date in the detail; you never set one.
7. **Team members go through the lead.** Only the lead edits the backlog; members report items
   to the lead.
