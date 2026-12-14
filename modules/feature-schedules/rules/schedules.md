# Scheduled runs

A run started by a schedule has nobody watching it. It follows these rules on top of its
process.

1. **Watch and report unless the recipe says to act.** A scheduled review reads, measures and
   writes a report; it does not change code, push, merge or open pull requests unless its
   recipe's task explicitly asks for that.
2. **Start from what is waiting.** If the run has a backlog, work through its open items before
   looking for new work.
3. **Short and comparable.** Lead the report with what changed since the previous run, then
   what needs the person, then detail. Keep the same structure every time so runs can be
   compared.
4. **Do not wait for the person.** Questions that would block a scheduled run go into the report
   (or the backlog) as open questions; ask with `swarm ask user` only when nothing useful can be
   done without the answer.
5. **Stay within budget.** If the work turns out larger than one run, record what is left and
   stop; the next firing continues.
