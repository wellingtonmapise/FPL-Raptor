"use client";

import { useEffect, useRef, useState } from "react";
import { replanStatus, requestReplan, type ReplanStatus } from "@/app/planner/actions";
import Sheet from "@/components/Sheet";
import type { Move } from "@/lib/draft";
import { REPLAN_POLL_MS, REPLAN_WAIT_MS, replanLines, replanMoves, type ReplanResult } from "@/lib/replan";

type State =
  | { kind: "starting" }
  | { kind: "waiting"; id: number; started: number; slow: boolean }
  | { kind: "done"; result: ReplanResult }
  | { kind: "failed"; error: string };

const signed = (n: number) => `${n >= 0 ? "+" : "−"}${Math.abs(n).toFixed(1)}`;

// "Re-plan from this draft": starts the planner on the squad your draft leaves
// you with this gameweek, waits for it, and offers to load its plan.
export default function ReplanSheet({
  gameweeks,
  moves,
  onLoad,
  onClose,
}: {
  gameweeks: number[];
  moves: Move[];
  onLoad: (moves: Move[]) => void;
  onClose: () => void;
}) {
  const [state, setState] = useState<State>({ kind: "starting" });
  const [elapsed, setElapsed] = useState(0);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    requestReplan({ fromGameweek: gameweeks[0], moves })
      .then((r) => setState(r.ok ? { kind: "waiting", id: r.id, started: Date.now(), slow: false } : { kind: "failed", error: r.error }))
      .catch(() => setState({ kind: "failed", error: "Couldn't start the re-plan. Try again." }));
  }, [gameweeks, moves]);

  useEffect(() => {
    if (state.kind !== "waiting") return;
    let cancelled = false;
    const timer = window.setInterval(async () => {
      setElapsed(Math.round((Date.now() - state.started) / 1000));
      let next: ReplanStatus;
      try { next = await replanStatus(state.id); } catch { return; } // try again on the next tick
      if (cancelled) return;
      if (next.status === "done") setState({ kind: "done", result: next.result });
      else if (next.status === "failed") setState({ kind: "failed", error: next.error });
      else if (!state.slow && Date.now() - state.started > REPLAN_WAIT_MS) setState({ ...state, slow: true });
    }, REPLAN_POLL_MS);
    return () => { cancelled = true; window.clearInterval(timer); };
  }, [state]);

  return (
    <Sheet title="Re-plan from this draft" onClose={onClose}>
      <div className="space-y-4 p-5" aria-live="polite">
        {state.kind === "starting" && <p className="text-sm text-muted">Sending your GW{gameweeks[0]} squad to the planner…</p>}
        {state.kind === "waiting" && (
          <>
            <p className="text-sm">Planning from your draft{elapsed > 0 ? ` · ${elapsed}s` : "…"}</p>
            <p className="text-xs leading-relaxed text-muted">
              {state.slow
                ? "This is taking longer than usual. You can close this; the result stays here until you reload the planner."
                : "The planner starts in the cloud, so this usually takes a minute or two."}
            </p>
          </>
        )}
        {state.kind === "failed" && <p role="alert" className="text-sm text-warning">{state.error}</p>}
        {state.kind === "done" && (
          <>
            <p className="text-sm">
              From your draft, the planner expects <strong>{state.result.expected_points.toFixed(1)}</strong> points over GW{state.result.from_gameweek}
              {state.result.horizon > 1 ? `–${state.result.from_gameweek + state.result.horizon - 1}` : ""}, {signed(state.result.expected_points - state.result.baseline_points)} against making no more transfers.
            </p>
            <ul className="space-y-1 text-sm">
              {replanLines(state.result.plan.weeks).map((line) => <li key={line}>{line}</li>)}
            </ul>
            <p className="text-xs text-muted">Loading keeps your GW{gameweeks[0]} transfers and adds the planner’s moves. You can change anything afterward.</p>
            <button type="button" className="button-primary" onClick={() => onLoad(replanMoves(moves, gameweeks, state.result.plan.weeks))}>Load into planner</button>
          </>
        )}
        {state.kind !== "done" && <button type="button" className="button-secondary" onClick={onClose}>Close</button>}
      </div>
    </Sheet>
  );
}
