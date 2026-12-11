// Seed goals: the goal records with their contracts,
// pings, and last posts.

import type { GoalRecord } from "../types";
import type { SeedTime } from "./time";

export function buildGoals(t: SeedTime): GoalRecord[] {
  const { minsAgo } = t;
  const goals: GoalRecord[] = [
    {
      slug: "platform-build",
      project: "workbench-viewer",
      title: "Platform build",
      shortObjective: "one unified app over one pipeline, on Kit v1",
      contract: {
        objective: "Scheduler, workbench, runner, and attention in one unified app over one pipeline, on Kit v1.",
        completeWhen: "S0–S11 landed; the four apps live over pipeline feeds; the four source repos archived as they are.",
        blockedOnlyWhen: "A hard stop fires (push, external send, purchase, permission card) or a §10 decision is genuinely unruled.",
        continuation: "Agent-clearable work continues without a tap; the ping measures the record every 15 minutes.",
      },
      ping: { entryId: "goal-ping-platform-build", cadenceMinutes: 15, armed: true },
      lastPost: {
        handle: "@workbench-viewer",
        status_code: "WORKING",
        summary: "S2 kit extraction in flight; four frontend lanes staffed on the frozen contracts",
        refs: { project: "workbench-viewer", plan: "2026-11-12-consolidation-plan", todo_ids: [] },
        ongoing: ["S2 — kit extraction + consumer switch"],
        postedAt: minsAgo(20),
      },
    },
    {
      slug: "copperleaf-dag",
      project: "copperleaf",
      title: "Copperleaf v2 — serving DAG",
      contract: {
        objective: "Store-sourced serving for the copperleaf: the DAG complete except Step 6.",
        completeWhen: "Step 6's reparse cadence is ruled and the reparse runs on it.",
        blockedOnlyWhen: "The Step 6 cadence tap — the owner's alone.",
        continuation: "Daily runs continue on the current cadence meanwhile.",
      },
      ping: { entryId: "goal-ping-copperleaf-dag", cadenceMinutes: 60, armed: false },
      lastPost: null,
    },
  ];
  return goals;
}
