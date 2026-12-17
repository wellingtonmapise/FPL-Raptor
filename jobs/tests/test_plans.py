"""The plans job end to end, against an in-memory database and a fake FPL client."""

from datetime import datetime, timezone

from raptor.db import SupabaseError
from raptor.optimizer.run import MIGRATION, run_plans

NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)
GWS = [6, 7, 8, 9]


def build():
    elements, picks, xp_rows = [], [], []
    pid = 0
    for team in range(1, 13):
        for pos in (1, 2, 2, 3, 3, 4):
            pid += 1
            elements.append({"id": pid, "web_name": f"P{pid}", "team": team, "element_type": pos,
                             "now_cost": {1: 45, 2: 50, 3: 70, 4: 75}[pos], "cost_change_start": 0, "status": "a"})
    # Squad: 2 GK, 5 DEF, 5 MID, 3 FWD from clubs 1-8, each worth 4 xP; everyone else 2 xP...
    want = {1: 2, 2: 5, 3: 5, 4: 3}
    squad = []
    for e in elements:
        if want[e["element_type"]] and e["team"] <= 8 and sum(1 for s in squad if s["team"] == e["team"]) < 3:
            squad.append(e)
            want[e["element_type"]] -= 1
    squad_ids = {e["id"] for e in squad}
    star = next(e for e in elements if e["element_type"] == 3 and e["team"] == 12)
    for e in elements:
        for g in GWS:
            points = 4 if e["id"] in squad_ids else 2
            if e["id"] == star["id"]:
                points = 9  # ...except one standout midfielder
            xp_rows.append({"player_id": e["id"], "gameweek_id": g, "expected_points": points, "created_at": "2026-10-05T11:00:00+00:00"})
    for pos, e in enumerate(squad, 1):
        picks.append({"team_id": 1001, "gameweek_id": 5, "player_id": e["id"]})
    events = [{"id": g, "deadline_time": f"2026-{9 if g <= 5 else 10:02d}-{g * 3:02d}T10:00:00Z", "is_current": g == 5} for g in range(1, 11)]
    return {"events": events, "elements": elements}, picks, xp_rows, star


class FakeFpl:
    def __init__(self, bootstrap):
        self._bootstrap = bootstrap

    def bootstrap(self):
        return self._bootstrap

    def entry_history(self, team_id):
        return {"current": [{"event": e, "event_transfers": 0, "event_transfers_cost": 0, "bank": 5} for e in range(1, 6)], "chips": []}

    def entry_transfers(self, team_id):
        return []

    def picks(self, team_id, gameweek_id):
        return None


def seeded(fake_db):
    bootstrap, picks, xp_rows, star = build()
    fake_db.rows("profiles").append({"user_id": "u1", "fpl_team_id": 1001})
    fake_db.rows("picks").extend(picks)
    fake_db.rows("predictions").extend(xp_rows)
    return FakeFpl(bootstrap), star


def test_plan_saved_for_each_user(fake_db):
    fpl, star = seeded(fake_db)
    summary = run_plans(fpl, fake_db, NOW)
    assert summary.startswith("1 plan in ") and "s each) (1001: " in summary
    row = fake_db.rows("transfer_plans")[0]
    assert row["user_id"] == "u1" and row["from_gameweek"] == 6 and row["horizon"] == 4
    assert row["free_transfers"] == 5 and row["bank"] == 5  # five quiet weeks banked the maximum
    first = row["plan"]["weeks"][0]
    assert [t["in"]["name"] for t in first["transfers"]] == [star["web_name"]]
    assert first["captain"]["name"] == star["web_name"]
    assert len(first["lineup"]) == 11 and len(first["bench"]) == 4
    assert row["expected_points"] > row["baseline_points"]
    assert len(row["plan"]["squad"]) == 15 and all(p["sell"] for p in row["plan"]["squad"])
    assert {c["chip"] for c in row["plan"]["chips_left"]} == {"wildcard", "freehit", "bboost", "3xc"}
    chips = {c["chip"]: c for c in row["plan"]["chips"]}
    assert set(chips) == {"wildcard", "freehit", "bboost", "3xc"}  # none used yet, all in the GW1-19 window
    assert all(c["expires"] == 19 and set(c["by_week"]) == {"6", "7", "8", "9"} for c in chips.values())
    assert row["plan"]["no_chip_points"] is not None


def test_plans_skip_politely_before_the_migration(fake_db):
    fpl, _ = seeded(fake_db)

    def upsert(table, rows, on_conflict, chunk_size=500):
        raise SupabaseError('upsert transfer_plans failed: HTTP 404 {"code":"PGRST205"}')

    fake_db.upsert = upsert
    assert run_plans(fpl, fake_db, NOW) == f"plans skipped (run {MIGRATION})"


def test_no_users(fake_db):
    assert run_plans(FakeFpl({"events": [], "elements": []}), fake_db, NOW) == "no users with a team yet"


def ticking(*readings):
    """A fake clock that returns these readings in turn, then keeps the last one."""
    values = list(readings)

    def clock():
        return values.pop(0) if len(values) > 1 else values[0]

    return clock


def test_inactive_users_are_skipped_unless_they_have_notifications(fake_db):
    fpl, _ = seeded(fake_db)
    fake_db.rows("profiles")[0]["last_seen_at"] = "2026-09-01T10:00:00+00:00"  # 34 days before NOW
    summary = run_plans(fpl, fake_db, NOW)
    assert summary == "no active users (1 inactive skipped)"
    assert fake_db.rows("transfer_plans") == []

    fake_db.rows("push_subscriptions").append({"user_id": "u1", "endpoint": "https://push.example/1"})
    assert run_plans(fpl, fake_db, NOW).startswith("1 plan in ")


def test_recently_seen_and_never_seen_users_are_planned(fake_db):
    fpl, _ = seeded(fake_db)
    fake_db.rows("profiles")[0]["last_seen_at"] = "2026-10-01T10:00:00+00:00"
    assert run_plans(fpl, fake_db, NOW).startswith("1 plan in ")
    fake_db.rows("profiles")[0]["last_seen_at"] = None
    assert run_plans(fpl, fake_db, NOW).startswith("1 plan in ")


def test_users_without_a_plan_go_first_then_the_oldest(fake_db):
    from raptor.optimizer.run import users_to_plan

    fake_db.rows("profiles").extend(
        [
            {"user_id": "old", "fpl_team_id": 1},
            {"user_id": "new", "fpl_team_id": 2},
            {"user_id": "none", "fpl_team_id": 3},
        ]
    )
    fake_db.rows("transfer_plans").extend(
        [
            {"user_id": "new", "created_at": "2026-10-05T09:00:00+00:00"},
            {"user_id": "old", "created_at": "2026-10-05T06:00:00+00:00"},
        ]
    )
    profiles, inactive = users_to_plan(fake_db, NOW)
    assert [p["user_id"] for p in profiles] == ["none", "old", "new"]
    assert inactive == 0


def test_time_budget_leaves_the_rest_for_the_next_run(fake_db, monkeypatch):
    fpl, _ = seeded(fake_db)
    fake_db.rows("profiles").append({"user_id": "u2", "fpl_team_id": 2002})
    monkeypatch.setenv("PLAN_BUDGET_SECONDS", "60")
    # start, check user 1, user 1 begins, user 1 ends, check user 2 (past the budget)
    summary = run_plans(fpl, fake_db, NOW, clock=ticking(0, 0, 0, 4, 61))
    assert summary.startswith("1 plan in 4s (4.0s each)")
    assert summary.endswith("; 1 deferred to the next run (time budget)")
    assert [r["user_id"] for r in fake_db.rows("transfer_plans")] == ["u1"]


def test_planner_works_before_the_last_seen_migration(fake_db):
    fpl, _ = seeded(fake_db)
    real_select = fake_db.select

    def select(table, columns="*", *args, **kwargs):
        if table == "profiles" and "last_seen_at" in columns:
            raise SupabaseError('select profiles failed: HTTP 400 {"code":"42703","message":"column profiles.last_seen_at does not exist"}')
        return real_select(table, columns, *args, **kwargs)

    fake_db.select = select
    assert run_plans(fpl, fake_db, NOW).startswith("1 plan in ")


# --- re-plan on demand ------------------------------------------------------------

from raptor.optimizer.replan import ReplanError, check_inputs, run_replan  # noqa: E402


def replan_request(fake_db, inputs, from_gameweek=6, status="pending"):
    fake_db.rows("replan_requests").append(
        {"id": 7, "user_id": "u1", "from_gameweek": from_gameweek, "inputs": inputs, "status": status}
    )


def scheduled_inputs(fake_db):
    """What the app would send for an unchanged squad: the scheduled plan's own inputs."""
    row = fake_db.rows("transfer_plans")[0]
    return {
        "squad": row["plan"]["squad"],
        "bank": row["bank"],
        "free_transfers": row["free_transfers"],
        "chips_left": [c["chip"] for c in row["plan"]["chips_left"]],
    }


def test_replan_from_the_same_inputs_gives_the_scheduled_plan(fake_db):
    fpl, _ = seeded(fake_db)
    run_plans(fpl, fake_db, NOW)
    replan_request(fake_db, scheduled_inputs(fake_db))

    assert run_replan(fpl, fake_db, 7, NOW).startswith("request 7: +")
    request = fake_db.rows("replan_requests")[0]
    scheduled = fake_db.rows("transfer_plans")[0]
    assert request["status"] == "done"
    assert request["result"]["plan"]["weeks"] == scheduled["plan"]["weeks"]
    assert request["result"]["expected_points"] == scheduled["expected_points"]
    assert len(fake_db.rows("transfer_plans")) == 1  # the scheduled plan is left alone


def test_replan_uses_only_chips_the_draft_still_has(fake_db):
    fpl, _ = seeded(fake_db)
    run_plans(fpl, fake_db, NOW)
    inputs = scheduled_inputs(fake_db)
    inputs["chips_left"] = []
    replan_request(fake_db, inputs)
    run_replan(fpl, fake_db, 7, NOW)
    weeks = fake_db.rows("replan_requests")[0]["result"]["plan"]["weeks"]
    assert all(w["chip"] is None for w in weeks)


def test_replan_refuses_a_request_after_the_deadline(fake_db):
    fpl, _ = seeded(fake_db)
    run_plans(fpl, fake_db, NOW)
    replan_request(fake_db, scheduled_inputs(fake_db), from_gameweek=5)
    assert "deadline has passed" in run_replan(fpl, fake_db, 7, NOW)
    request = fake_db.rows("replan_requests")[0]
    assert request["status"] == "failed" and "Open Build your own again" in request["error"]


def test_replan_runs_each_request_once(fake_db):
    fpl, _ = seeded(fake_db)
    replan_request(fake_db, {}, status="done")
    assert run_replan(fpl, fake_db, 7, NOW) == "request 7 already done"
    assert run_replan(fpl, fake_db, 8, NOW) == "request 8 not found"


def test_check_inputs_refuses_illegal_squads():
    bootstrap, picks, _, _ = build()
    elements = {e["id"]: e for e in bootstrap["elements"]}
    squad = [p["player_id"] for p in picks]
    good = {"squad": [{"id": i, "sell": 50} for i in squad], "bank": 5, "free_transfers": 1, "chips_left": ["3xc"]}
    assert check_inputs(good, elements)[2:] == (5, 1, {"3xc"})

    def refused(**changes):
        bad = {**good, **changes}
        try:
            check_inputs(bad, elements)
        except ReplanError as exc:
            return str(exc)
        return None

    assert "15 different" in refused(squad=good["squad"][:14])
    assert "15 different" in refused(squad=good["squad"][:14] + good["squad"][:1])
    gk = next(e["id"] for e in bootstrap["elements"] if e["element_type"] == 1 and e["id"] not in squad)
    fwd = next(i for i in squad if elements[i]["element_type"] == 4)
    swapped = [{"id": gk if i == fwd else i, "sell": 50} for i in squad]
    assert "2 goalkeepers" in refused(squad=swapped)
    assert "don't add up" in refused(bank=-1)
    assert "don't add up" in refused(free_transfers=9)
    assert "couldn't be read" in refused(bank="lots")
    assert "aren't in FPL" in refused(squad=[{"id": 99999, "sell": 50}] + good["squad"][1:])
