import type { Instrumentation } from "next";

// Every error the server catches (pages, route handlers, server actions) goes
// to Supabase's app_errors table when ERROR_LOG_SECRET is set (lib/errorLog.ts).
export const onRequestError: Instrumentation.onRequestError = async (error, request, context) => {
  if (process.env.NEXT_RUNTIME === "edge") return;
  const { errorReport, logServerError } = await import("@/lib/errorLog");
  await logServerError(errorReport(error, request, context));
};
