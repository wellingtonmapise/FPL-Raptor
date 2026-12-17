import { describe, expect, it } from "vitest";
import { freshness, isStale, STALE_AFTER_MS } from "@/lib/freshness";

const now = new Date("2026-12-18T12:00:00Z");
const hoursAgo = (h: number) => new Date(now.getTime() - h * 60 * 60 * 1000).toISOString();

describe("isStale", () => {
  it("is fresh after a normal 3-hour gap", () => {
    expect(isStale(hoursAgo(3), now)).toBe(false);
  });

  it("is fresh right at the limit and stale just past it", () => {
    expect(isStale(new Date(now.getTime() - STALE_AFTER_MS).toISOString(), now)).toBe(false);
    expect(isStale(new Date(now.getTime() - STALE_AFTER_MS - 1000).toISOString(), now)).toBe(true);
  });

  it("is stale after two missed runs", () => {
    expect(isStale(hoursAgo(8), now)).toBe(true);
  });

  it("is stale when there has never been a successful fetch", () => {
    expect(isStale(null, now)).toBe(true);
    expect(isStale(undefined, now)).toBe(true);
    expect(isStale("", now)).toBe(true);
  });

  it("is stale when the time can't be read", () => {
    expect(isStale("not a time", now)).toBe(true);
  });

  it("treats a time slightly in the future (clock skew) as fresh", () => {
    expect(isStale(new Date(now.getTime() + 60_000).toISOString(), now)).toBe(false);
  });
});

describe("freshness", () => {
  it("reports ok with the update time and age", () => {
    expect(freshness(hoursAgo(2), now)).toEqual({ status: "ok", lastUpdate: hoursAgo(2), ageMinutes: 120 });
  });

  it("reports stale with the old update time", () => {
    expect(freshness(hoursAgo(30), now)).toEqual({ status: "stale", lastUpdate: hoursAgo(30), ageMinutes: 1800 });
  });

  it("reports stale with no time when nothing has run", () => {
    expect(freshness(null, now)).toEqual({ status: "stale", lastUpdate: null, ageMinutes: null });
  });

  it("normalises Supabase's timestamp format", () => {
    expect(freshness("2026-12-18T10:00:00.123456+00:00", now).lastUpdate).toBe("2026-12-18T10:00:00.123Z");
  });
});
