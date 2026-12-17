import { afterEach, describe, expect, it, vi } from "vitest";
import { errorReport, logServerError } from "@/lib/errorLog";

describe("errorReport", () => {
  it("keeps the message, digest and route, without query strings", () => {
    const error = Object.assign(new TypeError("boom"), { digest: "12345" });
    expect(errorReport(error, { path: "/auth/callback?code=secret" }, { routePath: "/auth/callback", routeType: "route" })).toEqual({
      message: "TypeError: boom", digest: "12345", path: "/auth/callback", route: "/auth/callback", kind: "route",
    });
  });

  it("copes with odd values", () => {
    expect(errorReport("plain", null, undefined)).toEqual({ message: "plain", digest: null, path: null, route: null, kind: null });
    expect(errorReport(new Error("x".repeat(2000)), {}, {}).message).toHaveLength(1000);
  });
});

describe("logServerError", () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });
  const report = { message: "Error: boom", digest: null, path: "/", route: "/", kind: "render" };

  it("does nothing without a secret", async () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    expect(await logServerError(report, {})).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("posts to the database function with the secret", async () => {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://abc.supabase.co");
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_x");
    const fetch = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal("fetch", fetch);
    expect(await logServerError(report, { ERROR_LOG_SECRET: "s3cret" })).toBe(true);
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("https://abc.supabase.co/rest/v1/rpc/log_app_error");
    expect(JSON.parse(init.body)).toEqual({ secret: "s3cret", ...report });
  });

  it("never throws", async () => {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://abc.supabase.co");
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_x");
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    expect(await logServerError(report, { ERROR_LOG_SECRET: "s3cret" })).toBe(false);
  });
});
