"""Price-change watch: data for predicting rises and falls (shadow only).

FPL changes prices overnight according to net transfers, by a rule it doesn't
publish. Before Raptor shows any prediction, this collects the evidence:

  - price_watch: one row per player, updated by every light fetch, with net
    transfers since the player's last price change (or since the deadline,
    when FPL's event counters reset) as a share of the managers who own him.
    That share is the "score": high means many net transfers in for his
    ownership, very negative means many out.
  - price_change_scores: when a price changes, the player's score just
    before it. After a couple of weeks, these show what score usually comes
    before a rise or a fall.

Nothing in the app reads these tables. To see the evidence so far:

    uv run python -m raptor.prices
"""

from __future__ import annotations

import logging
import statistics
import sys

from raptor.config import load_settings
from raptor.db import Database, SupabaseError

log = logging.getLogger("raptor.prices")

WATCH = "price_watch"
SCORES = "price_change_scores"
MIGRATION = "supabase/migrations/20261219000001_price_watch.sql"


def _net(element: dict) -> int:
    return int(element.get("transfers_in_event") or 0) - int(element.get("transfers_out_event") or 0)


def _owners(element: dict, total_players: int) -> int:
    share = float(element.get("selected_by_percent") or 0) / 100
    return max(1, round(share * total_players))


def watch(
    previous: dict[int, dict], elements: list[dict], total_players: int, gameweek_id: int, now: str
) -> tuple[list[dict], list[dict]]:
    """New price_watch rows, and price_change_scores rows for prices that just changed."""
    rows: list[dict] = []
    changes: list[dict] = []
    for element in elements:
        net = _net(element)
        before = previous.get(element["id"])
        if before is None or before["gameweek_id"] != gameweek_id:
            baseline = 0  # FPL's transfers_in_event/out_event restart at each deadline
        else:
            baseline = int(before["baseline_net"])
        if before is not None and before["now_cost"] != element["now_cost"]:
            changes.append(
                {
                    "player_id": element["id"],
                    "changed_at": now,
                    "direction": "rise" if element["now_cost"] > before["now_cost"] else "fall",
                    "score_before": before["score"],
                }
            )
            baseline = net
        owners = _owners(element, total_players)
        rows.append(
            {
                "player_id": element["id"],
                "gameweek_id": gameweek_id,
                "now_cost": element["now_cost"],
                "baseline_net": baseline,
                "net": net,
                "owners": owners,
                "score": round((net - baseline) / owners, 5),
                "updated_at": now,
            }
        )
    return rows, changes


def watch_prices(db: Database, bootstrap: dict, now: str) -> str:
    """Update the watch from FPL's main data file. Returns a note for the run summary."""
    current = next((e for e in bootstrap.get("events", []) if e.get("is_current")), None)
    total = bootstrap.get("total_players")
    if not current or not total:
        return "price watch idle (no current gameweek)"
    try:
        stored = db.select(WATCH, "player_id,gameweek_id,now_cost,baseline_net,score")
    except SupabaseError as exc:
        if "PGRST205" in str(exc) or (WATCH in str(exc) and "does not exist" in str(exc)):
            return f"price watch skipped (run {MIGRATION})"
        raise
    previous = {row["player_id"]: row for row in stored}
    rows, changes = watch(previous, bootstrap["elements"], int(total), current["id"], now)
    db.upsert(WATCH, rows, on_conflict="player_id")
    db.insert(SCORES, changes)
    return f"price watch {len(rows)} players, {len(changes)} price changes logged"


def describe(scores: list[dict], current: list[dict]) -> str:
    """What score came before rises and falls so far, and how many players sit above it now."""
    lines = []
    for direction, sign in (("rise", 1), ("fall", -1)):
        before = sorted(sign * float(r["score_before"]) for r in scores if r["direction"] == direction)
        if len(before) < 2:
            lines.append(f"{direction}s: {len(before)} logged, not enough yet")
            continue
        low = statistics.quantiles(before, n=5)[0]  # 80% of changes came above this
        above = sum(1 for r in current if sign * float(r["score"]) >= low)
        lines.append(
            f"{direction}s: {len(before)} logged; median score before {sign * statistics.median(before):+.4f}; "
            f"80% above {sign * low:+.4f}; {above} players there right now"
        )
    return "\n".join(lines)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    db = Database(settings.supabase_url, settings.supabase_secret_key, dry_run=True)
    print(describe(db.select(SCORES, "direction,score_before"), db.select(WATCH, "score")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
