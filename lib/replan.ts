/**
 * Re-plan on demand from a Build your own draft.
 *
 * FPL doesn't share your transfers until the next deadline, so the suggested
 * plan starts from your squad at the last deadline. Enter the transfers you've
 * already made for this gameweek in Build your own, then "Re-plan from this
 * draft": the app sends the squad they leave you with to the real planner
 * (jobs/raptor/optimizer/replan.py), which runs once in GitHub Actions and
 * writes its plan back to replan_requests.
 */
import { CHIP_LABELS, movesFromPlan, simulate, type Chip, type DraftBase, type DraftPlayer, type Move } from "@/lib/draft";
import type { PlanWeek } from "@/lib/plan";

/** The button shows only when REPLAN_ENABLED=true. */
export function replanEnabled(env: Record<string, string | undefined> = process.env): boolean {
  return env.REPLAN_ENABLED?.trim().toLowerCase() === "true";
}

export type ReplanInputs = {
  squad: { id: number; sell: number }[];
  bank: number;
  free_transfers: number;
  chips_left: Chip[];
};

export type ReplanResult = {
  from_gameweek: number;
  horizon: number;
  free_transfers: number;
  bank: number;
  plan: { weeks: PlanWeek[] };
  expected_points: number;
  baseline_points: number;
};

/** The squad, money, free transfers and chips your draft leaves you with for its first gameweek. */
export function replanInputs(
  base: DraftBase,
  players: Map<number, DraftPlayer>,
  moves: Move[],
): { ok: true; inputs: ReplanInputs } | { ok: false; error: string } {
  const first = base.gameweeks[0];
  const result = simulate(base, players, moves);
  const week = result.weeks[0];
  if (!week) return { ok: false, error: "There's no gameweek left to plan." };
  if (result.problems.some((p) => p.startsWith(`GW${first}:`))) {
    return { ok: false, error: `Fix the GW${first} problems in your draft first.` };
  }
  if (week.chip) {
    return { ok: false, error: `Remove the ${CHIP_LABELS[week.chip]} from GW${first} to re-plan: the planner decides chips itself.` };
  }
  if (week.transfers.length === 0) {
    return { ok: false, error: `Your draft makes no GW${first} transfers, so the suggested plan already starts from this squad.` };
  }
  return {
    ok: true,
    inputs: {
      squad: week.squad.map((id) => ({ id, sell: week.sell[id] ?? players.get(id)?.price ?? 0 })),
      bank: week.bankAfter,
      free_transfers: Math.max(0, week.freeTransfers - week.transfers.length),
      chips_left: [...new Set(base.chipsLeft.map((c) => c.chip))],
    },
  };
}

/** Your draft's first-week transfers, then the planner's moves on top: what "Load into planner" opens. */
export function replanMoves(draftMoves: Move[], gameweeks: number[], weeks: PlanWeek[]): Move[] {
  const first = gameweeks[0];
  const kept = draftMoves.filter((m) => m.kind === "transfer" && m.gw === first);
  return [...kept, ...movesFromPlan(weeks, gameweeks)];
}

/** One line per planned week: transfers, chip and captain. */
export function replanLines(weeks: PlanWeek[]): string[] {
  return weeks.map((w) => {
    const parts: string[] = [];
    parts.push(w.transfers.length ? w.transfers.map((t) => `${t.out.name} → ${t.in.name}`).join(", ") : "No transfers");
    if (w.hits) parts.push(`−${4 * w.hits}`);
    if (w.chip && w.chip in CHIP_LABELS) parts.push(CHIP_LABELS[w.chip as Chip]);
    parts.push(`captain ${w.captain.name}`);
    return `GW${w.gameweek}: ${parts.join(" · ")}`;
  });
}

/** How long to keep checking before saying it's taking longer than usual. */
export const REPLAN_WAIT_MS = 5 * 60 * 1000;
export const REPLAN_POLL_MS = 4000;
