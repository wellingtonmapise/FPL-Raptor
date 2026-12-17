"""Leagues users asked to follow: limits, checks, and how the fetch uses them."""

import copy

import pytest

from raptor.config import Settings
from raptor.db import SupabaseError
from raptor.follow import LIMIT_PER_USER, LIMIT_TOTAL, MAX_MANAGERS, apply_limits, judge
from raptor.run import run_once

SETTINGS = Settings(supabase_url="https://x.supabase.co", supabase_secret_key="sb_secret_x", league_ids=(777,))


def request(row_id, league_id, user="u1", added_at="2026-12-18T10:00:00+00:00", status="pending"):
    return {"id": row_id, "league_id": league_id, "user_id": user, "added_at": added_at, "status": status}


def league(league_id, entries, name="Work League"):
    return {
        "league": {"id": league_id, "name": name},
        "standings": {
            "has_next": False,
            "results": [
                {"entry": e, "player_name": f"Manager {e}", "entry_name": f"Team {e}", "rank": i + 1, "total": 100 - i}
                for i, e in enumerate(entries)
            ],
        },
    }


# --- limits -----------------------------------------------------------------


def test_each_user_gets_their_oldest_requests_up_to_the_limit():
    rows = [request(i, 100 + i, added_at=f"2026-12-18T10:0{i}:00+00:00") for i in range(LIMIT_PER_USER + 1)]
    decision = apply_limits(list(reversed(rows)), always_followed=set())
    assert sorted(decision.check) == [100, 101, 102]
    assert [r["id"] for r in decision.over_limit] == [LIMIT_PER_USER]


def test_the_total_number_of_extra_leagues_is_capped():
    rows = [request(i, 1000 + i, user=f"u{i}", added_at=f"2026-12-18T10:{i:02d}:00+00:00") for i in range(LIMIT_TOTAL + 2)]
    decision = apply_limits(rows, always_followed=set())
    assert len(decision.check) == LIMIT_TOTAL
    assert [r["league_id"] for r in decision.over_limit] == [1000 + LIMIT_TOTAL, 1001 + LIMIT_TOTAL]


def test_a_league_already_allowed_takes_no_extra_room():
    rows = [request(i, 1000 + i, user=f"u{i}", added_at=f"2026-12-18T10:{i:02d}:00+00:00") for i in range(LIMIT_TOTAL)]
    rows.append(request(99, 1000, user="late", added_at="2026-12-18T23:00:00+00:00"))
    decision = apply_limits(rows, always_followed=set())
    assert decision.over_limit == []
    assert len(decision.check[1000]) == 2


def test_leagues_followed_by_the_owner_dont_count_towards_the_total():
    rows = [request(i, 1000 + i, user=f"u{i}", added_at=f"2026-12-18T10:{i:02d}:00+00:00") for i in range(LIMIT_TOTAL)]
    rows.append(request(99, 777, user="late", added_at="2026-12-18T23:00:00+00:00"))
    decision = apply_limits(rows, always_followed={777})
    assert decision.over_limit == []
    assert 777 in decision.check


# --- checks -----------------------------------------------------------------


def test_judge_marks_members_and_strangers():
    rows = [request(1, 888, user="in"), request(2, 888, user="out"), request(3, 888, user="no-team")]
    verdicts = judge(rows, league(888, [1001, 1002]), {"in": 1001, "out": 5555})
    assert verdicts == {"1": "following", "2": "not_member", "3": "not_member"}


def test_judge_rejects_missing_and_oversized_leagues():
    assert judge([request(1, 888)], None, {"u1": 1001}) == {"1": "not_found"}
    big = league(888, list(range(1, MAX_MANAGERS + 2)))
    assert judge([request(1, 888)], big, {"u1": 1}) == {"1": "too_big"}
    # The owner's own leagues are never too big.
    assert judge([request(1, 888)], big, {"u1": 1}, check_size=False) == {"1": "following"}


# --- the fetch, end to end ----------------------------------------------------


@pytest.fixture
def with_requests(fake_fpl, fake_db):
    fake_fpl.standings_data[888] = league(888, [1001, 2001, 2002])
    fake_db.rows("profiles").extend(
        [{"user_id": "u1", "fpl_team_id": 1001}, {"user_id": "u2", "fpl_team_id": 5555}]
    )
    fake_db.rows("followed_leagues").extend(
        [
            request(1, 888, user="u1"),
            request(2, 888, user="u2", added_at="2026-12-18T11:00:00+00:00"),
            request(3, 999, user="u1", added_at="2026-12-18T12:00:00+00:00"),
        ]
    )
    return fake_fpl, fake_db


def test_requested_league_is_followed_and_its_members_tracked(with_requests):
    fake_fpl, fake_db = with_requests
    summary = run_once(fake_fpl, fake_db, SETTINGS)

    assert {r["id"] for r in fake_db.rows("leagues")} == {777, 888}
    assert {(2001, 5), (2002, 5)} <= set(fake_fpl.picks_calls)
    statuses = {r["id"]: (r["status"], r.get("league_name")) for r in fake_db.rows("followed_leagues")}
    assert statuses == {1: ("following", "Work League"), 2: ("not_member", "Work League"), 3: ("not_found", None)}
    assert "requested leagues 3 (1 following, 1 not found, 1 not member)" in summary


def test_final_statuses_are_not_checked_again(with_requests):
    fake_fpl, fake_db = with_requests
    run_once(fake_fpl, fake_db, SETTINGS)
    fake_fpl.standings_calls.clear()
    summary = run_once(fake_fpl, fake_db, SETTINGS)
    # Only the owner's league and the followed request; not the missing league.
    assert sorted(fake_fpl.standings_calls) == [777, 888]
    assert "requested leagues 1 (1 following)" in summary


def test_a_request_for_the_owners_league_is_checked_without_fetching_it_twice(fake_fpl, fake_db):
    fake_db.rows("profiles").append({"user_id": "u1", "fpl_team_id": 1001})
    fake_db.rows("followed_leagues").append(request(1, 777, user="u1"))
    run_once(fake_fpl, fake_db, SETTINGS)
    assert fake_fpl.standings_calls == [777]
    assert fake_db.rows("followed_leagues")[0]["status"] == "following"


def test_a_league_no_longer_followed_stops_being_tracked(fake_fpl, fake_db):
    fake_db.rows("league_members").append({"league_id": 999, "team_id": 4242})
    run_once(fake_fpl, fake_db, SETTINGS)
    assert not any(team == 4242 for team, _ in fake_fpl.picks_calls)


def test_fetch_carries_on_before_the_migration(fake_fpl, fake_db):
    real_select = fake_db.select

    def select(table, *args, **kwargs):
        if table == "followed_leagues":
            raise SupabaseError("404 on followed_leagues: PGRST205 Could not find the table")
        return real_select(table, *args, **kwargs)

    fake_db.select = select
    summary = run_once(fake_fpl, fake_db, SETTINGS)
    assert "requested leagues skipped (run supabase/migrations/20261218000000_followed_leagues.sql)" in summary
    assert len(fake_db.rows("league_members")) == 3


def test_requests_dont_change_the_owners_league_data(fake_fpl, fake_db):
    before = copy.deepcopy(fake_fpl.standings_data[777])
    fake_db.rows("profiles").append({"user_id": "u1", "fpl_team_id": 1001})
    fake_db.rows("followed_leagues").append(request(1, 777, user="u1"))
    run_once(fake_fpl, fake_db, SETTINGS)
    assert fake_fpl.standings_data[777] == before
    assert len(fake_db.rows("league_members")) == 3
