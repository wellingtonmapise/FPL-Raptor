"""Re-plan on demand: the planner, run once from a squad a user sent.

    REQUEST_ID=42 uv run python -m raptor.optimizer.replan

FPL doesn't share a manager's transfers until the next deadline, so the
scheduled plan starts from the squad at the last deadline. In Build your own,
a user can enter the transfers they've already made and tap "Re-plan from this
draft". The app saves a row in replan_requests (squad, selling prices, bank,
free transfers left, chips left); a database trigger starts replan.yml with
its id; this solves with the same code as the scheduled planner
(run.plan_from_inputs) and writes the result back to the row.

Everything in the request is checked here with the secret key: a legal
15-man squad, a sane bank and free transfers, chips the manager really has
(from FPL), and that the request is for the next deadline.
"""

from __future__ import annotations

import logging
import os
import sys
from collections import Counter
from datetime import datetime, timezone

from raptor.config import load_settings
from raptor.db import Database
from raptor.fpl import FplClient, FplUnavailable
from raptor.model.predict import load_model
from raptor.optimizer.chips import available_chips, chip_windows
from raptor.optimizer.run import HORIZON, latest_predictions, plan_from_inputs, plan_json, players_from_bootstrap
from raptor.run import announce

log = logging.getLogger("raptor.replan")

TABLE = "replan_requests"
SQUAD_SHAPE = {1: 2, 2: 5, 3: 5, 4: 3}
MAX_BANK = 1000  # £100m: more than anyone can have


class ReplanError(Exception):
    """A problem to show the user, in plain words."""


def check_inputs(inputs: dict, elements: dict[int, dict]) -> tuple[set[int], dict[int, int], int, int, set[str]]:
    """(squad, selling prices, bank, free transfers, chips claimed) or ReplanError."""
    try:
        rows = inputs["squad"]
        squad = {int(r["id"]) for r in rows}
        sell = {int(r["id"]): int(r["sell"]) for r in rows}
        bank = int(inputs["bank"])
        ft = int(inputs["free_transfers"])
        chips = {str(c) for c in inputs.get("chips_left", [])}
    except (KeyError, TypeError, ValueError):
        raise ReplanError("The draft couldn't be read. Open Build your own again and retry.") from None
    if len(rows) != 15 or len(squad) != 15:
        raise ReplanError("A squad needs 15 different players.")
    unknown = squad - set(elements)
    if unknown:
        raise ReplanError("Some players in this draft aren't in FPL any more.")
    if Counter(elements[i]["element_type"] for i in squad) != Counter(SQUAD_SHAPE):
        raise ReplanError("A squad needs 2 goalkeepers, 5 defenders, 5 midfielders and 3 forwards.")
    if max(Counter(elements[i]["team"] for i in squad).values()) > 3:
        raise ReplanError("A squad can have at most 3 players from one club.")
    if not 0 <= bank <= MAX_BANK or not 0 <= ft <= 5 or any(not 0 < v <= 200 for v in sell.values()):
        raise ReplanError("The draft's money or free transfers don't add up.")
    return squad, sell, bank, ft, chips


def run_replan(fpl: FplClient, db: Database, request_id: int, now: datetime) -> str:
    rows = db.select(TABLE, "id,user_id,from_gameweek,inputs,status", {"id": f"eq.{request_id}"})
    if not rows:
        return f"request {request_id} not found"
    request = rows[0]
    if request["status"] != "pending":
        return f"request {request_id} already {request['status']}"
    db.update(TABLE, {"status": "running"}, {"id": f"eq.{request_id}"})

    try:
        bootstrap = fpl.bootstrap()
        upcoming = sorted(
            e["id"] for e in bootstrap["events"]
            if datetime.fromisoformat(e["deadline_time"].replace("Z", "+00:00")) > now
        )[:HORIZON]
        if not upcoming or request["from_gameweek"] != upcoming[0]:
            raise ReplanError("A deadline has passed since this draft was made. Open Build your own again and retry.")
        elements = {e["id"]: e for e in bootstrap["elements"]}
        squad, sell, bank, ft, claimed = check_inputs(request["inputs"] or {}, elements)

        profiles = db.select("profiles", "fpl_team_id", {"user_id": f"eq.{request['user_id']}"})
        team_id = profiles[0]["fpl_team_id"] if profiles else None
        if not team_id:
            raise ReplanError("Link your FPL team first.")
        # Only chips FPL says you still have, and that the draft hasn't used.
        history = fpl.entry_history(team_id) or {}
        chips = [c for c in available_chips(history, chip_windows(bootstrap), upcoming) if c.chip in claimed]

        xp = latest_predictions(db, upcoming)
        if not xp:
            raise ReplanError("Expected points aren't ready yet. Try again after the next update.")
        _, meta = load_model()
        result = plan_from_inputs(players_from_bootstrap(bootstrap, sell), squad, xp, upcoming, bank, ft, chips)
    except ReplanError as exc:
        db.update(TABLE, {"status": "failed", "error": str(exc), "finished_at": now.isoformat()}, {"id": f"eq.{request_id}"})
        return f"request {request_id} refused: {exc}"
    except FplUnavailable:
        db.update(TABLE, {"status": "failed", "error": "FPL isn't responding. Try again in a few minutes.", "finished_at": now.isoformat()}, {"id": f"eq.{request_id}"})
        raise
    except Exception:
        db.update(TABLE, {"status": "failed", "error": "Something went wrong while planning. Try again.", "finished_at": now.isoformat()}, {"id": f"eq.{request_id}"})
        raise

    plan = result.plan
    db.update(
        TABLE,
        {
            "status": "done",
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "result": {
                "from_gameweek": upcoming[0],
                "horizon": len(upcoming),
                "free_transfers": ft,
                "bank": bank,
                "plan": plan_json(plan, xp, result),
                "expected_points": round(plan.expected_points, 2),
                "baseline_points": round(plan.baseline_points, 2),
                "model_version": meta["version"],
            },
        },
        {"id": f"eq.{request_id}"},
    )
    return f"request {request_id}: +{plan.gain:.1f} over GW{upcoming[0]}-{upcoming[-1]}"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raw = os.environ.get("REQUEST_ID", "").strip()
    if not raw.isdigit():
        raise SystemExit("REQUEST_ID must be a request number")
    settings = load_settings()
    db = Database(settings.supabase_url, settings.supabase_secret_key, dry_run=settings.dry_run)
    summary = run_replan(FplClient(), db, int(raw), datetime.now(timezone.utc))
    log.info("Done: %s", summary)
    announce("notice", "Re-plan", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
