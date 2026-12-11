// The bridge's config seam for the scheduler backend: where
// the scheduler server's API lives. This is the ONLY
// scheduler module naming the backend's host or port.
// Precedence: SCHEDULER_API_* env (the scheduler original's
// seam names, fed by the privileged hostEnv record — see
// server/src/env.ts) over SCHEDULER_PORT, the scheduling
// live config's own env face, carried on the same record.
// No port default stands: when neither name yields a port
// the seam refuses named rather than dialing a guessed
// port — the pipeline consumers' rule (env override, then
// the live config, then unresolved), in this tree's form,
// where the config reaches the seam as record data because
// action code cannot read the host's files or environment.

export interface BackendAddress {
  host: string;
  port: number;
}

const DEFAULT_HOST = "127.0.0.1";

function parsePort(raw: string | undefined): number | null {
  const parsed = raw ? Number.parseInt(raw, 10) : Number.NaN;
  return Number.isInteger(parsed) && parsed >= 1 && parsed <= 65535 ? parsed : null;
}

export function backendAddress(env: Record<string, string | undefined> = {}): BackendAddress {
  const port = parsePort(env.SCHEDULER_API_PORT) ?? parsePort(env.SCHEDULER_PORT);
  if (port == null) {
    throw new Error(
      "scheduler port unresolved: neither SCHEDULER_API_PORT nor " +
        "SCHEDULER_PORT (the scheduling live config's env face) stands " +
        "in the host env record — the bridge refuses to dial a guessed port",
    );
  }
  const host = env.SCHEDULER_API_HOST?.trim();
  return { host: host ? host : DEFAULT_HOST, port };
}

export function unreachableMessage(address: BackendAddress): string {
  return (
    `Scheduler server unreachable on ${address.host}:${address.port} — ` +
    "is the scheduler server running?"
  );
}
