# v1only-gate-colab

The Colab form of the v1-only full gate (`pnpm check`),
carrying the local `-msi` gate payload's verdicts onto a Colab
High-RAM session. Authored as a stamped template, the Colab
precedents' form: every fire is a fresh stamp of this directory.

## Per-fire stamping

1. Set `BRANCH`, `SHA`, and `CLONE_URL` in the STAMP block at
   the top of `run.sh`: the formation branch on origin and its
   tip SHA, and the gated workload's clone URL, resolved by the
   firing seat from the untracked repos registry (no tracked
   file names a target repo). An unstamped fire refuses in
   seconds (`STAMP_MISSING`, `GATE_RC=90`); the stamp changes
   the payload hash, so repeatcheck reads each fire as a new
   fingerprint.
2. Seal the job (`bin/venue-run --seal v1only-gate-colab`)
   with evidence naming the inter-fire change, as the local form
   seals.
3. The session must carry the GitHub plant before the fire:
   `plant-github-key` (or `plant-github-key-highram`) fired on
   the same session. The payload checks for the plant and
   refuses with `PLANT_MISSING` (`GATE_RC=89`) rather than
   dying inside the clone.

## Form notes

- No `transport` is declared: the v1-only repo has no entry in
  the untracked repos registry (`config/repos.json`), and branch
  transport resolves its pin against a registry entry's local
  checkout, so the payload clones in `run.sh` over the session's
  planted SSH config — the `ccard-proof` precedent's
  route. If the runner seat registers the repo, the variant
  converts to branch transport and the in-script clone goes.
- The denylist rides `uploads` as `var/kit-denylist/denylist.txt`
  (the local form's own upload entry), is sha256-verified in the
  payload, planted at the clone's `var/config/denylist.txt`, and
  bound as `STARTER_DENYLIST_FILE` — the resolution the gate's
  denylist leg reads first (`tools/gate/denylist.mjs` in the
  gated tree).
- Chromium is planted in staging (`npx playwright install
  --with-deps chromium`, as root on the session) after
  `pnpm install`, before the check — the gate's browser legs
  need it and a fresh session carries none.
- Results ride the pull route: `gate.log` (with the payload's
  `GATE_RC` line) and the heartbeat file are the declared
  outputs; no results branch is written.
