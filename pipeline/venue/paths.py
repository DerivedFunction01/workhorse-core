"""Path derivation for the venue package — the ONE home.
Every venue module takes its roots from this module; no
module computes its own. Modeled on the same discipline
(one paths spine owns derivation): a packaging change
"""

import os
from pathlib import Path

PACKAGE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
REPO = PACKAGE_DIR
REPO_RESOLVED = Path(os.path.realpath(PACKAGE_DIR))

# The package's own dirs, as loaded (the runner foundation's
# form): its runs store and the adapter's job manifests.
BIN_DIR = REPO / "bin"
RUNS_DIR = REPO / "results" / "runs"
ADAPTER_JOBS_DIR = REPO / "adapters" / "colab" / "jobs"
LOCAL_ADAPTER_JOBS_DIR = REPO / "adapters" / "local" / "jobs"
RUNNER_DIR = REPO / "sync" / "runner"

# Resolved forms: the transient registry the ops mirror
# binds (the var/ and results/ data roots stay joins off
# REPO at their consumers — one consumer re-roots them
TRANSIENT_REGISTRY = REPO_RESOLVED / "config" / "transient.json"
DATA_MANIFEST_CLASSES = REPO / "config" / "data-manifest-classes.json"
REAP_SUSPENSIONS = REPO / "config" / "reap-suspensions.json"
REAP_SPECIMENS = REPO / "config" / "reap-specimens.json"

# Code loads out of the sync tree (resolved, as the loaders
# have always resolved them).
PLATFORM_ARGV = PACKAGE_DIR.parent / "platform" / "argv.py"
NAMING = REPO_RESOLVED / "sync" / "naming.py"
GIT_IDENTITY = REPO_RESOLVED / "sync" / "git_identity.py"
LIVENESS_ENTRY = REPO_RESOLVED / "sync" / "liveness_entry.py"
EXTEND_GUARD = REPO_RESOLVED / "sync" / "extend_guard.py"
SEALED = REPO_RESOLVED / "sync" / "sealed.py"
LEASE_FOUNDATION = REPO_RESOLVED / "sync" / "lease" / "core" / "foundation.py"

# Cross-package values, through the resolved root: the
# pipeline root, and the platform writer the record
# writers delegate to (contract 15) with the platform
PIPELINE_ROOT = REPO_RESOLVED.parent
REGISTRY_STORE = PIPELINE_ROOT / "registry" / "var" / "registry.json"
REGISTRY_BINDINGS = PIPELINE_ROOT / "registry" / "bindings.py"
PLATFORM_WRITER = PIPELINE_ROOT / "platform" / "writer.py"
PLATFORM_OPS_CLIENT = PIPELINE_ROOT / "platform" / "ops_client.py"
