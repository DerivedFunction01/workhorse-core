# AGENTS.md, coding leg contract

Binding rules for work in `pipeline/coding/`. The design record is `.plans/2027-01-01-coding-agents-workhorse-integration.md` (adopted 2027-01-01, recommendations taken entire: D1 form-a-superapp, D2 sealed-default, D3 workload-class, D4 alias-layer, D5 open-with-proof, D6 unused, D7 pin-and-prove, D8 provisioning-script).

- The registry (`config/agents.json`) is the single source for every naming fact about an agent: pins, native argv templates, model rows, capability surfaces, concurrency bounds. Code reads it; nothing about an agent is hardcoded in the wrapper.
- `bin/coding` is the only interface briefs and manifests use. A native CLI name or native flag in a brief or manifest is a defect of that document.
- Agents are optional external dependencies. No agent appears in any pyproject, requirements, or package manifest in this repo. Installation is `install.py` at provisioning time, at the registry pin; an agent's absence refuses only that agent's routes.
- A model row with `resolved` false may be declared and may not be fired. Resolution comes from the agent's own list-verb read on the venue where it is installed, recorded in the row's `source`.
- Capability surfaces are declared per agent and per placement. A brief's required capabilities and intended parallelism resolve against the target placement's surface at assignment time; a shortfall refuses and re-routes before firing.
- The local placement carries the workload rule as a property: light work local, heavy tests and full gates route to a venue target. Local is a normal placement, declared in the local entry like any venue.
- Venue declarations (which venue has which agent installed, at which version) live on the venue side and are referenced, never duplicated here. This registry carries requirements; no field states a venue up or down.
- Sign-in context and credential material never appear in tracked files in this leg. Agent binaries, installers, job payloads, and work product never land in this tree.
