/**
 * Following your own mini-leagues from Account.
 *
 * The app only saves a request (followed_leagues, status 'pending'). The next
 * fetch checks it with the secret key (jobs/raptor/follow.py): limits, that
 * the league exists and isn't too big, and that you're in it. Keep the limits
 * here in step with follow.py.
 */

export const FOLLOW_LIMIT_PER_USER = 3;
export const FOLLOW_MAX_MANAGERS = 50;

/** Account's "Your mini-leagues" shows only when SELF_SERVE_LEAGUES=true. */
export function selfServeLeaguesEnabled(env: Record<string, string | undefined> = process.env): boolean {
  return env.SELF_SERVE_LEAGUES?.trim().toLowerCase() === "true";
}

/** A classic league as FPL lists it on a team's entry. */
export type EntryLeague = { id: number; name: string; league_type?: string | null };

export type RequestStatus = "pending" | "following" | "limit" | "not_found" | "too_big" | "not_member";
export type FollowRequest = { league_id: number; status: RequestStatus };

export type LeagueChoice = {
  id: number;
  name: string;
  /** following: Raptor already has it; requested: yours, waiting or refused; open: you can ask. */
  state: "following" | "requested" | "open";
  status: RequestStatus | null;
  canRemove: boolean;
};

/** Your mini-leagues, minus FPL's system leagues (overall, country, club, gameweek). */
export function miniLeagues(classic: EntryLeague[] | null | undefined): EntryLeague[] {
  return (classic ?? []).filter((l) => Number.isSafeInteger(l.id) && l.id > 0 && l.league_type !== "s");
}

/** What Account shows for each of your mini-leagues. */
export function leagueChoices(
  classic: EntryLeague[] | null | undefined,
  followedIds: Iterable<number>,
  requests: FollowRequest[],
): LeagueChoice[] {
  const followed = new Set(followedIds);
  const mine = new Map(requests.map((r) => [r.league_id, r.status]));
  return miniLeagues(classic)
    .map((l): LeagueChoice => {
      const status = mine.get(l.id) ?? null;
      const state = followed.has(l.id) || status === "following" ? "following" : status ? "requested" : "open";
      return { id: l.id, name: l.name, state, status, canRemove: status !== null };
    })
    .sort((a, b) => order(a) - order(b) || a.name.localeCompare(b.name));
}

function order(c: LeagueChoice): number {
  return c.state === "following" ? 0 : c.state === "requested" ? 1 : 2;
}

/** Requests that use up one of your places (refused ones don't). */
export function activeRequestCount(requests: FollowRequest[]): number {
  return requests.filter((r) => r.status === "pending" || r.status === "following" || r.status === "limit").length;
}

export function canRequestMore(requests: FollowRequest[]): boolean {
  return activeRequestCount(requests) < FOLLOW_LIMIT_PER_USER;
}

export function statusText(status: RequestStatus | null, state: LeagueChoice["state"]): string {
  if (state === "following") return "Followed";
  switch (status) {
    case "pending":
      return "Added. Raptor pulls it in at the next update, within 3 hours.";
    case "limit":
      return "Waiting for a free place. Raptor follows a limited number of leagues.";
    case "not_found":
      return "FPL couldn’t find this league. Remove it and try again.";
    case "too_big":
      return `Too big: Raptor follows leagues of up to ${FOLLOW_MAX_MANAGERS} managers.`;
    case "not_member":
      return "Your linked team isn’t in this league.";
    default:
      return "";
  }
}

/** A positive league id from a form field, or null. */
export function parseLeagueId(value: unknown): number | null {
  const text = typeof value === "string" ? value.trim() : "";
  if (!/^\d{1,10}$/.test(text)) return null;
  const id = Number(text);
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}
