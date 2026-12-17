import { describe, expect, it } from "vitest";
import {
  activeRequestCount,
  canRequestMore,
  FOLLOW_LIMIT_PER_USER,
  leagueChoices,
  miniLeagues,
  parseLeagueId,
  selfServeLeaguesEnabled,
  statusText,
  type FollowRequest,
} from "@/lib/leagueFollow";

const classic = [
  { id: 314, name: "Overall", league_type: "s" },
  { id: 1086012, name: "BiG ReD", league_type: "x" },
  { id: 2001, name: "Work League", league_type: "x" },
  { id: 2002, name: "Uni Friends", league_type: "x" },
  { id: 2003, name: "Public Fun", league_type: "c" },
];

describe("selfServeLeaguesEnabled", () => {
  it("is on only for true", () => {
    expect(selfServeLeaguesEnabled({ SELF_SERVE_LEAGUES: "true" })).toBe(true);
    expect(selfServeLeaguesEnabled({ SELF_SERVE_LEAGUES: " TRUE " })).toBe(true);
    expect(selfServeLeaguesEnabled({ SELF_SERVE_LEAGUES: "1" })).toBe(false);
    expect(selfServeLeaguesEnabled({})).toBe(false);
  });
});

describe("miniLeagues", () => {
  it("drops FPL's system leagues and bad ids", () => {
    expect(miniLeagues([...classic, { id: 0, name: "Bad" }]).map((l) => l.id)).toEqual([1086012, 2001, 2002, 2003]);
    expect(miniLeagues(undefined)).toEqual([]);
  });
});

describe("leagueChoices", () => {
  it("orders followed, then requested, then open", () => {
    const requests: FollowRequest[] = [
      { league_id: 2002, status: "pending" },
      { league_id: 2003, status: "too_big" },
    ];
    const choices = leagueChoices(classic, [1086012], requests);
    expect(choices.map((c) => [c.name, c.state, c.status, c.canRemove])).toEqual([
      ["BiG ReD", "following", null, false],
      ["Public Fun", "requested", "too_big", true],
      ["Uni Friends", "requested", "pending", true],
      ["Work League", "open", null, false],
    ]);
  });

  it("shows your own followed request as followed, with remove", () => {
    const [choice] = leagueChoices([{ id: 2001, name: "Work League", league_type: "x" }], [], [{ league_id: 2001, status: "following" }]);
    expect(choice).toMatchObject({ state: "following", canRemove: true });
  });
});

describe("request limits", () => {
  it("counts waiting and followed requests but not refused ones", () => {
    const requests: FollowRequest[] = [
      { league_id: 1, status: "pending" },
      { league_id: 2, status: "following" },
      { league_id: 3, status: "not_member" },
      { league_id: 4, status: "too_big" },
    ];
    expect(activeRequestCount(requests)).toBe(2);
    expect(canRequestMore(requests)).toBe(true);
    const full = Array.from({ length: FOLLOW_LIMIT_PER_USER }, (_, i) => ({ league_id: i + 1, status: "pending" as const }));
    expect(canRequestMore(full)).toBe(false);
  });
});

describe("statusText", () => {
  it("explains each status", () => {
    expect(statusText(null, "following")).toBe("Followed");
    expect(statusText("pending", "requested")).toContain("within 3 hours");
    expect(statusText("too_big", "requested")).toContain("up to 50 managers");
    expect(statusText("not_member", "requested")).toContain("isn’t in this league");
    expect(statusText(null, "open")).toBe("");
  });
});

describe("parseLeagueId", () => {
  it("accepts only positive whole numbers", () => {
    expect(parseLeagueId("1086012")).toBe(1086012);
    expect(parseLeagueId(" 42 ")).toBe(42);
    expect(parseLeagueId("0")).toBeNull();
    expect(parseLeagueId("-5")).toBeNull();
    expect(parseLeagueId("12abc")).toBeNull();
    expect(parseLeagueId(null)).toBeNull();
  });
});
