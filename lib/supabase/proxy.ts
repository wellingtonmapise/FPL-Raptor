import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { supabaseEnv } from "@/lib/env";

/**
 * Keeps the signed-in session fresh: Supabase access tokens expire after an
 * hour, and this swaps in a new one (via cookies) before any page renders.
 * Pages decide for themselves whether they need a user.
 */
export async function updateSession(request: NextRequest) {
  let response = NextResponse.next({ request });

  const env = supabaseEnv();
  if (!env) return response;

  const supabase = createServerClient(env.url, env.key, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet) {
        cookiesToSet.forEach(({ name, value }) => request.cookies.set(name, value));
        response = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) => response.cookies.set(name, value, options));
      },
    },
  });

  // Nothing may run between creating the client and this call, or users can
  // get signed out at random. Return `response` exactly as it is.
  const { data } = await supabase.auth.getClaims();

  // Note when a signed-in user was last seen, at most once a day (a cookie
  // remembers the day), so the planner can skip people who've stopped using
  // the app. The cookie is set even if the update fails (e.g. before the
  // migration), so a failure costs one query a day, not one per page.
  const userId = data?.claims?.sub;
  const today = new Date().toISOString().slice(0, 10);
  if (typeof userId === "string" && request.cookies.get(SEEN_COOKIE)?.value !== today) {
    await supabase.from("profiles").update({ last_seen_at: new Date().toISOString() }).eq("user_id", userId);
    response.cookies.set(SEEN_COOKIE, today, {
      path: "/",
      maxAge: 60 * 60 * 24 * 2,
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
    });
  }

  return response;
}

const SEEN_COOKIE = "raptor_seen";
