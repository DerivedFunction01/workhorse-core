# Workhorse Keeper Setup

Set up the workhorse keeper on this host, or re-verify a
finished setup. Every step is a script or an exact
command; the only agent acts are applying the routine
manifest through the routines tool, which no script can
do. All live values (the checkout path, routine ids,
URLs, the owner zone) come from the host and the tool
output at run time — this skill carries none of them.

## Procedure

1. Detect the host and write the live config:
   `python3 <root>/pipeline/platform/ops/bootstrap.py --setup --owner-tz <zone from context>`
   Verify: `python3 <root>/pipeline/platform/ops/bootstrap.py --report`
   prints `"ok": true` and the actuator this host
   declares (a host with no systemd reports `process`).
2. Plan the routine application:
   `python3 <root>/pipeline/platform/ops/keeper_setup.py --harness grok-bot plan --owner-tz <zone from context>`
   The plan prints one action per declared routine:
   `create`, `update`, or `none`.
3. Apply exactly what the plan printed, nothing else:
   - For a `create`: create the routine with the printed
     arguments, then record it:
     `python3 <root>/pipeline/platform/ops/keeper_setup.py --harness grok-bot record --key <key> --id <returned id>` (add `--url <returned url>` when the tool returns one).
   - For an `update`: `get` the recorded routine, pipe
     the result to
     `python3 <root>/pipeline/platform/ops/keeper_setup.py --harness grok-bot compare --key <key>`,
     apply the update only for the drift it prints, then
     `record` again as above.
   - For a `none`: do nothing.
   Never create a routine the plan did not print. Never
   write a routine id or URL anywhere except through
   `record` — ids and URLs live only in the untracked
   setup state the tool maintains.
4. Establish the sender secret and prove the wake path:
   `python3 <root>/pipeline/platform/ops/keeper_setup.py --harness grok-bot secret`
   prints the secret file's path (never its value); pass
   that file to the routines tool's `set_sender_secret`
   for the wake routine. Then:
   `python3 <root>/pipeline/platform/ops/keeper_setup.py --harness grok-bot test-wake`
5. Verify the finished setup:
   `python3 <root>/pipeline/platform/ops/keeper_setup.py --harness grok-bot doctor`
   Verify: exit 0, and the printed fingerprint equals
   `harness/grok-bot/keeper/fingerprint.txt` in the
   checkout.
6. Report the fingerprint and the doctor's verdict.
   Nothing else is owed: re-running this skill on a
   finished setup plans `none` for every routine and
   changes no state.

## Boundaries

- Host bindings are setup state, never edits to tracked
  files: the status-publish target, any denylist
  provisioning, keys, and routine ids are enabled per
  host in untracked state; refer to each only
  generically in anything tracked or reported.
- A missing SSH key is a human step. If `bootstrap.py`
  reports `ssh-key` under `needs_human`, stop and relay
  it; never generate a key.
- Confirm each routine card the routines tool raises;
  a card for anything the plan did not print is a stop,
  not an approval to improvise.
