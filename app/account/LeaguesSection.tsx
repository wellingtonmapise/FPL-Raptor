import type { ReactNode } from "react";
import { getEntry } from "@/lib/fplApi";
import {
  activeRequestCount,
  canRequestMore,
  FOLLOW_LIMIT_PER_USER,
  leagueChoices,
  statusText,
  type FollowRequest,
} from "@/lib/leagueFollow";
import type { createClient } from "@/lib/supabase/server";
import { followLeague, unfollowLeague } from "./actions";

const MESSAGES: Record<string, string> = {
  added: "Added. Raptor pulls it in at the next update, within 3 hours.",
  removed: "Removed.",
  full: `You can ask Raptor to follow up to ${FOLLOW_LIMIT_PER_USER} leagues. Remove one first.`,
  "not-yours": "Your linked team isn’t in that league.",
  unavailable: "FPL isn’t responding right now. Please try again shortly.",
  error: "That didn’t work. Please try again.",
};

// "Your mini-leagues" on Account: every classic league your team is in, with
// a button to ask Raptor to follow it. Shown only when SELF_SERVE_LEAGUES=true.
export default async function LeaguesSection({
  supabase,
  userId,
  result,
}: {
  supabase: Awaited<ReturnType<typeof createClient>>;
  userId: string;
  result: string | null;
}) {
  const { data: profile } = await supabase.from("profiles").select("fpl_team_id").eq("user_id", userId).maybeSingle<{ fpl_team_id: number | null }>();
  const teamId = profile?.fpl_team_id ?? null;
  const message = result ? MESSAGES[result] : null;

  let body: ReactNode;
  if (!teamId) {
    body = <p className="text-sm text-muted">Link your FPL team first, then your mini-leagues appear here.</p>;
  } else {
    const [entry, members, own] = await Promise.all([
      getEntry(teamId),
      supabase.from("league_members").select("league_id").eq("team_id", teamId),
      supabase.from("followed_leagues").select("league_id,status").eq("user_id", userId),
    ]);
    if (!entry.ok || members.error || own.error) {
      body = <p className="text-sm text-muted">Your leagues couldn’t load right now. Please try again later.</p>;
    } else {
      const requests = (own.data ?? []) as FollowRequest[];
      const choices = leagueChoices(entry.data.leagues?.classic, (members.data ?? []).map((m) => m.league_id as number), requests);
      const roomLeft = canRequestMore(requests);
      body = choices.length === 0 ? (
        <p className="text-sm text-muted">Your team isn’t in any mini-leagues yet.</p>
      ) : (
        <>
          <ul className="flex flex-col divide-y divide-line">
            {choices.map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="break-words font-medium">{c.name}</p>
                  {statusText(c.status, c.state) && <p className={`mt-0.5 text-xs leading-relaxed ${c.state === "requested" && c.status !== "pending" ? "text-warning" : "text-muted"}`}>{statusText(c.status, c.state)}</p>}
                </div>
                {c.canRemove ? (
                  <form action={unfollowLeague}><input type="hidden" name="league" value={c.id} /><button type="submit" className="button-secondary shrink-0 text-sm">Remove</button></form>
                ) : c.state === "open" ? (
                  <form action={followLeague}><input type="hidden" name="league" value={c.id} /><button type="submit" className="button-primary shrink-0 text-sm" disabled={!roomLeft}>Follow</button></form>
                ) : null}
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted">{activeRequestCount(requests)} of {FOLLOW_LIMIT_PER_USER} requests used. Leagues of up to 50 managers.</p>
        </>
      );
    }
  }

  return (
    <section id="leagues" className="surface flex flex-col gap-3 p-4 sm:p-5">
      <h2 className="font-semibold">Your mini-leagues</h2>
      <p className="text-sm text-muted">Ask Raptor to follow a league for standings, rivals, recaps and league alerts.</p>
      {message && <p role="status" className={`text-sm ${result === "added" || result === "removed" ? "text-accent" : "text-warning"}`}>{message}</p>}
      {body}
    </section>
  );
}
