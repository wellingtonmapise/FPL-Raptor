"""Leagues that users asked Raptor to follow (the followed_leagues table).

The app lets a signed-in user ask to follow one of their own mini-leagues;
it saves a row with status 'pending'. Each fetch checks every pending or
followed request here, with the secret key, so the checks hold even if
someone writes to the table directly:

  - limits: at most LIMIT_PER_USER requests per user and LIMIT_TOTAL leagues
    in all (oldest requests first), and at most MAX_MANAGERS managers in a
    league, since every manager costs FPL calls on each fetch and Gemini calls
    for the weekly recap, both on free plans
  - the league exists, and the person who asked is still in it

Leagues in FPL_LEAGUE_IDS are always followed and don't count against the
limits; a request for one is still checked for membership.

Row statuses: pending (not checked yet), following, limit (over a limit;
checked again each run), and the final ones the user can only clear by
removing the request: not_found, too_big, not_member.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from raptor.db import Database, SupabaseError
from raptor.fpl import FplClient, parse_league

log = logging.getLogger("raptor.follow")

LIMIT_PER_USER = 3
LIMIT_TOTAL = 20
MAX_MANAGERS = 50
TABLE = "followed_leagues"
MIGRATION = "supabase/migrations/20261218000000_followed_leagues.sql"
CHECKED = ("pending", "following", "limit")


@dataclass
class Decision:
    """What the limits allow, before anything is fetched from FPL."""

    check: dict[int, list[dict]] = field(default_factory=dict)  # league id -> requests to check
    over_limit: list[dict] = field(default_factory=list)


def apply_limits(requests: list[dict], always_followed: set[int]) -> Decision:
    """Oldest requests first: each user's first LIMIT_PER_USER, and the first LIMIT_TOTAL leagues."""
    decision = Decision()
    per_user: dict[str, int] = {}
    extra_leagues: set[int] = set()
    for row in sorted(requests, key=lambda r: (str(r.get("added_at") or ""), str(r.get("id")))):
        league_id = int(row["league_id"])
        user = str(row["user_id"])
        free = league_id in always_followed or league_id in extra_leagues or len(extra_leagues) < LIMIT_TOTAL
        if per_user.get(user, 0) >= LIMIT_PER_USER or not free:
            decision.over_limit.append(row)
            continue
        per_user[user] = per_user.get(user, 0) + 1
        if league_id not in always_followed:
            extra_leagues.add(league_id)
        decision.check.setdefault(league_id, []).append(row)
    return decision


def judge(rows: list[dict], standings: dict | None, team_of: dict[str, int], check_size: bool = True) -> dict[str, str]:
    """Status for each request (by row id) for one league, given its standings."""
    if standings is None:
        return {str(r["id"]): "not_found" for r in rows}
    members = {r["entry"] for r in standings["standings"]["results"]}
    if check_size and len(members) > MAX_MANAGERS:
        return {str(r["id"]): "too_big" for r in rows}
    return {
        str(r["id"]): "following" if team_of.get(str(r["user_id"])) in members else "not_member"
        for r in rows
    }


def _missing_table(exc: SupabaseError) -> bool:
    text = str(exc)
    return "PGRST205" in text or (TABLE in text and "does not exist" in text)


def sync_requested_leagues(
    fpl: FplClient,
    db: Database,
    always_followed: set[int],
    standings_cache: dict[int, dict | None],
    now: str,
) -> tuple[set[int], str]:
    """Check requests, save the leagues that pass, and return (league ids now followed, summary)."""
    try:
        requests = db.select(TABLE, "id,league_id,user_id,added_at,status", {"status": f"in.({','.join(CHECKED)})"})
    except SupabaseError as exc:
        if _missing_table(exc):
            return set(), f"requested leagues skipped (run {MIGRATION})"
        raise
    if not requests:
        return set(), "requested leagues 0"

    users = sorted({str(r["user_id"]) for r in requests})
    team_of = {
        str(p["user_id"]): p["fpl_team_id"]
        for p in db.select("profiles", "user_id,fpl_team_id", {"user_id": f"in.({','.join(users)})"})
        if p.get("fpl_team_id") is not None
    }

    decision = apply_limits(requests, always_followed)
    status: dict[str, str] = {str(r["id"]): "limit" for r in decision.over_limit}
    names: dict[int, str] = {}
    followed: set[int] = set()
    for league_id, rows in decision.check.items():
        if league_id not in standings_cache:
            # Two pages are enough to tell whether it has more than 50 managers.
            standings_cache[league_id] = fpl.league_standings(league_id, max_pages=2)
        standings = standings_cache[league_id]
        verdicts = judge(rows, standings, team_of, check_size=league_id not in always_followed)
        status.update(verdicts)
        if standings is not None:
            names[league_id] = standings["league"]["name"]
        if "following" in verdicts.values() and league_id not in always_followed:
            league_row, member_rows = parse_league(standings, now)
            db.upsert("leagues", [league_row], on_conflict="id")
            db.upsert("league_members", member_rows, on_conflict="league_id,team_id")
            followed.add(league_id)
            log.info("Requested league %s (%s): %d managers", league_row["name"], league_id, len(member_rows))

    by_id = {str(r["id"]): r for r in requests}
    for row_id, new_status in status.items():
        row = by_id[row_id]
        values = {"status": new_status, "checked_at": now}
        if int(row["league_id"]) in names:
            values["league_name"] = names[int(row["league_id"])]
        db.update(TABLE, values, {"id": f"eq.{row_id}"})

    counts: dict[str, int] = {}
    for s in status.values():
        counts[s] = counts.get(s, 0) + 1
    detail = ", ".join(f"{n} {s.replace('_', ' ')}" for s, n in sorted(counts.items()))
    return followed, f"requested leagues {len(requests)} ({detail})"
