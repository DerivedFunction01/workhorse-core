# The persona pack

One canonical synthetic world, tracked and fictional,
owned by the platform. Tests, fixtures, seeds, sample
data, and code examples draw their realistic material
from here — and only from here.

## Why it exists

The platform's machinery is generic, but its tests and
fixtures need realistic shapes: handlers, jobs, venue
runs, balances, programs. Filling those shapes with
real program data makes the tracked tree a record of
the operator's live work — the reconstruction defect.
Filling them with ad-hoc inventions, one file at a time,
fragments the world until no fixture agrees with
another. The pack is the supply side that ends both:
one fictional world, rich enough for every shape the
machinery exercises, declared once.

## The world

`persona.json` declares it: a fictional operator; the
builtin handlers; fictional programs with their
repos, handlers, callers, seats, and jobs — a
data-engine program (aldergrove), a client program
with a fictional client business (marlowe), the
specimen CI program whose runs fill the venue-results
fixtures, a pay-monitoring program (paymonitor), the
operator's personal workflow jobs, and the workbench
seed programs; fictional venues — two local targets,
the liveness sessions, and a cloud account whose
balance readings and usage rates are the only balance
values a fixture may carry.

## Rules

- A test, fixture, seed, sample, or example needing a
  handler, job, program, venue, session, or balance
  takes the persona's. The coverage pin
  (`pipeline/gate/tests/test_persona_coverage.py`)
  holds the main surfaces to it.
- A shape the pack does not cover is added to the pack
  — invented here, in the open, as fiction — never
  filled with real data. A shape that cannot be
  fictionalized is named in the change's account, not
  silently carried.
- Real handlers and seat bindings live only in the
  untracked binding layer (the seat-truth file's home).
  Nothing in this pack points at a real program.
- The pack is data, not configuration: deployments do
  not override it, and it carries no dates — when the
  world grows, the new material is added in place.
