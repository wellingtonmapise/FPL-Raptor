import { NextResponse } from "next/server";
import { freshness } from "@/lib/freshness";
import { getSupabase } from "@/lib/supabase/public";

// Is the football data up to date? For an uptime monitor: 200 while the last
// successful fetch is recent, 503 once it's stale (see lib/freshness.ts) or
// the database can't be reached. It reads job status with the publishable key
// (job_runs is public), so it needs no secrets and doesn't depend on GitHub:
// it still answers 503 when the scheduler itself has stopped.
export const dynamic = "force-dynamic";

const noStore = { "Cache-Control": "no-store" };

export async function GET() {
  const supabase = getSupabase();
  if (!supabase) return NextResponse.json({ status: "unavailable", error: "Not set up" }, { status: 503, headers: noStore });

  const { data, error } = await supabase
    .from("job_runs")
    .select("finished_at")
    .eq("job", "fetch")
    .eq("status", "ok")
    .order("finished_at", { ascending: false })
    .limit(1)
    .maybeSingle<{ finished_at: string | null }>();
  if (error) return NextResponse.json({ status: "unavailable", error: "Database unavailable" }, { status: 503, headers: noStore });

  const body = freshness(data?.finished_at);
  return NextResponse.json(body, { status: body.status === "ok" ? 200 : 503, headers: noStore });
}
