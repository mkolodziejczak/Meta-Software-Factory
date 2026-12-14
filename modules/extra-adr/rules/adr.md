# Architecture decision records

Significant decisions are written down as architecture decision records (ADRs), one decision per
record, so that later work (and later people) know what was decided, why, and what was given up.
Where they live and which template they use is listed under *Decisions in force* in your
standards; `swarm adr list` prints the same.

## When a decision deserves an ADR

Write one when a decision is hard to reverse, shapes code beyond the change at hand, or would make
a newcomer ask "why is it like this?". For example:

- choosing or replacing a framework, library, database, queue, protocol or hosting service;
- the structure of the system: module or service boundaries, the direction of dependencies, where
  state lives, sync or async between parts;
- data: a schema or format others depend on, a migration strategy, retention;
- an API contract or versioning policy, an authentication or authorisation model;
- a cross-cutting convention: error handling, logging, configuration, testing strategy;
- deliberately *not* doing the obvious thing, and why.

Not every choice is one: naming a variable, a local refactor, or following an existing ADR or
convention needs no record. When in doubt, a short ADR is cheaper than a lost reason.

## How to write one

1. Create it with `swarm adr new "<title>"` (people: `factory adr new`): the next number, today's
   date, status **Proposed**, from the template `knowledge/decision-record-template.md`. Never pick numbers by
   hand; never reuse one.
2. Title: the decision as a short phrase ("Use PostgreSQL for order data"), not the problem.
3. **Context**: the forces as facts (requirements, constraints, what exists today), with a link to
   the plan, spec or issue.
4. **Decision**: what we will do, in active voice. One decision per record.
5. **Consequences**: what gets easier, what gets harder, the risks and the follow-up work. Honest,
   including the downsides.
6. **Alternatives considered**: each real option and why it lost. A record without alternatives
   was not a decision.
7. **Links**: the plan or spec it came from, related records.

## Status and history

- **Proposed**: written, not yet decided. Edit it freely.
- **Accepted**: decided (the person accepted it, or approved the plan it came from). From now on
  only its status and its links change. Accept with `swarm adr accept <n>` only when the person
  accepted the plan or the record; otherwise leave it Proposed for them.
- **Rejected**: considered and turned down; kept as a record of why.
- **Deprecated**: no longer applies, and nothing replaces it.
- **Superseded**: a newer record replaces it. Write the new record, then
  `swarm adr supersede <old> --by <new>`: the old one gets "Superseded by", the new one
  "Supersedes".

**Never rewrite history.** Do not edit the context, decision or consequences of an accepted
record, do not delete or renumber records, and do not reopen an accepted one. A changed decision
is a new record that supersedes the old one. The check `adr_check.py` enforces this.

## Reading them

Before planning or changing structure, read the records in force that touch the work. Follow
them; if the work needs to depart from one, say so in the plan and propose a superseding record
instead of silently diverging.
