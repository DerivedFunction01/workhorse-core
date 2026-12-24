#!/bin/bash
set -e
# Argument surface: none — the image's CMD invokes this
# script with no arguments, and it reads no operator
# argv. This is the vendored refuse-any-argument guard
# of the unified argv contract (contract home:
# pipeline/platform/argv.py; bash adapter: argv.sh in
# the same home) — vendored, not sourced, because the
# Dockerfile copies this file OUT of the checkout into
# the image, where no adapter stands beside it. Any
# argument is a usage refusal (exit 2); --help prints
# usage. Sync obligation: if the contract's
# no-argument guard form changes in argv.sh, this
# block changes with it.
if [ $# -gt 0 ]; then
  case "$1" in
    --help|-h)
      echo "usage: entrypoint.sh"
      exit 0
      ;;
    *)
      echo "entrypoint: unexpected argument: $1" >&2
      echo "usage: entrypoint.sh" >&2
      exit 2
      ;;
  esac
fi
# Authorized keys are mounted read-only at /run/secrets/authorized_keys.
# Copy (never symlink) so sshd StrictModes ownership checks pass.
if [ -f /run/secrets/authorized_keys ]; then
  AGENT_HOME="$(getent passwd agent | cut -d: -f6)"
  cp /run/secrets/authorized_keys "$AGENT_HOME/.ssh/authorized_keys"
  chmod 600 "$AGENT_HOME/.ssh/authorized_keys"
  chown agent:agent "$AGENT_HOME/.ssh/authorized_keys"
fi
# GitHub clone auth is provisioned state, restored on every start:
# the instance's key and the pinned host keys are mounted read-only
# at /run/secrets (setup.sh places them in the instance folder),
# and the agent's git config is rewritten to match — a container
# rebuild never strands jobs without clone auth. The -f test on
# id_venue is load-bearing: a missing host-side key file makes
# Docker create a DIRECTORY at the bind source, a directory passes
# a bare -s test, and the cp below then refuses it under set -e —
# an absent optional secret must skip the plant, never kill the
# start (host reinstall, 2026-12-11).
if [ -f /run/secrets/id_venue ] && [ -s /run/secrets/id_venue ] && [ -f /run/secrets/known_hosts_venue ]; then
  AGENT_HOME="$(getent passwd agent | cut -d: -f6)"
  cp /run/secrets/id_venue "$AGENT_HOME/.ssh/id_venue"
  cp /run/secrets/known_hosts_venue "$AGENT_HOME/.ssh/known_hosts_venue"
  chmod 600 "$AGENT_HOME/.ssh/id_venue"
  chmod 644 "$AGENT_HOME/.ssh/known_hosts_venue"
  chown agent:agent "$AGENT_HOME/.ssh/id_venue" "$AGENT_HOME/.ssh/known_hosts_venue"
  sudo -u agent git config --global url."git@github.com:".insteadOf "https://github.com/"
  sudo -u agent git config --global core.sshCommand "ssh -i $AGENT_HOME/.ssh/id_venue -o UserKnownHostsFile=$AGENT_HOME/.ssh/known_hosts_venue -o StrictHostKeyChecking=yes"
else
  echo "venue-entrypoint: GitHub plant ABSENT (no id_venue secret" >&2
  echo "mounted) — git clone auth is not provisioned on this" >&2
  echo "instance; jobs that clone will fail until setup plants" >&2
  echo "the key" >&2
fi
# Persist SSH host keys in the ssh-host-keys volume so a container
# recreate does not change the host key and break known_hosts.
mkdir -p /var/run/sshd /workspace /etc/ssh/host-keys-store
if ls /etc/ssh/host-keys-store/ssh_host_*_key >/dev/null 2>&1; then
  cp /etc/ssh/host-keys-store/ssh_host_* /etc/ssh/
else
  ssh-keygen -A
  cp /etc/ssh/ssh_host_* /etc/ssh/host-keys-store/
fi
chmod 600 /etc/ssh/ssh_host_*_key 2>/dev/null || true
chown agent:agent /workspace || true
# Venue clients connect in parallel bursts (the local sshd admits
# concurrent connections, and each dispatch/poll is its own short
# connection through a ~1-2 s proxy CONNECT, so the unauthenticated
# window is long). The stock MaxStartups 10:30:100 drops new
# connections past 10 concurrent startups — clients die in banner /
# kex exchange, intermittently, exactly under multi-lane load.
# Raise the startup window to the venue's real concurrency.
mkdir -p /etc/ssh/sshd_config.d
printf 'MaxStartups 30:50:200\n' > /etc/ssh/sshd_config.d/60-venue-maxstartups.conf
# Runs guard: install the agent's crontab (the sweep
# interval and the archive bounds ride the container env,
# settable per instance through the compose environment
# block) and start the cron daemon, so the in-container
# disk discipline runs from the container's first hour.
# The knobs are written into the crontab itself because
# cron does not inherit the container env. The workspace
# budget knob is written only when the instance sets
# it: an unset budget leaves the guard's budget leg
# inert, and no default stands in its place.
if command -v cron >/dev/null 2>&1 && [ -x /usr/local/bin/runs-guard.sh ]; then
  AGENT_HOME="$(getent passwd agent | cut -d: -f6)"
  {
    echo "RUNS_ARCHIVE_AFTER_HOURS=${RUNS_ARCHIVE_AFTER_HOURS:-6}"
    echo "RUNS_ARCHIVE_KEEP_HOURS=${RUNS_ARCHIVE_KEEP_HOURS:-2}"
    if [ -n "${RUNS_WORKSPACE_BUDGET_GB:-}" ]; then
      echo "RUNS_WORKSPACE_BUDGET_GB=${RUNS_WORKSPACE_BUDGET_GB}"
    fi
    echo "${RUNS_GUARD_CRON:-0 * * * *} /usr/local/bin/runs-guard.sh"
  } | crontab -u agent -
  chown agent:agent "$AGENT_HOME/runs-guard.log" 2>/dev/null || true
  cron
fi
exec /usr/sbin/sshd -D -e
