/**
 * Server errors into Supabase's app_errors table (see instrumentation.ts and
 * supabase/migrations/20261222000000_ask_limit_and_error_log.sql).
 *
 * Off until ERROR_LOG_SECRET is set in Vercel and the same value is stored in
 * Supabase Vault as 'error_log_secret'. Never throws: logging an error must
 * not cause another one.
 */
import { supabaseEnv } from "@/lib/env";

export type ErrorReport = { message: string; digest: string | null; path: string | null; route: string | null; kind: string | null };

/** What gets stored: no query strings (they can hold sign-in codes), lengths capped. */
export function errorReport(
  error: unknown,
  request: { path?: string } | null | undefined,
  context: { routePath?: string; routeType?: string } | null | undefined,
): ErrorReport {
  const message = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  const digest = typeof error === "object" && error !== null && "digest" in error ? String((error as { digest: unknown }).digest) : null;
  const path = request?.path ? request.path.split("?")[0] : null;
  return {
    message: message.slice(0, 1000),
    digest: digest?.slice(0, 100) ?? null,
    path: path?.slice(0, 300) ?? null,
    route: context?.routePath?.slice(0, 200) ?? null,
    kind: context?.routeType?.slice(0, 20) ?? null,
  };
}

export async function logServerError(report: ErrorReport, env: Record<string, string | undefined> = process.env): Promise<boolean> {
  const secret = env.ERROR_LOG_SECRET?.trim();
  const supabase = supabaseEnv();
  if (!secret || !supabase) return false;
  try {
    const res = await fetch(`${supabase.url}/rest/v1/rpc/log_app_error`, {
      method: "POST",
      headers: { apikey: supabase.key, "Content-Type": "application/json" },
      body: JSON.stringify({ secret, ...report }),
      signal: AbortSignal.timeout(3000),
    });
    return res.ok;
  } catch {
    return false;
  }
}
