# Bucket adapter

The bucket route: an optional storage adapter carrying a run's catalog, staged outputs, and completion marker, for payload-in legs and results-out legs. Form A (this step): the bucket is one transport route beside branch and the declared channel exceptions; pull and venue polling are unchanged. Form B (Step 5) makes it the Colab rendezvous for bucket-declared runs.

## The adapter seam

HF is a venue adapter at the same layer as the Colab adapter (owner clarification, 2026-12-31): the runner core talks only to the adapter interface in `sync/runner/bucket.py` — the backend seam, the verb surface, and the record format. Every provider fact (the `hf` CLI, the bucket API shape, credentials, rate/reset handling) lives inside the provider backend, `sync/runner/bucket_hf.py`. No core module (dispatch, records, payload_clone, results_form, pull, the collector) names the provider, its CLI, or its API; the core knows only the generic route kind `bucket` and the adapter verbs.

Optionality: the backend is an optional dependency. The runner imports it behind the registry (`bucket.register_backend` / `bucket.load_backend`) and runs fully — branch and channel routes, records, polling — with the CLI and token absent. Absence is a route refusal for bucket-declared legs only, never a runner failure. Credentials are read from the environment at invocation by the backend, never planted in the tree.

## Verb surface

The store's expected work as verbs, never a one-way path. Each verb names its provider expression; a verb with no CLI expression is adapter code over the provider API, flagged as such.

Rendezvous set:

| Verb | Provider expression |
| --- | --- |
| `put-outputs` | one batch call: `hf buckets sync <staged-dir> hf://buckets/<bucket>/<prefix>` — a run's payload + catalog ride a single request (batch-first; per-file writes are window-burn) |
| `stamp-marker` | create-only: existence read of the marker object, then `hf buckets cp - hf://buckets/<bucket>/<prefix>/marker.json` (the provider honors If-None-Match on PutObject via its S3 gateway; the CLI form is check-then-put under the per-attempt prefix) |
| `read-marker` | direct get of the one object: `hf buckets cp hf://buckets/<bucket>/<prefix>/marker.json <local>` — never a listing |
| `read-output` | `hf buckets cp hf://buckets/<bucket>/<prefix>/<name> <local>` |
| `list-runs` | `hf buckets list hf://buckets/<bucket>/runs --recursive` |

Lifecycle set:

| Verb | Provider expression |
| --- | --- |
| `expire` | `hf buckets remove hf://buckets/<bucket>/<prefix> --recursive` per expired prefix (the driver chooses from records alone) |
| `wipe` | `list-runs`, then the `expire` expression per prefix |
| `invalidate` | the `expire` expression on one run's prefix |
| `grant-session` | no CLI expression — adapter code: the grant record (`grants/<session>.json`, scoped to one prefix with its expiry) is written through the batch/cp surface; the session's credential itself rides the plant channel, the standing exception |

## Record format

Per-run prefix `runs/<venue>/<run-id>/attempt-<n>/` holding:

- `catalog.json` — run id, attempt, caller, venue, state, stamps, and one entry per output: `{name, size, sha256, home, ref}`, where home is `bucket`, `origin`, or `programme-store`. The bucket's native fields (size, hash, uploadedAt) corroborate an entry; uploadedAt outranks any client-supplied mtime.
- `marker.json` — terminal state, exit code, finished stamp. Written last, create-only, never modified.
- `heartbeat.json` — live stamp and monotonic progress counter, overwritten in place.

Tracking any run is a mechanical read of this format: list prefixes, read catalog and marker, nothing else.

Materialization rule: what materializes in the bucket is the catalog — marker, manifest, and heartbeat records carrying references, hashes, sizes, state, and stamps — not the corpus. A payload materializes only when no addressable home already carries it; an output already living on origin or in its programme's own store is referenced by the catalog (ref + hash), never copied.

Write discipline: outputs are committed first, the completion marker is committed last, and each is verified landed (read-back of size and hash) before the job exits; a marker that only reached a mount buffer is not a rendezvous, and the job's exit is gated on the verified marker read-back. Writes ride the batch/API surface, never a mount path.

## Rate bound

Read from the provider's bucket documentation at build time (2026-12-31): the provider publishes no bucket-specific rate limit and does not state which metering class bucket calls fall under. The bounding evidence is the Hub API class — 1,000 requests per 5-minute window on a free token — if bucket calls meter there. That bound is recorded in the adapter config (`bucket.RATE_BOUND`) as `metering: unconfirmed`, and the write budget is priced against it: catalog writes per run are a small constant (catalog, marker, one heartbeat object); heartbeat stamps are one write per live run per interval. The heartbeat interval carries both prices at once — death-detection latency and rate budget — as one number (`bucket.heartbeat_interval_s`): the larger of the detection bound the run's wall-time declares and the budget bound the published limit imposes at the fleet's live-run count. A 429 carries reset headers and the provider client auto-waits to reset; a surfaced refusal degrades under the rule below.

## Degradation rule

A run whose bucket staging is refused or rate-limited degrades to a declared exception route — its catalog carried on the origin branch, or the channel pull for that run — with the degradation stamped on its run record (`records.stamp_route_degradation`: route, reason, fallback route, reset when stated). The rendezvous store never fails a run and never silently loses a completion signal.

## Lifecycle

The provider has no lifecycle mechanism (no rules, TTL, tagging, or versioning): cleanup is an application sweeper over the adapter verbs, the only available form. The cleanup driver (`bucket.cleanup_expired` / `bucket.cleanup_wipe`) decides purely from the record format — age and state read from catalog and marker records, never from payload contents. What accumulates is objects only; deletion reclaims; there is no history term.

Size bound between wipes: 25 GB, enforced by `expire` at a 7-day retention bound, so the bound holds even if the wipe slips. Pricing basis: private PAYG base $18/TB/month with a 100 GB free private allowance (provider storage pricing, read at build time); multipart uploads auto-expire at 7 days.

The hard wipe is a weekly Muse cron (recurring agent work stands as Muse crons, never a scheduler job). It reads the records store first and refuses while any non-terminal bucket-declared run stands inside its declared wall-time plus grace, then empties the bucket through the `wipe` verb and stamps the act on its own run record.

Cron job id: OWED — created by the parent thread at this step's landing act (a subagent does not create crons); recorded here when it stands.
