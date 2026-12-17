"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getEntry } from "@/lib/fplApi";
import { canRequestMore, miniLeagues, parseLeagueId, selfServeLeaguesEnabled, type FollowRequest } from "@/lib/leagueFollow";
import { createClient, currentUserId } from "@/lib/supabase/server";

// Asking Raptor to follow one of your mini-leagues. This only saves a request;
// the next fetch checks it (jobs/raptor/follow.py) and pulls the league in.

function done(result: string): never {
  revalidatePath("/account");
  revalidatePath("/league");
  redirect(`/account?league=${result}#leagues`);
}

export async function followLeague(formData: FormData): Promise<void> {
  if (!selfServeLeaguesEnabled()) redirect("/account");
  const leagueId = parseLeagueId(formData.get("league"));
  if (!leagueId) done("error");

  const supabase = await createClient();
  const userId = await currentUserId(supabase);
  if (!userId) redirect("/login?next=/account");

  const { data: profile } = await supabase.from("profiles").select("fpl_team_id").eq("user_id", userId).maybeSingle<{ fpl_team_id: number | null }>();
  if (!profile?.fpl_team_id) redirect("/onboarding");

  const entry = await getEntry(profile.fpl_team_id);
  if (!entry.ok) done("unavailable");
  const league = miniLeagues(entry.data.leagues?.classic).find((l) => l.id === leagueId);
  if (!league) done("not-yours");

  const { data: requests, error: readError } = await supabase.from("followed_leagues").select("league_id,status").eq("user_id", userId);
  if (readError) done("error");
  if (!canRequestMore((requests ?? []) as FollowRequest[])) done("full");

  const { error } = await supabase.from("followed_leagues").insert({ user_id: userId, league_id: league.id, league_name: league.name.slice(0, 80) });
  if (error && error.code !== "23505") done("error"); // 23505: already asked
  done("added");
}

export async function unfollowLeague(formData: FormData): Promise<void> {
  if (!selfServeLeaguesEnabled()) redirect("/account");
  const leagueId = parseLeagueId(formData.get("league"));
  if (!leagueId) done("error");

  const supabase = await createClient();
  const userId = await currentUserId(supabase);
  if (!userId) redirect("/login?next=/account");

  const { error } = await supabase.from("followed_leagues").delete().eq("user_id", userId).eq("league_id", leagueId);
  done(error ? "error" : "removed");
}
