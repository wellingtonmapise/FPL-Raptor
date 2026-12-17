"""The light fetch, the price watch and dry runs."""

from raptor.db import Database, SupabaseError
from raptor.prices import describe, watch, watch_prices
from raptor.run import run_static

NOW = "2026-12-18T02:00:00+00:00"


def element(pid, cost=50, tin=0, tout=0, owned="10.0"):
    return {"id": pid, "now_cost": cost, "transfers_in_event": tin, "transfers_out_event": tout, "selected_by_percent": owned}


# --- the watch ----------------------------------------------------------------


def test_first_sighting_counts_net_transfers_since_the_deadline():
    rows, changes = watch({}, [element(1, tin=3000, tout=1000, owned="2.0")], total_players=10_000_000, gameweek_id=17, now=NOW)
    assert changes == []
    assert rows[0] == {
        "player_id": 1, "gameweek_id": 17, "now_cost": 50, "baseline_net": 0, "net": 2000,
        "owners": 200_000, "score": 0.01, "updated_at": NOW,
    }


def test_a_price_change_is_logged_with_the_score_before_and_the_count_restarts():
    previous = {1: {"player_id": 1, "gameweek_id": 17, "now_cost": 50, "baseline_net": 0, "score": 0.03}}
    rows, changes = watch(previous, [element(1, cost=51, tin=7000, tout=1000, owned="2.0")], 10_000_000, 17, NOW)
    assert changes == [{"player_id": 1, "changed_at": NOW, "direction": "rise", "score_before": 0.03}]
    assert rows[0]["baseline_net"] == 6000 and rows[0]["score"] == 0.0


def test_falls_are_logged_too():
    previous = {1: {"player_id": 1, "gameweek_id": 17, "now_cost": 50, "baseline_net": 0, "score": -0.05}}
    _, changes = watch(previous, [element(1, cost=49)], 10_000_000, 17, NOW)
    assert changes[0]["direction"] == "fall"


def test_a_new_gameweek_restarts_the_count():
    previous = {1: {"player_id": 1, "gameweek_id": 16, "now_cost": 50, "baseline_net": 9000, "score": 0.0}}
    rows, _ = watch(previous, [element(1, tin=500)], 10_000_000, 17, NOW)
    assert rows[0]["baseline_net"] == 0 and rows[0]["net"] == 500


def test_an_unowned_player_counts_as_one_owner():
    rows, _ = watch({}, [element(1, tin=10, owned="0.0")], 10_000_000, 17, NOW)
    assert rows[0]["owners"] == 1 and rows[0]["score"] == 10.0


def test_describe_needs_a_few_changes_before_it_says_anything():
    assert describe([], []) == "rises: 0 logged, not enough yet\nfalls: 0 logged, not enough yet"
    scores = [{"direction": "rise", "score_before": s} for s in (0.02, 0.03, 0.04, 0.05, 0.06)]
    report = describe(scores, [{"score": 0.05}, {"score": 0.001}])
    assert report.startswith("rises: 5 logged; median score before +0.0400")
    assert "1 players there right now" in report


# --- the light fetch ------------------------------------------------------------


def test_light_fetch_saves_players_and_changes_only(fake_fpl, fake_db):
    summary = run_static(fake_fpl, fake_db)
    assert len(fake_db.rows("players")) == 4 and len(fake_db.rows("fixtures")) == 3
    assert fake_db.rows("league_members") == [] and fake_fpl.picks_calls == []
    assert summary.startswith("players 4 (0 changes), fixtures 3, ")

    haaland = next(p for p in fake_fpl.bootstrap_data["elements"] if p["id"] == 303)
    haaland["status"] = "d"
    assert run_static(fake_fpl, fake_db).startswith("players 4 (1 changes)")


def test_light_fetch_watches_prices_once_the_table_exists(fake_fpl, fake_db):
    fake_fpl.bootstrap_data["total_players"] = 11_000_000
    run_static(fake_fpl, fake_db)
    assert len(fake_db.rows("price_watch")) == 4
    haaland = next(p for p in fake_fpl.bootstrap_data["elements"] if p["id"] == 303)
    haaland["now_cost"] += 1
    assert run_static(fake_fpl, fake_db).endswith("price watch 4 players, 1 price changes logged")
    assert fake_db.rows("price_change_scores")[0]["direction"] == "rise"


def test_price_watch_skips_politely_before_the_migration(fake_fpl, fake_db):
    def select(table, *args, **kwargs):
        raise SupabaseError('select price_watch failed: HTTP 404 {"code":"PGRST205"}')

    fake_db.select = select
    bootstrap = {"events": [{"id": 17, "is_current": True}], "total_players": 1, "elements": []}
    assert watch_prices(fake_db, bootstrap, NOW) == "price watch skipped (run supabase/migrations/20261219000001_price_watch.sql)"


# --- dry runs -------------------------------------------------------------------


class Boom:
    """A requests session that fails the test if anything is sent."""

    headers: dict = {}

    def __getattr__(self, name):
        raise AssertionError(f"dry run sent a {name} request")


def test_dry_run_database_writes_nothing():
    db = Database("https://x.supabase.co", "sb_secret_x", session=Boom(), dry_run=True)
    assert db.upsert("players", [{"id": 1}], on_conflict="id") == 1
    assert db.insert("job_runs", [{"job": "fetch"}], returning=True) == [{"id": 0, "job": "fetch"}]
    db.update("job_runs", {"status": "ok"}, {"id": "eq.0"})
    db.delete("picks", {"team_id": "eq.1"})
