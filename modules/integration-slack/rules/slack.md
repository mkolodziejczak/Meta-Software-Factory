# Notifying the person

The factory can reach the person in Slack. Questions (`swarm ask user`) and finished runs are
pushed there automatically; you do not notify for those. Use `swarm notify` only for what
the person would want to know now and would not otherwise see until they open the studio.

```bash
swarm notify --title "Build broken on main" "The nightly build fails in the api workspace since the last merge: <one-line cause>. Details in the run report."
swarm notify --file report_summary.md --title "Weekly review"
```

## Notify when

- something outside the run is broken or at risk and a person must act (the main branch no
  longer builds, a credential expired, a deploy target is unreachable);
- a long run reaches a milestone the task asked to be told about;
- the task explicitly says to post the result.

## Do not notify

- to ask something: use `swarm ask user` (it pauses the run and collects the answer);
- for progress chatter, every step, or "starting now" messages;
- with the final report of a run: the studio delivers it;
- anything secret (tokens, credentials, personal data) or long dumps of logs and diffs.

## How to write one

- One title line that stands on its own, then two or three sentences: what happened, why it
  matters, what the person should do. Link or name the run, not file contents.
- Only the lead notifies; team members tell the lead.
- At most one notification per event. If the situation changes, the next one says so.
