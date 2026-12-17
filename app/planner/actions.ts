"use server";

import { cleanMoves } from "@/lib/draft";
import { loadDraftData } from "@/lib/draftData";
import type { TransferPlanRow } from "@/lib/plan";
import { replanEnabled, replanInputs, type ReplanResult } from "@/lib/replan";
import { createClient, currentUserId } from "@/lib/supabase/server";

export type SavedDraft = { id: string; name: string; from_gameweek: number; moves: unknown; updated_at: string };
export type DraftResult = { ok: true; draft: SavedDraft } | { ok: false; error: string };

const MAX_DRAFTS = 5;

/** Save a planner draft: a new one when `id` is null, otherwise overwrite that one. */
export async function saveDraft(input: { id: string | null; name: string; fromGameweek: number; moves: unknown }): Promise<DraftResult> {
  const supabase = await createClient();
  const userId = await currentUserId(supabase);
  if (!userId) return { ok: false, error: "Sign in again to save drafts." };
  const name = input.name.trim().slice(0, 40) || "Draft";
  const row = { name, from_gameweek: Math.trunc(input.fromGameweek), moves: cleanMoves(input.moves), updated_at: new Date().toISOString() };

  if (input.id) {
    const { data, error } = await supabase
      .from("planner_drafts")
      .update(row)
      .eq("id", input.id)
      .eq("user_id", userId)
      .select("id,name,from_gameweek,moves,updated_at")
      .maybeSingle<SavedDraft>();
    if (error || !data) return { ok: false, error: "Couldn't save that draft. Try again." };
    return { ok: true, draft: data };
  }

  const { count, error: countError } = await supabase
    .from("planner_drafts")
    .select("id", { count: "exact", head: true })
    .eq("user_id", userId);
  if (countError) return { ok: false, error: "Saving drafts isn't set up yet." };
  if ((count ?? 0) >= MAX_DRAFTS) return { ok: false, error: `You can keep ${MAX_DRAFTS} drafts. Delete one first.` };
  const { data, error } = await supabase
    .from("planner_drafts")
    .insert({ ...row, user_id: userId })
    .select("id,name,from_gameweek,moves,updated_at")
    .single<SavedDraft>();
  if (error || !data) return { ok: false, error: "Couldn't save that draft. Try again." };
  return { ok: true, draft: data };
}

export async function deleteDraft(id: string): Promise<{ ok: boolean }> {
  const supabase = await createClient();
  const userId = await currentUserId(supabase);
  if (!userId) return { ok: false };
  const { error } = await supabase.from("planner_drafts").delete().eq("id", id).eq("user_id", userId);
  return { ok: !error };
}

// --- Re-plan on demand (lib/replan.ts, jobs/raptor/optimizer/replan.py) ---

export type ReplanStart = { ok: true; id: number } | { ok: false; error: string };
export type ReplanStatus =
  | { status: "pending" | "running" }
  | { status: "done"; result: ReplanResult }
  | { status: "failed"; error: string };

/** Save a re-plan request for the draft's first gameweek; a trigger starts the planner. */
export async function requestReplan(input: { fromGameweek: number; moves: unknown }): Promise<ReplanStart> {
  if (!replanEnabled()) return { ok: false, error: "Re-planning isn't switched on." };
  const supabase = await createClient();
  const userId = await currentUserId(supabase);
  if (!userId) return { ok: false, error: "Sign in again to re-plan." };

  const { data: plan } = await supabase
    .from("transfer_plans")
    .select("from_gameweek,horizon,free_transfers,bank,plan,expected_points,baseline_points,model_version,created_at")
    .eq("user_id", userId)
    .maybeSingle<TransferPlanRow>();
  const loaded = await loadDraftData(supabase, userId, plan);
  if (!loaded.ok) return { ok: false, error: loaded.reason };
  const { base, players } = loaded.data;
  if (base.gameweeks[0] !== Math.trunc(input.fromGameweek)) {
    return { ok: false, error: "A deadline has passed since this draft was opened. Reload the planner and try again." };
  }
  const built = replanInputs(base, new Map(players.map((p) => [p.id, p])), cleanMoves(input.moves));
  if (!built.ok) return built;

  const { data, error } = await supabase
    .from("replan_requests")
    .insert({ user_id: userId, from_gameweek: base.gameweeks[0], inputs: built.inputs })
    .select("id")
    .single<{ id: number }>();
  if (error?.code === "42501") return { ok: false, error: "You can re-plan one draft at a time, up to 10 a day. Try again later." };
  if (error || !data) return { ok: false, error: "Couldn't start the re-plan. Try again." };
  return { ok: true, id: data.id };
}

/** Where a re-plan request has got to. */
export async function replanStatus(id: number): Promise<ReplanStatus> {
  const supabase = await createClient();
  const userId = await currentUserId(supabase);
  if (!userId || !Number.isSafeInteger(id)) return { status: "failed", error: "Sign in again to see this re-plan." };
  const { data, error } = await supabase
    .from("replan_requests")
    .select("status,result,error")
    .eq("id", id)
    .eq("user_id", userId)
    .maybeSingle<{ status: string; result: ReplanResult | null; error: string | null }>();
  if (error || !data) return { status: "failed", error: "This re-plan couldn't be found." };
  if (data.status === "done" && data.result) return { status: "done", result: data.result };
  if (data.status === "failed") return { status: "failed", error: data.error ?? "The re-plan didn't work. Try again." };
  return { status: data.status === "running" ? "running" : "pending" };
}
