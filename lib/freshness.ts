/**
 * Is the football data up to date?
 *
 * The fetch runs every 3 hours. If the last successful fetch is older than
 * STALE_AFTER_MS, at least two runs in a row have failed, been skipped or not
 * started at all (for example because GitHub paused the schedule or the
 * GitHub token in Supabase Vault expired). The home page and /api/status both
 * use this, so they always agree.
 */
export const STALE_AFTER_MS = 7 * 60 * 60 * 1000; // two missed 3-hour runs, plus slack

/** True when there's no successful fetch, or the newest one is too old. */
export function isStale(lastOkAt: string | null | undefined, now: Date = new Date()): boolean {
  if (!lastOkAt) return true;
  const finished = Date.parse(lastOkAt);
  if (Number.isNaN(finished)) return true;
  return now.getTime() - finished > STALE_AFTER_MS;
}

export type Freshness = {
  status: "ok" | "stale";
  lastUpdate: string | null;
  ageMinutes: number | null;
};

/** The body /api/status returns. */
export function freshness(lastOkAt: string | null | undefined, now: Date = new Date()): Freshness {
  const finished = lastOkAt ? Date.parse(lastOkAt) : NaN;
  const known = !Number.isNaN(finished);
  return {
    status: isStale(lastOkAt, now) ? "stale" : "ok",
    lastUpdate: known ? new Date(finished).toISOString() : null,
    ageMinutes: known ? Math.max(0, Math.floor((now.getTime() - finished) / 60_000)) : null,
  };
}
