"""Transfer plans for every signed-up manager.

    uv run python -m raptor.optimizer.run

Runs after the predictions. For each user with a team: reads their latest
squad, works out free transfers, bank, selling prices and unused chips from
public FPL data, and solves a 4-gameweek plan with the model's expected
points, placing chips where they're worth it (chips.py). Saves it to
transfer_plans, alongside the "no transfers" baseline.

Only active users are planned (seen in the last ACTIVE_DAYS days, or with
notifications on, since deadline reminders include the plan), oldest plan
first, and new plans stop starting after PLAN_BUDGET_SECONDS so the fetch
stays inside its 30-minute limit. Anyone left over goes first next run.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone

from raptor.config import load_settings
from raptor.db import Database, SupabaseError
from raptor.fpl import FplClient, FplUnavailable
from raptor.model.predict import load_model
from raptor.optimizer.chips import ChipCopy, ChipOption, ChipPlan, available_chips, chip_windows, plan_with_chips
from raptor.optimizer.inputs import bank, free_transfers, purchase_prices, selling_price
from raptor.optimizer.solve import CHIP_LABELS, Plan, Player, candidate_pool
from raptor.run import announce, utc_now

log = logging.getLogger("raptor.plans")

HORIZON = 4
ACTIVE_DAYS = 14
DEFAULT_BUDGET_SECONDS = 20 * 60
JOB_NAME = "plans"
MIGRATION = "supabase/migrations/20261003000002_transfer_plans.sql"


def _in(values) -> str:
    return "in.(" + ",".join(str(v) for v in values) + ")"


def latest_predictions(db: Database, gameweeks: list[int]) -> dict[tuple[int, int], float]:
    newest: dict[tuple[int, int], dict] = {}
    for row in db.select("predictions", "player_id,gameweek_id,expected_points,created_at", {"gameweek_id": _in(gameweeks)}):
        key = (row["player_id"], row["gameweek_id"])
        if key not in newest or row["created_at"] > newest[key]["created_at"]:
            newest[key] = row
    return {k: float(v["expected_points"]) for k, v in newest.items()}


def current_squad(db: Database, fpl: FplClient, team_id: int, gameweek_id: int) -> set[int]:
    rows = db.select("picks", "player_id", {"team_id": f"eq.{team_id}", "gameweek_id": f"eq.{gameweek_id}"})
    if len(rows) == 15:
        return {r["player_id"] for r in rows}
    live = fpl.picks(team_id, gameweek_id)
    return {p["element"] for p in (live or {}).get("picks", [])}


def chip_json(option: ChipOption) -> dict:
    return {
        "chip": option.chip,
        "label": option.label,
        "advice": option.advice,
        "best_week": option.best_week,
        "gain": round(option.gain, 2),
        "by_week": {str(g): round(v, 2) for g, v in sorted(option.by_week.items())},
        "expires": option.expires,
    }


def plan_json(plan: Plan, xp: dict[tuple[int, int], float], chips: ChipPlan | None = None) -> dict:
    def player(p: Player, g: int | None = None, sell: bool = False) -> dict:
        out = {"id": p.id, "name": p.name, "position": p.position, "team": p.team, "price": p.price}
        if sell:
            out["sell"] = p.sell
        if g is not None:
            out["xp"] = round(xp.get((p.id, g), 0.0), 2)
        return out

    return {
        "weeks": [
            {
                "gameweek": w.gameweek,
                "free_transfers": w.free_transfers,
                "hits": w.hits,
                "transfers": [
                    {"out": player(o, w.gameweek, sell=True), "in": player(i, w.gameweek)} for o, i in w.transfers
                ],
                "captain": player(w.captain, w.gameweek),
                "lineup": [player(p, w.gameweek) for p in w.lineup],
                "bench": [player(p, w.gameweek) for p in w.bench],
                "expected_points": round(w.expected_points, 2),
                "bank_after": w.bank_after,
                "chip": w.chip,
            }
            for w in plan.weeks
        ],
        "chips": [chip_json(o) for o in (chips.options if chips else [])],
        "no_chip_points": round(chips.base.expected_points, 2) if chips and chips.base else None,
    }


def plan_for_team(fpl: FplClient, db: Database, team_id: int, bootstrap: dict, current_gw: int,
                  gameweeks: list[int], xp: dict[tuple[int, int], float]) -> tuple[ChipPlan, int, int, dict]:
    history = fpl.entry_history(team_id) or {}
    transfers = fpl.entry_transfers(team_id)
    squad = current_squad(db, fpl, team_id, current_gw)
    if len(squad) != 15:
        raise ValueError(f"couldn't load a full squad for team {team_id}")
    elements = {e["id"]: e for e in bootstrap["elements"]}
    paid = purchase_prices(squad, transfers, elements)
    sell = {i: selling_price(paid[i], elements[i]["now_cost"]) for i in squad if i in paid and i in elements}
    players = players_from_bootstrap(bootstrap, sell)
    ft, money = free_transfers(history), bank(history)
    windows = chip_windows(bootstrap)
    chips = available_chips(history, windows, gameweeks)
    # For the do-it-yourself planner: the squad's selling prices and every chip still unused.
    extras = {
        "squad": [{"id": p.id, "sell": p.sell} for p in players if p.id in squad],
        "chips_left": [
            {"chip": c.chip, "from": min(c.weeks), "expires": c.expires}
            for c in available_chips(history, windows, list(range(gameweeks[0], 39)))
        ],
    }
    return plan_from_inputs(players, squad, xp, gameweeks, money, ft, chips), ft, money, extras


def players_from_bootstrap(bootstrap: dict, sell: dict[int, int]) -> list[Player]:
    """Every player at today's price, with the selling price for those in your squad (today's if unknown)."""
    return [
        Player(
            id=e["id"],
            name=e["web_name"],
            team=e["team"],
            position=e["element_type"],
            price=e["now_cost"],
            sell=sell.get(e["id"], e["now_cost"]),
        )
        for e in bootstrap["elements"]
    ]


def plan_from_inputs(players: list[Player], squad: set[int], xp: dict[tuple[int, int], float], gameweeks: list[int],
                     money: int, ft: int, chips: list[ChipCopy]) -> ChipPlan:
    """The plan from a squad, bank, free transfers and unused chips: shared by the
    scheduled planner and the on-demand re-plan (replan.py), so both always agree."""
    pool = candidate_pool(players, squad, xp, gameweeks)
    return plan_with_chips(pool, squad, xp, gameweeks, money, ft, chips)


def describe_first_week(plan: Plan) -> str:
    first = plan.weeks[0]
    chip = f"{CHIP_LABELS[first.chip]}: " if first.chip else ""
    if not first.transfers:
        return chip + "roll" if not chip else chip.rstrip(": ")
    moves = ", ".join(f"{o.name}→{i.name}" for o, i in first.transfers[:4])
    if len(first.transfers) > 4:
        moves += f" +{len(first.transfers) - 4} more"
    return chip + moves + (f" (−{4 * first.hits})" if first.hits else "")


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def users_to_plan(db: Database, now: datetime) -> tuple[list[dict], int]:
    """Active users with a team, those without a plan or with the oldest one first.

    Returns (profiles to plan, number skipped as inactive). A user with no
    last_seen_at yet (before the migration, or not back since it) counts as
    active, so nobody loses their plan because of the change itself.
    """
    try:
        profiles = db.select("profiles", "user_id,fpl_team_id,last_seen_at", {"fpl_team_id": "not.is.null"})
    except SupabaseError as exc:
        if "last_seen_at" not in str(exc):
            raise
        profiles = db.select("profiles", "user_id,fpl_team_id", {"fpl_team_id": "not.is.null"})
    with_push = {row["user_id"] for row in db.select("push_subscriptions", "user_id")}
    cutoff = now - timedelta(days=ACTIVE_DAYS)

    def active(profile: dict) -> bool:
        seen = _parse_time(profile.get("last_seen_at"))
        return seen is None or seen >= cutoff or profile["user_id"] in with_push

    chosen = [p for p in profiles if active(p)]
    try:
        planned_at = {row["user_id"]: row.get("created_at") or "" for row in db.select("transfer_plans", "user_id,created_at")}
    except SupabaseError:
        planned_at = {}
    chosen.sort(key=lambda p: (p["user_id"] in planned_at, planned_at.get(p["user_id"], "")))
    return chosen, len(profiles) - len(chosen)


def budget_seconds() -> float:
    try:
        return float(os.environ.get("PLAN_BUDGET_SECONDS", DEFAULT_BUDGET_SECONDS))
    except ValueError:
        return DEFAULT_BUDGET_SECONDS


def run_plans(fpl: FplClient, db: Database, now: datetime, clock=time.monotonic) -> str:
    profiles, inactive = users_to_plan(db, now)
    if not profiles:
        return "no users with a team yet" if not inactive else f"no active users ({inactive} inactive skipped)"
    bootstrap = fpl.bootstrap()
    current = next((e for e in bootstrap["events"] if e.get("is_current")), None)
    upcoming = sorted(
        e["id"] for e in bootstrap["events"] if datetime.fromisoformat(e["deadline_time"].replace("Z", "+00:00")) > now
    )[:HORIZON]
    if not current or not upcoming:
        return "no squads or upcoming gameweeks (pre-season or season over)"
    xp = latest_predictions(db, upcoming)
    if not xp:
        return "no predictions yet"
    _, meta = load_model()

    done, failed = [], []
    budget, started, seconds = budget_seconds(), clock(), []
    deferred = 0
    for index, profile in enumerate(profiles):
        if clock() - started > budget:
            deferred = len(profiles) - index
            log.warning("Time budget of %.0fs used; %d plans wait for the next run", budget, deferred)
            break
        team = profile["fpl_team_id"]
        began = clock()
        try:
            chips, ft, money, extras = plan_for_team(fpl, db, team, bootstrap, current["id"], upcoming, xp)
            plan = chips.plan
        except FplUnavailable:
            raise
        except Exception as exc:  # one bad team shouldn't stop the rest
            log.warning("Plan for team %s failed: %s", team, exc)
            failed.append(f"{team}: {type(exc).__name__}")
            continue
        row = {
            "user_id": profile["user_id"],
            "team_id": team,
            "from_gameweek": upcoming[0],
            "horizon": len(upcoming),
            "free_transfers": ft,
            "bank": money,
            "plan": {**plan_json(plan, xp, chips), **extras},
            "expected_points": round(plan.expected_points, 2),
            "baseline_points": round(plan.baseline_points, 2),
            "model_version": meta["version"],
            "created_at": now.isoformat(timespec="seconds"),
        }
        try:
            db.upsert("transfer_plans", [row], on_conflict="user_id")
        except SupabaseError as exc:
            if "PGRST205" in str(exc) or ("transfer_plans" in str(exc) and "does not exist" in str(exc)):
                return f"plans skipped (run {MIGRATION})"
            raise
        later = ", ".join(f"{CHIP_LABELS[c]} GW{g}" for g, c in sorted(chips.chips.items()) if g != upcoming[0])
        done.append(
            f"{team}: {describe_first_week(plan)}, +{plan.gain:.1f} over GW{upcoming[0]}-{upcoming[-1]}"
            + (f" ({later})" if later else "")
        )
        seconds.append(clock() - began)

    summary = f"{len(done)} plan{'s' if len(done) != 1 else ''}"
    if seconds:
        summary += f" in {sum(seconds):.0f}s ({sum(seconds) / len(seconds):.1f}s each)"
    if done:
        summary += " (" + "; ".join(done[:5]) + ("; …" if len(done) > 5 else "") + ")"
    if failed:
        summary += f"; {len(failed)} failed ({', '.join(failed[:3])})"
    if deferred:
        summary += f"; {deferred} deferred to the next run (time budget)"
    if inactive:
        summary += f"; {inactive} inactive skipped"
    return summary


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    db = Database(settings.supabase_url, settings.supabase_secret_key, dry_run=settings.dry_run)
    run = db.insert("job_runs", [{"job": JOB_NAME}], returning=True)[0]
    run_filter = {"id": f"eq.{run['id']}"}
    try:
        summary = run_plans(FplClient(), db, datetime.now(timezone.utc))
    except FplUnavailable as exc:
        db.update("job_runs", {"status": "skipped", "finished_at": utc_now(), "detail": str(exc)[:500]}, run_filter)
        announce("warning", "FPL unavailable, plans skipped", str(exc))
        return 0
    except Exception as exc:
        db.update("job_runs", {"status": "failed", "finished_at": utc_now(), "detail": f"{type(exc).__name__}: {exc}"[:500]}, run_filter)
        announce("error", "Transfer plans failed", f"{type(exc).__name__}: {exc}")
        raise
    db.update("job_runs", {"status": "ok", "finished_at": utc_now(), "detail": summary[:500]}, run_filter)
    log.info("Done: %s", summary)
    announce("notice", "Transfer plans", summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
