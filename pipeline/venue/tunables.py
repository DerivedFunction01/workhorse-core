#!/usr/bin/env python3
"""The venue machinery's one home for its contention
and reaping tunables: every timeout, attempt count,
backoff, budget, bound, and cadence the launch window,
the transfer paths, and the lease machinery price
against channel weather lives in this file's registry
as a default with its env override name beside it.
Consumers read value(key) at use - a retune is an env
or config act, never a code change - and the package
scanner (scanners.py) convicts a class constant
defined anywhere else in the machinery.
"""

import importlib.util as _ilu
import os
import sys

_env_spec = _ilu.spec_from_file_location(
    "pipeline_venue_env",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "env.py"))
env = _ilu.module_from_spec(_env_spec)
sys.modules[_env_spec.name] = env
_env_spec.loader.exec_module(env)

# key -> (env name, default). The default's type is
# the value's type: an env override parses to it.
REGISTRY = {
    # The launch window and the runner's channel paths.
    "upload_budget_s": ("VENUE_RUN_UPLOAD_BUDGET_S", 600),
    "probe_phase_budget_s": ("VENUE_RUN_PROBE_BUDGET_S", 120),
    "run_dir_phase_budget_s": ("VENUE_RUN_DIR_BUDGET_S", 120),
    "run_dir_attempt_budget_s": ("VENUE_RUN_DIR_ATTEMPT_BUDGET_S", 40),
    "probe_attempt_budget_s": ("VENUE_RUN_PROBE_ATTEMPT_BUDGET_S", 40),
    "run_dir_attempt_base_s": ("VENUE_RUN_DIR_ATTEMPT_BASE_S", 300),
    "plant_probe_timeout_s": ("VENUE_RUN_PLANT_PROBE_TIMEOUT_S", 120),
    "health_failure_cluster": ("VENUE_RUN_HEALTH_FAILURE_CLUSTER", 2),
    "health_window_minutes": ("VENUE_RUN_HEALTH_WINDOW_MINUTES", 30),
    "transfer_part_attempts": ("VENUE_RUN_PART_ATTEMPTS", 3),
    "transfer_part_backoff_s": ("VENUE_RUN_PART_BACKOFF_S", 5),
    "transfer_upload_budget_s": ("VENUE_TRANSFER_UPLOAD_BUDGET_S", 1200),
    "poll_failure_bound": ("VENUE_RUN_POLL_FAILURE_BOUND", 3),
    "reader_absence_grace_s": ("VENUE_RUN_ABSENCE_GRACE_S", 600),
    "beat_attempts": ("VENUE_RUN_BEAT_ATTEMPTS", 2),
    "beat_retry_s": ("VENUE_RUN_BEAT_RETRY_S", 5.0),
    "bucket_cli_timeout_s": ("VENUE_RUN_BUCKET_CLI_TIMEOUT_S", 600),
    "claim_deadline_s": ("VENUE_RUN_CLAIM_DEADLINE_S", 180),
    "manifest_read_attempts": ("VENUE_RUN_MANIFEST_READ_ATTEMPTS", 3),
    "actuate_state_fresh_s": ("VENUE_RUN_STATE_FRESH_S", 600),
    "actuate_reap_kernel_timeout_s": ("VENUE_RUN_REAP_KERNEL_TIMEOUT_S", 120),
    "actuate_reap_exec_timeout_s": ("VENUE_RUN_REAP_EXEC_TIMEOUT_S", 300),
    "heartbeat_max_age_s": ("VENUE_RUN_HEARTBEAT_MAX_AGE_S", 600),
    "actuate_read_timeout_s": ("VENUE_RUN_READ_TIMEOUT_S", 300),
    "adapter_poll_timeout_s": ("VENUE_RUN_ADAPTER_POLL_TIMEOUT_S", 300),
    "reclaim_census_kernel_timeout_s": ("VENUE_RUN_RECLAIM_CENSUS_KERNEL_TIMEOUT_S", 300),
    "reclaim_census_timeout_s": ("VENUE_RUN_RECLAIM_CENSUS_TIMEOUT_S", 360),
    "reclaim_remove_kernel_timeout_s": ("VENUE_RUN_RECLAIM_REMOVE_KERNEL_TIMEOUT_S", 600),
    "reclaim_remove_timeout_s": ("VENUE_RUN_RECLAIM_REMOVE_TIMEOUT_S", 660),
    "kit_stopping_bound_s": ("VENUE_KIT_STOPPING_BOUND_S", 300),
    "kit_confirm_fresh_s": ("VENUE_KIT_CONFIRM_FRESH_S", 900),
    "local_confirmation_reads": ("VENUE_LOCAL_CONFIRMATION_READS", 2),
    "local_launch_attempts": ("VENUE_LOCAL_LAUNCH_ATTEMPTS", 3),
    "local_read_attempts": ("VENUE_LOCAL_READ_ATTEMPTS", 3),
    "local_part_attempts": ("VENUE_LOCAL_PART_ATTEMPTS", 3),
    "local_attach_poll_s": ("VENUE_LOCAL_ATTACH_POLL_S", 5),
    "local_wait_max_s": ("VENUE_LOCAL_WAIT_MAX_S", 3600),
    "local_stale_running_s": ("VENUE_LOCAL_STALE_RUNNING_S", 1200),
    "local_timeout_grace_s": ("VENUE_LOCAL_TIMEOUT_GRACE_S", 900),
    "pin_ensure_attempts": ("VENUE_LOCAL_PIN_ENSURE_ATTEMPTS", 3),
    "pin_ensure_pause_s": ("VENUE_LOCAL_PIN_ENSURE_PAUSE_S", 20),
    "manifest_default_timeout_s": ("VENUE_RUN_DEFAULT_TIMEOUT_S", 18000),
    "run_reap_grace_s": ("VENUE_RUN_REAP_GRACE_S", 3),
    "reap_term_grace_s": ("VENUE_RUN_REAP_TERM_GRACE_S", 8),
    "records_claim_attempts": ("VENUE_RUN_CLAIM_ATTEMPTS", 100),
    "collector_stale_s": ("VENUE_RUN_COLLECTOR_STALE_S", 600),
    "results_retire_grace_s": ("VENUE_RUN_RETIRE_GRACE_S", 86400),
    "routecheck_fresh_s": ("VENUE_ROUTECHECK_FRESH_S", 900),
    "shard_fire_timeout_s": ("VENUE_RUN_SHARD_FIRE_TIMEOUT_S", 600),
    "starting_stale_s": ("VENUE_RUN_STARTING_STALE_S", 7200),
    "surrogate_expire_margin_s": ("VENUE_RUN_SURROGATE_EXPIRE_MARGIN_S", 1800),
    "sweep_collect_budget_s": ("VENUE_RUN_COLLECT_BUDGET_S", 240),
    "unknown_window_s": ("VENUE_RUN_UNKNOWN_WINDOW_S", 900),
    "unknown_max_windows": ("VENUE_RUN_UNKNOWN_MAX_WINDOWS", 2),
    "upload_timeout_floor_s": ("VENUE_RUN_UPLOAD_TIMEOUT_FLOOR_S", 120),
    "upload_timeout_cap_s": ("VENUE_RUN_UPLOAD_TIMEOUT_CAP_S", 600),
    # The lease machinery: the reaper and its readers.
    "absent_confirm_s": ("VENUE_LEASE_ABSENT_CONFIRM_S", 900),
    "reap_read_attempts": ("VENUE_LEASE_REAP_READ_ATTEMPTS", 2),
    "reap_read_timeout_s": ("VENUE_LEASE_REAP_READ_TIMEOUT_S", 45),
    "reap_budget_s": ("VENUE_LEASE_REAP_BUDGET_S", 300.0),
    "dial_cache_ttl_s": ("VENUE_LEASE_DIAL_CACHE_TTL_S", 30),
    "catalog_ttl_s": ("VENUE_LEASE_CATALOG_TTL_S", 86400),
    "lease_shape_timeout_s": ("VENUE_LEASE_SHAPE_TIMEOUT_S", 18000),
    "discovery_fresh_s": ("VENUE_LEASE_DISCOVERY_FRESH_S", 900),
    "discovery_memo_ttl_s": ("VENUE_LEASE_DISCOVERY_MEMO_TTL_S", 30),
    "door_connect_timeout_s": ("VENUE_LEASE_DOOR_CONNECT_TIMEOUT_S", 10),
    "local_identity_probe_timeout_s": ("VENUE_LEASE_LOCAL_IDENTITY_PROBE_TIMEOUT_S", 45),
    "identity_probe_timeout_s": ("VENUE_LEASE_IDENTITY_PROBE_TIMEOUT_S", 75),
    "local_connect_timeout_s": ("VENUE_LEASE_LOCAL_CONNECT_TIMEOUT_S", 20),
    "local_verdict_connect_timeout_s": ("VENUE_LEASE_LOCAL_VERDICT_TIMEOUT_S", 90),
    "local_start_wait_s": ("VENUE_LEASE_LOCAL_START_WAIT_S", 20),
    "local_adopt_attempts": ("VENUE_LEASE_ADOPT_ATTEMPTS", 3),
    "local_mesh_ttl_s": ("VENUE_LEASE_MESH_TTL_S", 300),
    "revival_grace_s": ("VENUE_LEASE_REVIVAL_GRACE_S", 60),
    "revival_window_s": ("VENUE_LEASE_REVIVAL_WINDOW_S", 60),
    "revival_lock_wait_s": ("VENUE_LEASE_REVIVAL_LOCK_WAIT_S", 90),
    "revival_lock_poll_s": ("VENUE_LEASE_REVIVAL_LOCK_POLL_S", 0.25),
    "venue_state_probe_timeout_s": ("VENUE_LEASE_STATE_PROBE_TIMEOUT_S", 150),
    "cli_create_timeout_s": ("VENUE_LEASE_CLI_CREATE_TIMEOUT_S", 600),
    "cli_stop_timeout_s": ("VENUE_LEASE_CLI_STOP_TIMEOUT_S", 120),
    "lease_health_window_minutes": ("VENUE_LEASE_HEALTH_WINDOW_MINUTES", 30),
    "keepalive_read_timeout_s": ("VENUE_LEASE_KEEPALIVE_READ_TIMEOUT_S", 10),
    "keepalive_upload_timeout_s": ("VENUE_LEASE_KEEPALIVE_UPLOAD_TIMEOUT_S", 30),
    "keepalive_launch_timeout_s": ("VENUE_LEASE_KEEPALIVE_LAUNCH_TIMEOUT_S", 90),
    "hold_probe_interval_s": ("VENUE_LEASE_HOLD_PROBE_INTERVAL_S", 240),
    "hold_grace_s": ("VENUE_LEASE_HOLD_GRACE_S", 300),
    "hold_cap_s": ("VENUE_LEASE_HOLD_CAP_S", 1800),
    "bind_probe_remote_timeout_s": ("VENUE_LEASE_BIND_PROBE_TIMEOUT_S", 20),
    "session_cap_hours": ("VENUE_LEASE_SESSION_CAP_HOURS", 12.0),
    # The standing passes: leg timeouts and cadences.
    "family_leg_timeout_s": ("VENUE_FAMILY_LEG_TIMEOUT_S", 600),
    # The tail: sync-level helpers, the bucket and the
    # records stores, the sampler backoff, and the bins.
    "bundle_fetch_attempts": ("VENUE_BUNDLE_FETCH_ATTEMPTS", 3),
    "cli_token_min_refresh_len": ("VENUE_CLI_TOKEN_MIN_REFRESH_LEN", 20),
    "relay_timeout_s": ("VENUE_HARNESS_RELAY_TIMEOUT_S", 120),
    "naming_max_attempts": ("VENUE_NAMING_MAX_ATTEMPTS", 200),
    "writer_route_attempts": ("VENUE_WRITER_ROUTE_ATTEMPTS", 4),
    "keepalive_bind_probe_timeout_s": ("VENUE_LEASE_KEEPALIVE_BIND_PROBE_TIMEOUT_S", 30),
    "load_window_minutes": ("VENUE_LEASE_LOAD_WINDOW_MINUTES", 120),
    "provision_upload_timeout_s": ("VENUE_LEASE_PROVISION_UPLOAD_TIMEOUT_S", 30),
    "provision_launch_timeout_s": ("VENUE_LEASE_PROVISION_LAUNCH_TIMEOUT_S", 90),
    "provision_verdict_read_timeout_s": ("VENUE_LEASE_PROVISION_VERDICT_READ_TIMEOUT_S", 30),
    "provision_retry_after_s": ("VENUE_LEASE_PROVISION_RETRY_AFTER_S", 1800),
    "kit_upload_timeout_s": ("VENUE_LEASE_KIT_UPLOAD_TIMEOUT_S", 30),
    "kit_launch_timeout_s": ("VENUE_LEASE_KIT_LAUNCH_TIMEOUT_S", 90),
    "handover_read_timeout_s": ("VENUE_LEASE_HANDOVER_READ_TIMEOUT_S", 30),
    "census_interval_s": ("VENUE_LEASE_CENSUS_INTERVAL_S", 600),
    "census_exec_timeout_s": ("VENUE_LEASE_CENSUS_EXEC_TIMEOUT_S", 90),
    "journal_window_s": ("VENUE_LEASE_JOURNAL_WINDOW_S", 3600),
    "bridge_read_timeout_s": ("VENUE_LEASE_BRIDGE_READ_TIMEOUT_S", 10),
    "bridge_heartbeat_stale_s": ("VENUE_LEASE_BRIDGE_HEARTBEAT_STALE_S", 45),
    "claim_ttl_minutes": ("VENUE_LEASE_CLAIM_TTL_MINUTES", 60),
    "claim_attach_window_minutes": ("VENUE_LEASE_CLAIM_ATTACH_WINDOW_MINUTES", 15),
    "run_evidence_stale_s": ("VENUE_LEASE_RUN_EVIDENCE_STALE_S", 3900),
    "detached_evidence_stale_s": ("VENUE_LEASE_DETACHED_EVIDENCE_STALE_S", 43200),
    "bucket_size_bound_bytes": ("VENUE_BUCKET_SIZE_BOUND_BYTES", 26843545600),
    "bucket_rotation_period_s": ("VENUE_BUCKET_ROTATION_PERIOD_S", 604800),
    "bucket_rotation_overlap_s": ("VENUE_BUCKET_ROTATION_OVERLAP_S", 86400),
    "bucket_retention_days": ("VENUE_BUCKET_RETENTION_DAYS", 7),
    "history_window_days": ("VENUE_RUN_HISTORY_WINDOW_DAYS", 7),
    "retention_max_age_days": ("VENUE_RUN_RETENTION_MAX_AGE_DAYS", 30),
    "venue_actuate_state_fresh_s": ("VENUE_RUN_VENUE_ACTUATE_FRESH_S", 360),
    "classify_grace_s": ("VENUE_RUN_CLASSIFY_GRACE_S", 600),
    "sample_backoff_floor_s": ("VENUE_SAMPLE_BACKOFF_FLOOR_S", 120),
    "sample_backoff_cap_s": ("VENUE_SAMPLE_BACKOFF_CAP_S", 3600),
    "sample_backoff_factor": ("VENUE_SAMPLE_BACKOFF_FACTOR", 2),
    "sh_liveness_cache_ttl_s": ("VENUE_SH_LIVENESS_CACHE_TTL_S", 60),
    "sh_mirror_fresh_s": ("VENUE_SH_MIRROR_FRESH_S", 300),
    "broker_connect_timeout_s": ("VENUE_BROKER_CONNECT_TIMEOUT_S", 90),
    "colab_check_pull_cadence_s": ("VENUE_COLAB_CHECK_PULL_CADENCE_S", 120),
    "colab_sh_async_read_attempts": ("VENUE_COLAB_SH_ASYNC_READ_ATTEMPTS", 2),
    "colab_sh_async_read_timeout_s": ("VENUE_COLAB_SH_ASYNC_READ_TIMEOUT_S", 45),
    "colab_sh_busy_attempts": ("VENUE_COLAB_SH_BUSY_ATTEMPTS", 3),
    "lease_reap_command_budget_s": ("VENUE_LEASE_REAP_COMMAND_BUDGET_S", 390.0),
    "rebind_plant_wait_s": ("VENUE_REBIND_PLANT_WAIT_S", 1200),
    "rebind_plant_poll_s": ("VENUE_REBIND_PLANT_POLL_S", 15),
    "state_actuate_reap_timeout_s": ("VENUE_STATE_ACTUATE_REAP_TIMEOUT_S", 90),
    "state_actuate_fresh_s": ("VENUE_STATE_ACTUATE_FRESH_S", 600),
    "state_sample_timeout_s": ("VENUE_STATE_SAMPLE_TIMEOUT_S", 45),
}


def value(key):
    """One tunable's current value: the env override
    parsed to the default's type, else the registry
    default. An unknown key is a programming error."""
    env_name, default = REGISTRY[key]
    raw = env.get(env_name)
    if raw is None or raw == "":
        return default
    if isinstance(default, int) and not isinstance(default, bool):
        return int(raw)
    return float(raw)


def keys():
    return tuple(REGISTRY)
