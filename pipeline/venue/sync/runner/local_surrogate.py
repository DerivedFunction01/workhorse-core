#!/usr/bin/env python3
"""The local dispatch's surrogate-bridge staging
(bin/venue-run's surrogate form): bring the credential
bridge (sync/runner/surrogate_bridge.py) up for one run
before anything launches.
"""

import json


def stage_bridge(job_name, job, rec, run_id, seen, uploads, target, seams) -> str | None:
    """Stage one run's surrogate bridge. Returns the
    refusal text, or None with the bridge standing and
    verified, its stamp on the record. The manifest's
    """
    bridge = seams["bridge"]
    repo = seams["repo"]
    ssh = seams["ssh"]
    credential = job["surrogate"]["credential"]
    registration = bridge.credential_registration(repo, credential)
    if registration is None:
        return (f"surrogate bridge: no credential registration is configured for key {credential!r} "
                f"(config/{bridge.CREDENTIALS_CONFIG_NAME}) — a declared credential never launches unbridged")
    if bridge.CA_NAME in seen:
        return f"job {job_name}: declared upload {bridge.CA_NAME} collides with the surrogate bridge's staged CA bundle"
    if bridge.REGISTRATION_NAME in seen:
        return f"job {job_name}: declared upload {bridge.REGISTRATION_NAME} collides with the surrogate bridge's staged credential registration"
    if not bridge.CA_BUNDLE_VM.exists():
        return f"surrogate bridge: the egress CA bundle does not stand at {bridge.CA_BUNDLE_VM}"
    mkdir_r = ssh(target, f'mkdir -p "$HOME/runs/{run_id}"', timeout=90)
    if mkdir_r.returncode != 0:
        return f"surrogate bridge: run dir mkdir failed: {mkdir_r.stderr.decode(errors='replace').strip()[-200:]}"
    uploads.append((bridge.CA_NAME, bridge.CA_BUNDLE_VM.read_bytes()))
    uploads.append((bridge.REGISTRATION_NAME, (json.dumps(registration) + "\n").encode()))
    started = bridge.start_bridge(
        repo, target, run_id, rec["timeout_s"], seams["venue"].ssh_args,
        ssh_run=lambda remote, input_bytes=None, timeout=90: ssh(target, remote, input_bytes=input_bytes, timeout=timeout),
    )
    if "error" in started:
        return started["error"]
    started.pop("_proc", None)
    rec["surrogate"] = {"credential": credential, **started}
    error = bridge.verify_bridge(
        repo, target, run_id, registration["name"],
        lambda remote, input_bytes=None, timeout=90: ssh(target, remote, input_bytes=input_bytes, timeout=timeout),
    )
    if error is not None:
        bridge.stop_bridge(repo, rec)
        rec.pop("surrogate", None)
    return error
