import { describe, expect, it } from "vitest";
import type { DraftBase, DraftPlayer, Move } from "@/lib/draft";
import type { PlanPlayer, PlanWeek } from "@/lib/plan";
import { replanEnabled, replanInputs, replanLines, replanMoves } from "@/lib/replan";

// Squad: GK 1-2, DEF 3-7, MID 8-12, FWD 13-15, three to a club. Market: 20 (MID, club 6).
const P = (id: number, position: number, team: number, price: number): DraftPlayer => ({
  id, name: `P${id}`, team, club: `C${team}`, position, price, status: "a", chance: null, owned: 5, xp: [4, 4, 4],
});
const squadPlayers = [
  P(1, 1, 1, 50), P(2, 1, 2, 40),
  ...[3, 4, 5, 6, 7].map((id) => P(id, 2, 1 + Math.floor((id - 2) / 3), 50)),
  ...[8, 9, 10, 11, 12].map((id) => P(id, 3, 3 + Math.floor((id - 8) / 3), 70)),
  ...[13, 14, 15].map((id) => P(id, 4, 5, 75)),
];
const players = new Map([...squadPlayers, P(20, 3, 6, 75)].map((p) => [p.id, p]));
const base: DraftBase = {
  gameweeks: [6, 7, 8],
  squad: squadPlayers.map((p) => p.id),
  bank: 10,
  freeTransfers: 2,
  sell: { 12: 68 },
  chipsLeft: [
    { chip: "wildcard", from: 2, expires: 19 },
    { chip: "wildcard", from: 20, expires: 38 },
    { chip: "3xc", from: 1, expires: 19 },
  ],
};
const transfer: Move = { kind: "transfer", gw: 6, out: 12, in: 20 };

describe("replanEnabled", () => {
  it("is on only for true", () => {
    expect(replanEnabled({ REPLAN_ENABLED: "true" })).toBe(true);
    expect(replanEnabled({ REPLAN_ENABLED: "yes" })).toBe(false);
    expect(replanEnabled({})).toBe(false);
  });
});

describe("replanInputs", () => {
  it("sends the squad after this week's transfers, with money and transfers left", () => {
    const result = replanInputs(base, players, [transfer, { kind: "captain", gw: 7, id: 13 }]);
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    const { inputs } = result;
    expect(inputs.squad.map((p) => p.id).sort((a, b) => a - b)).toEqual([...base.squad.filter((id) => id !== 12), 20].sort((a, b) => a - b));
    expect(inputs.squad.find((p) => p.id === 20)?.sell).toBe(75);
    expect(inputs.bank).toBe(10 + 68 - 75);
    expect(inputs.free_transfers).toBe(1);
    expect(inputs.chips_left).toEqual(["wildcard", "3xc"]);
  });

  it("refuses a draft with no transfers this week", () => {
    const result = replanInputs(base, players, [{ kind: "transfer", gw: 7, out: 12, in: 20 }]);
    expect(result).toEqual({ ok: false, error: "Your draft makes no GW6 transfers, so the suggested plan already starts from this squad." });
  });

  it("refuses a chip in the first week", () => {
    const result = replanInputs(base, players, [transfer, { kind: "chip", gw: 6, chip: "wildcard" }]);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error).toContain("Remove the Wildcard from GW6");
  });

  it("refuses a first week with problems", () => {
    const result = replanInputs(base, players, [{ kind: "transfer", gw: 6, out: 99, in: 20 }]);
    expect(result).toEqual({ ok: false, error: "Fix the GW6 problems in your draft first." });
  });
});

const pp = (id: number, name = `P${id}`): PlanPlayer => ({ id, name, position: 3, team: 1, price: 70 });
const week = (gameweek: number, extra: Partial<PlanWeek> = {}): PlanWeek => ({
  gameweek, free_transfers: 1, hits: 0, transfers: [], captain: pp(13, "Haaland"), lineup: [], bench: [], expected_points: 50, bank_after: 0, ...extra,
});

describe("replanMoves", () => {
  it("keeps your first-week transfers and adds the planner's moves", () => {
    const weeks = [week(6, { transfers: [{ out: pp(11), in: pp(21) }] }), week(7, { chip: "3xc" })];
    const moves = replanMoves([transfer, { kind: "captain", gw: 6, id: 1 }, { kind: "transfer", gw: 7, out: 3, in: 4 }], base.gameweeks, weeks);
    expect(moves).toEqual([
      transfer,
      { kind: "transfer", gw: 6, out: 11, in: 21 },
      { kind: "captain", gw: 6, id: 13 },
      { kind: "chip", gw: 7, chip: "3xc" },
      { kind: "captain", gw: 7, id: 13 },
    ]);
  });
});

describe("replanLines", () => {
  it("summarises each week", () => {
    expect(replanLines([
      week(6, { transfers: [{ out: pp(11, "Saka"), in: pp(21, "Palmer") }], hits: 1 }),
      week(7, { chip: "bboost" }),
    ])).toEqual([
      "GW6: Saka → Palmer · −4 · captain Haaland",
      "GW7: No transfers · Bench Boost · captain Haaland",
    ]);
  });
});
